"""
政务公文审校引擎

基于"规则引擎 + LLM推理"双层架构，对政务公文进行格式审校和错别字检测。

核心设计理念：
1. 规则引擎先行：基于GB/T 9704-2012格式规范和错别字规则库进行确定性检测
2. LLM推理补充：对规则无法覆盖的语义性错误进行推理检测
3. 问题分级：严重/一般/提示三级分类，优先处理严重问题
4. 修改建议：每个问题提供具体的修改建议

审校流程：
1. 公文分类 -> 2. 格式规范检查 -> 3. 错别字检测 -> 4. 用语规范检查 -> 5. LLM补充检查 -> 6. 结果汇总

验收标准：
- 格式错误检出率>90%
- 错别字检出率>85%
"""

import re
import time
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class GovDocReviewer(SingletonService):
    """
    政务公文审校引擎

    采用规则引擎+LLM推理双层架构：
    - 第一层：规则引擎基于GB/T 9704-2012格式规范和错别字规则库进行确定性检测
    - 第二层：LLM对规则无法覆盖的语义性错误进行推理检测

    审校结果包含：
    - 格式问题清单（含严重程度/规范依据/修改建议）
    - 错别字检测结果（含位置/正确写法）
    - 用语规范检测结果
    - 整体审校评估
    """

    SEVERITY_HIGH = "high"
    SEVERITY_MEDIUM = "medium"
    SEVERITY_LOW = "low"

    def initialize(self):
        from app.core.gov_ontology import GovOntology
        self._ontology = GovOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("GovDocReviewer initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for gov doc reviewer: %s", str(e))
            self._llm_client = None

    def review_document(
        self,
        text: str,
        doc_type: Optional[str] = None,
        check_categories: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        对政务公文进行全面审校

        Args:
            text: 公文文本
            doc_type: 公文类型，为None时自动分类
            check_categories: 检查类别列表(format/typo/colloquial/number_format)，
                              为None时检查全部

        Returns:
            审校结果，包含格式问题、错别字、用语规范、整体评估
        """
        start_time = time.time()

        if not text or not text.strip():
            return {
                "status": "error",
                "error": "公文文本为空",
                "issues": [],
                "summary": {},
            }

        if doc_type is None:
            classification = self._ontology.classify_doc_type(text)
            doc_type = classification["doc_type"]
            doc_type_label = classification.get("doc_type_label", "未知")
        else:
            doc_type_label = self._ontology.get_all_doc_type_labels().get(doc_type, "未知")

        if check_categories is None:
            check_categories = ["format", "typo", "colloquial", "number_format"]

        all_issues = []

        if "format" in check_categories:
            format_issues = self._check_format_rules(text, doc_type)
            all_issues.extend(format_issues)

        if "typo" in check_categories:
            typo_issues = self._check_typos(text)
            all_issues.extend(typo_issues)

        if "colloquial" in check_categories:
            colloquial_issues = self._check_colloquial(text)
            all_issues.extend(colloquial_issues)

        if "number_format" in check_categories:
            number_issues = self._check_number_format(text)
            all_issues.extend(number_issues)

        llm_issues = self._llm_supplementary_check(text, doc_type)
        if llm_issues:
            all_issues.extend(llm_issues)

        summary = self._generate_summary(all_issues, doc_type, doc_type_label)

        result = {
            "status": "success",
            "doc_type": doc_type,
            "doc_type_label": doc_type_label,
            "issues": all_issues,
            "summary": summary,
            "review_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Gov doc review completed: type=%s, issues=%d, high=%d, medium=%d, low=%d",
            doc_type, len(all_issues),
            summary.get("high_count", 0),
            summary.get("medium_count", 0),
            summary.get("low_count", 0),
        )
        return result

    def _check_format_rules(self, text: str, doc_type: str) -> List[Dict[str, Any]]:
        """
        基于规则引擎检查公文格式规范

        Args:
            text: 公文文本
            doc_type: 公文类型

        Returns:
            格式问题列表
        """
        issues = []
        format_rules = self._ontology.get_format_rules(category="format")

        for rule in format_rules:
            rule_id = rule["rule_id"]
            severity = rule["severity"]
            description = rule["description"]
            standard = rule.get("standard", "")

            if rule_id == "GF001":
                if not self._check_title_format(text, doc_type):
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="标题格式不规范",
                        description=description,
                        suggestion="公文标题应由发文机关名称、事由和文种组成",
                        standard=standard,
                    ))

            elif rule_id == "GF002":
                no_main_recipient_types = ["announcement", "order"]
                if doc_type not in no_main_recipient_types:
                    if not self._check_main_recipient(text):
                        issues.append(self._create_issue(
                            rule_id=rule_id,
                            category="format",
                            severity=severity,
                            title="缺少主送机关",
                            description=description,
                            suggestion="请添加主送机关",
                            standard=standard,
                        ))

            elif rule_id == "GF003":
                if not self._check_doc_number(text):
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="缺少发文字号或格式不规范",
                        description=description,
                        suggestion="发文字号应由发文机关代字、年份和序号组成，如：国发[2024]1号",
                        standard=standard,
                    ))

            elif rule_id == "GF004":
                structure_issues = self._check_body_structure(text)
                if structure_issues:
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="正文结构不规范",
                        description=f"{description}：{structure_issues}",
                        suggestion="正文应分段结构清晰，层次序号依次使用一/(一)/1/(1)",
                        standard=standard,
                    ))

            elif rule_id == "GF005":
                if not self._check_issuing_authority(text):
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="缺少发文机关署名",
                        description=description,
                        suggestion="请在文末添加发文机关署名",
                        standard=standard,
                    ))

            elif rule_id == "GF006":
                if not self._check_date_format(text):
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="缺少成文日期或日期格式不规范",
                        description=description,
                        suggestion="成文日期应用阿拉伯数字将年月日标全，如：2024年1月1日",
                        standard=standard,
                    ))

            elif rule_id == "GF008":
                level_issues = self._check_heading_levels(text)
                if level_issues:
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="层次序号不规范",
                        description=f"{description}：{level_issues}",
                        suggestion="层次序号应依次使用：一、(一)、1、(1)",
                        standard=standard,
                    ))

            elif rule_id == "GF009":
                if self._has_attachment_reference(text) and not self._has_attachment_description(text):
                    issues.append(self._create_issue(
                        rule_id=rule_id,
                        category="format",
                        severity=severity,
                        title="缺少附件说明",
                        description=description,
                        suggestion="正文提及附件时，应在正文下标注附件说明",
                        standard=standard,
                    ))

        key_elements = self._ontology.get_doc_key_elements(doc_type)
        if key_elements:
            missing = self._check_missing_key_elements(text, key_elements)
            for element in missing:
                issues.append(self._create_issue(
                    rule_id="GF_KM",
                    category="format",
                    severity=self.SEVERITY_MEDIUM,
                    title=f"缺少关键要素：{element}",
                    description=f"该类公文应包含'{element}'要素",
                    suggestion=f"请补充'{element}'相关内容",
                    standard="GB/T 9704-2012",
                ))

        return issues

    def _check_typos(self, text: str) -> List[Dict[str, Any]]:
        """
        基于规则引擎检测错别字

        Args:
            text: 公文文本

        Returns:
            错别字问题列表
        """
        issues = []
        typo_rules = self._ontology.get_typo_rules()

        for rule in typo_rules:
            if rule["category"] != "typo":
                continue

            typo_map = rule.get("typo_map", {})
            for wrong, correct in typo_map.items():
                if wrong in text:
                    positions = [m.start() for m in re.finditer(re.escape(wrong), text)]
                    for pos in positions:
                        context_start = max(0, pos - 10)
                        context_end = min(len(text), pos + len(wrong) + 10)
                        context = text[context_start:context_end]

                        issues.append(self._create_issue(
                            rule_id=rule["rule_id"],
                            category="typo",
                            severity=rule["severity"],
                            title=f"错别字：'{wrong}'应为'{correct}'",
                            description=f"发现错别字'{wrong}'，正确写法为'{correct}'",
                            suggestion=f"将'{wrong}'修改为'{correct}'",
                            context=context,
                            position=pos,
                        ))

        return issues

    def _check_colloquial(self, text: str) -> List[Dict[str, Any]]:
        """
        检测公文中的口语化表达

        Args:
            text: 公文文本

        Returns:
            用语规范问题列表
        """
        issues = []
        colloquial_rules = [r for r in self._ontology.get_typo_rules() if r.get("category") == "colloquial"]

        for rule in colloquial_rules:
            colloquial_map = rule.get("colloquial_map", {})
            for colloquial, formal in colloquial_map.items():
                if colloquial in text:
                    positions = [m.start() for m in re.finditer(re.escape(colloquial), text)]
                    for pos in positions:
                        context_start = max(0, pos - 10)
                        context_end = min(len(text), pos + len(colloquial) + 10)
                        context = text[context_start:context_end]

                        issues.append(self._create_issue(
                            rule_id=rule["rule_id"],
                            category="colloquial",
                            severity=rule["severity"],
                            title=f"口语化表达：'{colloquial}'应为'{formal}'",
                            description=f"公文中使用了口语化表达'{colloquial}'，应使用规范书面语'{formal}'",
                            suggestion=f"将'{colloquial}'修改为'{formal}'",
                            context=context,
                            position=pos,
                        ))

        return issues

    def _check_number_format(self, text: str) -> List[Dict[str, Any]]:
        """
        检测数字使用规范

        Args:
            text: 公文文本

        Returns:
            数字格式问题列表
        """
        issues = []

        chinese_year_pattern = re.compile(r'二[零〇O0][一二三四五六七八九零〇O0]{2}年')
        matches = list(chinese_year_pattern.finditer(text))
        for match in matches:
            issues.append(self._create_issue(
                rule_id="TY003",
                category="number_format",
                severity=self.SEVERITY_MEDIUM,
                title=f"年份格式不规范：'{match.group()}'",
                description="公文中年份应使用阿拉伯数字",
                suggestion=f"将'{match.group()}'修改为对应的阿拉伯数字格式，如'2024年'",
                context=match.group(),
                position=match.start(),
            ))

        ordinal_chinese_pattern = re.compile(r'第[一二三四五六七八九十百千万]+[个条项款部门期届次]')
        matches = list(ordinal_chinese_pattern.finditer(text))
        for match in matches:
            pass

        return issues

    def _llm_supplementary_check(self, text: str, doc_type: str) -> List[Dict[str, Any]]:
        """
        LLM补充检查：对规则无法覆盖的语义性错误进行推理检测

        Args:
            text: 公文文本
            doc_type: 公文类型

        Returns:
            LLM检测到的问题列表
        """
        if not self._llm_client:
            return []

        try:
            prompt = f"""请对以下政务公文进行审校，检查是否存在以下问题：
1. 逻辑矛盾或前后不一致
2. 语义模糊或歧义表达
3. 事实性错误
4. 政策依据引用错误
5. 语气不当（如请示中使用命令语气）

公文类型：{doc_type}

公文内容：
{text[:2000]}

请以JSON格式返回检测结果，格式如下：
{{
    "issues": [
        {{
            "title": "问题描述",
            "description": "详细说明",
            "suggestion": "修改建议",
            "severity": "high/medium/low"
        }}
    ]
}}

如无问题，返回空列表。仅返回JSON，不要其他内容。"""

            response = self._llm_client.generate(prompt)
            if not response:
                return []

            import json
            result = json.loads(response)
            llm_issues = []

            for item in result.get("issues", []):
                llm_issues.append(self._create_issue(
                    rule_id="LLM_CHECK",
                    category="semantic",
                    severity=item.get("severity", self.SEVERITY_MEDIUM),
                    title=item.get("title", ""),
                    description=item.get("description", ""),
                    suggestion=item.get("suggestion", ""),
                ))

            return llm_issues

        except Exception as e:
            logger.warning("LLM supplementary check failed: %s", str(e))
            return []

    def _check_title_format(self, text: str, doc_type: str) -> bool:
        """检查标题格式是否包含必要要素"""
        title_patterns = [
            r'关于.{2,}的(?:通知|决定|意见|批复|函|报告|请示|公告|通告|通报|纪要)',
            r'.*(?:命令|令)$',
        ]
        for pattern in title_patterns:
            if re.search(pattern, text):
                return True

        if re.search(r'关于.{2,}', text):
            return True

        return False

    def _check_main_recipient(self, text: str) -> bool:
        """检查是否有主送机关"""
        recipient_patterns = [
            r'(?:主送|发送?给?)[：:]\s*.+',
            r'各[省市县区乡镇].*?(?:政府|部门|单位|委办局）)',
            r'.*?(?:厅|局|委|办|部|处|科|室）)[：:]',
        ]
        for pattern in recipient_patterns:
            if re.search(pattern, text):
                return True
        return False

    def _check_doc_number(self, text: str) -> bool:
        """检查发文字号"""
        doc_number_patterns = [
            r'[\u4e00-\u9fff]{2,6}\[?\d{4}\]?\d+号',
            r'第\d+号',
        ]
        for pattern in doc_number_patterns:
            if re.search(pattern, text):
                return True
        return False

    def _check_body_structure(self, text: str) -> str:
        """检查正文结构，返回问题描述"""
        issues = []
        if len(text) > 200 and '。' not in text and '；' not in text:
            issues.append("正文缺少句号或分号，可能未分段")

        return "；".join(issues) if issues else ""

    def _check_issuing_authority(self, text: str) -> bool:
        """检查发文机关署名"""
        authority_patterns = [
            r'(?:人民政府|厅|局|委|办|部|处|科|室|中心|院|所)$',
            r'(?:人民政府|厅|局|委|办|部|处|科|室|中心|院|所)\s*$',
        ]
        lines = text.strip().split('\n')
        for line in lines[-5:]:
            line = line.strip()
            for pattern in authority_patterns:
                if re.search(pattern, line):
                    return True
        return False

    def _check_date_format(self, text: str) -> bool:
        """检查成文日期格式"""
        date_patterns = [
            r'\d{4}年\d{1,2}月\d{1,2}日',
            r'二[零〇O0][一二三四五六七八九零〇O0]{2}年[一二三四五六七八九十]+月[一二三四五六七八九十]+日',
        ]
        for pattern in date_patterns:
            if re.search(pattern, text):
                return True
        return False

    def _check_heading_levels(self, text: str) -> str:
        """检查层次序号是否规范"""
        issues = []

        level1_pattern = re.compile(r'^[一二三四五六七八九十]+[、]', re.MULTILINE)
        level2_pattern = re.compile(r'^[（(][一二三四五六七八九十]+[）)]', re.MULTILINE)
        level3_pattern = re.compile(r'^\d+[.、]', re.MULTILINE)
        level4_pattern = re.compile(r'^[（(]\d+[）)]', re.MULTILINE)

        level1_matches = level1_pattern.findall(text)
        if level1_matches:
            level2_matches = level2_pattern.findall(text)
            if level2_matches:
                level3_matches = level3_pattern.findall(text)
                if level3_matches:
                    arabic_level2 = re.compile(r'^\d+\.\d+', re.MULTILINE)
                    if arabic_level2.search(text):
                        issues.append("层次序号混用，应使用一/(一)/1/(1)体系")

        return "；".join(issues) if issues else ""

    def _has_attachment_reference(self, text: str) -> bool:
        """检查是否引用了附件"""
        attachment_patterns = [
            r'附件[：:]', r'见附件', r'如附件', r'附后',
        ]
        for pattern in attachment_patterns:
            if re.search(pattern, text):
                return True
        return False

    def _has_attachment_description(self, text: str) -> bool:
        """检查是否有附件说明"""
        desc_patterns = [
            r'附件[：:]\s*\d+',
            r'附件[一二三四五六七八九十]',
        ]
        for pattern in desc_patterns:
            if re.search(pattern, text):
                return True
        return False

    def _check_missing_key_elements(self, text: str, key_elements: List[str]) -> List[str]:
        """检查公文是否缺失关键要素"""
        missing = []
        for element in key_elements:
            element_found = False
            element_keywords = {
                "发文机关": ["人民政府", "厅", "局", "委", "办", "部"],
                "令号": ["第", "号"],
                "事由": ["关于"],
                "执行要求": ["执行", "落实", "遵照", "实施", "办理"],
                "主送机关": ["各", "致"],
                "通知事项": ["通知", "如下", "以下"],
                "决定事项": ["决定", "予以"],
                "生效时间": ["施行", "实施", "生效", "之日起"],
                "公告事项": ["公告", "公布"],
                "意见内容": ["意见", "建议"],
                "实施要求": ["实施", "执行", "落实"],
                "文号": ["发", "号"],
                "报告事项": ["报告", "汇报"],
                "请示事项": ["请示", "申请", "恳请"],
                "批复意见": ["同意", "批准", "批复"],
                "引用文号": ["收悉", "号"],
                "函告事项": ["函", "商"],
                "会议名称": ["会议"],
                "会议时间": ["年", "月", "日"],
                "参会人员": ["出席", "参加", "列席"],
                "议定事项": ["议定", "决定", "通过"],
            }
            keywords = element_keywords.get(element, [element[:2]])
            for kw in keywords:
                if kw in text:
                    element_found = True
                    break
            if not element_found:
                missing.append(element)
        return missing

    def _create_issue(
        self,
        rule_id: str,
        category: str,
        severity: str,
        title: str,
        description: str,
        suggestion: str,
        standard: str = "",
        context: str = "",
        position: int = -1,
    ) -> Dict[str, Any]:
        """创建审校问题项"""
        return {
            "rule_id": rule_id,
            "category": category,
            "severity": severity,
            "severity_label": {"high": "严重", "medium": "一般", "low": "提示"}.get(severity, "未知"),
            "title": title,
            "description": description,
            "suggestion": suggestion,
            "standard": standard,
            "context": context,
            "position": position,
        }

    def _generate_summary(
        self,
        issues: List[Dict[str, Any]],
        doc_type: str,
        doc_type_label: str,
    ) -> Dict[str, Any]:
        """生成审校结果摘要"""
        high_count = sum(1 for i in issues if i["severity"] == self.SEVERITY_HIGH)
        medium_count = sum(1 for i in issues if i["severity"] == self.SEVERITY_MEDIUM)
        low_count = sum(1 for i in issues if i["severity"] == self.SEVERITY_LOW)

        format_count = sum(1 for i in issues if i["category"] == "format")
        typo_count = sum(1 for i in issues if i["category"] == "typo")
        colloquial_count = sum(1 for i in issues if i["category"] == "colloquial")
        number_count = sum(1 for i in issues if i["category"] == "number_format")
        semantic_count = sum(1 for i in issues if i["category"] == "semantic")

        if high_count > 0:
            overall_level = "high"
            overall_label = "需修改"
        elif medium_count > 2:
            overall_level = "medium"
            overall_label = "建议修改"
        elif medium_count > 0 or low_count > 0:
            overall_level = "low"
            overall_label = "基本合格"
        else:
            overall_level = "pass"
            overall_label = "合格"

        return {
            "doc_type": doc_type,
            "doc_type_label": doc_type_label,
            "total_issues": len(issues),
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
            "format_count": format_count,
            "typo_count": typo_count,
            "colloquial_count": colloquial_count,
            "number_format_count": number_count,
            "semantic_count": semantic_count,
            "overall_level": overall_level,
            "overall_label": overall_label,
        }

    def get_doc_types(self) -> Dict[str, str]:
        """获取支持的公文类型"""
        return self._ontology.get_all_doc_type_labels()

    def get_format_rules(self) -> List[Dict[str, Any]]:
        """获取格式规范规则"""
        return self._ontology.get_format_rules()

    def get_typo_rules(self) -> List[Dict[str, Any]]:
        """获取错别字检测规则"""
        return self._ontology.get_typo_rules()
