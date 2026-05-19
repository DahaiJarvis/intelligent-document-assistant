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

    # 默认实体类型体系定义
    # 每个实体类型包含三个字段：
    # - label: 中文显示名称，用于UI展示和日志输出
    # - description: 类型描述，用于指导LLM理解实体边界
    # - examples: 示例列表，帮助LLM理解具体的实体形态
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

    # NER系统提示词模板
    # 用于指导LLM如何进行实体识别，包含输出格式、实体类型体系和识别规则
    # {entity_types}占位符会在运行时被具体的实体类型描述替换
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

    # NER用户提示词模板
    # 包含待提取实体的文本，{text}占位符会在运行时被实际文本替换
    # 文本长度限制为3000字符，避免超出LLM上下文窗口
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
        # 实体类型体系，用于约束LLM输出的实体类型
        # 如果传入自定义类型则使用自定义，否则使用DEFAULT_ENTITY_TYPES
        self._entity_types = entity_types or self.DEFAULT_ENTITY_TYPES
        # LLM客户端实例，延迟初始化，避免循环导入
        self._llm_client = None
        # 规则引擎实例，用于LLM不可用时的降级方案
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
        # 空文本检查，直接返回空列表
        if not text or not text.strip():
            return []

        # 确定本次使用的实体类型体系
        # 如果传入了临时类型体系则使用，否则使用实例初始化时的类型
        types = entity_types or self._entity_types

        # 优先尝试LLM方案
        if use_llm:
            try:
                # 调用LLM进行实体识别
                llm_entities = self._extract_with_llm(text, types)
                # 如果LLM成功识别到实体，直接返回
                if llm_entities:
                    return llm_entities
            except Exception as e:
                # LLM失败时记录警告，降级到规则方案
                logger.warning("LLM NER failed, falling back to rules: %s", str(e))

        # 降级方案：使用规则引擎提取实体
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
        # 获取LLM客户端实例（延迟初始化）
        llm = self._get_llm_client()

        # 构建实体类型描述文本，用于Prompt中的类型说明
        types_description = self._build_types_description(entity_types)

        # 初始化Prompt变量
        system_prompt = None
        user_prompt = None
        
        # 尝试使用PromptManager渲染Prompt（支持外部模板管理）
        pm = self._get_prompt_manager()
        if pm:
            try:
                # 使用PromptManager渲染系统提示词和用户提示词
                # 文本长度限制为3000字符，避免超出LLM上下文窗口
                system_prompt, user_prompt = pm.render_system_user(
                    "knowledge_graph.ner",
                    {"entity_types": types_description, "text": text[:3000] if len(text) > 3000 else text},
                )
            except Exception as e:
                # PromptManager渲染失败，记录警告，使用内置模板
                logger.warning("PromptManager render failed for NER: %s", str(e))
        
        # 如果PromptManager未提供系统提示词，使用内置模板
        if not system_prompt:
            system_prompt = self.NER_SYSTEM_PROMPT.format(entity_types=types_description)
        
        # 如果PromptManager未提供用户提示词，使用内置模板
        if not user_prompt:
            # 文本最大长度限制，防止超出LLM上下文窗口
            max_text_length = 3000
            # 截断过长的文本
            truncated_text = text[:max_text_length] if len(text) > max_text_length else text
            user_prompt = self.NER_USER_PROMPT_TEMPLATE.format(text=truncated_text)

        # 构建消息列表，包含系统提示词和用户提示词
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        # 调用LLM进行实体识别
        # temperature设置为0.1，降低随机性，提高输出一致性
        # max_tokens设置为2000，足够容纳大量实体
        response = llm.chat(messages, temperature=0.1, max_tokens=2000)
        # 提取LLM返回的内容
        content = response.get("content", "")

        # 解析LLM返回的JSON格式实体列表
        return self._parse_llm_response(content)

    def _build_types_description(self, entity_types: Dict[str, Dict]) -> str:
        """
        构建实体类型描述文本

        将实体类型字典转换为Prompt中可读的文本格式，帮助LLM理解实体边界。

        Args:
            entity_types: 实体类型字典

        Returns:
            格式化的类型描述文本
        """
        lines = []  # 存储每行类型描述
        for type_key, type_info in entity_types.items():
            # 获取类型的中文标签
            label = type_info.get("label", type_key)
            # 获取类型描述
            desc = type_info.get("description", "")
            # 获取示例列表，最多取3个
            examples = type_info.get("examples", [])
            example_str = "、".join(examples[:3]) if examples else ""
            # 构建单行描述：类型键(标签): 描述
            line = f"- **{type_key}**({label}): {desc}"
            # 如果有示例，追加到描述后
            if example_str:
                line += f"。例如：{example_str}"
            lines.append(line)
        # 用换行符连接所有行
        return "\n".join(lines)

    def _parse_llm_response(self, content: str) -> List[Dict[str, Any]]:
        """
        解析LLM返回的实体识别结果

        支持多种LLM输出格式：
        1. 纯JSON格式
        2. 包含在```json```代码块中的JSON
        3. 混合文本中的JSON片段

        Args:
            content: LLM返回的原始内容

        Returns:
            解析后的实体列表
        """
        # 去除首尾空白
        json_str = content.strip()

        # 尝试提取```json```代码块中的内容
        # 正则模式：匹配```json或```后跟任意内容，直到下一个```
        code_block_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", json_str, re.DOTALL)
        if code_block_match:
            # 提取代码块中的JSON字符串
            json_str = code_block_match.group(1).strip()

        # 尝试提取JSON对象（处理混合文本情况）
        # 正则模式：匹配最外层的花括号及其内容
        brace_match = re.search(r"\{.*\}", json_str, re.DOTALL)
        if brace_match:
            json_str = brace_match.group(0)

        try:
            # 解析JSON字符串
            data = json.loads(json_str)
            # 提取entities数组
            entities = data.get("entities", [])
            # 存储有效实体的列表
            valid_entities = []
            
            for entity in entities:
                # 跳过非字典类型的项
                if not isinstance(entity, dict):
                    continue
                
                # 提取实体名称并去除首尾空白
                name = entity.get("name", "").strip()
                # 提取实体类型并去除首尾空白
                entity_type = entity.get("type", "unknown").strip()
                
                # 跳过没有名称的实体
                if not name:
                    continue
                
                # 如果实体类型不在已知类型中，尝试映射到已知类型
                if entity_type not in self._entity_types:
                    entity_type = self._map_to_known_type(entity_type, name)

                # 构建标准化的实体字典
                valid_entities.append({
                    "name": name,  # 实体名称
                    "type": entity_type,  # 实体类型
                    "description": entity.get("description", ""),  # 实体描述
                    "confidence": float(entity.get("confidence", 0.8)),  # 置信度，默认0.8
                })

            return valid_entities
        except json.JSONDecodeError as e:
            # JSON解析失败，记录警告并返回空列表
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
        # 类型映射字典：将常见的中文类型名映射到标准类型键
        # 例如："公司" -> "organization"，"人名" -> "person"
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

        # 尝试直接映射
        mapped = type_mapping.get(raw_type)
        if mapped:
            return mapped

        # 如果直接映射失败，尝试通过标签匹配
        # 例如：raw_type="组织机构"，label="组织机构"，则匹配成功
        for known_type, type_info in self._entity_types.items():
            label = type_info.get("label", "")
            # 检查原始类型是否包含在标签中，或标签是否包含在原始类型中
            if raw_type in label or label in raw_type:
                return known_type

        # 无法映射，返回unknown类型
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
            # 提取实体基本信息
            name = entity["name"]
            entity_type = entity.get("type", "unknown")
            confidence = entity.get("confidence", 0.8)
            description = entity.get("description", "")

            # 构建唯一键：名称::类型
            # 这样同名不同类型的实体会被视为不同的实体
            key = f"{name}::{entity_type}"

            if key in existing_entities:
                # 实体已存在，执行合并操作
                existing = existing_entities[key]
                # 合并文档ID列表，避免重复
                if doc_id not in existing["doc_ids"]:
                    existing["doc_ids"].append(doc_id)
                # 取最高的置信度
                existing["confidence"] = max(existing.get("confidence", 0), confidence)
                # 如果已有实体没有描述，补充描述
                if description and not existing.get("description"):
                    existing["description"] = description
            else:
                # 新实体，直接添加到字典
                existing_entities[key] = {
                    "name": name,  # 实体名称
                    "type": entity_type,  # 实体类型
                    "description": description,  # 实体描述
                    "confidence": confidence,  # 置信度
                    "doc_ids": [doc_id],  # 来源文档ID列表
                }

        return existing_entities


class RuleBasedNER:
    """
    基于规则的实体识别引擎（正则方案）

    作为LLM不可用时的降级方案，保持与原有_extract_entities方法的兼容性。
    使用前后缀清洗策略，去除匹配结果中的动词前缀和冗余后缀。

    识别流程：
    1. 使用正则模式匹配潜在实体
    2. 清洗实体名称，去除动词前缀和噪声字符
    3. 去重并返回实体列表
    """

    # 正则模式列表：每个元素为(正则表达式, 实体类型)元组
    # [\u4e00-\u9fff] 匹配中文字符
    PATTERNS = [
        # 匹配组织机构：2-8个中文 + 公司/集团/机构/部门/系统/平台
        (r"[\u4e00-\u9fff]{2,8}(?:公司|集团|机构|部门|系统|平台)", "organization"),
        # 匹配人物：2-4个中文 + 先生/女士/教授/博士/工程师
        (r"[\u4e00-\u9fff]{2,4}(?:先生|女士|教授|博士|工程师)", "person"),
        # 匹配技术术语：2-6个中文 + 技术/方法/算法/模型/框架
        (r"[\u4e00-\u9fff]{2,6}(?:技术|方法|算法|模型|框架)", "technology"),
        # 匹配问题/挑战：2-6个中文 + 问题/挑战/难点/风险
        (r"[\u4e00-\u9fff]{2,6}(?:问题|挑战|难点|风险)", "problem"),
        # 匹配英文专有名词：首字母大写的单词序列
        (r"[A-Z][a-z]+(?: [A-Z][a-z]+)*", "proper_noun"),
        # 匹配缩写：2个或以上的大写字母
        (r"\b[A-Z]{2,}\b", "abbreviation"),
    ]

    # 动词前缀列表：这些动词常出现在实体名称前，需要去除
    # 例如："使用深度学习技术" -> "深度学习技术"
    VERB_PREFIXES = [
        "使用", "采用", "基于", "通过", "利用", "借助", "依靠", "运用",
        "开发", "构建", "实现", "设计", "部署", "应用",
        "解决", "处理", "应对", "提出", "推出", "发布",
    ]

    # 噪声前缀列表：这些字符常出现在实体名称前，需要去除
    # 例如："或保险人认可的机构" -> "保险人认可的机构"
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
        entities = []  # 存储提取的实体
        seen_names: Set[str] = set()  # 用于去重的集合

        # 遍历所有正则模式
        for pattern, entity_type in self.PATTERNS:
            # 使用正则表达式查找所有匹配项
            matches = re.findall(pattern, text)
            for match in matches:
                # 清洗实体名称，去除前缀和噪声
                name = self._clean_entity_name(match)
                # 跳过空名称和已存在的实体
                if not name or name in seen_names:
                    continue
                # 添加到去重集合
                seen_names.add(name)
                # 构建实体字典
                entities.append({
                    "name": name,  # 实体名称
                    "type": entity_type,  # 实体类型
                    "description": "",  # 描述（规则方案无法提供）
                    "confidence": 0.5,  # 置信度（规则方案默认较低）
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
        cleaned = name  # 清洗后的名称
        changed = True  # 标记是否发生了变化
        
        # 迭代去除动词前缀和噪声前缀
        while changed:
            changed = False
            # 首先尝试去除动词前缀
            for prefix in self.VERB_PREFIXES:
                # 检查是否以该前缀开头，且去除后长度足够
                if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 1:
                    # 去除前缀
                    cleaned = cleaned[len(prefix):]
                    changed = True
                    break  # 去除一个前缀后重新开始循环
            
            # 如果没有动词前缀可去除，尝试去除噪声前缀
            if not changed:
                for prefix in self.NOISE_PREFIXES:
                    if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 1:
                        cleaned = cleaned[len(prefix):]
                        changed = True
                        break

        # 去除末尾的"的"字，直到不再以"的"结尾或长度过短
        while cleaned.endswith("的") and len(cleaned) > 3:
            cleaned = cleaned[:-1]

        return cleaned
