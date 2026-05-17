"""
Prompt模板数据模型 - 定义Prompt模板的结构和解析逻辑
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class PromptVariant:
    """Prompt变体"""
    name: str
    description: str = ""
    template: str = ""
    variables: List[Dict[str, Any]] = field(default_factory=list)
    system: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PromptVariant":
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            template=data.get("template", ""),
            variables=data.get("variables", []),
            system=data.get("system", ""),
        )


@dataclass
class PromptTemplate:
    """Prompt模板数据模型"""
    prompt_id: str
    name: str = ""
    description: str = ""
    version: str = "1.0.0"
    template: str = ""
    variables: List[Dict[str, Any]] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    versions: List[Dict[str, Any]] = field(default_factory=list)
    default_variant: str = ""
    variants: Dict[str, PromptVariant] = field(default_factory=dict)
    system: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PromptTemplate":
        """从字典创建PromptTemplate"""
        variants = {}
        for vname, vdata in data.get("variants", {}).items():
            variants[vname] = PromptVariant.from_dict(vdata)
            variants[vname].name = vname

        return cls(
            prompt_id=data.get("prompt_id", ""),
            name=data.get("name", ""),
            description=data.get("description", ""),
            version=data.get("version", "1.0.0"),
            template=data.get("template", ""),
            variables=data.get("variables", []),
            tags=data.get("tags", []),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
            versions=data.get("versions", []),
            default_variant=data.get("default_variant", ""),
            variants=variants,
            system=data.get("system", ""),
        )
