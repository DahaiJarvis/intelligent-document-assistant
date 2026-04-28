import hashlib
import re
from typing import Any, Optional


def generate_hash(content: str) -> str:
    """生成内容的SHA256哈希值，用于内容去重和增量更新检测"""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def sanitize_filename(filename: str) -> str:
    """清洗文件名，移除非法字符并限制长度，防止路径遍历攻击"""
    filename = re.sub(r'[^\w\s\-.]', '', filename.strip())
    return filename[:255] if filename else "unnamed"


def truncate_text(text: str, max_length: int = 500, suffix: str = "...") -> str:
    """截断文本到指定长度，超出部分用后缀替代"""
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def extract_file_extension(filename: str) -> Optional[str]:
    """从文件名中提取扩展名（小写），无扩展名返回None"""
    if "." not in filename:
        return None
    return filename.rsplit(".", 1)[-1].lower()


def is_allowed_file(filename: str, allowed_extensions: set) -> bool:
    """检查文件扩展名是否在允许列表中"""
    ext = extract_file_extension(filename)
    return ext in allowed_extensions if ext else False


def safe_int(value: Any, default: int = 0) -> int:
    """安全转换为整数，转换失败返回默认值"""
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def safe_float(value: Any, default: float = 0.0) -> float:
    """安全转换为浮点数，转换失败返回默认值"""
    try:
        return float(value)
    except (ValueError, TypeError):
        return default

