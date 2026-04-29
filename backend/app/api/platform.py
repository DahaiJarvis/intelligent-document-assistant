"""
开放平台API接口 - 行业模块SDK、API开放平台、插件市场、多租户SaaS

提供完整的RESTful API，覆盖M4.2开放平台与生态的四大核心功能：
1. 行业模块SDK - 模块注册/发现/调用
2. API密钥管理 - 密钥创建/吊销/查询
3. 插件市场 - 插件提交/审核/安装/卸载
4. 多租户管理 - 租户创建/配额/计费
"""

import functools

from flask import Blueprint, request, jsonify, g

from app.security.auth import login_required, admin_required
from app.utils.logger import logger

platform_bp = Blueprint("platform", __name__, url_prefix="/api/platform")


def _sanitize_error(e: Exception) -> str:
    """
    错误信息脱敏，避免在响应中暴露内部实现细节
    
    将异常详情记录到日志中，但返回给客户端的是通用错误提示，
    防止泄露数据库结构、文件路径等敏感信息。
    """
    logger.error("Internal error: %s", str(e))
    return "服务器内部错误，请稍后重试"


def _validate_pagination() -> tuple:
    """
    校验分页参数，返回(page, page_size)
    
    从URL查询参数中提取page和page_size，进行类型转换和边界校验：
    - page: 最小为1，非数字默认为1
    - page_size: 范围1-100，非数字默认为20
    """
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        page_size = max(1, min(100, int(request.args.get("page_size", 20))))
    except (ValueError, TypeError):
        page_size = 20
    return page, page_size


def api_key_required(f):
    """
    API Key认证装饰器

    用于外部API端点的认证，从请求头中提取API Key并验证。
    请求头格式：Authorization: Bearer <api_key>
    """
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"code": 401, "message": "缺少API Key认证信息"}), 401

        raw_key = auth_header[7:]
        if not raw_key:
            return jsonify({"code": 401, "message": "API Key不能为空"}), 401

        try:
            from app.core.api_platform import APIPlatformManager
            manager = APIPlatformManager()
            key_info = manager.validate_api_key(raw_key)
            if not key_info:
                return jsonify({"code": 401, "message": "API Key无效或已过期"}), 401

            # 检查频率限制
            if not manager.check_rate_limit(key_info["tenant_id"], raw_key):
                return jsonify({"code": 429, "message": "API调用频率超限，请稍后重试"}), 429

            # 检查配额
            if not manager.check_quota(key_info["tenant_id"], "api_calls"):
                return jsonify({"code": 403, "message": "API调用配额已用尽"}), 403

            # 将认证信息存入g对象供后续使用
            g.api_key_info = key_info
            return f(*args, **kwargs)
        except Exception as e:
            return jsonify({"code": 500, "message": _sanitize_error(e)}), 500

    return decorated


# ==================== API密钥管理 ====================

@platform_bp.route("/api-keys", methods=["POST"])
@login_required
def create_api_key():
    """
    创建API密钥

    请求体：
    {
        "tenant_id": "租户ID",
        "name": "密钥名称",
        "scopes": "read,write",
        "rate_limit": 100,
        "expires_at": "2025-12-31T23:59:59Z"  // 可选
    }
    """
    data = request.get_json()
    if not data or "tenant_id" not in data or "name" not in data:
        return jsonify({"code": 400, "message": "缺少tenant_id或name参数"}), 400

    try:
        from app.models.platform import APIKey, Tenant
        tenant = Tenant.query.get(data["tenant_id"])
        if not tenant:
            return jsonify({"code": 404, "message": "租户不存在"}), 404

        if not tenant.is_active:
            return jsonify({"code": 403, "message": "租户未激活"}), 403

        existing_count = APIKey.query.filter_by(
            tenant_id=data["tenant_id"], status="active"
        ).count()
        if tenant.max_api_keys > 0 and existing_count >= tenant.max_api_keys:
            return jsonify({"code": 403, "message": f"API密钥数量已达上限({tenant.max_api_keys})"}), 403

        key_pair = APIKey.generate_key_pair()
        from datetime import datetime, timezone
        expires_at = None
        if data.get("expires_at"):
            from dateutil.parser import parse
            expires_at = parse(data["expires_at"])

        api_key = APIKey(
            tenant_id=data["tenant_id"],
            name=data["name"],
            key_prefix=key_pair["key_prefix"],
            key_hash=key_pair["key_hash"],
            secret=key_pair["secret"],
            scopes=data.get("scopes", "read"),
            rate_limit=data.get("rate_limit", 100),
            expires_at=expires_at,
        )

        from app.extensions import db
        db.session.add(api_key)
        db.session.commit()

        result = api_key.to_dict()
        result["key"] = key_pair["key"]

        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/api-keys", methods=["GET"])
@login_required
def list_api_keys():
    """获取API密钥列表"""
    tenant_id = request.args.get("tenant_id")
    if not tenant_id:
        return jsonify({"code": 400, "message": "缺少tenant_id参数"}), 400

    try:
        from app.models.platform import APIKey
        keys = APIKey.query.filter_by(tenant_id=tenant_id).order_by(
            APIKey.created_at.desc()
        ).all()

        return jsonify({
            "code": 200,
            "data": [k.to_dict() for k in keys],
            "total": len(keys),
        })
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/api-keys/<key_id>", methods=["DELETE"])
@login_required
def revoke_api_key(key_id):
    """吊销API密钥"""
    try:
        from app.models.platform import APIKey
        api_key = APIKey.query.get(key_id)
        if not api_key:
            return jsonify({"code": 404, "message": "API密钥不存在"}), 404

        api_key.status = "revoked"
        from app.extensions import db
        db.session.commit()

        return jsonify({"code": 200, "message": "API密钥已吊销"})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


# ==================== API文档与统计 ====================

@platform_bp.route("/api-docs", methods=["GET"])
@login_required
def get_api_docs():
    """获取OpenAPI 3.0规范的API文档"""
    try:
        from app.core.api_platform import APIPlatformManager
        manager = APIPlatformManager()
        docs = manager.generate_api_docs()
        return jsonify({"code": 200, "data": docs})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/api-endpoints", methods=["GET"])
@login_required
def get_api_endpoints():
    """获取API端点列表"""
    try:
        from app.core.api_platform import APIPlatformManager
        manager = APIPlatformManager()
        endpoints = manager.get_endpoint_list()
        return jsonify({"code": 200, "data": endpoints})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/api-stats/<tenant_id>", methods=["GET"])
@login_required
def get_api_stats(tenant_id):
    """获取API调用统计"""
    try:
        from app.core.api_platform import APIPlatformManager
        manager = APIPlatformManager()
        stats = manager.get_call_stats(tenant_id)
        return jsonify({"code": 200, "data": stats})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


# ==================== 插件市场 ====================

@platform_bp.route("/plugins", methods=["POST"])
@login_required
def submit_plugin():
    """
    提交插件到市场

    请求体：
    {
        "name": "my_plugin",
        "display_name": "我的插件",
        "version": "1.0.0",
        "author": "作者",
        "entry_module": "my_plugin:MyPlugin",
        "description": "插件描述",
        "category": "industry",
        "industry": "financial",
        "permissions": ["document:read"],
        "config_schema": {}
    }
    """
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求体为空"}), 400

    user = request.current_user
    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.submit_plugin(
            manifest=data,
            submitted_by=user.get("user_id"),
            tenant_id=data.get("tenant_id"),
        )

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "提交失败"), "data": result}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/<plugin_id>/review", methods=["POST"])
@admin_required
def review_plugin(plugin_id):
    """
    审核插件

    请求体：
    {
        "action": "approve",  // approve/reject
        "comment": "审核意见"
    }
    """
    data = request.get_json()
    if not data or "action" not in data:
        return jsonify({"code": 400, "message": "缺少action参数"}), 400

    user = request.current_user
    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.review_plugin(
            plugin_id=plugin_id,
            action=data["action"],
            reviewer_id=user.get("user_id"),
            comment=data.get("comment"),
        )

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "审核失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/<plugin_id>/publish", methods=["POST"])
@admin_required
def publish_plugin(plugin_id):
    """发布插件"""
    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.publish_plugin(plugin_id)

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "发布失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/market", methods=["GET"])
@login_required
def get_market_plugins():
    """获取插件市场列表"""
    category = request.args.get("category")
    industry = request.args.get("industry")
    keyword = request.args.get("keyword")
    page, page_size = _validate_pagination()

    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.get_published_plugins(
            category=category,
            industry=industry,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/install", methods=["POST"])
@login_required
def install_plugin():
    """
    安装插件

    请求体：
    {
        "tenant_id": "租户ID",
        "plugin_id": "插件ID",
        "config": {}
    }
    """
    data = request.get_json()
    if not data or "tenant_id" not in data or "plugin_id" not in data:
        return jsonify({"code": 400, "message": "缺少tenant_id或plugin_id参数"}), 400

    user = request.current_user
    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.install_plugin(
            tenant_id=data["tenant_id"],
            plugin_id=data["plugin_id"],
            installed_by=user.get("user_id"),
            config=data.get("config"),
        )

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "安装失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/uninstall", methods=["POST"])
@login_required
def uninstall_plugin():
    """
    卸载插件

    请求体：
    {
        "tenant_id": "租户ID",
        "plugin_id": "插件ID"
    }
    """
    data = request.get_json()
    if not data or "tenant_id" not in data or "plugin_id" not in data:
        return jsonify({"code": 400, "message": "缺少tenant_id或plugin_id参数"}), 400

    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.uninstall_plugin(
            tenant_id=data["tenant_id"],
            plugin_id=data["plugin_id"],
        )

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "卸载失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/<plugin_id>/rate", methods=["POST"])
@login_required
def rate_plugin(plugin_id):
    """
    评分插件

    请求体：
    {
        "score": 4.5
    }
    """
    data = request.get_json()
    if not data or "score" not in data:
        return jsonify({"code": 400, "message": "缺少score参数"}), 400

    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.rate_plugin(plugin_id, float(data["score"]))

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "评分失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/plugins/tenant/<tenant_id>", methods=["GET"])
@login_required
def get_tenant_plugins(tenant_id):
    """获取租户已安装的插件"""
    try:
        from app.core.plugin_market import PluginMarketManager
        manager = PluginMarketManager()
        result = manager.get_tenant_plugins(tenant_id)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


# ==================== 多租户管理 ====================

@platform_bp.route("/tenants", methods=["POST"])
@admin_required
def create_tenant():
    """
    创建租户

    请求体：
    {
        "name": "租户名称",
        "code": "tenant_code",
        "tier": "free",
        "contact_name": "联系人",
        "contact_email": "email@example.com",
        "contact_phone": "13800138000"
    }
    """
    data = request.get_json()
    if not data or "name" not in data or "code" not in data:
        return jsonify({"code": 400, "message": "缺少name或code参数"}), 400

    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.create_tenant(
            name=data["name"],
            code=data["code"],
            tier=data.get("tier", "free"),
            contact_name=data.get("contact_name"),
            contact_email=data.get("contact_email"),
            contact_phone=data.get("contact_phone"),
        )

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "创建失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants", methods=["GET"])
@admin_required
def list_tenants():
    """获取租户列表"""
    status = request.args.get("status")
    tier = request.args.get("tier")
    page, page_size = _validate_pagination()

    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.list_tenants(
            status=status, tier=tier, page=page, page_size=page_size,
        )
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>", methods=["GET"])
@login_required
def get_tenant(tenant_id):
    """获取租户详情"""
    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.get_tenant(tenant_id)
        if result:
            return jsonify({"code": 200, "data": result})
        return jsonify({"code": 404, "message": "租户不存在"}), 404
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>", methods=["PUT"])
@admin_required
def update_tenant(tenant_id):
    """更新租户信息"""
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求体为空"}), 400

    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.update_tenant(tenant_id, **data)

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "更新失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>/suspend", methods=["POST"])
@admin_required
def suspend_tenant(tenant_id):
    """暂停租户"""
    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.suspend_tenant(tenant_id)

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "暂停失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>/resume", methods=["POST"])
@admin_required
def resume_tenant(tenant_id):
    """恢复租户"""
    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.resume_tenant(tenant_id)

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "恢复失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>/quotas", methods=["GET"])
@login_required
def get_tenant_quotas(tenant_id):
    """获取租户配额"""
    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.get_tenant_quotas(tenant_id)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>/billing", methods=["POST"])
@admin_required
def generate_billing(tenant_id):
    """生成租户账单"""
    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.generate_billing(tenant_id)

        if result["status"] == "success":
            return jsonify({"code": 200, "data": result})
        else:
            return jsonify({"code": 400, "message": result.get("error", "生成账单失败")}), 400
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tenants/<tenant_id>/billing-history", methods=["GET"])
@login_required
def get_billing_history(tenant_id):
    """获取租户账单历史"""
    page, page_size = _validate_pagination()

    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.get_billing_history(tenant_id, page=page, page_size=page_size)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/tiers", methods=["GET"])
@login_required
def get_tier_info():
    """获取租户层级定价信息"""
    try:
        from app.core.tenant_manager import TenantManager
        manager = TenantManager()
        result = manager.get_tier_info()
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


# ==================== 行业模块SDK ====================

@platform_bp.route("/sdk/modules", methods=["GET"])
@login_required
def list_sdk_modules():
    """获取已注册的行业模块列表"""
    try:
        from app.core.sdk_module_loader import get_module_registry
        registry = get_module_registry()
        modules = registry.get_all_module_info()
        return jsonify({"code": 200, "data": modules, "total": len(modules)})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/sdk/modules/<name>", methods=["GET"])
@login_required
def get_sdk_module(name):
    """获取行业模块详情"""
    try:
        from app.core.sdk_module_loader import get_module_registry
        registry = get_module_registry()
        info = registry.get_module_info(name)
        if info:
            return jsonify({"code": 200, "data": info})
        return jsonify({"code": 404, "message": f"模块不存在: {name}"}), 404
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/sdk/modules/<name>/process", methods=["POST"])
@login_required
def process_with_sdk_module(name):
    """
    使用行业模块处理文档

    请求体：
    {
        "text": "文档文本",
        "options": {}
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    try:
        from app.core.sdk_module_loader import get_module_registry
        registry = get_module_registry()
        result = registry.process_with_module(name, data["text"], data.get("options"))
        if result:
            return jsonify({"code": 200, "data": result})
        return jsonify({"code": 404, "message": f"模块不存在: {name}"}), 404
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/sdk/modules/health", methods=["GET"])
@login_required
def health_check_modules():
    """对所有行业模块进行健康检查"""
    try:
        from app.core.sdk_module_loader import get_module_registry
        registry = get_module_registry()
        results = registry.health_check_all()
        return jsonify({"code": 200, "data": results})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


# ==================== 外部API端点（API Key认证） ====================

@platform_bp.route("/v1/qa", methods=["POST"])
@api_key_required
def external_qa():
    """
    外部智能问答API

    通过API Key认证后可调用，用于第三方集成。
    请求头：Authorization: Bearer <api_key>
    请求体：
    {
        "query": "问题内容",
        "knowledge_base_ids": ["kb_id1", "kb_id2"],
        "options": {}
    }
    """
    data = request.get_json()
    if not data or "query" not in data:
        return jsonify({"code": 400, "message": "缺少query参数"}), 400

    key_info = g.api_key_info
    tenant_id = key_info["tenant_id"]

    try:
        from app.core.api_platform import APIPlatformManager
        manager = APIPlatformManager()

        # 消耗配额
        manager.consume_quota(tenant_id, "api_calls", 1)

        # 记录访问日志
        manager.record_access_log(
            tenant_id=tenant_id,
            api_key_id=key_info.get("key_id"),
            endpoint="/api/platform/v1/qa",
            method="POST",
            status_code=200,
        )

        # 调用问答引擎
        from app.core.qa_engine import QAEngine
        engine = QAEngine()
        result = engine.ask(
            query=data["query"],
            knowledge_base_ids=data.get("knowledge_base_ids"),
            options=data.get("options"),
        )

        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500


@platform_bp.route("/v1/documents", methods=["POST"])
@api_key_required
def external_upload_document():
    """
    外部文档上传API

    通过API Key认证后可调用，用于第三方集成。
    请求头：Authorization: Bearer <api_key>
    Content-Type: multipart/form-data
    """
    key_info = g.api_key_info
    tenant_id = key_info["tenant_id"]

    try:
        from app.core.api_platform import APIPlatformManager
        manager = APIPlatformManager()

        # 消耗配额
        manager.consume_quota(tenant_id, "documents", 1)

        # 记录访问日志
        manager.record_access_log(
            tenant_id=tenant_id,
            api_key_id=key_info.get("key_id"),
            endpoint="/api/platform/v1/documents",
            method="POST",
            status_code=200,
        )

        # 调用文档上传
        from app.services.document_service import DocumentService
        doc_service = DocumentService()
        result = doc_service.upload_document(request)

        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": _sanitize_error(e)}), 500
