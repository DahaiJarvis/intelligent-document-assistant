from flask import Blueprint, redirect, url_for, request

from app.api.qa import qa_bp
from app.api.knowledge_base import kb_bp
from app.api.user import user_bp
from app.api.auth import auth_bp
from app.api.monitoring import monitoring_bp
from app.api.graph import graph_bp
from app.api.admin import admin_bp
from app.api.workflow import workflow_bp
from app.api.multimodal import multimodal_bp
from app.api.quality_review import quality_review_bp
from app.api.evaluation import evaluation_bp
from app.api.prompts import prompts_bp


API_VERSION = "v1"

_BLUEPRINT_MAPPING = {
    "qa": qa_bp,
    "knowledge_base": kb_bp,
    "user": user_bp,
    "auth": auth_bp,
    "monitoring": monitoring_bp,
    "graph": graph_bp,
    "admin": admin_bp,
    "workflow": workflow_bp,
    "multimodal": multimodal_bp,
    "quality_review": quality_review_bp,
    "evaluation": evaluation_bp,
    "prompts": prompts_bp,
}

_LEGACY_PREFIX_MAP = {
    "qa": "/api/qa",
    "knowledge_base": "/api/knowledge-bases",
    "user": "/api/users",
    "auth": "/api/auth",
    "monitoring": "/api/monitoring",
    "graph": "/api/graph",
    "admin": "/api/admin",
    "workflow": "/api/workflows",
    "multimodal": "/api/multimodal",
}


def register_blueprints(app):
    """注册所有API蓝图，带版本号前缀"""
    for name, bp in _BLUEPRINT_MAPPING.items():
        app.register_blueprint(bp)

    _register_legacy_redirects(app)


def _register_legacy_redirects(app):
    """
    注册旧版API路径的301重定向

    将 /api/xxx 请求重定向到 /api/v1/xxx，
    兼容旧客户端，同时引导迁移到版本化API。
    """
    legacy_bp = Blueprint("legacy_api", __name__)

    for name, old_prefix in _LEGACY_PREFIX_MAP.items():
        bp = _BLUEPRINT_MAPPING[name]
        new_prefix = bp.url_prefix

        _make_legacy_redirect(legacy_bp, old_prefix, new_prefix)

    app.register_blueprint(legacy_bp)


def _make_legacy_redirect(legacy_bp, old_prefix, new_prefix):
    """为旧版API路径创建307重定向规则"""
    rule_path = old_prefix.strip("/") + "/<path:subpath>"

    def redirect_view(subpath):
        return redirect(f"/{new_prefix.strip('/')}/{subpath}", code=307)

    endpoint_name = f"legacy_{old_prefix.strip('/').replace('/', '_')}"
    legacy_bp.add_url_rule(f"/{rule_path}", endpoint=endpoint_name, view_func=redirect_view, methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])

    root_endpoint = f"legacy_{old_prefix.strip('/').replace('/', '_')}_root"

    def redirect_root():
        return redirect(f"/{new_prefix.strip('/')}/", code=307)

    legacy_bp.add_url_rule(f"/{old_prefix.strip('/')}/", endpoint=root_endpoint, view_func=redirect_root, methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
