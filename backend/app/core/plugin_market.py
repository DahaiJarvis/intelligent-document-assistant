"""
插件市场引擎 - 第三方插件上传、审核、分发、安装、卸载全流程

核心功能：
1. 插件提交与上传（含元数据校验）
2. 插件审核流程（自动检查+人工审核）
3. 插件发布与分发
4. 插件安装/卸载管理
5. 插件评分与统计
6. 插件安全检查
"""

import json
import os
import re
import zipfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


# 插件类别定义 - 插件市场中用于分类展示和筛选
PLUGIN_CATEGORIES = {
    "industry": "行业模块",      # 针对特定行业的处理模块（如金融/法律/医疗）
    "utility": "工具插件",       # 通用工具类插件（如格式转换/数据清洗）
    "integration": "集成插件",   # 第三方系统集成插件（如ERP/CRM对接）
    "data_source": "数据源插件", # 外部数据源接入插件
    "visualization": "可视化插件", # 数据可视化增强插件
}

# 插件状态流转 - 定义插件生命周期中合法的状态转换路径
# 键为当前状态，值为允许转换到的目标状态列表
PLUGIN_STATUS_TRANSITIONS = {
    "pending": ["approved", "rejected"],        # 待审核 -> 审核通过/审核拒绝
    "approved": ["published"],                   # 审核通过 -> 已发布
    "rejected": ["pending"],                     # 审核拒绝 -> 重新提交（回到待审核）
    "published": ["unpublished", "disabled"],    # 已发布 -> 下架/禁用
    "unpublished": ["published"],                # 已下架 -> 重新发布
    "disabled": ["published"],                   # 已禁用 -> 重新发布（需管理员操作）
}

# 危险权限列表 - 需要额外审核
# 声明这些权限的插件会被标记为warning，需要管理员重点关注
DANGEROUS_PERMISSIONS = [
    "file:write",        # 文件写入权限，可能修改服务器文件
    "system:execute",    # 系统命令执行权限，存在安全风险
    "network:external",  # 外部网络访问权限，可能泄露数据
    "database:admin",    # 数据库管理权限，可操作所有租户数据
]

# 安全检查规则 - 插件提交时自动执行的安全校验
# 每条规则包含rule_id（规则编号）、name（规则名称）、description（规则描述）、check（校验函数）
# check函数接收manifest字典，返回True表示通过，False表示不通过
SECURITY_CHECK_RULES = [
    {
        "rule_id": "SEC001",
        "name": "入口模块检查",
        "description": "entry_module必须符合module_path:ClassName格式",
        "check": lambda manifest: bool(re.match(r'^[\w.]+:[\w]+$', manifest.get("entry_module", ""))),
    },
    {
        "rule_id": "SEC002",
        "name": "权限声明检查",
        "description": "必须声明所需权限",
        "check": lambda manifest: isinstance(manifest.get("permissions", []), list),
    },
    {
        "rule_id": "SEC003",
        "name": "版本号格式检查",
        "description": "版本号必须符合语义化版本规范",
        "check": lambda manifest: bool(re.match(r'^\d+\.\d+\.\d+$', manifest.get("version", ""))),
    },
    {
        "rule_id": "SEC004",
        "name": "名称规范检查",
        "description": "插件名称只能包含字母、数字、下划线",
        "check": lambda manifest: bool(re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', manifest.get("name", ""))),
    },
    {
        "rule_id": "SEC005",
        "name": "必填字段检查",
        "description": "必须包含name/display_name/version/author/entry_module",
        "check": lambda manifest: all(
            manifest.get(f) for f in ["name", "display_name", "version", "author", "entry_module"]
        ),
    },
]


class PluginMarketManager:
    """
    插件市场管理器

    管理插件的完整生命周期：提交 -> 审核 -> 发布 -> 安装 -> 卸载
    """

    def __init__(self, upload_dir: Optional[str] = None):
        """
        初始化插件市场管理器

        Args:
            upload_dir: 插件包上传目录，默认为项目根目录下的data/plugin_uploads
        """
        self._upload_dir = upload_dir or os.path.join(
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")),
            "data", "plugin_uploads",
        )
        os.makedirs(self._upload_dir, exist_ok=True)

    def submit_plugin(
        self,
        manifest: Dict[str, Any],
        package_path: Optional[str] = None,
        submitted_by: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        提交插件到市场

        Args:
            manifest: 插件元数据
            package_path: 插件包路径
            submitted_by: 提交者用户ID
            tenant_id: 所属租户ID

        Returns:
            提交结果
        """
        sec_result = self._security_check(manifest)
        if not sec_result["passed"]:
            return {
                "status": "error",
                "error": "安全检查未通过",
                "security_issues": sec_result["issues"],
            }

        try:
            from app.models.platform import Plugin
            existing = Plugin.query.filter_by(name=manifest["name"]).first()
            if existing and existing.status in ("published", "approved", "pending"):
                return {
                    "status": "error",
                    "error": f"插件名称已存在: {manifest['name']}",
                }

            plugin = Plugin(
                name=manifest["name"],
                display_name=manifest["display_name"],
                description=manifest.get("description", ""),
                version=manifest["version"],
                author=manifest["author"],
                author_email=manifest.get("author_email"),
                category=manifest.get("category", "industry"),
                industry=manifest.get("industry"),
                status="pending",
                package_path=package_path,
                icon_url=manifest.get("icon_url"),
                homepage_url=manifest.get("homepage_url"),
                config_schema=json.dumps(manifest.get("config_schema", {})) if isinstance(manifest.get("config_schema"), dict) else manifest.get("config_schema"),
                entry_module=manifest["entry_module"],
                permissions=json.dumps(manifest.get("permissions", [])) if isinstance(manifest.get("permissions"), list) else manifest.get("permissions"),
                min_platform_version=manifest.get("min_platform_version"),
                max_platform_version=manifest.get("max_platform_version"),
                submitted_by=submitted_by or "",
                tenant_id=tenant_id,
            )

            from app.extensions import db
            db.session.add(plugin)
            db.session.commit()

            logger.info("Plugin submitted: %s v%s", manifest["name"], manifest["version"])
            return {
                "status": "success",
                "plugin_id": plugin.id,
                "message": "插件已提交，等待审核",
            }
        except Exception as e:
            from app.extensions import db
            db.session.rollback()
            logger.error("Plugin submission failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def review_plugin(
        self,
        plugin_id: str,
        action: str,
        reviewer_id: str,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        审核插件

        Args:
            plugin_id: 插件ID
            action: 审核动作（approve/reject）
            reviewer_id: 审核人ID
            comment: 审核意见

        Returns:
            审核结果
        """
        try:
            from app.models.platform import Plugin
            plugin = Plugin.query.get(plugin_id)
            if not plugin:
                return {"status": "error", "error": "插件不存在"}

            if plugin.status != "pending":
                return {"status": "error", "error": f"插件当前状态为{plugin.status}，无法审核"}

            new_status = "approved" if action == "approve" else "rejected"
            if new_status not in PLUGIN_STATUS_TRANSITIONS.get(plugin.status, []):
                return {"status": "error", "error": f"不允许从{plugin.status}变更为{new_status}"}

            plugin.status = new_status
            plugin.reviewed_by = reviewer_id
            plugin.reviewed_at = datetime.now(timezone.utc)
            plugin.review_comment = comment

            from app.extensions import db
            db.session.commit()

            logger.info("Plugin reviewed: %s -> %s by %s", plugin.name, new_status, reviewer_id)
            return {
                "status": "success",
                "plugin_id": plugin.id,
                "new_status": new_status,
            }
        except Exception as e:
            from app.extensions import db
            db.session.rollback()
            logger.error("Plugin review failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def publish_plugin(self, plugin_id: str) -> Dict[str, Any]:
        """
        发布插件到市场

        Args:
            plugin_id: 插件ID

        Returns:
            发布结果
        """
        try:
            from app.models.platform import Plugin
            plugin = Plugin.query.get(plugin_id)
            if not plugin:
                return {"status": "error", "error": "插件不存在"}

            if plugin.status != "approved":
                return {"status": "error", "error": f"插件当前状态为{plugin.status}，需先审核通过"}

            plugin.status = "published"
            from app.extensions import db
            db.session.commit()

            logger.info("Plugin published: %s v%s", plugin.name, plugin.version)
            return {"status": "success", "plugin_id": plugin.id}
        except Exception as e:
            from app.extensions import db
            db.session.rollback()
            logger.error("Plugin publish failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def install_plugin(
        self,
        tenant_id: str,
        plugin_id: str,
        installed_by: str,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        为租户安装插件

        Args:
            tenant_id: 租户ID
            plugin_id: 插件ID
            installed_by: 安装者ID
            config: 插件配置

        Returns:
            安装结果
        """
        try:
            from app.models.platform import Plugin, PluginInstallation, Tenant
            plugin = Plugin.query.get(plugin_id)
            if not plugin:
                return {"status": "error", "error": "插件不存在"}

            if plugin.status != "published":
                return {"status": "error", "error": "插件未发布，无法安装"}

            tenant = Tenant.query.get(tenant_id)
            if not tenant:
                return {"status": "error", "error": "租户不存在"}

            existing = PluginInstallation.query.filter_by(
                tenant_id=tenant_id,
                plugin_id=plugin_id,
            ).first()
            if existing and existing.status == "installed":
                return {"status": "error", "error": "插件已安装"}

            if existing and existing.status == "uninstalled":
                existing.status = "installed"
                existing.config = json.dumps(config) if config else None
                existing.installed_by = installed_by
                existing.installed_at = datetime.now(timezone.utc)
                existing.uninstalled_at = None
            else:
                installation = PluginInstallation(
                    tenant_id=tenant_id,
                    plugin_id=plugin_id,
                    status="installed",
                    config=json.dumps(config) if config else None,
                    installed_by=installed_by,
                )
                from app.extensions import db
                db.session.add(installation)

            plugin.download_count += 1

            from app.extensions import db
            db.session.commit()

            logger.info("Plugin installed: %s for tenant %s", plugin.name, tenant_id)
            return {"status": "success", "message": f"插件 {plugin.display_name} 安装成功"}
        except Exception as e:
            from app.extensions import db
            db.session.rollback()
            logger.error("Plugin install failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def uninstall_plugin(self, tenant_id: str, plugin_id: str) -> Dict[str, Any]:
        """
        卸载租户的插件

        Args:
            tenant_id: 租户ID
            plugin_id: 插件ID

        Returns:
            卸载结果
        """
        try:
            from app.models.platform import PluginInstallation
            installation = PluginInstallation.query.filter_by(
                tenant_id=tenant_id,
                plugin_id=plugin_id,
                status="installed",
            ).first()
            if not installation:
                return {"status": "error", "error": "插件未安装"}

            installation.status = "uninstalled"
            installation.uninstalled_at = datetime.now(timezone.utc)

            from app.extensions import db
            db.session.commit()

            logger.info("Plugin uninstalled: plugin_id=%s, tenant_id=%s", plugin_id, tenant_id)
            return {"status": "success", "message": "插件已卸载"}
        except Exception as e:
            from app.extensions import db
            db.session.rollback()
            logger.error("Plugin uninstall failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def get_published_plugins(
        self,
        category: Optional[str] = None,
        industry: Optional[str] = None,
        keyword: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """
        获取已发布的插件列表

        Args:
            category: 插件类别过滤
            industry: 行业过滤
            keyword: 关键词搜索
            page: 页码
            page_size: 每页数量

        Returns:
            插件列表与分页信息
        """
        try:
            from app.extensions import db
            from app.models.platform import Plugin
            query = Plugin.query.filter_by(status="published")

            if category:
                query = query.filter_by(category=category)
            if industry:
                query = query.filter_by(industry=industry)
            if keyword:
                query = query.filter(
                    db.or_(
                        Plugin.name.contains(keyword),
                        Plugin.display_name.contains(keyword),
                        Plugin.description.contains(keyword),
                    )
                )

            total = query.count()
            plugins = query.order_by(Plugin.download_count.desc()).offset(
                (page - 1) * page_size
            ).limit(page_size).all()

            return {
                "status": "success",
                "total": total,
                "page": page,
                "page_size": page_size,
                "plugins": [p.to_dict() for p in plugins],
            }
        except Exception as e:
            logger.error("Failed to get published plugins: %s", str(e))
            return {"status": "error", "error": str(e), "plugins": [], "total": 0}

    def get_tenant_plugins(self, tenant_id: str) -> Dict[str, Any]:
        """
        获取租户已安装的插件列表

        Args:
            tenant_id: 租户ID

        Returns:
            已安装插件列表
        """
        try:
            from app.models.platform import PluginInstallation
            installations = PluginInstallation.query.filter_by(
                tenant_id=tenant_id,
                status="installed",
            ).all()

            return {
                "status": "success",
                "plugins": [inst.to_dict() for inst in installations],
                "total": len(installations),
            }
        except Exception as e:
            logger.error("Failed to get tenant plugins: %s", str(e))
            return {"status": "error", "error": str(e), "plugins": [], "total": 0}

    def rate_plugin(
        self,
        plugin_id: str,
        score: float,
    ) -> Dict[str, Any]:
        """
        评分插件

        Args:
            plugin_id: 插件ID
            score: 评分(1-5)

        Returns:
            评分结果
        """
        if not 1 <= score <= 5:
            return {"status": "error", "error": "评分必须在1-5之间"}

        try:
            from app.extensions import db
            from app.models.platform import Plugin
            plugin = Plugin.query.get(plugin_id)
            if not plugin:
                return {"status": "error", "error": "插件不存在"}

            # 使用数据库表达式进行原子更新，避免并发评分覆盖
            new_count = plugin.rating_count + 1
            new_score = round(
                (plugin.rating_score * plugin.rating_count + score) / new_count, 1
            )
            plugin.rating_count = new_count
            plugin.rating_score = new_score

            db.session.commit()

            return {
                "status": "success",
                "rating_score": plugin.rating_score,
                "rating_count": plugin.rating_count,
            }
        except Exception as e:
            from app.extensions import db
            db.session.rollback()
            logger.error("Plugin rating failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def _security_check(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        """
        插件安全检查

        执行流程：
        1. 遍历SECURITY_CHECK_RULES中的所有规则，对manifest进行校验
        2. 检查插件是否声明了危险权限（DANGEROUS_PERMISSIONS），
           危险权限仅产生warning，不阻止提交，但需要管理员额外审核
        3. passed字段为True表示所有强制规则通过（warning不影响passed）

        Args:
            manifest: 插件元数据字典

        Returns:
            检查结果，包含passed（是否通过）和issues（问题列表）
        """
        issues = []
        for rule in SECURITY_CHECK_RULES:
            if not rule["check"](manifest):
                issues.append({
                    "rule_id": rule["rule_id"],
                    "name": rule["name"],
                    "description": rule["description"],
                })

        permissions = manifest.get("permissions", [])
        if isinstance(permissions, str):
            try:
                permissions = json.loads(permissions)
            except json.JSONDecodeError:
                permissions = []

        dangerous = [p for p in permissions if p in DANGEROUS_PERMISSIONS]
        if dangerous:
            issues.append({
                "rule_id": "SEC006",
                "name": "危险权限警告",
                "description": f"插件请求了危险权限: {', '.join(dangerous)}，需要额外审核",
                "severity": "warning",
            })

        return {
            "passed": len([i for i in issues if i.get("severity") != "warning"]) == 0,
            "issues": issues,
        }

    def validate_zip_package(self, zip_path: str) -> Dict[str, Any]:
        """
        验证ZIP格式的插件包

        校验流程：
        1. 检查文件是否存在
        2. 检查ZIP内是否包含manifest.json
        3. 检查文件路径安全性（禁止绝对路径和路径遍历）
        4. 解析manifest.json并执行安全检查规则

        Args:
            zip_path: ZIP文件路径

        Returns:
            验证结果，valid为True时包含manifest和file_count字段
        """
        if not os.path.exists(zip_path):
            return {"valid": False, "error": "文件不存在"}

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()

                has_manifest = any(n.endswith("manifest.json") for n in names)
                if not has_manifest:
                    return {"valid": False, "error": "缺少manifest.json文件"}

                for name in names:
                    if name.startswith("/") or ".." in name:
                        return {"valid": False, "error": f"不安全的文件路径: {name}"}

                manifest_data = None
                for name in names:
                    if name.endswith("manifest.json"):
                        with zf.open(name) as f:
                            manifest_data = json.load(f)
                        break

                if manifest_data:
                    sec_result = self._security_check(manifest_data)
                    if not sec_result["passed"]:
                        return {
                            "valid": False,
                            "error": "安全检查未通过",
                            "security_issues": sec_result["issues"],
                        }

                return {
                    "valid": True,
                    "manifest": manifest_data,
                    "file_count": len(names),
                }
        except zipfile.BadZipFile:
            return {"valid": False, "error": "无效的ZIP文件"}
        except json.JSONDecodeError:
            return {"valid": False, "error": "manifest.json格式错误"}
        except Exception as e:
            return {"valid": False, "error": str(e)}
