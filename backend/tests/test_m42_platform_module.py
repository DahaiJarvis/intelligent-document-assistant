"""
M4.2开放平台与生态集成测试

覆盖以下模块：
1. 行业模块SDK - 模块注册/发现/调用/健康检查
2. API开放平台 - 密钥管理/频率限制/文档生成/调用统计
3. 插件市场 - 提交/审核/发布/安装/卸载/评分
4. 多租户SaaS - 租户创建/配额/计费/暂停/恢复
"""

import sys
import os
import json
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

test_results = []
total_tests = 0
passed_tests = 0


def run_test(name, func):
    global total_tests, passed_tests
    total_tests += 1
    try:
        func()
        test_results.append(("PASS", name))
        passed_tests += 1
        print(f"  [PASS] {name}")
    except AssertionError as e:
        test_results.append(("FAIL", name, str(e)))
        print(f"  [FAIL] {name}: {e}")
    except Exception as e:
        test_results.append(("ERROR", name, str(e)))
        print(f"  [ERROR] {name}: {e}")


# ==================== 行业模块SDK测试 ====================

def test_module_context_creation():
    """测试模块上下文创建"""
    from app.core.sdk_module_loader import ModuleContext
    ctx = ModuleContext(
        tenant_id="test_tenant",
        config={"key": "value"},
        api_key_id="test_key",
    )
    assert ctx.tenant_id == "test_tenant"
    assert ctx.get_config("key") == "value"
    assert ctx.api_key_id == "test_key"


def test_module_context_config():
    """测试模块上下文配置操作"""
    from app.core.sdk_module_loader import ModuleContext
    ctx = ModuleContext(tenant_id="test")
    ctx.set_config("new_key", "new_value")
    assert ctx.get_config("new_key") == "new_value"
    assert ctx.get_config("nonexistent", "default") == "default"


def test_module_context_services():
    """测试模块上下文服务注册"""
    from app.core.sdk_module_loader import ModuleContext
    ctx = ModuleContext()
    ctx.register_service("test_svc", {"key": "val"})
    svc = ctx.get_service("test_svc")
    assert svc == {"key": "val"}
    assert ctx.get_service("nonexistent") is None


def test_module_registry_singleton():
    """测试模块注册器单例"""
    from app.core.sdk_module_loader import get_module_registry, ModuleRegistry
    registry1 = get_module_registry()
    registry2 = get_module_registry()
    assert registry1 is registry2, "模块注册器应为单例"


def test_module_registry_get_all():
    """测试获取所有已注册模块"""
    from app.core.sdk_module_loader import get_module_registry
    registry = get_module_registry()
    modules = registry.get_all_module_info()
    assert isinstance(modules, list), "模块列表应为list类型"


def test_module_registry_get_nonexistent():
    """测试获取不存在的模块"""
    from app.core.sdk_module_loader import get_module_registry
    registry = get_module_registry()
    info = registry.get_module_info("nonexistent_module_xyz")
    assert info is None, "不存在的模块应返回None"


def test_module_registry_process_nonexistent():
    """测试调用不存在的模块处理"""
    from app.core.sdk_module_loader import get_module_registry
    registry = get_module_registry()
    result = registry.process_with_module("nonexistent_module_xyz", "test text")
    assert result is None, "不存在的模块处理应返回None"


def test_module_base_class_abstract():
    """测试行业模块基类为抽象类"""
    from app.core.sdk_module_loader import IndustryModuleBase
    try:
        module = IndustryModuleBase()
        assert False, "抽象类不应能实例化"
    except TypeError:
        pass


def test_module_health_check():
    """测试模块健康检查"""
    from app.core.sdk_module_loader import get_module_registry
    registry = get_module_registry()
    results = registry.health_check_all()
    assert isinstance(results, dict), "健康检查结果应为dict类型"


# ==================== API开放平台测试 ====================

def test_api_key_generation():
    """测试API密钥生成"""
    from app.models.platform import APIKey
    key_pair = APIKey.generate_key_pair()
    assert key_pair["key"].startswith("ida_"), "密钥应以ida_开头"
    assert len(key_pair["key"]) > 20, "密钥长度应>20"
    assert len(key_pair["key_hash"]) == 64, "SHA256哈希应为64字符"
    assert len(key_pair["key_prefix"]) == 8, "密钥前缀应为8字符"
    assert len(key_pair["secret"]) == 64, "密钥secret应为64字符"


def test_api_key_hash_consistency():
    """测试API密钥哈希一致性"""
    from app.models.platform import APIKey
    import hashlib
    key_pair = APIKey.generate_key_pair()
    expected_hash = hashlib.sha256(key_pair["key"].encode()).hexdigest()
    assert key_pair["key_hash"] == expected_hash, "密钥哈希应一致"


def test_api_platform_manager_creation():
    """测试API平台管理器创建"""
    from app.core.api_platform import APIPlatformManager
    manager = APIPlatformManager()
    assert manager is not None
    assert hasattr(manager, "validate_api_key")
    assert hasattr(manager, "check_rate_limit")
    assert hasattr(manager, "generate_api_docs")


def test_token_bucket_creation():
    """测试令牌桶创建"""
    from app.core.api_platform import TokenBucket
    bucket = TokenBucket(rate=10.0, capacity=100)
    assert bucket._rate == 10.0
    assert bucket._capacity == 100
    assert bucket._tokens == 100.0


def test_token_bucket_consume():
    """测试令牌桶消费"""
    from app.core.api_platform import TokenBucket
    bucket = TokenBucket(rate=1.0, capacity=10)
    assert bucket.consume(1) is True, "应能消费令牌"
    assert bucket.consume(1) is True, "应能连续消费令牌"


def test_token_bucket_exhaust():
    """测试令牌桶耗尽"""
    from app.core.api_platform import TokenBucket
    bucket = TokenBucket(rate=0.0, capacity=2)
    assert bucket.consume(1) is True
    assert bucket.consume(1) is True
    assert bucket.consume(1) is False, "令牌耗尽后应拒绝消费"


def test_token_bucket_refill():
    """测试令牌桶补充"""
    from app.core.api_platform import TokenBucket
    bucket = TokenBucket(rate=100.0, capacity=2)
    bucket.consume(1)
    bucket.consume(1)
    assert bucket.consume(1) is False
    time.sleep(0.05)
    assert bucket.consume(1) is True, "补充令牌后应允许消费"


def test_rate_limiter_creation():
    """测试频率限制器创建"""
    from app.core.api_platform import RateLimiter
    limiter = RateLimiter()
    assert limiter is not None


def test_rate_limiter_check():
    """测试频率限制器检查"""
    from app.core.api_platform import RateLimiter
    limiter = RateLimiter()
    allowed, info = limiter.check_rate_limit("test_key", 100)
    assert allowed is True, "首次请求应被允许"
    assert "limit" in info
    assert "remaining" in info


def test_rate_limiter_reset():
    """测试频率限制器重置"""
    from app.core.api_platform import RateLimiter
    limiter = RateLimiter()
    limiter.check_rate_limit("test_key", 100)
    limiter.reset("test_key")
    allowed, info = limiter.check_rate_limit("test_key", 100)
    assert allowed is True, "重置后应允许请求"


def test_api_docs_generation():
    """测试API文档生成"""
    from app.core.api_platform import APIPlatformManager
    manager = APIPlatformManager()
    docs = manager.generate_api_docs()
    assert isinstance(docs, dict), "API文档应为dict类型"
    assert "openapi" in docs, "应包含openapi版本"
    assert "info" in docs, "应包含info信息"
    assert "paths" in docs, "应包含paths路径"


def test_api_docs_version():
    """测试API文档版本"""
    from app.core.api_platform import APIPlatformManager
    manager = APIPlatformManager()
    docs = manager.generate_api_docs()
    assert docs["openapi"] == "3.0.3", "OpenAPI版本应为3.0.3"


def test_api_endpoint_list():
    """测试API端点列表"""
    from app.core.api_platform import APIPlatformManager
    manager = APIPlatformManager()
    endpoints = manager.get_endpoint_list()
    assert isinstance(endpoints, list), "端点列表应为list类型"
    assert len(endpoints) > 0, "端点列表不应为空"
    assert "method" in endpoints[0], "端点应包含method字段"
    assert "path" in endpoints[0], "端点应包含path字段"
    assert "summary" in endpoints[0], "端点应包含summary字段"


def test_api_endpoint_categories():
    """测试API端点类别"""
    from app.core.api_platform import APIPlatformManager
    manager = APIPlatformManager()
    endpoints = manager.get_endpoint_list()
    categories = set(e["category"] for e in endpoints)
    assert len(categories) >= 3, f"应包含至少3种类别，实际: {categories}"


# ==================== 插件市场测试 ====================

def test_plugin_market_manager_creation():
    """测试插件市场管理器创建"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    assert manager is not None
    assert hasattr(manager, "submit_plugin")
    assert hasattr(manager, "review_plugin")
    assert hasattr(manager, "_security_check")


def test_plugin_categories():
    """测试插件类别定义"""
    from app.core.plugin_market import PLUGIN_CATEGORIES
    assert "industry" in PLUGIN_CATEGORIES
    assert "utility" in PLUGIN_CATEGORIES
    assert "integration" in PLUGIN_CATEGORIES
    assert "data_source" in PLUGIN_CATEGORIES
    assert "visualization" in PLUGIN_CATEGORIES


def test_plugin_status_transitions():
    """测试插件状态流转定义"""
    from app.core.plugin_market import PLUGIN_STATUS_TRANSITIONS
    assert "pending" in PLUGIN_STATUS_TRANSITIONS
    assert "approved" in PLUGIN_STATUS_TRANSITIONS["pending"]
    assert "rejected" in PLUGIN_STATUS_TRANSITIONS["pending"]
    assert "published" in PLUGIN_STATUS_TRANSITIONS["approved"]


def test_dangerous_permissions():
    """测试危险权限列表"""
    from app.core.plugin_market import DANGEROUS_PERMISSIONS
    assert "file:write" in DANGEROUS_PERMISSIONS
    assert "system:execute" in DANGEROUS_PERMISSIONS
    assert "network:external" in DANGEROUS_PERMISSIONS
    assert "database:admin" in DANGEROUS_PERMISSIONS


def test_plugin_security_check_valid():
    """测试插件安全检查-合法manifest"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "name": "test_plugin",
        "display_name": "测试插件",
        "version": "1.0.0",
        "author": "test",
        "entry_module": "test:TestPlugin",
        "permissions": ["document:read"],
    }
    result = manager._security_check(manifest)
    assert result["passed"] is True, f"合法manifest应通过安全检查: {result}"


def test_plugin_security_check_missing_name():
    """测试插件安全检查-缺少name"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "display_name": "测试插件",
        "version": "1.0.0",
        "author": "test",
        "entry_module": "test:TestPlugin",
    }
    result = manager._security_check(manifest)
    assert result["passed"] is False, "缺少name应不通过安全检查"


def test_plugin_security_check_missing_version():
    """测试插件安全检查-缺少version"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "name": "test_plugin",
        "display_name": "测试插件",
        "author": "test",
        "entry_module": "test:TestPlugin",
    }
    result = manager._security_check(manifest)
    assert result["passed"] is False, "缺少version应不通过安全检查"


def test_plugin_security_check_dangerous_permissions_warning():
    """测试插件安全检查-危险权限为警告级别"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "name": "test_plugin",
        "display_name": "测试插件",
        "version": "1.0.0",
        "author": "test",
        "entry_module": "test:TestPlugin",
        "permissions": ["system:execute", "file:write"],
    }
    result = manager._security_check(manifest)
    assert result["passed"] is True, "危险权限为警告级别，不应阻止通过"
    has_warning = any(i.get("severity") == "warning" for i in result["issues"])
    assert has_warning, "应包含危险权限警告"


def test_plugin_security_check_invalid_version():
    """测试插件安全检查-无效版本号"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "name": "test_plugin",
        "display_name": "测试插件",
        "version": "invalid",
        "author": "test",
        "entry_module": "test:TestPlugin",
    }
    result = manager._security_check(manifest)
    assert result["passed"] is False, "无效版本号应不通过安全检查"


def test_plugin_security_check_invalid_name():
    """测试插件安全检查-无效名称"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "name": "123_invalid",
        "display_name": "测试插件",
        "version": "1.0.0",
        "author": "test",
        "entry_module": "test:TestPlugin",
    }
    result = manager._security_check(manifest)
    assert result["passed"] is False, "无效名称应不通过安全检查"


def test_plugin_security_check_invalid_entry_module():
    """测试插件安全检查-无效入口模块"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    manifest = {
        "name": "test_plugin",
        "display_name": "测试插件",
        "version": "1.0.0",
        "author": "test",
        "entry_module": "invalid_entry",
    }
    result = manager._security_check(manifest)
    assert result["passed"] is False, "无效入口模块格式应不通过安全检查"


def test_plugin_validate_zip_nonexistent():
    """测试验证不存在的ZIP包"""
    from app.core.plugin_market import PluginMarketManager
    manager = PluginMarketManager()
    result = manager.validate_zip_package("/nonexistent/path.zip")
    assert result["valid"] is False
    assert "error" in result


# ==================== 多租户SaaS测试 ====================

def test_tenant_manager_creation():
    """测试租户管理器创建"""
    from app.core.tenant_manager import TenantManager
    manager = TenantManager()
    assert manager is not None
    assert hasattr(manager, "create_tenant")
    assert hasattr(manager, "get_tenant")
    assert hasattr(manager, "generate_billing")


def test_tenant_tiers_definition():
    """测试租户层级定义"""
    from app.core.tenant_manager import TENANT_TIERS
    assert "free" in TENANT_TIERS, "应包含free层级"
    assert "standard" in TENANT_TIERS, "应包含standard层级"
    assert "professional" in TENANT_TIERS, "应包含professional层级"
    assert "enterprise" in TENANT_TIERS, "应包含enterprise层级"


def test_tenant_tier_structure():
    """测试租户层级结构完整性"""
    from app.core.tenant_manager import TENANT_TIERS
    for tier_name, tier_config in TENANT_TIERS.items():
        assert "label" in tier_config, f"{tier_name}应包含label"
        assert "description" in tier_config, f"{tier_name}应包含description"
        assert "max_api_keys" in tier_config, f"{tier_name}应包含max_api_keys"
        assert "max_plugins" in tier_config, f"{tier_name}应包含max_plugins"
        assert "quotas" in tier_config, f"{tier_name}应包含quotas"
        assert "pricing" in tier_config, f"{tier_name}应包含pricing"


def test_tenant_tier_quotas():
    """测试租户层级配额定义"""
    from app.core.tenant_manager import TENANT_TIERS
    required_quotas = ["api_calls", "documents", "storage", "knowledge_bases", "team_members"]
    for tier_name, tier_config in TENANT_TIERS.items():
        for q_type in required_quotas:
            assert q_type in tier_config["quotas"], f"{tier_name}应包含{q_type}配额"
            quota_def = tier_config["quotas"][q_type]
            assert "limit" in quota_def, f"{tier_name}.{q_type}应包含limit"
            assert "period" in quota_def, f"{tier_name}.{q_type}应包含period"


def test_tenant_tier_pricing():
    """测试租户层级定价定义"""
    from app.core.tenant_manager import TENANT_TIERS
    required_pricing = ["api_call", "document", "storage_per_gb", "monthly_fee"]
    for tier_name, tier_config in TENANT_TIERS.items():
        for p_type in required_pricing:
            assert p_type in tier_config["pricing"], f"{tier_name}应包含{p_type}定价"


def test_tenant_tier_free_limits():
    """测试免费版限制"""
    from app.core.tenant_manager import TENANT_TIERS
    free = TENANT_TIERS["free"]
    assert free["max_api_keys"] == 2, "免费版最大API密钥数应为2"
    assert free["max_plugins"] == 5, "免费版最大插件数应为5"
    assert free["pricing"]["monthly_fee"] == 0.0, "免费版月费应为0"


def test_tenant_tier_enterprise_unlimited():
    """测试企业版无限制"""
    from app.core.tenant_manager import TENANT_TIERS
    enterprise = TENANT_TIERS["enterprise"]
    assert enterprise["max_api_keys"] == -1, "企业版API密钥数应无限制"
    assert enterprise["max_plugins"] == -1, "企业版插件数应无限制"
    assert enterprise["quotas"]["api_calls"]["limit"] == -1, "企业版API调用应无限制"


def test_tenant_tier_pricing_progression():
    """测试租户层级定价递进"""
    from app.core.tenant_manager import TENANT_TIERS
    free_price = TENANT_TIERS["free"]["pricing"]["monthly_fee"]
    std_price = TENANT_TIERS["standard"]["pricing"]["monthly_fee"]
    pro_price = TENANT_TIERS["professional"]["pricing"]["monthly_fee"]
    assert free_price < std_price < pro_price, "定价应随层级递增"


def test_tenant_manager_get_tier_info():
    """测试获取层级信息"""
    from app.core.tenant_manager import TenantManager
    manager = TenantManager()
    result = manager.get_tier_info()
    assert result["status"] == "success"
    assert "tiers" in result
    assert len(result["tiers"]) == 4


def test_tenant_manager_invalid_tier():
    """测试创建无效层级租户"""
    from app.core.tenant_manager import TenantManager
    manager = TenantManager()
    result = manager.create_tenant(
        name="test",
        code="test_invalid_tier",
        tier="nonexistent",
    )
    assert result["status"] == "error", "无效层级应返回错误"


# ==================== 数据模型测试 ====================

def test_api_key_model_hash_key():
    """测试API密钥模型哈希方法"""
    from app.models.platform import APIKey
    raw_key = "ida_test1234567890abcdef"
    key_hash = APIKey.hash_key(raw_key)
    assert len(key_hash) == 64, "SHA256哈希应为64字符"

    import hashlib
    expected = hashlib.sha256(raw_key.encode()).hexdigest()
    assert key_hash == expected, "哈希结果应一致"


def test_tenant_model_is_active():
    """测试租户模型is_active属性"""
    from app.models.platform import Tenant
    tenant = Tenant(name="test", code="test", tier="free", status="active")
    assert tenant.is_active is True, "active状态租户is_active应为True"

    tenant.status = "suspended"
    assert tenant.is_active is False, "suspended状态租户is_active应为False"


def test_plugin_model_valid_statuses():
    """测试插件模型有效状态"""
    from app.models.platform import Plugin
    valid_statuses = ["pending", "approved", "rejected", "published", "unpublished", "archived"]
    for status in valid_statuses:
        plugin = Plugin(
            name=f"test_{status}",
            display_name=f"测试{status}",
            version="1.0.0",
            author="test",
            entry_module="test:Test",
            status=status,
        )
        assert plugin.status == status, f"插件状态{status}应可设置"


def test_billing_record_model():
    """测试账单记录模型"""
    from app.models.platform import BillingRecord
    record = BillingRecord(
        tenant_id="test_tenant",
        billing_type="subscription",
        description="月度订阅费",
        quantity=1,
        unit_price=299.0,
        total_amount=299.0,
        status="pending",
    )
    assert record.billing_type == "subscription"
    assert record.total_amount == 299.0


def test_tenant_quota_model():
    """测试租户配额模型"""
    from app.models.platform import TenantQuota
    quota = TenantQuota(
        tenant_id="test_tenant",
        quota_type="api_calls",
        quota_limit=1000,
        quota_used=500,
        period="monthly",
    )
    assert quota.quota_type == "api_calls"
    assert quota.quota_limit == 1000
    assert quota.quota_used == 500


def test_tenant_quota_is_exceeded():
    """测试租户配额超限判断"""
    from app.models.platform import TenantQuota
    quota = TenantQuota(
        tenant_id="test_tenant",
        quota_type="api_calls",
        quota_limit=1000,
        quota_used=500,
        period="monthly",
    )
    assert quota.is_exceeded is False, "未超限"

    quota.quota_used = 1000
    assert quota.is_exceeded is True, "已超限"

    quota.quota_limit = -1
    assert quota.is_exceeded is False, "无限制配额不应超限"


def test_api_key_model_generate_uniqueness():
    """测试API密钥生成唯一性"""
    from app.models.platform import APIKey
    keys = set()
    for _ in range(10):
        key_pair = APIKey.generate_key_pair()
        keys.add(key_pair["key"])
    assert len(keys) == 10, "每次生成的密钥应唯一"


# ==================== 运行所有测试 ====================

def run_all_tests():
    print("=" * 60)
    print("M4.2 开放平台与生态 - 集成测试")
    print("=" * 60)

    print("\n--- 行业模块SDK测试 ---")
    run_test("模块上下文创建", test_module_context_creation)
    run_test("模块上下文配置操作", test_module_context_config)
    run_test("模块上下文服务注册", test_module_context_services)
    run_test("模块注册器单例", test_module_registry_singleton)
    run_test("获取所有已注册模块", test_module_registry_get_all)
    run_test("获取不存在的模块", test_module_registry_get_nonexistent)
    run_test("调用不存在的模块处理", test_module_registry_process_nonexistent)
    run_test("行业模块基类为抽象类", test_module_base_class_abstract)
    run_test("模块健康检查", test_module_health_check)

    print("\n--- API开放平台测试 ---")
    run_test("API密钥生成", test_api_key_generation)
    run_test("API密钥哈希一致性", test_api_key_hash_consistency)
    run_test("API平台管理器创建", test_api_platform_manager_creation)
    run_test("令牌桶创建", test_token_bucket_creation)
    run_test("令牌桶消费", test_token_bucket_consume)
    run_test("令牌桶耗尽", test_token_bucket_exhaust)
    run_test("令牌桶补充", test_token_bucket_refill)
    run_test("频率限制器创建", test_rate_limiter_creation)
    run_test("频率限制器检查", test_rate_limiter_check)
    run_test("频率限制器重置", test_rate_limiter_reset)
    run_test("API文档生成", test_api_docs_generation)
    run_test("API文档版本", test_api_docs_version)
    run_test("API端点列表", test_api_endpoint_list)
    run_test("API端点类别", test_api_endpoint_categories)

    print("\n--- 插件市场测试 ---")
    run_test("插件市场管理器创建", test_plugin_market_manager_creation)
    run_test("插件类别定义", test_plugin_categories)
    run_test("插件状态流转定义", test_plugin_status_transitions)
    run_test("危险权限列表", test_dangerous_permissions)
    run_test("插件安全检查-合法manifest", test_plugin_security_check_valid)
    run_test("插件安全检查-缺少name", test_plugin_security_check_missing_name)
    run_test("插件安全检查-缺少version", test_plugin_security_check_missing_version)
    run_test("插件安全检查-危险权限警告", test_plugin_security_check_dangerous_permissions_warning)
    run_test("插件安全检查-无效版本号", test_plugin_security_check_invalid_version)
    run_test("插件安全检查-无效名称", test_plugin_security_check_invalid_name)
    run_test("插件安全检查-无效入口模块", test_plugin_security_check_invalid_entry_module)
    run_test("验证不存在的ZIP包", test_plugin_validate_zip_nonexistent)

    print("\n--- 多租户SaaS测试 ---")
    run_test("租户管理器创建", test_tenant_manager_creation)
    run_test("租户层级定义", test_tenant_tiers_definition)
    run_test("租户层级结构完整性", test_tenant_tier_structure)
    run_test("租户层级配额定义", test_tenant_tier_quotas)
    run_test("租户层级定价定义", test_tenant_tier_pricing)
    run_test("免费版限制", test_tenant_tier_free_limits)
    run_test("企业版无限制", test_tenant_tier_enterprise_unlimited)
    run_test("租户层级定价递进", test_tenant_tier_pricing_progression)
    run_test("获取层级信息", test_tenant_manager_get_tier_info)
    run_test("创建无效层级租户", test_tenant_manager_invalid_tier)

    print("\n--- 数据模型测试 ---")
    run_test("API密钥模型哈希方法", test_api_key_model_hash_key)
    run_test("租户模型is_active属性", test_tenant_model_is_active)
    run_test("插件模型有效状态", test_plugin_model_valid_statuses)
    run_test("账单记录模型", test_billing_record_model)
    run_test("租户配额模型", test_tenant_quota_model)
    run_test("租户配额超限判断", test_tenant_quota_is_exceeded)
    run_test("API密钥生成唯一性", test_api_key_model_generate_uniqueness)

    print("\n" + "=" * 60)
    print(f"测试结果: {passed_tests}/{total_tests} 通过")
    print("=" * 60)

    if passed_tests < total_tests:
        print("\n失败详情:")
        for result in test_results:
            if result[0] != "PASS":
                print(f"  [{result[0]}] {result[1]}: {result[2] if len(result) > 2 else ''}")

    return passed_tests == total_tests


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
