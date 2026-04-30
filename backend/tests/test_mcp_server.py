"""MCP Server模块单元测试

覆盖范围：
- API Key认证（单Key/多Key/开发模式/权限检查/生产环境强制）
- 工具注册框架（装饰器/废弃标记/清单生成/过滤注册）
- 平台JWT认证（公钥验证/角色映射/降级验证）
- 健康检查端点（结构验证）
- 兼容性检查端点（结构验证）
- 启动模式（函数存在性验证）
- MCP配置项（默认值/属性存在性）
"""

import json
import os
import pytest
from unittest.mock import patch, MagicMock


class TestMCPAuth:
    """MCP Server API Key认证测试"""

    def test_validate_mcp_api_key_single_key(self):
        """单Key模式：配置MCP_API_KEY后验证通过"""
        import app.mcp_server.auth as auth_module

        with patch.dict(os.environ, {"MCP_API_KEY": "test-key-123", "MCP_API_KEYS": ""}):
            auth_module.MCP_API_KEYS = {}
            auth_module._load_api_keys()
            result = auth_module.validate_mcp_api_key("test-key-123")
            assert result is not None
            assert result["name"] == "default"
            assert "*" in result["permissions"]

    def test_validate_mcp_api_key_invalid(self):
        """无效Key：已配置Key时，错误Key验证失败返回None"""
        import app.mcp_server.auth as auth_module

        with patch.dict(os.environ, {"MCP_API_KEY": "test-key-123", "MCP_API_KEYS": ""}):
            auth_module.MCP_API_KEYS = {}
            auth_module._load_api_keys()
            result = auth_module.validate_mcp_api_key("wrong-key")
            assert result is None

    def test_validate_mcp_api_key_multi_keys(self):
        """多Key模式：配置MCP_API_KEYS JSON后分别验证各Key"""
        import app.mcp_server.auth as auth_module

        keys_json = json.dumps({
            "key-alpha": {
                "name": "agent-alpha",
                "permissions": ["*"],
                "rate_limit": "100/minute",
            },
            "key-beta": {
                "name": "agent-beta",
                "permissions": ["knowledge_search"],
                "rate_limit": "50/minute",
            },
        })
        with patch.dict(os.environ, {"MCP_API_KEYS": keys_json, "MCP_API_KEY": ""}):
            auth_module.MCP_API_KEYS = {}
            auth_module._load_api_keys()
            result_alpha = auth_module.validate_mcp_api_key("key-alpha")
            assert result_alpha is not None
            assert result_alpha["name"] == "agent-alpha"

            result_beta = auth_module.validate_mcp_api_key("key-beta")
            assert result_beta is not None
            assert result_beta["name"] == "agent-beta"
            assert "knowledge_search" in result_beta["permissions"]

    def test_validate_mcp_api_key_dev_mode(self):
        """开发模式：未配置任何Key时跳过认证，返回dev权限"""
        import app.mcp_server.auth as auth_module

        with patch.dict(os.environ, {"MCP_API_KEY": "", "MCP_API_KEYS": ""}):
            auth_module.MCP_API_KEYS = {}
            auth_module._load_api_keys()
            result = auth_module.validate_mcp_api_key("")
            assert result is not None
            assert result["name"] == "dev"

    def test_check_tool_permission_wildcard(self):
        """通配符权限：permissions含*时所有工具均有权限"""
        from app.mcp_server.auth import check_tool_permission

        key_info = {"name": "admin", "permissions": ["*"], "rate_limit": "100/minute"}
        assert check_tool_permission(key_info, "knowledge_search") is True
        assert check_tool_permission(key_info, "any_tool") is True

    def test_check_tool_permission_specific(self):
        """指定权限：permissions不含*时仅允许列表中的工具"""
        from app.mcp_server.auth import check_tool_permission

        key_info = {
            "name": "limited",
            "permissions": ["knowledge_search", "document_parse"],
            "rate_limit": "50/minute",
        }
        assert check_tool_permission(key_info, "knowledge_search") is True
        assert check_tool_permission(key_info, "document_parse") is True
        assert check_tool_permission(key_info, "web_search") is False

    def test_enforce_production_auth_no_key(self):
        """生产环境未配置Key：enforce_production_auth抛出RuntimeError"""
        import app.mcp_server.auth as auth_module

        with patch.dict(os.environ, {"FLASK_ENV": "production", "MCP_API_KEY": "", "MCP_API_KEYS": ""}):
            auth_module.MCP_API_KEYS = {}
            with pytest.raises(RuntimeError, match="MCP_API_KEY"):
                auth_module.enforce_production_auth()

    def test_enforce_production_auth_with_key(self):
        """生产环境已配置Key：enforce_production_auth正常通过"""
        import app.mcp_server.auth as auth_module

        with patch.dict(os.environ, {"FLASK_ENV": "production", "MCP_API_KEY": "prod-key", "MCP_API_KEYS": ""}):
            auth_module.MCP_API_KEYS = {}
            auth_module._load_api_keys()
            auth_module.enforce_production_auth()


class TestMCPToolRegistry:
    """MCP工具声明式注册框架测试"""

    def test_mcp_tool_decorator(self):
        """装饰器注册：@mcp_tool将函数注册到MCP_TOOL_REGISTRY"""
        from app.mcp_server.tools import MCP_TOOL_REGISTRY, mcp_tool

        @mcp_tool(name="test_tool_registry", description="测试工具", version="1.0.0")
        def sample_func():
            return "ok"

        assert "test_tool_registry" in MCP_TOOL_REGISTRY
        assert MCP_TOOL_REGISTRY["test_tool_registry"]["description"] == "测试工具"
        assert MCP_TOOL_REGISTRY["test_tool_registry"]["version"] == "1.0.0"
        assert MCP_TOOL_REGISTRY["test_tool_registry"]["func"] is sample_func

    def test_mcp_tool_deprecated(self):
        """废弃标记：deprecated=True时元数据正确记录"""
        from app.mcp_server.tools import MCP_TOOL_REGISTRY, mcp_tool

        @mcp_tool(
            name="old_tool_registry",
            description="旧工具",
            deprecated=True,
            successor="new_tool",
        )
        def old_func():
            return "old"

        assert MCP_TOOL_REGISTRY["old_tool_registry"]["deprecated"] is True
        assert MCP_TOOL_REGISTRY["old_tool_registry"]["successor"] == "new_tool"

    def test_get_tool_manifest(self):
        """工具清单：get_tool_manifest返回正确的元数据列表"""
        from app.mcp_server.tools import get_tool_manifest, MCP_TOOL_REGISTRY

        manifest = get_tool_manifest()
        assert isinstance(manifest, list)
        for item in manifest:
            assert "name" in item
            assert "version" in item
            assert "description" in item
            assert "deprecated" in item

    def test_register_all_tools(self):
        """工具注册：register_all_tools将所有注册表工具添加到FastMCP"""
        from app.mcp_server.tools import register_all_tools, MCP_TOOL_REGISTRY

        mock_mcp = MagicMock()
        mock_app = MagicMock()

        register_all_tools(mock_mcp, mock_app)

        assert mock_mcp.add_tool.call_count == len(MCP_TOOL_REGISTRY)

    def test_register_all_tools_with_filter(self):
        """工具过滤：MCP_ENABLED_TOOLS配置仅注册指定工具"""
        import app.mcp_server.tools as tools_module
        from app.mcp_server.tools import register_all_tools

        original_registry = tools_module.MCP_TOOL_REGISTRY.copy()

        try:
            tools_module.MCP_TOOL_REGISTRY = {
                "knowledge_search": {
                    "func": MagicMock(),
                    "description": "检索",
                    "version": "1.0.0",
                    "deprecated": False,
                    "successor": None,
                },
                "document_parse": {
                    "func": MagicMock(),
                    "description": "解析",
                    "version": "1.0.0",
                    "deprecated": False,
                    "successor": None,
                },
                "web_search": {
                    "func": MagicMock(),
                    "description": "搜索",
                    "version": "1.0.0",
                    "deprecated": False,
                    "successor": None,
                },
            }

            mock_mcp = MagicMock()
            mock_app = MagicMock()

            with patch.dict(os.environ, {"MCP_ENABLED_TOOLS": "knowledge_search,document_parse"}):
                register_all_tools(mock_mcp, mock_app)

            assert mock_mcp.add_tool.call_count == 2
        finally:
            tools_module.MCP_TOOL_REGISTRY = original_registry


class TestPlatformJWT:
    """平台RSA-JWT认证测试"""

    def test_verify_platform_jwt_no_public_key(self):
        """未配置公钥：_verify_platform_jwt返回None"""
        with patch.dict(os.environ, {"PLATFORM_JWT_PUBLIC_KEY": ""}):
            from app.security.auth import JWTManager

            result = JWTManager._verify_platform_jwt("some-token")
            assert result is None

    def test_verify_platform_jwt_invalid_token(self):
        """无效Token：公钥配置但Token无效时返回None"""
        with patch.dict(
            os.environ,
            {"PLATFORM_JWT_PUBLIC_KEY": "invalid-key", "PLATFORM_JWT_ISSUER": "test"},
        ):
            from app.security.auth import JWTManager

            result = JWTManager._verify_platform_jwt("invalid-token")
            assert result is None

    def test_platform_role_mapping(self):
        """角色映射：平台角色正确映射为本地角色"""
        from app.security.auth import PLATFORM_ROLE_MAPPING

        assert PLATFORM_ROLE_MAPPING["platform_admin"] == "super_admin"
        assert PLATFORM_ROLE_MAPPING["platform_user"] == "user"
        assert PLATFORM_ROLE_MAPPING["platform_viewer"] == "viewer"

    def test_verify_token_fallback_to_platform(self):
        """降级验证：本地验证失败后尝试平台Token验证"""
        from app.security.auth import JWTManager

        with patch.object(JWTManager, "_verify_local_jwt", return_value=None):
            with patch.object(
                JWTManager, "_verify_platform_jwt", return_value={"user_id": "platform_123"}
            ):
                result = JWTManager.verify_token("some-token")
                assert result is not None
                assert result["user_id"] == "platform_123"


class TestHealthCheck:
    """增强型健康检查测试"""

    def test_health_check_endpoint(self, app, db):
        """健康检查端点：返回正确的数据结构"""
        client = app.test_client()
        response = client.get("/api/v1/monitoring/health")
        data = response.get_json()

        assert response.status_code == 200
        assert data["code"] == 200
        assert "status" in data["data"]
        assert "checks" in data["data"]
        assert "service" in data["data"]
        assert "version" in data["data"]
        assert data["data"]["service"] == "intelligent-document-assistant"

    def test_compatibility_endpoint(self, app, db):
        """兼容性检查端点：返回正确的数据结构"""
        client = app.test_client()
        response = client.get("/api/v1/monitoring/compatibility")
        data = response.get_json()

        assert response.status_code == 200
        assert data["code"] == 200
        assert "api_versions" in data["data"]
        assert "auth_methods" in data["data"]
        assert "mcp_tools" in data["data"]
        assert "RS256-local" in data["data"]["auth_methods"]
        assert "RS256-platform" in data["data"]["auth_methods"]


class TestRunModes:
    """启动模式测试"""

    def test_run_api_mode(self):
        """API模式：run_api函数可调用"""
        from run import run_api

        assert callable(run_api)

    def test_run_mcp_mode(self):
        """MCP模式：run_mcp函数可调用"""
        from run import run_mcp

        assert callable(run_mcp)

    def test_run_all_mode(self):
        """ALL模式：run_all函数可调用"""
        from run import run_all

        assert callable(run_all)


class TestConfigMCPSettings:
    """MCP配置项测试"""

    def test_mcp_config_defaults(self):
        """MCP配置默认值：端口/并发/超时使用正确默认值"""
        from app.config import Config

        assert Config.MCP_PORT == int(os.environ.get("MCP_PORT", 9010))
        assert Config.MCP_MAX_CONCURRENT_CALLS == int(
            os.environ.get("MCP_MAX_CONCURRENT_CALLS", 50)
        )
        assert Config.MCP_CALL_TIMEOUT == int(os.environ.get("MCP_CALL_TIMEOUT", 30))

    def test_platform_jwt_config(self):
        """平台JWT配置：公钥/签发者/受众属性存在且受众默认值正确"""
        from app.config import Config

        assert hasattr(Config, "PLATFORM_JWT_PUBLIC_KEY")
        assert hasattr(Config, "PLATFORM_JWT_ISSUER")
        assert hasattr(Config, "PLATFORM_JWT_AUDIENCE")
        assert Config.PLATFORM_JWT_AUDIENCE == os.environ.get(
            "PLATFORM_JWT_AUDIENCE", "ida-service"
        )
