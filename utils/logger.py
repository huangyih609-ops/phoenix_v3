"""
Phoenix v3 统一日志模块
支持控制台+文件双输出，自动轮转，模块级日志隔离
"""
import logging
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler
from config.settings import LOGS_DIR, get_config


class PhoenixLogger:
    """Phoenix统一日志管理器"""

    _instances: dict = {}  # 模块级日志实例缓存

    @classmethod
    def get_logger(cls, module_name: str) -> logging.Logger:
        """获取模块专用日志器（自动缓存，避免重复创建）"""
        if module_name in cls._instances:
            return cls._instances[module_name]

        cfg = get_config()
        logger = logging.getLogger(f"phoenix.{module_name}")
        logger.setLevel(getattr(logging, cfg.log_level.upper(), logging.INFO))
        logger.propagate = False  # 避免重复输出

        # 避免重复添加handler
        if not logger.handlers:
            # 控制台handler
            console = logging.StreamHandler(sys.stdout)
            console.setFormatter(logging.Formatter(cfg.log_format))
            logger.addHandler(console)

            # 文件handler（自动轮转）
            log_file = LOGS_DIR / f"phoenix_{module_name}.log"
            file_handler = RotatingFileHandler(
                str(log_file),
                maxBytes=cfg.log_max_file_size_mb * 1024 * 1024,
                backupCount=cfg.log_backup_count,
                encoding="utf-8",
            )
            file_handler.setFormatter(logging.Formatter(cfg.log_format))
            logger.addHandler(file_handler)

        cls._instances[module_name] = logger
        return logger

    @classmethod
    def flush_all(cls):
        """刷新所有日志处理器"""
        for logger in cls._instances.values():
            for handler in logger.handlers:
                handler.flush()
