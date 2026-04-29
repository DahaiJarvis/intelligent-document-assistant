"""
临床试验合规引擎

基于"规则引擎 + LLM推理"双层架构，对临床试验文档进行合规性检查，
支持FDA 21 CFR Part 11和NMPA GCP两大合规框架。

核心设计理念：
1. 规则引擎先行：基于合规规则库进行确定性检查
2. LLM推理补充：对规则无法覆盖的语义性合规问题进行推理检测
3. 双框架支持：同时支持FDA和NMPA两大合规框架
4. 问题分级：严重/一般/提示三级分类，优先处理严重合规问题

合规检查流程：
1. 文档分类 -> 2. 合规框架选择 -> 3. 规则检查 -> 4. LLM补充检查 -> 5. 结果汇总

验收标准：
- FDA/NMPA合规检查覆盖率>80%
"""

import json
import re
import time
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class ClinicalCompliance(SingletonService):
    """
    临床试验合规引擎

    采用规则引擎+LLM推理双层架构：
    - 第一层：规则引擎基于合规规则库进行确定性检查
    - 第二层：LLM对规则无法覆盖的语义性合规问题进行推理检测

    合规检查结果包含：
    - 合规问题清单（含严重程度/规则依据/修改建议）
    - 合规覆盖率评估
    - 合规等级评定
    """

    SEVERITY_HIGH = "high"
    SEVERITY_MEDIUM = "medium"
    SEVERITY_LOW = "low"

    def initialize(self):
        from app.core.medical_ontology import MedicalOntology
        self._ontology = MedicalOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("ClinicalCompliance initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for clinical compliance: %s", str(e))
            self._llm_client = None

    def check_compliance(
        self,
        text: str,
        framework: Optional[str] = None,
        doc_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        对临床试验文档进行合规性检查

        Args:
            text: 临床试验文档文本
            framework: 合规框架(FDA_21_CFR_Part11/NMPA_GCP)，为None时检查全部
            doc_type: 文档类型(protocol/consent_form/crf/safety_report/monitoring_report)，
                      为None时自动分类

        Returns:
            合规检查结果
        """
        start_time = time.time()

        if not text or not text.strip():
            return {
                "status": "error",
                "error": "文档文本为空",
                "issues": [],
                "summary": {},
            }

        if doc_type is None:
            doc_type = self._classify_doc_type(text)

        if framework is None:
            frameworks = list(self._ontology.get_compliance_frameworks().keys())
        else:
            frameworks = [framework]

        all_issues = []

        for fw in frameworks:
            fw_issues = self._check_framework_rules(text, fw, doc_type)
            all_issues.extend(fw_issues)

        llm_issues = self._llm_compliance_check(text, frameworks, doc_type)
        if llm_issues:
            all_issues.extend(llm_issues)

        summary = self._generate_summary(all_issues, frameworks)

        result = {
            "status": "success",
            "frameworks": frameworks,
            "framework_labels": {
                fw: self._ontology.get_compliance_frameworks().get(fw, fw)
                for fw in frameworks
            },
            "doc_type": doc_type,
            "doc_type_label": self._get_doc_type_label(doc_type),
            "issues": all_issues,
            "summary": summary,
            "check_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Clinical compliance check completed: frameworks=%s, doc_type=%s, issues=%d",
            frameworks, doc_type, len(all_issues),
        )
        return result

    def _classify_doc_type(self, text: str) -> str:
        """
        自动分类临床试验文档类型

        Args:
            text: 文档文本

        Returns:
            文档类型
        """
        type_keywords = {
            "protocol": ["试验方案", "临床方案", "研究方案", "方案编号", "protocol"],
            "consent_form": ["知情同意书", "知情同意", "受试者同意", "informed consent"],
            "crf": ["病例报告表", "CRF", "数据采集", "case report form"],
            "safety_report": ["不良事件", "严重不良事件", "SAE", "安全报告", "safety report"],
            "monitoring_report": ["监查报告", "稽查报告", "monitoring report", "audit report"],
        }

        best_type = "protocol"
        best_score = 0

        for doc_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw.lower() in text.lower())
            if score > best_score:
                best_score = score
                best_type = doc_type

        return best_type

    def _get_doc_type_label(self, doc_type: str) -> str:
        """获取文档类型标签"""
        labels = {
            "protocol": "临床试验方案",
            "consent_form": "知情同意书",
            "crf": "病例报告表",
            "safety_report": "安全性报告",
            "monitoring_report": "监查/稽查报告",
        }
        return labels.get(doc_type, "其他")

    def _check_framework_rules(
        self,
        text: str,
        framework: str,
        doc_type: str,
    ) -> List[Dict[str, Any]]:
        """
        基于规则引擎检查合规性

        Args:
            text: 文档文本
            framework: 合规框架
            doc_type: 文档类型

        Returns:
            合规问题列表
        """
        issues = []
        fw_rules = self._ontology.get_compliance_rules(framework)

        if not fw_rules:
            return issues

        for rule in fw_rules.get("rules", []):
            rule_id = rule["rule_id"]
            category = rule["category"]
            severity = rule["severity"]
            name = rule["name"]
            description = rule["description"]
            check_points = rule.get("check_points", [])

            applicable = self._is_rule_applicable(rule_id, doc_type, framework)
            if not applicable:
                continue

            check_result = self._apply_rule_check(text, rule_id, category, check_points)

            if not check_result["passed"]:
                failed_points = check_result.get("failed_points", [])
                issues.append(self._create_issue(
                    rule_id=rule_id,
                    framework=framework,
                    framework_label=fw_rules["label"],
                    category=category,
                    severity=severity,
                    title=f"[{fw_rules['label']}] {name}",
                    description=description,
                    suggestion=self._generate_suggestion(rule_id, failed_points),
                    failed_points=failed_points,
                ))

        return issues

    def _is_rule_applicable(self, rule_id: str, doc_type: str, framework: str) -> bool:
        """
        判断规则是否适用于当前文档类型

        Args:
            rule_id: 规则ID
            doc_type: 文档类型
            framework: 合规框架

        Returns:
            是否适用
        """
        applicability = {
            "FDA_001": ["protocol", "consent_form", "crf", "safety_report", "monitoring_report"],
            "FDA_002": ["protocol", "crf", "safety_report", "monitoring_report"],
            "FDA_003": ["protocol", "crf", "safety_report"],
            "FDA_004": ["crf", "safety_report"],
            "FDA_005": ["protocol", "crf"],
            "NMPA_001": ["consent_form", "protocol"],
            "NMPA_002": ["protocol"],
            "NMPA_003": ["safety_report", "crf"],
            "NMPA_004": ["protocol", "crf", "monitoring_report"],
            "NMPA_005": ["protocol", "monitoring_report"],
            "NMPA_006": ["crf", "safety_report", "monitoring_report"],
            "NMPA_007": ["protocol", "monitoring_report"],
            "NMPA_008": ["consent_form", "crf", "safety_report"],
        }

        applicable_docs = applicability.get(rule_id, [])
        return doc_type in applicable_docs

    def _apply_rule_check(
        self,
        text: str,
        rule_id: str,
        category: str,
        check_points: List[str],
    ) -> Dict[str, Any]:
        """
        应用规则检查

        Args:
            text: 文档文本
            rule_id: 规则ID
            category: 规则类别
            check_points: 检查要点

        Returns:
            检查结果
        """
        failed_points = []

        if rule_id == "FDA_001":
            if not self._check_electronic_signature(text):
                failed_points.append("电子签名是否存在")

        elif rule_id == "FDA_002":
            if not self._check_audit_trail(text):
                failed_points.append("审计追踪是否启用")

        elif rule_id == "FDA_003":
            if not self._check_access_control(text):
                failed_points.append("用户认证机制")

        elif rule_id == "FDA_004":
            if not self._check_data_integrity(text):
                failed_points.append("数据校验机制")

        elif rule_id == "FDA_005":
            if not self._check_system_validation(text):
                failed_points.append("验证文档是否完整")

        elif rule_id == "NMPA_001":
            if not self._check_informed_consent(text):
                failed_points.append("知情同意书是否存在")

        elif rule_id == "NMPA_002":
            if not self._check_ethics_approval(text):
                failed_points.append("伦理批件是否存在")

        elif rule_id == "NMPA_003":
            if not self._check_adverse_event(text):
                failed_points.append("不良事件记录是否完整")

        elif rule_id == "NMPA_004":
            if not self._check_protocol_compliance(text):
                failed_points.append("方案偏离是否记录")

        elif rule_id == "NMPA_005":
            if not self._check_drug_management(text):
                failed_points.append("药品接收记录是否完整")

        elif rule_id == "NMPA_006":
            if not self._check_data_management(text):
                failed_points.append("CRF填写是否及时")

        elif rule_id == "NMPA_007":
            if not self._check_investigator_qualification(text):
                failed_points.append("研究者简历是否更新")

        elif rule_id == "NMPA_008":
            if not self._check_privacy_protection(text):
                failed_points.append("是否使用受试者编号代替姓名")

        return {
            "passed": len(failed_points) == 0,
            "failed_points": failed_points,
        }

    def _check_electronic_signature(self, text: str) -> bool:
        """检查电子签名"""
        patterns = [
            r'电子签名', r'数字签名', r'电子签章',
            r'签名[：:]', r'签章[：:]',
            r'(?:研究者|医师|审核人).{0,5}签名',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_audit_trail(self, text: str) -> bool:
        """检查审计追踪"""
        patterns = [
            r'审计追踪', r'操作日志', r'修改记录',
            r'变更记录', r'审计日志',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_access_control(self, text: str) -> bool:
        """检查访问控制"""
        patterns = [
            r'访问控制', r'权限管理', r'用户认证',
            r'登录验证', r'密码策略',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_data_integrity(self, text: str) -> bool:
        """检查数据完整性"""
        patterns = [
            r'数据完整性', r'数据校验', r'数据验证',
            r'备份策略', r'数据加密',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_system_validation(self, text: str) -> bool:
        """检查系统验证"""
        patterns = [
            r'系统验证', r'验证报告', r'验证文档',
            r'IQ|OQ|PQ', r'安装确认|运行确认|性能确认',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_informed_consent(self, text: str) -> bool:
        """检查知情同意书"""
        patterns = [
            r'知情同意书', r'受试者签名', r'受试者同意',
            r'签署日期', r'知情同意版本',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_ethics_approval(self, text: str) -> bool:
        """检查伦理委员会批准"""
        patterns = [
            r'伦理委员会', r'伦理批件', r'伦理审查',
            r'伦理批准', r'IRB',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_adverse_event(self, text: str) -> bool:
        """检查不良事件记录"""
        patterns = [
            r'不良事件', r'AE', r'严重不良事件', r'SAE',
            r'因果关系', r'不良反应',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_protocol_compliance(self, text: str) -> bool:
        """检查方案依从性"""
        patterns = [
            r'方案偏离', r'方案修正', r'方案依从',
            r'偏离记录', r'修正方案',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_drug_management(self, text: str) -> bool:
        """检查试验药品管理"""
        patterns = [
            r'药品接收', r'药品储存', r'药品分发',
            r'药品回收', r'药品管理', r'药品库存',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_data_management(self, text: str) -> bool:
        """检查数据管理"""
        patterns = [
            r'数据管理', r'CRF填写', r'数据录入',
            r'数据核查', r'源数据核查', r'SDV',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_investigator_qualification(self, text: str) -> bool:
        """检查研究者资质"""
        patterns = [
            r'研究者简历', r'GCP培训', r'授权分工',
            r'研究者资质', r'CV',
        ]
        return any(re.search(p, text) for p in patterns)

    def _check_privacy_protection(self, text: str) -> bool:
        """检查受试者隐私保护"""
        patterns = [
            r'受试者编号', r'隐私保护', r'数据脱敏',
            r'匿名化', r'受试者编码',
        ]
        return any(re.search(p, text) for p in patterns)

    def _llm_compliance_check(
        self,
        text: str,
        frameworks: List[str],
        doc_type: str,
    ) -> List[Dict[str, Any]]:
        """
        LLM补充合规检查

        Args:
            text: 文档文本
            frameworks: 合规框架列表
            doc_type: 文档类型

        Returns:
            LLM检测到的合规问题列表
        """
        if not self._llm_client:
            return []

        try:
            framework_labels = [
                self._ontology.get_compliance_frameworks().get(fw, fw)
                for fw in frameworks
            ]

            prompt = f"""请对以下临床试验文档进行合规性检查，检查框架为：{"、".join(framework_labels)}
文档类型：{self._get_doc_type_label(doc_type)}

文档内容：
{text[:3000]}

请检查是否存在以下合规问题：
1. 必要要素缺失（如知情同意书缺少必要条款）
2. 逻辑矛盾（如日期前后矛盾）
3. 数据不一致（如不同位置数据不匹配）
4. 流程缺失（如缺少必要的审批环节）
5. 格式不规范（如签名/日期格式问题）

请以JSON格式返回检测结果，格式如下：
{{
    "issues": [
        {{
            "title": "问题描述",
            "description": "详细说明",
            "suggestion": "修改建议",
            "severity": "high/medium/low",
            "framework": "FDA_21_CFR_Part11或NMPA_GCP",
            "category": "问题类别"
        }}
    ]
}}

如无问题，返回空列表。仅返回JSON，不要其他内容。"""

            response = self._llm_client.generate(prompt)
            if not response:
                return []

            result = json.loads(response)
            llm_issues = []

            for item in result.get("issues", []):
                llm_issues.append(self._create_issue(
                    rule_id="LLM_CHECK",
                    framework=item.get("framework", frameworks[0] if frameworks else ""),
                    framework_label=self._ontology.get_compliance_frameworks().get(
                        item.get("framework", ""), ""
                    ),
                    category=item.get("category", "semantic"),
                    severity=item.get("severity", self.SEVERITY_MEDIUM),
                    title=item.get("title", ""),
                    description=item.get("description", ""),
                    suggestion=item.get("suggestion", ""),
                ))

            return llm_issues

        except Exception as e:
            logger.warning("LLM compliance check failed: %s", str(e))
            return []

    def _create_issue(
        self,
        rule_id: str,
        framework: str,
        framework_label: str,
        category: str,
        severity: str,
        title: str,
        description: str,
        suggestion: str,
        failed_points: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """创建合规问题项"""
        return {
            "rule_id": rule_id,
            "framework": framework,
            "framework_label": framework_label,
            "category": category,
            "severity": severity,
            "severity_label": {"high": "严重", "medium": "一般", "low": "提示"}.get(severity, "未知"),
            "title": title,
            "description": description,
            "suggestion": suggestion,
            "failed_points": failed_points or [],
        }

    def _generate_suggestion(self, rule_id: str, failed_points: List[str]) -> str:
        """生成修改建议"""
        suggestions = {
            "FDA_001": "请添加电子签名相关内容，确保签名者身份可验证且包含时间戳",
            "FDA_002": "请启用审计追踪功能，记录所有对电子记录的操作",
            "FDA_003": "请建立访问控制机制，确保只有授权人员可访问电子记录",
            "FDA_004": "请建立数据完整性保障机制，包括数据校验、备份和加密",
            "FDA_005": "请完成系统验证，包括IQ/OQ/PQ验证并保留验证文档",
            "NMPA_001": "请确保知情同意书包含必要条款，受试者签署日期在筛选前",
            "NMPA_002": "请确保伦理委员会批准文件完整，批准日期在首例入组前",
            "NMPA_003": "请确保不良事件记录完整，严重不良事件及时报告",
            "NMPA_004": "请确保方案偏离有记录，修正方案经伦理批准",
            "NMPA_005": "请确保试验药品接收/储存/分发/回收记录完整",
            "NMPA_006": "请确保CRF填写及时，数据修改有审计追踪",
            "NMPA_007": "请确保研究者简历更新，GCP培训证书有效",
            "NMPA_008": "请使用受试者编号代替姓名，确保数据传输加密",
        }
        base_suggestion = suggestions.get(rule_id, "请补充相关合规内容")
        if failed_points:
            return f"{base_suggestion}。未通过检查项：{'、'.join(failed_points)}"
        return base_suggestion

    def _generate_summary(
        self,
        issues: List[Dict[str, Any]],
        frameworks: List[str],
    ) -> Dict[str, Any]:
        """生成合规检查摘要"""
        high_count = sum(1 for i in issues if i["severity"] == self.SEVERITY_HIGH)
        medium_count = sum(1 for i in issues if i["severity"] == self.SEVERITY_MEDIUM)
        low_count = sum(1 for i in issues if i["severity"] == self.SEVERITY_LOW)

        all_rules = self._ontology.get_all_compliance_rules_flat()
        applicable_rules = [
            r for r in all_rules if r["framework"] in frameworks
        ]
        total_rules = len(applicable_rules)
        checked_rules = set(i["rule_id"] for i in issues if i["rule_id"] != "LLM_CHECK")
        passed_rules = total_rules - len(checked_rules)
        coverage_rate = round(passed_rules / total_rules, 4) if total_rules > 0 else 1.0

        if high_count > 0:
            compliance_level = "non_compliant"
            compliance_label = "不合规"
        elif medium_count > 2:
            compliance_level = "partially_compliant"
            compliance_label = "部分合规"
        elif medium_count > 0 or low_count > 0:
            compliance_level = "mostly_compliant"
            compliance_label = "基本合规"
        else:
            compliance_level = "compliant"
            compliance_label = "合规"

        framework_summary = {}
        for fw in frameworks:
            fw_issues = [i for i in issues if i.get("framework") == fw]
            fw_label = self._ontology.get_compliance_frameworks().get(fw, fw)
            fw_rules = [r for r in all_rules if r["framework"] == fw]
            fw_checked = set(i["rule_id"] for i in fw_issues if i["rule_id"] != "LLM_CHECK")
            fw_passed = len(fw_rules) - len(fw_checked)
            fw_rate = round(fw_passed / len(fw_rules), 4) if fw_rules else 1.0

            framework_summary[fw] = {
                "label": fw_label,
                "total_rules": len(fw_rules),
                "passed_rules": fw_passed,
                "failed_rules": len(fw_checked),
                "coverage_rate": fw_rate,
                "high_count": sum(1 for i in fw_issues if i["severity"] == self.SEVERITY_HIGH),
                "medium_count": sum(1 for i in fw_issues if i["severity"] == self.SEVERITY_MEDIUM),
                "low_count": sum(1 for i in fw_issues if i["severity"] == self.SEVERITY_LOW),
            }

        return {
            "total_issues": len(issues),
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
            "total_rules": total_rules,
            "passed_rules": passed_rules,
            "failed_rules": len(checked_rules),
            "coverage_rate": coverage_rate,
            "compliance_level": compliance_level,
            "compliance_label": compliance_label,
            "frameworks": framework_summary,
        }

    def get_frameworks(self) -> Dict[str, str]:
        """获取支持的合规框架"""
        return self._ontology.get_compliance_frameworks()

    def get_doc_types(self) -> Dict[str, str]:
        """获取支持的文档类型"""
        return {
            "protocol": "临床试验方案",
            "consent_form": "知情同意书",
            "crf": "病例报告表",
            "safety_report": "安全性报告",
            "monitoring_report": "监查/稽查报告",
        }
