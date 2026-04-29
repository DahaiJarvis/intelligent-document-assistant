"""
合同版本智能对比引擎

实现合同文本的版本差异检测和风险评估，支持：
1. 条款级差异检测：识别新增/删除/修改的条款
2. 数值变更检测：识别金额、日期、比例等关键数值变更
3. 风险评估：基于变更类型和内容评估修改风险等级
4. LLM语义对比：对模糊性变更进行语义推理

技术指标：
- 修改点检测召回率>95%
- 风险评估准确率>80%
"""

import difflib
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.legal_ontology import LegalOntology
from app.services.base import SingletonService
from app.utils.logger import logger


class ContractVersionComparator(SingletonService):
    """
    合同版本智能对比引擎

    采用三层对比策略：
    1. 结构对比：基于条款分割的结构化对比
    2. 文本对比：基于difflib的逐行文本差异
    3. 语义对比：基于LLM的语义变更推理
    """

    def initialize(self):
        self._ontology = LegalOntology()
        self._llm_client = None
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception:
            logger.warning("LLMClient not available, LLM-based comparison disabled")
        logger.info("ContractVersionComparator initialized")

    def compare_versions(
        self,
        old_text: str,
        new_text: str,
        contract_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        对比两个版本的合同文本

        Args:
            old_text: 旧版合同文本
            new_text: 新版合同文本
            contract_type: 合同类型，为None时自动分类

        Returns:
            对比结果，包含差异列表、风险评估、统计摘要
        """
        if not old_text or not old_text.strip():
            return {"error": "旧版合同文本为空", "diffs": [], "summary": {}}
        if not new_text or not new_text.strip():
            return {"error": "新版合同文本为空", "diffs": [], "summary": {}}

        if contract_type is None:
            classification = self._ontology.classify_contract_type(new_text)
            contract_type = classification["contract_type"]

        old_clauses = self._split_clauses(old_text)
        new_clauses = self._split_clauses(new_text)

        structural_diffs = self._structural_compare(old_clauses, new_clauses)
        text_diffs = self._text_compare(old_text, new_text)
        merged_diffs = self._merge_diffs(structural_diffs, text_diffs)

        value_changes = self._detect_value_changes(old_text, new_text)
        merged_diffs.extend(value_changes)

        for diff in merged_diffs:
            diff["risk_assessment"] = self._assess_diff_risk(diff, contract_type)

        if self._llm_client and not self._llm_client._mock_mode:
            llm_diffs = self._llm_compare(old_text, new_text, contract_type)
            merged_diffs = self._merge_llm_diffs(merged_diffs, llm_diffs)

        summary = self._generate_summary(merged_diffs, contract_type)

        return {
            "contract_type": contract_type,
            "contract_type_label": self._ontology.get_contract_types()
            .get(contract_type, {})
            .get("label", contract_type),
            "old_clause_count": len(old_clauses),
            "new_clause_count": len(new_clauses),
            "diffs": merged_diffs,
            "summary": summary,
        }

    def _split_clauses(self, text: str) -> List[Dict[str, Any]]:
        """
        将合同文本按条款分割

        支持多种条款编号格式：
        - 第一条/第二条
        - 第1条/第2条
        - 一、/二、
        - 1./2.
        - 1.1/1.2
        """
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

    def _structural_compare(
        self,
        old_clauses: List[Dict[str, Any]],
        new_clauses: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        基于条款结构的对比

        通过条款标题匹配进行结构化对比，识别新增/删除/修改的条款。
        """
        diffs = []

        old_map = {c["title"]: c for c in old_clauses}
        new_map = {c["title"]: c for c in new_clauses}

        old_titles = list(old_map.keys())
        new_titles = list(new_map.keys())

        for title in new_titles:
            if title not in old_map:
                diffs.append({
                    "type": "clause_add",
                    "type_label": "新增条款",
                    "title": title,
                    "old_content": "",
                    "new_content": new_map[title]["content"],
                    "location": new_map[title]["index"],
                })

        for title in old_titles:
            if title not in new_map:
                diffs.append({
                    "type": "clause_delete",
                    "type_label": "删除条款",
                    "title": title,
                    "old_content": old_map[title]["content"],
                    "new_content": "",
                    "location": old_map[title]["index"],
                })

        for title in old_titles:
            if title in new_map:
                old_content = old_map[title]["content"]
                new_content = new_map[title]["content"]
                if old_content != new_content:
                    similarity = difflib.SequenceMatcher(
                        None, old_content, new_content
                    ).ratio()
                    if similarity < 0.95:
                        diffs.append({
                            "type": "clause_replace",
                            "type_label": "条款替换",
                            "title": title,
                            "old_content": old_content,
                            "new_content": new_content,
                            "similarity": round(similarity, 4),
                            "location": old_map[title]["index"],
                        })

        return diffs

    def _text_compare(
        self, old_text: str, new_text: str
    ) -> List[Dict[str, Any]]:
        """
        基于difflib的逐行文本对比

        检测条款结构对比可能遗漏的行级变更。
        """
        diffs = []
        old_lines = old_text.splitlines()
        new_lines = new_text.splitlines()

        matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue

            old_segment = "\n".join(old_lines[i1:i2])
            new_segment = "\n".join(new_lines[j1:j2])

            if tag == "replace":
                diff_type = "text_change"
                type_label = "文本修改"
            elif tag == "insert":
                diff_type = "clause_add"
                type_label = "新增内容"
            elif tag == "delete":
                diff_type = "clause_delete"
                type_label = "删除内容"
            else:
                continue

            diffs.append({
                "type": diff_type,
                "type_label": type_label,
                "old_content": old_segment,
                "new_content": new_segment,
                "old_line_range": [i1 + 1, i2],
                "new_line_range": [j1 + 1, j2],
            })

        return diffs

    def _detect_value_changes(
        self, old_text: str, new_text: str
    ) -> List[Dict[str, Any]]:
        """
        检测关键数值变更

        识别金额、日期、比例等关键数值的变更，
        这些变更通常具有较高的法律风险。
        """
        value_changes = []

        amount_pattern = re.compile(
            r"(\d[\d,，.]*\s*(?:万|亿|元|万元|亿元|%)|"
            r"[一二三四五六七八九十百千万亿]+[万]?元|"
            r"\d+%)"
        )

        old_amounts = {
            m.group(): m.start() for m in amount_pattern.finditer(old_text)
        }
        new_amounts = {
            m.group(): m.start() for m in amount_pattern.finditer(new_text)
        }

        old_set = set(old_amounts.keys())
        new_set = set(new_amounts.keys())

        added_amounts = new_set - old_set
        removed_amounts = old_set - new_set

        if added_amounts or removed_amounts:
            for amt in added_amounts:
                context = self._extract_context(new_text, new_amounts[amt], radius=50)
                value_changes.append({
                    "type": "amount_change",
                    "type_label": "金额变更",
                    "change_detail": f"新增数值: {amt}",
                    "old_value": "",
                    "new_value": amt,
                    "context": context,
                })

            for amt in removed_amounts:
                context = self._extract_context(old_text, old_amounts[amt], radius=50)
                value_changes.append({
                    "type": "amount_change",
                    "type_label": "金额变更",
                    "change_detail": f"删除数值: {amt}",
                    "old_value": amt,
                    "new_value": "",
                    "context": context,
                })

        date_pattern = re.compile(
            r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|"
            r"\d{4}[/-]\d{1,2}[/-]\d{1,2}"
        )

        old_dates = set(date_pattern.findall(old_text))
        new_dates = set(date_pattern.findall(new_text))

        date_diffs = (old_dates | new_dates) - (old_dates & new_dates)
        for date_val in date_diffs:
            is_new = date_val in new_dates
            value_changes.append({
                "type": "date_change",
                "type_label": "日期变更",
                "change_detail": f"{'新增' if is_new else '删除'}日期: {date_val}",
                "old_value": "" if is_new else date_val,
                "new_value": date_val if is_new else "",
            })

        return value_changes

    def _extract_context(
        self, text: str, position: int, radius: int = 50
    ) -> str:
        """提取指定位置周围的文本上下文"""
        start = max(0, position - radius)
        end = min(len(text), position + radius)
        return text[start:end].strip()

    def _assess_diff_risk(
        self, diff: Dict[str, Any], contract_type: str
    ) -> Dict[str, Any]:
        """
        评估变更的风险等级

        基于变更类型、内容和合同类型综合评估。
        """
        diff_type = diff.get("type", "")
        risk_level = "low"
        risk_label = "低风险"
        risk_description = ""

        diff_type_risk = self._ontology.get_version_diff_types().get(diff_type, {})
        base_risk = diff_type_risk.get("risk_level", "low")

        high_risk_keywords = [
            "违约", "赔偿", "解除", "终止", "担保", "保证",
            "抵押", "质押", "知识产权", "保密", "竞业限制",
            "不可抗力", "管辖", "仲裁",
        ]

        content = diff.get("new_content", "") + diff.get("old_content", "")
        keyword_hits = sum(1 for kw in high_risk_keywords if kw in content)

        if diff_type in ("clause_delete", "clause_replace", "amount_change", "party_change"):
            if keyword_hits >= 2:
                risk_level = "high"
                risk_label = "高风险"
            elif keyword_hits >= 1:
                risk_level = "medium"
                risk_label = "中风险"
            else:
                risk_level = base_risk
                risk_label = {"high": "高风险", "medium": "中风险", "low": "低风险"}.get(risk_level, "低风险")
        elif diff_type in ("clause_add", "date_change", "condition_change"):
            if keyword_hits >= 2:
                risk_level = "medium"
                risk_label = "中风险"
            else:
                risk_level = "low"
                risk_label = "低风险"
        else:
            risk_level = "low"
            risk_label = "低风险"

        if risk_level == "high":
            risk_description = "该变更涉及核心权利义务，建议重点审查"
        elif risk_level == "medium":
            risk_description = "该变更可能影响权利义务平衡，建议关注"
        else:
            risk_description = "该变更为一般性修改，风险较低"

        return {
            "risk_level": risk_level,
            "risk_label": risk_label,
            "risk_description": risk_description,
            "keyword_hits": keyword_hits,
        }

    def _merge_diffs(
        self,
        structural_diffs: List[Dict[str, Any]],
        text_diffs: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        合并结构对比和文本对比的结果

        去重策略：结构对比结果优先，文本对比结果补充遗漏。
        """
        merged = list(structural_diffs)

        existing_contents = set()
        for diff in merged:
            key = (diff.get("type", ""), diff.get("title", ""), diff.get("old_content", "")[:50])
            existing_contents.add(key)

        for diff in text_diffs:
            old_preview = diff.get("old_content", "")[:50]
            key = (diff.get("type", ""), "", old_preview)
            if key not in existing_contents:
                merged.append(diff)

        return merged

    def _llm_compare(
        self,
        old_text: str,
        new_text: str,
        contract_type: str,
    ) -> List[Dict[str, Any]]:
        """
        基于LLM的语义对比

        对规则引擎无法覆盖的语义差异进行推理。
        """
        contract_label = self._ontology.get_contract_types().get(
            contract_type, {}
        ).get("label", contract_type)

        prompt = f"""请对比以下两份{contract_label}文本，识别所有重要的语义差异。

重点关注：
1. 权利义务的变化
2. 责任承担的变化
3. 条件和标准的变化
4. 程序性要求的变化

旧版合同：
{old_text[:3000]}

新版合同：
{new_text[:3000]}

请以JSON格式返回差异列表：
[{{"type": "变更类型", "description": "变更描述", "old_content": "旧版内容摘要", "new_content": "新版内容摘要", "risk_level": "high/medium/low"}}]"""

        try:
            response = self._llm_client.chat(prompt)
            import json
            result = json.loads(response)
            if isinstance(result, list):
                return result
        except Exception as e:
            logger.warning("LLM comparison failed: %s", str(e))

        return []

    def _merge_llm_diffs(
        self,
        rule_diffs: List[Dict[str, Any]],
        llm_diffs: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """合并规则引擎和LLM的对比结果"""
        existing_descriptions = set()
        for diff in rule_diffs:
            desc = diff.get("change_detail", "") or diff.get("new_content", "")[:50]
            existing_descriptions.add(desc)

        for llm_diff in llm_diffs:
            desc = llm_diff.get("description", "")
            if desc and desc not in existing_descriptions:
                rule_diffs.append({
                    "type": "text_change",
                    "type_label": "语义变更",
                    "change_detail": desc,
                    "old_content": llm_diff.get("old_content", ""),
                    "new_content": llm_diff.get("new_content", ""),
                    "risk_assessment": {
                        "risk_level": llm_diff.get("risk_level", "low"),
                        "risk_label": {"high": "高风险", "medium": "中风险", "low": "低风险"}.get(
                            llm_diff.get("risk_level", "low"), "低风险"
                        ),
                        "risk_description": desc,
                    },
                    "source": "llm",
                })

        return rule_diffs

    def _generate_summary(
        self, diffs: List[Dict[str, Any]], contract_type: str
    ) -> Dict[str, Any]:
        """生成对比摘要"""
        total = len(diffs)
        high_count = sum(
            1 for d in diffs
            if d.get("risk_assessment", {}).get("risk_level") == "high"
        )
        medium_count = sum(
            1 for d in diffs
            if d.get("risk_assessment", {}).get("risk_level") == "medium"
        )
        low_count = sum(
            1 for d in diffs
            if d.get("risk_assessment", {}).get("risk_level") == "low"
        )

        add_count = sum(1 for d in diffs if d.get("type") == "clause_add")
        delete_count = sum(1 for d in diffs if d.get("type") == "clause_delete")
        replace_count = sum(1 for d in diffs if d.get("type") == "clause_replace")
        amount_change_count = sum(1 for d in diffs if d.get("type") == "amount_change")
        date_change_count = sum(1 for d in diffs if d.get("type") == "date_change")

        if high_count > 0:
            overall_risk = "high"
            overall_label = "高风险"
        elif medium_count > 2:
            overall_risk = "high"
            overall_label = "高风险"
        elif medium_count > 0:
            overall_risk = "medium"
            overall_label = "中风险"
        else:
            overall_risk = "low"
            overall_label = "低风险"

        return {
            "total_changes": total,
            "high_risk_count": high_count,
            "medium_risk_count": medium_count,
            "low_risk_count": low_count,
            "add_count": add_count,
            "delete_count": delete_count,
            "replace_count": replace_count,
            "amount_change_count": amount_change_count,
            "date_change_count": date_change_count,
            "overall_risk_level": overall_risk,
            "overall_risk_label": overall_label,
        }
