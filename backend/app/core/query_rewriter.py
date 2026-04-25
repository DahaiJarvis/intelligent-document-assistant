import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class QueryRewriter(SingletonService):
    """
    查询改写器 - 优化用户查询以提升检索质量

    三种改写策略：
    1. HyDE (Hypothetical Document Embeddings)：
       让LLM生成假设性回答，用回答的向量代替查询向量进行检索。
       原理：假设性回答与真实文档在向量空间中更接近。

    2. 查询扩展 (Query Expansion)：
       生成查询的同义表达和相关子查询，扩大检索覆盖面。
       适用于短查询和模糊查询。

    3. 查询分解 (Query Decomposition)：
       将复杂查询分解为多个子问题，分别检索后合并结果。
       适用于多跳推理场景。

    使用场景：
    - 用户查询过短（<5字）：使用HyDE + 查询扩展
    - 用户查询含多个问题：使用查询分解
    - 用户查询模糊/口语化：使用查询扩展
    """

    def initialize(self):
        self._llm = None
        logger.info("QueryRewriter initialized")

    def configure(self, llm=None) -> None:
        self._llm = llm

    def rewrite(
        self,
        query: str,
        strategy: str = "auto",
        knowledge_base_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        查询改写入口

        Args:
            query: 原始查询
            strategy: 改写策略（auto/hyde/expansion/decomposition）
            knowledge_base_id: 知识库ID（用于上下文感知改写）

        Returns:
            包含 rewritten_query, expanded_queries, hyde_document 等信息的字典
        """
        if strategy == "auto":
            strategy = self._select_strategy(query)

        result = {
            "original_query": query,
            "strategy": strategy,
            "rewritten_query": query,
            "expanded_queries": [],
            "hyde_document": None,
        }

        try:
            if strategy == "hyde":
                hyde_doc = self._generate_hyde(query)
                if hyde_doc:
                    result["hyde_document"] = hyde_doc
                    result["rewritten_query"] = hyde_doc

            elif strategy == "expansion":
                expanded = self._expand_query(query)
                if expanded:
                    result["expanded_queries"] = expanded
                    result["rewritten_query"] = " ".join([query] + expanded[:2])

            elif strategy == "decomposition":
                sub_queries = self._decompose_query(query)
                if sub_queries:
                    result["expanded_queries"] = sub_queries

            elif strategy == "hyde_expansion":
                hyde_doc = self._generate_hyde(query)
                expanded = self._expand_query(query)
                if hyde_doc:
                    result["hyde_document"] = hyde_doc
                    result["rewritten_query"] = hyde_doc
                if expanded:
                    result["expanded_queries"] = expanded

        except Exception as e:
            logger.error("Query rewrite failed: %s", str(e))

        return result

    @staticmethod
    def _select_strategy(query: str) -> str:
        """
        自动选择改写策略

        规则：
        1. 查询过短（<5字）→ hyde_expansion
        2. 包含"和"、"与"、"同时"等连接词 → decomposition
        3. 口语化表达 → expansion
        4. 默认 → hyde
        """
        if len(query) < 5:
            return "hyde_expansion"

        decomposition_patterns = [
            r"和.*(?:区别|差异|不同|比较)",
            r"同时.*还",
            r"既.*又",
            r"不仅.*还",
            r"以及.*和",
        ]
        if any(re.search(p, query) for p in decomposition_patterns):
            return "decomposition"

        colloquial_patterns = [
            r"咋样|怎么样|好不好|行不行|能不能",
            r"啥|嘛|呗|啦|咯",
            r"怎么搞|怎么办|如何处理",
        ]
        if any(re.search(p, query) for p in colloquial_patterns):
            return "expansion"

        return "hyde"

    def _generate_hyde(self, query: str) -> Optional[str]:
        """
        HyDE - 生成假设性文档

        让LLM假设性地回答用户问题，生成的回答在向量空间中
        与真实文档更接近，从而提升检索召回率。

        原理：
        - 用户查询：短、模糊、口语化
        - 假设性回答：长、结构化、专业术语
        - 真实文档：长、结构化、专业术语
        - 因此假设性回答与真实文档的向量距离更近
        """
        if self._llm is None:
            return None

        prompt = (
            "请根据以下问题，写一段详细的、专业的回答。"
            "不需要考虑回答是否完全正确，只需要写一段看起来像真实文档的内容。"
            "回答应该包含专业术语和详细解释，长度约200字。\n\n"
            f"问题：{query}\n\n回答："
        )

        try:
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=300,
            )
            hyde_doc = result.get("content", "").strip()
            if hyde_doc:
                logger.debug("HyDE generated for query: %s -> %s", query[:50], hyde_doc[:50])
            return hyde_doc if hyde_doc else None
        except Exception as e:
            logger.error("HyDE generation failed: %s", str(e))
            return None

    def _expand_query(self, query: str) -> List[str]:
        """
        查询扩展 - 生成同义表达和相关子查询

        策略：
        1. LLM生成同义查询（优先）
        2. 规则扩展：提取关键词并添加同义词
        """
        expanded = []

        if self._llm is not None:
            llm_expanded = self._llm_expand(query)
            if llm_expanded:
                expanded.extend(llm_expanded)
        else:
            rule_expanded = self._rule_expand(query)
            expanded.extend(rule_expanded)

        return expanded[:5]

    def _llm_expand(self, query: str) -> List[str]:
        if self._llm is None:
            return []

        prompt = (
            "请为以下查询生成3个不同角度的同义查询，用于信息检索。\n"
            "要求：\n"
            "1. 保持原始查询的核心意图\n"
            "2. 使用不同的表达方式和词汇\n"
            "3. 每行一个查询，不要编号\n\n"
            f"原始查询：{query}"
        )

        try:
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.5,
                max_tokens=200,
            )
            content = result.get("content", "").strip()
            if content:
                queries = [q.strip() for q in content.split("\n") if q.strip()]
                return queries
        except Exception as e:
            logger.error("LLM query expansion failed: %s", str(e))

        return []

    @staticmethod
    def _rule_expand(query: str) -> List[str]:
        """
        规则扩展 - 基于同义词词典和模式替换

        当LLM不可用时作为降级方案
        """
        synonyms = {
            "怎么": ["如何", "怎样", "什么方法"],
            "区别": ["差异", "不同", "对比", "区分"],
            "方法": ["方式", "途径", "办法", "手段"],
            "问题": ["故障", "错误", "异常", "bug"],
            "配置": ["设置", "参数", "选项"],
            "安装": ["部署", "搭建", "配置"],
            "优化": ["改进", "提升", "调优"],
            "实现": ["开发", "编码", "编写"],
        }

        expanded = []
        for word, syns in synonyms.items():
            if word in query:
                for syn in syns[:2]:
                    expanded.append(query.replace(word, syn))

        return expanded[:3]

    def _decompose_query(self, query: str) -> List[str]:
        """
        查询分解 - 将复杂查询拆分为多个子问题

        适用于包含多个问题的复合查询
        """
        if self._llm is None:
            return self._rule_decompose(query)

        prompt = (
            "请将以下复杂查询分解为2-3个独立的子问题，每个子问题只包含一个核心问题。\n"
            "每行一个子问题，不要编号。\n\n"
            f"原始查询：{query}"
        )

        try:
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=200,
            )
            content = result.get("content", "").strip()
            if content:
                sub_queries = [q.strip() for q in content.split("\n") if q.strip()]
                return sub_queries
        except Exception as e:
            logger.error("Query decomposition failed: %s", str(e))

        return self._rule_decompose(query)

    @staticmethod
    def _rule_decompose(query: str) -> List[str]:
        """
        规则分解 - 基于连接词拆分查询

        当LLM不可用时作为降级方案
        """
        separators = ["和", "与", "以及", "同时", "并且", "还有", "，", "？"]
        parts = [query]
        for sep in separators:
            new_parts = []
            for part in parts:
                splits = part.split(sep, 1)
                new_parts.extend(splits)
            parts = new_parts

        return [p.strip() for p in parts if len(p.strip()) > 2][:3]
