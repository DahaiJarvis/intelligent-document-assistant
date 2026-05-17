"""
文档处理工具模块

本模块实现Agent可调用的文档处理工具，包括摘要、对比和报告生成。

工具列表：
- DocumentSummaryTool: 文档摘要工具
  - brief: 简要摘要（100字以内）
  - detailed: 详细摘要（300字以内）
  - key_points: 关键要点提取

- DocumentCompareTool: 文档对比工具
  - 对比两份文档的异同点
  - 生成结构化对比报告

- ReportGeneratorTool: 报告生成工具
  - 基于文档内容生成分析报告
  - 支持自定义报告模板
"""

from typing import Any, Dict, List, Optional

from app.tools.base_tool import BaseTool
from app.core.llm_client import LLMClient
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.utils.logger import logger


def _get_prompt_manager():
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


class DocumentSummaryTool(BaseTool):
    """
    文档摘要工具 - 生成文档的智能摘要

    支持三种摘要模式：
    1. brief: 简要摘要（100字以内）
    2. detailed: 详细摘要（300字以内）
    3. key_points: 关键要点提取

    使用场景：
    - 用户问"帮我总结一下这个文档"
    - 用户问"这个文档讲了什么"
    - 用户问"文档的核心要点是什么"
    """

    @property
    def name(self) -> str:
        return "document_summary"

    @property
    def description(self) -> str:
        return "生成文档的智能摘要，支持简要摘要、详细摘要和关键要点提取"

    def execute(self, **kwargs) -> Dict[str, Any]:
        content = kwargs.get("content", "")
        mode = kwargs.get("mode", "detailed")
        query = kwargs.get("query", "")

        if not content:
            return {"success": False, "result": "文档内容不能为空", "error": "empty_content"}

        llm = LLMClient.get_instance()

        mode_prompts = {
            "brief": "请用100字以内简要概括以下文档的核心内容：\n\n",
            "detailed": "请用300字以内详细概括以下文档的主要内容，包括背景、方法、结论：\n\n",
            "key_points": "请提取以下文档的关键要点，每个要点一行，用编号标记：\n\n",
        }

        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt_id_map = {"brief": "document.summary_brief", "detailed": "document.summary_detailed", "key_points": "document.summary_key_points"}
                prompt_id = prompt_id_map.get(mode, "document.summary_detailed")
                query_focus = f"用户关注：{query}\n\n" if query else ""
                prompt = pm.render(
                    prompt_id,
                    {"content": content[:3000], "query_focus": query_focus},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for summary: %s", str(e))
        if not prompt:
            prompt_prefix = mode_prompts.get(mode, mode_prompts["detailed"])
            if query:
                prompt_prefix = f"用户关注：{query}\n\n{prompt_prefix}"
            prompt = prompt_prefix + content[:3000]

        try:
            result = llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=500,
            )
            summary = result.get("content", "").strip()

            return {
                "success": True,
                "result": {
                    "summary": summary,
                    "mode": mode,
                    "source_length": len(content),
                    "token_count": result.get("total_tokens", 0),
                },
            }
        except Exception as e:
            logger.error("Document summary failed: %s", str(e))
            return {"success": False, "result": f"摘要生成失败: {str(e)}", "error": str(e)}


class DocumentCompareTool(BaseTool):
    """
    文档对比工具 - 对比两份文档的异同

    对比维度：
    1. 核心观点差异
    2. 数据/事实差异
    3. 方法论差异
    4. 结论差异

    使用场景：
    - 用户问"对比这两份文档的区别"
    - 用户问"这两个方案有什么不同"
    """

    @property
    def name(self) -> str:
        return "document_compare"

    @property
    def description(self) -> str:
        return "对比两份文档的异同，分析核心观点、数据、方法和结论的差异"

    def execute(self, **kwargs) -> Dict[str, Any]:
        content_a = kwargs.get("content_a", "")
        content_b = kwargs.get("content_b", "")
        focus = kwargs.get("focus", "")

        if not content_a or not content_b:
            return {"success": False, "result": "需要提供两份文档内容进行对比", "error": "missing_content"}

        llm = LLMClient.get_instance()

        focus_text = f"\n请特别关注：{focus}" if focus else ""

        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "document.compare",
                    {"content_a": content_a[:2000], "content_b": content_b[:2000], "focus_text": focus_text},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for compare: %s", str(e))
        if not prompt:
            prompt = (
                f"请对比以下两份文档的异同，从核心观点、数据事实、方法论、结论等维度分析：{focus_text}\n\n"
                f"【文档A】\n{content_a[:2000]}\n\n"
                f"【文档B】\n{content_b[:2000]}\n\n"
                f"请按以下格式输出：\n"
                f"1. 相同点\n2. 不同点\n3. 总结"
            )

        try:
            result = llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=800,
            )
            comparison = result.get("content", "").strip()

            return {
                "success": True,
                "result": {
                    "comparison": comparison,
                    "doc_a_length": len(content_a),
                    "doc_b_length": len(content_b),
                },
            }
        except Exception as e:
            logger.error("Document compare failed: %s", str(e))
            return {"success": False, "result": f"文档对比失败: {str(e)}", "error": str(e)}


class ReportGeneratorTool(BaseTool):
    """
    报告生成工具 - 基于检索结果生成结构化报告

    支持的报告类型：
    1. research: 研究报告（含背景、方法、发现、结论）
    2. analysis: 分析报告（含现状、问题、建议）
    3. summary: 综述报告（含概述、分类、趋势）

    使用场景：
    - 用户问"帮我生成一份研究报告"
    - 用户问"写一份关于XX的分析报告"
    """

    @property
    def name(self) -> str:
        return "report_generator"

    @property
    def description(self) -> str:
        return "基于文档内容生成结构化报告，支持研究报告、分析报告和综述报告"

    def execute(self, **kwargs) -> Dict[str, Any]:
        topic = kwargs.get("topic", "")
        content = kwargs.get("content", "")
        report_type = kwargs.get("report_type", "research")

        if not topic:
            return {"success": False, "result": "报告主题不能为空", "error": "empty_topic"}

        llm = LLMClient.get_instance()

        type_templates = {
            "research": (
                "请基于以下参考内容，生成一份关于「{topic}」的研究报告。\n\n"
                "报告结构：\n"
                "## 一、研究背景\n## 二、研究方法\n## 三、主要发现\n## 四、结论与建议\n\n"
            ),
            "analysis": (
                "请基于以下参考内容，生成一份关于「{topic}」的分析报告。\n\n"
                "报告结构：\n"
                "## 一、现状概述\n## 二、问题分析\n## 三、解决方案\n## 四、实施建议\n\n"
            ),
            "summary": (
                "请基于以下参考内容，生成一份关于「{topic}」的综述报告。\n\n"
                "报告结构：\n"
                "## 一、概述\n## 二、分类梳理\n## 三、发展趋势\n## 四、总结\n\n"
            ),
        }

        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                variant_map = {"research": "", "analysis": "analysis", "summary": "summary"}
                variant = variant_map.get(report_type, "")
                content_section = f"参考内容：\n{content[:4000]}\n\n" if content else ""
                prompt = pm.render(
                    "document.report_generation",
                    {"topic": topic, "content_section": content_section},
                    variant=variant,
                )
            except Exception as e:
                logger.warning("PromptManager render failed for report: %s", str(e))
        if not prompt:
            template = type_templates.get(report_type, type_templates["research"])
            prompt = template.format(topic=topic)
            if content:
                prompt += f"参考内容：\n{content[:4000]}\n\n"
            prompt += "请确保报告内容专业、结构清晰、论据充分。"

        try:
            result = llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.5,
                max_tokens=2000,
            )
            report = result.get("content", "").strip()

            return {
                "success": True,
                "result": {
                    "report": report,
                    "topic": topic,
                    "report_type": report_type,
                    "token_count": result.get("total_tokens", 0),
                },
            }
        except Exception as e:
            logger.error("Report generation failed: %s", str(e))
            return {"success": False, "result": f"报告生成失败: {str(e)}", "error": str(e)}
