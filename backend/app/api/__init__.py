"""
API蓝图注册模块

本模块负责注册所有API蓝图到Flask应用，并提供旧版API路径的301重定向。

注册的蓝图：
- qa: 问答接口（智能问答、流式问答、会话管理、反馈）
- knowledge_base: 知识库接口（CRUD、文档上传、索引重建）
- user: 用户接口（用户管理、个人设置）
- auth: 认证接口（登录、注册、Token刷新、登出）
- monitoring: 监控接口（健康检查、性能指标）
- graph: 知识图谱接口（图谱可视化、实体查询）
- admin: 管理接口（系统配置、用户管理）
- workflow: 工作流接口（工作流编排、执行）
- multimodal: 多模态接口（图片分析）
- quality_review: 质量审核接口
- evaluation: 评估接口
- prompts: Prompt管理接口

API版本化：
- 当前版本：/api/v1/xxx
- 旧版路径 /api/xxx 自动307重定向到 /api/v1/xxx
"""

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
