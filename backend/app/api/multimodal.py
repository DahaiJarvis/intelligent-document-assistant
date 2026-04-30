"""
多模态API - 图片理解和音频转写接口

提供功能：
    1. 图片上传和分析（OCR、描述、问答）
    2. 音频上传和转写
    3. 多模态文件格式支持查询
"""

import base64
import os

from flask import Blueprint, jsonify, request

from app.security.auth import login_required
from app.utils.logger import logger

multimodal_bp = Blueprint("multimodal", __name__, url_prefix="/api/v1/multimodal")


@multimodal_bp.route("/analyze-image", methods=["POST"])
@login_required
def analyze_image():
    """
    图片分析接口

    请求体（multipart/form-data）：
    - image: 图片文件
    - query: 关于图片的问题（默认："请描述这张图片的内容"）
    - mode: 分析模式（analyze/ocr/describe）
    """
    from app.core.multimodal_service import MultiModalService

    if "image" not in request.files:
        return jsonify({"code": 400, "message": "请上传图片文件"}), 400

    file = request.files["image"]
    if not file.filename:
        return jsonify({"code": 400, "message": "文件名不能为空"}), 400

    image_format = MultiModalService.get_image_format(file.filename)
    if image_format not in MultiModalService.SUPPORTED_FORMATS:
        return jsonify({
            "code": 400,
            "message": f"不支持的图片格式，支持: {', '.join(MultiModalService.SUPPORTED_FORMATS)}",
        }), 400

    query = request.form.get("query", "请描述这张图片的内容")
    mode = request.form.get("mode", "analyze")

    try:
        image_data = base64.b64encode(file.read()).decode("utf-8")
        service = MultiModalService.get_instance()

        if mode == "ocr":
            result = service.extract_text_from_image(image_data, image_format)
        elif mode == "describe":
            result = service.describe_image(image_data, image_format)
        else:
            result = service.analyze_image(image_data, query, image_format)

        if result.get("success"):
            return jsonify({"code": 200, "data": result["result"]})
        else:
            return jsonify({"code": 400, "message": result.get("result", "分析失败")}), 400

    except Exception as e:
        logger.error("Image analysis failed: %s", str(e))
        return jsonify({"code": 500, "message": f"图片分析失败: {str(e)}"}), 500


@multimodal_bp.route("/transcribe-audio", methods=["POST"])
@login_required
def transcribe_audio():
    """
    音频转写接口

    请求体（multipart/form-data）：
    - audio: 音频文件
    - language: 语言代码（zh/en/ja等，可选）
    - prompt: 提示词（可选）
    - enable_speaker_diarization: 是否启用说话人分离（可选，默认false）
    """
    from app.core.audio_service import AudioTranscriptionService

    if "audio" not in request.files:
        return jsonify({"code": 400, "message": "请上传音频文件"}), 400

    file = request.files["audio"]
    if not file.filename:
        return jsonify({"code": 400, "message": "文件名不能为空"}), 400

    audio_format = AudioTranscriptionService.get_audio_format(file.filename)
    if not audio_format:
        return jsonify({
            "code": 400,
            "message": f"不支持的音频格式，支持: {', '.join(AudioTranscriptionService.SUPPORTED_FORMATS)}",
        }), 400

    language = request.form.get("language")
    prompt = request.form.get("prompt")
    enable_speaker_diarization = request.form.get("enable_speaker_diarization", "false").lower() == "true"

    upload_dir = os.environ.get("UPLOAD_DIR", "data/uploads")
    os.makedirs(upload_dir, exist_ok=True)

    temp_path = os.path.join(upload_dir, f"audio_{os.getpid()}_{file.filename}")
    try:
        file.save(temp_path)

        service = AudioTranscriptionService.get_instance()
        result = service.transcribe(
            temp_path,
            language=language,
            prompt=prompt,
            enable_speaker_diarization=enable_speaker_diarization,
        )

        if result.get("success"):
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "转写失败")}), 400

    except Exception as e:
        logger.error("Audio transcription failed: %s", str(e))
        return jsonify({"code": 500, "message": f"音频转写失败: {str(e)}"}), 500
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


@multimodal_bp.route("/supported-formats", methods=["GET"])
@login_required
def get_supported_formats():
    """获取多模态支持的文件格式"""
    from app.core.multimodal_service import MultiModalService
    from app.core.audio_service import AudioTranscriptionService

    service = AudioTranscriptionService.get_instance()

    return jsonify({
        "code": 200,
        "data": {
            "image": {
                "formats": list(MultiModalService.SUPPORTED_FORMATS),
                "max_size": MultiModalService.MAX_IMAGE_SIZE,
            },
            "audio": {
                "formats": list(AudioTranscriptionService.SUPPORTED_FORMATS),
                "max_size": AudioTranscriptionService.MAX_FILE_SIZE,
                "engines": service.get_available_engines(),
            },
        },
    })
