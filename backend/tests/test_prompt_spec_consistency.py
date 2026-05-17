"""
Prompt模板SPEC一致性测试

验证所有YAML模板的渲染结果与硬编码Prompt文本完全一致。
这是模板化改造的安全网 - 任何渲染差异都会被捕获。
"""

import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.prompts.prompt_spec import PROMPT_REGISTRY
from app.core.prompt_manager import PromptManager
from app.core.prompt_template import PromptTemplate


PROMPTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "app", "prompts"
)


def _get_spec_const(spec_entry, field="spec_const"):
    """从SPEC注册条目获取常量值"""
    from app.prompts import prompt_spec
    const_name = spec_entry.get(field, "")
    if not const_name:
        return ""
    return getattr(prompt_spec, const_name, "")


def _resolve_prompt_id(registry_key):
    """从注册表key解析出prompt_id（冒号前的部分）"""
    return registry_key.split(":")[0]


@pytest.fixture(autouse=True)
def reset_singleton():
    """每个测试前后重置单例"""
    PromptManager.reset_instance()
    yield
    PromptManager.reset_instance()


@pytest.fixture
def pm():
    """创建PromptManager实例"""
    return PromptManager(prompts_dir=PROMPTS_DIR)


class TestTemplateLoading:
    """验证所有YAML模板能正确加载"""

    def test_all_spec_prompt_ids_loaded(self, pm):
        """SPEC中注册的所有prompt_id都应能从YAML加载"""
        unique_ids = set()
        for key in PROMPT_REGISTRY:
            prompt_id = _resolve_prompt_id(key)
            unique_ids.add(prompt_id)

        missing = []
        for prompt_id in unique_ids:
            template = pm.get_prompt(prompt_id)
            if template is None:
                missing.append(prompt_id)
        assert not missing, f"以下prompt_id未加载: {missing}"

    def test_no_duplicate_prompt_ids(self, pm):
        """不应有重复的prompt_id"""
        all_ids = [t.prompt_id for t in pm.list_prompts()]
        dupes = [x for x in all_ids if all_ids.count(x) > 1]
        assert len(all_ids) == len(set(all_ids)), f"存在重复prompt_id: {dupes}"

    def test_all_templates_have_required_fields(self, pm):
        """所有模板必须有prompt_id、name、template"""
        for t in pm.list_prompts():
            assert t.prompt_id, f"模板缺少prompt_id: {t}"
            assert t.name, f"模板 {t.prompt_id} 缺少name"
            assert t.template, f"模板 {t.prompt_id} 缺少template"

    def test_expected_template_count(self, pm):
        """验证加载的模板数量符合预期"""
        all_templates = pm.list_prompts()
        expected_ids = {
            "rag.answer_generation",
            "rag.kb_metadata_query",
            "rag.chitchat_system",
            "rag.self_rag_relevance",
            "agent.thought_analysis",
            "agent.plan_generation",
            "agent.respond_generation",
            "agent.observe_evaluation",
            "agent.intent_detection",
            "query_rewrite.coreference",
            "query_rewrite.hyde",
            "query_rewrite.expansion",
            "query_rewrite.decomposition",
            "query_rewrite.corrective_expansion",
            "rerank.llm_relevance_scoring",
            "document.summary_brief",
            "document.summary_detailed",
            "document.summary_key_points",
            "document.compare",
            "document.report_generation",
            "long_doc.key_info_extraction",
            "long_doc.shard_summary",
            "long_doc.document_summary",
            "knowledge_graph.community_summary",
            "knowledge_graph.ner",
            "knowledge_graph.relation_extraction",
            "evaluation.quality_judge",
            "evaluation.ragas_metrics",
            "evaluation.answer_generation",
        }
        loaded_ids = {t.prompt_id for t in all_templates}
        missing = expected_ids - loaded_ids
        assert not missing, f"缺少模板: {missing}"


class TestRAGPrompts:
    """RAG域Prompt渲染一致性测试"""

    def test_answer_generation_normal(self, pm):
        entry = PROMPT_REGISTRY["rag.answer_generation"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.answer_generation",
            {"ref_text": "测试参考文本", "query": "测试问题"},
        )
        expected = spec_text.format(ref_text="测试参考文本", query="测试问题")
        assert rendered == expected, f"normal变体渲染不一致"

    def test_answer_generation_degradation(self, pm):
        entry = PROMPT_REGISTRY["rag.answer_generation:degradation"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.answer_generation",
            {"ref_text": "测试参考文本", "query": "测试问题"},
            variant="degradation",
        )
        expected = spec_text.format(ref_text="测试参考文本", query="测试问题")
        assert rendered == expected

    def test_answer_generation_no_context(self, pm):
        entry = PROMPT_REGISTRY["rag.answer_generation:no_context"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.answer_generation",
            {"query": "测试问题"},
            variant="no_context",
        )
        expected = spec_text.format(query="测试问题")
        assert rendered == expected

    def test_answer_generation_degradation_no_context(self, pm):
        entry = PROMPT_REGISTRY["rag.answer_generation:degradation_no_context"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.answer_generation",
            {"query": "测试问题"},
            variant="degradation_no_context",
        )
        expected = spec_text.format(query="测试问题")
        assert rendered == expected

    def test_kb_metadata_query(self, pm):
        entry = PROMPT_REGISTRY["rag.kb_metadata_query"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.kb_metadata_query",
            {"kb_info": "知识库信息", "query": "有多少文档"},
        )
        expected = spec_text.format(kb_info="知识库信息", query="有多少文档")
        assert rendered == expected

    def test_chitchat_system(self, pm):
        entry = PROMPT_REGISTRY["rag.chitchat_system"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.chitchat_system",
            {"date_info": "当前日期:2026年5月17日"},
        )
        expected = spec_text.format(date_info="当前日期:2026年5月17日")
        assert rendered == expected

    def test_self_rag_relevance(self, pm):
        entry = PROMPT_REGISTRY["rag.self_rag_relevance"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rag.self_rag_relevance",
            {"query": "测试查询", "docs": "测试文档"},
        )
        expected = spec_text.format(query="测试查询", docs="测试文档")
        assert rendered == expected


class TestAgentPrompts:
    """Agent域Prompt渲染一致性测试"""

    def test_thought_analysis(self, pm):
        entry = PROMPT_REGISTRY["agent.thought_analysis"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "agent.thought_analysis",
            {"tool_descriptions": "工具列表", "intent_hint": "意图提示", "query": "用户问题"},
        )
        expected = spec_text.format(
            tool_descriptions="工具列表", intent_hint="意图提示", query="用户问题"
        )
        assert rendered == expected

    def test_plan_generation(self, pm):
        entry = PROMPT_REGISTRY["agent.plan_generation"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "agent.plan_generation",
            {
                "date_info": "当前日期",
                "query": "用户问题",
                "analysis": "分析结果",
                "intent_context": "意图上下文",
                "tool_details": "工具详情",
            },
        )
        expected = spec_text.format(
            date_info="当前日期",
            query="用户问题",
            analysis="分析结果",
            intent_context="意图上下文",
            tool_details="工具详情",
        )
        assert rendered == expected

    def test_respond_generation(self, pm):
        entry = PROMPT_REGISTRY["agent.respond_generation"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "agent.respond_generation",
            {"date_context": "日期上下文", "query": "用户问题", "context": "工具结果"},
        )
        expected = spec_text.format(
            date_context="日期上下文", query="用户问题", context="工具结果"
        )
        assert rendered == expected

    def test_observe_evaluation(self, pm):
        entry = PROMPT_REGISTRY["agent.observe_evaluation"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "agent.observe_evaluation",
            {"query": "用户问题", "results_summary": "结果摘要"},
        )
        expected = spec_text.format(query="用户问题", results_summary="结果摘要")
        assert rendered == expected

    def test_intent_detection(self, pm):
        entry = PROMPT_REGISTRY["agent.intent_detection"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "agent.intent_detection",
            {"query": "今天天气怎么样"},
        )
        expected = spec_text.format(query="今天天气怎么样")
        assert rendered == expected


class TestQueryRewritePrompts:
    """查询改写域Prompt渲染一致性测试"""

    def test_coreference(self, pm):
        entry = PROMPT_REGISTRY["query_rewrite.coreference"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "query_rewrite.coreference",
            {"history_text": "对话历史", "query": "它是什么"},
        )
        expected = spec_text.format(history_text="对话历史", query="它是什么")
        assert rendered == expected

    def test_hyde(self, pm):
        entry = PROMPT_REGISTRY["query_rewrite.hyde"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "query_rewrite.hyde",
            {"query": "什么是机器学习"},
        )
        expected = spec_text.format(query="什么是机器学习")
        assert rendered == expected

    def test_expansion(self, pm):
        entry = PROMPT_REGISTRY["query_rewrite.expansion"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "query_rewrite.expansion",
            {"query": "深度学习"},
        )
        expected = spec_text.format(query="深度学习")
        assert rendered == expected

    def test_decomposition(self, pm):
        entry = PROMPT_REGISTRY["query_rewrite.decomposition"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "query_rewrite.decomposition",
            {"query": "对比A和B的优缺点"},
        )
        expected = spec_text.format(query="对比A和B的优缺点")
        assert rendered == expected

    def test_corrective_expansion(self, pm):
        entry = PROMPT_REGISTRY["query_rewrite.corrective_expansion"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "query_rewrite.corrective_expansion",
            {"query": "测试查询"},
        )
        expected = spec_text.format(query="测试查询")
        assert rendered == expected


class TestRerankPrompts:
    """重排序域Prompt渲染一致性测试"""

    def test_llm_relevance_scoring(self, pm):
        entry = PROMPT_REGISTRY["rerank.llm_relevance_scoring"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "rerank.llm_relevance_scoring",
            {"query": "测试查询", "document": "测试文档"},
        )
        expected = spec_text.format(query="测试查询", document="测试文档")
        assert rendered == expected


class TestDocumentPrompts:
    """文档处理域Prompt渲染一致性测试"""

    def test_summary_brief(self, pm):
        rendered = pm.render(
            "document.summary_brief",
            {"content": "文档内容", "query_focus": ""},
        )
        assert "100字以内简要概括" in rendered
        assert "文档内容" in rendered

    def test_summary_detailed(self, pm):
        rendered = pm.render(
            "document.summary_detailed",
            {"content": "文档内容", "query_focus": ""},
        )
        assert "300字以内详细概括" in rendered

    def test_summary_key_points(self, pm):
        rendered = pm.render(
            "document.summary_key_points",
            {"content": "文档内容", "query_focus": ""},
        )
        assert "关键要点" in rendered

    def test_compare(self, pm):
        rendered = pm.render(
            "document.compare",
            {"focus_text": "", "content_a": "文档A", "content_b": "文档B"},
        )
        assert "文档A" in rendered
        assert "文档B" in rendered

    def test_report_research(self, pm):
        entry = PROMPT_REGISTRY["document.report_generation:research"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "document.report_generation",
            {"topic": "AI研究", "content_section": ""},
        )
        expected = spec_text.format(topic="AI研究")
        assert rendered == expected

    def test_report_analysis_variant(self, pm):
        entry = PROMPT_REGISTRY["document.report_generation:analysis"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "document.report_generation",
            {"topic": "市场分析", "content_section": ""},
            variant="analysis",
        )
        expected = spec_text.format(topic="市场分析")
        assert rendered == expected

    def test_report_summary_variant(self, pm):
        entry = PROMPT_REGISTRY["document.report_generation:summary"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "document.report_generation",
            {"topic": "技术综述", "content_section": ""},
            variant="summary",
        )
        expected = spec_text.format(topic="技术综述")
        assert rendered == expected


class TestKnowledgeGraphPrompts:
    """知识图谱域Prompt渲染一致性测试"""

    def test_community_summary_system_user(self, pm):
        entry = PROMPT_REGISTRY["knowledge_graph.community_summary"]
        system, user = pm.render_system_user(
            "knowledge_graph.community_summary",
            {
                "community_id": "c1",
                "entity_count": "5",
                "relation_count": "3",
                "entity_list": "实体列表",
                "relation_list": "关系列表",
            },
        )
        assert "知识图谱社区摘要生成器" in system
        assert "输出格式" in system
        assert "c1" in user
        assert "实体列表" in user
        assert "关系列表" in user

    def test_ner_system_user(self, pm):
        entry = PROMPT_REGISTRY["knowledge_graph.ner"]
        system, user = pm.render_system_user(
            "knowledge_graph.ner",
            {"entity_types": "人物/组织/地点", "text": "测试文本"},
        )
        assert "命名实体识别" in system
        assert "人物/组织/地点" in system
        assert "实体类型体系" in system
        assert "识别规则" in system
        assert "测试文本" in user
        assert "提取实体" in user

    def test_relation_extraction_system_user(self, pm):
        entry = PROMPT_REGISTRY["knowledge_graph.relation_extraction"]
        system, user = pm.render_system_user(
            "knowledge_graph.relation_extraction",
            {"relation_types": "雇佣/投资/合作", "entities": "实体列表", "text": "测试文本"},
        )
        assert "关系抽取" in system
        assert "雇佣/投资/合作" in system
        assert "关系类型体系" in system
        assert "抽取规则" in system
        assert "实体列表" in user
        assert "测试文本" in user


class TestEvaluationPrompts:
    """评估域Prompt渲染一致性测试"""

    def test_quality_judge(self, pm):
        entry = PROMPT_REGISTRY["evaluation.quality_judge"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "evaluation.quality_judge",
            {"query": "用户问题", "context": "上下文", "answer": "回答"},
        )
        expected = spec_text.format(query="用户问题", context="上下文", answer="回答")
        assert rendered == expected

    def test_ragas_context_precision(self, pm):
        entry = PROMPT_REGISTRY["evaluation.ragas_metrics:context_precision"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "evaluation.ragas_metrics",
            {"query": "问题", "reference_answer": "参考答案", "context_list": "上下文"},
        )
        expected = spec_text.format(query="问题", reference_answer="参考答案", context_list="上下文")
        assert rendered == expected

    def test_ragas_context_recall_variant(self, pm):
        entry = PROMPT_REGISTRY["evaluation.ragas_metrics:context_recall"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "evaluation.ragas_metrics",
            {"query": "问题", "reference_answer": "参考答案", "context_text": "上下文"},
            variant="context_recall",
        )
        expected = spec_text.format(query="问题", reference_answer="参考答案", context_text="上下文")
        assert rendered == expected

    def test_ragas_answer_relevancy_variant(self, pm):
        entry = PROMPT_REGISTRY["evaluation.ragas_metrics:answer_relevancy"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "evaluation.ragas_metrics",
            {"query": "问题", "answer": "回答"},
            variant="answer_relevancy",
        )
        expected = spec_text.format(query="问题", answer="回答")
        assert rendered == expected

    def test_ragas_faithfulness_variant(self, pm):
        entry = PROMPT_REGISTRY["evaluation.ragas_metrics:faithfulness"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "evaluation.ragas_metrics",
            {"context_text": "上下文", "answer": "回答"},
            variant="faithfulness",
        )
        expected = spec_text.format(context_text="上下文", answer="回答")
        assert rendered == expected

    def test_answer_generation(self, pm):
        entry = PROMPT_REGISTRY["evaluation.answer_generation"]
        spec_text = _get_spec_const(entry)
        rendered = pm.render(
            "evaluation.answer_generation",
            {"context_text": "上下文", "query": "问题"},
        )
        expected = spec_text.format(context_text="上下文", query="问题")
        assert rendered == expected


class TestLongDocPrompts:
    """长文档处理域Prompt渲染一致性测试"""

    def test_key_info_extraction_system_user(self, pm):
        entry = PROMPT_REGISTRY["long_doc.key_info_extraction"]
        spec_system = _get_spec_const(entry, "spec_const_system")
        spec_user = _get_spec_const(entry)
        system, user = pm.render_system_user(
            "long_doc.key_info_extraction",
            {"chapter_title": "第一章", "content": "文本内容"},
        )
        assert system == spec_system
        assert user == spec_user.format(chapter_title="第一章", content="文本内容")

    def test_shard_summary_system_user(self, pm):
        entry = PROMPT_REGISTRY["long_doc.shard_summary"]
        spec_system = _get_spec_const(entry, "spec_const_system")
        spec_user = _get_spec_const(entry)
        system, user = pm.render_system_user(
            "long_doc.shard_summary",
            {
                "chapter_title": "第二章",
                "core_arguments": "论点",
                "key_data": "数据",
                "conclusions": "结论",
                "content": "文本内容",
            },
        )
        assert system == spec_system
        assert user == spec_user.format(
            chapter_title="第二章", core_arguments="论点",
            key_data="数据", conclusions="结论", content="文本内容",
        )

    def test_document_summary_system_user(self, pm):
        entry = PROMPT_REGISTRY["long_doc.document_summary"]
        spec_system = _get_spec_const(entry, "spec_const_system")
        spec_user = _get_spec_const(entry)
        system, user = pm.render_system_user(
            "long_doc.document_summary",
            {"combined_text": "各章节摘要"},
        )
        assert system == spec_system
        assert user == spec_user.format(combined_text="各章节摘要")


class TestPromptManagerSingleton:
    """单例模式测试"""

    def test_singleton_same_instance(self, pm):
        pm2 = PromptManager(prompts_dir=PROMPTS_DIR)
        assert pm is pm2

    def test_reset_creates_new_instance(self, pm):
        PromptManager.reset_instance()
        pm2 = PromptManager(prompts_dir=PROMPTS_DIR)
        assert pm is not pm2

    def test_get_instance(self, pm):
        assert PromptManager.get_instance() is pm


class TestPromptManagerVariants:
    """变体功能测试"""

    def test_list_variants(self, pm):
        variants = pm.list_variants("rag.answer_generation")
        assert "degradation" in variants
        assert "no_context" in variants
        assert "degradation_no_context" in variants

    def test_nonexistent_variant_falls_back(self, pm):
        rendered = pm.render(
            "rag.answer_generation",
            {"ref_text": "参考", "query": "问题"},
            variant="nonexistent",
        )
        normal = pm.render(
            "rag.answer_generation",
            {"ref_text": "参考", "query": "问题"},
        )
        assert rendered == normal

    def test_report_variants(self, pm):
        variants = pm.list_variants("document.report_generation")
        assert "analysis" in variants
        assert "summary" in variants

    def test_ragas_variants(self, pm):
        variants = pm.list_variants("evaluation.ragas_metrics")
        assert "context_recall" in variants
        assert "answer_relevancy" in variants
        assert "faithfulness" in variants


class TestPromptManagerReload:
    """热重载测试"""

    def test_reload_preserves_functionality(self, pm):
        count_before = len(pm.list_prompts())
        pm.reload()
        count_after = len(pm.list_prompts())
        assert count_before == count_after

    def test_reload_reloads_templates(self, pm):
        pm.reload()
        template = pm.get_prompt("rag.answer_generation")
        assert template is not None
