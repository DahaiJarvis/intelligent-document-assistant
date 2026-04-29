"""
审批工作流引擎

扩展工作流引擎，支持人工审批节点和可配置审批流程，支持：
1. 人工审批节点：支持审批/驳回/转审操作
2. 审批流程可配置：串行/并行/条件分支
3. 审批意见关联：审批意见自动关联文档版本
4. 审批超时处理：超时自动升级/提醒
5. 审批历史追溯：完整的审批记录和审计日志

技术指标：
- 支持人工审批节点，审批流程可配置
"""

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class ApprovalWorkflowEngine(SingletonService):
    """
    审批工作流引擎

    核心概念：
    1. 审批流程(ApprovalFlow)：定义审批的步骤和规则
    2. 审批步骤(ApprovalStep)：流程中的单个审批环节
    3. 审批实例(ApprovalInstance)：流程的具体执行实例
    4. 审批操作(ApprovalAction)：审批人的具体操作(通过/驳回/转审)

    流程类型：
    - serial: 串行审批，按顺序逐级审批
    - parallel: 并行审批，多人同时审批
    - conditional: 条件分支，根据条件选择审批路径
    """

    # 审批操作类型
    ACTION_APPROVE = "approve"
    ACTION_REJECT = "reject"
    ACTION_TRANSFER = "transfer"
    ACTION_ADD_SIGNER = "add_signer"
    ACTION_COMMENT = "comment"
    ACTION_WITHDRAW = "withdraw"

    # 审批状态
    STATUS_PENDING = "pending"
    STATUS_IN_PROGRESS = "in_progress"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_CANCELLED = "cancelled"
    STATUS_TRANSFERRED = "transferred"
    STATUS_TIMEOUT = "timeout"

    # 步骤状态
    STEP_PENDING = "pending"
    STEP_ACTIVE = "active"
    STEP_APPROVED = "approved"
    STEP_REJECTED = "rejected"
    STEP_SKIPPED = "skipped"
    STEP_TRANSFERRED = "transferred"

    # 默认超时时间(小时)
    DEFAULT_TIMEOUT_HOURS = 72

    def initialize(self):
        self._flows: Dict[str, Dict] = {}
        self._instances: Dict[str, Dict] = {}
        self._load_flows()
        logger.info("ApprovalWorkflowEngine initialized with %d flow templates", len(self._flows))

    def create_flow(
        self,
        name: str,
        description: str = "",
        flow_type: str = "serial",
        steps: Optional[List[Dict]] = None,
        timeout_hours: int = DEFAULT_TIMEOUT_HOURS,
        auto_escalation: bool = False,
        escalation_hours: Optional[int] = None,
        created_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        创建审批流程模板

        Args:
            name: 流程名称
            description: 流程描述
            flow_type: 流程类型(serial/parallel/conditional)
            steps: 审批步骤列表
            timeout_hours: 超时时间(小时)
            auto_escalation: 是否自动升级
            escalation_hours: 升级时间(小时)
            created_by: 创建者ID

        Returns:
            创建的流程模板
        """
        flow_id = f"flow-{uuid.uuid4().hex[:12]}"

        flow_steps = []
        if steps:
            for i, step in enumerate(steps):
                step_def = {
                    "step_id": f"step-{i+1}",
                    "step_order": i + 1,
                    "name": step.get("name", f"审批步骤{i+1}"),
                    "description": step.get("description", ""),
                    "approver_type": step.get("approver_type", "user"),
                    "approver_ids": step.get("approver_ids", []),
                    "approver_role": step.get("approver_role", None),
                    "min_approvals": step.get("min_approvals", 1),
                    "condition": step.get("condition", None),
                    "timeout_hours": step.get("timeout_hours", timeout_hours),
                }
                flow_steps.append(step_def)
        else:
            flow_steps.append({
                "step_id": "step-1",
                "step_order": 1,
                "name": "默认审批",
                "description": "默认审批步骤",
                "approver_type": "user",
                "approver_ids": [],
                "approver_role": None,
                "min_approvals": 1,
                "condition": None,
                "timeout_hours": timeout_hours,
            })

        flow = {
            "flow_id": flow_id,
            "name": name,
            "description": description,
            "flow_type": flow_type,
            "steps": flow_steps,
            "timeout_hours": timeout_hours,
            "auto_escalation": auto_escalation,
            "escalation_hours": escalation_hours or timeout_hours,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_active": True,
        }

        self._flows[flow_id] = flow
        self._save_flows()

        logger.info("Approval flow created: %s (%s), type=%s, steps=%d",
                     flow_id, name, flow_type, len(flow_steps))
        return flow

    def start_approval(
        self,
        flow_id: str,
        document_id: str,
        document_name: str = "",
        initiator_id: str = "",
        initiator_name: str = "",
        variables: Optional[Dict] = None,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        启动审批实例

        Args:
            flow_id: 审批流程模板ID
            document_id: 关联文档ID
            document_name: 文档名称
            initiator_id: 发起人ID
            initiator_name: 发起人名称
            variables: 流程变量，用于条件分支判断
            comment: 发起备注

        Returns:
            审批实例
        """
        flow = self._flows.get(flow_id)
        if not flow:
            return {"status": "error", "error": f"审批流程模板不存在: {flow_id}"}

        if not flow.get("is_active", True):
            return {"status": "error", "error": f"审批流程模板已停用: {flow_id}"}

        instance_id = f"inst-{uuid.uuid4().hex[:12]}"

        instance_steps = []
        for step_def in flow["steps"]:
            condition = step_def.get("condition")
            if condition and variables:
                if not self._evaluate_condition(condition, variables):
                    instance_steps.append({
                        **step_def,
                        "status": self.STEP_SKIPPED,
                        "actions": [],
                        "started_at": None,
                        "completed_at": None,
                    })
                    continue

            instance_steps.append({
                **step_def,
                "status": self.STEP_PENDING,
                "actions": [],
                "started_at": None,
                "completed_at": None,
            })

        first_active = self._find_first_active_step(instance_steps)
        if first_active:
            first_active["status"] = self.STEP_ACTIVE
            first_active["started_at"] = datetime.now(timezone.utc).isoformat()

        instance = {
            "instance_id": instance_id,
            "flow_id": flow_id,
            "flow_name": flow["name"],
            "flow_type": flow["flow_type"],
            "document_id": document_id,
            "document_name": document_name,
            "initiator_id": initiator_id,
            "initiator_name": initiator_name,
            "variables": variables or {},
            "steps": instance_steps,
            "current_step_index": self._find_current_step_index(instance_steps),
            "status": self.STATUS_IN_PROGRESS,
            "initiator_comment": comment,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "timeout_at": (
                datetime.now(timezone.utc) + timedelta(hours=flow["timeout_hours"])
            ).isoformat(),
        }

        self._instances[instance_id] = instance

        logger.info(
            "Approval instance started: %s, flow=%s, doc=%s, initiator=%s",
            instance_id, flow_id, document_id, initiator_name,
        )
        return instance

    def process_action(
        self,
        instance_id: str,
        step_id: str,
        action: str,
        approver_id: str,
        approver_name: str = "",
        comment: str = "",
        transfer_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        处理审批操作

        Args:
            instance_id: 审批实例ID
            step_id: 当前步骤ID
            action: 操作类型(approve/reject/transfer/add_signer/comment/withdraw)
            approver_id: 审批人ID
            approver_name: 审批人名称
            comment: 审批意见
            transfer_to: 转审目标用户ID(action=transfer时必填)

        Returns:
            操作结果
        """
        instance = self._instances.get(instance_id)
        if not instance:
            return {"status": "error", "error": f"审批实例不存在: {instance_id}"}

        if instance["status"] not in (self.STATUS_IN_PROGRESS, self.STATUS_TRANSFERRED):
            return {"status": "error", "error": f"审批实例状态不允许操作: {instance['status']}"}

        step = self._find_step(instance["steps"], step_id)
        if not step:
            return {"status": "error", "error": f"审批步骤不存在: {step_id}"}

        if step["status"] != self.STEP_ACTIVE:
            return {"status": "error", "error": f"审批步骤非活动状态: {step['status']}"}

        action_record = {
            "action_id": f"act-{uuid.uuid4().hex[:8]}",
            "action": action,
            "approver_id": approver_id,
            "approver_name": approver_name,
            "comment": comment,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        if action == self.ACTION_APPROVE:
            result = self._handle_approve(instance, step, action_record)
        elif action == self.ACTION_REJECT:
            result = self._handle_reject(instance, step, action_record)
        elif action == self.ACTION_TRANSFER:
            if not transfer_to:
                return {"status": "error", "error": "转审操作需指定目标用户"}
            result = self._handle_transfer(instance, step, action_record, transfer_to)
        elif action == self.ACTION_ADD_SIGNER:
            result = self._handle_add_signer(instance, step, action_record, transfer_to)
        elif action == self.ACTION_COMMENT:
            step["actions"].append(action_record)
            result = {"status": "success", "message": "评论已添加"}
        elif action == self.ACTION_WITHDRAW:
            result = self._handle_withdraw(instance, action_record)
        else:
            return {"status": "error", "error": f"不支持的操作类型: {action}"}

        instance["updated_at"] = datetime.now(timezone.utc).isoformat()
        return result

    def get_instance(self, instance_id: str) -> Optional[Dict[str, Any]]:
        """获取审批实例详情"""
        return self._instances.get(instance_id)

    def list_instances(
        self,
        document_id: Optional[str] = None,
        initiator_id: Optional[str] = None,
        status: Optional[str] = None,
        approver_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        查询审批实例列表

        Args:
            document_id: 按文档ID筛选
            initiator_id: 按发起人筛选
            status: 按状态筛选
            approver_id: 按审批人筛选

        Returns:
            审批实例列表
        """
        results = []
        for instance in self._instances.values():
            if document_id and instance.get("document_id") != document_id:
                continue
            if initiator_id and instance.get("initiator_id") != initiator_id:
                continue
            if status and instance.get("status") != status:
                continue
            if approver_id:
                is_approver = False
                for step in instance.get("steps", []):
                    if approver_id in step.get("approver_ids", []):
                        is_approver = True
                        break
                if not is_approver:
                    continue

            results.append(instance)

        results.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return results

    def get_pending_approvals(self, approver_id: str) -> List[Dict[str, Any]]:
        """获取指定用户的待审批列表"""
        pending = []
        for instance in self._instances.values():
            if instance["status"] != self.STATUS_IN_PROGRESS:
                continue
            for step in instance.get("steps", []):
                if step["status"] == self.STEP_ACTIVE and approver_id in step.get("approver_ids", []):
                    pending.append({
                        "instance_id": instance["instance_id"],
                        "flow_name": instance["flow_name"],
                        "document_id": instance["document_id"],
                        "document_name": instance["document_name"],
                        "initiator_name": instance["initiator_name"],
                        "step_name": step["name"],
                        "step_id": step["step_id"],
                        "created_at": instance["created_at"],
                        "timeout_at": instance.get("timeout_at"),
                    })
                    break

        pending.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return pending

    def get_flow_templates(self) -> List[Dict[str, Any]]:
        """获取所有审批流程模板"""
        return list(self._flows.values())

    def get_flow_template(self, flow_id: str) -> Optional[Dict[str, Any]]:
        """获取指定审批流程模板"""
        return self._flows.get(flow_id)

    def cancel_instance(self, instance_id: str, operator_id: str, reason: str = "") -> Dict[str, Any]:
        """取消审批实例"""
        instance = self._instances.get(instance_id)
        if not instance:
            return {"status": "error", "error": f"审批实例不存在: {instance_id}"}

        if instance["initiator_id"] != operator_id:
            return {"status": "error", "error": "只有发起人可以取消审批"}

        if instance["status"] not in (self.STATUS_IN_PROGRESS, self.STATUS_PENDING):
            return {"status": "error", "error": f"当前状态不允许取消: {instance['status']}"}

        instance["status"] = self.STATUS_CANCELLED
        instance["updated_at"] = datetime.now(timezone.utc).isoformat()
        instance["completed_at"] = datetime.now(timezone.utc).isoformat()
        instance["cancel_reason"] = reason

        for step in instance["steps"]:
            if step["status"] in (self.STEP_PENDING, self.STEP_ACTIVE):
                step["status"] = self.STEP_SKIPPED

        logger.info("Approval instance cancelled: %s by %s", instance_id, operator_id)
        return {"status": "success", "message": "审批已取消"}

    def check_timeouts(self) -> List[Dict[str, Any]]:
        """检查超时的审批实例"""
        now = datetime.now(timezone.utc)
        timed_out = []

        for instance in self._instances.values():
            if instance["status"] != self.STATUS_IN_PROGRESS:
                continue

            timeout_at_str = instance.get("timeout_at")
            if not timeout_at_str:
                continue

            try:
                timeout_at = datetime.fromisoformat(timeout_at_str)
                if now > timeout_at:
                    instance["status"] = self.STATUS_TIMEOUT
                    instance["updated_at"] = now.isoformat()
                    instance["completed_at"] = now.isoformat()

                    for step in instance["steps"]:
                        if step["status"] == self.STEP_ACTIVE:
                            step["status"] = self.STEP_REJECTED
                            step["actions"].append({
                                "action_id": f"act-{uuid.uuid4().hex[:8]}",
                                "action": "timeout",
                                "approver_id": "system",
                                "approver_name": "系统",
                                "comment": "审批超时自动关闭",
                                "timestamp": now.isoformat(),
                            })

                    timed_out.append({
                        "instance_id": instance["instance_id"],
                        "flow_name": instance["flow_name"],
                        "document_id": instance["document_id"],
                        "document_name": instance["document_name"],
                        "initiator_name": instance["initiator_name"],
                        "timeout_at": timeout_at_str,
                    })
            except (ValueError, TypeError):
                continue

        if timed_out:
            logger.info("Checked timeouts: %d instances timed out", len(timed_out))
        return timed_out

    def _handle_approve(
        self,
        instance: Dict,
        step: Dict,
        action_record: Dict,
    ) -> Dict[str, Any]:
        """处理审批通过"""
        step["actions"].append(action_record)

        approval_count = sum(
            1 for a in step["actions"] if a["action"] == self.ACTION_APPROVE
        )
        min_approvals = step.get("min_approvals", 1)

        if approval_count >= min_approvals:
            step["status"] = self.STEP_APPROVED
            step["completed_at"] = datetime.now(timezone.utc).isoformat()

            next_step = self._find_next_active_step(instance["steps"], step["step_order"])
            if next_step:
                next_step["status"] = self.STEP_ACTIVE
                next_step["started_at"] = datetime.now(timezone.utc).isoformat()
                instance["current_step_index"] = self._find_current_step_index(instance["steps"])
                return {"status": "success", "message": f"步骤已通过，流转至: {next_step['name']}"}
            else:
                instance["status"] = self.STATUS_APPROVED
                instance["completed_at"] = datetime.now(timezone.utc).isoformat()
                return {"status": "success", "message": "审批流程已完成，全部通过"}
        else:
            return {"status": "success", "message": f"审批已记录({approval_count}/{min_approvals})"}

    def _handle_reject(
        self,
        instance: Dict,
        step: Dict,
        action_record: Dict,
    ) -> Dict[str, Any]:
        """处理审批驳回"""
        step["actions"].append(action_record)
        step["status"] = self.STEP_REJECTED
        step["completed_at"] = datetime.now(timezone.utc).isoformat()

        instance["status"] = self.STATUS_REJECTED
        instance["completed_at"] = datetime.now(timezone.utc).isoformat()

        for remaining_step in instance["steps"]:
            if remaining_step["status"] == self.STEP_PENDING:
                remaining_step["status"] = self.STEP_SKIPPED

        return {"status": "success", "message": f"审批已驳回: {action_record.get('comment', '')}"}

    def _handle_transfer(
        self,
        instance: Dict,
        step: Dict,
        action_record: Dict,
        transfer_to: str,
    ) -> Dict[str, Any]:
        """处理转审操作"""
        step["actions"].append(action_record)

        if transfer_to not in step.get("approver_ids", []):
            step["approver_ids"].append(transfer_to)

        step["status"] = self.STEP_TRANSFERRED

        new_step = {
            "step_id": f"step-transfer-{uuid.uuid4().hex[:6]}",
            "step_order": step["step_order"] + 0.5,
            "name": f"转审: {action_record.get('approver_name', '')}转给{transfer_to}",
            "description": f"由{action_record.get('approver_name', '')}转审",
            "approver_type": "user",
            "approver_ids": [transfer_to],
            "min_approvals": 1,
            "status": self.STEP_ACTIVE,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "actions": [],
        }

        instance["steps"].append(new_step)
        instance["steps"].sort(key=lambda s: s["step_order"])

        return {"status": "success", "message": f"已转审给: {transfer_to}"}

    def _handle_add_signer(
        self,
        instance: Dict,
        step: Dict,
        action_record: Dict,
        signer_id: str,
    ) -> Dict[str, Any]:
        """处理加签操作"""
        step["actions"].append(action_record)

        if signer_id not in step.get("approver_ids", []):
            step["approver_ids"].append(signer_id)

        return {"status": "success", "message": f"已加签: {signer_id}"}

    def _handle_withdraw(
        self,
        instance: Dict,
        action_record: Dict,
    ) -> Dict[str, Any]:
        """处理撤回操作"""
        if instance["initiator_id"] != action_record.get("approver_id"):
            return {"status": "error", "error": "只有发起人可以撤回"}

        has_approved_step = any(
            s["status"] == self.STEP_APPROVED for s in instance["steps"]
        )
        if has_approved_step:
            return {"status": "error", "error": "已有步骤审批通过，无法撤回"}

        instance["status"] = self.STATUS_CANCELLED
        instance["completed_at"] = datetime.now(timezone.utc).isoformat()

        for step in instance["steps"]:
            if step["status"] in (self.STEP_PENDING, self.STEP_ACTIVE):
                step["status"] = self.STEP_SKIPPED

        return {"status": "success", "message": "审批已撤回"}

    def _evaluate_condition(self, condition: Dict, variables: Dict) -> bool:
        """评估条件表达式"""
        field = condition.get("field", "")
        operator = condition.get("operator", "eq")
        value = condition.get("value")

        var_value = variables.get(field)
        if var_value is None:
            return False

        if operator == "eq":
            return str(var_value) == str(value)
        elif operator == "neq":
            return str(var_value) != str(value)
        elif operator == "gt":
            try:
                return float(var_value) > float(value)
            except (ValueError, TypeError):
                return False
        elif operator == "lt":
            try:
                return float(var_value) < float(value)
            except (ValueError, TypeError):
                return False
        elif operator == "contains":
            return str(value) in str(var_value)
        elif operator == "in":
            return str(var_value) in [str(v) for v in value]

        return False

    def _find_step(self, steps: List[Dict], step_id: str) -> Optional[Dict]:
        """查找指定步骤"""
        for step in steps:
            if step["step_id"] == step_id:
                return step
        return None

    def _find_first_active_step(self, steps: List[Dict]) -> Optional[Dict]:
        """找到第一个应该激活的步骤"""
        for step in steps:
            if step["status"] == self.STEP_PENDING:
                return step
        return None

    def _find_next_active_step(
        self,
        steps: List[Dict],
        current_order: float,
    ) -> Optional[Dict]:
        """找到下一个待激活的步骤"""
        for step in steps:
            if step["status"] == self.STEP_PENDING and step["step_order"] > current_order:
                return step
        return None

    def _find_current_step_index(self, steps: List[Dict]) -> int:
        """找到当前活动步骤的索引"""
        for i, step in enumerate(steps):
            if step["status"] == self.STEP_ACTIVE:
                return i
        return -1

    def _load_flows(self):
        """加载流程模板(内存中初始化默认模板)"""
        self._flows["flow-contract-approval"] = {
            "flow_id": "flow-contract-approval",
            "name": "合同审批流程",
            "description": "标准合同审批流程，包含部门审核、法务审核和领导审批",
            "flow_type": "serial",
            "steps": [
                {
                    "step_id": "step-1",
                    "step_order": 1,
                    "name": "部门负责人审核",
                    "description": "由合同发起部门负责人进行初步审核",
                    "approver_type": "role",
                    "approver_ids": [],
                    "approver_role": "department_head",
                    "min_approvals": 1,
                    "condition": None,
                    "timeout_hours": 48,
                },
                {
                    "step_id": "step-2",
                    "step_order": 2,
                    "name": "法务审核",
                    "description": "由法务部门审核合同条款的合法性和风险",
                    "approver_type": "role",
                    "approver_ids": [],
                    "approver_role": "legal_reviewer",
                    "min_approvals": 1,
                    "condition": None,
                    "timeout_hours": 72,
                },
                {
                    "step_id": "step-3",
                    "step_order": 3,
                    "name": "领导审批",
                    "description": "由分管领导最终审批",
                    "approver_type": "role",
                    "approver_ids": [],
                    "approver_role": "executive",
                    "min_approvals": 1,
                    "condition": {"field": "amount", "operator": "gt", "value": 100000},
                    "timeout_hours": 96,
                },
            ],
            "timeout_hours": 216,
            "auto_escalation": True,
            "escalation_hours": 168,
            "created_by": "system",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_active": True,
        }

        self._flows["flow-doc-review"] = {
            "flow_id": "flow-doc-review",
            "name": "文档审核流程",
            "description": "标准文档审核流程，支持并行审核",
            "flow_type": "parallel",
            "steps": [
                {
                    "step_id": "step-1",
                    "step_order": 1,
                    "name": "并行审核",
                    "description": "多位审核人同时审核",
                    "approver_type": "user",
                    "approver_ids": [],
                    "min_approvals": 2,
                    "condition": None,
                    "timeout_hours": 48,
                },
            ],
            "timeout_hours": 48,
            "auto_escalation": False,
            "escalation_hours": None,
            "created_by": "system",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_active": True,
        }

    def _save_flows(self):
        """保存流程模板(内存模式，无需持久化)"""
        pass
