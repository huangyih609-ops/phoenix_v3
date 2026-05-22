"""
Phoenix v3 全局配置中心
统一管理所有模块的运行参数，支持从环境变量和配置文件加载
"""
import os
import yaml
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Dict, Any


# ============================================================
# 项目根目录
# ============================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKUPS_DIR = PROJECT_ROOT / "backups"
LOGS_DIR = PROJECT_ROOT / "logs"
STORAGE_DIR = PROJECT_ROOT / "storage" / "data"

# 确保关键目录存在
for d in [BACKUPS_DIR, LOGS_DIR, STORAGE_DIR]:
    d.mkdir(parents=True, exist_ok=True)


@dataclass
class AgentConfig:
    """单个Agent配置"""
    name: str
    enabled: bool = True
    max_retries: int = 3
    timeout_seconds: int = 30
    priority: int = 1  # 1=最高, 5=最低


@dataclass
class PhoenixConfig:
    """Phoenix v3 全局配置"""

    # === 项目信息 ===
    version: str = "3.0.0"
    name: str = "Phoenix v3 - 三层多智能体融合架构"

    # === 中枢调度 ===
    orchestrator_max_workers: int = 4
    orchestrator_task_timeout: int = 120
    orchestrator_max_context_tokens: int = 32000

    # === 记忆校验 ===
    memory_max_context_entries: int = 100
    memory_validation_strict: bool = True
    memory_auto_compress_threshold: int = 50  # 条目数阈值，超限自动压缩

    # === 消息总线 ===
    bus_max_queue_size: int = 1000
    bus_message_ttl_seconds: int = 300  # 消息过期时间
    bus_enable_encryption: bool = False  # 内部通信加密（默认关闭，高安全场景开启）

    # === 安全模块 ===
    safety_backup_enabled: bool = True
    safety_backup_max_versions: int = 20  # 最多保留版本数
    safety_rollback_enabled: bool = True
    safety_confirm_dangerous_ops: bool = True  # 高危操作二次确认
    safety_dangerous_keywords: list = field(default_factory=lambda: [
        "delete", "remove", "drop", "truncate", "format", "reset",
        "rm -rf", "shutdown", "restart", "kill", "overwrite"
    ])

    # === Agent集群配置 ===
    agents: Dict[str, AgentConfig] = field(default_factory=lambda: {
        "terminal": AgentConfig(name="终端配置Agent", priority=2),
        "bot": AgentConfig(name="机器人运维Agent", priority=1),
        "code": AgentConfig(name="代码重构Agent", priority=2),
        "knowledge": AgentConfig(name="知识库检索Agent", priority=3),
    })

    # === 日志 ===
    log_level: str = "INFO"
    log_format: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    log_max_file_size_mb: int = 10
    log_backup_count: int = 5

    @classmethod
    def from_yaml(cls, path: Optional[Path] = None) -> "PhoenixConfig":
        """从YAML配置文件加载（合并环境变量覆盖）"""
        cfg = cls()
        if path and path.exists():
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            for key, val in data.items():
                if hasattr(cfg, key):
                    setattr(cfg, key, val)
        # 环境变量覆盖（前缀 PHOENIX_）
        for field_name in cls.__dataclass_fields__:
            env_key = f"PHOENIX_{field_name.upper()}"
            if env_key in os.environ:
                setattr(cfg, field_name, type(getattr(cfg, field_name))(os.environ[env_key]))
        return cfg

    def to_dict(self) -> Dict[str, Any]:
        """导出为字典（用于序列化/备份）"""
        d = {}
        for f in self.__dataclass_fields__:
            val = getattr(self, f)
            if isinstance(val, dict):
                val = {k: v.__dict__ if hasattr(v, "__dict__") else v for k, v in val.items()}
            d[f] = val
        return d


# ============================================================
# 全局单例
# ============================================================
_global_config: Optional[PhoenixConfig] = None


def get_config() -> PhoenixConfig:
    """获取全局配置单例"""
    global _global_config
    if _global_config is None:
        config_path = PROJECT_ROOT / "config" / "agent_config.yaml"
        _global_config = PhoenixConfig.from_yaml(config_path)
    return _global_config


def reset_config():
    """重置全局配置（测试用）"""
    global _global_config
    _global_config = None
