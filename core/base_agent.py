"""
Phoenix v3 Agent 基类
所有Agent（中枢调度、专业集群、记忆校验）的共同祖先
提供：生命周期管理、消息总线接入、状态追踪、异常自愈、资源管理
"""
import time
import threading
from abc import ABC, abstractmethod
from enum import Enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from core.message_bus import MessageBus, Message, MessageType, MessagePriority, get_bus
from utils.logger import PhoenixLogger
from utils.helpers import safe_execute, Timer


class AgentStatus(Enum):
    """Agent运行状态"""
    INIT = "init"           # 初始化中
    IDLE = "idle"           # 空闲等待
    BUSY = "busy"           # 处理中
    ERROR = "error"         # 异常状态
    RECOVERING = "recovering"  # 自愈中
    STOPPED = "stopped"     # 已停止


@dataclass
class AgentMetrics:
    """Agent运行指标"""
    tasks_processed: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    total_processing_time_ms: float = 0.0
    last_active: float = field(default_factory=time.time)
    error_count: int = 0
    recovery_count: int = 0

    @property
    def success_rate(self) -> float:
        if self.tasks_processed == 0:
            return 100.0
        return (self.tasks_succeeded / self.tasks_processed) * 100

    @property
    def avg_time_ms(self) -> float:
        if self.tasks_processed == 0:
            return 0.0
        return self.total_processing_time_ms / self.tasks_processed


class BaseAgent(ABC):
    """
    Agent基类——所有Agent的公共祖先

    子类必须实现：
    - _on_handle_message(): 消息处理逻辑
    - agent_type: 类属性，Agent类型标识
    """

    agent_type: str = "base"
    agent_name: str = "BaseAgent"

    def __init__(self, name: Optional[str] = None, bus: Optional[MessageBus] = None):
        self.agent_name = name or self.__class__.agent_name
        self.bus = bus or get_bus()
        self.logger = PhoenixLogger.get_logger(f"agent.{self.agent_name}")
        self.status = AgentStatus.INIT
        self.metrics = AgentMetrics()
        self._lock = threading.Lock()
        self._subscribed_topics: List[str] = []

    # ================================================================
    # 生命周期
    # ================================================================

    def start(self):
        """启动Agent：注册消息订阅、发送心跳"""
        self.status = AgentStatus.IDLE
        # 默认订阅：自身名称 + agent_type
        self._subscribe(self.agent_name)
        self._subscribe(self.agent_type)
        # 发送上线心跳
        self._send_heartbeat("online")
        self.logger.info(f"[{self.agent_name}] Agent启动完成 (type={self.agent_type})")

    def stop(self):
        """停止Agent：取消订阅、清理资源"""
        self.status = AgentStatus.STOPPED
        for topic in self._subscribed_topics:
            self.bus.unsubscribe(topic, self._handle_message)
        self._subscribed_topics.clear()
        self._send_heartbeat("offline")
        self.logger.info(f"[{self.agent_name}] Agent已停止")

    # ================================================================
    # 消息处理
    # ================================================================

    def _subscribe(self, topic: str):
        """订阅消息主题"""
        self.bus.subscribe(topic, self._handle_message)
        self._subscribed_topics.append(topic)

    def _handle_message(self, message: Message):
        """
        消息处理入口（消息总线回调）
        集成：状态管理 + 计时 + 异常自愈 + 指标记录
        """
        if self.status == AgentStatus.STOPPED:
            return None

        # 过滤：非广播且不是发给自己的消息
        if message.target != "broadcast" and message.target != self.agent_name and message.target != self.agent_type:
            return None

        with self._lock:
            self.status = AgentStatus.BUSY
            self.metrics.last_active = time.time()

        try:
            with Timer(f"{self.agent_name}.handle") as timer:
                result = self._on_handle_message(message)
            elapsed = timer.elapsed_ms

            with self._lock:
                self.metrics.tasks_processed += 1
                self.metrics.tasks_succeeded += 1
                self.metrics.total_processing_time_ms += elapsed
                self.status = AgentStatus.IDLE

            return result

        except Exception as e:
            with self._lock:
                self.metrics.tasks_processed += 1
                self.metrics.tasks_failed += 1
                self.metrics.error_count += 1
                self.status = AgentStatus.ERROR

            self.logger.error(f"[{self.agent_name}] 处理消息失败: {e}", exc_info=True)

            # 尝试自愈
            recovery_result = self._attempt_recovery(e, message)
            if recovery_result:
                with self._lock:
                    self.metrics.recovery_count += 1
                    self.status = AgentStatus.IDLE
                return recovery_result

            return None

    @abstractmethod
    def _on_handle_message(self, message: Message) -> Any:
        """
        实际消息处理逻辑（子类实现）
        返回处理结果（会被收集到bus.dispatch的返回值中）
        """
        ...

    # ================================================================
    # 异常自愈
    # ================================================================

    def _attempt_recovery(self, error: Exception, context: Message) -> Optional[Any]:
        """
        异常自愈机制
        策略：重试（带退避）→ 状态恢复 → 降级处理
        子类可覆写以实现自定义恢复逻辑
        """
        self.logger.warning(f"[{self.agent_name}] 尝试自愈... 错误: {error}")

        # 策略1：重试一次
        try:
            time.sleep(0.5)
            return self._on_handle_message(context)
        except Exception as retry_error:
            self.logger.error(f"[{self.agent_name}] 自愈重试失败: {retry_error}")

        # 策略2：恢复状态
        self.status = AgentStatus.IDLE
        return None

    # ================================================================
    # 通信辅助
    # ================================================================

    def send_message(self, target: str, msg_type: MessageType, payload: Any,
                     priority: MessagePriority = MessagePriority.NORMAL) -> Message:
        """发送消息给指定目标"""
        msg = Message(
            source=self.agent_name,
            target=target,
            msg_type=msg_type,
            payload=payload,
            priority=priority,
        )
        self.bus.publish(msg)
        self.logger.debug(f"[{self.agent_name}] -> {target}: {msg_type.value}")
        return msg

    def broadcast(self, msg_type: MessageType, payload: Any,
                  priority: MessagePriority = MessagePriority.NORMAL) -> Message:
        """广播消息到所有Agent"""
        return self.send_message("broadcast", msg_type, payload, priority)

    def _send_heartbeat(self, status: str):
        """发送心跳消息"""
        self.bus.publish(Message(
            source=self.agent_name,
            target="broadcast",
            msg_type=MessageType.HEARTBEAT,
            payload={"status": status, "agent_type": self.agent_type},
            priority=MessagePriority.LOW,
            ttl=10,
        ))

    # ================================================================
    # 状态与指标
    # ================================================================

    def get_metrics(self) -> dict:
        """导出运行指标"""
        return {
            "agent": self.agent_name,
            "type": self.agent_type,
            "status": self.status.value,
            "tasks_processed": self.metrics.tasks_processed,
            "success_rate": round(self.metrics.success_rate, 1),
            "avg_time_ms": round(self.metrics.avg_time_ms, 1),
            "error_count": self.metrics.error_count,
            "recovery_count": self.metrics.recovery_count,
        }

    def is_available(self) -> bool:
        """Agent是否可用（不在停止/错误状态）"""
        return self.status not in (AgentStatus.STOPPED, AgentStatus.ERROR)

    def __repr__(self):
        return f"<{self.agent_name}({self.agent_type}) [{self.status.value}]>"
