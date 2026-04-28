import json
import os
import tempfile
import uuid
from flask import Blueprint, request, jsonify, Response, stream_with_context

from app.security.auth import login_required, admin_required, JWTManager
from app.services.qa_service import QAService
from app.core.multimodal_service import MultiModalService
from app.core.document_processor import DocumentProcessor
from app.extensions import limiter
from app.utils.logger import logger

ALLOWED_PARSE_EXTENSIONS = {"pdf", "docx", "doc", "txt", "md", "csv", "xlsx", "xls"}

qa_bp = Blueprint("qa", __name__, url_prefix="/api/qa")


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

        tmp_dir = tempfile.mkdtemp()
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
            try:
                import shutil
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except OSError:
                pass

    return jsonify({"code": 200, "data": results})


@qa_bp.route("/ask", methods=["POST"])
@login_required
@limiter.limit("30/minute")
def ask():
    """
    智能问答接口 - 接收用户问题并返回回答

    请求体：
    {
        "query": "用户问题",
        "knowledge_base_id": "知识库ID（可选）",
        "session_id": "会话ID（可选）"
    }
    """
    data = request.get_json()
    if not data or not data.get("query"):
        return jsonify({"code": 400, "message": "问题不能为空"}), 400

    user = request.current_user
    qa_service = QAService()

    result = qa_service.ask(
        query=data["query"],
        user_id=user["user_id"],
        knowledge_base_id=data.get("knowledge_base_id"),
        session_id=data.get("session_id"),
        has_files=data.get("has_files", False),
        file_contexts=data.get("file_contexts", []),
    )

    return jsonify({"code": 200, "data": result})


@qa_bp.route("/ask/stream", methods=["POST"])
@login_required
@limiter.limit("30/minute")
def ask_stream():
    """
    流式问答接口 - 通过SSE协议实时推送生成内容

    请求体同 /ask 接口，响应为SSE事件流。
    事件类型：
    - route: 路由决策信息
    - sources: 检索到的来源
    - content: 生成内容片段
    - thought/plan/act/observe: Agent推理过程
    - done: 生成完成
    """
    data = request.get_json()
    if not data or not data.get("query"):
        return jsonify({"code": 400, "message": "问题不能为空"}), 400

    user = request.current_user
    qa_service = QAService()

    def generate():
        for event in qa_service.ask_stream(
            query=data["query"],
            user_id=user["user_id"],
            knowledge_base_id=data.get("knowledge_base_id"),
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
    qa_service = QAService()
    messages = qa_service.get_session_messages(session_id)
    return jsonify({"code": 200, "data": messages})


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
