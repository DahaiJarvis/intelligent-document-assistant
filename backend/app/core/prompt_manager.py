"""
Prompt管理器 - Prompt模板的加载/渲染/版本管理/热更新

功能：
1. 从YAML文件加载Prompt模板（支持子目录遍历）
2. 使用Jinja2渲染变量
3. 支持variant变体渲染
4. 支持system字段（用于system/user分离的Prompt）
5. 单例模式确保全局唯一实例
6. 版本管理和回滚
7. 热更新（文件变更检测）
"""

import os
import copy
import threading
import yaml
from typing import Any, Dict, List, Optional, Tuple

from app.core.prompt_template import PromptTemplate, PromptVariant
from app.utils.logger import logger


class PromptManager:
    """Prompt管理器 - 管理Prompt模板的生命周期"""

    _instance: Optional["PromptManager"] = None
    _lock = threading.Lock()
    _initialized: bool = False

    def __new__(cls, prompts_dir: str = "") -> "PromptManager":
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
            return cls._instance

    def __init__(self, prompts_dir: str = ""):
        if self._initialized:
            return
        self._prompts_dir = prompts_dir
        self._templates: Dict[str, PromptTemplate] = {}
        self._file_paths: Dict[str, str] = {}
        self._load_all_prompts()
        self._initialized = True

    @classmethod
    def get_instance(cls) -> Optional["PromptManager"]:
        """获取单例实例"""
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """重置单例（仅用于测试）"""
        with cls._lock:
            if cls._instance is not None:
                cls._instance._initialized = False
                cls._instance = None

    def _load_all_prompts(self) -> None:
        """加载所有Prompt模板，递归遍历子目录"""
        if not self._prompts_dir or not os.path.exists(self._prompts_dir):
            return

        for root, dirs, files in os.walk(self._prompts_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
            for filename in sorted(files):
                if filename.endswith((".yaml", ".yml")):
                    filepath = os.path.join(root, filename)
                    try:
                        self._load_prompt_file(filepath)
                    except Exception as e:
                        logger.warning("Failed to load prompt file %s: %s", filepath, str(e))

    def _load_prompt_file(self, filepath: str) -> None:
        """加载单个Prompt模板文件"""
        with open(filepath, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if data and "prompt_id" in data:
            template = PromptTemplate.from_dict(data)
            self._templates[template.prompt_id] = template
            self._file_paths[template.prompt_id] = filepath

    def get_prompt(self, prompt_id: str, version: str = "latest") -> Optional[PromptTemplate]:
        """获取Prompt模板"""
        template = self._templates.get(prompt_id)
        if template is None:
            return None

        if version == "latest":
            return template

        for v in template.versions:
            if v.get("version") == version:
                versioned = copy.deepcopy(template)
                versioned.version = v["version"]
                versioned.template = v.get("template", template.template)
                return versioned

        return None

    def render(
        self,
        prompt_id: str,
        variables: Dict[str, Any] = None,
        variant: str = "",
    ) -> str:
        """渲染Prompt模板

        Args:
            prompt_id: 模板ID
            variables: 模板变量
            variant: 变体名称，为空时使用默认模板

        Returns:
            渲染后的文本
        """
        template = self.get_prompt(prompt_id)
        if template is None:
            raise ValueError(f"Prompt template not found: {prompt_id}")

        template_text, effective_vars = self._resolve_variant(template, variant)
        variables = variables or {}

        for var in effective_vars:
            if var.get("required", False) and var["name"] not in variables:
                default_val = var.get("default")
                if default_val is None:
                    raise ValueError(f"Missing required variable: {var['name']}")

        return self._render_template(template_text, variables)

    def render_system_user(
        self,
        prompt_id: str,
        variables: Dict[str, Any] = None,
        variant: str = "",
    ) -> Tuple[str, str]:
        """渲染包含system和user分离的Prompt模板

        Args:
            prompt_id: 模板ID
            variables: 模板变量
            variant: 变体名称

        Returns:
            (system_text, user_text) 元组
        """
        template = self.get_prompt(prompt_id)
        if template is None:
            raise ValueError(f"Prompt template not found: {prompt_id}")

        variables = variables or {}

        variant_obj = self._get_variant_obj(template, variant)
        if variant_obj:
            system_text = variant_obj.system or template.system or ""
            user_text = variant_obj.template
            effective_vars = variant_obj.variables or template.variables
        else:
            system_text = template.system or ""
            user_text = template.template
            effective_vars = template.variables

        for var in effective_vars:
            if var.get("required", False) and var["name"] not in variables:
                default_val = var.get("default")
                if default_val is None:
                    raise ValueError(f"Missing required variable: {var['name']}")

        rendered_system = self._render_template(system_text, variables) if system_text else ""
        rendered_user = self._render_template(user_text, variables)
        return rendered_system, rendered_user

    def _resolve_variant(
        self, template: PromptTemplate, variant: str
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """解析变体，返回(模板文本, 有效变量列表)"""
        if not variant:
            return template.template, template.variables

        variant_obj = template.variants.get(variant)
        if variant_obj is None:
            logger.warning(
                "Variant '%s' not found in prompt '%s', using default",
                variant,
                template.prompt_id,
            )
            return template.template, template.variables

        template_text = variant_obj.template
        effective_vars = variant_obj.variables if variant_obj.variables else template.variables
        return template_text, effective_vars

    def _get_variant_obj(
        self, template: PromptTemplate, variant: str
    ) -> Optional[PromptVariant]:
        """获取变体对象"""
        if not variant:
            return None
        return template.variants.get(variant)

    def _render_template(self, template_text: str, variables: Dict[str, Any]) -> str:
        """渲染模板文本"""
        try:
            from jinja2 import Template
            jinja_template = Template(template_text)
            return jinja_template.render(**variables)
        except ImportError:
            rendered = template_text
            for key, value in variables.items():
                rendered = rendered.replace("{{" + key + "}}", str(value))
            return rendered

    def list_prompts(self) -> List[PromptTemplate]:
        """列出所有Prompt模板"""
        return list(self._templates.values())

    def list_variants(self, prompt_id: str) -> List[str]:
        """列出指定Prompt的所有变体名称"""
        template = self._templates.get(prompt_id)
        if template is None:
            return []
        return list(template.variants.keys())

    def update_prompt(
        self,
        prompt_id: str,
        template: str = "",
        changelog: str = "",
    ) -> str:
        """更新Prompt模板，创建新版本并持久化到磁盘YAML文件"""
        existing = self._templates.get(prompt_id)
        if existing is None:
            raise ValueError(f"Prompt template not found: {prompt_id}")

        current_version = existing.version
        parts = current_version.split(".")
        parts[-2] = str(int(parts[-2]) + 1)
        parts[-1] = "0"
        new_version = ".".join(parts)

        existing.versions.append({
            "version": current_version,
            "template": existing.template,
            "changelog": changelog,
        })

        existing.version = new_version
        if template:
            existing.template = template

        self._save_prompt_file(prompt_id)

        return new_version

    def rollback(self, prompt_id: str, target_version: str) -> None:
        """回滚到指定版本并持久化到磁盘YAML文件"""
        existing = self._templates.get(prompt_id)
        if existing is None:
            raise ValueError(f"Prompt template not found: {prompt_id}")

        target = None
        for v in existing.versions:
            if v.get("version") == target_version:
                target = v
                break

        if target is None:
            raise ValueError(f"version not found: {target_version}")

        existing.versions.append({
            "version": existing.version,
            "template": existing.template,
        })

        existing.version = target_version
        existing.template = target.get("template", existing.template)

        self._save_prompt_file(prompt_id)

    def _save_prompt_file(self, prompt_id: str) -> None:
        """将内存中的Prompt模板序列化并写回磁盘YAML文件"""
        template = self._templates.get(prompt_id)
        filepath = self._file_paths.get(prompt_id)

        if template is None or filepath is None:
            logger.warning("Cannot save prompt %s: template or filepath not found", prompt_id)
            return

        data = self._template_to_dict(template)

        try:
            dumper = _create_block_dumper()
            with open(filepath, "w", encoding="utf-8") as f:
                yaml.dump(
                    data,
                    f,
                    Dumper=dumper,
                    default_flow_style=False,
                    allow_unicode=True,
                    sort_keys=False,
                    width=1000,
                )
            logger.info("Prompt %s saved to %s (version %s)", prompt_id, filepath, template.version)
        except Exception as e:
            logger.error("Failed to save prompt %s to %s: %s", prompt_id, filepath, str(e))

    @staticmethod
    def _template_to_dict(template: PromptTemplate) -> Dict[str, Any]:
        """将PromptTemplate对象序列化为可写YAML的字典"""
        data = {
            "prompt_id": template.prompt_id,
            "name": template.name,
            "description": template.description,
            "version": template.version,
            "template": template.template,
        }

        if template.variables:
            data["variables"] = template.variables

        if template.tags:
            data["tags"] = template.tags

        if template.created_at:
            data["created_at"] = template.created_at

        if template.updated_at:
            data["updated_at"] = template.updated_at

        if template.versions:
            data["versions"] = template.versions

        if template.default_variant:
            data["default_variant"] = template.default_variant

        if template.variants:
            variants_data = {}
            for vname, variant in template.variants.items():
                vdict = {"description": variant.description}
                if variant.template:
                    vdict["template"] = variant.template
                if variant.variables:
                    vdict["variables"] = variant.variables
                if variant.system:
                    vdict["system"] = variant.system
                variants_data[vname] = vdict
            data["variants"] = variants_data

        if template.system:
            data["system"] = template.system

        return data

    def reload(self) -> None:
        """热重载所有Prompt模板"""
        self._templates.clear()
        self._file_paths.clear()
        self._load_all_prompts()

    def reload_prompt(self, prompt_id: str) -> None:
        """热重载单个Prompt模板"""
        filepath = self._file_paths.get(prompt_id)
        if filepath is None:
            raise ValueError(f"Prompt template not found: {prompt_id}")

        if not os.path.exists(filepath):
            raise ValueError(f"Prompt file not found: {filepath}")

        self._load_prompt_file(filepath)
        logger.info("Reloaded prompt %s from %s", prompt_id, filepath)


def _create_block_dumper():
    """创建自定义YAML Dumper，多行字符串使用|块标量格式输出"""

    class BlockDumper(yaml.Dumper):
        pass

    def _str_representer(dumper, data):
        if "\n" in data:
            return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
        return dumper.represent_scalar("tag:yaml.org,2002:str", data)

    BlockDumper.add_representer(str, _str_representer)
    return BlockDumper
