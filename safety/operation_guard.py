"""
Phoenix v3 操作防护模块
职责：高危修改类操作二次确认，杜绝误删、配置重置、数据丢失问题
策略：操作分级 + 确认弹窗 + 冷却时间 + 操作审计日志
"""
import time
import re
from typing import Any, Dict, List, Optional, Callable
from dataclasses import dataclass, field
from enum import Enum
from config.settings import get_config
from utils.logger import PhoenixLogger

logger = PhoenixLogger.get_logger("guard")


class RiskLevel(Enum):
    """操作风险等级"""
    SAFE = 0      # 安全操作（读取、查询）
    LOW = 1       # 低风险（修改非关键配置）
    MEDIUM = 2    # 中等风险（修改关键配置）
    HIGH = 3      # 高风险（删除、格式化）
    CRITICAL = 4  # 极高风险（销毁数据、关闭服务）


@dataclass
class Operation:
    """操作定义"""
    name: str
    description: str = ""
    risk_level: RiskLevel = RiskLevel.SAFE
    requires_confirmation: bool = False
    confirmation_message: str = ""
    cooldown_seconds: int = 0  # 冷却时间（0=无需冷却）
    max_retries: int = 1  # 最大重试次数


@dataclass
class AuditEntry:
    """审计日志条目"""
    timestamp: float = field(default_factory=time.time)
    operation: str = ""
    risk_level: str = ""
    user_confirmed: bool = False
    result: str = ""
    details: str = ""


class OperationGuard:
    """
    操作防护守卫

    职责：
    - 操作分级分类
    - 高危操作二次确认
    - 冷却时间控制
    - 操作审计日志
    """

    # 内置操作风险等级库
    RISK_REGISTRY: Dict[str, Operation] = {
        # 安全操作
        "read": Operation("read", "读取数据", RiskLevel.SAFE),
        "list": Operation("list", "列出项目", RiskLevel.SAFE),
        "search": Operation("search", "搜索", RiskLevel.SAFE),
        "status": Operation("status", "查看状态", RiskLevel.SAFE),
        "help": Operation("help", "帮助信息", RiskLevel.SAFE),
        "version": Operation("version", "版本信息", RiskLevel.SAFE),

        # 低风险
        "config_edit": Operation("config_edit", "修改配置", RiskLevel.LOW, True, "确认修改配置项？"),
        "restart_service": Operation("restart_service", "重启服务", RiskLevel.LOW, True, "确认重启服务？(可能短暂中断)"),

        # 中等风险
        "update_module": Operation("update_module", "更新模块", RiskLevel.MEDIUM, True,
                                   "模块更新可能影响已有功能，确认继续？", cooldown_seconds=5),
        "install_package": Operation("install_package", "安装软件包", RiskLevel.MEDIUM, True,
                                     "确认安装新软件包？", cooldown_seconds=3),

        # 高风险
        "delete_file": Operation("delete_file", "删除文件", RiskLevel.HIGH, True,
                                 "⚠️ 此操作将永久删除文件，无法恢复！确认继续？", cooldown_seconds=10),
        "delete_dir": Operation("delete_dir", "删除目录", RiskLevel.HIGH, True,
                                "⚠️ 此操作将永久删除整个目录及其内容！确认继续？", cooldown_seconds=15),
        "overwrite_config": Operation("overwrite_config", "覆盖配置", RiskLevel.HIGH, True,
                                      "覆盖操作将替换现有配置，建议先备份。确认继续？", cooldown_seconds=8),
        "clear_data": Operation("clear_data", "清空数据", RiskLevel.HIGH, True,
                                "⚠️ 此操作将清空所有数据，操作不可逆！确认继续？", cooldown_seconds=20),
        "uninstall": Operation("uninstall", "卸载模块", RiskLevel.HIGH, True,
                               "卸载后将移除所有相关文件。确认继续？", cooldown_seconds=10),

        # 极高风险
        "format": Operation("format", "格式化", RiskLevel.CRITICAL, True,
                            "🚨 极高风险：格式化操作将销毁所有数据！此操作不可逆！请再次确认！",
                            cooldown_seconds=30),
        "drop_database": Operation("drop_database", "删除数据库", RiskLevel.CRITICAL, True,
                                   "🚨 极高风险：此操作将永久删除整个数据库！输入 'CONFIRM DELETE' 确认",
                                   cooldown_seconds=60),
        "shutdown_system": Operation("shutdown_system", "关闭系统", RiskLevel.CRITICAL, True,
                                     "确认关闭整个系统？所有正在进行的任务将终止！", cooldown_seconds=15),
        "reset_all": Operation("reset_all", "重置所有配置", RiskLevel.CRITICAL, True,
                               "🚨 此操作将重置所有配置到出厂默认值，所有自定义设置将丢失！确认继续？",
                               cooldown_seconds=30),
    }

    # 自动分类——根据操作文本推断风险等级
    RISK_PATTERNS = [
        (r"\b(delete|remove|rm|del)\b.*\b(file|dir|folder|config)\b", RiskLevel.HIGH),
        (r"\b(format|wipe|nuke|destroy)\b", RiskLevel.CRITICAL),
        (r"\b(reset|clear|purge)\b.*\b(all|everything|entire)\b", RiskLevel.CRITICAL),
        (r"\b(overwrite|replace)\b.*\b(config|setting|file)\b", RiskLevel.HIGH),
        (r"\b(kill|force\s+stop|terminate)\b", RiskLevel.HIGH),
        (r"\b(modify|update|change|edit)\b.*\b(config|setting)\b", RiskLevel.MEDIUM),
        (r"\b(install|uninstall|upgrade|downgrade)\b", RiskLevel.MEDIUM),
        (r"\b(restart|reload|refresh)\b", RiskLevel.LOW),
        (r"\b(read|view|show|list|display|get|fetch)\b", RiskLevel.SAFE),
    ]

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._audit_log: List[AuditEntry] = []
        self._last_confirmation_time: Dict[str, float] = {}  # 操作类型 → 最后确认时间
        self._confirmation_cache: Dict[str, bool] = {}  # 操作ID → 是否已确认

    # ================================================================
    # 操作注册 & 分类
    # ================================================================

    def register_operation(self, name: str, operation: Operation):
        """注册自定义操作"""
        self.RISK_REGISTRY[name] = operation
        logger.debug(f"[Guard] 注册操作: {name} (风险={operation.risk_level.name})")

    def classify_operation(self, operation_text: str) -> RiskLevel:
        """根据文本自动分类风险等级"""
        text_lower = operation_text.lower()
        for pattern, level in self.RISK_PATTERNS:
            if re.search(pattern, text_lower):
                return level
        return RiskLevel.SAFE  # 默认安全

    def get_risk_info(self, operation_name: str) -> Optional[Operation]:
        """获取操作风险信息"""
        return self.RISK_REGISTRY.get(operation_name)

    # ================================================================
    # 核心防护逻辑
    # ================================================================

    def guard(self, operation_name: str, auto_classify: bool = True,
              user_confirmed: bool = False, operation_context: str = "") -> Dict[str, Any]:
        """
        操作防护主入口

        返回：
        {
            'allowed': bool,          # 是否允许执行
            'requires_confirmation': bool,  # 是否需要确认
            'message': str,           # 提示信息
            'risk_level': str,        # 风险等级
        }
        """
        if not self.enabled:
            return {"allowed": True, "requires_confirmation": False, "message": "防护已禁用",
                    "risk_level": "unprotected"}

        # 获取操作定义
        op = self.RISK_REGISTRY.get(operation_name)

        if not op and auto_classify:
            # 自动分类
            risk = self.classify_operation(operation_context or operation_name)
            op = Operation(
                name=operation_name,
                description=operation_context,
                risk_level=risk,
                requires_confirmation=risk.value >= RiskLevel.MEDIUM.value,
                confirmation_message=f"此操作风险等级为 {risk.name}，确认继续？",
            )

        if not op:
            # 未知操作：默认放行
            return {"allowed": True, "requires_confirmation": False, "message": "未知操作，默认放行",
                    "risk_level": "unknown"}

        result = {
            "operation": op.name,
            "risk_level": op.risk_level.name,
            "requires_confirmation": op.requires_confirmation,
            "message": op.confirmation_message if op.requires_confirmation else "安全操作，无需确认",
        }

        # 安全操作直接放行
        if op.risk_level == RiskLevel.SAFE:
            result["allowed"] = True
            self._log_audit(operation_name, op.risk_level, True, "安全操作自动放行")
            return result

        # 需要确认的操作
        if op.requires_confirmation:
            if user_confirmed:
                # 检查冷却时间
                if op.cooldown_seconds > 0:
                    last_time = self._last_confirmation_time.get(operation_name, 0)
                    elapsed = time.time() - last_time
                    if elapsed < op.cooldown_seconds:
                        remaining = round(op.cooldown_seconds - elapsed, 1)
                        result["allowed"] = False
                        result["message"] = f"操作冷却中，请等待 {remaining} 秒后重试"
                        self._log_audit(operation_name, op.risk_level, False, f"冷却限制: 剩余{remaining}s")
                        return result

                # 用户已确认
                self._last_confirmation_time[operation_name] = time.time()
                result["allowed"] = True
                result["message"] = "用户已确认，操作已授权"
                self._log_audit(operation_name, op.risk_level, True, "用户确认通过")
            else:
                # 等待确认
                result["allowed"] = False
                result["message"] = op.confirmation_message
                self._log_audit(operation_name, op.risk_level, False, "等待用户确认")
        else:
            result["allowed"] = True
            self._log_audit(operation_name, op.risk_level, True, "无需确认操作放行")

        return result

    # ================================================================
    # 批量操作防护
    # ================================================================

    def guard_batch(self, operations: List[str]) -> Dict[str, Any]:
        """
        批量操作防护
        如果批量中包含高风险操作，整个批量都需要确认
        """
        highest_risk = RiskLevel.SAFE
        risky_ops = []

        for op_name in operations:
            op = self.RISK_REGISTRY.get(op_name)
            if op:
                if op.risk_level.value > highest_risk.value:
                    highest_risk = op.risk_level
                if op.requires_confirmation:
                    risky_ops.append(op.name)

        if not risky_ops:
            return {"allowed": True, "risk_level": highest_risk.name, "message": "安全批量操作"}

        return {
            "allowed": False,
            "risk_level": highest_risk.name,
            "requires_confirmation": True,
            "risky_operations": risky_ops,
            "message": f"批量操作包含 {len(risky_ops)} 个需要确认的操作: {', '.join(risky_ops)}",
        }

    # ================================================================
    # 审计日志
    # ================================================================

    def _log_audit(self, operation: str, risk_level: RiskLevel, confirmed: bool, details: str):
        entry = AuditEntry(
            operation=operation,
            risk_level=risk_level.name,
            user_confirmed=confirmed,
            result="ALLOWED" if confirmed else "BLOCKED",
            details=details,
        )
        self._audit_log.append(entry)
        if len(self._audit_log) > 500:
            self._audit_log = self._audit_log[-500:]

    def get_audit_log(self, limit: int = 50, risk_filter: Optional[str] = None) -> List[dict]:
        """获取审计日志"""
        log = self._audit_log
        if risk_filter:
            log = [e for e in log if e.risk_level == risk_filter.upper()]
        return [
            {
                "timestamp": e.timestamp,
                "operation": e.operation,
                "risk_level": e.risk_level,
                "confirmed": e.user_confirmed,
                "result": e.result,
                "details": e.details,
            }
            for e in log[-limit:]
        ]

    def clear_audit_log(self):
        """清空审计日志"""
        self._audit_log.clear()
        logger.info("[Guard] 审计日志已清空")

    def get_stats(self) -> dict:
        """获取防护统计"""
        total = len(self._audit_log)
        blocked = sum(1 for e in self._audit_log if e.result == "BLOCKED")
        by_level = {}
        for e in self._audit_log:
            by_level[e.risk_level] = by_level.get(e.risk_level, 0) + 1

        return {
            "total_operations": total,
            "blocked_operations": blocked,
            "block_rate": f"{(blocked / total * 100):.1f}%" if total > 0 else "0%",
            "by_risk_level": by_level,
        }
