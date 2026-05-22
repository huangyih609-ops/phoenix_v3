"""
Phoenix v3 消息总线 - Agent间通信核心枢纽
采用发布/订阅模式，支持异步非阻塞、消息路由、过期清理、优先级队列
"""
import time
import uuid
import threading
from enum import Enum
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set
from collections import defaultdict
from utils.logger import PhoenixLogger
from config.settings import get_config

logger = PhoenixLogger.get_logger("message_bus")


class MessagePriority(Enum):
    """消息优先级"""
    CRITICAL = 0  # 系统级紧急消息
    HIGH = 1      # 高优先级（调度指令）
    NORMAL = 2    # 常规消息
    LOW = 3       # 低优先级（日志、状态同步）


class MessageType(Enum):
    """消息类型枚举"""
    # 调度类
    ORCHESTRATE_TASK = "orchestrate_task"
    TASK_RESULT = "task_result"
    TASK_ERROR = "task_error"
    # Agent间通信
    AGENT_REQUEST = "agent_request"
    AGENT_RESPONSE = "agent_response"
    # 安全类
    SAFETY_CHECK = "safety_check"
    BACKUP_TRIGGER = "backup_trigger"
    ROLLBACK_REQUEST = "rollback_request"
    # 状态类
    HEARTBEAT = "heartbeat"
    STATUS_REPORT = "status_report"
    # 记忆类
    CONTEXT_SAVE = "context_save"
    CONTEXT_QUERY = "context_query"
    VALIDATION_CHECK = "validation_check"


@dataclass
class Message:
    """消息实体"""
    msg_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    msg_type: MessageType = MessageType.AGENT_REQUEST
    source: str = "unknown"       # 发送方Agent名称
    target: str = "broadcast"     # 目标Agent（broadcast=广播）
    payload: Any = None            # 消息载荷
    priority: MessagePriority = MessagePriority.NORMAL
    timestamp: float = field(default_factory=time.time)
    correlation_id: Optional[str] = None  # 关联ID（用于请求-响应匹配）
    ttl: int = 300                 # 生存时间（秒）

    def is_expired(self) -> bool:
        return (time.time() - self.timestamp) > self.ttl

    def to_dict(self) -> dict:
        return {
            "msg_id": self.msg_id,
            "msg_type": self.msg_type.value,
            "source": self.source,
            "target": self.target,
            "priority": self.priority.value,
            "timestamp": self.timestamp,
        }


class MessageBus:
    """
    Phoenix v3 消息总线（单例）
    职责：Agent间消息路由、订阅管理、消息分发、过期清理
    设计：发布/订阅 + 优先级队列，线程安全
    """

    def __init__(self):
        self._subscribers: Dict[str, List[Callable]] = defaultdict(list)
        self._message_queue: List[Message] = []
        self._lock = threading.Lock()
        self._running = False
        self._max_queue = get_config().bus_max_queue_size
        self._ttl = get_config().bus_message_ttl_seconds
        self._cleanup_thread: Optional[threading.Thread] = None

    # ================================================================
    # 订阅管理
    # ================================================================

    def subscribe(self, topic: str, callback: Callable[[Message], None]):
        """订阅消息主题（Agent注册监听）"""
        with self._lock:
            if callback not in self._subscribers[topic]:
                self._subscribers[topic].append(callback)
                logger.debug(f"[Bus] {topic} 新增订阅者: {callback.__name__}")

    def unsubscribe(self, topic: str, callback: Callable[[Message], None]):
        """取消订阅"""
        with self._lock:
            if callback in self._subscribers[topic]:
                self._subscribers[topic].remove(callback)
                logger.debug(f"[Bus] {topic} 移除订阅者: {callback.__name__}")

    def get_subscribers(self, topic: str) -> List[Callable]:
        """获取主题的所有订阅者"""
        return self._subscribers.get(topic, [])

    # ================================================================
    # 消息发布与分发
    # ================================================================

    def publish(self, message: Message):
        """
        发布消息到总线
        自动设置TTL、校验队列上限
        """
        if not message.ttl:
            message.ttl = self._ttl
        message.timestamp = time.time()

        with self._lock:
            # 队列上限保护：超过上限则丢弃最低优先级旧消息
            if len(self._message_queue) >= self._max_queue:
                removed = self._evict_lowest_priority()
                logger.warning(f"[Bus] 队列已满，淘汰消息: {removed.msg_id if removed else 'none'}")

            self._message_queue.append(message)
            self._message_queue.sort(key=lambda m: m.priority.value)

    def publish_and_dispatch(self, message: Message) -> List[Any]:
        """发布消息并立即分发给匹配的订阅者（同步模式）"""
        self.publish(message)
        return self.dispatch(message)

    def dispatch(self, message: Message) -> List[Any]:
        """
        分发消息给匹配的订阅者
        匹配规则：target == subscriber_topic 或 target == 'broadcast'
        """
        results = []
        target = message.target
        msg_type = message.msg_type.value

        # 精确匹配 target
        subscribers = self.get_subscribers(target)
        # 也匹配消息类型（作为topic）
        type_subscribers = self.get_subscribers(msg_type)
        # 广播订阅者
        broadcast_subscribers = self.get_subscribers("broadcast") if target == "broadcast" else []

        all_subscribers = list(set(subscribers + type_subscribers + broadcast_subscribers))

        for callback in all_subscribers:
            try:
                result = callback(message)
                if result is not None:
                    results.append(result)
            except Exception as e:
                logger.error(f"[Bus] 分发消息 {message.msg_id} 到 {callback.__name__} 失败: {e}")

        return results

    # ================================================================
    # 队列管理
    # ================================================================

    def _evict_lowest_priority(self) -> Optional[Message]:
        """淘汰最低优先级消息（队列满时调用）"""
        if not self._message_queue:
            return None
        # 找最低优先级且已过期的消息
        for msg in sorted(self._message_queue, key=lambda m: (m.priority.value, m.timestamp), reverse=True):
            if msg.priority in (MessagePriority.LOW, MessagePriority.NORMAL) or msg.is_expired():
                self._message_queue.remove(msg)
                return msg
        # 没有可淘汰的，删除最早的NORMAL消息
        for msg in sorted(self._message_queue, key=lambda m: m.timestamp):
            if msg.priority == MessagePriority.NORMAL:
                self._message_queue.remove(msg)
                return msg
        return None

    def cleanup_expired(self) -> int:
        """清理过期消息，返回清理数量"""
        with self._lock:
            before = len(self._message_queue)
            self._message_queue = [m for m in self._message_queue if not m.is_expired()]
            after = len(self._message_queue)
            removed = before - after
            if removed > 0:
                logger.debug(f"[Bus] 清理了 {removed} 条过期消息，当前队列 {after}/{self._max_queue}")
            return removed

    def queue_size(self) -> int:
        """当前队列消息数"""
        return len(self._message_queue)

    # ================================================================
    # 生命周期
    # ================================================================

    def start(self):
        """启动消息总线（启动后台清理线程）"""
        self._running = True
        self._cleanup_thread = threading.Thread(target=self._cleanup_loop, daemon=True, name="BusCleanup")
        self._cleanup_thread.start()
        logger.info("[Bus] 消息总线已启动")

    def stop(self):
        """停止消息总线"""
        self._running = False
        if self._cleanup_thread:
            self._cleanup_thread.join(timeout=5)
        logger.info("[Bus] 消息总线已停止")

    def _cleanup_loop(self):
        """后台定期清理过期消息（每60秒）"""
        while self._running:
            time.sleep(60)
            self.cleanup_expired()

    def reset(self):
        """重置总线状态（测试用）"""
        with self._lock:
            self._subscribers.clear()
            self._message_queue.clear()


# ============================================================
# 全局单例
# ============================================================
_bus_instance: Optional[MessageBus] = None


def get_bus() -> MessageBus:
    """获取全局消息总线单例"""
    global _bus_instance
    if _bus_instance is None:
        _bus_instance = MessageBus()
    return _bus_instance
