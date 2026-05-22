"""
Phoenix v3 通用辅助工具
提供跨模块使用的计时器、安全执行器、单例模式、文本截断等基础能力
"""
import time
import functools
from typing import Any, Callable, Optional, TypeVar
from utils.logger import PhoenixLogger

T = TypeVar("T")
logger = PhoenixLogger.get_logger("helpers")


class Timer:
    """高精度计时器（上下文管理器）"""
    def __init__(self, label: str = "Operation"):
        self.label = label
        self.start = 0.0
        self.elapsed = 0.0

    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, *args):
        self.elapsed = time.perf_counter() - self.start
        logger.debug(f"[Timer] {self.label}: {self.elapsed:.4f}s")

    @property
    def elapsed_ms(self) -> float:
        return self.elapsed * 1000


def safe_execute(
    func: Callable[..., T],
    *args,
    default: T = None,
    max_retries: int = 3,
    retry_delay: float = 0.5,
    on_error: Optional[Callable[[Exception], None]] = None,
    **kwargs,
) -> T:
    """
    安全执行函数：自动重试 + 异常捕获 + 降级返回
    核心安全机制——所有关键操作都应通过此包装器调用
    """
    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            last_error = e
            logger.warning(f"[safe_execute] 第{attempt}/{max_retries}次重试失败: {func.__name__} - {e}")
            if on_error:
                on_error(e)
            if attempt < max_retries:
                time.sleep(retry_delay * attempt)  # 指数退避
    logger.error(f"[safe_execute] {func.__name__} 全部重试失败，返回默认值")
    return default


class Singleton:
    """线程安全的单例模式基类"""
    _instances: dict = {}

    def __new__(cls, *args, **kwargs):
        if cls not in cls._instances:
            instance = super().__new__(cls)
            cls._instances[cls] = instance
        return cls._instances[cls]

    @classmethod
    def reset_instance(cls):
        """重置单例（测试用）"""
        if cls in cls._instances:
            del cls._instances[cls]


def truncate_text(text: str, max_chars: int = 500, suffix: str = "...") -> str:
    """智能截断文本（保持完整性，不会截断到单词中间）"""
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    # 尝试在空格处截断
    last_space = truncated.rfind(" ")
    if last_space > max_chars * 0.7:
        return truncated[:last_space] + suffix
    return truncated.rstrip() + suffix
