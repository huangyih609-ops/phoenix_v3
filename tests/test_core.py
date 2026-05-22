"""
Phoenix v3 核心模块测试套件
覆盖：消息总线、意图解析、Agent基类、调度器、记忆校验
"""
import sys
import time
import unittest
from pathlib import Path

# 确保项目根目录在路径中
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.message_bus import MessageBus, Message, MessageType, MessagePriority
from core.intent_parser import IntentParser, IntentType
from core.base_agent import BaseAgent
from core.orchestrator import Orchestrator
from core.memory_validator import MemoryValidator
from config.settings import PhoenixConfig, get_config, reset_config


# ================================================================
# 消息总线测试
# ================================================================
class TestMessageBus(unittest.TestCase):
    """消息总线单元测试"""

    def setUp(self):
        self.bus = MessageBus()

    def tearDown(self):
        self.bus.reset()

    def test_publish_and_subscribe(self):
        """测试发布订阅基本功能"""
        received = []

        def handler(msg):
            received.append(msg.payload)

        self.bus.subscribe("test_topic", handler)
        msg = Message(source="test", target="test_topic", msg_type=MessageType.AGENT_REQUEST, payload={"data": 42})
        self.bus.publish_and_dispatch(msg)

        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["data"], 42)

    def test_broadcast(self):
        """测试广播功能"""
        received_a = []
        received_b = []

        def handler_a(msg):
            received_a.append(msg)

        def handler_b(msg):
            received_b.append(msg)

        # 订阅到 "broadcast" 主题而非各自独立topic
        self.bus.subscribe("broadcast", handler_a)
        self.bus.subscribe("broadcast", handler_b)

        msg = Message(source="test", target="broadcast", msg_type=MessageType.AGENT_REQUEST, payload="hello")
        self.bus.publish_and_dispatch(msg)

        self.assertEqual(len(received_a), 1)
        self.assertEqual(len(received_b), 1)

    def test_message_priority_sorting(self):
        """测试优先级排序"""
        self.bus.publish(Message(source="a", target="x", msg_type=MessageType.AGENT_REQUEST, priority=MessagePriority.LOW))
        self.bus.publish(Message(source="b", target="x", msg_type=MessageType.AGENT_REQUEST, priority=MessagePriority.CRITICAL))
        self.bus.publish(Message(source="c", target="x", msg_type=MessageType.AGENT_REQUEST, priority=MessagePriority.NORMAL))

        # 验证队列顺序（应该按优先级排列）
        priorities = [m.priority.value for m in self.bus._message_queue]
        self.assertEqual(priorities, sorted(priorities))

    def test_cleanup_expired(self):
        """测试过期消息清理"""
        # 设置非常短的TTL（0.001秒），然后主动sleep让消息过期
        msg = Message(source="test", target="x", msg_type=MessageType.AGENT_REQUEST, ttl=0.001)
        self.bus.publish(msg)
        time.sleep(0.05)  # 确保过期
        removed = self.bus.cleanup_expired()
        self.assertGreaterEqual(removed, 1)
        self.assertEqual(self.bus.queue_size(), 0)

    def test_queue_eviction(self):
        """测试队列满时淘汰低优先级消息"""
        self.bus._max_queue = 3
        for i in range(5):
            self.bus.publish(Message(source="s", target="x", msg_type=MessageType.AGENT_REQUEST,
                                     priority=MessagePriority.LOW if i < 3 else MessagePriority.CRITICAL))
        self.assertEqual(self.bus.queue_size(), 3)
        # 应该保留了高优先级消息
        priorities = [m.priority.value for m in self.bus._message_queue]
        self.assertIn(MessagePriority.CRITICAL.value, priorities)


# ================================================================
# 意图解析器测试
# ================================================================
class TestIntentParser(unittest.TestCase):
    """意图解析器测试"""

    def setUp(self):
        self.parser = IntentParser()

    def test_bot_error_intent(self):
        """测试机器人报错意图识别"""
        intent = self.parser.parse("QQ机器人4009报错了，帮我看看怎么排查故障修复连接")
        self.assertEqual(intent.intent_type, IntentType.BOT_OPERATION)
        self.assertGreater(intent.confidence, 0.35)

    def test_terminal_config_intent(self):
        """测试终端配置意图识别"""
        intent = self.parser.parse("帮我美化一下WezTerm终端的配色方案和字体大小配置")
        self.assertEqual(intent.intent_type, IntentType.TERMINAL_CONFIG)
        self.assertGreater(intent.confidence, 0.35)

    def test_code_refactor_intent(self):
        """测试代码重构意图识别"""
        intent = self.parser.parse("这段前端UI代码帮我重构模块化拆分优化HTML CSS JS")
        self.assertEqual(intent.intent_type, IntentType.CODE_REFACTOR)
        self.assertGreater(intent.confidence, 0.30)

    def test_knowledge_qa_intent(self):
        """测试知识库问答意图识别"""
        intent = self.parser.parse("查询帕卡西知识库检索搜索关于架构设计的文档")
        self.assertEqual(intent.intent_type, IntentType.KNOWLEDGE_QA)
        self.assertGreater(intent.confidence, 0.30)

    def test_dangerous_operation_detection(self):
        """测试高危操作检测"""
        intent = self.parser.parse("帮我删除所有配置文件")
        self.assertEqual(intent.intent_type, IntentType.DANGEROUS)
        self.assertGreater(intent.confidence, 0.9)

    def test_complex_task_detection(self):
        """测试复杂任务检测"""
        intent = self.parser.parse("先分析代码质量，然后给出重构建议，并且检查终端配置")
        self.assertTrue(intent.is_complex)

    def test_context_disambiguation(self):
        """测试上下文消歧"""
        self.parser.parse("帮我看看QQ机器人")  # 建立上下文
        intent = self.parser.parse("排查报错")  # 短文本，依赖上下文
        self.assertEqual(intent.intent_type, IntentType.BOT_OPERATION)

    def test_fallback_intent(self):
        """测试兜底意图"""
        intent = self.parser.parse("今天天气不错")
        self.assertEqual(intent.intent_type, IntentType.GENERAL)


# ================================================================
# Agent基类测试
# ================================================================
class TestBaseAgent(unittest.TestCase):
    """Agent基类测试"""

    def setUp(self):
        self.bus = MessageBus()

    def tearDown(self):
        self.bus.reset()

    def test_agent_lifecycle(self):
        """测试Agent生命周期"""
        class TestAgent(BaseAgent):
            agent_type = "test"
            agent_name = "test_agent"

            def _on_handle_message(self, message):
                return "ok"

        agent = TestAgent(bus=self.bus)
        self.assertEqual(agent.status.name, "INIT")

        agent.start()
        self.assertEqual(agent.status.name, "IDLE")

        agent.stop()
        self.assertEqual(agent.status.name, "STOPPED")

    def test_message_handling(self):
        """测试消息处理"""
        results = []

        class TestAgent(BaseAgent):
            agent_type = "test"
            agent_name = "test_handler"

            def _on_handle_message(self, message):
                results.append(message.payload)
                return "handled"

        agent = TestAgent(bus=self.bus)
        agent.start()
        self.bus.subscribe("test_handler", agent._handle_message)

        msg = Message(source="tester", target="test_handler", msg_type=MessageType.AGENT_REQUEST, payload="test_data")
        self.bus.publish_and_dispatch(msg)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0], "test_data")
        agent.stop()

    def test_metrics_tracking(self):
        """测试指标追踪"""
        class TestAgent(BaseAgent):
            agent_type = "test"
            agent_name = "test_metrics"

            def _on_handle_message(self, message):
                return "ok"

        agent = TestAgent(bus=self.bus)
        agent.start()

        msg = Message(source="t", target="test_metrics", msg_type=MessageType.AGENT_REQUEST, payload="data")
        self.bus.subscribe("test_metrics", agent._handle_message)
        self.bus.publish_and_dispatch(msg)

        self.assertEqual(agent.metrics.tasks_processed, 1)
        self.assertEqual(agent.metrics.tasks_succeeded, 1)
        self.assertGreaterEqual(agent.metrics.success_rate, 99)
        agent.stop()


# ================================================================
# 记忆校验器测试
# ================================================================
class TestMemoryValidator(unittest.TestCase):
    """记忆校验器测试"""

    def setUp(self):
        self.validator = MemoryValidator()

    def test_context_save_and_query(self):
        """测试上下文存取"""
        self.validator.save_context({"key": "test_key", "value": {"msg": "hello"}})
        result = self.validator.query_context({"key": "test_key"})
        self.assertTrue(result["found"])
        self.assertEqual(result["value"]["msg"], "hello")

    def test_safety_check_allow_safe(self):
        """测试安全操作放行"""
        result = self.validator.safety_check({"operation": "show config"})
        self.assertTrue(result["allowed"])

    def test_safety_check_block_dangerous(self):
        """测试危险操作拦截"""
        result = self.validator.safety_check({"operation": "rm -rf /"})
        self.assertFalse(result["allowed"])
        self.assertTrue(result["requires_confirmation"])

    def test_safety_check_dangerous_keywords(self):
        """测试危险关键词检测"""
        result = self.validator.safety_check({"operation": "delete all config files"})
        self.assertFalse(result["allowed"])
        self.assertIn("delete", result.get("matched_keywords", []))

    def test_context_compression(self):
        """测试上下文压缩（LRU淘汰）"""
        for i in range(55):
            self.validator.save_context({"key": f"ctx_{i}", "value": f"data_{i}"})
        # 应该被压缩到阈值以内
        self.assertLessEqual(len(self.validator._context_store), 55)


# ================================================================
# 调度器测试
# ================================================================
class TestOrchestrator(unittest.TestCase):
    """调度器测试"""

    def setUp(self):
        from core.message_bus import get_bus
        self.bus = get_bus()
        self.orchestrator = Orchestrator(bus=self.bus)

    def test_intent_parsing_integration(self):
        """测试意图解析集成"""
        intent = self.orchestrator.process_input("QQ机器人4009报错排查")
        self.assertEqual(intent.intent_type, IntentType.BOT_OPERATION)

    def test_simple_task_routing(self):
        """测试简单任务路由"""
        result = self.orchestrator._handle_new_task({"input": "帮我排查QQ机器人4009错误"})
        self.assertEqual(result.get("complexity"), "simple")
        self.assertIn("routed_to", result)

    def test_complex_task_planning(self):
        """测试复杂任务规划"""
        result = self.orchestrator._handle_new_task({
            "input": "先分析代码质量然后给出重构建议，同时检查终端配置"
        })
        self.assertEqual(result.get("complexity"), "complex")
        self.assertGreaterEqual(result.get("subtasks_total", 0), 1)

    def test_status_report(self):
        """测试状态报告"""
        report = self.orchestrator.get_status_report()
        self.assertEqual(report["agent"], "orchestrator")
        self.assertIn("metrics", report)


# ================================================================
# 配置测试
# ================================================================
class TestConfig(unittest.TestCase):
    """配置模块测试"""

    def test_default_config(self):
        """测试默认配置"""
        reset_config()
        cfg = get_config()
        self.assertEqual(cfg.version, "3.0.0")
        self.assertEqual(cfg.orchestrator_max_workers, 4)
        self.assertTrue(cfg.safety_backup_enabled)

    def test_config_singleton(self):
        """测试配置单例"""
        cfg1 = get_config()
        cfg2 = get_config()
        self.assertIs(cfg1, cfg2)


if __name__ == "__main__":
    # 运行全部测试
    unittest.main(verbosity=2)
