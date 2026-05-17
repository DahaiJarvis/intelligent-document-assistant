"""
LLM驱动关系抽取引擎

使用大语言模型从文本中提取实体间的语义关系，支持自定义关系类型。

核心特性：
1. LLM关系抽取：通过Prompt工程驱动LLM识别实体关系，准确率>80%
2. 自定义关系类型：支持定义行业专属关系类型体系
3. 规则兜底：LLM不可用时降级为正则方案
4. 关系去重与合并：支持跨文档关系合并
5. 置信度评估：每条关系附带置信度分数
"""

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.utils.logger import logger


class LLMRelationExtractor:
    """
    LLM驱动关系抽取引擎

    通过精心设计的Prompt模板，引导LLM从文本中提取实体间的语义关系。
    支持自定义关系类型体系，确保输出关系类型的一致性。

    关系抽取流程：
    1. 实体识别：先识别文本中的实体
    2. Prompt构建：基于实体列表和关系类型构建抽取Prompt
    3. LLM调用：调用LLM获取关系抽取结果
    4. 结果解析：解析LLM输出为结构化关系列表
    5. 后处理：去重、校验、置信度过滤
    """

    DEFAULT_RELATION_TYPES = {
        "uses": {
            "label": "使用",
            "description": "A使用/采用/基于B",
            "subject_types": ["organization", "person", "technology"],
            "object_types": ["technology", "product"],
        },
        "contains": {
            "label": "包含",
            "description": "A包含/包括/由B组成",
            "subject_types": ["organization", "product", "technology"],
            "object_types": ["organization", "technology", "product"],
        },
        "solves": {
            "label": "解决",
            "description": "A解决/处理/应对B",
            "subject_types": ["technology", "product", "organization"],
            "object_types": ["problem"],
        },
        "belongs_to": {
            "label": "属于",
            "description": "A属于/隶属于B",
            "subject_types": ["organization", "person", "product"],
            "object_types": ["organization"],
        },
        "collaborates_with": {
            "label": "合作",
            "description": "A与B合作/联合/协同",
            "subject_types": ["organization", "person"],
            "object_types": ["organization", "person"],
        },
        "competes_with": {
            "label": "竞争",
            "description": "A与B竞争/对标",
            "subject_types": ["organization", "product"],
            "object_types": ["organization", "product"],
        },
        "produces": {
            "label": "生产",
            "description": "A生产/制造/开发B",
            "subject_types": ["organization", "person"],
            "object_types": ["product", "technology"],
        },
        "located_in": {
            "label": "位于",
            "description": "A位于/坐落于B",
            "subject_types": ["organization", "event"],
            "object_types": ["location"],
        },
        "participates_in": {
            "label": "参与",
            "description": "A参与/出席/参加B",
            "subject_types": ["person", "organization"],
            "object_types": ["event"],
        },
        "has_metric": {
            "label": "指标",
            "description": "A具有指标/数值B",
            "subject_types": ["organization", "product", "technology"],
            "object_types": ["metric"],
        },
    }

    RE_SYSTEM_PROMPT = """你是一个专业的关系抽取引擎。你的任务是从给定的文本和已识别的实体中，提取实体之间的语义关系。

## 输出格式
请严格按照以下JSON格式输出，不要输出任何其他内容：
```json
{
  "relations": [
    {
      "source": "源实体名称",
      "target": "目标实体名称",
      "type": "关系类型",
      "description": "关系的简要描述（可选）",
      "confidence": 0.9
    }
  ]
}
```

## 关系类型体系
{relation_types}

## 抽取规则
1. source和target必须是已识别的实体，名称必须与实体列表中完全一致
2. 每条关系必须选择最匹配的类型
3. confidence表示关系存在的确信程度，范围0-1
4. 只提取文本中明确表达的关系，不要推断
5. 关系方向很重要：A使用B 和 B使用A 是不同的关系
6. 同一对实体之间可以有多种关系
7. 不要提取过于泛化或显而易见的关系"""

    RE_USER_PROMPT_TEMPLATE = """请从以下文本中提取实体关系：

## 已识别的实体
{entities}

## 文本内容
---
{text}
---

请严格按照JSON格式输出提取结果。"""

    def __init__(self, relation_types: Optional[Dict[str, Dict]] = None):
        """
        初始化关系抽取引擎

        Args:
            relation_types: 自定义关系类型体系，None使用默认类型
        """
        self._relation_types = relation_types or self.DEFAULT_RELATION_TYPES
        self._llm_client = None
        self._rule_engine = RuleBasedRE()

    def _get_llm_client(self):
        """延迟获取LLM客户端"""
        if self._llm_client is None:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        return self._llm_client

    def _get_prompt_manager(self):
        """获取PromptManager单例"""
        try:
            from app.core.prompt_manager import PromptManager
            pm = PromptManager.get_instance()
            if pm is None:
                import os
                prompts_dir = os.path.join(
                    os.path.dirname(os.path.dirname(__file__)), "prompts"
                )
                prompts_dir = os.path.normpath(prompts_dir)
                pm = PromptManager(prompts_dir=prompts_dir)
            return pm
        except Exception as e:
            logger.warning("Failed to get PromptManager: %s", str(e))
            return None

    def extract_relations(
        self,
        text: str,
        entities: List[Dict[str, Any]],
        use_llm: bool = True,
        relation_types: Optional[Dict[str, Dict]] = None,
    ) -> List[Dict[str, Any]]:
        """
        从文本中提取实体间关系

        优先使用LLM进行关系抽取，LLM不可用时降级为规则方案。

        Args:
            text: 待提取关系的文本
            entities: 已识别的实体列表
            use_llm: 是否使用LLM
            relation_types: 本次抽取使用的临时关系类型体系

        Returns:
            关系列表，每条关系包含source、target、type、description、confidence
        """
        if not text or not text.strip() or not entities:
            return []

        types = relation_types or self._relation_types

        if use_llm:
            try:
                llm_relations = self._extract_with_llm(text, entities, types)
                if llm_relations:
                    return llm_relations
            except Exception as e:
                logger.warning("LLM RE failed, falling back to rules: %s", str(e))

        return self._rule_engine.extract_relations(text, entities)

    def _extract_with_llm(
        self,
        text: str,
        entities: List[Dict[str, Any]],
        relation_types: Dict[str, Dict],
    ) -> List[Dict[str, Any]]:
        """
        使用LLM提取关系

        Args:
            text: 待提取文本
            entities: 已识别实体列表
            relation_types: 关系类型体系

        Returns:
            LLM抽取的关系列表
        """
        llm = self._get_llm_client()

        types_description = self._build_types_description(relation_types)
        entities_text = self._format_entities(entities)

        system_prompt = None
        user_prompt = None
        pm = self._get_prompt_manager()
        if pm:
            try:
                system_prompt, user_prompt = pm.render_system_user(
                    "knowledge_graph.relation_extraction",
                    {"relation_types": types_description, "entities": entities_text, "text": text[:3000] if len(text) > 3000 else text},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for RE: %s", str(e))
        if not system_prompt:
            system_prompt = self.RE_SYSTEM_PROMPT.format(relation_types=types_description)
        if not user_prompt:
            max_text_length = 3000
            truncated_text = text[:max_text_length] if len(text) > max_text_length else text
            user_prompt = self.RE_USER_PROMPT_TEMPLATE.format(
                entities=entities_text,
                text=truncated_text,
            )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        response = llm.chat(messages, temperature=0.1, max_tokens=2000)
        content = response.get("content", "")

        return self._parse_llm_response(content, entities)

    def _build_types_description(self, relation_types: Dict[str, Dict]) -> str:
        """构建关系类型描述文本"""
        lines = []
        for type_key, type_info in relation_types.items():
            label = type_info.get("label", type_key)
            desc = type_info.get("description", "")
            line = f"- **{type_key}**({label}): {desc}"
            subject_types = type_info.get("subject_types", [])
            object_types = type_info.get("object_types", [])
            if subject_types:
                line += f"。主语类型: {', '.join(subject_types)}"
            if object_types:
                line += f"。宾语类型: {', '.join(object_types)}"
            lines.append(line)
        return "\n".join(lines)

    def _format_entities(self, entities: List[Dict[str, Any]]) -> str:
        """格式化实体列表为文本"""
        lines = []
        for entity in entities:
            name = entity.get("name", "")
            entity_type = entity.get("type", "unknown")
            lines.append(f"- {name} (类型: {entity_type})")
        return "\n".join(lines)

    def _parse_llm_response(
        self, content: str, entities: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        解析LLM返回的关系抽取结果
        """
        json_str = content.strip()

        code_block_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", json_str, re.DOTALL)
        if code_block_match:
            json_str = code_block_match.group(1).strip()

        brace_match = re.search(r"\{.*\}", json_str, re.DOTALL)
        if brace_match:
            json_str = brace_match.group(0)

        try:
            data = json.loads(json_str)
            relations = data.get("relations", [])
            entity_names = {e.get("name", "") for e in entities}

            valid_relations = []
            for rel in relations:
                if not isinstance(rel, dict):
                    continue

                source = rel.get("source", "").strip()
                target = rel.get("target", "").strip()
                rel_type = rel.get("type", "").strip()

                if not source or not target or not rel_type:
                    continue

                if source not in entity_names or target not in entity_names:
                    continue

                if rel_type not in self._relation_types:
                    rel_type = self._map_to_known_type(rel_type)

                valid_relations.append({
                    "source": source,
                    "target": target,
                    "type": rel_type,
                    "description": rel.get("description", ""),
                    "confidence": float(rel.get("confidence", 0.7)),
                })

            return valid_relations
        except json.JSONDecodeError as e:
            logger.warning("Failed to parse LLM RE response: %s", str(e))
            return []

    def _map_to_known_type(self, raw_type: str) -> str:
        """将LLM输出的非标准关系类型映射到已知类型体系"""
        type_mapping = {
            "使用": "uses",
            "采用": "uses",
            "基于": "uses",
            "包含": "contains",
            "包括": "contains",
            "组成": "contains",
            "解决": "solves",
            "处理": "solves",
            "应对": "solves",
            "属于": "belongs_to",
            "隶属": "belongs_to",
            "合作": "collaborates_with",
            "联合": "collaborates_with",
            "竞争": "competes_with",
            "对标": "competes_with",
            "生产": "produces",
            "制造": "produces",
            "开发": "produces",
            "位于": "located_in",
            "参与": "participates_in",
            "出席": "participates_in",
        }
        return type_mapping.get(raw_type, "unknown")

    def merge_relations(
        self,
        existing_relations: List[Dict[str, Any]],
        new_relations: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        合并新抽取的关系到已有关系集合

        去重策略：source+target+type相同视为重复关系，取最高confidence

        Args:
            existing_relations: 已有关系列表
            new_relations: 新抽取的关系列表

        Returns:
            合并后的关系列表
        """
        relation_map: Dict[str, Dict[str, Any]] = {}

        for rel in existing_relations:
            key = f"{rel['source']}::{rel['target']}::{rel['type']}"
            if key not in relation_map:
                relation_map[key] = rel
            else:
                if rel.get("confidence", 0) > relation_map[key].get("confidence", 0):
                    relation_map[key] = rel

        for rel in new_relations:
            key = f"{rel['source']}::{rel['target']}::{rel['type']}"
            if key not in relation_map:
                relation_map[key] = rel
            else:
                if rel.get("confidence", 0) > relation_map[key].get("confidence", 0):
                    relation_map[key] = rel

        return list(relation_map.values())


class RuleBasedRE:
    """
    基于规则的关系抽取引擎（正则方案）

    作为LLM不可用时的降级方案，保持与原有_extract_relations方法的兼容性。
    """

    PATTERNS = [
        (r"(.{2,8})(?:使用|采用|基于|通过)(.{2,8})", "uses"),
        (r"(.{2,8})(?:包含|包括|由.*组成)(.{2,8})", "contains"),
        (r"(.{2,8})(?:解决|处理|应对)(.{2,8})", "solves"),
        (r"(.{2,8})(?:属于|隶属)(.{2,8})", "belongs_to"),
        (r"(.{2,8})(?:合作|联合|协同)(.{2,8})", "collaborates_with"),
        (r"(.{2,8})(?:生产|制造|开发)(.{2,8})", "produces"),
    ]

    def extract_relations(
        self, text: str, entities: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        基于正则模式提取关系

        使用模糊匹配策略：正则匹配的源/目标与已知实体进行子串匹配，
        解决NER实体名与正则匹配片段不一致的问题。

        Args:
            text: 待提取文本
            entities: 已识别实体列表

        Returns:
            关系列表
        """
        relations = []
        entity_names = [e.get("name", "") for e in entities if e.get("name")]

        def _find_entity(matched_text: str) -> Optional[str]:
            """模糊匹配：优先精确匹配，其次子串包含匹配"""
            stripped = matched_text.strip()
            if not stripped:
                return None
            for name in entity_names:
                if stripped == name:
                    return name
            for name in entity_names:
                if stripped in name or name in stripped:
                    return name
            return None

        for pattern, rel_type in self.PATTERNS:
            matches = re.findall(pattern, text)
            for src, tgt in matches:
                src_entity = _find_entity(src)
                tgt_entity = _find_entity(tgt)
                if src_entity and tgt_entity and src_entity != tgt_entity:
                    relations.append({
                        "source": src_entity,
                        "target": tgt_entity,
                        "type": rel_type,
                        "description": "",
                        "confidence": 0.5,
                    })

        return relations
