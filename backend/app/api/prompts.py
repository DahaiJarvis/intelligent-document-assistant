"""
Prompt管理API - Prompt模板的CRUD操作和版本管理

接口列表：
1. GET    /api/prompts           - 列出所有Prompt模板
2. GET    /api/prompts/<id>      - 获取指定Prompt模板
3. POST   /api/prompts/<id>/render - 渲染Prompt模板
4. PUT    /api/prompts/<id>      - 更新Prompt模板（创建新版本）
5. POST   /api/prompts/<id>/rollback - 回滚到指定版本
6. POST   /api/prompts/reload    - 热重载所有Prompt模板
"""

from flask import Blueprint, request, jsonify

from app.utils.logger import logger

prompts_bp = Blueprint("prompts", __name__, url_prefix="/api/v1/prompts")


def _get_prompt_manager():
    """获取PromptManager单例实例"""
    try:
        from app.core.prompt_manager import PromptManager
        pm = PromptManager.get_instance()
        if pm is None:
            import os
            prompts_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompts")
            prompts_dir = os.path.normpath(prompts_dir)
            pm = PromptManager(prompts_dir=prompts_dir)
        return pm
    except Exception as e:
        logger.error("Failed to get PromptManager: %s", str(e))
        return None


@prompts_bp.route("", methods=["GET"])
def list_prompts():
    """
    列出所有Prompt模板

    返回所有已加载的Prompt模板的摘要信息。
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    try:
        templates = manager.list_prompts()
        result = []
        for t in templates:
            result.append({
                "prompt_id": t.prompt_id,
                "name": t.name,
                "description": t.description,
                "version": t.version,
                "tags": t.tags,
                "variable_count": len(t.variables),
            })
        return jsonify({"prompts": result, "total": len(result)})
    except Exception as e:
        logger.error("Failed to list prompts: %s", str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>", methods=["GET"])
def get_prompt(prompt_id: str):
    """
    获取指定Prompt模板

    支持通过version参数获取指定版本。
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    version = request.args.get("version", "latest")

    try:
        template = manager.get_prompt(prompt_id, version=version)
        if template is None:
            return jsonify({"error": f"Prompt template not found: {prompt_id}"}), 404

        return jsonify({
            "prompt_id": template.prompt_id,
            "name": template.name,
            "description": template.description,
            "version": template.version,
            "template": template.template,
            "variables": template.variables,
            "tags": template.tags,
            "created_at": template.created_at,
            "updated_at": template.updated_at,
            "versions": template.versions,
            "default_variant": template.default_variant,
            "variants": {
                k: {"description": v.description, "template": v.template}
                for k, v in template.variants.items()
            },
            "system": template.system,
        })
    except Exception as e:
        logger.error("Failed to get prompt %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>/render", methods=["POST"])
def render_prompt(prompt_id: str):
    """
    渲染Prompt模板

    使用提供的变量渲染指定Prompt模板。
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    data = request.get_json(silent=True) or {}
    variables = data.get("variables", {})
    variant = data.get("variant", "")

    try:
        rendered = manager.render(prompt_id, variables, variant=variant)
        return jsonify({
            "prompt_id": prompt_id,
            "variant": variant or "default",
            "rendered": rendered,
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.error("Failed to render prompt %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>/variants", methods=["GET"])
def list_variants(prompt_id: str):
    """列出指定Prompt模板的所有变体"""
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    try:
        variants = manager.list_variants(prompt_id)
        return jsonify({
            "prompt_id": prompt_id,
            "variants": variants,
        })
    except Exception as e:
        logger.error("Failed to list variants for %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>/render_system_user", methods=["POST"])
def render_system_user(prompt_id: str):
    """渲染包含system和user分离的Prompt模板"""
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    data = request.get_json(silent=True) or {}
    variables = data.get("variables", {})
    variant = data.get("variant", "")

    try:
        system, user = manager.render_system_user(prompt_id, variables, variant=variant)
        return jsonify({
            "prompt_id": prompt_id,
            "variant": variant or "default",
            "system": system,
            "user": user,
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.error("Failed to render system/user for %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>", methods=["PUT"])
def update_prompt(prompt_id: str):
    """
    更新Prompt模板

    创建新版本，保留历史版本。
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    data = request.get_json(silent=True) or {}
    template = data.get("template", "")
    changelog = data.get("changelog", "")

    if not template:
        return jsonify({"error": "template field is required"}), 400

    try:
        new_version = manager.update_prompt(prompt_id, template=template, changelog=changelog)
        return jsonify({
            "prompt_id": prompt_id,
            "new_version": new_version,
            "message": "Prompt template updated successfully",
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        logger.error("Failed to update prompt %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>/rollback", methods=["POST"])
def rollback_prompt(prompt_id: str):
    """
    回滚Prompt模板到指定版本
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    data = request.get_json(silent=True) or {}
    target_version = data.get("target_version", "")

    if not target_version:
        return jsonify({"error": "target_version field is required"}), 400

    try:
        manager.rollback(prompt_id, target_version)
        return jsonify({
            "prompt_id": prompt_id,
            "target_version": target_version,
            "message": "Prompt template rolled back successfully",
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        logger.error("Failed to rollback prompt %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/reload", methods=["POST"])
def reload_prompts():
    """
    热重载所有Prompt模板

    从磁盘重新加载所有YAML模板文件。
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    try:
        manager.reload()
        templates = manager.list_prompts()
        return jsonify({
            "message": "Prompts reloaded successfully",
            "total": len(templates),
        })
    except Exception as e:
        logger.error("Failed to reload prompts: %s", str(e))
        return jsonify({"error": str(e)}), 500


@prompts_bp.route("/<prompt_id>/reload", methods=["POST"])
def reload_prompt(prompt_id: str):
    """
    热重载单个Prompt模板

    从磁盘重新加载指定YAML模板文件。
    """
    manager = _get_prompt_manager()
    if manager is None:
        return jsonify({"error": "PromptManager not available"}), 503

    try:
        manager.reload_prompt(prompt_id)
        template = manager.get_prompt(prompt_id)
        if template is None:
            return jsonify({"error": f"Prompt template not found after reload: {prompt_id}"}), 404

        return jsonify({
            "message": f"Prompt {prompt_id} reloaded successfully",
            "prompt_id": prompt_id,
            "version": template.version,
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        logger.error("Failed to reload prompt %s: %s", prompt_id, str(e))
        return jsonify({"error": str(e)}), 500
