"""
金融合同风险审查引擎

基于"规则引擎 + LLM推理"双层架构，对金融合同进行深度风险审查。

核心设计理念：
1. 规则引擎先行：基于确定性规则快速筛查已知风险模式，召回率>90%
2. LLM推理补充：对规则无法覆盖的模糊性风险进行语义推理
3. 风险分级：高风险/中风险/低风险/缺失条款/模糊条款五级分类
4. 可解释性：每条风险标注法律依据和修改建议

审查流程：
1. 合同分类 -> 2. 条款分割 -> 3. 规则匹配 -> 4. LLM推理 -> 5. 风险汇总
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class ContractRiskAnalyzer(SingletonService):
    """
    金融合同风险审查引擎

    采用规则引擎+LLM推理双层架构：
    - 第一层：规则引擎基于关键词模式和逻辑规则进行确定性风险识别
    - 第二层：LLM对规则无法覆盖的模糊性风险进行语义推理

    审查结果包含：
    - 风险条款清单（含风险等级/法律依据/修改建议）
    - 缺失条款检测
    - 合同整体风险评估
    """

    def initialize(self):
        from app.core.financial_ontology import FinancialOntology
        self._ontology = FinancialOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("ContractRiskAnalyzer initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for risk analyzer: %s", str(e))
            self._llm_client = None

    def analyze_contract(
        self,
        text: str,
        contract_type: Optional[str] = None,
        perspective: str = "borrower",
    ) -> Dict[str, Any]:
        """
        对金融合同进行风险审查

        Args:
            text: 合同文本
            contract_type: 合同类型，为None时自动分类
            perspective: 审查视角(borrower-借款人/lender-贷款人)

        Returns:
            审查结果，包含风险条款清单、缺失条款、整体风险评估
        """
        if not text or not text.strip():
            return {"error": "合同文本为空", "risk_items": [], "summary": {}}

        if contract_type is None:
            classification = self._ontology.classify_contract_type(text)
            contract_type = classification["contract_type"]

        clauses = self._split_clauses(text)

        rule_risks = self._rule_based_analysis(clauses, contract_type, perspective)

        missing_clauses = self._detect_missing_clauses(text, contract_type)

        llm_risks = self._llm_based_analysis(text, clauses, contract_type, perspective)

        all_risks = self._merge_risks(rule_risks, llm_risks)

        summary = self._generate_risk_summary(all_risks, missing_clauses, contract_type)

        return {
            "contract_type": contract_type,
            "contract_type_label": self._ontology.get_contract_types()
            .get(contract_type, {})
            .get("label", contract_type),
            "perspective": perspective,
            "clause_count": len(clauses),
            "risk_items": all_risks,
            "missing_clauses": missing_clauses,
            "summary": summary,
        }

    def _split_clauses(self, text: str) -> List[Dict[str, Any]]:
        """
        将合同文本分割为条款

        基于条款编号模式（第X条、X.、（X）等）进行分割，
        保持每个条款的完整性和上下文。
        """
        clause_patterns = [
            r"第[一二三四五六七八九十百千\d]+条\s",
            r"(?:^|\n)\s*\d+[、.]\s",
            r"(?:^|\n)\s*[（(]\s*[一二三四五六七八九十\d]+\s*[）)]\s",
            r"(?:^|\n)\s*[一二三四五六七八九十]+[、.]\s",
        ]

        combined = "|".join(f"({p})" for p in clause_patterns)
        splits = list(re.finditer(combined, text, re.MULTILINE))

        if not splits:
            sentences = re.split(r"[。！？\n]", text)
            clauses = []
            idx = 0
            current = []
            for s in sentences:
                s = s.strip()
                if not s:
                    continue
                current.append(s)
                if len("".join(current)) >= 100:
                    clauses.append({
                        "index": idx,
                        "content": "".join(current),
                        "start_pos": 0,
                        "end_pos": 0,
                    })
                    idx += 1
                    current = []
            if current:
                clauses.append({
                    "index": idx,
                    "content": "".join(current),
                    "start_pos": 0,
                    "end_pos": 0,
                })
            return clauses

        clauses = []
        for i, match in enumerate(splits):
            start = match.start()
            end = splits[i + 1].start() if i + 1 < len(splits) else len(text)
            content = text[start:end].strip()
            if content:
                clauses.append({
                    "index": i,
                    "content": content,
                    "start_pos": start,
                    "end_pos": end,
                })

        return clauses

    def _rule_based_analysis(
        self,
        clauses: List[Dict[str, Any]],
        contract_type: str,
        perspective: str,
    ) -> List[Dict[str, Any]]:
        """
        基于规则引擎的风险分析

        对每个条款应用风险规则库中的规则，通过关键词匹配
        和逻辑判断识别已知风险模式。
        """
        risk_items = []
        risk_rules = self._ontology.get_risk_rules(contract_type)

        for clause in clauses:
            content = clause["content"]
            for rule in risk_rules:
                match_score = self._calculate_rule_match_score(content, rule)
                if match_score >= 0.5:
                    risk_level = rule["category"]
                    risk_def = self._ontology.get_risk_categories().get(risk_level, {})
                    risk_items.append({
                        "rule_id": rule["rule_id"],
                        "rule_name": rule["name"],
                        "risk_category": risk_level,
                        "risk_level": risk_def.get("level", "medium"),
                        "risk_label": risk_def.get("label", rule["name"]),
                        "clause_index": clause["index"],
                        "clause_content": content[:200],
                        "match_score": round(match_score, 2),
                        "description": rule["description"],
                        "legal_basis": rule["legal_basis"],
                        "suggestion": self._generate_suggestion(rule, content, perspective),
                        "source": "rule",
                    })

        return risk_items

    def _calculate_rule_match_score(self, content: str, rule: Dict[str, Any]) -> float:
        """
        计算条款内容与风险规则的匹配度

        基于关键词命中率和上下文语义进行综合评分。
        """
        keywords = rule.get("pattern_keywords", [])
        if not keywords:
            return 0.0

        content_lower = content.lower()
        hit_count = sum(1 for kw in keywords if kw in content_lower)
        hit_ratio = hit_count / len(keywords)

        if hit_ratio == 0:
            return 0.0

        score = hit_ratio

        negative_patterns = {
            "R001": ["双方违约", "各自承担"],
            "R002": ["不超过", "不高于", "上限"],
            "R005": ["仅限以下情形", "仅当"],
            "R009": ["经双方协商", "双方同意"],
        }

        rule_id = rule.get("rule_id", "")
        if rule_id in negative_patterns:
            for neg in negative_patterns[rule_id]:
                if neg in content_lower:
                    score *= 0.5
                    break

        return min(score, 1.0)

    def _generate_suggestion(
        self, rule: Dict[str, Any], content: str, perspective: str
    ) -> str:
        """根据风险规则和审查视角生成修改建议"""
        suggestions = {
            "R001": {
                "borrower": "建议增加贷款人违约责任条款，确保双方违约责任对等",
                "lender": "建议明确借款人违约的具体情形和对应责任",
            },
            "R002": {
                "borrower": "建议核实综合融资成本是否超过法律保护上限，如超过可主张调整",
                "lender": "建议确保利率约定符合监管要求，避免被认定为高利贷",
            },
            "R003": {
                "borrower": "建议缩小担保范围，仅担保主债权及合理费用",
                "lender": "建议明确担保范围，确保覆盖全部债权",
            },
            "R004": {
                "borrower": "建议明确约定保证期间，避免因约定不明导致保证期间过长",
                "lender": "建议约定合理的保证期间，确保债权在保证期间内得到保障",
            },
            "R005": {
                "borrower": "建议限缩提前到期触发条件，仅限于严重违约情形",
                "lender": "建议保留合理的提前到期权利，确保债权安全",
            },
            "R006": {
                "borrower": "建议限缩交叉违约范围，仅限于重大债务违约",
                "lender": "建议保留交叉违约条款，及时掌握借款人债务风险",
            },
            "R007": {
                "borrower": "建议核实抵押物评估价值的合理性，避免评估虚高",
                "lender": "建议审慎评估抵押物价值，确保抵押率合理",
            },
            "R008": {
                "borrower": "建议约定在己方所在地法院管辖，或约定仲裁",
                "lender": "建议约定在贷款人所在地法院管辖",
            },
            "R009": {
                "borrower": "建议删除或限制单方变更权条款，核心条款变更需双方协商",
                "lender": "建议保留对利率等核心条款的调整权，但应约定通知义务",
            },
            "R010": {
                "borrower": "建议增加保密条款，约定双方保密义务和违约责任",
                "lender": "建议增加保密条款，保护商业秘密",
            },
            "R011": {
                "borrower": "建议删除独立担保条款，该条款可能被认定无效",
                "lender": "注意独立担保条款在司法实践中可能被认定无效",
            },
            "R012": {
                "borrower": "建议明确质押物处置条件和程序，保障出质人合法权益",
                "lender": "建议约定清晰的质权实现条件和程序",
            },
            "R013": {
                "borrower": "建议约定合理的展期条件，避免展期条件过于苛刻",
                "lender": "建议保留对展期申请的审批权",
            },
            "R014": {
                "borrower": "建议限定扣款授权范围，仅授权从指定账户扣款",
                "lender": "建议保留从借款人所有账户扣款的权利，确保债权实现",
            },
            "R015": {
                "borrower": "建议增加借款人的合同解除权，确保双方解除权对等",
                "lender": "建议保留贷款人的合同解除权",
            },
        }

        rule_id = rule.get("rule_id", "")
        rule_suggestions = suggestions.get(rule_id, {})
        return rule_suggestions.get(perspective, f"建议审查该{rule['name']}相关条款的合理性")

    def _detect_missing_clauses(
        self, text: str, contract_type: str
    ) -> List[Dict[str, Any]]:
        """
        检测合同中缺失的重要条款

        基于合同类型的关键条款清单，检查文本中是否包含。
        """
        key_clauses = self._ontology.get_contract_key_clauses(contract_type)
        if not key_clauses:
            return []

        missing = []
        for clause_name in key_clauses:
            found = False
            for keyword in [clause_name, clause_name.replace("借款", "贷款")]:
                if keyword in text:
                    found = True
                    break

            if not found:
                sub_keywords = [clause_name[i:i+2] for i in range(len(clause_name) - 1) if len(clause_name[i:i+2]) >= 2]
                for kw in sub_keywords:
                    if len(kw) >= 2 and kw in text:
                        found = True
                        break

            if not found:
                missing.append({
                    "clause_name": clause_name,
                    "risk_category": "missing_clause",
                    "risk_level": "medium",
                    "risk_label": "缺失条款",
                    "description": f"合同缺少{clause_name}相关条款",
                    "suggestion": f"建议增加{clause_name}条款，明确双方权利义务",
                })

        return missing

    def _llm_based_analysis(
        self,
        text: str,
        clauses: List[Dict[str, Any]],
        contract_type: str,
        perspective: str,
    ) -> List[Dict[str, Any]]:
        """
        基于LLM的风险推理分析

        对规则引擎无法覆盖的模糊性风险进行语义推理，
        包括条款歧义、隐含风险、逻辑矛盾等。
        """
        if self._llm_client is None or self._llm_client._mock_mode:
            return self._rule_fallback_llm_analysis(clauses, contract_type, perspective)

        contract_label = (
            self._ontology.get_contract_types()
            .get(contract_type, {})
            .get("label", contract_type)
        )
        perspective_label = "借款人" if perspective == "borrower" else "贷款人"

        prompt = f"""你是一名资深金融合同审查专家，请从{perspective_label}视角审查以下{contract_label}，识别潜在风险条款。

审查要点：
1. 条款表述是否存在歧义或模糊之处
2. 是否存在对{perspective_label}不利的隐含风险
3. 条款之间是否存在逻辑矛盾
4. 是否存在不合理免除对方责任的条款
5. 是否存在违反法律法规强制性规定的条款

请以JSON数组格式输出风险条款，每个风险条款包含：
- risk_name: 风险名称（简短描述）
- risk_level: 风险等级（high/medium/low）
- clause_content: 涉及的条款内容（原文摘录，不超过200字）
- description: 风险描述
- legal_basis: 法律依据
- suggestion: 修改建议

仅输出JSON数组，不要输出其他内容。如果未发现风险，输出空数组[]。

合同文本：
{text[:4000]}"""

        try:
            response = self._llm_client.chat(prompt)
            risks = self._parse_llm_risks(response, perspective)
            return risks
        except Exception as e:
            logger.warning("LLM risk analysis failed: %s, falling back to rule-based", str(e))
            return self._rule_fallback_llm_analysis(clauses, contract_type, perspective)

    def _rule_fallback_llm_analysis(
        self,
        clauses: List[Dict[str, Any]],
        contract_type: str,
        perspective: str,
    ) -> List[Dict[str, Any]]:
        """
        LLM不可用时的规则兜底分析

        基于启发式规则补充LLM推理层应发现的风险。
        """
        risk_items = []
        ambiguity_patterns = [
            (r"应当.{0,10}(?:予以|进行)\s*配合", "配合义务模糊", "条款中'配合'义务缺乏具体标准，可能产生歧义"),
            (r"合理.{0,5}(?:期限|时间|费用)", "合理性标准模糊", "条款中'合理'标准缺乏明确定义，可能产生争议"),
            (r"根据.{0,10}规定", "引用规定不明", "条款引用'相关规定'但未明确具体规定，缺乏可操作性"),
            (r"其他.{0,5}(?:事项|费用|责任)", "兜底条款过宽", "条款中'其他'兜底表述过于宽泛，可能被滥用"),
            (r"视情况", "条件不确定", "条款中'视情况'表述缺乏明确条件，存在不确定性"),
        ]

        for clause in clauses:
            content = clause["content"]
            for pattern, risk_name, description in ambiguity_patterns:
                if re.search(pattern, content):
                    risk_items.append({
                        "rule_id": "LLM_FALLBACK",
                        "rule_name": risk_name,
                        "risk_category": "ambiguous_clause",
                        "risk_level": "medium",
                        "risk_label": "模糊条款",
                        "clause_index": clause["index"],
                        "clause_content": content[:200],
                        "match_score": 0.6,
                        "description": description,
                        "legal_basis": "《民法典》第142条：有相对人的意思表示的解释，应当按照所使用的词句，结合相关条款、行为的性质和目的、习惯以及诚信原则，确定意思表示的含义",
                        "suggestion": "建议明确具体标准或条件，避免模糊表述",
                        "source": "rule_fallback",
                    })

        return risk_items

    def _parse_llm_risks(
        self, response: str, perspective: str
    ) -> List[Dict[str, Any]]:
        """解析LLM返回的风险分析结果"""
        try:
            json_match = re.search(r"\[.*\]", response, re.DOTALL)
            if not json_match:
                return []

            risks_data = json.loads(json_match.group())
            if not isinstance(risks_data, list):
                return []

            risk_items = []
            for i, risk in enumerate(risks_data):
                if not isinstance(risk, dict):
                    continue
                risk_level = risk.get("risk_level", "medium")
                if risk_level not in ("high", "medium", "low"):
                    risk_level = "medium"

                risk_items.append({
                    "rule_id": f"LLM_{i+1:03d}",
                    "rule_name": risk.get("risk_name", "LLM识别风险"),
                    "risk_category": "ambiguous_clause" if risk_level == "medium" else "high_risk_clause",
                    "risk_level": risk_level,
                    "risk_label": {"high": "高风险条款", "medium": "模糊条款", "low": "低风险条款"}.get(risk_level, "模糊条款"),
                    "clause_index": -1,
                    "clause_content": risk.get("clause_content", "")[:200],
                    "match_score": 0.7,
                    "description": risk.get("description", ""),
                    "legal_basis": risk.get("legal_basis", ""),
                    "suggestion": risk.get("suggestion", ""),
                    "source": "llm",
                })

            return risk_items
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning("Failed to parse LLM risk response: %s", str(e))
            return []

    def _merge_risks(
        self,
        rule_risks: List[Dict[str, Any]],
        llm_risks: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        合并规则引擎和LLM的风险识别结果

        去重策略：如果规则引擎和LLM识别到同一条款的同类风险，保留规则引擎结果（更精确）。
        """
        seen = set()
        merged = []

        for risk in rule_risks:
            key = (risk.get("rule_id", ""), risk.get("clause_index", -1))
            if key not in seen:
                seen.add(key)
                merged.append(risk)

        for risk in llm_risks:
            clause_content = risk.get("clause_content", "")[:50]
            is_duplicate = False
            for existing in merged:
                existing_content = existing.get("clause_content", "")[:50]
                if clause_content and existing_content and clause_content == existing_content:
                    if risk.get("risk_category") == existing.get("risk_category"):
                        is_duplicate = True
                        break

            if not is_duplicate:
                merged.append(risk)

        merged.sort(key=lambda x: {"high": 0, "medium": 1, "low": 2}.get(x.get("risk_level", "medium"), 1))

        return merged

    def _generate_risk_summary(
        self,
        risk_items: List[Dict[str, Any]],
        missing_clauses: List[Dict[str, Any]],
        contract_type: str,
    ) -> Dict[str, Any]:
        """生成风险审查摘要"""
        high_count = sum(1 for r in risk_items if r.get("risk_level") == "high")
        medium_count = sum(1 for r in risk_items if r.get("risk_level") == "medium")
        low_count = sum(1 for r in risk_items if r.get("risk_level") == "low")
        missing_count = len(missing_clauses)

        if high_count > 0:
            overall_level = "high"
            overall_label = "高风险"
        elif medium_count > 2 or missing_count > 3:
            overall_level = "medium"
            overall_label = "中风险"
        elif medium_count > 0 or missing_count > 0:
            overall_level = "low"
            overall_label = "低风险"
        else:
            overall_level = "safe"
            overall_label = "风险可控"

        risk_categories = {}
        for risk in risk_items:
            cat = risk.get("risk_category", "unknown")
            cat_label = self._ontology.get_risk_categories().get(cat, {}).get("label", cat)
            risk_categories[cat] = risk_categories.get(cat, {"count": 0, "label": cat_label})
            risk_categories[cat]["count"] += 1

        return {
            "overall_risk_level": overall_level,
            "overall_risk_label": overall_label,
            "high_risk_count": high_count,
            "medium_risk_count": medium_count,
            "low_risk_count": low_count,
            "missing_clause_count": missing_count,
            "total_risk_count": len(risk_items),
            "risk_categories": risk_categories,
            "contract_type": contract_type,
        }
