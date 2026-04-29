"""
合同风险标注引擎

实现法律合同的风险条款识别和标注，支持：
1. 规则引擎标注：基于风险规则库的确定性风险识别
2. LLM风险推理：基于LLM的模糊性风险推理
3. 缺失条款检测：检测合同中缺失的关键条款
4. 风险等级评估：综合评估合同整体风险等级

技术指标：
- 风险条款标注F1值>85%
"""

import re
from typing import Any, Dict, List, Optional

from app.core.legal_ontology import LegalOntology
from app.services.base import SingletonService
from app.utils.logger import logger


class ContractRiskAnnotator(SingletonService):
    """
    合同风险标注引擎

    采用两层标注策略：
    1. 规则引擎层：基于风险规则库的确定性风险识别，高召回率
    2. LLM推理层：基于LLM的语义风险推理，高精确率
    """

    def initialize(self):
        self._ontology = LegalOntology()
        self._llm_client = None
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception:
            logger.warning("LLMClient not available, LLM-based annotation disabled")
        logger.info("ContractRiskAnnotator initialized")

    def annotate_risks(
        self,
        text: str,
        contract_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        对合同文本进行风险标注

        Args:
            text: 合同文本
            contract_type: 合同类型，为None时自动分类

        Returns:
            标注结果，包含风险条款列表、缺失条款、整体风险评估
        """
        if not text or not text.strip():
            return {"error": "合同文本为空", "risk_items": [], "missing_clauses": [], "summary": {}}

        if contract_type is None:
            classification = self._ontology.classify_contract_type(text)
            contract_type = classification["contract_type"]

        clauses = self._split_clauses(text)

        rule_risks = self._rule_based_annotation(clauses, contract_type)

        missing_clauses = self._detect_missing_clauses(text, contract_type)

        llm_risks = self._llm_based_annotation(text, clauses, contract_type)

        all_risks = self._merge_risks(rule_risks, llm_risks)

        summary = self._generate_risk_summary(all_risks, missing_clauses, contract_type)

        return {
            "contract_type": contract_type,
            "contract_type_label": self._ontology.get_contract_types()
            .get(contract_type, {})
            .get("label", contract_type),
            "clause_count": len(clauses),
            "risk_items": all_risks,
            "missing_clauses": missing_clauses,
            "summary": summary,
        }

    def _split_clauses(self, text: str) -> List[Dict[str, Any]]:
        """将合同文本按条款分割"""
        clauses = []
        pattern = re.compile(
            r"(?:第[一二三四五六七八九十百千]+条|第\d+条|[一二三四五六七八九十]+、|"
            r"\d+\.\s|\d+\.\d+|（[一二三四五六七八九十]+）|"
            r"[\(（]\d+[\)）])",
        )

        matches = list(pattern.finditer(text))
        if not matches:
            paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
            for i, para in enumerate(paragraphs):
                clauses.append({"index": i, "title": f"段落{i+1}", "content": para})
            return clauses

        for i, match in enumerate(matches):
            start = match.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            title = match.group()
            content = text[start:end].strip()
            clauses.append({"index": i, "title": title, "content": content})

        return clauses

    def _rule_based_annotation(
        self,
        clauses: List[Dict[str, Any]],
        contract_type: str,
    ) -> List[Dict[str, Any]]:
        """
        基于规则引擎的风险标注

        通过风险规则库的关键词匹配和逻辑检查识别风险条款。
        """
        risk_items = []
        risk_rules = self._ontology.get_risk_rules(contract_type)

        for clause in clauses:
            content = clause.get("content", "")
            if not content:
                continue

            for rule in risk_rules:
                match_score = self._calculate_rule_match_score(content, rule)
                if match_score >= 0.4:
                    risk_level = rule.get("risk_level", "medium")
                    risk_items.append({
                        "rule_id": rule["rule_id"],
                        "rule_name": rule["name"],
                        "category": rule["category"],
                        "risk_level": risk_level,
                        "risk_label": {"high": "高风险", "medium": "中风险", "low": "低风险"}.get(
                            risk_level, "中风险"
                        ),
                        "clause_title": clause.get("title", ""),
                        "clause_content": content[:200],
                        "match_score": round(match_score, 4),
                        "description": rule.get("description", ""),
                        "legal_basis": rule.get("legal_basis", ""),
                        "suggestion": self._generate_suggestion(rule, content),
                        "source": "rule",
                    })

        return risk_items

    def _calculate_rule_match_score(
        self, content: str, rule: Dict[str, Any]
    ) -> float:
        """计算条款内容与风险规则的匹配度"""
        keywords = rule.get("pattern_keywords", [])
        if not keywords:
            return 0.0

        hit_count = sum(1 for kw in keywords if kw in content)
        hit_ratio = hit_count / len(keywords)

        if hit_ratio == 0:
            return 0.0

        score = hit_ratio

        negative_patterns = {
            "LR001": ["双方违约", "各自承担", "对等"],
            "LR005": ["双方协商", "协商一致", "双方同意"],
            "LR007": ["仅限于", "仅指"],
            "LR012": ["经双方协商", "双方同意", "协商一致"],
        }

        rule_id = rule.get("rule_id", "")
        if rule_id in negative_patterns:
            for neg in negative_patterns[rule_id]:
                if neg in content:
                    score *= 0.5
                    break

        return score

    def _generate_suggestion(
        self, rule: Dict[str, Any], content: str
    ) -> str:
        """根据风险规则生成修改建议"""
        suggestions = {
            "LR001": "建议确保双方违约责任对等，明确各自的违约情形和对应责任",
            "LR002": "建议约定在己方所在地法院管辖，或约定仲裁",
            "LR003": "建议明确约定知识产权的归属、使用和收益分配",
            "LR004": "建议增加保密条款，明确保密范围、期限和违约责任",
            "LR005": "建议确保双方解除权对等，明确解除条件和程序",
            "LR006": "建议确保竞业限制补偿金不低于法定标准（离职前12个月平均工资的30%）",
            "LR007": "建议限缩不可抗力条款范围，仅包含不能预见、不能避免且不能克服的客观情况",
            "LR008": "建议合理设置付款条件和账期，避免过高预付比例或超长账期",
            "LR009": "建议明确验收标准，使验收条件具体可量化",
            "LR010": "建议增加担保条款，确保债权实现有保障",
            "LR011": "建议确保试用期不超过法定上限，试用期工资不低于法定标准",
            "LR012": "建议删除或限制单方变更权条款，核心条款变更需双方协商",
        }
        return suggestions.get(rule.get("rule_id", ""), "建议审查该条款的合理性和公平性")

    def _detect_missing_clauses(
        self, text: str, contract_type: str
    ) -> List[Dict[str, Any]]:
        """检测合同中缺失的关键条款"""
        key_clauses = self._ontology.get_contract_key_clauses(contract_type)
        if not key_clauses:
            return []

        missing = []
        for clause_name in key_clauses:
            found = False
            if clause_name in text:
                found = True

            if not found:
                sub_keywords = [clause_name[i:i+2] for i in range(len(clause_name) - 1) if len(clause_name[i:i+2]) >= 2]
                for kw in sub_keywords:
                    if len(kw) >= 2 and kw in text:
                        found = True
                        break

            if not found:
                risk_focus = self._ontology.get_contract_risk_focus(contract_type)
                risk_level = "medium"
                if any(clause_name in focus or any(kw in focus for kw in clause_name) for focus in risk_focus):
                    risk_level = "high"

                missing.append({
                    "clause_name": clause_name,
                    "risk_category": "missing_clause",
                    "risk_level": risk_level,
                    "risk_label": "高风险" if risk_level == "high" else "缺失条款",
                    "description": f"合同缺少{clause_name}相关条款",
                    "suggestion": f"建议增加{clause_name}条款，明确双方权利义务",
                })

        return missing

    def _llm_based_annotation(
        self,
        text: str,
        clauses: List[Dict[str, Any]],
        contract_type: str,
    ) -> List[Dict[str, Any]]:
        """
        基于LLM的风险推理标注

        对规则引擎无法覆盖的模糊性风险进行语义推理。
        """
        if not self._llm_client or self._llm_client._mock_mode:
            return []

        contract_label = self._ontology.get_contract_types().get(
            contract_type, {}
        ).get("label", contract_type)

        risk_rules = self._ontology.get_risk_rules(contract_type)
        rule_summaries = [f"- {r['name']}: {r['description']}" for r in risk_rules[:5]]

        prompt = f"""请对以下{contract_label}进行风险条款标注。

重点关注以下风险类型：
{chr(10).join(rule_summaries)}

合同文本：
{text[:3000]}

请以JSON格式返回风险条款列表：
[{{"clause_content": "条款内容摘要", "risk_type": "风险类型", "risk_level": "high/medium/low", "description": "风险描述", "legal_basis": "法律依据", "suggestion": "修改建议"}}]"""

        try:
            import json
            response = self._llm_client.chat(prompt)
            result = json.loads(response)
            if isinstance(result, list):
                risk_items = []
                for item in result:
                    risk_level = item.get("risk_level", "medium")
                    risk_items.append({
                        "rule_id": "LLM_ANNOTATION",
                        "rule_name": item.get("risk_type", "LLM风险识别"),
                        "category": "llm_risk",
                        "risk_level": risk_level,
                        "risk_label": {"high": "高风险", "medium": "中风险", "low": "低风险"}.get(
                            risk_level, "中风险"
                        ),
                        "clause_content": item.get("clause_content", ""),
                        "description": item.get("description", ""),
                        "legal_basis": item.get("legal_basis", ""),
                        "suggestion": item.get("suggestion", ""),
                        "source": "llm",
                    })
                return risk_items
        except Exception as e:
            logger.warning("LLM-based annotation failed: %s", str(e))

        return []

    def _merge_risks(
        self,
        rule_risks: List[Dict[str, Any]],
        llm_risks: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """合并规则引擎和LLM的风险标注结果"""
        merged = list(rule_risks)

        existing_contents = set()
        for risk in merged:
            content_key = risk.get("clause_content", "")[:50]
            existing_contents.add(content_key)

        for llm_risk in llm_risks:
            content_key = llm_risk.get("clause_content", "")[:50]
            if content_key and content_key not in existing_contents:
                merged.append(llm_risk)

        return merged

    def _generate_risk_summary(
        self,
        risk_items: List[Dict[str, Any]],
        missing_clauses: List[Dict[str, Any]],
        contract_type: str,
    ) -> Dict[str, Any]:
        """生成风险标注摘要"""
        high_count = sum(1 for r in risk_items if r.get("risk_level") == "high")
        medium_count = sum(1 for r in risk_items if r.get("risk_level") == "medium")
        low_count = sum(1 for r in risk_items if r.get("risk_level") == "low")

        high_missing = sum(1 for m in missing_clauses if m.get("risk_level") == "high")
        medium_missing = sum(
            1 for m in missing_clauses if m.get("risk_level") == "medium"
        )

        total = high_count + medium_count + low_count

        if high_count >= 2 or high_missing >= 2:
            overall_risk = "high"
            overall_label = "高风险"
        elif high_count >= 1 or medium_count >= 3 or high_missing >= 1:
            overall_risk = "medium"
            overall_label = "中风险"
        else:
            overall_risk = "low"
            overall_label = "低风险"

        return {
            "overall_risk_level": overall_risk,
            "overall_risk_label": overall_label,
            "high_risk_count": high_count,
            "medium_risk_count": medium_count,
            "low_risk_count": low_count,
            "missing_clause_count": len(missing_clauses),
            "high_missing_count": high_missing,
            "medium_missing_count": medium_missing,
            "total_risk_count": total,
        }
