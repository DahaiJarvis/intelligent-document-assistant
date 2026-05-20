"""
通用工具函数模块

本模块提供项目通用的工具函数，包括哈希生成、文件名清洗、文本截断等。

函数列表：
- safe_get_env: 安全获取环境变量
- generate_hash: 生成SHA256哈希，用于内容去重和增量更新检测
- sanitize_filename: 清洗文件名，防止路径遍历攻击
- truncate_text: 截断文本到指定长度
- extract_file_extension: 提取文件扩展名
- is_allowed_file: 检查文件扩展名是否在允许列表中
- safe_int: 安全转换为整数
"""

import hashlib
import math
import os
import random
import re
import time
from typing import Any, Optional


def safe_get_env(key: str, default: str = "") -> str:
    """安全获取环境变量，不存在时返回默认值"""
    return os.environ.get(key, default)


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


def cooperative_sleep(seconds: float) -> None:
    """
    协作式非阻塞sleep

    优先使用eventlet/gevent的协程友好sleep，
    避免在Gunicorn worker中阻塞整个线程。
    如果不在协程环境中，回退到time.sleep。
    """
    if seconds <= 0:
        return

    try:
        import eventlet
        eventlet.sleep(seconds)
        return
    except (ImportError, Exception):
        pass

    try:
        import gevent
        gevent.sleep(seconds)
        return
    except (ImportError, Exception):
        pass

    time.sleep(seconds)


def exponential_backoff_with_jitter(
    attempt: int,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    jitter: bool = True,
) -> float:
    """
    计算带抖动的指数退避延迟

    Args:
        attempt: 当前重试次数（从0开始）
        base_delay: 基础延迟秒数
        max_delay: 最大延迟秒数
        jitter: 是否添加随机抖动

    Returns:
        延迟秒数
    """
    delay = min(base_delay * (2 ** attempt), max_delay)
    if jitter:
        delay = random.uniform(0, delay)
    return delay


def cosine_similarity(vec_a: list, vec_b: list) -> float:
    """
    计算两个向量的余弦相似度

    公式: cos(a, b) = (a . b) / (||a|| * ||b||)

    Args:
        vec_a: 向量A
        vec_b: 向量B

    Returns:
        余弦相似度，0.0-1.0之间，异常时返回0.0
    """
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return round(dot_product / (norm_a * norm_b), 4)


def get_prompt_manager():
    """
    获取PromptManager单例

    统一的PromptManager获取逻辑，避免在多个模块中重复实现。
    获取流程：
    1. 尝试获取已初始化的PromptManager实例
    2. 如果未初始化，则创建新实例
    3. 失败时返回None，使用硬编码模板

    Returns:
        PromptManager实例或None
    """
    try:
        from app.core.prompt_manager import PromptManager
        pm = PromptManager.get_instance()
        if pm is None:
            import os
            prompts_dir = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "prompts"
            )
            prompts_dir = os.path.normpath(prompts_dir)
            pm = PromptManager(prompts_dir=prompts_dir)
        return pm
    except Exception as e:
        from app.utils.logger import logger
        logger.warning("Failed to get PromptManager: %s", str(e))
        return None

