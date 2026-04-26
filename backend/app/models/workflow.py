"""
工作流模型 - 定义工作流及其节点的数据结构

工作流编排核心概念：
    Workflow: 工作流定义，包含多个节点和连接
    WorkflowNode: 工作流节点，代表一个处理步骤
    WorkflowEdge: 节点间的连接，定义数据流向

支持的节点类型：
    - llm: LLM调用节点
    - retrieval: 知识检索节点
    - condition: 条件分支节点
    - transform: 数据转换节点
    - start: 起始节点
    - end: 结束节点
"""

import uuid
from datetime import datetime, timezone

from app.extensions import db


class Workflow(db.Model):
    """工作流定义表"""

    __tablename__ = "workflows"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, default="")
    graph_data = db.Column(db.Text, default="{}")
    is_active = db.Column(db.Boolean, default=True)
    version = db.Column(db.Integer, default=1)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    creator = db.relationship("User", backref=db.backref("workflows", lazy="dynamic"))

    def to_dict(self):
        import json

        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "graph_data": json.loads(self.graph_data) if self.graph_data else {},
            "is_active": self.is_active,
            "version": self.version,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class WorkflowExecution(db.Model):
    """工作流执行记录表"""

    __tablename__ = "workflow_executions"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workflow_id = db.Column(
        db.String(36), db.ForeignKey("workflows.id"), nullable=False
    )
    status = db.Column(db.String(20), default="pending")
    input_data = db.Column(db.Text, default="{}")
    output_data = db.Column(db.Text, default="{}")
    execution_log = db.Column(db.Text, default="[]")
    error_message = db.Column(db.Text, default="")
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )

    workflow = db.relationship("Workflow", backref=db.backref("executions", lazy="dynamic"))

    def to_dict(self):
        import json

        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "status": self.status,
            "input_data": json.loads(self.input_data) if self.input_data else {},
            "output_data": json.loads(self.output_data) if self.output_data else {},
            "execution_log": json.loads(self.execution_log) if self.execution_log else [],
            "error_message": self.error_message,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
