import hashlib
import re
from typing import Any, Optional


def generate_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def sanitize_filename(filename: str) -> str:
    filename = re.sub(r'[^\w\s\-.]', '', filename.strip())
    return filename[:255] if filename else "unnamed"


def truncate_text(text: str, max_length: int = 500, suffix: str = "...") -> str:
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def extract_file_extension(filename: str) -> Optional[str]:
    if "." not in filename:
        return None
    return filename.rsplit(".", 1)[-1].lower()


def is_allowed_file(filename: str, allowed_extensions: set) -> bool:
    ext = extract_file_extension(filename)
    return ext in allowed_extensions if ext else False


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (ValueError, TypeError):
        return default

