"""
合规与安全模块API

提供PII识别、数据脱敏、合规审计、权限管理、安全审计报告等接口。

接口列表：
1. POST /api/compliance/pii/detect - PII识别
2. POST /api/compliance/pii/mask - 数据脱敏
3. POST /api/compliance/audit - 文档合规审计
4. GET /api/compliance/rules - 获取合规规则列表
5. GET /api/compliance/rules/categories - 获取合规规则类别
6. GET /api/compliance/rules/count - 获取合规规则统计
7. POST /api/compliance/permission/grant - 授予文档权限
8. POST /api/compliance/permission/revoke - 撤销文档权限
9. GET /api/compliance/permission/check - 检查文档权限
10. GET /api/compliance/permission/document/<id> - 获取文档权限列表
11. GET /api/compliance/permission/logs - 获取权限变更日志
12. POST /api/compliance/security-report/djcp2 - 生成等保2.0审计报告
13. GET /api/compliance/security-report/djcp2/categories - 获取等保2.0检查类别
14. GET /api/compliance/security-report/djcp2/items - 获取等保2.0检查项
15. GET /api/compliance/pii/types - 获取PII类型定义
16. GET /api/compliance/mask/strategies - 获取脱敏策略配置
17. GET /api/compliance/mask/scenarios - 获取脱敏场景列表
"""

from flask import Blueprint, jsonify, request

from app.core.compliance_auditor import ComplianceAuditor
from app.core.compliance_rules import ComplianceRuleManager
from app.core.data_masker import DataMasker
from app.core.pii_detector import PIIDetector
from app.core.security_audit_report import SecurityAuditReportGenerator
from app.security.auth import login_required
from app.services.document_permission_service import DocumentPermissionService
from app.utils.logger import logger

compliance_bp = Blueprint("compliance", __name__, url_prefix="/api/compliance")


@compliance_bp.route("/pii/detect", methods=["POST"])
@login_required
def detect_pii():
    """
    PII识别

    请求体：
    {
        "text": "待识别文本",
        "pii_types": ["id_card", "phone"]  // 可选，为空时识别所有类型
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    pii_types = data.get("pii_types")

    detector = PIIDetector()
    result = detector.detect(text, pii_types)

    return jsonify({"code": 200, "data": result})


@compliance_bp.route("/pii/types", methods=["GET"])
@login_required
def get_pii_types():
    """获取PII类型定义"""
    detector = PIIDetector()
    return jsonify({"code": 200, "data": detector.get_pii_types()})


@compliance_bp.route("/pii/mask", methods=["POST"])
@login_required
def mask_pii():
    """
    数据脱敏

    请求体：
    {
        "text": "待脱敏文本",
        "scenario": "display",  // display/storage/analysis/strict
        "custom_strategies": {},  // 可选，自定义脱敏策略
        "pii_types": []  // 可选，指定脱敏的PII类型
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    scenario = data.get("scenario", "display")
    custom_strategies = data.get("custom_strategies")
    pii_types = data.get("pii_types")

    masker = DataMasker()
    result = masker.mask_text(text, scenario, custom_strategies, pii_types)

    return jsonify({"code": 200, "data": result})


@compliance_bp.route("/mask/strategies", methods=["GET"])
@login_required
def get_mask_strategies():
    """获取脱敏策略配置"""
    masker = DataMasker()
    return jsonify({"code": 200, "data": masker.get_strategies()})


@compliance_bp.route("/mask/scenarios", methods=["GET"])
@login_required
def get_mask_scenarios():
    """获取脱敏场景列表"""
    masker = DataMasker()
    return jsonify({"code": 200, "data": masker.get_scenarios()})


@compliance_bp.route("/audit", methods=["POST"])
@login_required
def audit_document():
    """
    文档合规审计

    请求体：
    {
        "text": "文档文本内容",
        "industry": "finance",  // finance/legal/general
        "document_type": "contract",  // 可选，contract/financial_report/employment
        "custom_rule_ids": []  // 可选，自定义检查规则ID列表
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    industry = data.get("industry", "general")
    document_type = data.get("document_type")
    custom_rule_ids = data.get("custom_rule_ids")

    auditor = ComplianceAuditor()
    result = auditor.audit_document(text, industry, document_type, custom_rule_ids)

    return jsonify({"code": 200, "data": result})


@compliance_bp.route("/rules", methods=["GET"])
@login_required
def get_compliance_rules():
    """
    获取合规规则列表

    查询参数：
    - industry: 按行业筛选(finance/legal/general)
    - category: 按类别筛选
    - severity: 按严重程度筛选(high/medium/low)
    - keyword: 搜索关键词
    """
    industry = request.args.get("industry")
    category = request.args.get("category")
    severity = request.args.get("severity")
    keyword = request.args.get("keyword")

    manager = ComplianceRuleManager()

    if keyword:
        rules = manager.search_rules(keyword)
    elif industry:
        rules = manager.get_rules_by_industry(industry)
    elif category:
        rules = manager.get_rules_by_category(category)
    elif severity:
        rules = manager.get_rules_by_severity(severity)
    else:
        rules = manager.get_all_rules()

    return jsonify({"code": 200, "data": {"rules": rules, "total": len(rules)}})


@compliance_bp.route("/rules/categories", methods=["GET"])
@login_required
def get_rule_categories():
    """获取合规规则类别"""
    manager = ComplianceRuleManager()
    categories = manager.get_categories()
    return jsonify({"code": 200, "data": categories})


@compliance_bp.route("/rules/count", methods=["GET"])
@login_required
def get_rule_count():
    """获取合规规则统计"""
    manager = ComplianceRuleManager()
    count = manager.get_rule_count()
    return jsonify({"code": 200, "data": count})


@compliance_bp.route("/permission/grant", methods=["POST"])
@login_required
def grant_permission():
    """
    授予文档权限

    请求体：
    {
        "document_id": "文档ID",
        "user_id": "被授权用户ID",
        "permission": "read",  // deny/read/comment/edit/admin
        "scope": "document",  // document/content
        "content_selector": "section-1",  // scope=content时必填
        "expires_at": "2026-12-31T23:59:59Z",  // 可选，过期时间
        "duration_hours": 24,  // 可选，临时授权时长(小时)
        "reason": "授权原因"
    }
    """
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求体不能为空"}), 400

    document_id = data.get("document_id")
    user_id = data.get("user_id")
    permission = data.get("permission")
    if not all([document_id, user_id, permission]):
        return jsonify({"code": 400, "message": "缺少必要参数"}), 400

    from flask import g
    granted_by = g.current_user.id if hasattr(g, "current_user") else "system"
    scope = data.get("scope", "document")
    content_selector = data.get("content_selector")
    expires_at = data.get("expires_at")
    duration_hours = data.get("duration_hours")
    reason = data.get("reason")
    ip_address = request.remote_addr

    if duration_hours:
        result = DocumentPermissionService.grant_temporary_permission(
            document_id=document_id,
            user_id=user_id,
            permission=permission,
            granted_by=granted_by,
            duration_hours=int(duration_hours),
            scope=scope,
            content_selector=content_selector,
            reason=reason,
            ip_address=ip_address,
        )
    else:
        from datetime import datetime, timezone
        expires_dt = None
        if expires_at:
            try:
                expires_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                pass

        result = DocumentPermissionService.grant_permission(
            document_id=document_id,
            user_id=user_id,
            permission=permission,
            granted_by=granted_by,
            scope=scope,
            content_selector=content_selector,
            expires_at=expires_dt,
            reason=reason,
            ip_address=ip_address,
        )

    if result is None:
        return jsonify({"code": 400, "message": "权限授予失败，请检查参数"}), 400

    return jsonify({"code": 200, "data": result})


@compliance_bp.route("/permission/revoke", methods=["POST"])
@login_required
def revoke_permission():
    """
    撤销文档权限

    请求体：
    {
        "document_id": "文档ID",
        "user_id": "用户ID",
        "scope": "document",
        "content_selector": null,
        "reason": "撤销原因"
    }
    """
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求体不能为空"}), 400

    document_id = data.get("document_id")
    user_id = data.get("user_id")
    if not all([document_id, user_id]):
        return jsonify({"code": 400, "message": "缺少必要参数"}), 400

    from flask import g
    revoked_by = g.current_user.id if hasattr(g, "current_user") else "system"
    scope = data.get("scope", "document")
    content_selector = data.get("content_selector")
    reason = data.get("reason")
    ip_address = request.remote_addr

    success = DocumentPermissionService.revoke_permission(
        document_id=document_id,
        user_id=user_id,
        revoked_by=revoked_by,
        scope=scope,
        content_selector=content_selector,
        reason=reason,
        ip_address=ip_address,
    )

    if not success:
        return jsonify({"code": 404, "message": "未找到对应的权限记录"}), 404

    return jsonify({"code": 200, "data": {"success": True}})


@compliance_bp.route("/permission/check", methods=["GET"])
@login_required
def check_permission():
    """
    检查文档权限

    查询参数：
    - document_id: 文档ID
    - user_id: 用户ID
    - permission: 所需权限级别(read/edit/admin)
    - content_selector: 内容选择器(可选)
    """
    document_id = request.args.get("document_id")
    user_id = request.args.get("user_id")
    required_permission = request.args.get("permission", "read")
    content_selector = request.args.get("content_selector")

    if not all([document_id, user_id]):
        return jsonify({"code": 400, "message": "缺少必要参数"}), 400

    has_permission = DocumentPermissionService.check_permission(
        document_id=document_id,
        user_id=user_id,
        required_permission=required_permission,
        content_selector=content_selector,
    )

    return jsonify({"code": 200, "data": {"has_permission": has_permission}})


@compliance_bp.route("/permission/document/<document_id>", methods=["GET"])
@login_required
def get_document_permissions(document_id):
    """获取文档权限列表"""
    scope = request.args.get("scope")
    permissions = DocumentPermissionService.list_document_permissions(document_id, scope)
    return jsonify({"code": 200, "data": {"permissions": permissions, "total": len(permissions)}})


@compliance_bp.route("/permission/logs", methods=["GET"])
@login_required
def get_permission_logs():
    """
    获取权限变更日志

    查询参数：
    - document_id: 文档ID(可选)
    - user_id: 用户ID(可选)
    - change_type: 变更类型(grant/revoke/modify/expire)(可选)
    - page: 页码
    - per_page: 每页数量
    """
    document_id = request.args.get("document_id")
    user_id = request.args.get("user_id")
    change_type = request.args.get("change_type")
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 20))

    result = DocumentPermissionService.get_permission_change_logs(
        document_id=document_id,
        user_id=user_id,
        change_type=change_type,
        page=page,
        per_page=per_page,
    )

    return jsonify({"code": 200, "data": result})


@compliance_bp.route("/security-report/djcp2", methods=["POST"])
@login_required
def generate_djcp2_report():
    """
    生成等保2.0合规审计报告

    请求体：
    {
        "organization_name": "组织名称",
        "system_name": "系统名称",
        "protection_level": 2,  // 2或3
        "assessor": "评估人员",
        "compliance_data": {}  // 可选，各检查项的合规状态
    }
    """
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求体不能为空"}), 400

    organization_name = data.get("organization_name", "")
    system_name = data.get("system_name", "")
    protection_level = data.get("protection_level", 2)
    assessor = data.get("assessor")
    compliance_data = data.get("compliance_data")

    if not organization_name or not system_name:
        return jsonify({"code": 400, "message": "组织名称和系统名称不能为空"}), 400

    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name=organization_name,
        system_name=system_name,
        protection_level=int(protection_level),
        assessor=assessor,
        compliance_data=compliance_data,
    )

    return jsonify({"code": 200, "data": report})


@compliance_bp.route("/security-report/djcp2/categories", methods=["GET"])
@login_required
def get_djcp2_categories():
    """获取等保2.0检查类别"""
    generator = SecurityAuditReportGenerator()
    categories = generator.get_djcp2_categories()
    return jsonify({"code": 200, "data": categories})


@compliance_bp.route("/security-report/djcp2/items", methods=["GET"])
@login_required
def get_djcp2_items():
    """
    获取等保2.0检查项

    查询参数：
    - category: 检查类别(可选)
    """
    category = request.args.get("category")
    generator = SecurityAuditReportGenerator()
    items = generator.get_djcp2_items(category)
    return jsonify({"code": 200, "data": {"items": items, "total": len(items)}})
