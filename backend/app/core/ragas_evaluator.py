"""
RAGAS评估器 - 基于RAGAS框架的RAG质量评估

评估指标：
1. Context Precision: 检索上下文的精确度
2. Context Recall: 检索上下文的召回率
3. Answer Relevancy: 回答与问题的相关性
4. Faithfulness: 回答对上下文的忠实度（幻觉检测）
"""

import json
from typing import Any, Dict, List, Optional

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


class RAGASEvaluator:
    """RAGAS评估器 - 使用LLM评估RAG系统输出质量"""

    def __init__(self, llm=None):
        self._llm = llm

    def _parse_score(self, content: str, default: float = 0.5) -> float:
        """从LLM回复中解析评分"""
        try:
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                if "score" in parsed:
                    return float(parsed["score"])
                if "relevance_score" in parsed:
                    return float(parsed["relevance_score"])
        except (json.JSONDecodeError, ValueError):
            pass
        return default

    def compute_context_precision(
        self,
        query: str,
        contexts: List[Dict[str, Any]],
        reference_answer: str,
    ) -> float:
        """
        计算Context Precision - 检索上下文的精确度

        评估检索到的上下文中与问题相关的比例
        """
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                context_list = "\n".join(f"- {ctx.get('content', '')}" for ctx in contexts)
                prompt = pm.render(
                    "evaluation.ragas_metrics",
                    {"query": query, "reference_answer": reference_answer, "context_list": context_list},
                    variant="context_precision",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for context_precision: %s", str(e))
        if not prompt:
            prompt = (
                f"评估以下检索上下文与问题的相关性。\n\n"
                f"问题: {query}\n"
                f"参考答案: {reference_answer}\n"
                f"检索上下文:\n"
            )
            for ctx in contexts:
                prompt += f"- {ctx.get('content', '')}\n"
            prompt += (
                "\n请评估每个上下文的相关性，用JSON格式回复：\n"
                '{"score": 0.0-1.0, "reason": "评估理由"}'
            )

        result = self._llm.chat([{"role": "user", "content": prompt}], temperature=0.1)
        return self._parse_score(result.get("content", ""), default=0.5)

    def compute_context_recall(
        self,
        query: str,
        contexts: List[Dict[str, Any]],
        reference_answer: str,
    ) -> float:
        """
        计算Context Recall - 检索上下文的召回率

        评估参考答案中的信息是否被检索上下文覆盖
        """
        context_text = "\n".join(ctx.get("content", "") for ctx in contexts)
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.ragas_metrics",
                    {"query": query, "reference_answer": reference_answer, "context_text": context_text},
                    variant="context_recall",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for context_recall: %s", str(e))
        if not prompt:
            prompt = (
                f"评估检索上下文是否覆盖了参考答案中的关键信息。\n\n"
                f"问题: {query}\n"
                f"参考答案: {reference_answer}\n"
                f"检索上下文: {context_text}\n\n"
                f"请评估覆盖程度，用JSON格式回复：\n"
                '{"score": 0.0-1.0, "covered_points": [], "missing_points": []}'
            )

        result = self._llm.chat([{"role": "user", "content": prompt}], temperature=0.1)
        return self._parse_score(result.get("content", ""), default=0.5)

    def compute_answer_relevancy(
        self,
        query: str,
        answer: str,
    ) -> float:
        """
        计算Answer Relevancy - 回答与问题的相关性
        """
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.ragas_metrics",
                    {"query": query, "answer": answer},
                    variant="answer_relevancy",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for answer_relevancy: %s", str(e))
        if not prompt:
            prompt = (
                f"评估以下回答与问题的相关性。\n\n"
                f"问题: {query}\n"
                f"回答: {answer}\n\n"
                f"请评估相关性，用JSON格式回复：\n"
                '{"relevance_score": 0.0-1.0, "reason": "评估理由"}'
            )

        result = self._llm.chat([{"role": "user", "content": prompt}], temperature=0.1)
        return self._parse_score(result.get("content", ""), default=0.5)

    def compute_faithfulness(
        self,
        query: str,
        answer: str,
        contexts: List[Dict[str, Any]],
    ) -> float:
        """
        计算Faithfulness - 回答对上下文的忠实度

        检测回答是否基于上下文，而非幻觉
        """
        context_text = "\n".join(ctx.get("content", "") for ctx in contexts)
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.ragas_metrics",
                    {"context_text": context_text, "answer": answer},
                    variant="faithfulness",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for faithfulness: %s", str(e))
        if not prompt:
            prompt = (
                f"评估回答是否忠实于给定的上下文（即不包含幻觉）。\n\n"
                f"上下文: {context_text}\n"
                f"回答: {answer}\n\n"
                f"请提取回答中的每个声明，并判断是否被上下文支持。用JSON格式回复：\n"
                '{"claims": [{"claim": "声明内容", "supported": true/false}], "score": 0.0-1.0}'
            )

        result = self._llm.chat([{"role": "user", "content": prompt}], temperature=0.1)
        content = result.get("content", "")

        try:
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                if "score" in parsed:
                    return float(parsed["score"])
                claims = parsed.get("claims", [])
                if claims:
                    supported = sum(1 for c in claims if c.get("supported"))
                    return supported / len(claims)
        except (json.JSONDecodeError, ValueError):
            pass

        return self._parse_score(content, default=0.5)

    def evaluate(
        self,
        query: str,
        answer: str,
        contexts: List[Dict[str, Any]],
        reference_answer: str,
    ) -> Dict[str, float]:
        """
        执行完整RAGAS评估，返回四个指标
        """
        return {
            "context_precision": self.compute_context_precision(query, contexts, reference_answer),
            "context_recall": self.compute_context_recall(query, contexts, reference_answer),
            "answer_relevancy": self.compute_answer_relevancy(query, answer),
            "faithfulness": self.compute_faithfulness(query, answer, contexts),
        }
