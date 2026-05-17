"""
Prompt SPEC - 硬编码Prompt精确文本锁定文档

本文件从代码中逐字提取所有硬编码Prompt，作为模板化改造的验证基准。
任何YAML模板渲染结果必须与本文档中的基准文本完全一致。

生成时间: 2026-05-17
用途: SPEC基准 + 单元测试数据源

命名规范: {域}_{功能}[_{变体}]
"""

# ============================================================
# 域: RAG检索与回答 (smart_router.py)
# ============================================================

RAG_ANSWER_GENERATION_NORMAL = (
    "请基于以下参考资料回答用户问题。如果参考资料中没有相关信息，请明确说明。\n\n"
    "{ref_text}\n\n"
    "用户问题：{query}\n\n"
    "请给出准确、完整的回答，并在适当位置引用来源编号（如[来源1]）或文件名。"
)
RAG_ANSWER_GENERATION_NORMAL_VARS = ["ref_text", "query"]
RAG_ANSWER_GENERATION_NORMAL_SOURCE = "smart_router.py::_build_rag_prompt (L893, sections非空+无降级)"

RAG_ANSWER_GENERATION_DEGRADATION = (
    "请基于以下参考资料回答用户问题。\n\n"
    "重要提示：当前检索结果与您的问题相关性较低，以下参考资料可能不能直接回答您的问题。"
    "请优先明确告知用户未找到直接相关的信息，然后可以基于参考资料中可能相关的部分进行推测性回答，"
    "但必须明确标注哪些是推测内容。切勿基于不相关内容编造答案。\n\n"
    "{ref_text}\n\n"
    "用户问题：{query}\n\n"
    "请给出诚实、准确的回答。"
)
RAG_ANSWER_GENERATION_DEGRADATION_VARS = ["ref_text", "query"]
RAG_ANSWER_GENERATION_DEGRADATION_SOURCE = "smart_router.py::_build_rag_prompt (L893, sections非空+有降级)"

RAG_ANSWER_GENERATION_NO_CONTEXT = (
    "用户问题：{query}\n\n"
    "请根据你的知识回答。请注意，当前没有检索到相关的知识库内容，"
    "回答可能不够准确。如果不确定，请明确说明。"
)
RAG_ANSWER_GENERATION_NO_CONTEXT_VARS = ["query"]
RAG_ANSWER_GENERATION_NO_CONTEXT_SOURCE = "smart_router.py::_build_rag_prompt (L893, sections为空+无降级)"

RAG_ANSWER_GENERATION_DEGRADATION_NO_CONTEXT = (
    "用户问题：{query}\n\n"
    "当前没有检索到与您问题相关的知识库内容。"
    "请明确告知用户未找到相关信息，避免编造答案。"
    "如果可以根据通用知识回答，请明确说明这是基于通用知识而非知识库内容。"
)
RAG_ANSWER_GENERATION_DEGRADATION_NO_CONTEXT_VARS = ["query"]
RAG_ANSWER_GENERATION_DEGRADATION_NO_CONTEXT_SOURCE = "smart_router.py::_build_rag_prompt (L893, sections为空+有降级)"

RAG_KB_METADATA_QUERY = (
    "以下是知识库的详细信息：\n\n"
    "{kb_info}\n"
    "用户问题：{query}\n\n"
    "请根据以上知识库信息准确回答用户的问题。如果用户问文档数量，请直接给出准确数字。如果用户问文档列表，请列出所有文档名称。"
)
RAG_KB_METADATA_QUERY_VARS = ["kb_info", "query"]
RAG_KB_METADATA_QUERY_SOURCE = "smart_router.py::_handle_kb_metadata_query (L340)"

CHITCHAT_SYSTEM = (
    "你是一个友好的智能助手，请简洁地回复用户。注意参考对话上下文理解用户的意图。\n{date_info}"
)
CHITCHAT_SYSTEM_VARS = ["date_info"]
CHITCHAT_SYSTEM_SOURCE = "smart_router.py::_build_chitchat_messages (L530)"

# ============================================================
# 域: Agent推理 (agent_graph.py)
# ============================================================

AGENT_THOUGHT_ANALYSIS = (
    "分析用户问题，判断是否需要调用工具。\n\n"
    "可用工具：\n{tool_descriptions}\n"
    "{intent_hint}\n"
    "用户问题：{query}\n\n"
    "请用JSON格式回复：\n"
    '{{"needs_tool": true/false, "reason": "分析原因", "suggested_tools": ["工具名"]}}'
)
AGENT_THOUGHT_ANALYSIS_VARS = ["tool_descriptions", "intent_hint", "query"]
AGENT_THOUGHT_ANALYSIS_SOURCE = "agent_graph.py::ThoughtNode.execute (L230)"

AGENT_PLAN_GENERATION = (
    "基于以下分析，制定工具调用计划：\n\n"
    "{date_info}\n"
    "用户问题：{query}\n"
    "分析结果：{analysis}\n"
    "{intent_context}"
    "可用工具：{tool_details}\n\n"
    "请制定执行计划，用JSON格式回复：\n"
    '{{"steps": [{{"id": "step_1", "tool": "工具名", "params": {{}}, "purpose": "目的"}}]}}\n\n'
    "注意：params中的参数必须与工具的parameters_schema匹配。如果用户问题涉及相对日期（今天/明天/昨天等），请在搜索参数中使用绝对日期。"
)
AGENT_PLAN_GENERATION_VARS = ["date_info", "query", "analysis", "intent_context", "tool_details"]
AGENT_PLAN_GENERATION_SOURCE = "agent_graph.py::PlanNode.execute (L330)"

AGENT_RESPOND_GENERATION = (
    "基于以下信息回答用户问题，请给出准确、完整、有价值的回答。\n\n"
    "{date_context}\n\n"
    "用户问题：{query}\n\n"
    "工具执行结果：\n{context}\n\n"
    "要求：\n"
    "1. 综合以上信息回答，不要简单重复工具结果\n"
    "2. 如果工具结果包含搜索结果，请整合信息给出完整回答\n"
    "3. 如果工具结果不足以回答，请基于已有信息给出最佳回答并说明局限\n"
    "4. 使用中文回答\n"
    "5. 涉及日期时，请根据当前日期准确计算，不要混淆今天/明天/后天等相对日期"
)
AGENT_RESPOND_GENERATION_VARS = ["date_context", "query", "context"]
AGENT_RESPOND_GENERATION_SOURCE = "agent_graph.py::RespondNode.execute (L720)"

AGENT_OBSERVE_EVALUATION = (
    "评估工具执行结果：\n\n"
    "用户问题：{query}\n"
    "执行结果：\n{results_summary}\n\n"
    "请判断：\n"
    "1. 结果是否足以回答用户问题？→ respond\n"
    "2. 是否需要重新规划？→ replan\n"
    "3. 是否需要继续执行下一步？→ continue\n\n"
    '请用JSON格式回复：{{"decision": "respond/replan/continue", "reason": "原因"}}'
)
AGENT_OBSERVE_EVALUATION_VARS = ["query", "results_summary"]
AGENT_OBSERVE_EVALUATION_SOURCE = "agent_graph.py::ObserveNode.execute (L645)"

# ============================================================
# 域: 意图识别 (intent_detector.py)
# ============================================================

INTENT_LLM_DETECTION = (
    '判断以下用户查询的意图类型，只需返回JSON：\n\n'
    '用户查询："{query}"\n\n'
    "意图类型：\n"
    "- tool_call: 需要实时数据或外部工具（天气/新闻/搜索/CRM/OA等）\n"
    "- knowledge_qa: 知识性问答，可基于已有知识回答\n"
    "- chitchat: 闲聊打招呼\n\n"
    '返回：{{"intent": "tool_call/knowledge_qa/chitchat", "reason": "原因", "tool_name": "工具名(仅tool_call)"}}\n'
    "tool_name: web_search/crm_sales/oa_attendance"
)
INTENT_LLM_DETECTION_VARS = ["query"]
INTENT_LLM_DETECTION_SOURCE = "intent_detector.py::_llm_detect (L730)"

# ============================================================
# 域: 查询改写 (query_rewriter.py)
# ============================================================

QUERY_REWRITE_COREFERENCE = (
    "根据以下对话历史，将用户最新问题中的代词和指代词替换为具体实体。\n"
    "只输出替换后的完整问题，不要解释。\n\n"
    "对话历史：\n{history_text}\n"
    "用户最新问题：{query}\n\n"
    "替换后的问题："
)
QUERY_REWRITE_COREFERENCE_VARS = ["history_text", "query"]
QUERY_REWRITE_COREFERENCE_SOURCE = "query_rewriter.py::_llm_coreference_resolution (L260)"

QUERY_REWRITE_HYDE = (
    "请根据以下问题，写一段详细的、专业的回答。"
    "不需要考虑回答是否完全正确，只需要写一段看起来像真实文档的内容。"
    "回答应该包含专业术语和详细解释，长度约200字。\n\n"
    "问题：{query}\n\n回答："
)
QUERY_REWRITE_HYDE_VARS = ["query"]
QUERY_REWRITE_HYDE_SOURCE = "query_rewriter.py::_generate_hyde (L310)"

QUERY_REWRITE_EXPANSION = (
    "请为以下查询生成3个不同角度的同义查询，用于信息检索。\n"
    "要求：\n"
    "1. 保持原始查询的核心意图\n"
    "2. 使用不同的表达方式和词汇\n"
    "3. 每行一个查询，不要编号\n\n"
    "原始查询：{query}"
)
QUERY_REWRITE_EXPANSION_VARS = ["query"]
QUERY_REWRITE_EXPANSION_SOURCE = "query_rewriter.py::_llm_expand (L360)"

QUERY_REWRITE_DECOMPOSITION = (
    "请将以下复杂查询分解为2-3个独立的子问题，每个子问题只包含一个核心问题。\n"
    "每行一个子问题，不要编号。\n\n"
    "原始查询：{query}"
)
QUERY_REWRITE_DECOMPOSITION_VARS = ["query"]
QUERY_REWRITE_DECOMPOSITION_SOURCE = "query_rewriter.py::_decompose_query (L400)"

QUERY_REWRITE_CORRECTIVE_EXPANSION = (
    "当前检索结果与用户查询的相关性不足，请从不同角度重新表述查询，"
    "帮助检索到更相关的文档。\n\n"
    "要求：\n"
    "1. 生成2-3个不同角度的查询\n"
    "2. 可以换用同义词、更具体或更宽泛的表述\n"
    "3. 可以提取关键词重新组合\n"
    "4. 每行一个查询，不要编号\n\n"
    "原始查询：{query}"
)
QUERY_REWRITE_CORRECTIVE_EXPANSION_VARS = ["query"]
QUERY_REWRITE_CORRECTIVE_EXPANSION_SOURCE = "query_rewriter.py::_llm_corrective_expand (L460)"

# ============================================================
# 域: 检索与重排序 (deep_fusion_retriever.py / result_reranker.py)
# ============================================================

SELF_RAG_RELEVANCE_EVAL = (
    "请评估以下检索结果与用户查询的相关性。\n\n"
    "用户查询：{query}\n\n"
    "检索结果：\n{docs}\n\n"
    "请从以下维度评估：\n"
    "1. 语义相关性：检索文档是否与查询主题相关(0-1分)\n"
    "2. 信息充分性：检索文档是否包含足够信息回答问题(0-1分)\n"
    "3. 内容可信度：检索文档内容是否自洽(0-1分)\n\n"
    "请按以下格式输出(不要输出其他内容)：\n"
    "相关性:0.X\n"
    "充分性:0.X\n"
    "可信度:0.X\n"
    "综合:0.X\n"
    "原因:一句话说明"
)
SELF_RAG_RELEVANCE_EVAL_VARS = ["query", "docs"]
SELF_RAG_RELEVANCE_EVAL_SOURCE = "deep_fusion_retriever.py::_evaluate_relevance_with_llm (L1226)"

RERANK_LLM_RELEVANCE_SCORING = (
    "请评估以下文档与查询的相关性，只输出一个0到10的整数分数。\n"
    "10表示完全相关，0表示完全不相关。\n\n"
    "查询：{query}\n\n"
    "文档：{document}\n\n"
    "相关性分数："
)
RERANK_LLM_RELEVANCE_SCORING_VARS = ["query", "document"]
RERANK_LLM_RELEVANCE_SCORING_SOURCE = "result_reranker.py::_llm_rerank_single (L481)"

# ============================================================
# 域: 文档处理工具 (tools/document_tools.py)
# ============================================================

DOCUMENT_SUMMARY_BRIEF = "请用100字以内简要概括以下文档的核心内容：\n\n"
DOCUMENT_SUMMARY_BRIEF_VARS = []
DOCUMENT_SUMMARY_BRIEF_SOURCE = "document_tools.py::DocumentSummaryTool (L50, mode=brief)"

DOCUMENT_SUMMARY_DETAILED = "请用300字以内详细概括以下文档的主要内容，包括背景、方法、结论：\n\n"
DOCUMENT_SUMMARY_DETAILED_VARS = []
DOCUMENT_SUMMARY_DETAILED_SOURCE = "document_tools.py::DocumentSummaryTool (L50, mode=detailed)"

DOCUMENT_SUMMARY_KEY_POINTS = "请提取以下文档的关键要点，每个要点一行，用编号标记：\n\n"
DOCUMENT_SUMMARY_KEY_POINTS_VARS = []
DOCUMENT_SUMMARY_KEY_POINTS_SOURCE = "document_tools.py::DocumentSummaryTool (L50, mode=key_points)"

DOCUMENT_COMPARE = (
    "请对比以下两份文档的异同，从核心观点、数据事实、方法论、结论等维度分析：{focus_text}\n\n"
    "【文档A】\n{content_a}\n\n"
    "【文档B】\n{content_b}\n\n"
    "请按以下格式输出：\n"
    "1. 相同点\n2. 不同点\n3. 总结"
)
DOCUMENT_COMPARE_VARS = ["focus_text", "content_a", "content_b"]
DOCUMENT_COMPARE_SOURCE = "document_tools.py::DocumentCompareTool (L140)"

DOCUMENT_REPORT_RESEARCH = (
    "请基于以下参考内容，生成一份关于「{topic}」的研究报告。\n\n"
    "报告结构：\n"
    "## 一、研究背景\n## 二、研究方法\n## 三、主要发现\n## 四、结论与建议\n\n"
)
DOCUMENT_REPORT_RESEARCH_VARS = ["topic"]
DOCUMENT_REPORT_RESEARCH_SOURCE = "document_tools.py::ReportGeneratorTool (L190, type=research)"

DOCUMENT_REPORT_ANALYSIS = (
    "请基于以下参考内容，生成一份关于「{topic}」的分析报告。\n\n"
    "报告结构：\n"
    "## 一、现状概述\n## 二、问题分析\n## 三、解决方案\n## 四、实施建议\n\n"
)
DOCUMENT_REPORT_ANALYSIS_VARS = ["topic"]
DOCUMENT_REPORT_ANALYSIS_SOURCE = "document_tools.py::ReportGeneratorTool (L190, type=analysis)"

DOCUMENT_REPORT_SUMMARY = (
    "请基于以下参考内容，生成一份关于「{topic}」的综述报告。\n\n"
    "报告结构：\n"
    "## 一、概述\n## 二、分类梳理\n## 三、发展趋势\n## 四、总结\n\n"
)
DOCUMENT_REPORT_SUMMARY_VARS = ["topic"]
DOCUMENT_REPORT_SUMMARY_SOURCE = "document_tools.py::ReportGeneratorTool (L190, type=summary)"

# ============================================================
# 域: 长文档处理 (long_doc_processor.py)
# ============================================================

LONG_DOC_KEY_INFO_SYSTEM = "你是一个专业的文档分析助手，擅长提取文档中的关键信息。"
LONG_DOC_KEY_INFO_SYSTEM_SOURCE = "long_doc_processor.py::_extract_key_info (L431, system)"

LONG_DOC_KEY_INFO_USER = (
    '请从以下文本中提取关键信息，严格按照JSON格式输出：\n\n'
    "章节标题: {chapter_title}\n\n"
    "文本内容（前3000字）:\n"
    "{content}\n\n"
    "请输出以下JSON格式：\n"
    "```json\n"
    "{{\n"
    '  "core_arguments": ["核心论点1", "核心论点2"],\n'
    '  "key_data": ["关键数据1", "关键数据2"],\n'
    '  "conclusions": ["重要结论1", "重要结论2"],\n'
    '  "key_terms": ["关键术语1", "关键术语2"]\n'
    "}}\n"
    "```"
)
LONG_DOC_KEY_INFO_USER_VARS = ["chapter_title", "content"]
LONG_DOC_KEY_INFO_USER_SOURCE = "long_doc_processor.py::_extract_key_info (L431, user)"

LONG_DOC_SHARD_SUMMARY_SYSTEM = "你是一个专业的文档摘要生成助手，擅长提炼文档核心内容。"
LONG_DOC_SHARD_SUMMARY_SYSTEM_SOURCE = "long_doc_processor.py::_generate_shard_summary (L522, system)"

LONG_DOC_SHARD_SUMMARY_USER = (
    "请为以下章节生成简洁的摘要（200字以内），保留核心论点、关键数据和重要结论。\n\n"
    "章节标题: {chapter_title}\n\n"
    "关键信息:\n"
    "- 核心论点: {core_arguments}\n"
    "- 关键数据: {key_data}\n"
    "- 重要结论: {conclusions}\n\n"
    "文本内容（前2000字）:\n"
    "{content}"
)
LONG_DOC_SHARD_SUMMARY_USER_VARS = ["chapter_title", "core_arguments", "key_data", "conclusions", "content"]
LONG_DOC_SHARD_SUMMARY_USER_SOURCE = "long_doc_processor.py::_generate_shard_summary (L522, user)"

LONG_DOC_DOC_SUMMARY_SYSTEM = "你是一个专业的文档分析助手，擅长从多个章节摘要中提炼全局信息。"
LONG_DOC_DOC_SUMMARY_SYSTEM_SOURCE = "long_doc_processor.py::_generate_document_summary (L592, system)"

LONG_DOC_DOC_SUMMARY_USER = (
    "请根据以下各章节摘要，生成整个文档的全局摘要（500字以内），涵盖：\n"
    "1. 文档主题和核心内容\n"
    "2. 主要论点和关键发现\n"
    "3. 重要数据和结论\n\n"
    "各章节摘要:\n"
    "{combined_text}"
)
LONG_DOC_DOC_SUMMARY_USER_VARS = ["combined_text"]
LONG_DOC_DOC_SUMMARY_USER_SOURCE = "long_doc_processor.py::_generate_document_summary (L592, user)"

# ============================================================
# 域: 知识图谱 (graphrag_engine.py / llm_ner.py / llm_relation_extractor.py)
# ============================================================

GRAPHRAG_COMMUNITY_SUMMARY_SYSTEM = (
    "你是一个专业的知识图谱社区摘要生成器。你的任务是根据社区内的实体和关系，生成简洁的结构化摘要。\n\n"
    "## 输出格式\n"
    "请严格按照以下JSON格式输出，不要输出任何其他内容：\n"
    "```json\n"
    "{\n"
    '  "topic": "社区主题（一句话概括）",\n'
    '  "key_entities": ["关键实体1", "关键实体2", "关键实体3"],\n'
    '  "summary": "社区内容摘要（200字以内，涵盖核心实体和关系）",\n'
    '  "external_links": ["与其他社区的关联点1", "与其他社区的关联点2"]\n'
    "}\n"
    "```\n\n"
    "## 要求\n"
    "1. 主题要精炼，一针见血\n"
    "2. 关键实体选择最具代表性的3-5个\n"
    "3. 摘要要涵盖实体间的主要关系和核心信息\n"
    "4. 外部关联指可能与其他社区产生连接的实体或概念"
)
GRAPHRAG_COMMUNITY_SUMMARY_SYSTEM_VARS = []
GRAPHRAG_COMMUNITY_SUMMARY_SYSTEM_SOURCE = "graphrag_engine.py::SUMMARY_SYSTEM_PROMPT (L266)"

GRAPHRAG_COMMUNITY_SUMMARY_USER = (
    "社区编号: {community_id}\n"
    "实体数量: {entity_count}\n"
    "关系数量: {relation_count}\n\n"
    "实体列表:\n{entity_list}\n\n"
    "关系列表:\n{relation_list}"
)
GRAPHRAG_COMMUNITY_SUMMARY_USER_VARS = ["community_id", "entity_count", "relation_count", "entity_list", "relation_list"]
GRAPHRAG_COMMUNITY_SUMMARY_USER_SOURCE = "graphrag_engine.py::_generate_community_summary (L342)"

NER_SYSTEM_PROMPT = (
    "你是一个专业的命名实体识别(NER)引擎。你的任务是从给定的文本中精确提取实体信息。\n\n"
    "## 输出格式\n"
    "请严格按照以下JSON格式输出，不要输出任何其他内容：\n"
    "```json\n"
    "{\n"
    '  "entities": [\n'
    "    {\n"
    '      "name": "实体名称",\n'
    '      "type": "实体类型",\n'
    '      "description": "实体的简要描述（可选）",\n'
    '      "confidence": 0.95\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "```\n\n"
    "## 实体类型体系\n"
    "{entity_types}\n\n"
    "## 识别规则\n"
    "1. 实体名称必须与原文完全一致，不要修改或翻译\n"
    "2. 每个实体必须选择最匹配的类型\n"
    "3. confidence表示识别的确信程度，范围0-1\n"
    "4. 不要提取过于泛化的实体（如\"公司\"、\"问题\"本身不是实体）\n"
    "5. 同一实体在文本中多次出现只需提取一次\n"
    "6. 优先提取专有名词和具体概念"
)
NER_SYSTEM_PROMPT_VARS = ["entity_types"]
NER_SYSTEM_PROMPT_SOURCE = "llm_ner.py::NER_SYSTEM_PROMPT (L79)"

NER_USER_PROMPT = (
    "请从以下文本中提取实体：\n\n"
    "---\n"
    "{text}\n"
    "---\n\n"
    "请严格按照JSON格式输出提取结果。"
)
NER_USER_PROMPT_VARS = ["text"]
NER_USER_PROMPT_SOURCE = "llm_ner.py::NER_USER_PROMPT_TEMPLATE (L107)"

RE_SYSTEM_PROMPT = (
    "你是一个专业的关系抽取引擎。你的任务是从给定的文本和已识别的实体中，提取实体之间的语义关系。\n\n"
    "## 输出格式\n"
    "请严格按照以下JSON格式输出，不要输出任何其他内容：\n"
    "```json\n"
    "{\n"
    '  "relations": [\n'
    "    {\n"
    '      "source": "源实体名称",\n'
    '      "target": "目标实体名称",\n'
    '      "type": "关系类型",\n'
    '      "description": "关系的简要描述（可选）",\n'
    '      "confidence": 0.9\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "```\n\n"
    "## 关系类型体系\n"
    "{relation_types}\n\n"
    "## 抽取规则\n"
    "1. source和target必须是已识别的实体，名称必须与实体列表中完全一致\n"
    "2. 每条关系必须选择最匹配的类型\n"
    "3. confidence表示关系存在的确信程度，范围0-1\n"
    "4. 只提取文本中明确表达的关系，不要推断\n"
    "5. 关系方向很重要：A使用B 和 B使用A 是不同的关系\n"
    "6. 同一对实体之间可以有多种关系\n"
    "7. 不要提取过于泛化或显而易见的关系"
)
RE_SYSTEM_PROMPT_VARS = ["relation_types"]
RE_SYSTEM_PROMPT_SOURCE = "llm_relation_extractor.py::RE_SYSTEM_PROMPT (L99)"

RE_USER_PROMPT = (
    "请从以下文本中提取实体关系：\n\n"
    "## 已识别的实体\n"
    "{entities}\n\n"
    "## 文本内容\n"
    "---\n"
    "{text}\n"
    "---\n\n"
    "请严格按照JSON格式输出提取结果。"
)
RE_USER_PROMPT_VARS = ["entities", "text"]
RE_USER_PROMPT_SOURCE = "llm_relation_extractor.py::RE_USER_PROMPT_TEMPLATE (L129)"

# ============================================================
# 域: 评估 (quality_evaluator.py / ragas_evaluator.py / evaluation_pipeline.py)
# ============================================================

QUALITY_JUDGE_EVALUATION = (
    "你是一个专业的AI回答质量评估专家。请严格按以下标准对AI回答进行评分。\n\n"
    "评分标准（1-5分）：\n"
    "- 准确性：1=严重事实错误，2=有明显错误，3=小瑕疵，4=基本准确，5=完全准确\n"
    "- 相关性：1=完全偏题，2=大部分偏题，3=部分偏题，4=基本切题，5=完全切题\n"
    "- 完整性：1=严重遗漏，2=重要信息遗漏，3=部分遗漏，4=基本完整，5=完整全面\n"
    "- 清晰度：1=无法理解，2=难以理解，3=一般，4=清晰，5=非常清晰\n\n"
    "用户问题：{query}\n"
    "检索上下文：{context}\n"
    "AI回答：{answer}\n\n"
    "请严格按以下JSON格式输出，不要输出其他内容：\n"
    '{{"accuracy": X, "relevance": X, "completeness": X, "clarity": X, "reason": "简短理由"}}'
)
QUALITY_JUDGE_EVALUATION_VARS = ["query", "context", "answer"]
QUALITY_JUDGE_EVALUATION_SOURCE = "quality_evaluator.py::LLMJudgeEvaluator.EVALUATION_PROMPT_TEMPLATE (L515)"

RAGAS_CONTEXT_PRECISION = (
    "评估以下检索上下文与问题的相关性。\n\n"
    "问题: {query}\n"
    "参考答案: {reference_answer}\n"
    "检索上下文:\n"
    "{context_list}\n"
    "\n请评估每个上下文的相关性，用JSON格式回复：\n"
    '{{"score": 0.0-1.0, "reason": "评估理由"}}'
)
RAGAS_CONTEXT_PRECISION_VARS = ["query", "reference_answer", "context_list"]
RAGAS_CONTEXT_PRECISION_SOURCE = "ragas_evaluator.py::compute_context_precision (L48)"

RAGAS_CONTEXT_RECALL = (
    "评估检索上下文是否覆盖了参考答案中的关键信息。\n\n"
    "问题: {query}\n"
    "参考答案: {reference_answer}\n"
    "检索上下文: {context_text}\n\n"
    "请评估覆盖程度，用JSON格式回复：\n"
    '{{"score": 0.0-1.0, "covered_points": [], "missing_points": []}}'
)
RAGAS_CONTEXT_RECALL_VARS = ["query", "reference_answer", "context_text"]
RAGAS_CONTEXT_RECALL_SOURCE = "ragas_evaluator.py::compute_context_recall (L76)"

RAGAS_ANSWER_RELEVANCY = (
    "评估以下回答与问题的相关性。\n\n"
    "问题: {query}\n"
    "回答: {answer}\n\n"
    "请评估相关性，用JSON格式回复：\n"
    '{{"relevance_score": 0.0-1.0, "reason": "评估理由"}}'
)
RAGAS_ANSWER_RELEVANCY_VARS = ["query", "answer"]
RAGAS_ANSWER_RELEVANCY_SOURCE = "ragas_evaluator.py::compute_answer_relevancy (L96)"

RAGAS_FAITHFULNESS = (
    "评估回答是否忠实于给定的上下文（即不包含幻觉）。\n\n"
    "上下文: {context_text}\n"
    "回答: {answer}\n\n"
    "请提取回答中的每个声明，并判断是否被上下文支持。用JSON格式回复：\n"
    '{{"claims": [{{"claim": "声明内容", "supported": true/false}}], "score": 0.0-1.0}}'
)
RAGAS_FAITHFULNESS_VARS = ["context_text", "answer"]
RAGAS_FAITHFULNESS_SOURCE = "ragas_evaluator.py::compute_faithfulness (L119)"

EVAL_ANSWER_GENERATION = (
    "请根据以下上下文回答问题。如果上下文中没有相关信息，请说明。\n\n"
    "上下文：\n{context_text}\n\n"
    "问题：{query}\n\n回答："
)
EVAL_ANSWER_GENERATION_VARS = ["context_text", "query"]
EVAL_ANSWER_GENERATION_SOURCE = "evaluation_pipeline.py::_generate_answer (L216)"


# ============================================================
# 完整索引: prompt_id -> (SPEC常量名, 变量列表, 来源)
# ============================================================
PROMPT_REGISTRY = {
    "rag.answer_generation": {
        "variant": "",
        "spec_const": "RAG_ANSWER_GENERATION_NORMAL",
        "vars": RAG_ANSWER_GENERATION_NORMAL_VARS,
        "source": RAG_ANSWER_GENERATION_NORMAL_SOURCE,
    },
    "rag.answer_generation:degradation": {
        "variant": "degradation",
        "spec_const": "RAG_ANSWER_GENERATION_DEGRADATION",
        "vars": RAG_ANSWER_GENERATION_DEGRADATION_VARS,
        "source": RAG_ANSWER_GENERATION_DEGRADATION_SOURCE,
    },
    "rag.answer_generation:no_context": {
        "variant": "no_context",
        "spec_const": "RAG_ANSWER_GENERATION_NO_CONTEXT",
        "vars": RAG_ANSWER_GENERATION_NO_CONTEXT_VARS,
        "source": RAG_ANSWER_GENERATION_NO_CONTEXT_SOURCE,
    },
    "rag.answer_generation:degradation_no_context": {
        "variant": "degradation_no_context",
        "spec_const": "RAG_ANSWER_GENERATION_DEGRADATION_NO_CONTEXT",
        "vars": RAG_ANSWER_GENERATION_DEGRADATION_NO_CONTEXT_VARS,
        "source": RAG_ANSWER_GENERATION_DEGRADATION_NO_CONTEXT_SOURCE,
    },
    "rag.kb_metadata_query": {
        "variant": "",
        "spec_const": "RAG_KB_METADATA_QUERY",
        "vars": RAG_KB_METADATA_QUERY_VARS,
        "source": RAG_KB_METADATA_QUERY_SOURCE,
    },
    "rag.chitchat_system": {
        "variant": "",
        "spec_const": "CHITCHAT_SYSTEM",
        "vars": CHITCHAT_SYSTEM_VARS,
        "source": CHITCHAT_SYSTEM_SOURCE,
    },
    "agent.thought_analysis": {
        "variant": "",
        "spec_const": "AGENT_THOUGHT_ANALYSIS",
        "vars": AGENT_THOUGHT_ANALYSIS_VARS,
        "source": AGENT_THOUGHT_ANALYSIS_SOURCE,
    },
    "agent.plan_generation": {
        "variant": "",
        "spec_const": "AGENT_PLAN_GENERATION",
        "vars": AGENT_PLAN_GENERATION_VARS,
        "source": AGENT_PLAN_GENERATION_SOURCE,
    },
    "agent.respond_generation": {
        "variant": "",
        "spec_const": "AGENT_RESPOND_GENERATION",
        "vars": AGENT_RESPOND_GENERATION_VARS,
        "source": AGENT_RESPOND_GENERATION_SOURCE,
    },
    "agent.observe_evaluation": {
        "variant": "",
        "spec_const": "AGENT_OBSERVE_EVALUATION",
        "vars": AGENT_OBSERVE_EVALUATION_VARS,
        "source": AGENT_OBSERVE_EVALUATION_SOURCE,
    },
    "agent.intent_detection": {
        "variant": "",
        "spec_const": "INTENT_LLM_DETECTION",
        "vars": INTENT_LLM_DETECTION_VARS,
        "source": INTENT_LLM_DETECTION_SOURCE,
    },
    "query_rewrite.coreference": {
        "variant": "",
        "spec_const": "QUERY_REWRITE_COREFERENCE",
        "vars": QUERY_REWRITE_COREFERENCE_VARS,
        "source": QUERY_REWRITE_COREFERENCE_SOURCE,
    },
    "query_rewrite.hyde": {
        "variant": "",
        "spec_const": "QUERY_REWRITE_HYDE",
        "vars": QUERY_REWRITE_HYDE_VARS,
        "source": QUERY_REWRITE_HYDE_SOURCE,
    },
    "query_rewrite.expansion": {
        "variant": "",
        "spec_const": "QUERY_REWRITE_EXPANSION",
        "vars": QUERY_REWRITE_EXPANSION_VARS,
        "source": QUERY_REWRITE_EXPANSION_SOURCE,
    },
    "query_rewrite.decomposition": {
        "variant": "",
        "spec_const": "QUERY_REWRITE_DECOMPOSITION",
        "vars": QUERY_REWRITE_DECOMPOSITION_VARS,
        "source": QUERY_REWRITE_DECOMPOSITION_SOURCE,
    },
    "query_rewrite.corrective_expansion": {
        "variant": "",
        "spec_const": "QUERY_REWRITE_CORRECTIVE_EXPANSION",
        "vars": QUERY_REWRITE_CORRECTIVE_EXPANSION_VARS,
        "source": QUERY_REWRITE_CORRECTIVE_EXPANSION_SOURCE,
    },
    "rag.self_rag_relevance": {
        "variant": "",
        "spec_const": "SELF_RAG_RELEVANCE_EVAL",
        "vars": SELF_RAG_RELEVANCE_EVAL_VARS,
        "source": SELF_RAG_RELEVANCE_EVAL_SOURCE,
    },
    "rerank.llm_relevance_scoring": {
        "variant": "",
        "spec_const": "RERANK_LLM_RELEVANCE_SCORING",
        "vars": RERANK_LLM_RELEVANCE_SCORING_VARS,
        "source": RERANK_LLM_RELEVANCE_SCORING_SOURCE,
    },
    "document.summary_brief": {
        "variant": "",
        "spec_const": "DOCUMENT_SUMMARY_BRIEF",
        "vars": DOCUMENT_SUMMARY_BRIEF_VARS,
        "source": DOCUMENT_SUMMARY_BRIEF_SOURCE,
    },
    "document.summary_detailed": {
        "variant": "",
        "spec_const": "DOCUMENT_SUMMARY_DETAILED",
        "vars": DOCUMENT_SUMMARY_DETAILED_VARS,
        "source": DOCUMENT_SUMMARY_DETAILED_SOURCE,
    },
    "document.summary_key_points": {
        "variant": "",
        "spec_const": "DOCUMENT_SUMMARY_KEY_POINTS",
        "vars": DOCUMENT_SUMMARY_KEY_POINTS_VARS,
        "source": DOCUMENT_SUMMARY_KEY_POINTS_SOURCE,
    },
    "document.compare": {
        "variant": "",
        "spec_const": "DOCUMENT_COMPARE",
        "vars": DOCUMENT_COMPARE_VARS,
        "source": DOCUMENT_COMPARE_SOURCE,
    },
    "document.report_generation:research": {
        "variant": "",
        "spec_const": "DOCUMENT_REPORT_RESEARCH",
        "vars": DOCUMENT_REPORT_RESEARCH_VARS,
        "source": DOCUMENT_REPORT_RESEARCH_SOURCE,
    },
    "document.report_generation:analysis": {
        "variant": "analysis",
        "spec_const": "DOCUMENT_REPORT_ANALYSIS",
        "vars": DOCUMENT_REPORT_ANALYSIS_VARS,
        "source": DOCUMENT_REPORT_ANALYSIS_SOURCE,
    },
    "document.report_generation:summary": {
        "variant": "summary",
        "spec_const": "DOCUMENT_REPORT_SUMMARY",
        "vars": DOCUMENT_REPORT_SUMMARY_VARS,
        "source": DOCUMENT_REPORT_SUMMARY_SOURCE,
    },
    "long_doc.key_info_extraction": {
        "variant": "",
        "spec_const": "LONG_DOC_KEY_INFO_USER",
        "spec_const_system": "LONG_DOC_KEY_INFO_SYSTEM",
        "vars": LONG_DOC_KEY_INFO_USER_VARS,
        "source": LONG_DOC_KEY_INFO_USER_SOURCE,
        "render_mode": "system_user",
    },
    "long_doc.shard_summary": {
        "variant": "",
        "spec_const": "LONG_DOC_SHARD_SUMMARY_USER",
        "spec_const_system": "LONG_DOC_SHARD_SUMMARY_SYSTEM",
        "vars": LONG_DOC_SHARD_SUMMARY_USER_VARS,
        "source": LONG_DOC_SHARD_SUMMARY_USER_SOURCE,
        "render_mode": "system_user",
    },
    "long_doc.document_summary": {
        "variant": "",
        "spec_const": "LONG_DOC_DOC_SUMMARY_USER",
        "spec_const_system": "LONG_DOC_DOC_SUMMARY_SYSTEM",
        "vars": LONG_DOC_DOC_SUMMARY_USER_VARS,
        "source": LONG_DOC_DOC_SUMMARY_USER_SOURCE,
        "render_mode": "system_user",
    },
    "knowledge_graph.community_summary": {
        "variant": "",
        "spec_const": "GRAPHRAG_COMMUNITY_SUMMARY_USER",
        "spec_const_system": "GRAPHRAG_COMMUNITY_SUMMARY_SYSTEM",
        "vars": GRAPHRAG_COMMUNITY_SUMMARY_USER_VARS,
        "source": GRAPHRAG_COMMUNITY_SUMMARY_USER_SOURCE,
        "render_mode": "system_user",
    },
    "knowledge_graph.ner": {
        "variant": "",
        "spec_const": "NER_USER_PROMPT",
        "spec_const_system": "NER_SYSTEM_PROMPT",
        "vars": NER_USER_PROMPT_VARS,
        "source": NER_USER_PROMPT_SOURCE,
        "render_mode": "system_user",
    },
    "knowledge_graph.relation_extraction": {
        "variant": "",
        "spec_const": "RE_USER_PROMPT",
        "spec_const_system": "RE_SYSTEM_PROMPT",
        "vars": RE_USER_PROMPT_VARS,
        "source": RE_USER_PROMPT_SOURCE,
        "render_mode": "system_user",
    },
    "evaluation.quality_judge": {
        "variant": "",
        "spec_const": "QUALITY_JUDGE_EVALUATION",
        "vars": QUALITY_JUDGE_EVALUATION_VARS,
        "source": QUALITY_JUDGE_EVALUATION_SOURCE,
    },
    "evaluation.ragas_metrics:context_precision": {
        "variant": "",
        "spec_const": "RAGAS_CONTEXT_PRECISION",
        "vars": RAGAS_CONTEXT_PRECISION_VARS,
        "source": RAGAS_CONTEXT_PRECISION_SOURCE,
    },
    "evaluation.ragas_metrics:context_recall": {
        "variant": "context_recall",
        "spec_const": "RAGAS_CONTEXT_RECALL",
        "vars": RAGAS_CONTEXT_RECALL_VARS,
        "source": RAGAS_CONTEXT_RECALL_SOURCE,
    },
    "evaluation.ragas_metrics:answer_relevancy": {
        "variant": "answer_relevancy",
        "spec_const": "RAGAS_ANSWER_RELEVANCY",
        "vars": RAGAS_ANSWER_RELEVANCY_VARS,
        "source": RAGAS_ANSWER_RELEVANCY_SOURCE,
    },
    "evaluation.ragas_metrics:faithfulness": {
        "variant": "faithfulness",
        "spec_const": "RAGAS_FAITHFULNESS",
        "vars": RAGAS_FAITHFULNESS_VARS,
        "source": RAGAS_FAITHFULNESS_SOURCE,
    },
    "evaluation.answer_generation": {
        "variant": "",
        "spec_const": "EVAL_ANSWER_GENERATION",
        "vars": EVAL_ANSWER_GENERATION_VARS,
        "source": EVAL_ANSWER_GENERATION_SOURCE,
    },
}
