"""
评估报告API - 模型评估Pipeline的HTTP接口

功能：
1. 创建评估任务
2. 查询评估结果
3. 检索评估：对检索结果计算冗余率、Precision@K、Recall@K、MRR、NDCG
"""

from flask import Blueprint, request, jsonify

from app.security.auth import login_required
from app.utils.logger import logger

evaluation_bp = Blueprint("evaluation", __name__, url_prefix="/api/v1/evaluation")


@evaluation_bp.route("/run", methods=["POST"])
@login_required
def run_evaluation():
    """创建评估任务"""
    data = request.get_json(silent=True) or {}
    dataset_id = data.get("dataset_id", "")

    from app.core.evaluation_pipeline import EvaluationPipeline
    pipeline = EvaluationPipeline()

    try:
        result = pipeline.run(dataset_id=dataset_id)
        return jsonify(result), 202
    except Exception as e:
        logger.error("Evaluation run failed: %s", str(e))
        return jsonify({"error": str(e)}), 500


@evaluation_bp.route("/<evaluation_id>", methods=["GET"])
@login_required
def get_evaluation_result(evaluation_id: str):
    """查询评估结果"""
    from app.core.evaluation_pipeline import EvaluationPipeline
    pipeline = EvaluationPipeline()

    try:
        result = pipeline.get_result(evaluation_id)
        if result:
            return jsonify(result), 200
        return jsonify({"error": "Evaluation not found"}), 404
    except Exception as e:
        logger.error("Get evaluation result failed: %s", str(e))
        return jsonify({"error": str(e)}), 500


@evaluation_bp.route("/retrieval", methods=["POST"])
@login_required
def evaluate_retrieval():
    """
    检索评估 - 对检索结果计算冗余率、Precision@K、Recall@K、MRR、NDCG

    请求体：
    {
        "query": "用户查询",
        "results": [{"content": "文档内容", "score": 0.8}, ...],
        "top_k": 5,
        "evaluation_mode": "embedding"  // 可选，"embedding"(默认，零LLM调用) 或 "llm"(2次LLM调用)
    }
    """
    data = request.get_json(silent=True) or {}
    query = data.get("query", "")
    results = data.get("results", [])
    top_k = data.get("top_k", 5)
    evaluation_mode = data.get("evaluation_mode", "embedding")

    if not query:
        return jsonify({"error": "query is required"}), 400
    if not results:
        return jsonify({"error": "results is required"}), 400

    try:
        from app.core.retrieval_evaluator import RetrievalEvaluator

        llm = None
        if evaluation_mode == "llm":
            from app.core.llm_client import LLMClient
            llm = LLMClient.get_instance()

        evaluator = RetrievalEvaluator(llm=llm)
        metrics = evaluator.evaluate(
            query=query, results=results, top_k=top_k,
            evaluation_mode=evaluation_mode,
        )

        return jsonify(metrics), 200
    except Exception as e:
        logger.error("Retrieval evaluation failed: %s", str(e))
        return jsonify({"error": str(e)}), 500
