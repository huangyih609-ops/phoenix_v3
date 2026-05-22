"""
Phoenix v3 中枢调度Agent (Orchestrator)
职责：意图解析 → 任务拆解 → 智能路由分发 → 结果聚合 → 上下文管理
是整个三层架构的"大脑"，决定任务交给哪个专业Agent处理
"""
import time
import uuid
from typing import Any, Dict, List, Optional, Set
from dataclasses import dataclass, field
from enum import Enum

from core.base_agent import BaseAgent
from core.message_bus import Message, MessageType, MessagePriority
from core.intent_parser import IntentParser, Intent, IntentType
from utils.logger import PhoenixLogger
from utils.helpers import Timer, truncate_text


class TaskStatus(Enum):
    """子任务状态"""
    PENDING = "pending"
    DISPATCHED = "dispatched"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class SubTask:
    """子任务定义"""
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    description: str = ""
    intent_type: IntentType = IntentType.GENERAL
    assigned_agent: str = ""
    status: TaskStatus = TaskStatus.PENDING
    payload: dict = field(default_factory=dict)
    result: Any = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    priority: int = 1  # 1=最高


@dataclass
class TaskPlan:
    """任务执行计划"""
    plan_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    parent_intent: Optional[Intent] = None
    subtasks: List[SubTask] = field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    created_at: float = field(default_factory=time.time)
    context: dict = field(default_factory=dict)


class Orchestrator(BaseAgent):
    """
    中枢调度Agent
    工作流：
    1. 接收用户指令 → IntentParser解析意图
    2. 判断复杂度 → 简单任务直接路由 / 复杂任务拆解为子任务
    3. 子任务按优先级分发给专业Agent
    4. 收集结果、聚合、返回
    5. 更新全局上下文（通过MemoryValidator）
    """

    agent_type = "orchestrator"
    agent_name = "orchestrator"

    def __init__(self, name: str = None, bus=None):
        super().__init__(name, bus)
        self.intent_parser = IntentParser()
        self._active_plans: Dict[str, TaskPlan] = {}  # 活跃任务计划
        self._agent_registry: Dict[str, str] = {}  # agent_name → agent_type 注册表

    # ================================================================
    # 生命周期
    # ================================================================

    def start(self):
        """启动调度器：注册所有已知Agent"""
        super().start()
        # 订阅任务结果
        self._subscribe(MessageType.TASK_RESULT.value)
        self._subscribe(MessageType.TASK_ERROR.value)
        self.logger.info("[Orchestrator] 调度器已就绪，等待指令...")

    # ================================================================
    # 消息处理
    # ================================================================

    def _on_handle_message(self, message: Message) -> Optional[Dict[str, Any]]:
        """处理收到的消息"""
        msg_type = message.msg_type

        if msg_type == MessageType.ORCHESTRATE_TASK:
            # 新任务
            return self._handle_new_task(message.payload or {})
        elif msg_type == MessageType.TASK_RESULT:
            # 子任务完成
            return self._handle_task_result(message)
        elif msg_type == MessageType.TASK_ERROR:
            # 子任务失败
            return self._handle_task_error(message)
        elif msg_type == MessageType.STATUS_REPORT:
            # 状态查询
            return self.get_status_report()
        else:
            # 通用消息：当作新任务处理
            return self._handle_new_task(message.payload or {})

    # ================================================================
    # 任务处理主流程
    # ================================================================

    def _handle_new_task(self, payload: dict) -> dict:
        """
        处理新任务（核心入口）
        流程：解析意图 → 安全检查 → 任务规划 → 分发执行 → 结果聚合
        """
        user_input = payload.get("input", payload.get("text", ""))
        if not user_input:
            return self._error_response("输入为空")

        self.logger.info(f"[Orchestrator] 收到任务: {truncate_text(user_input, 80)}")

        with Timer("Orchestrator.task_processing"):

            # === 第1步：意图解析 ===
            intent = self.intent_parser.parse(user_input)

            # === 第2步：安全检查（高危操作交MemoryValidator确认） ===
            if intent.is_dangerous:
                self.logger.warning(f"[Orchestrator] 检测到高危操作，需要二次确认")
                return self._request_safety_check(intent)

            # === 第3步：任务规划 ===
            if intent.is_complex:
                # 复杂任务：拆解为子任务计划
                plan = self._create_task_plan(intent, payload)
                results = self._execute_plan(plan)
                return self._aggregate_results(plan, results)
            else:
                # 简单任务：直接路由到对应Agent
                result = self._route_direct(intent, payload)
                return result

    # ================================================================
    # 意图解析 & 路由
    # ================================================================

    def process_input(self, user_input: str) -> Intent:
        """解析用户输入（对外接口）"""
        return self.intent_parser.parse(user_input)

    def _route_direct(self, intent: Intent, payload: dict) -> dict:
        """直接路由：单一任务 → 对应专业Agent"""
        agent_name = intent.suggested_agent
        target = agent_name if agent_name != "orchestrator" else "broadcast"

        self.logger.info(f"[Orchestrator] 路由 {intent.intent_type.value} → {target} (置信度={intent.confidence})")

        message = Message(
            source=self.agent_name,
            target=target,
            msg_type=MessageType.AGENT_REQUEST,
            payload={
                **payload,
                "intent": intent.intent_type.value,
                "action": "handle",
            },
            priority=MessagePriority.HIGH,
        )

        results = self.bus.publish_and_dispatch(message)

        return {
            "agent": self.agent_name,
            "intent_type": intent.intent_type.value,
            "confidence": intent.confidence,
            "routed_to": target,
            "result": results[0] if results else None,
            "complexity": "simple",
        }

    # ================================================================
    # 复杂任务规划 & 拆解
    # ================================================================

    def _create_task_plan(self, intent: Intent, payload: dict) -> TaskPlan:
        """
        任务拆解策略：
        - 根据意图类型 + 实体信息，生成有序子任务列表
        - 支持依赖关系（当前简化版按顺序执行）
        """
        plan = TaskPlan(parent_intent=intent, context=payload)

        if intent.intent_type == IntentType.CODE_REFACTOR:
            # 代码重构：分析 → 建议 → 重构 → 验证
            plan.subtasks = [
                SubTask(description="代码质量分析", intent_type=IntentType.CODE_REFACTOR,
                        assigned_agent="code_agent", payload={"action": "analyze", **payload}, priority=1),
                SubTask(description="生成重构建议", intent_type=IntentType.CODE_REFACTOR,
                        assigned_agent="code_agent", payload={"action": "refactor_suggestions", **payload}, priority=1),
                SubTask(description="模块化计划", intent_type=IntentType.CODE_REFACTOR,
                        assigned_agent="code_agent", payload={"action": "modularize_plan", **payload}, priority=2),
            ]

        elif intent.intent_type == IntentType.BOT_OPERATION:
            # Bot运维：诊断 → 健康检查 → 修复
            plan.subtasks = [
                SubTask(description="错误诊断", intent_type=IntentType.BOT_OPERATION,
                        assigned_agent="bot_agent", payload={"action": "diagnose", **payload}, priority=1),
                SubTask(description="健康检查", intent_type=IntentType.BOT_OPERATION,
                        assigned_agent="bot_agent", payload={"action": "health_check", **payload}, priority=2),
            ]

        elif intent.intent_type == IntentType.TERMINAL_CONFIG:
            # 终端配置：分析 → 生成 → 校验
            plan.subtasks = [
                SubTask(description="配置分析", intent_type=IntentType.TERMINAL_CONFIG,
                        assigned_agent="terminal_agent", payload={"action": "analyze", **payload}, priority=1),
                SubTask(description="生成配置", intent_type=IntentType.TERMINAL_CONFIG,
                        assigned_agent="terminal_agent", payload={"action": "generate", **payload}, priority=1),
                SubTask(description="配置校验", intent_type=IntentType.TERMINAL_CONFIG,
                        assigned_agent="terminal_agent", payload={"action": "validate", **payload}, priority=2),
            ]

        elif intent.intent_type == IntentType.KNOWLEDGE_QA:
            # 知识问答：搜索 → 回答
            plan.subtasks = [
                SubTask(description="知识库检索", intent_type=IntentType.KNOWLEDGE_QA,
                        assigned_agent="knowledge_agent", payload={"action": "search", **payload}, priority=1),
                SubTask(description="答案合成", intent_type=IntentType.KNOWLEDGE_QA,
                        assigned_agent="knowledge_agent", payload={"action": "ask", "question": payload.get("input"), **payload}, priority=1),
            ]

        else:
            # 通用：简单路由
            plan.subtasks = [
                SubTask(description="通用处理", intent_type=IntentType.GENERAL,
                        assigned_agent="orchestrator", payload=payload, priority=1),
            ]

        self._active_plans[plan.plan_id] = plan
        self.logger.info(f"[Orchestrator] 创建计划 {plan.plan_id}: {len(plan.subtasks)}个子任务")
        return plan

    def _execute_plan(self, plan: TaskPlan) -> List[dict]:
        """按顺序执行任务计划中的所有子任务"""
        results = []
        plan.status = TaskStatus.IN_PROGRESS

        for subtask in plan.subtasks:
            if subtask.status == TaskStatus.CANCELLED:
                continue

            subtask.status = TaskStatus.DISPATCHED
            self.logger.debug(f"[Orchestrator] 分发子任务 {subtask.task_id}: {subtask.description} → {subtask.assigned_agent}")

            # 发送子任务到对应Agent
            msg = Message(
                source=self.agent_name,
                target=subtask.assigned_agent,
                msg_type=MessageType.AGENT_REQUEST,
                payload=subtask.payload,
                priority=MessagePriority.HIGH,
                correlation_id=plan.plan_id,
            )

            dispatch_results = self.bus.publish_and_dispatch(msg)

            if dispatch_results and dispatch_results[0]:
                subtask.result = dispatch_results[0]
                subtask.status = TaskStatus.COMPLETED
                subtask.completed_at = time.time()
                results.append({
                    "task_id": subtask.task_id,
                    "status": "completed",
                    "result": subtask.result,
                })
            else:
                subtask.status = TaskStatus.FAILED
                subtask.error = f"Agent {subtask.assigned_agent} 无响应"
                results.append({
                    "task_id": subtask.task_id,
                    "status": "failed",
                    "error": subtask.error,
                })

        plan.status = TaskStatus.COMPLETED
        # 清理已完成的计划（可选：保留用于回滚）
        del self._active_plans[plan.plan_id]
        return results

    # ================================================================
    # 结果处理
    # ================================================================

    def _handle_task_result(self, message: Message) -> dict:
        """处理子任务完成通知"""
        return {
            "msg_id": message.msg_id,
            "source": message.source,
            "result": message.payload,
            "status": "received",
        }

    def _handle_task_error(self, message: Message) -> dict:
        """处理子任务失败通知"""
        self.logger.error(f"[Orchestrator] 子任务失败: {message.source} - {message.payload}")
        return {
            "msg_id": message.msg_id,
            "source": message.source,
            "error": message.payload,
            "status": "logged",
        }

    def _aggregate_results(self, plan: TaskPlan, results: List[dict]) -> dict:
        """聚合所有子任务结果"""
        completed = sum(1 for r in results if r.get("status") == "completed")
        failed = sum(1 for r in results if r.get("status") == "failed")

        return {
            "agent": self.agent_name,
            "plan_id": plan.plan_id,
            "intent_type": plan.parent_intent.intent_type.value if plan.parent_intent else "unknown",
            "complexity": "complex",
            "subtasks_total": len(results),
            "subtasks_completed": completed,
            "subtasks_failed": failed,
            "results": [
                {
                    "task_id": r["task_id"],
                    "status": r["status"],
                    "summary": truncate_text(str(r.get("result", r.get("error", ""))), 200),
                }
                for r in results
            ],
        }

    # ================================================================
    # 安全检查
    # ================================================================

    def _request_safety_check(self, intent: Intent) -> dict:
        """请求MemoryValidator进行安全确认"""
        self.bus.publish(Message(
            source=self.agent_name,
            target="memory_validator",
            msg_type=MessageType.SAFETY_CHECK,
            payload={
                "intent": intent.intent_type.value,
                "raw_input": intent.raw_input,
                "keywords": intent.keywords,
                "needs_confirmation": True,
            },
            priority=MessagePriority.CRITICAL,
        ))

        return {
            "agent": self.agent_name,
            "status": "blocked",
            "reason": "高危操作需要二次确认",
            "message": f"检测到高危操作关键词: {intent.keywords}，已请求MemoryValidator确认",
        }

    # ================================================================
    # 状态与诊断
    # ================================================================

    def get_status_report(self) -> dict:
        """生成完整状态报告"""
        return {
            "agent": self.agent_name,
            "metrics": self.get_metrics(),
            "active_plans": len(self._active_plans),
            "intent_parser_context_size": len(self.intent_parser._context_history),
            "uptime": time.time() - (self.metrics.last_active if self.metrics.tasks_processed > 0 else time.time()),
        }

    def _error_response(self, reason: str) -> dict:
        return {"agent": self.agent_name, "status": "error", "reason": reason}
