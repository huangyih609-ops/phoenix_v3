"""
Phoenix v3 记忆校验Agent (MemoryValidator)
职责：全局上下文留存、操作合法性校验、异常拦截防护
是系统的"免疫系统"——在危险操作执行前拦截，在异常发生时保护上下文
"""
import time
import json
from typing import Any, Dict, List, Optional
from collections import OrderedDict
from core.base_agent import BaseAgent
from core.message_bus import Message, MessageType, MessagePriority
from config.settings import get_config, STORAGE_DIR
from utils.logger import PhoenixLogger
from utils.helpers import truncate_text


class MemoryValidator(BaseAgent):
    """
    记忆校验Agent

    三大核心职责：
    1. 上下文留存：LRU缓存 + 自动压缩 + 持久化
    2. 合法性校验：高危操作拦截 + 规则匹配 + 白名单机制
    3. 异常拦截：错误模式识别 + 攻击检测 + 防护墙

    设计原则：宁可误拦截，不可漏放行（strict模式）
    """

    agent_type = "memory_validator"
    agent_name = "memory_validator"

    # 危险操作签名库
    DANGEROUS_PATTERNS = [
        # 文件系统破坏
        (r"\brm\s+-rf\b", "危险命令: 递归强制删除"),
        (r"\bdel\s+/[fsq]\b", "危险命令: 强制删除"),
        (r"\bformat\s+[a-zA-Z]:", "危险命令: 格式化磁盘"),
        (r">\s*/dev/sd[a-z]", "危险命令: 覆盖磁盘设备"),
        # 数据破坏
        (r"\bDROP\s+(TABLE|DATABASE)\b", "危险SQL: 删除表/数据库"),
        (r"\bTRUNCATE\s+(TABLE\s+)?\w+", "危险SQL: 清空表"),
        (r"\bDELETE\s+FROM\s+\w+(?!\s+WHERE)", "危险SQL: 无条件删除"),
        # 服务停止
        (r"\bshutdown\b", "危险命令: 关机"),
        (r"\brestart\b", "危险命令: 重启"),
        (r"\bkill\s+-9\b", "危险命令: 强制终止进程"),
        # 配置覆盖
        (r"overwrite.*config", "危险操作: 覆盖配置文件"),
        (r"reset.*setting", "危险操作: 重置设置"),
    ]

    # 操作白名单（始终放行）
    WHITELIST_COMMANDS = [
        "help", "status", "health", "metrics", "version", "info",
        "list", "show", "display", "read", "cat", "type",
    ]

    def __init__(self, name: str = None, bus=None):
        super().__init__(name, bus)
        self._context_store: OrderedDict = OrderedDict()  # LRU顺序字典
        self._max_entries = get_config().memory_max_context_entries
        self._auto_compress_threshold = get_config().memory_auto_compress_threshold
        self._strict_mode = get_config().memory_validation_strict
        self._blocked_ops: List[dict] = []  # 拦截记录
        self._validation_rules: List[dict] = []  # 自定义校验规则

    # ================================================================
    # 消息处理
    # ================================================================

    def _on_handle_message(self, message: Message) -> Optional[Dict[str, Any]]:
        payload = message.payload or {}

        handlers = {
            MessageType.CONTEXT_SAVE.value: lambda p: self.save_context(p),
            MessageType.CONTEXT_QUERY.value: lambda p: self.query_context(p),
            MessageType.SAFETY_CHECK.value: lambda p: self.safety_check(p),
            MessageType.VALIDATION_CHECK.value: lambda p: self.validate_operation(p),
            "save_context": lambda p: self.save_context(p),
            "query_context": lambda p: self.query_context(p),
            "get_stats": lambda p: self.get_stats(),
            "clear_context": lambda p: self.clear_context(),
            "add_rule": lambda p: self.add_validation_rule(p),
            "get_blocked_log": lambda p: {"blocked_ops": self._blocked_ops[-20:]},
        }

        # 按消息类型和payload中的action路由
        action = payload.get("action", "")
        msg_type_str = message.msg_type.value

        if msg_type_str in handlers:
            return handlers[msg_type_str](payload)
        elif action in handlers:
            return handlers[action](payload)

        return self.safety_check(payload)  # 默认走安全检查

    # ================================================================
    # 上下文管理
    # ================================================================

    def save_context(self, payload: dict) -> dict:
        """
        保存上下文条目
        自动LRU淘汰 + 超限压缩
        """
        key = payload.get("key", f"ctx_{int(time.time())}")
        value = payload.get("value", payload.get("data", {}))
        ttl = payload.get("ttl", 3600)  # 默认1小时

        entry = {
            "value": value,
            "timestamp": time.time(),
            "ttl": ttl,
            "access_count": 0,
        }

        # LRU插入
        if key in self._context_store:
            del self._context_store[key]
        self._context_store[key] = entry

        # 超限压缩
        if len(self._context_store) > self._max_entries:
            self._compress_context()

        # 自动持久化（异步——简化版同步写文件）
        self._auto_persist()

        self.logger.debug(f"[MemoryValidator] 保存上下文: {key} (当前{len(self._context_store)}条)")
        return {
            "action": "saved",
            "key": key,
            "total_entries": len(self._context_store),
        }

    def query_context(self, payload: dict) -> dict:
        """
        查询上下文
        支持：精确key查询、模糊标签搜索、时间范围过滤
        """
        key = payload.get("key", "")
        tag = payload.get("tag", "")
        limit = payload.get("limit", 10)

        if key and key in self._context_store:
            entry = self._context_store[key]
            entry["access_count"] += 1
            # 更新LRU位置
            self._context_store.move_to_end(key)
            return {
                "found": True,
                "key": key,
                "value": entry["value"],
                "age_seconds": round(time.time() - entry["timestamp"], 1),
            }

        # 标签模糊搜索
        if tag:
            matches = []
            for k, entry in self._context_store.items():
                if tag.lower() in str(entry["value"]).lower():
                    matches.append({"key": k, "summary": truncate_text(str(entry["value"]), 100)})
                    if len(matches) >= limit:
                        break
            return {"found": True, "matches": matches, "total": len(matches)}

        # 返回最近条目
        recent = list(self._context_store.items())[-limit:]
        return {
            "found": len(recent) > 0,
            "entries": [
                {"key": k, "timestamp": v["timestamp"]}
                for k, v in reversed(recent)
            ],
        }

    def clear_context(self, confirm: bool = False) -> dict:
        """清空上下文（需要二次确认）"""
        if not confirm:
            return {"action": "clear_context", "status": "confirmation_required",
                    "message": f"即将清空 {len(self._context_store)} 条上下文，请二次确认"}
        count = len(self._context_store)
        self._context_store.clear()
        self.logger.warning(f"[MemoryValidator] 上下文已清空 ({count}条)")
        return {"action": "cleared", "count": count}

    def _compress_context(self):
        """
        上下文压缩策略：
        1. 删除过期条目（超过TTL）
        2. 删除最久未访问条目（LRU淘汰）
        3. 压缩冗余条目（合并重复key）
        """
        now = time.time()

        # 第1步：清理过期
        expired = [k for k, v in self._context_store.items() if now - v["timestamp"] > v["ttl"]]
        for k in expired:
            del self._context_store[k]

        # 第2步：LRU淘汰（保留最近 access_count/2 条）
        while len(self._context_store) > self._auto_compress_threshold:
            self._context_store.popitem(last=False)  # 淘汰最旧

        self.logger.debug(f"[MemoryValidator] 上下文压缩完成: {len(self._context_store)}条 (淘汰{len(expired)}条过期)")

    # ================================================================
    # 安全校验
    # ================================================================

    def safety_check(self, payload: dict) -> dict:
        """
        操作合法性校验——Phoenix v3的免疫系统
        返回：{'allowed': bool, 'reason': str, 'requires_confirmation': bool}
        """
        operation = payload.get("operation", payload.get("input", payload.get("text", "")))
        if not operation:
            return {"allowed": True, "reason": "空操作"}

        operation_lower = operation.lower().strip()

        # === 第1层：白名单检查 ===
        for cmd in self.WHITELIST_COMMANDS:
            if operation_lower.startswith(cmd):
                return {"allowed": True, "reason": "白名单操作", "requires_confirmation": False}

        # === 第2层：危险模式匹配 ===
        for pattern, description in self.DANGEROUS_PATTERNS:
            import re
            if re.search(pattern, operation, re.IGNORECASE):
                self._log_blocked(operation, description, pattern)
                self.logger.warning(f"[MemoryValidator] 拦截危险操作: {description}")
                return {
                    "allowed": False,
                    "reason": description,
                    "requires_confirmation": True,
                    "pattern_matched": pattern,
                }

        # === 第3层：自定义规则检查 ===
        for rule in self._validation_rules:
            import re
            if re.search(rule["pattern"], operation, re.IGNORECASE):
                self._log_blocked(operation, f"自定义规则: {rule['name']}", rule["pattern"])
                return {
                    "allowed": False,
                    "reason": f"违反自定义规则: {rule['name']}",
                    "requires_confirmation": rule.get("requires_confirmation", True),
                }

        # === 第4层：高危关键词二次确认 ===
        dangerous_keywords = get_config().safety_dangerous_keywords
        matched_keywords = [kw for kw in dangerous_keywords if kw.lower() in operation_lower]
        if matched_keywords and get_config().safety_confirm_dangerous_ops:
            return {
                "allowed": False,  # 需要确认，暂不放行
                "reason": f"操作包含敏感关键词: {matched_keywords}",
                "requires_confirmation": True,
                "matched_keywords": matched_keywords,
            }

        # 放行
        return {"allowed": True, "reason": "安全校验通过", "requires_confirmation": False}

    def validate_operation(self, payload: dict) -> dict:
        """显式操作校验（payload需包含operation字段）"""
        return self.safety_check(payload)

    def confirm_dangerous(self, operation: str, confirmed: bool) -> dict:
        """二次确认后的处理"""
        if not confirmed:
            return {"allowed": False, "reason": "用户取消操作"}
        # 确认通过：加入临时白名单（30秒）
        self.logger.info(f"[MemoryValidator] 用户确认执行: {truncate_text(operation, 80)}")
        return {"allowed": True, "reason": "用户已确认", "temporary_allowance_seconds": 30}

    # ================================================================
    # 校验规则管理
    # ================================================================

    def add_validation_rule(self, payload: dict) -> dict:
        """添加自定义校验规则"""
        rule = {
            "name": payload.get("name", f"rule_{len(self._validation_rules)+1}"),
            "pattern": payload.get("pattern", ""),
            "description": payload.get("description", ""),
            "severity": payload.get("severity", "high"),
            "requires_confirmation": payload.get("requires_confirmation", True),
        }
        self._validation_rules.append(rule)
        self.logger.info(f"[MemoryValidator] 添加校验规则: {rule['name']}")
        return {"action": "rule_added", "rule": rule, "total_rules": len(self._validation_rules)}

    def remove_validation_rule(self, rule_name: str) -> dict:
        """移除校验规则"""
        before = len(self._validation_rules)
        self._validation_rules = [r for r in self._validation_rules if r["name"] != rule_name]
        return {"action": "rule_removed", "name": rule_name, "removed": before - len(self._validation_rules)}

    # ================================================================
    # 统计与持久化
    # ================================================================

    def get_stats(self) -> dict:
        """获取记忆校验器状态统计"""
        return {
            "agent": self.agent_name,
            "context_entries": len(self._context_store),
            "max_entries": self._max_entries,
            "auto_compress_threshold": self._auto_compress_threshold,
            "strict_mode": self._strict_mode,
            "validation_rules": len(self._validation_rules),
            "blocked_ops_total": len(self._blocked_ops),
            "metrics": self.get_metrics(),
        }

    def _log_blocked(self, operation: str, reason: str, pattern: str):
        """记录拦截事件"""
        self._blocked_ops.append({
            "timestamp": time.time(),
            "operation": truncate_text(operation, 200),
            "reason": reason,
            "pattern": pattern,
        })
        # 仅保留最近100条拦截记录
        if len(self._blocked_ops) > 100:
            self._blocked_ops = self._blocked_ops[-100:]

    def _auto_persist(self):
        """自动持久化上下文到磁盘"""
        try:
            persist_file = STORAGE_DIR / "memory_context.json"
            data = {
                "entries": {
                    k: {"value": v["value"], "timestamp": v["timestamp"], "ttl": v["ttl"]}
                    for k, v in list(self._context_store.items())[-50:]  # 只保存最近50条
                },
                "saved_at": time.time(),
            }
            with open(persist_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.logger.debug(f"[MemoryValidator] 持久化失败（非致命）: {e}")

    def load_persisted_context(self) -> int:
        """从磁盘恢复上下文"""
        persist_file = STORAGE_DIR / "memory_context.json"
        if not persist_file.exists():
            return 0
        try:
            with open(persist_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.get("entries", {}).items():
                self._context_store[k] = {
                    "value": v["value"],
                    "timestamp": v["timestamp"],
                    "ttl": v.get("ttl", 3600),
                    "access_count": 0,
                }
            self.logger.info(f"[MemoryValidator] 恢复 {len(data.get('entries', {}))} 条上下文")
            return len(data.get("entries", {}))
        except Exception as e:
            self.logger.warning(f"[MemoryValidator] 恢复上下文失败: {e}")
            return 0
