"""
问答API模块

本模块提供智能问答相关的HTTP接口，是前端与后端问答系统的交互入口。

接口列表：
- POST /parse-files: 文件解析（支持pdf/docx/txt/md/csv/xlsx等格式）
- POST /ask: 同步智能问答（返回完整回答）
- POST /ask/stream: 流式智能问答（SSE事件流，打字机效果）
- GET /sessions: 获取用户会话列表
- POST /sessions: 创建新会话
- GET /sessions/<id>: 获取会话详情
- GET /sessions/<id>/messages: 获取会话消息列表
- DELETE /sessions/<id>: 删除会话
- POST /analyze-image: 图片分析（多模态问答）
- POST /feedback: 提交用户反馈（positive/negative）
- POST /conversation-rating: 提交对话评分（1-5分）
- GET /adaptive-weights: 获取自适应权重统计（管理员）
- POST /adaptive-weights/reset: 重置自适应权重（管理员）

安全措施：
- 所有接口需登录（@login_required）
- 管理员接口需管理员权限（@admin_required）
- 限流保护（@limiter.limit）
"""

import json
import os
import atexit
import shutil
import tempfile
import time
import uuid
from flask import Blueprint, request, jsonify, Response, stream_with_context

from app.security.auth import login_required, admin_required, JWTManager
from app.services.qa_service import QAService
from app.core.multimodal_service import MultiModalService
from app.core.document_processor import DocumentProcessor
from app.extensions import limiter
from app.utils.logger import logger

ALLOWED_PARSE_EXTENSIONS = {"pdf", "docx", "doc", "txt", "md", "csv", "xlsx", "xls"}

qa_bp = Blueprint("qa", __name__, url_prefix="/api/v1/qa")

_active_temp_dirs: set = set()
_atexit_registered = False


def _cleanup_temp_dirs():
    """atexit回调：进程退出时清理所有活跃的临时目录"""
    for tmp_dir in list(_active_temp_dirs):
        try:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass
    _active_temp_dirs.clear()


def _register_atexit():
    """注册atexit清理回调（仅注册一次）"""
    global _atexit_registered
    if not _atexit_registered:
        atexit.register(_cleanup_temp_dirs)
        _atexit_registered = True


def _create_tracked_temp_dir() -> str:
    """创建受追踪的临时目录，确保异常退出时也能被清理"""
    _register_atexit()
    tmp_dir = tempfile.mkdtemp()
    _active_temp_dirs.add(tmp_dir)
    return tmp_dir


def _remove_tracked_temp_dir(tmp_dir: str):
    """清理并移除受追踪的临时目录"""
    try:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    except Exception:
        pass
    _active_temp_dirs.discard(tmp_dir)


@qa_bp.route("/parse-files", methods=["POST"])
@login_required
@limiter.limit("10/minute")
def parse_files():
    uploaded = request.files.getlist("files")
    if not uploaded:
        return jsonify({"code": 400, "message": "未找到上传文件"}), 400

    processor = DocumentProcessor.get_instance()
    results = []

    for f in uploaded:
        if not f.filename:
            continue
        ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if ext not in ALLOWED_PARSE_EXTENSIONS:
            results.append({"filename": f.filename, "success": False, "error": f"不支持的文件类型: {ext}"})
            continue

        tmp_dir = _create_tracked_temp_dir()
        tmp_path = os.path.join(tmp_dir, f"{uuid.uuid4().hex}.{ext}")
        try:
            f.save(tmp_path)
            parsed = processor.parse_document(tmp_path, ext)
            text = parsed.get("text", "")
            if not text.strip():
                results.append({"filename": f.filename, "success": False, "error": f"文件内容为空或无法解析（.{ext}格式可能需要额外支持）"})
                continue
            max_chars = 8000
            if len(text) > max_chars:
                text = text[:max_chars] + f"\n\n... [文件内容过长，已截断，共{len(parsed.get('text', ''))}字符]"
            results.append({
                "filename": f.filename,
                "success": True,
                "content": text,
                "file_type": ext,
                "char_count": len(parsed.get("text", "")),
            })
        except Exception as e:
            logger.error("Failed to parse file %s: %s", f.filename, str(e))
            results.append({"filename": f.filename, "success": False, "error": str(e)})
        finally:
            _remove_tracked_temp_dir(tmp_dir)

    return jsonify({"code": 200, "data": results})


@qa_bp.route("/ask", methods=["POST"])
@login_required
@limiter.limit("30/minute")
def ask():
    """智能问答
    ---
    tags:
      - 问答
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - query
          properties:
            query:
              type: string
              description: 用户问题
              example: 什么是机器学习？
            knowledge_base_id:
              type: string
              description: 知识库ID（可选）
            session_id:
              type: string
              description: 会话ID（可选，不传则创建新会话）
            has_files:
              type: boolean
              description: 是否包含文件上下文
              example: false
            file_contexts:
              type: array
              description: 文件上下文列表
              items:
                type: object
    responses:
      200:
        description: 问答结果
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            data:
              type: object
              properties:
                answer:
                  type: string
                sources:
                  type: array
                  items:
                    type: object
                session_id:
                  type: string
                message_id:
                  type: string
                trace_id:
                  type: string
      400:
        description: 问题不能为空
    """
    data = request.get_json()
    if not data or not data.get("query"):
        return jsonify({"code": 400, "message": "问题不能为空"}), 400

    user = request.current_user
    qa_service = QAService()

    # 兼容knowledge_base_id的string和array两种格式
    kb_id_raw = data.get("knowledge_base_id")
    knowledge_base_id = kb_id_raw if isinstance(kb_id_raw, list) else kb_id_raw

    result = qa_service.ask(
        query=data["query"],
        user_id=user["user_id"],
        knowledge_base_id=knowledge_base_id,
        document_ids=data.get("document_ids", []),
        session_id=data.get("session_id"),
        has_files=data.get("has_files", False),
        file_contexts=data.get("file_contexts", []),
    )

    return jsonify({"code": 200, "data": result})


@qa_bp.route("/ask/stream", methods=["POST"])
@login_required
@limiter.limit("30/minute")
def ask_stream():
    """流式问答（SSE）
    ---
    tags:
      - 问答
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - query
          properties:
            query:
              type: string
              description: 用户问题
              example: 什么是深度学习？
            knowledge_base_id:
              type: string
              description: 知识库ID（可选）
            session_id:
              type: string
              description: 会话ID（可选）
    responses:
      200:
        description: SSE事件流，事件类型包括route/sources/content/thought/plan/act/observe/done
    """
    data = request.get_json()
    if not data or not data.get("query"):
        return jsonify({"code": 400, "message": "问题不能为空"}), 400

    user = request.current_user
    qa_service = QAService()

    # 兼容knowledge_base_id的string和array两种格式
    kb_id_raw = data.get("knowledge_base_id")
    knowledge_base_id = kb_id_raw if isinstance(kb_id_raw, list) else kb_id_raw

    def generate():
        for event in qa_service.ask_stream(
            query=data["query"],
            user_id=user["user_id"],
            knowledge_base_id=knowledge_base_id,
            document_ids=data.get("document_ids", []),
            session_id=data.get("session_id"),
            has_files=data.get("has_files", False),
            file_contexts=data.get("file_contexts", []),
        ):
            event_data = json.dumps(event, ensure_ascii=False)
            yield f"data: {event_data}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@qa_bp.route("/sessions", methods=["GET"])
@login_required
def list_sessions():
    """获取用户会话列表
    ---
    tags:
      - 问答
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - name: page
        in: query
        type: integer
        default: 1
        description: 页码
      - name: per_page
        in: query
        type: integer
        default: 20
        description: 每页数量
    responses:
      200:
        description: 会话列表
    """
    user = request.current_user
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    qa_service = QAService()
    result = qa_service.get_user_sessions(user["user_id"], page, per_page)
    return jsonify({"code": 200, "data": result})


@qa_bp.route("/sessions", methods=["POST"])
@login_required
def create_session():
    user = request.current_user
    data = request.get_json() or {}

    qa_service = QAService()
    session = qa_service.create_session(
        user_id=user["user_id"],
        knowledge_base_id=data.get("knowledge_base_id"),
        title=data.get("title", "新对话"),
    )
    return jsonify({"code": 200, "data": session.to_dict()})


@qa_bp.route("/sessions/<session_id>", methods=["GET"])
@login_required
def get_session(session_id):
    qa_service = QAService()
    session = qa_service.get_session(session_id)
    if session is None:
        return jsonify({"code": 404, "message": "会话不存在"}), 404
    return jsonify({"code": 200, "data": session.to_dict()})


@qa_bp.route("/sessions/<session_id>/messages", methods=["GET"])
@login_required
def get_messages(session_id):
    try:
        qa_service = QAService()
        messages = qa_service.get_session_messages(session_id)
        return jsonify({"code": 200, "data": messages})
    except Exception as e:
        logger.error("Failed to get messages for session %s: %s", session_id, str(e), exc_info=True)
        return jsonify({"code": 500, "message": "获取消息列表失败"}), 500


@qa_bp.route("/sessions/<session_id>", methods=["DELETE"])
@login_required
def delete_session(session_id):
    qa_service = QAService()
    success = qa_service.delete_session(session_id)
    if not success:
        return jsonify({"code": 404, "message": "会话不存在"}), 404
    return jsonify({"code": 200, "message": "删除成功"})


@qa_bp.route("/analyze-image", methods=["POST"])
@login_required
@limiter.limit("10/minute")
def analyze_image():
    """
    图片分析接口 - 多模态问答

    请求体 (multipart/form-data):
    - image: 图片文件
    - query: 关于图片的问题（可选，默认描述图片内容）
    """
    if "image" not in request.files:
        return jsonify({"code": 400, "message": "请上传图片文件"}), 400

    file = request.files["image"]
    if not file.filename:
        return jsonify({"code": 400, "message": "文件名不能为空"}), 400

    import base64
    from app.core.multimodal_service import MultiModalService

    image_format = MultiModalService.get_image_format(file.filename)
    image_data = base64.b64encode(file.read()).decode("utf-8")

    query = request.form.get("query", "请描述这张图片的内容")

    mm_service = MultiModalService.get_instance()
    result = mm_service.analyze_image(image_data, query, image_format)

    if result["success"]:
        return jsonify({"code": 200, "data": result["result"]})
    else:
        return jsonify({"code": 500, "message": result["result"]}), 500


@qa_bp.route("/feedback", methods=["POST"])
@login_required
def submit_feedback():
    """提交用户反馈
    ---
    tags:
      - 问答
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - message_id
            - feedback
          properties:
            message_id:
              type: string
              description: 消息ID
            feedback:
              type: string
              description: 反馈类型
              enum: [positive, negative]
    responses:
      200:
        description: 反馈已提交
      400:
        description: 参数错误
      404:
        description: 消息不存在
    """
    data = request.get_json()
    if not data or not data.get("message_id") or not data.get("feedback"):
        return jsonify({"code": 400, "message": "message_id和feedback不能为空"}), 400

    message_id = data["message_id"]
    feedback = data["feedback"]

    if feedback not in ("positive", "negative"):
        return jsonify({"code": 400, "message": "feedback必须为positive或negative"}), 400

    from app.models.chat import ChatMessage
    from app.extensions import db

    message = db.session.get(ChatMessage, message_id)
    if message is None:
        return jsonify({"code": 404, "message": "消息不存在"}), 404

    message.feedback = feedback

    reason = data.get("reason")
    detail = data.get("detail")
    if reason:
        valid_reasons = [
            "factual_error", "irrelevant", "incomplete",
            "unclear", "unsafe", "outdated", "other",
        ]
        if reason not in valid_reasons:
            return jsonify({"code": 400, "message": f"reason必须为{valid_reasons}之一"}), 400
        message.feedback_reason = reason
    if detail:
        message.feedback_detail = detail

    db.session.commit()

    try:
        from app.core.metrics import record_qa_feedback
        record_qa_feedback(feedback_type=feedback, reason=reason or "")
    except Exception as e:
        logger.warning("Record feedback metric failed: %s", str(e))

    try:
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner
        learner = AdaptiveWeightLearner.get_instance()
        learner.record_feedback(
            message_id=message_id,
            feedback=feedback,
            retrieval_sources=message.retrieval_sources,
        )
    except Exception as e:
        logger.warning("Adaptive weight update failed: %s", str(e))

    return jsonify({"code": 200, "data": {"feedback_recorded": True}, "message": "反馈已提交"})


@qa_bp.route("/conversation-rating", methods=["POST"])
@login_required
def submit_conversation_rating():
    """提交对话评分
    ---
    tags:
      - 问答
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - session_id
            - rating
          properties:
            session_id:
              type: string
              description: 会话ID
            rating:
              type: integer
              description: 评分1-5
              minimum: 1
              maximum: 5
    responses:
      200:
        description: 评分已提交
    """
    data = request.get_json()
    if not data or not data.get("session_id") or data.get("rating") is None:
        return jsonify({"code": 400, "message": "session_id和rating不能为空"}), 400

    rating = data["rating"]
    if not isinstance(rating, int) or rating < 1 or rating > 5:
        return jsonify({"code": 400, "message": "rating必须为1-5的整数"}), 400

    from app.models.chat import ChatMessage, ChatSession
    from app.extensions import db

    session = db.session.get(ChatSession, data["session_id"])
    if session is None:
        return jsonify({"code": 404, "message": "会话不存在"}), 404

    assistant_messages = ChatMessage.query.filter_by(
        session_id=data["session_id"],
        role="assistant",
    ).all()

    for msg in assistant_messages:
        msg.conversation_rating = rating

    db.session.commit()

    return jsonify({"code": 200, "message": "评分已提交"})


@qa_bp.route("/adaptive-weights", methods=["GET"])
@login_required
@admin_required
def get_adaptive_weights():
    """获取自适应权重统计信息（管理员接口）"""
    try:
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner
        learner = AdaptiveWeightLearner.get_instance()
        stats = learner.get_stats()
        return jsonify({"code": 200, "data": stats})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e)}), 500


@qa_bp.route("/adaptive-weights/reset", methods=["POST"])
@login_required
@admin_required
def reset_adaptive_weights():
    """重置自适应权重为默认值（管理员接口）"""
    try:
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner
        learner = AdaptiveWeightLearner.get_instance()
        learner.reset_weights()
        return jsonify({"code": 200, "message": "权重已重置"})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e)}), 500
