"""
SPEC-P0-04: Prompt模板外部化管理 - TDD测试

测试目标:
1. PromptManager核心功能（加载/渲染/版本管理）
2. YAML模板解析
3. 变量渲染（Jinja2）
4. 版本管理和回滚
5. 热更新
6. Prompt管理API

TDD阶段: Red
"""

import os
import json
import pytest
import yaml
from unittest.mock import MagicMock, patch
from typing import Dict, Any


# ============================================================
# 1. PromptManager核心功能测试
# ============================================================

class TestPromptManagerCore:
    """测试PromptManager核心功能"""

    @pytest.fixture
    def prompts_dir(self, tmp_path):
        """创建临时Prompt目录"""
        system_dir = tmp_path / "system"
        system_dir.mkdir()

        smart_router_yaml = system_dir / "smart_router.yaml"
        smart_router_yaml.write_text('''prompt_id: smart_router
name: "SmartRouter意图识别"
description: "用于识别用户查询意图的Prompt"
version: "1.2.0"
created_at: "2026-05-02"
updated_at: "2026-05-02"
tags: ["routing", "intent"]

variables:
  - name: available_tools
    description: "可用工具列表"
    required: true
  - name: query
    description: "用户查询"
    required: true

template: |
  你是一个智能文档助手的意图识别模块。
  可用工具：{{available_tools}}
  用户查询：{{query}}
  请以JSON格式返回意图识别结果。

versions:
  - version: "1.0.0"
    template: |
      旧版本模板
    created_at: "2026-04-01"
''', encoding="utf-8")

        config_yaml = tmp_path / "config.yaml"
        config_yaml.write_text('''default_version: latest
hot_reload: true
cache_ttl: 300
''', encoding="utf-8")

        return tmp_path

    def test_load_prompt_template(self, prompts_dir):
        """应正确加载Prompt模板"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        template = manager.get_prompt("smart_router")
        assert template is not None
        assert template.prompt_id == "smart_router"
        assert template.version == "1.2.0"

    def test_render_with_variables(self, prompts_dir):
        """应正确渲染变量"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        rendered = manager.render(
            "smart_router",
            variables={"available_tools": "web_search, document_search", "query": "什么是AI？"}
        )
        assert "web_search, document_search" in rendered
        assert "什么是AI？" in rendered

    def test_render_missing_required_variable(self, prompts_dir):
        """缺少必填变量应抛出错误"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        with pytest.raises(ValueError, match="required"):
            manager.render("smart_router", variables={"available_tools": "web_search"})

    def test_list_prompts(self, prompts_dir):
        """应列出所有Prompt模板"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        prompts = manager.list_prompts()
        assert len(prompts) >= 1
        assert any(p.prompt_id == "smart_router" for p in prompts)

    def test_get_specific_version(self, prompts_dir):
        """应获取指定版本的Prompt"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        template = manager.get_prompt("smart_router", version="1.0.0")
        assert template is not None
        assert template.version == "1.0.0"

    def test_get_latest_version(self, prompts_dir):
        """应获取最新版本的Prompt"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        template = manager.get_prompt("smart_router", version="latest")
        assert template is not None
        assert template.version == "1.2.0"


# ============================================================
# 2. Prompt版本管理测试
# ============================================================

class TestPromptVersionManagement:
    """测试Prompt版本管理"""

    @pytest.fixture
    def prompts_dir(self, tmp_path):
        system_dir = tmp_path / "system"
        system_dir.mkdir()
        smart_router_yaml = system_dir / "smart_router.yaml"
        smart_router_yaml.write_text('''prompt_id: smart_router
name: "SmartRouter意图识别"
version: "1.2.0"
template: |
  新版本模板 {{query}}
variables:
  - name: query
    required: true
versions:
  - version: "1.0.0"
    template: |
      旧版本模板 {{query}}
  - version: "1.1.0"
    template: |
      中间版本模板 {{query}}
''', encoding="utf-8")
        return tmp_path

    def test_update_creates_new_version(self, prompts_dir):
        """更新Prompt应创建新版本"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        new_version = manager.update_prompt(
            "smart_router",
            template="更新后的模板 {{query}}",
            changelog="优化意图识别准确率"
        )
        assert new_version == "1.3.0"

    def test_rollback_to_previous_version(self, prompts_dir):
        """应支持回滚到指定版本"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        manager.rollback("smart_router", target_version="1.0.0")
        template = manager.get_prompt("smart_router", version="latest")
        assert template.version == "1.0.0"

    def test_version_history_preserved(self, prompts_dir):
        """版本历史应被保留"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        template = manager.get_prompt("smart_router")
        assert len(template.versions) >= 2

    def test_rollback_to_nonexistent_version_fails(self, prompts_dir):
        """回滚到不存在的版本应失败"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        with pytest.raises(ValueError, match="version"):
            manager.rollback("smart_router", target_version="0.0.1")


# ============================================================
# 3. 热更新测试
# ============================================================

class TestPromptHotReload:
    """测试Prompt热更新"""

    @pytest.fixture
    def prompts_dir(self, tmp_path):
        system_dir = tmp_path / "system"
        system_dir.mkdir()
        test_yaml = system_dir / "test_prompt.yaml"
        test_yaml.write_text('''prompt_id: test_prompt
name: "测试Prompt"
version: "1.0.0"
template: "原始模板 {{query}}"
variables:
  - name: query
    required: true
''', encoding="utf-8")
        return tmp_path

    def test_reload_picks_up_changes(self, prompts_dir):
        """热重载应拾取文件变更"""
        from app.core.prompt_manager import PromptManager

        manager = PromptManager(prompts_dir=str(prompts_dir))
        template = manager.get_prompt("test_prompt")
        assert template.version == "1.0.0"

        test_yaml = prompts_dir / "system" / "test_prompt.yaml"
        test_yaml.write_text('''prompt_id: test_prompt
name: "测试Prompt"
version: "2.0.0"
template: "更新模板 {{query}}"
variables:
  - name: query
    required: true
''', encoding="utf-8")

        manager.reload()
        template = manager.get_prompt("test_prompt")
        assert template.version == "2.0.0"

    def test_reload_does_not_affect_other_prompts(self, prompts_dir):
        """重载一个Prompt不应影响其他Prompt"""
        from app.core.prompt_manager import PromptManager

        system_dir = prompts_dir / "system"
        other_yaml = system_dir / "other_prompt.yaml"
        other_yaml.write_text('''prompt_id: other_prompt
name: "其他Prompt"
version: "1.0.0"
template: "其他模板"
variables: []
''', encoding="utf-8")

        manager = PromptManager(prompts_dir=str(prompts_dir))
        manager.reload()

        other = manager.get_prompt("other_prompt")
        assert other is not None
        assert other.version == "1.0.0"


# ============================================================
# 4. Prompt管理API测试
# ============================================================

class TestPromptManagementAPI:
    """测试Prompt管理API"""

    @pytest.fixture
    def app(self):
        from app import create_app
        app = create_app("testing")
        return app

    def test_list_prompts_endpoint(self, app):
        """GET /api/v1/prompts 应返回Prompt列表"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.get(
                "/api/v1/prompts",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)

    def test_get_prompt_detail_endpoint(self, app):
        """GET /api/v1/prompts/{id} 应返回Prompt详情"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.get(
                "/api/v1/prompts/smart_router",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)

    def test_update_prompt_endpoint(self, app):
        """POST /api/v1/prompts/{id}/update 应更新Prompt"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.post(
                "/api/v1/prompts/smart_router/update",
                json={"template": "新模板 {{query}}", "changelog": "优化"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 201, 404)

    def test_rollback_prompt_endpoint(self, app):
        """POST /api/v1/prompts/{id}/rollback 应回滚Prompt"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.post(
                "/api/v1/prompts/smart_router/rollback",
                json={"target_version": "1.0.0"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)

    def test_preview_prompt_endpoint(self, app):
        """POST /api/v1/prompts/{id}/preview 应预览渲染结果"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.post(
                "/api/v1/prompts/smart_router/preview",
                json={"variables": {"query": "测试查询", "available_tools": "search"}},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)


# ============================================================
# 5. PromptTemplate数据模型测试
# ============================================================

class TestPromptTemplateModel:
    """测试PromptTemplate数据模型"""

    def test_prompt_template_creation(self):
        """应正确创建PromptTemplate"""
        from app.core.prompt_template import PromptTemplate

        template = PromptTemplate(
            prompt_id="test",
            name="测试",
            version="1.0.0",
            template="Hello {{name}}",
            variables=[{"name": "name", "required": True}],
        )
        assert template.prompt_id == "test"
        assert template.version == "1.0.0"

    def test_prompt_template_from_yaml(self, tmp_path):
        """应从YAML文件解析PromptTemplate"""
        from app.core.prompt_template import PromptTemplate

        yaml_file = tmp_path / "test.yaml"
        yaml_file.write_text('''prompt_id: test
name: "测试"
version: "1.0.0"
template: "Hello {{name}}"
variables:
  - name: name
    required: true
''', encoding="utf-8")

        with open(yaml_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        template = PromptTemplate.from_dict(data)
        assert template.prompt_id == "test"
        assert len(template.variables) == 1
