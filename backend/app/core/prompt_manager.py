"""
Prompt管理器 - Prompt模板的加载/渲染/版本管理/热更新

功能：
1. 从YAML文件加载Prompt模板
2. 使用Jinja2渲染变量
3. 版本管理和回滚
4. 热更新（文件变更检测）
"""

import os
import copy
import yaml
from typing import Any, Dict, List, Optional

from app.core.prompt_template import PromptTemplate
from app.utils.logger import logger


class PromptManager:
    """Prompt管理器 - 管理Prompt模板的生命周期"""

    def __init__(self, prompts_dir: str = ""):
        self._prompts_dir = prompts_dir
        self._templates: Dict[str, PromptTemplate] = {}
        self._load_all_prompts()

    def _load_all_prompts(self) -> None:
        """加载所有Prompt模板"""
        if not self._prompts_dir or not os.path.exists(self._prompts_dir):
            return

        for root, dirs, files in os.walk(self._prompts_dir):
            for filename in files:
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

    def render(self, prompt_id: str, variables: Dict[str, Any] = None) -> str:
        """渲染Prompt模板"""
        template = self.get_prompt(prompt_id)
        if template is None:
            raise ValueError(f"Prompt template not found: {prompt_id}")

        variables = variables or {}

        for var in template.variables:
            if var.get("required", False) and var["name"] not in variables:
                raise ValueError(f"Missing required variable: {var['name']}")

        try:
            from jinja2 import Template
            jinja_template = Template(template.template)
            return jinja_template.render(**variables)
        except ImportError:
            rendered = template.template
            for key, value in variables.items():
                rendered = rendered.replace("{{" + key + "}}", str(value))
            return rendered

    def list_prompts(self) -> List[PromptTemplate]:
        """列出所有Prompt模板"""
        return list(self._templates.values())

    def update_prompt(
        self,
        prompt_id: str,
        template: str = "",
        changelog: str = "",
    ) -> str:
        """更新Prompt模板，创建新版本"""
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

        return new_version

    def rollback(self, prompt_id: str, target_version: str) -> None:
        """回滚到指定版本"""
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

    def reload(self) -> None:
        """热重载所有Prompt模板"""
        self._templates.clear()
        self._load_all_prompts()
