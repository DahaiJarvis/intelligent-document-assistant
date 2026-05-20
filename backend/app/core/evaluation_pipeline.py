"""
评估Pipeline - 编排RAGAS评估流程与检索评估

功能：
1. 单条评估：对单条QA对执行完整RAGAS评估
2. 批量评估：对评测数据集执行批量评估
3. 结果汇总：计算均值、百分位等统计指标
4. 数据集管理：加载/校验评测数据集
5. 检索评估：冗余率、Precision@K、Recall@K、MRR、NDCG
"""

import json
import time
import uuid
import numpy as np
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


@dataclass
class QAPair:
    """评测QA对"""
    id: str
    query: str
    reference_answer: str = ""
    relevant_context_ids: List[str] = field(default_factory=list)
    knowledge_base_id: str = ""
    category: str = "general"
    difficulty: str = "medium"


@dataclass
class EvalDataset:
    """评测数据集"""
    dataset_id: str
    qa_pairs: List[QAPair] = field(default_factory=list)

    @classmethod
    def load(cls, file_path: str) -> "EvalDataset":
        """从JSON文件加载评测数据集"""
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        dataset_id = data.get("dataset_id", "unknown")
        qa_pairs = []

        for item in data.get("qa_pairs", []):
            required_fields = ["id", "query"]
            for rf in required_fields:
                if rf not in item:
                    raise ValueError(f"缺少必填字段: {rf}")

            qa_pairs.append(QAPair(
                id=item["id"],
                query=item["query"],
                reference_answer=item.get("reference_answer", ""),
                relevant_context_ids=item.get("relevant_context_ids", []),
                knowledge_base_id=item.get("knowledge_base_id", ""),
                category=item.get("category", "general"),
                difficulty=item.get("difficulty", "medium"),
            ))

        return cls(dataset_id=dataset_id, qa_pairs=qa_pairs)

    @property
    def category_distribution(self) -> Dict[str, int]:
        """统计数据集类别分布"""
        dist: Dict[str, int] = {}
        for qa in self.qa_pairs:
            dist[qa.category] = dist.get(qa.category, 0) + 1
        return dist


class EvaluationPipeline:
    """评估Pipeline - 编排RAGAS评估流程与检索评估"""

    def __init__(self, llm=None, ragas_evaluator=None, retrieval_evaluator=None):
        self._llm = llm
        self._ragas_evaluator = ragas_evaluator
        self._retrieval_evaluator = retrieval_evaluator
        self._results: Dict[str, Dict[str, Any]] = {}

    def run(self, dataset: Optional[EvalDataset] = None, dataset_id: str = "", qa_pairs: Optional[List[QAPair]] = None) -> Dict[str, Any]:
        """
        执行评估任务

        支持两种输入方式：
        1. 传入EvalDataset对象
        2. 传入qa_pairs列表 + dataset_id

        评估流程：
        1. 对每条QA对执行RAG检索获取上下文
        2. 使用LLM生成回答
        3. 使用RAGAS评估器计算各项指标
        4. 汇总统计结果
        """
        eval_id = f"eval_{uuid.uuid4().hex[:8]}"
        start_time = time.time()

        if dataset is not None:
            pairs = dataset.qa_pairs
            ds_id = dataset.dataset_id
        elif qa_pairs is not None:
            pairs = qa_pairs
            ds_id = dataset_id
        else:
            return {
                "eval_id": eval_id,
                "dataset_id": dataset_id,
                "status": "error",
                "error": "No dataset or qa_pairs provided",
                "metrics": {},
            }

        if not pairs:
            return {
                "eval_id": eval_id,
                "dataset_id": ds_id,
                "status": "error",
                "error": "Empty dataset, no QA pairs to evaluate",
                "metrics": {},
            }

        single_results: List[Dict[str, Any]] = []
        errors: List[str] = []

        for i, qa in enumerate(pairs):
            try:
                result = self._evaluate_single_qa(qa)
                single_results.append(result)
            except Exception as e:
                errors.append(f"QA-{qa.id}: {str(e)}")
                logger.warning("Evaluation failed for QA-%s: %s", qa.id, str(e))

        summary = self.aggregate(single_results) if single_results else {"mean": {}, "p25": {}, "p75": {}}

        overall_quality = 0.0
        if summary.get("mean"):
            overall_quality = round(sum(summary["mean"].values()) / len(summary["mean"]), 4)

        duration = round(time.time() - start_time, 2)

        result = {
            "eval_id": eval_id,
            "dataset_id": ds_id,
            "status": "completed",
            "total_pairs": len(pairs),
            "evaluated_pairs": len(single_results),
            "failed_pairs": len(errors),
            "overall_quality": overall_quality,
            "duration_seconds": duration,
            "metrics": summary,
            "per_pair_results": single_results,
            "errors": errors,
        }

        self._results[eval_id] = result
        logger.info("Evaluation completed: %s, %d/%d pairs, quality=%.4f, duration=%.2fs",
                    eval_id, len(single_results), len(pairs), overall_quality, duration)

        return result

    def _evaluate_single_qa(self, qa: QAPair) -> Dict[str, Any]:
        """对单条QA对执行完整评估流程"""
        contexts = self._retrieve_contexts(qa)
        answer = self._generate_answer(qa, contexts)

        if self._ragas_evaluator is not None:
            metrics = self._ragas_evaluator.evaluate(
                query=qa.query,
                answer=answer,
                contexts=contexts,
                reference_answer=qa.reference_answer,
            )
        else:
            metrics = self._compute_basic_metrics(qa, answer, contexts)

        overall_quality = sum(metrics.values()) / len(metrics) if metrics else 0

        result = {
            "qa_id": qa.id,
            "query": qa.query,
            "generated_answer": answer[:500],
            "overall_quality": round(overall_quality, 4),
            "metrics": metrics,
            "context_count": len(contexts),
        }

        retrieval_metrics = self._evaluate_retrieval(qa.query, contexts)
        if retrieval_metrics:
            result["retrieval_metrics"] = retrieval_metrics

        return result

    def _retrieve_contexts(self, qa: QAPair) -> List[Dict[str, Any]]:
        """检索QA对相关的上下文"""
        if not qa.knowledge_base_id:
            return []

        try:
            from app.core.deep_fusion_retriever import DeepFusionRetriever
            retriever = DeepFusionRetriever.get_instance()
            results = retriever.retrieve(
                knowledge_base_id=qa.knowledge_base_id,
                query=qa.query,
                top_k=5,
            )
            return results
        except Exception as e:
            logger.warning("Context retrieval failed for QA-%s: %s", qa.id, str(e))
            return []

    def _generate_answer(self, qa: QAPair, contexts: List[Dict[str, Any]]) -> str:
        """使用LLM根据上下文生成回答"""
        if self._llm is None:
            return ""

        context_text = "\n".join(
            ctx.get("content", "") for ctx in contexts[:5]
        )

        prompt = (
            f"请根据以下上下文回答问题。如果上下文中没有相关信息，请说明。\n\n"
            f"上下文：\n{context_text}\n\n"
            f"问题：{qa.query}\n\n回答："
        )

        try:
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=500,
            )
            return result.get("content", "").strip()
        except Exception as e:
            logger.warning("Answer generation failed for QA-%s: %s", qa.id, str(e))
            return ""

    def _compute_basic_metrics(self, qa: QAPair, answer: str, contexts: List[Dict[str, Any]]) -> Dict[str, float]:
        """当RAGAS评估器不可用时，计算基础指标"""
        metrics: Dict[str, float] = {}

        context_relevance = 0.0
        if contexts and qa.reference_answer:
            ref_tokens = set(qa.reference_answer.lower().split())
            for ctx in contexts[:3]:
                ctx_tokens = set(ctx.get("content", "").lower().split())
                overlap = len(ref_tokens & ctx_tokens)
                if ref_tokens:
                    context_relevance = max(context_relevance, overlap / len(ref_tokens))
        metrics["context_relevance"] = round(min(context_relevance, 1.0), 4)

        answer_length_score = 0.0
        if answer:
            answer_len = len(answer)
            if 50 <= answer_len <= 500:
                answer_length_score = 1.0
            elif answer_len < 50:
                answer_length_score = answer_len / 50
            else:
                answer_length_score = max(0.5, 500 / answer_len)
        metrics["answer_completeness"] = round(answer_length_score, 4)

        if qa.reference_answer and answer:
            ref_tokens = set(qa.reference_answer.lower().split())
            ans_tokens = set(answer.lower().split())
            if ref_tokens:
                metrics["answer_overlap"] = round(len(ref_tokens & ans_tokens) / len(ref_tokens), 4)
            else:
                metrics["answer_overlap"] = 0.0
        else:
            metrics["answer_overlap"] = 0.0

        return metrics

    def _evaluate_retrieval(
        self,
        query: str,
        contexts: List[Dict[str, Any]],
        top_k: int = 5,
        evaluation_mode: str = "embedding",
    ) -> Optional[Dict[str, Any]]:
        """
        执行检索评估

        优先使用注入的retrieval_evaluator，否则自动创建

        Args:
            query: 用户查询
            contexts: 检索结果列表
            top_k: 评估前K个结果
            evaluation_mode: 评估模式，"embedding"（默认，零LLM调用）或"llm"（2次LLM调用）

        Returns:
            检索评估指标字典，评估失败返回None
        """
        if not contexts:
            return None

        evaluator = self._retrieval_evaluator
        if evaluator is None:
            try:
                from app.core.retrieval_evaluator import RetrievalEvaluator
                llm = self._llm
                if evaluation_mode == "llm" and llm is None:
                    from app.core.llm_client import LLMClient
                    llm = LLMClient.get_instance()
                evaluator = RetrievalEvaluator(llm=llm)
            except Exception as e:
                logger.warning("创建RetrievalEvaluator失败: %s", str(e))
                return None

        try:
            return evaluator.evaluate(
                query=query, results=contexts, top_k=top_k,
                evaluation_mode=evaluation_mode,
            )
        except Exception as e:
            logger.warning("检索评估失败: %s", str(e))
            return None

    def get_result(self, evaluation_id: str) -> Optional[Dict[str, Any]]:
        """获取评估结果"""
        return self._results.get(evaluation_id)

    def run_single(
        self,
        query: str,
        answer: str,
        contexts: List[Dict[str, Any]],
        reference_answer: str,
    ) -> Dict[str, Any]:
        """执行单条评估"""
        if self._ragas_evaluator is not None:
            metrics = self._ragas_evaluator.evaluate(
                query=query,
                answer=answer,
                contexts=contexts,
                reference_answer=reference_answer,
            )
        else:
            qa = QAPair(id="single", query=query, reference_answer=reference_answer)
            metrics = self._compute_basic_metrics(qa, answer, contexts)

        overall_quality = sum(metrics.values()) / len(metrics) if metrics else 0

        result = {
            "overall_quality": round(overall_quality, 4),
            "metrics": metrics,
        }

        retrieval_metrics = self._evaluate_retrieval(query, contexts)
        if retrieval_metrics:
            result["retrieval_metrics"] = retrieval_metrics

        return result

    def aggregate(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """汇总多条评估结果"""
        if not results:
            return {"mean": {}, "p25": {}, "p75": {}}

        all_metrics: Dict[str, List[float]] = {}
        for r in results:
            metrics = r.get("metrics", {})
            for key, value in metrics.items():
                if key not in all_metrics:
                    all_metrics[key] = []
                all_metrics[key].append(float(value))

        summary: Dict[str, Any] = {"mean": {}, "p25": {}, "p75": {}}
        for key, values in all_metrics.items():
            arr = np.array(values)
            summary["mean"][key] = round(float(np.mean(arr)), 4)
            summary["p25"][key] = round(float(np.percentile(arr, 25)), 4)
            summary["p75"][key] = round(float(np.percentile(arr, 75)), 4)

        return summary
