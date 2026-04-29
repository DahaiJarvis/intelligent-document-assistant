"""
文档合规审计引擎

实现文档内容的自动合规检查和合规报告生成，支持：
1. PII合规检查：检测文档中的个人身份信息泄露风险
2. 行业合规检查：基于行业合规规则库进行合规性审查
3. 合规报告生成：生成结构化合规审计报告
4. 合规评分：对文档合规性进行量化评分

技术指标：
- 合规检查覆盖率>95%
- 误报率<10%
"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.compliance_rules import ComplianceRuleManager
from app.core.pii_detector import PIIDetector
from app.utils.logger import logger


class ComplianceAuditor:
    """
    文档合规审计引擎

    审计流程：
    1. PII合规检查：识别文档中的PII信息，评估泄露风险
    2. 行业合规检查：基于规则库检查文档内容合规性
    3. 综合评估：汇总所有检查结果，生成合规评分
    4. 报告生成：输出结构化合规审计报告
    """

    SEVERITY_SCORES = {"high": 10, "medium": 5, "low": 2}
    COMPLIANCE_LEVELS = {
        (0, 20): "严重不合规",
        (20, 40): "不合规",
        (40, 60): "部分合规",
        (60, 80): "基本合规",
        (80, 101): "完全合规",
    }

    def __init__(self):
        self._pii_detector = PIIDetector()
        self._rule_manager = ComplianceRuleManager()
        logger.info("ComplianceAuditor initialized")

    def audit_document(
        self,
        text: str,
        industry: str = "general",
        document_type: Optional[str] = None,
        custom_rule_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        对文档进行合规审计

        Args:
            text: 文档文本内容
            industry: 行业类型(finance/legal/general)
            document_type: 文档类型(如contract/report/memo等)
            custom_rule_ids: 自定义检查规则ID列表

        Returns:
            合规审计报告
        """
        audit_id = f"AUDIT-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        start_time = datetime.now(timezone.utc)

        pii_result = self._check_pii_compliance(text)

        rule_result = self._check_rule_compliance(text, industry, custom_rule_ids)

        doc_type_result = self._check_document_type_compliance(text, document_type, industry)

        all_issues = pii_result["issues"] + rule_result["issues"] + doc_type_result["issues"]

        score = self._calculate_compliance_score(all_issues)

        compliance_level = self._get_compliance_level(score)

        end_time = datetime.now(timezone.utc)

        report = {
            "audit_id": audit_id,
            "audit_time": start_time.isoformat(),
            "audit_duration_ms": int((end_time - start_time).total_seconds() * 1000),
            "industry": industry,
            "document_type": document_type,
            "text_length": len(text),
            "compliance_score": score,
            "compliance_level": compliance_level,
            "is_compliant": score >= 80,
            "total_issues": len(all_issues),
            "issue_summary": self._summarize_issues(all_issues),
            "pii_check": pii_result,
            "rule_check": rule_result,
            "document_type_check": doc_type_result,
            "recommendations": self._generate_recommendations(all_issues, score),
        }

        logger.info(
            "Compliance audit completed: %s, score=%.1f, level=%s, issues=%d",
            audit_id, score, compliance_level, len(all_issues),
        )

        return report

    def _check_pii_compliance(self, text: str) -> Dict[str, Any]:
        """PII合规检查"""
        detect_result = self._pii_detector.detect(text)

        issues = []
        pii_items = detect_result.get("pii_items", [])

        for item in pii_items:
            pii_type = item["pii_type"]
            risk_level = item.get("risk_level", "medium")

            issue_severity = "high" if risk_level == "high" else "medium"
            if pii_type in ["id_card", "bank_card"]:
                issue_severity = "high"

            issues.append({
                "issue_type": "pii_exposure",
                "rule_id": f"PII-{pii_type.upper()}",
                "severity": issue_severity,
                "description": f"文档中包含{item.get('pii_label', pii_type)}：{self._mask_pii_value(item['value'], pii_type)}",
                "pii_type": pii_type,
                "risk_level": risk_level,
                "confidence": item.get("confidence", 0.0),
                "location": {"start": item["start"], "end": item["end"]},
                "suggestion": f"建议对{item.get('pii_label', pii_type)}进行脱敏处理",
            })

        return {
            "issues": issues,
            "pii_count": len(pii_items),
            "pii_summary": detect_result.get("summary", {}),
        }

    @staticmethod
    def _mask_pii_value(value: str, pii_type: str) -> str:
        """对PII值进行脱敏显示"""
        if pii_type in ["id_card", "bank_card", "phone"]:
            if len(value) > 7:
                return value[:3] + "****" + value[-4:]
        elif pii_type == "email":
            if "@" in value:
                local, domain = value.rsplit("@", 1)
                return local[:1] + "***@" + domain
        elif pii_type == "name":
            return value[0] + "**"
        return value[:2] + "***"

    def _check_rule_compliance(
        self,
        text: str,
        industry: str,
        custom_rule_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """基于规则库的合规检查"""
        if custom_rule_ids:
            rules = []
            for rule_id in custom_rule_ids:
                rule = self._rule_manager.get_rule_by_id(rule_id)
                if rule:
                    rules.append(rule)
        else:
            rules = self._rule_manager.get_rules_by_industry(industry)

        issues = []
        checked_count = 0
        matched_count = 0

        for rule in rules:
            checked_count += 1
            is_matched = False

            check_keywords = rule.get("check_keywords", [])
            matched_keywords = []

            for keyword in check_keywords:
                if keyword in text:
                    is_matched = True
                    matched_keywords.append(keyword)

            if is_matched:
                matched_count += 1
                issues.append({
                    "issue_type": "rule_compliance",
                    "rule_id": rule["rule_id"],
                    "severity": rule.get("severity", "medium"),
                    "description": f"合规规则[{rule['name']}]：{rule['description']}",
                    "category": rule.get("category", ""),
                    "sub_category": rule.get("sub_category", ""),
                    "legal_basis": rule.get("legal_basis", ""),
                    "matched_keywords": matched_keywords,
                    "suggestion": f"请确认是否符合{rule['name']}要求（依据：{rule.get('legal_basis', '相关法规')}）",
                })

        return {
            "issues": issues,
            "checked_rules": checked_count,
            "matched_rules": matched_count,
            "match_rate": matched_count / checked_count if checked_count > 0 else 0,
        }

    def _check_document_type_compliance(
        self,
        text: str,
        document_type: Optional[str],
        industry: str,
    ) -> Dict[str, Any]:
        """基于文档类型的专项合规检查"""
        issues = []

        if document_type == "contract":
            issues.extend(self._check_contract_compliance(text))
        elif document_type == "financial_report":
            issues.extend(self._check_financial_report_compliance(text))
        elif document_type == "employment":
            issues.extend(self._check_employment_compliance(text))

        return {
            "issues": issues,
            "document_type": document_type,
            "type_specific_issues": len(issues),
        }

    def _check_contract_compliance(self, text: str) -> List[Dict[str, Any]]:
        """合同类文档专项检查"""
        issues = []

        required_elements = [
            ("当事人信息", ["甲方", "乙方", "委托方", "受托方", "出租方", "承租方", "买方", "卖方"]),
            ("合同标的", ["标的", "合同标的", "交易标的", "服务内容"]),
            ("合同金额", ["金额", "总价", "合同金额", "价款", "费用"]),
            ("签署日期", ["签署日期", "签订日期", "生效日期", "日期"]),
            ("违约责任", ["违约", "违约责任", "违约金", "赔偿"]),
        ]

        for element_name, keywords in required_elements:
            found = any(kw in text for kw in keywords)
            if not found:
                issues.append({
                    "issue_type": "document_completeness",
                    "rule_id": f"CONTRACT-{element_name}",
                    "severity": "medium",
                    "description": f"合同文档缺少必要元素：{element_name}",
                    "category": "contract",
                    "sub_category": "completeness",
                    "suggestion": f"建议补充{element_name}相关条款",
                })

        return issues

    def _check_financial_report_compliance(self, text: str) -> List[Dict[str, Any]]:
        """财务报告类文档专项检查"""
        issues = []

        if "审计意见" not in text and "审计报告" not in text:
            issues.append({
                "issue_type": "document_completeness",
                "rule_id": "FINREPORT-AUDIT_OPINION",
                "severity": "high",
                "description": "财务报告缺少审计意见",
                "category": "financial_report",
                "sub_category": "completeness",
                "suggestion": "建议补充审计意见",
            })

        if "资产负债表" not in text and "利润表" not in text and "现金流量表" not in text:
            issues.append({
                "issue_type": "document_completeness",
                "rule_id": "FINREPORT-FINANCIAL_STATEMENTS",
                "severity": "medium",
                "description": "财务报告缺少核心财务报表",
                "category": "financial_report",
                "sub_category": "completeness",
                "suggestion": "建议补充资产负债表、利润表或现金流量表",
            })

        return issues

    def _check_employment_compliance(self, text: str) -> List[Dict[str, Any]]:
        """劳动合同类文档专项检查"""
        issues = []

        required_elements = [
            ("合同期限", ["合同期限", "期限", "有效期"]),
            ("工作内容", ["工作内容", "岗位", "职责"]),
            ("劳动报酬", ["劳动报酬", "工资", "薪资", "薪酬"]),
            ("社会保险", ["社会保险", "社保", "五险一金"]),
            ("工作时间", ["工作时间", "工时", "作息"]),
        ]

        for element_name, keywords in required_elements:
            found = any(kw in text for kw in keywords)
            if not found:
                issues.append({
                    "issue_type": "document_completeness",
                    "rule_id": f"EMPLOYMENT-{element_name}",
                    "severity": "high",
                    "description": f"劳动合同缺少必要条款：{element_name}",
                    "category": "labor",
                    "sub_category": "completeness",
                    "legal_basis": "《劳动合同法》第17条",
                    "suggestion": f"根据《劳动合同法》第17条，建议补充{element_name}条款",
                })

        return issues

    def _calculate_compliance_score(self, issues: List[Dict[str, Any]]) -> float:
        """计算合规评分（0-100分）"""
        if not issues:
            return 100.0

        total_deduction = 0.0
        for issue in issues:
            severity = issue.get("severity", "medium")
            deduction = self.SEVERITY_SCORES.get(severity, 5)

            if issue.get("issue_type") == "pii_exposure":
                confidence = issue.get("confidence", 0.5)
                deduction = deduction * confidence

            total_deduction += deduction

        score = max(0, 100 - total_deduction)
        return round(score, 1)

    def _get_compliance_level(self, score: float) -> str:
        """获取合规等级"""
        for (low, high), level in self.COMPLIANCE_LEVELS.items():
            if low <= score < high:
                return level
        return "完全合规"

    def _summarize_issues(self, issues: List[Dict[str, Any]]) -> Dict[str, Any]:
        """汇总问题统计"""
        severity_counts = {"high": 0, "medium": 0, "low": 0}
        type_counts = {}

        for issue in issues:
            severity = issue.get("severity", "medium")
            severity_counts[severity] = severity_counts.get(severity, 0) + 1

            issue_type = issue.get("issue_type", "unknown")
            type_counts[issue_type] = type_counts.get(issue_type, 0) + 1

        return {
            "severity_counts": severity_counts,
            "type_counts": type_counts,
            "high_risk_count": severity_counts.get("high", 0),
        }

    def _generate_recommendations(
        self,
        issues: List[Dict[str, Any]],
        score: float,
    ) -> List[Dict[str, Any]]:
        """生成合规建议"""
        recommendations = []

        pii_issues = [i for i in issues if i.get("issue_type") == "pii_exposure"]
        if pii_issues:
            pii_types = set(i.get("pii_type", "") for i in pii_issues)
            recommendations.append({
                "priority": "high",
                "category": "pii_protection",
                "title": "个人身份信息脱敏",
                "description": f"文档中包含{len(pii_issues)}处个人身份信息（类型：{', '.join(pii_types)}），建议进行脱敏处理",
                "action": "使用数据脱敏功能对PII信息进行掩码或替换处理",
            })

        high_issues = [i for i in issues if i.get("severity") == "high" and i.get("issue_type") != "pii_exposure"]
        if high_issues:
            categories = set(i.get("category", "") for i in high_issues)
            recommendations.append({
                "priority": "high",
                "category": "rule_compliance",
                "title": "高风险合规问题整改",
                "description": f"发现{len(high_issues)}个高风险合规问题（类别：{', '.join(categories)}），需优先整改",
                "action": "逐一核查高风险合规问题，确保符合相关法规要求",
            })

        completeness_issues = [i for i in issues if i.get("issue_type") == "document_completeness"]
        if completeness_issues:
            missing_elements = [i.get("description", "") for i in completeness_issues]
            recommendations.append({
                "priority": "medium",
                "category": "document_completeness",
                "title": "文档完整性补充",
                "description": f"文档缺少{len(completeness_issues)}个必要元素",
                "action": "补充缺失的文档元素：" + "; ".join(missing_elements),
            })

        if score >= 80:
            recommendations.append({
                "priority": "low",
                "category": "general",
                "title": "持续合规监控",
                "description": "文档合规性良好，建议建立持续合规监控机制",
                "action": "定期进行合规审计，确保文档持续符合合规要求",
            })

        return recommendations

    def get_audit_summary(self, reports: List[Dict[str, Any]]) -> Dict[str, Any]:
        """汇总多次审计结果"""
        if not reports:
            return {"total_audits": 0}

        scores = [r.get("compliance_score", 0) for r in reports]
        total_issues = sum(r.get("total_issues", 0) for r in reports)
        compliant_count = sum(1 for r in reports if r.get("is_compliant", False))

        return {
            "total_audits": len(reports),
            "average_score": round(sum(scores) / len(scores), 1),
            "min_score": min(scores),
            "max_score": max(scores),
            "compliant_count": compliant_count,
            "compliant_rate": round(compliant_count / len(reports) * 100, 1),
            "total_issues": total_issues,
            "average_issues": round(total_issues / len(reports), 1),
        }
