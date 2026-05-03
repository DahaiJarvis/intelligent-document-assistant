"""
Prompt模板数据模型 - 定义Prompt模板的结构和解析逻辑
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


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

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PromptTemplate":
        """从字典创建PromptTemplate"""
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
        )
