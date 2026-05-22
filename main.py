# -*- coding: utf-8 -*-
"""
Phoenix v3 - 三层多智能体融合架构
=================================
主入口程序

用法：
    python main.py                          # 交互式命令行模式
    python main.py --task "你的任务描述"      # 单次任务模式
    python main.py --demo                   # 演示模式（展示所有功能）
    python main.py --stats                  # 查看系统状态
    python main.py --rollback               # 回滚到上一个版本
    python main.py --rollback-to <version>  # 回滚到指定版本
    python main.py --backup                 # 手动创建备份
    python main.py --backup-list            # 列出所有备份版本
    python main.py --health                 # 运行健康检查
"""
import sys
import argparse
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))


class PhoenixV3:
    """Phoenix v3 主控制器"""

    def __init__(self):
        from core.message_bus import get_bus
        from core.orchestrator import Orchestrator
        from core.memory_validator import MemoryValidator
        from agents.terminal_agent import TerminalAgent
        from agents.bot_agent import BotAgent
        from agents.code_agent import CodeAgent
        from agents.knowledge_agent import KnowledgeAgent
        from safety.backup_manager import BackupManager
        from safety.rollback_manager import RollbackManager
        from safety.operation_guard import OperationGuard
        from storage.context_store import ContextStore

        self.bus = get_bus()
        self.bus.start()

        self.backup_manager = BackupManager()
        self.rollback_manager = RollbackManager(self.backup_manager)
        self.operation_guard = OperationGuard()
        self.context_store = ContextStore()

        self.orchestrator = Orchestrator()
        self.memory_validator = MemoryValidator()
        self.terminal_agent = TerminalAgent()
        self.bot_agent = BotAgent()
        self.code_agent = CodeAgent()
        self.knowledge_agent = KnowledgeAgent()

        self._agents = [
            self.orchestrator, self.memory_validator,
            self.terminal_agent, self.bot_agent,
            self.code_agent, self.knowledge_agent,
        ]
        for agent in self._agents:
            agent.start()

        self._setup_auto_backup()
        loaded = self.memory_validator.load_persisted_context()
        if loaded > 0:
            print(f"  [LOAD] 恢复 {loaded} 条历史上下文")

    def _setup_auto_backup(self):
        self.rollback_manager.register_health_check(self._health_check)

    def _health_check(self) -> bool:
        for agent in self._agents:
            if not agent.is_available():
                print(f"  [ERROR] Agent异常: {agent.agent_name}")
                return False
        if self.bus.queue_size() > 900:
            print(f"  [WARN] 消息总线队列积压: {self.bus.queue_size()}")
        return True

    def process_task(self, task_input: str) -> dict:
        return self.orchestrator._handle_new_task({"input": task_input})

    def search_knowledge(self, query: str) -> dict:
        return self.knowledge_agent._search({"query": query})

    def diagnose_bot_error(self, error_code: str, logs: str = "") -> dict:
        return self.bot_agent._diagnose_error({"error_code": error_code, "logs": logs})

    def analyze_code(self, code: str, filename: str = "untitled") -> dict:
        return self.code_agent._analyze_code({"code": code, "filename": filename})

    def analyze_terminal(self, terminal_type: str = "wezterm", current_config: dict = None) -> dict:
        return self.terminal_agent._analyze_config({
            "terminal": terminal_type, "current_config": current_config or {},
        })

    def get_system_status(self) -> dict:
        return {
            "phoenix_version": "3.0.0",
            "agents": [a.get_metrics() for a in self._agents],
            "bus_queue": self.bus.queue_size(),
            "backup": self.backup_manager.get_stats(),
            "rollback": self.rollback_manager.get_stats(),
            "memory": self.memory_validator.get_stats(),
            "guard": self.operation_guard.get_stats(),
            "storage": self.context_store.stats(),
        }

    def shutdown(self):
        print("\n[STOP] 正在关闭 Phoenix v3...")
        for agent in self._agents:
            agent.stop()
        self.bus.stop()
        print("[OK] Phoenix v3 已安全关闭")

    def run_demo(self):
        print("""
+==================================================================+
|           Phoenix v3 功能演示                                    |
+==================================================================+
""")
        demos = [
            ("[INTENT] 意图解析", lambda: self.orchestrator.process_input(
                "我的QQ机器人报4009错误了，帮我排查一下")),
            ("[BOT] QQ Bot诊断", lambda: self.bot_agent._diagnose_error(
                {"error_code": "4009", "logs": "timestamp error"})),
            ("[CONFIG] 终端配置分析", lambda: self.terminal_agent._analyze_config(
                {"terminal": "wezterm"})),
            ("[CODE] 代码质量检查", lambda: self.code_agent._analyze_code(
                {"code": "function test() { var x = 1; console.log(x); }", "filename": "test.js"})),
            ("[KNOWLEDGE] 知识库问答", lambda: self.knowledge_agent._answer_question(
                {"question": "4009报错怎么解决？"})),
            ("[GUARD] 安全校验", lambda: self.memory_validator.safety_check(
                {"operation": "delete config.yaml"})),
            ("[BACKUP] 创建备份", lambda: self.backup_manager.create_snapshot(
                files=[str(PROJECT_ROOT / "config" / "settings.py")],
                description="演示备份", trigger="manual")),
            ("[LIST] 备份列表", lambda: self.backup_manager.list_snapshots()),
        ]
        for title, demo_fn in demos:
            print(f"\n{'='*60}")
            print(f"  {title}")
            print(f"{'='*60}")
            try:
                result = demo_fn()
                self._pretty_print(result)
            except Exception as e:
                print(f"  [ERROR] 演示失败: {e}")
        print(f"\n{'='*60}")
        print("  [STATS] 系统状态总览")
        print(f"{'='*60}")
        self._pretty_print(self.get_system_status())

    def _pretty_print(self, data, indent=2):
        import json
        print(json.dumps(data, ensure_ascii=False, indent=indent, default=str))


def main():
    parser = argparse.ArgumentParser(
        description="Phoenix v3 - 三层多智能体融合架构",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py                                 交互模式
  python main.py --task "QQ机器人4009报错排查"     单次任务
  python main.py --demo                          功能演示
  python main.py --stats                         系统状态
  python main.py --rollback                      回滚到上一版本
  python main.py --rollback-to v_20250101_120000 回滚到指定版本
  python main.py --backup                        手动创建备份
  python main.py --backup-list                   列出所有备份
  python main.py --health                        健康检查
        """,
    )
    parser.add_argument("--task", "-t", type=str, help="单次任务输入")
    parser.add_argument("--demo", action="store_true", help="运行功能演示")
    parser.add_argument("--stats", action="store_true", help="查看系统状态")
    parser.add_argument("--health", action="store_true", help="健康检查")
    parser.add_argument("--backup", action="store_true", help="手动创建备份")
    parser.add_argument("--backup-list", action="store_true", help="列出所有备份版本")
    parser.add_argument("--rollback", action="store_true", help="回滚到上一版本")
    parser.add_argument("--rollback-to", type=str, help="回滚到指定版本")
    parser.add_argument("--mark-stable", action="store_true", help="标记当前为稳定版本")

    args = parser.parse_args()

    print("""
+==================================================================+
|   Phoenix v3 - 三层多智能体融合架构                               |
|   Orchestrator -> [Terminal|Bot|Code|Knowledge] -> Memory         |
+==================================================================+
""")
    print("[START] 正在启动 Phoenix v3...")
    phoenix = PhoenixV3()
    print("[OK] 所有Agent已就绪\n")

    try:
        if args.task:
            print(f"[TASK] 任务: {args.task}")
            result = phoenix.process_task(args.task)
            phoenix._pretty_print(result)
        elif args.demo:
            phoenix.run_demo()
        elif args.stats:
            print("[STATS] 系统状态:")
            phoenix._pretty_print(phoenix.get_system_status())
        elif args.health:
            print("[HEALTH] 健康检查:")
            healthy = phoenix._health_check()
            print(f"  结果: {'[OK] 系统健康' if healthy else '[ERR] 检测到异常'}")
        elif args.backup:
            print("[BACKUP] 手动创建备份...")
            snap = phoenix.backup_manager.create_snapshot(
                files=[str(PROJECT_ROOT / "config" / "settings.py"),
                       str(PROJECT_ROOT / "config" / "agent_config.yaml")],
                description="用户手动备份", trigger="manual")
            print(f"  [OK] 备份创建成功: {snap.version_id}")
        elif args.backup_list:
            print("[LIST] 备份版本列表:")
            snaps = phoenix.backup_manager.list_snapshots()
            if not snaps:
                print("  (无备份)")
            for s in snaps:
                print(f"  * {s['version_id']} - {s['timestamp']} - {s['description']}")
        elif args.rollback_to:
            print(f"[ROLLBACK] 回滚到版本: {args.rollback_to}")
            record = phoenix.rollback_manager.rollback(args.rollback_to, reason="用户指定回滚")
            print(f"  结果: {'[OK] 成功' if record.success else '[ERR] 失败'} - {record.verification_result}")
        elif args.rollback:
            print("[ROLLBACK] 回滚到上一版本...")
            record = phoenix.rollback_manager.rollback_to_previous(reason="用户回滚")
            print(f"  结果: {'[OK] 成功' if record.success else '[ERR] 失败'} - {record.verification_result}")
        elif args.mark_stable:
            mark = phoenix.rollback_manager.mark_stable(reason="用户手动标记")
            print(f"  [OK] 已标记稳定版本: {mark.version_id}")
        else:
            print("[CHAT] 交互模式 (输入 'quit' 退出, 'help' 查看命令)")
            print("-" * 60)
            while True:
                try:
                    user_input = input("\n> ").strip()
                    if not user_input:
                        continue
                    if user_input.lower() in ("quit", "exit", "q"):
                        break
                    if user_input.lower() == "help":
                        print("""
  可用命令:
    quit / exit   退出
    help          显示此帮助
    stats         查看系统状态
    health        健康检查
    backup        手动备份
    backups       列出备份
    rollback      回滚到上一版本
    clear         清空上下文

  直接输入任务描述:
    * "QQ机器人4009报错排查"
    * "分析我的WezTerm终端配置"
    * "帮我重构这段前端代码"
    * "帕卡西知识库查询..."
                        """)
                        continue
                    if user_input.lower() == "stats":
                        phoenix._pretty_print(phoenix.get_system_status())
                        continue
                    if user_input.lower() == "health":
                        print("[OK] 健康" if phoenix._health_check() else "[ERR] 异常")
                        continue
                    if user_input.lower() == "backup":
                        snap = phoenix.backup_manager.create_snapshot(
                            files=[str(PROJECT_ROOT / "config" / "settings.py")],
                            description="交互模式手动备份", trigger="manual")
                        print(f"[OK] 备份: {snap.version_id}")
                        continue
                    if user_input.lower() == "backups":
                        for s in phoenix.backup_manager.list_snapshots():
                            print(f"  * {s['version_id']} - {s['timestamp']}")
                        continue
                    if user_input.lower() == "rollback":
                        record = phoenix.rollback_manager.rollback_to_previous(reason="交互模式回滚")
                        print(f"{'[OK]' if record.success else '[ERR]'} {record.verification_result}")
                        continue
                    if user_input.lower() == "clear":
                        phoenix.memory_validator.clear_context()
                        print("[OK] 上下文已清空")
                        continue

                    result = phoenix.process_task(user_input)
                    phoenix._pretty_print(result)
                except KeyboardInterrupt:
                    print("\n")
                    break
                except Exception as e:
                    print(f"[ERROR] 错误: {e}")
    finally:
        phoenix.shutdown()


if __name__ == "__main__":
    main()
