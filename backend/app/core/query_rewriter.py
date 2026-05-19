"""
查询改写模块

本模块负责优化用户查询以提升检索质量，是RAG检索的前置处理组件。

五种核心改写策略：
1. HyDE (Hypothetical Document Embeddings)：
   让LLM生成假设性回答，用回答的向量代替查询向量进行检索。
   原理：假设性回答与真实文档在向量空间中更接近。

2. 查询扩展 (Query Expansion)：
   生成查询的同义表达和相关子查询，扩大检索覆盖面。
   适用于短查询和模糊查询。

3. 查询分解 (Query Decomposition)：
   将复杂查询分解为多个子问题，分别检索后合并结果。
   适用于多跳推理场景。

4. 指代消解 (Coreference Resolution)：
   将查询中的代词和指代词替换为对话历史中的具体实体。
   适用于多轮对话场景。

5. 纠正性扩展 (Corrective Expansion)：
   当检索结果相关性不足时，生成不同角度的替代查询。
   用于Self-RAG纠正策略。

使用场景：
- 用户查询过短（<5字）：使用HyDE + 查询扩展
- 用户查询含多个问题：使用查询分解
- 用户查询模糊/口语化：使用查询扩展
- 多轮对话含指代词：使用指代消解
- 检索结果不相关：使用纠正性扩展

使用示例：
    rewriter = QueryRewriter.get_instance()
    result = rewriter.rewrite("它是什么?", strategy="auto", chat_history=history)
    print(result["rewritten_query"])  # "RAG是什么?"
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class QueryRewriter(SingletonService):
    """
    查询改写器 - 优化用户查询以提升检索质量

    五种改写策略：
    1. HyDE (Hypothetical Document Embeddings)：
       让LLM生成假设性回答，用回答的向量代替查询向量进行检索。
       原理：假设性回答与真实文档在向量空间中更接近。

    2. 查询扩展 (Query Expansion)：
       生成查询的同义表达和相关子查询，扩大检索覆盖面。
       适用于短查询和模糊查询。

    3. 查询分解 (Query Decomposition)：
       将复杂查询分解为多个子问题，分别检索后合并结果。
       适用于多跳推理场景。

    4. 指代消解 (Coreference Resolution)：
       将查询中的代词和指代词替换为对话历史中的具体实体。
       适用于多轮对话场景。

    5. 纠正性扩展 (Corrective Expansion)：
       当检索结果相关性不足时，生成不同角度的替代查询。
       用于Self-RAG纠正策略。

    内部状态：
        _llm: LLM客户端实例，用于生成改写内容
        _prompt_manager: Prompt管理器，用于加载和渲染模板

    使用场景：
    - 用户查询过短（<5字）：使用HyDE + 查询扩展
    - 用户查询含多个问题：使用查询分解
    - 用户查询模糊/口语化：使用查询扩展
    """

    def initialize(self):
        """
        初始化查询改写器

        初始化内容：
        - _llm: LLM客户端实例，延迟配置
        - _prompt_manager: Prompt管理器实例
        """
        self._llm = None
        self._prompt_manager = None
        self._init_prompt_manager()
        logger.info("QueryRewriter initialized")

    def _init_prompt_manager(self) -> None:
        """
        初始化Prompt管理器（使用单例）

        尝试获取已存在的PromptManager实例，
        如果不存在则创建新实例。
        """
        try:
            from app.core.prompt_manager import PromptManager
            pm = PromptManager.get_instance()
            if pm is None:
                import os
                prompts_dir = os.path.join(os.path.dirname(__file__), "..", "prompts")
                prompts_dir = os.path.normpath(prompts_dir)
                pm = PromptManager(prompts_dir=prompts_dir)
            self._prompt_manager = pm
        except Exception as e:
            logger.warning("PromptManager init failed for QueryRewriter: %s", str(e))
            self._prompt_manager = None

    def _render_prompt(self, prompt_id: str, variables: Dict[str, Any], fallback: str) -> str:
        """
        渲染Prompt模板，如果模板不存在则使用fallback

        Args:
            prompt_id: Prompt模板ID
            variables: 模板变量
            fallback: 降级Prompt文本

        Returns:
            渲染后的Prompt文本
        """
        if self._prompt_manager:
            try:
                template = self._prompt_manager.get_prompt(prompt_id)
                if template:
                    return self._prompt_manager.render(prompt_id, variables)
            except Exception as e:
                logger.warning("Prompt render failed for %s: %s", prompt_id, str(e))
        return fallback

    def configure(self, llm=None) -> None:
        """
        配置LLM客户端

        Args:
            llm: LLM客户端实例
        """
        self._llm = llm

    def rewrite(
        self,
        query: str,
        strategy: str = "auto",
        knowledge_base_id: Optional[str] = None,
        chat_history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        查询改写入口

        处理流程：
        1. 自动选择策略（如果strategy="auto"）
        2. 执行指代消解（如果有对话历史）
        3. 根据策略执行相应改写
        4. 返回改写结果

        Args:
            query: 原始查询
            strategy: 改写策略
                - auto: 自动选择
                - hyde: HyDE假设性文档
                - expansion: 查询扩展
                - decomposition: 查询分解
                - coreference: 仅指代消解
                - hyde_expansion: HyDE + 扩展
            knowledge_base_id: 知识库ID（用于上下文感知改写）
            chat_history: 对话历史，用于指代消解

        Returns:
            包含以下字段的字典：
            - original_query: 原始查询
            - strategy: 使用的策略
            - rewritten_query: 改写后的查询
            - expanded_queries: 扩展查询列表
            - hyde_document: HyDE生成的假设性文档
        """
        if strategy == "auto":
            strategy = self._select_strategy(query, chat_history)

        resolved_query = self._resolve_coreference(query, chat_history)

        result = {
            "original_query": query,
            "strategy": strategy,
            "rewritten_query": resolved_query,
            "expanded_queries": [],
            "hyde_document": None,
        }

        try:
            if strategy == "hyde":
                hyde_doc = self._generate_hyde(resolved_query)
                if hyde_doc:
                    result["hyde_document"] = hyde_doc
                    result["rewritten_query"] = hyde_doc

            elif strategy == "expansion":
                expanded = self._expand_query(resolved_query)
                if expanded:
                    result["expanded_queries"] = expanded
                    result["rewritten_query"] = " ".join([resolved_query] + expanded[:2])

            elif strategy == "decomposition":
                sub_queries = self._decompose_query(resolved_query)
                if sub_queries:
                    result["expanded_queries"] = sub_queries

            elif strategy == "hyde_expansion":
                hyde_doc = self._generate_hyde(resolved_query)
                expanded = self._expand_query(resolved_query)
                if hyde_doc:
                    result["hyde_document"] = hyde_doc
                    result["rewritten_query"] = hyde_doc
                if expanded:
                    result["expanded_queries"] = expanded

            elif strategy == "coreference":
                result["rewritten_query"] = resolved_query
                expanded = self._expand_query(resolved_query)
                if expanded:
                    result["expanded_queries"] = expanded

        except Exception as e:
            logger.error("Query rewrite failed: %s", str(e))

        return result

    @staticmethod
    def _select_strategy(query: str, chat_history: Optional[List[Dict[str, str]]] = None) -> str:
        """
        自动选择改写策略

        选择规则（按优先级）：
        1. 有对话历史且查询含指代词 → coreference
        2. 查询过短（<5字）→ hyde_expansion
        3. 包含"和"、"与"、"同时"等连接词 → decomposition
        4. 口语化表达 → expansion
        5. 默认 → hyde

        Args:
            query: 用户查询
            chat_history: 对话历史

        Returns:
            策略名称字符串
        """
        if chat_history and len(chat_history) > 0:
            coref_patterns = [
                r"它|他|她|这个|那个|这些|那些|其|此",
                r"上面|前面|之前|刚才|上次",
                r"呢|还|也|又|再",
            ]
            if any(re.search(p, query) for p in coref_patterns):
                return "coreference"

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

    def _resolve_coreference(
        self,
        query: str,
        chat_history: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        """
        指代消解 - 将查询中的代词和指代词替换为具体实体

        多轮对话中用户常使用"它"、"这个"、"上面"等指代词，
        需要根据对话历史还原具体指代对象，否则检索无法匹配。

        处理流程：
        1. 检查是否有对话历史
        2. 检查查询是否包含指代词
        3. 优先使用LLM进行语义消解
        4. LLM不可用时使用规则消解

        示例：
        - 用户: "什么是RAG?" → 系统: "RAG是检索增强生成..."
        - 用户: "它的原理是什么?" → "RAG的原理是什么?"

        Args:
            query: 用户查询
            chat_history: 对话历史

        Returns:
            消解后的查询
        """
        if not chat_history or len(chat_history) == 0:
            return query

        coref_indicators = [
            "它", "他", "她", "这个", "那个", "这些", "那些",
            "其", "此", "上面", "前面", "之前", "刚才", "上次",
        ]
        has_coref = any(indicator in query for indicator in coref_indicators)
        if not has_coref:
            return query

        if self._llm is not None:
            return self._llm_coreference_resolution(query, chat_history)

        return self._rule_coreference_resolution(query, chat_history)

    def _llm_coreference_resolution(
        self,
        query: str,
        chat_history: List[Dict[str, str]],
    ) -> str:
        """
        使用LLM进行指代消解

        将对话历史和当前查询发送给LLM，
        让LLM识别指代词并替换为具体实体。

        Args:
            query: 用户查询
            chat_history: 对话历史

        Returns:
            消解后的查询
        """
        # 构建对话历史文本
        # 只取最近6条消息，避免Prompt过长
        history_text = ""
        for msg in chat_history[-6:]:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            # 根据角色添加前缀，便于LLM理解对话结构
            if role == "user":
                history_text += f"用户: {content}\n"
            elif role == "assistant":
                history_text += f"助手: {content}\n"

        # 构建指代消解Prompt
        # 优先使用模板管理器加载模板，失败时使用fallback
        prompt = self._render_prompt(
            "query_rewrite.coreference",
            {"history_text": history_text, "query": query},
            (
                "根据以下对话历史，将用户最新问题中的代词和指代词替换为具体实体。\n"
                "只输出替换后的完整问题，不要解释。\n\n"
                f"对话历史：\n{history_text}\n"
                f"用户最新问题：{query}\n\n"
                "替换后的问题："
            ),
        )

        try:
            # 调用LLM进行指代消解
            # temperature=0.0 保证输出稳定性，不希望LLM进行创造性改写
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=200,
            )
            # 提取LLM返回的消解结果
            resolved = result.get("content", "").strip()
            
            # 验证消解结果的有效性
            # 条件1：非空
            # 条件2：长度不小于原查询的50%（防止LLM输出过短或截断）
            if resolved and len(resolved) > len(query) * 0.5:
                logger.debug("Coreference resolved: %s -> %s", query, resolved)
                return resolved
        except Exception as e:
            # LLM调用失败，记录错误并降级到规则方案
            logger.error("LLM coreference resolution failed: %s", str(e))

        # LLM失败时，降级到规则方案
        return self._rule_coreference_resolution(query, chat_history)

    @staticmethod
    def _rule_coreference_resolution(
        query: str,
        chat_history: List[Dict[str, str]],
    ) -> str:
        """
        规则指代消解 - 基于对话历史的关键词替换

        从最近的用户消息中提取名词短语，替换查询中的指代词。
        这是一种简单的启发式方法，不依赖LLM。

        处理流程：
        1. 从最近的用户消息中提取关键词
        2. 构建指代词到关键词的映射
        3. 替换查询中的指代词

        Args:
            query: 用户查询
            chat_history: 对话历史

        Returns:
            消解后的查询
        """
        # 从对话历史中提取最近的用户查询（最多3条）
        # reversed保证从最新到最旧的顺序
        recent_user_queries = []
        for msg in reversed(chat_history):
            if msg.get("role") == "user" and msg.get("content", "").strip():
                recent_user_queries.append(msg["content"].strip())
            if len(recent_user_queries) >= 3:
                break

        # 如果没有历史用户查询，无法消解，直接返回原查询
        if not recent_user_queries:
            return query

        # 取最近的一条用户查询作为指代对象
        last_query = recent_user_queries[0]

        # 从最近的用户查询中提取名词短语
        # 匹配规则：2-8个连续汉字 或 2-20个连续英文字母
        # 这是一种启发式方法，无法识别所有名词，但能覆盖常见情况
        import re as _re
        nouns = _re.findall(
            r"[\u4e00-\u9fff]{2,8}|[A-Za-z]{2,20}",
            last_query,
        )

        # 如果没有提取到名词，无法消解
        if not nouns:
            return query

        # 开始消解：用提取到的第一个名词替换指代词
        resolved = query
        
        # 指代词到替换词的映射
        # "它/他/她/这个/那个" -> 第一个名词
        # "其" -> 第一个名词 + "的"（所有格形式）
        # "此" -> 第一个名词
        pronoun_map = {
            "它": nouns[0],
            "他": nouns[0],
            "她": nouns[0],
            "这个": nouns[0],
            "那个": nouns[0],
            "其": nouns[0] + "的",
            "此": nouns[0],
        }
        
        # 遍历映射表，替换查询中的指代词
        # 每个指代词只替换第一次出现的位置
        for pronoun, replacement in pronoun_map.items():
            if pronoun in resolved:
                resolved = resolved.replace(pronoun, replacement, 1)

        return resolved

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

        Args:
            query: 用户查询

        Returns:
            假设性文档文本，失败时返回None
        """
        # LLM未配置时无法生成，直接返回None
        if self._llm is None:
            return None

        # 构建HyDE Prompt
        # 要求LLM生成一段"看起来像真实文档"的内容
        # 关键点：不需要事实正确，重点是覆盖专业术语和结构化表达
        prompt = self._render_prompt(
            "query_rewrite.hyde",
            {"query": query},
            (
                "请根据以下问题，写一段详细的、专业的回答。"
                "不需要考虑回答是否完全正确，只需要写一段看起来像真实文档的内容。"
                "回答应该包含专业术语和详细解释，长度约200字。\n\n"
                f"问题：{query}\n\n回答："
            ),
        )

        try:
            # 调用LLM生成假设性文档
            # temperature=0.3：允许一定创造性，但不过度发散
            # max_tokens=300：限制长度，避免生成过长内容
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=300,
            )
            # 提取LLM生成的假设性文档
            hyde_doc = result.get("content", "").strip()
            
            # 记录调试日志，便于追踪HyDE效果
            if hyde_doc:
                logger.debug("HyDE generated for query: %s -> %s", query[:50], hyde_doc[:50])
            return hyde_doc if hyde_doc else None
        except Exception as e:
            # LLM调用失败，记录错误并返回None
            logger.error("HyDE generation failed: %s", str(e))
            return None

    def _expand_query(self, query: str) -> List[str]:
        """
        查询扩展 - 生成同义表达和相关子查询

        策略：
        1. LLM生成同义查询（优先）
        2. 规则扩展：提取关键词并添加同义词

        Args:
            query: 用户查询

        Returns:
            扩展查询列表（最多5个）
        """
        # 扩展查询列表
        expanded = []

        # 优先使用LLM进行语义扩展
        if self._llm is not None:
            llm_expanded = self._llm_expand(query)
            if llm_expanded:
                expanded.extend(llm_expanded)
        else:
            # LLM不可用时，使用规则扩展作为降级方案
            rule_expanded = self._rule_expand(query)
            expanded.extend(rule_expanded)

        # 限制返回数量，避免扩展过多导致检索开销过大
        return expanded[:5]

    def _llm_expand(self, query: str) -> List[str]:
        """
        使用LLM生成扩展查询

        让LLM从不同角度重新表述查询，
        生成同义表达和相关子查询。

        Args:
            query: 用户查询

        Returns:
            扩展查询列表
        """
        # LLM未配置时返回空列表
        if self._llm is None:
            return []

        # 构建查询扩展Prompt
        # 要求LLM生成3个不同角度的同义查询
        prompt = self._render_prompt(
            "query_rewrite.expansion",
            {"query": query},
            (
                "请为以下查询生成3个不同角度的同义查询，用于信息检索。\n"
                "要求：\n"
                "1. 保持原始查询的核心意图\n"
                "2. 使用不同的表达方式和词汇\n"
                "3. 每行一个查询，不要编号\n\n"
                f"原始查询：{query}"
            ),
        )

        try:
            # 调用LLM生成扩展查询
            # temperature=0.5：允许一定创造性，生成多样化的同义表达
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.5,
                max_tokens=200,
            )
            # 提取LLM返回的内容
            content = result.get("content", "").strip()
            if content:
                # 按换行符分割，得到多个扩展查询
                queries = [q.strip() for q in content.split("\n") if q.strip()]
                return queries
        except Exception as e:
            # LLM调用失败，记录错误
            logger.error("LLM query expansion failed: %s", str(e))

        # 失败时返回空列表
        return []

    @staticmethod
    def _rule_expand(query: str) -> List[str]:
        """
        规则扩展 - 基于同义词词典和模式替换

        当LLM不可用时作为降级方案。
        使用预定义的同义词词典进行词汇替换。

        Args:
            query: 用户查询

        Returns:
            扩展查询列表（最多3个）
        """
        # 同义词词典：关键词 -> 同义词列表
        # 覆盖常见的技术文档查询场景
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

        # 扩展查询列表
        expanded = []
        
        # 遍历同义词词典，查找查询中包含的关键词
        for word, syns in synonyms.items():
            if word in query:
                # 对每个同义词生成一个扩展查询
                # 限制每个关键词最多生成2个扩展，避免扩展过多
                for syn in syns[:2]:
                    expanded.append(query.replace(word, syn))

        # 限制返回数量
        return expanded[:3]

    def _decompose_query(self, query: str) -> List[str]:
        """
        查询分解 - 将复杂查询拆分为多个子问题

        适用于包含多个问题的复合查询。
        优先使用LLM进行语义分解，失败时使用规则分解。

        Args:
            query: 用户查询

        Returns:
            子问题列表
        """
        # LLM未配置时，直接使用规则分解
        if self._llm is None:
            return self._rule_decompose(query)

        # 构建查询分解Prompt
        # 要求LLM将复杂查询分解为2-3个独立的子问题
        prompt = self._render_prompt(
            "query_rewrite.decomposition",
            {"query": query},
            (
                "请将以下复杂查询分解为2-3个独立的子问题，每个子问题只包含一个核心问题。\n"
                "每行一个子问题，不要编号。\n\n"
                f"原始查询：{query}"
            ),
        )

        try:
            # 调用LLM进行查询分解
            # temperature=0.3：较低温度保证分解结果的稳定性
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=200,
            )
            # 提取LLM返回的内容
            content = result.get("content", "").strip()
            if content:
                # 按换行符分割，得到多个子问题
                sub_queries = [q.strip() for q in content.split("\n") if q.strip()]
                return sub_queries
        except Exception as e:
            # LLM调用失败，记录错误并降级到规则方案
            logger.error("Query decomposition failed: %s", str(e))

        # LLM失败时，降级到规则方案
        return self._rule_decompose(query)

    @staticmethod
    def _rule_decompose(query: str) -> List[str]:
        """
        规则分解 - 基于连接词拆分查询

        当LLM不可用时作为降级方案。
        使用预定义的分隔符拆分查询。

        Args:
            query: 用户查询

        Returns:
            子问题列表（最多3个）
        """
        # 分隔符列表：常见的连接词和标点
        # 按优先级排序，优先使用语义分隔符（和、与、以及）
        separators = ["和", "与", "以及", "同时", "并且", "还有", "，", "？"]
        
        # 初始部分列表，包含整个查询
        parts = [query]
        
        # 依次使用每个分隔符进行拆分
        # 每次拆分都会将parts中的每个部分进一步细分
        for sep in separators:
            new_parts = []
            for part in parts:
                # split(..., 1) 只在每个部分中拆分一次
                splits = part.split(sep, 1)
                new_parts.extend(splits)
            parts = new_parts

        # 过滤掉过短的部分（<2字符），限制最多返回3个子问题
        return [p.strip() for p in parts if len(p.strip()) > 2][:3]

    def corrective_expand(self, query: str) -> List[str]:
        """
        纠正性查询扩展 - 用于Self-RAG纠正策略

        当检索结果相关性不足时，生成不同角度的替代查询，
        扩大检索覆盖面以找到更相关的文档。

        与普通expand_query的区别：
        1. 更激进的扩展策略：生成更多替代查询
        2. 侧重于查询意图的不同理解方式
        3. 包含关键词提取和重组

        处理流程：
        1. 使用LLM生成纠正性扩展查询
        2. 使用规则生成补充查询
        3. 去重后返回

        Args:
            query: 原始查询

        Returns:
            替代查询列表（2-3个）
        """
        # 扩展查询列表
        expanded = []

        # 优先使用LLM生成纠正性扩展
        if self._llm is not None:
            llm_expanded = self._llm_corrective_expand(query)
            if llm_expanded:
                expanded.extend(llm_expanded)

        # 使用规则生成补充查询
        rule_expanded = self._rule_corrective_expand(query)
        expanded.extend(rule_expanded)

        # 去重：移除重复查询和与原查询相同的查询
        seen = set()
        unique = []
        for q in expanded:
            if q not in seen and q != query:
                seen.add(q)
                unique.append(q)

        # 限制返回数量
        return unique[:3]

    def _llm_corrective_expand(self, query: str) -> List[str]:
        """
        使用LLM生成纠正性扩展查询

        让LLM从不同角度重新表述查询，
        帮助检索到更相关的文档。

        Args:
            query: 用户查询

        Returns:
            扩展查询列表
        """
        # LLM未配置时返回空列表
        if self._llm is None:
            return []

        # 构建纠正性扩展Prompt
        # 明确告知LLM当前检索结果相关性不足，需要生成不同角度的查询
        prompt = self._render_prompt(
            "query_rewrite.corrective_expansion",
            {"query": query},
            (
                "当前检索结果与用户查询的相关性不足，请从不同角度重新表述查询，"
                "帮助检索到更相关的文档。\n\n"
                "要求：\n"
                "1. 生成2-3个不同角度的查询\n"
                "2. 可以换用同义词、更具体或更宽泛的表述\n"
                "3. 可以提取关键词重新组合\n"
                "4. 每行一个查询，不要编号\n\n"
                f"原始查询：{query}"
            ),
        )

        try:
            # 调用LLM生成纠正性扩展查询
            # temperature=0.6：较高温度允许更多样化的扩展
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.6,
                max_tokens=200,
            )
            # 提取LLM返回的内容
            content = result.get("content", "").strip()
            if content:
                # 按换行符分割，得到多个扩展查询
                queries = [q.strip() for q in content.split("\n") if q.strip()]
                return queries
        except Exception as e:
            # LLM调用失败，记录错误
            logger.error("LLM corrective expansion failed: %s", str(e))

        # 失败时返回空列表
        return []

    @staticmethod
    def _rule_corrective_expand(query: str) -> List[str]:
        """
        规则纠正性扩展 - 基于关键词提取和同义词替换

        当LLM不可用时作为降级方案。
        通过关键词重组和同义词替换生成替代查询。

        Args:
            query: 用户查询

        Returns:
            扩展查询列表（最多3个）
        """
        # 扩展查询列表
        expanded = []

        # 策略1：关键词逆序重组
        # 提取查询中的关键词（2-6个连续汉字 或 2-20个连续英文字母）
        keywords = re.findall(r"[\u4e00-\u9fff]{2,6}|[A-Za-z]{2,20}", query)
        if len(keywords) >= 2:
            # 将关键词逆序排列，生成新的查询
            reordered = " ".join(reversed(keywords))
            expanded.append(reordered)

        # 策略2：同义词替换
        # 同义词映射表：关键词 -> 同义词列表
        synonym_map = {
            "如何": ["怎么", "怎样", "什么方法"],
            "什么是": ["介绍一下", "解释一下", "说明"],
            "原理": ["机制", "原理", "工作机制", "实现方式"],
            "方法": ["方式", "途径", "方案", "步骤"],
            "区别": ["差异", "不同", "对比", "区分"],
            "原因": ["为什么", "起因", "因素"],
            "作用": ["功能", "用途", "效果"],
            "特点": ["特征", "特性", "优势"],
        }

        # 遍历同义词映射表，查找查询中包含的关键词
        for word, syns in synonym_map.items():
            if word in query:
                # 只使用第一个同义词，避免扩展过多
                for syn in syns[:1]:
                    new_query = query.replace(word, syn)
                    if new_query != query:
                        expanded.append(new_query)
                break

        # 策略3：截取查询前半部分
        # 适用于长查询，可能前半部分已经包含了核心意图
        if len(query) > 8:
            core = query[:len(query) // 2]
            expanded.append(core)

        # 限制返回数量
        return expanded[:3]

    def expand_query(self, query: str, num_expansions: int = 3, include_pseudo_doc: bool = True) -> Dict[str, Any]:
        """
        公开的查询扩展接口 - 生成同义查询和伪文档

        用于DeepFusionRetriever的多查询并行检索，提升短查询和模糊查询的召回率。

        工作流程：
        1. 使用LLM生成同义查询（2-3个不同角度的表达）
        2. 可选生成伪文档（Pseudo-document）：LLM根据查询生成假设性回答，
           用假设性回答的向量进行检索，因为假设性回答与真实文档在向量空间中更接近
        3. 并行检索所有扩展查询，合并去重后返回

        Args:
            query: 原始查询
            num_expansions: 生成的同义查询数量，默认3
            include_pseudo_doc: 是否生成伪文档，默认True

        Returns:
            {
                "original_query": str,
                "expanded_queries": List[str],
                "pseudo_document": Optional[str],
                "all_queries": List[str]  # 原始查询 + 扩展查询
            }
        """
        # 初始化结果字典
        result = {
            "original_query": query,
            "expanded_queries": [],
            "pseudo_document": None,
            "all_queries": [query],
        }

        # 生成扩展查询
        expanded = self._expand_query(query)
        if expanded:
            # 限制扩展查询数量
            result["expanded_queries"] = expanded[:num_expansions]
            # 合并原始查询和扩展查询
            result["all_queries"] = [query] + result["expanded_queries"]

        # 可选：生成伪文档
        if include_pseudo_doc:
            pseudo_doc = self._generate_pseudo_document(query)
            if pseudo_doc:
                result["pseudo_document"] = pseudo_doc

        return result

    def _generate_pseudo_document(self, query: str) -> Optional[str]:
        """
        生成伪文档（Pseudo-document）

        让LLM根据查询生成假设性回答，用假设性回答的向量代替查询向量进行检索。
        原理：假设性回答与真实文档在向量空间中更接近，能显著提升短查询和模糊查询的召回率。

        与HyDE的区别：
        - HyDE侧重于生成完整的假设性文档
        - 伪文档更精简，聚焦于查询相关的关键信息

        Args:
            query: 原始查询

        Returns:
            伪文档文本，失败时返回None
        """
        # LLM未配置时，降级到规则方案
        if self._llm is None:
            return self._rule_pseudo_document(query)

        # 构建伪文档生成Prompt
        # 要求LLM生成一段简短的假设性回答（50-100字）
        # 关键点：覆盖相关术语和概念，不需要确保事实正确
        prompt = (
            "请根据以下问题，生成一段简短的假设性回答（50-100字）。\n"
            "要求：\n"
            "1. 回答应包含可能出现在真实文档中的关键词和专业术语\n"
            "2. 不需要确保事实正确，重点是覆盖相关术语和概念\n"
            "3. 直接输出回答内容，不要加前缀说明\n\n"
            f"问题：{query}"
        )

        try:
            # 调用LLM生成伪文档
            # temperature=0.3：较低温度保证生成内容的稳定性
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=200,
            )
            # 提取LLM返回的内容
            content = result.get("content", "").strip()
            
            # 验证伪文档的有效性：非空且长度>10字符
            if content and len(content) > 10:
                logger.debug("Pseudo-document generated for query: %s -> %s", query[:30], content[:50])
                return content
        except Exception as e:
            # LLM调用失败，记录错误并降级到规则方案
            logger.error("Pseudo-document generation failed: %s", str(e))

        # LLM失败时，降级到规则方案
        return self._rule_pseudo_document(query)

    @staticmethod
    def _rule_pseudo_document(query: str) -> Optional[str]:
        """
        规则伪文档生成 - 当LLM不可用时的降级方案

        通过提取查询关键词并组合成简短描述。
        这是一种简单的启发式方法，效果不如LLM生成。

        Args:
            query: 用户查询

        Returns:
            伪文档文本
        """
        # 提取查询中的关键词
        # 匹配规则：2-6个连续汉字 或 2-20个连续英文字母 或 数字
        keywords = re.findall(r"[\u4e00-\u9fff]{2,6}|[A-Za-z]{2,20}|\d+", query)
        
        # 如果提取到至少2个关键词，组合成伪文档
        if len(keywords) >= 2:
            # 使用顿号连接关键词，生成简短描述
            pseudo = "关于" + "、".join(keywords[:5]) + "的相关内容介绍和说明。"
            return pseudo
        
        # 关键词不足时返回None
        return None
