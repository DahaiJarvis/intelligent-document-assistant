"""
评估报告API - 模型评估Pipeline的HTTP接口

功能：
1. 创建评估任务
2. 查询评估结果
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
