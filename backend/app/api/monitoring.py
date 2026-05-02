import os
import platform
import time
from datetime import datetime, timedelta, timezone

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

from flask import Blueprint, jsonify, current_app, request

from app.security.auth import admin_required
from app.core.llm_client import LLMClient
from app.core.embedding_manager import EmbeddingManager
from app.services.audit_service import AuditService
from app.extensions import db
from app.models.chat import TokenUsage
from app.utils.logger import logger

monitoring_bp = Blueprint("monitoring", __name__, url_prefix="/api/v1/monitoring")


@monitoring_bp.route("/health", methods=["GET"])
def health_check():
    """健康检查
    ---
    tags:
      - 监控
    responses:
      200:
        description: 健康检查结果，检查数据库/向量存储/LLM客户端连通性
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            data:
              type: object
              properties:
                status:
                  type: string
                  enum: [healthy, degraded, unhealthy]
                checks:
                  type: object
                  properties:
                    database:
                      type: string
                    vector_store:
                      type: string
                    llm_client:
                      type: string
    """
    checks = {
        "database": "unhealthy",
        "vector_store": "unhealthy",
        "llm_client": "unhealthy",
    }

    try:
        db.session.execute(db.text("SELECT 1"))
        checks["database"] = "healthy"
    except Exception as e:
        logger.warning("Health check: database unhealthy - %s", str(e))

    try:
        from app.core.deep_fusion_retriever import DeepFusionRetriever
        retriever = DeepFusionRetriever.get_instance()
        if retriever is not None:
            checks["vector_store"] = "healthy"
    except Exception as e:
        logger.warning("Health check: vector_store unhealthy - %s", str(e))

    try:
        llm = LLMClient.get_instance()
        if llm is not None:
            checks["llm_client"] = "healthy"
    except Exception as e:
        logger.warning("Health check: llm_client unhealthy - %s", str(e))

    all_healthy = all(v == "healthy" for v in checks.values())
    status = "healthy" if all_healthy else "degraded"

    return jsonify({
        "code": 200,
        "data": {
            "status": status,
            "service": "intelligent-document-assistant",
            "version": os.environ.get("APP_VERSION", "1.0.0"),
            "checks": checks,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    })


@monitoring_bp.route("/compatibility", methods=["GET"])
def compatibility_check():
    """兼容性检查端点

    供主平台探测本系统支持的API版本、认证方式、MCP工具清单等，
    用于平台侧自动适配和版本兼容性判断。
    """
    try:
        from app.mcp_server.tools import get_tool_manifest
        mcp_tools = get_tool_manifest()
    except ImportError:
        mcp_tools = []
    except Exception as e:
        logger.warning("Failed to get MCP tool manifest: %s", str(e))
        mcp_tools = []

    return jsonify({
        "code": 200,
        "data": {
            "service": "intelligent-document-assistant",
            "api_versions": ["v1"],
            "min_platform_version": "1.0.0",
            "mcp_tools": mcp_tools,
            "auth_methods": ["RS256-local", "RS256-platform"],
            "breaking_changes": [],
        },
    })


@monitoring_bp.route("/stats", methods=["GET"])
@admin_required
def system_stats():
    from sqlalchemy import func

    llm = LLMClient.get_instance()
    embedding_mgr = EmbeddingManager.get_instance()

    if HAS_PSUTIL:
        psutil.cpu_percent(interval=0)
        time.sleep(0.1)
        system_info = {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "cpu_count": psutil.cpu_count(),
            "cpu_percent": psutil.cpu_percent(interval=0.5),
            "memory_total": psutil.virtual_memory().total,
            "memory_used": psutil.virtual_memory().used,
            "memory_percent": psutil.virtual_memory().percent,
        }
    else:
        system_info = {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "cpu_count": 0,
            "cpu_percent": 0,
        }

    llm_stats = llm.get_stats()

    try:
        db_total_tokens = db.session.query(func.sum(TokenUsage.total_tokens)).scalar() or 0
        db_request_count = db.session.query(func.count(TokenUsage.id)).scalar() or 0
        llm_stats["db_total_tokens"] = db_total_tokens
        llm_stats["db_request_count"] = db_request_count
        if llm_stats["total_tokens"] == 0 and db_total_tokens > 0:
            llm_stats["total_tokens"] = db_total_tokens
        if llm_stats["request_count"] == 0 and db_request_count > 0:
            llm_stats["request_count"] = db_request_count
    except Exception as e:
        logger.warning("Failed to query TokenUsage stats: %s", str(e))

    return jsonify({
        "code": 200,
        "data": {
            "system": system_info,
            "llm": llm_stats,
            "embedding": embedding_mgr.get_stats(),
        },
    })


@monitoring_bp.route("/audit-logs", methods=["GET"])
@admin_required
def list_audit_logs():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    user_id = request.args.get("user_id")
    action = request.args.get("action")
    resource_type = request.args.get("resource_type")
    status = request.args.get("status")

    result = AuditService.query(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        status=status,
        page=page,
        per_page=per_page,
    )
    return jsonify({"code": 200, "data": result})


@monitoring_bp.route("/quality-stats", methods=["GET"])
@admin_required
def quality_stats():
    """
    质量评估结果查询API

    查询参数：
    - start_date: 开始日期 YYYY-MM-DD
    - end_date: 结束日期 YYYY-MM-DD
    - kb_id: 按知识库筛选（可选）
    - level: 按质量等级筛选A/B/C/D/E（可选）
    """
    from app.models.quality_evaluation import QualityEvaluation, QualityDailyStats

    start_date_str = request.args.get("start_date")
    end_date_str = request.args.get("end_date")
    kb_id = request.args.get("kb_id")
    level = request.args.get("level")

    if not start_date_str or not end_date_str:
        return jsonify({"code": 400, "message": "start_date和end_date参数必填"}), 400

    try:
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"code": 400, "message": "日期格式错误，应为YYYY-MM-DD"}), 400

    query = QualityDailyStats.query.filter(
        QualityDailyStats.stat_date >= start_date,
        QualityDailyStats.stat_date <= end_date,
    )

    daily_stats = query.order_by(QualityDailyStats.stat_date).all()

    total_answers = sum(s.total_answers for s in daily_stats)
    total_auto = sum(s.auto_evaluated for s in daily_stats)
    total_positive = sum(s.total_positive for s in daily_stats)
    total_negative = sum(s.total_negative for s in daily_stats)

    level_dist = {
        "A": sum(s.level_a_count for s in daily_stats),
        "B": sum(s.level_b_count for s in daily_stats),
        "C": sum(s.level_c_count for s in daily_stats),
        "D": sum(s.level_d_count for s in daily_stats),
        "E": sum(s.level_e_count for s in daily_stats),
    }

    if level and level in level_dist:
        level_dist = {level: level_dist[level]}

    avg_score = 0
    if total_auto > 0:
        weighted_sum = sum(s.avg_overall_score * s.auto_evaluated for s in daily_stats)
        avg_score = round(weighted_sum / total_auto, 1) if total_auto > 0 else 0

    positive_rate = round(total_positive / (total_positive + total_negative) * 100, 1) if (total_positive + total_negative) > 0 else 0

    hallucination_rate = 0
    blocked_count = sum(s.blocked_count for s in daily_stats)

    trend = []
    for s in daily_stats:
        trend.append({
            "date": s.stat_date.isoformat(),
            "avg_score": s.avg_overall_score,
            "positive_rate": s.positive_rate,
        })

    dimension_scores = {
        "accuracy": round(sum(s.avg_accuracy * s.auto_evaluated for s in daily_stats) / total_auto, 1) if total_auto > 0 else 0,
        "relevance": round(sum(s.avg_relevance * s.auto_evaluated for s in daily_stats) / total_auto, 1) if total_auto > 0 else 0,
        "completeness": round(sum(s.avg_completeness * s.auto_evaluated for s in daily_stats) / total_auto, 1) if total_auto > 0 else 0,
        "clarity": round(sum(s.avg_clarity * s.auto_evaluated for s in daily_stats) / total_auto, 1) if total_auto > 0 else 0,
        "safety": round(sum(s.avg_safety * s.auto_evaluated for s in daily_stats) / total_auto, 1) if total_auto > 0 else 0,
    }

    return jsonify({
        "code": 200,
        "data": {
            "summary": {
                "total_answers": total_answers,
                "avg_score": avg_score,
                "level_distribution": level_dist,
                "positive_rate": positive_rate,
                "hallucination_rate": hallucination_rate,
            },
            "trend": trend,
            "dimension_scores": dimension_scores,
        },
    })


@monitoring_bp.route("/doc-status", methods=["GET"])
def doc_status():
    """文档状态查询（仅限内部访问）"""
    from app.models.document import Document

    if request.remote_addr not in ("127.0.0.1", "::1", "localhost"):
        return jsonify({"code": 403, "message": "Forbidden"}), 403

    kb_id = request.args.get("kb_id")
    query = Document.query
    if kb_id:
        query = query.filter_by(knowledge_base_id=kb_id)
    docs = query.all()

    result = []
    for doc in docs:
        result.append({
            "id": doc.id,
            "filename": doc.original_filename,
            "status": doc.status,
            "chunk_count": doc.chunk_count,
            "index_version": doc.index_version,
            "kb_id": doc.knowledge_base_id,
        })

    return jsonify({"code": 200, "data": result, "total": len(result)})


@monitoring_bp.route("/metrics", methods=["GET"])
def prometheus_metrics():
    """
    Prometheus指标端点

    暴露Prometheus格式的指标数据，供Prometheus Server抓取。
    此端点不需要认证，因为Prometheus通常无法携带认证信息。
    建议通过网络策略限制仅Prometheus Server可访问。

    指标包括：
    - HTTP请求计数和延迟
    - LLM调用计数、Token消耗和延迟
    - 文档处理计数和延迟
    - 知识库和文档总数
    - 工作流执行计数和延迟
    """
    from app.core.metrics import MetricsRegistry, update_system_gauges

    update_system_gauges()

    registry = MetricsRegistry()
    output = registry.collect()

    from flask import Response
    return Response(output, mimetype="text/plain; version=0.0.4; charset=utf-8")


@monitoring_bp.route("/task-status/<task_id>", methods=["GET"])
def task_status(task_id: str):
    """
    查询Celery异步任务状态

    前端轮询此接口获取文档处理/索引重建等异步任务的进度。
    任务状态流转：PENDING -> STARTED -> SUCCESS/FAILURE/RETRY

    Args:
        task_id: Celery任务ID

    Returns:
        任务状态和结果信息
    """
    from app.extensions import celery

    result = celery.AsyncResult(task_id)

    response = {
        "task_id": task_id,
        "state": result.state,
    }

    if result.state == "SUCCESS":
        response["result"] = result.result
    elif result.state == "FAILURE":
        response["error"] = str(result.result)
    elif result.state == "PROGRESS":
        response["progress"] = result.info
    elif result.state == "STARTED":
        response["info"] = "任务已开始执行"

    return jsonify({"code": 200, "data": response})


@monitoring_bp.route("/audit-stats", methods=["GET"])
@admin_required
def audit_stats():
    days = request.args.get("days", 7, type=int)
    result = AuditService.get_action_stats(days=days)
    return jsonify({"code": 200, "data": result})


@monitoring_bp.route("/token-usage", methods=["GET"])
@admin_required
def token_usage_report():
    """
    Token使用详细报表API

    支持维度：
    1. 按天统计：每日Token消耗趋势
    2. 按用户统计：各用户Token消耗排名
    3. 按模型统计：各模型Token消耗分布
    4. 按请求类型统计：RAG/Agent/Chat各类型消耗
    """
    from sqlalchemy import func

    days = request.args.get("days", 30, type=int)
    user_id = request.args.get("user_id")
    group_by = request.args.get("group_by", "daily")

    since = datetime.now(timezone.utc) - timedelta(days=days)
    base_query = TokenUsage.query.filter(TokenUsage.created_at >= since)

    if user_id:
        base_query = base_query.filter(TokenUsage.user_id == user_id)

    if group_by == "daily":
        stats = (
            db.session.query(
                func.date(TokenUsage.created_at).label("date"),
                func.sum(TokenUsage.total_tokens).label("total_tokens"),
                func.sum(TokenUsage.prompt_tokens).label("prompt_tokens"),
                func.sum(TokenUsage.completion_tokens).label("completion_tokens"),
                func.count(TokenUsage.id).label("request_count"),
            )
            .filter(TokenUsage.created_at >= since)
            .group_by(func.date(TokenUsage.created_at))
            .order_by(func.date(TokenUsage.created_at))
            .all()
        )
        result = {
            "group_by": "daily",
            "data": [
                {
                    "date": str(row.date),
                    "total_tokens": row.total_tokens or 0,
                    "prompt_tokens": row.prompt_tokens or 0,
                    "completion_tokens": row.completion_tokens or 0,
                    "request_count": row.request_count or 0,
                }
                for row in stats
            ],
        }

    elif group_by == "user":
        from app.models.user import User
        stats = (
            db.session.query(
                TokenUsage.user_id,
                User.username,
                func.sum(TokenUsage.total_tokens).label("total_tokens"),
                func.count(TokenUsage.id).label("request_count"),
            )
            .join(User, TokenUsage.user_id == User.id)
            .filter(TokenUsage.created_at >= since)
            .group_by(TokenUsage.user_id, User.username)
            .order_by(func.sum(TokenUsage.total_tokens).desc())
            .limit(20)
            .all()
        )
        result = {
            "group_by": "user",
            "data": [
                {
                    "user_id": row.user_id,
                    "username": row.username,
                    "total_tokens": row.total_tokens or 0,
                    "request_count": row.request_count or 0,
                }
                for row in stats
            ],
        }

    elif group_by == "model":
        stats = (
            db.session.query(
                TokenUsage.model_name,
                func.sum(TokenUsage.total_tokens).label("total_tokens"),
                func.count(TokenUsage.id).label("request_count"),
            )
            .filter(TokenUsage.created_at >= since)
            .group_by(TokenUsage.model_name)
            .order_by(func.sum(TokenUsage.total_tokens).desc())
            .all()
        )
        result = {
            "group_by": "model",
            "data": [
                {
                    "model_name": row.model_name,
                    "total_tokens": row.total_tokens or 0,
                    "request_count": row.request_count or 0,
                }
                for row in stats
            ],
        }

    elif group_by == "type":
        stats = (
            db.session.query(
                TokenUsage.request_type,
                func.sum(TokenUsage.total_tokens).label("total_tokens"),
                func.count(TokenUsage.id).label("request_count"),
            )
            .filter(TokenUsage.created_at >= since)
            .group_by(TokenUsage.request_type)
            .order_by(func.sum(TokenUsage.total_tokens).desc())
            .all()
        )
        result = {
            "group_by": "type",
            "data": [
                {
                    "request_type": row.request_type,
                    "total_tokens": row.total_tokens or 0,
                    "request_count": row.request_count or 0,
                }
                for row in stats
            ],
        }

    else:
        total = base_query.count()
        total_tokens = base_query.with_entities(
            func.sum(TokenUsage.total_tokens)
        ).scalar() or 0
        result = {
            "group_by": "summary",
            "data": {
                "total_requests": total,
                "total_tokens": total_tokens,
                "days": days,
            },
        }

    return jsonify({"code": 200, "data": result})
