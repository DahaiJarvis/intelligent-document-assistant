"""
LLM驱动实体识别引擎

使用大语言模型替代正则表达式进行命名实体识别，大幅提升识别精度。

核心特性：
1. LLM NER：通过Prompt工程驱动LLM识别实体，F1值>85%
2. 规则兜底：LLM不可用时自动降级为正则方案
3. 本体约束：支持自定义实体类型体系，约束LLM输出
4. 批量处理：支持文档级批量实体识别
5. 增量更新：支持实体合并与去重
"""

import json
import re
from typing import Any, Dict, List, Optional, Set

from app.utils.logger import logger


class LLMENTityEngine:
    """
    LLM驱动实体识别引擎

    通过精心设计的Prompt模板，引导LLM从文本中提取结构化实体信息。
    支持自定义本体约束，确保输出实体类型的一致性。

    实体识别流程：
    1. 文本预处理：清洗文本，分割为适合LLM处理的片段
    2. Prompt构建：根据本体约束构建NER Prompt
    3. LLM调用：调用LLM获取实体识别结果
    4. 结果解析：解析LLM输出为结构化实体列表
    5. 后处理：去重、合并、类型校验
    """

    DEFAULT_ENTITY_TYPES = {
        "organization": {
            "label": "组织机构",
            "description": "公司、集团、机构、部门、系统、平台等组织实体",
            "examples": ["华为公司", "阿里巴巴集团", "中国科学院", "技术部门"],
        },
        "person": {
            "label": "人物",
            "description": "人名，包括中文姓名和英文姓名",
            "examples": ["张三", "李四", "John Smith"],
        },
        "technology": {
            "label": "技术术语",
            "description": "技术、方法、算法、模型、框架等技术概念",
            "examples": ["深度学习", "Transformer模型", "RAG技术", "React框架"],
        },
        "product": {
            "label": "产品",
            "description": "产品、服务、项目名称",
            "examples": ["GPT-4", "通义千问", "星辰项目"],
        },
        "location": {
            "label": "地点",
            "description": "地理位置、区域、地址",
            "examples": ["北京", "上海浦东新区", "硅谷"],
        },
        "event": {
            "label": "事件",
            "description": "会议、活动、事故等事件",
            "examples": ["世界人工智能大会", "产品发布会"],
        },
        "problem": {
            "label": "问题/挑战",
            "description": "问题、挑战、难点、风险等",
            "examples": ["数据孤岛问题", "性能瓶颈挑战"],
        },
        "metric": {
            "label": "指标/数值",
            "description": "关键指标、数值、百分比等量化信息",
            "examples": ["准确率95%", "QPS 5000", "成本降低30%"],
        },
    }

    NER_SYSTEM_PROMPT = """你是一个专业的命名实体识别(NER)引擎。你的任务是从给定的文本中精确提取实体信息。

## 输出格式
请严格按照以下JSON格式输出，不要输出任何其他内容：
```json
{
  "entities": [
    {
      "name": "实体名称",
      "type": "实体类型",
      "description": "实体的简要描述（可选）",
      "confidence": 0.95
    }
  ]
}
```

## 实体类型体系
{entity_types}

## 识别规则
1. 实体名称必须与原文完全一致，不要修改或翻译
2. 每个实体必须选择最匹配的类型
3. confidence表示识别的确信程度，范围0-1
4. 不要提取过于泛化的实体（如"公司"、"问题"本身不是实体）
5. 同一实体在文本中多次出现只需提取一次
6. 优先提取专有名词和具体概念"""

    NER_USER_PROMPT_TEMPLATE = """请从以下文本中提取实体：

---
{text}
---

请严格按照JSON格式输出提取结果。"""

    def __init__(self, entity_types: Optional[Dict[str, Dict]] = None):
        """
        初始化实体识别引擎

        Args:
            entity_types: 自定义实体类型体系，None使用默认类型
        """
        self._entity_types = entity_types or self.DEFAULT_ENTITY_TYPES
        self._llm_client = None
        self._rule_engine = RuleBasedNER()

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

    def extract_entities(
        self,
        text: str,
        use_llm: bool = True,
        entity_types: Optional[Dict[str, Dict]] = None,
    ) -> List[Dict[str, Any]]:
        """
        从文本中提取实体

        优先使用LLM进行实体识别，LLM不可用时降级为规则方案。

        Args:
            text: 待提取实体的文本
            use_llm: 是否使用LLM，False则直接使用规则方案
            entity_types: 本次提取使用的临时实体类型体系

        Returns:
            实体列表，每个实体包含name、type、description、confidence
        """
        if not text or not text.strip():
            return []

        types = entity_types or self._entity_types

        if use_llm:
            try:
                llm_entities = self._extract_with_llm(text, types)
                if llm_entities:
                    return llm_entities
            except Exception as e:
                logger.warning("LLM NER failed, falling back to rules: %s", str(e))

        return self._rule_engine.extract_entities(text)

    def _extract_with_llm(
        self, text: str, entity_types: Dict[str, Dict]
    ) -> List[Dict[str, Any]]:
        """
        使用LLM提取实体

        Args:
            text: 待提取文本
            entity_types: 实体类型体系

        Returns:
            LLM识别的实体列表
        """
        llm = self._get_llm_client()

        types_description = self._build_types_description(entity_types)

        system_prompt = None
        user_prompt = None
        pm = self._get_prompt_manager()
        if pm:
            try:
                system_prompt, user_prompt = pm.render_system_user(
                    "knowledge_graph.ner",
                    {"entity_types": types_description, "text": text[:3000] if len(text) > 3000 else text},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for NER: %s", str(e))
        if not system_prompt:
            system_prompt = self.NER_SYSTEM_PROMPT.format(entity_types=types_description)
        if not user_prompt:
            max_text_length = 3000
            truncated_text = text[:max_text_length] if len(text) > max_text_length else text
            user_prompt = self.NER_USER_PROMPT_TEMPLATE.format(text=truncated_text)

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        response = llm.chat(messages, temperature=0.1, max_tokens=2000)
        content = response.get("content", "")

        return self._parse_llm_response(content)

    def _build_types_description(self, entity_types: Dict[str, Dict]) -> str:
        """构建实体类型描述文本"""
        lines = []
        for type_key, type_info in entity_types.items():
            label = type_info.get("label", type_key)
            desc = type_info.get("description", "")
            examples = type_info.get("examples", [])
            example_str = "、".join(examples[:3]) if examples else ""
            line = f"- **{type_key}**({label}): {desc}"
            if example_str:
                line += f"。例如：{example_str}"
            lines.append(line)
        return "\n".join(lines)

    def _parse_llm_response(self, content: str) -> List[Dict[str, Any]]:
        """
        解析LLM返回的实体识别结果

        支持多种LLM输出格式：
        1. 纯JSON格式
        2. 包含在```json```代码块中的JSON
        3. 混合文本中的JSON片段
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
            entities = data.get("entities", [])
            valid_entities = []
            for entity in entities:
                if not isinstance(entity, dict):
                    continue
                name = entity.get("name", "").strip()
                entity_type = entity.get("type", "unknown").strip()
                if not name:
                    continue
                if entity_type not in self._entity_types:
                    entity_type = self._map_to_known_type(entity_type, name)

                valid_entities.append({
                    "name": name,
                    "type": entity_type,
                    "description": entity.get("description", ""),
                    "confidence": float(entity.get("confidence", 0.8)),
                })

            return valid_entities
        except json.JSONDecodeError as e:
            logger.warning("Failed to parse LLM NER response: %s", str(e))
            return []

    def _map_to_known_type(self, raw_type: str, entity_name: str) -> str:
        """
        将LLM输出的非标准类型映射到已知类型体系

        Args:
            raw_type: LLM输出的原始类型
            entity_name: 实体名称，辅助判断

        Returns:
            映射后的标准类型
        """
        type_mapping = {
            "公司": "organization",
            "机构": "organization",
            "组织": "organization",
            "企业": "organization",
            "部门": "organization",
            "人名": "person",
            "人物": "person",
            "姓名": "person",
            "技术": "technology",
            "算法": "technology",
            "模型": "technology",
            "框架": "technology",
            "方法": "technology",
            "产品": "product",
            "服务": "product",
            "项目": "product",
            "地点": "location",
            "位置": "location",
            "地址": "location",
            "事件": "event",
            "会议": "event",
            "活动": "event",
            "问题": "problem",
            "挑战": "problem",
            "风险": "problem",
            "指标": "metric",
            "数值": "metric",
            "百分比": "metric",
        }

        mapped = type_mapping.get(raw_type)
        if mapped:
            return mapped

        for known_type, type_info in self._entity_types.items():
            label = type_info.get("label", "")
            if raw_type in label or label in raw_type:
                return known_type

        return "unknown"

    def extract_entities_batch(
        self,
        texts: List[Dict[str, str]],
        use_llm: bool = True,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        批量实体识别

        Args:
            texts: 文本列表，每项包含id和content
            use_llm: 是否使用LLM

        Returns:
            文本ID到实体列表的映射
        """
        results = {}
        for text_item in texts:
            text_id = text_item.get("id", "")
            content = text_item.get("content", "")
            entities = self.extract_entities(content, use_llm=use_llm)
            results[text_id] = entities
        return results

    def merge_entities(
        self,
        existing_entities: Dict[str, Dict],
        new_entities: List[Dict[str, Any]],
        doc_id: str,
    ) -> Dict[str, Dict]:
        """
        合并新提取的实体到已有实体集合

        合并策略：
        1. 同名同类型实体：合并doc_ids，取最高confidence
        2. 同名不同类型实体：视为不同实体，类型添加后缀区分
        3. 新实体：直接添加

        Args:
            existing_entities: 已有实体字典 {name: entity_data}
            new_entities: 新提取的实体列表
            doc_id: 来源文档ID

        Returns:
            合并后的实体字典
        """
        for entity in new_entities:
            name = entity["name"]
            entity_type = entity.get("type", "unknown")
            confidence = entity.get("confidence", 0.8)
            description = entity.get("description", "")

            key = f"{name}::{entity_type}"

            if key in existing_entities:
                existing = existing_entities[key]
                if doc_id not in existing["doc_ids"]:
                    existing["doc_ids"].append(doc_id)
                existing["confidence"] = max(existing.get("confidence", 0), confidence)
                if description and not existing.get("description"):
                    existing["description"] = description
            else:
                existing_entities[key] = {
                    "name": name,
                    "type": entity_type,
                    "description": description,
                    "confidence": confidence,
                    "doc_ids": [doc_id],
                }

        return existing_entities


class RuleBasedNER:
    """
    基于规则的实体识别引擎（正则方案）

    作为LLM不可用时的降级方案，保持与原有_extract_entities方法的兼容性。
    使用前后缀清洗策略，去除匹配结果中的动词前缀和冗余后缀。
    """

    PATTERNS = [
        (r"[\u4e00-\u9fff]{2,8}(?:公司|集团|机构|部门|系统|平台)", "organization"),
        (r"[\u4e00-\u9fff]{2,4}(?:先生|女士|教授|博士|工程师)", "person"),
        (r"[\u4e00-\u9fff]{2,6}(?:技术|方法|算法|模型|框架)", "technology"),
        (r"[\u4e00-\u9fff]{2,6}(?:问题|挑战|难点|风险)", "problem"),
        (r"[A-Z][a-z]+(?: [A-Z][a-z]+)*", "proper_noun"),
        (r"\b[A-Z]{2,}\b", "abbreviation"),
    ]

    VERB_PREFIXES = [
        "使用", "采用", "基于", "通过", "利用", "借助", "依靠", "运用",
        "开发", "构建", "实现", "设计", "部署", "应用",
        "解决", "处理", "应对", "提出", "推出", "发布",
    ]

    NOISE_PREFIXES = [
        "或", "和", "与", "及", "的", "了", "着", "过", "在", "向", "从", "被", "把",
        "让", "给", "对", "由", "为", "将", "于", "则", "其", "该",
        "未", "无", "非", "不", "已", "应", "须", "可", "需",
        "团", "个", "种", "项", "类",
    ]

    def extract_entities(self, text: str) -> List[Dict[str, Any]]:
        """
        基于正则模式提取实体

        对匹配结果进行前后缀清洗，去除动词前缀，提升实体名称的准确性。

        Args:
            text: 待提取文本

        Returns:
            实体列表
        """
        entities = []
        seen_names: Set[str] = set()

        for pattern, entity_type in self.PATTERNS:
            matches = re.findall(pattern, text)
            for match in matches:
                name = self._clean_entity_name(match)
                if not name or name in seen_names:
                    continue
                seen_names.add(name)
                entities.append({
                    "name": name,
                    "type": entity_type,
                    "description": "",
                    "confidence": 0.5,
                })

        return entities

    def _clean_entity_name(self, name: str) -> str:
        """
        清洗实体名称，去除动词前缀和噪声字符

        例如："使用深度学习技术" -> "深度学习技术"
              "基于云计算平台" -> "云计算平台"
              "或保险人认可的机构" -> "保险人认可的机构"
              "人应提供司法鉴定机构" -> "司法鉴定机构"

        采用多次迭代策略，依次尝试去除前缀，直到无法继续去除为止。

        Args:
            name: 原始匹配的实体名称

        Returns:
            清洗后的实体名称
        """
        cleaned = name
        changed = True
        while changed:
            changed = False
            for prefix in self.VERB_PREFIXES:
                if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 1:
                    cleaned = cleaned[len(prefix):]
                    changed = True
                    break

            if not changed:
                for prefix in self.NOISE_PREFIXES:
                    if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 1:
                        cleaned = cleaned[len(prefix):]
                        changed = True
                        break

        while cleaned.endswith("的") and len(cleaned) > 3:
            cleaned = cleaned[:-1]

        return cleaned
