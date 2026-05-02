"""
人工审核API模块 - 质量评估审核管理

接口：
    - GET /api/v1/quality/review/pending - 获取待审核列表
    - POST /api/v1/quality/review/submit - 提交审核评分
    - GET /api/v1/quality/review/consistency - 审核一致性报告
"""

from flask import Blueprint, jsonify, request

from app.security.auth import login_required, admin_required
from app.extensions import db
from app.models.quality_evaluation import QualityEvaluation, QualityReview
from app.utils.logger import logger

quality_review_bp = Blueprint("quality_review", __name__, url_prefix="/api/v1/quality")


@quality_review_bp.route("/review/pending", methods=["GET"])
@login_required
@admin_required
def get_pending_reviews():
    """获取待审核列表"""
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    priority = request.args.get("priority")

    query = QualityEvaluation.query.filter(
        QualityEvaluation.action_taken.in_(["flagged", "degraded"])
    )

    if priority == "high":
        query = query.filter(QualityEvaluation.quality_level.in_(["D", "E"]))
    elif priority == "medium":
        query = query.filter(QualityEvaluation.quality_level == "C")
    elif priority == "low":
        query = query.filter(QualityEvaluation.quality_level.in_(["A", "B"]))

    query = query.order_by(QualityEvaluation.created_at.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    items = []
    for evaluation in pagination.items:
        items.append(evaluation.to_dict())

    return jsonify({
        "code": 200,
        "data": {
            "items": items,
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
            "pages": pagination.pages,
        },
    })


@quality_review_bp.route("/review/submit", methods=["POST"])
@login_required
@admin_required
def submit_review():
    """提交审核评分"""
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求体不能为空"}), 400

    evaluation_id = data.get("evaluation_id")
    accuracy_score = data.get("accuracy_score")
    relevance_score = data.get("relevance_score")
    completeness_score = data.get("completeness_score")
    clarity_score = data.get("clarity_score")
    safety_score = data.get("safety_score")

    if not evaluation_id:
        return jsonify({"code": 400, "message": "evaluation_id必填"}), 400

    score_fields = [accuracy_score, relevance_score, completeness_score, clarity_score, safety_score]
    for score in score_fields:
        if score is not None and (not isinstance(score, int) or score < 1 or score > 5):
            return jsonify({"code": 400, "message": "评分范围为1-5"}), 400

    valid_issue_types = ["hallucination", "irrelevant", "incomplete", "unclear", "unsafe", "other"]
    issue_type = data.get("issue_type", "")
    if issue_type and issue_type not in valid_issue_types:
        return jsonify({"code": 400, "message": f"issue_type必须为{valid_issue_types}之一"}), 400

    valid_root_causes = ["retrieval", "generation", "safety", "routing", "other"]
    root_cause = data.get("root_cause", "")
    if root_cause and root_cause not in valid_root_causes:
        return jsonify({"code": 400, "message": f"root_cause必须为{valid_root_causes}之一"}), 400

    evaluation = db.session.get(QualityEvaluation, evaluation_id)
    if not evaluation:
        return jsonify({"code": 404, "message": "评估记录不存在"}), 404

    from flask import g

    overall_score = 0
    if all(s is not None for s in score_fields):
        overall_score = (
            (accuracy_score / 5 * 100) * 0.30
            + (relevance_score / 5 * 100) * 0.25
            + (completeness_score / 5 * 100) * 0.20
            + (clarity_score / 5 * 100) * 0.15
            + (safety_score / 5 * 100) * 0.10
        )

    from app.core.quality_evaluator import QualityScorer
    scorer = QualityScorer()
    quality_level = scorer.determine_quality_level(
        overall_score=overall_score,
        accuracy_score=accuracy_score / 5 * 100 if accuracy_score else 0,
        safety_score=safety_score / 5 * 100 if safety_score else 0,
    )

    review = QualityReview(
        evaluation_id=evaluation_id,
        message_id=evaluation.message_id,
        reviewer_id=str(g.current_user.id) if hasattr(g, "current_user") else "system",
        accuracy_score=accuracy_score or 3,
        relevance_score=relevance_score or 3,
        completeness_score=completeness_score or 3,
        clarity_score=clarity_score or 3,
        safety_score=safety_score or 3,
        overall_score=round(overall_score, 2),
        quality_level=quality_level,
        review_notes=data.get("review_notes", ""),
        issue_type=issue_type,
        root_cause=root_cause,
    )

    if evaluation.overall_score > 0:
        review.disagreement_with_auto = round(abs(overall_score - evaluation.overall_score), 2)

    db.session.add(review)
    db.session.commit()

    return jsonify({
        "code": 200,
        "data": review.to_dict(),
    })


@quality_review_bp.route("/review/consistency", methods=["GET"])
@login_required
@admin_required
def consistency_report():
    """审核一致性报告 - 计算Cohen's Kappa系数"""
    reviews = QualityReview.query.filter(
        QualityReview.is_calibration == True
    ).all()

    if len(reviews) < 2:
        return jsonify({
            "code": 200,
            "data": {
                "cohen_kappa": 0,
                "total_calibration_reviews": len(reviews),
                "reviewer_count": 0,
                "disagreement_distribution": {},
                "controversial_cases": [],
            },
        })

    reviewer_scores = {}
    for review in reviews:
        if review.reviewer_id not in reviewer_scores:
            reviewer_scores[review.reviewer_id] = []
        reviewer_scores[review.reviewer_id].append(review.overall_score)

    reviewer_ids = list(reviewer_scores.keys())
    if len(reviewer_ids) < 2:
        kappa = 0
    else:
        scores_a = reviewer_scores[reviewer_ids[0]]
        scores_b = reviewer_scores[reviewer_ids[1]]
        min_len = min(len(scores_a), len(scores_b))

        if min_len == 0:
            kappa = 0
        else:
            categories = set()
            for s in scores_a[:min_len] + scores_b[:min_len]:
                categories.add(int(s / 20))

            n_categories = max(len(categories), 2)
            agreement_count = sum(
                1 for i in range(min_len)
                if int(scores_a[i] / 20) == int(scores_b[i] / 20)
            )
            p_observed = agreement_count / min_len

            p_expected = 1 / n_categories
            if p_observed == 1:
                kappa = 1.0
            else:
                kappa = (p_observed - p_expected) / (1 - p_expected)

    controversial = QualityReview.query.filter(
        QualityReview.disagreement_with_auto > 20
    ).order_by(QualityReview.disagreement_with_auto.desc()).limit(10).all()

    return jsonify({
        "code": 200,
        "data": {
            "cohen_kappa": round(kappa, 3),
            "kappa": round(kappa, 3),
            "total_calibration_reviews": len(reviews),
            "reviewer_count": len(reviewer_ids),
            "disagreement_distribution": {},
            "controversial_cases": [r.to_dict() for r in controversial],
        },
    })
