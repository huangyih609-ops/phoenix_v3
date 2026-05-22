"""
机器人运维Agent - QQ机器人运维排错
职责：QQ机器人故障诊断、4009报错解析、连接修复、协议适配器管理
"""
from typing import Any, Dict, List, Optional
from core.base_agent import BaseAgent
from core.message_bus import Message, MessageType, MessagePriority
from utils.logger import PhoenixLogger


class BotAgent(BaseAgent):
    """QQ机器人运维专业Agent"""

    agent_type = "bot_operation"
    agent_name = "bot_agent"

    # ================================================================
    # 错误码知识库（4009及常见QQ Bot错误）
    # ================================================================
    ERROR_KNOWLEDGE = {
        "4009": {
            "name": "Token校验失败 / AppSecret不匹配",
            "severity": "critical",
            "causes": [
                "AppSecret 填写错误或已过期",
                "Bot AppID 与 Secret 不匹配",
                "请求时间戳与服务器时间偏差过大（>5分钟）",
                "Token 已被刷新/作废",
            ],
            "solutions": [
                "1. 登录 QQ开放平台 (q.qq.com) 重新获取 AppSecret",
                "2. 检查 config.yaml 或 .env 中的 QQ_APP_ID / QQ_APP_SECRET 是否正确",
                "3. 同步系统时间: w32tm /resync",
                "4. 使用 getAppAccessToken 接口重新获取有效 Token",
                "5. 检查 Token 有效期（通常2小时），确保自动刷新机制正常",
            ],
        },
        "4001": {
            "name": "参数错误",
            "severity": "medium",
            "causes": ["请求参数格式不正确", "缺少必需参数"],
            "solutions": ["检查请求体JSON格式", "确认所有必需字段已填充"],
        },
        "4004": {
            "name": "Bot不存在 / 未认证",
            "severity": "critical",
            "causes": ["AppID 不存在", "Bot 未通过沙箱认证"],
            "solutions": ["确认 AppID 正确", "检查 Bot 是否已通过认证审核"],
        },
        "4010": {
            "name": "接口无权限",
            "severity": "high",
            "causes": ["Bot 未申请对应接口权限"],
            "solutions": ["在开放平台申请所需接口权限"],
        },
        "5000": {
            "name": "服务器内部错误",
            "severity": "medium",
            "causes": ["QQ 服务端异常"],
            "solutions": ["稍后重试", "检查服务状态"],
        },
    }

    # ================================================================
    # 健康检查项目
    # ================================================================
    HEALTH_CHECKS = [
        {"name": "网络连通性", "check": "ping q.qq.com -n 1", "weight": 2},
        {"name": "DNS解析", "check": "nslookup api.sgroup.qq.com", "weight": 1},
        {"name": "Token有效性", "check": "GET /api/gateway/bot/health", "weight": 5},
        {"name": "WebSocket连接", "check": "ws://localhost:8080/ws", "weight": 5},
        {"name": "配置文件完整性", "check": "validate config.yaml", "weight": 3},
    ]

    def _on_handle_message(self, message: Message) -> Optional[Dict[str, Any]]:
        payload = message.payload or {}
        action = payload.get("action", "diagnose")

        handlers = {
            "diagnose": self._diagnose_error,
            "health_check": self._health_check,
            "fix_error": self._fix_error,
            "list_errors": self._list_known_errors,
        }

        handler = handlers.get(action, self._diagnose_error)
        return handler(payload)

    # ================================================================
    # 核心处理
    # ================================================================

    def _diagnose_error(self, payload: dict) -> dict:
        """诊断QQ Bot错误"""
        error_code = str(payload.get("error_code", "4009"))
        context = payload.get("context", "")
        logs = payload.get("logs", "")

        knowledge = self.ERROR_KNOWLEDGE.get(error_code)
        if not knowledge:
            return {
                "agent": self.agent_name,
                "error_code": error_code,
                "known": False,
                "message": f"未知错误码 {error_code}，建议查看完整日志",
                "raw_logs_hint": self._extract_highlights(logs),
            }

        # 智能分析：根据日志上下文缩小原因范围
        causes = knowledge["causes"]
        solutions = knowledge["solutions"]
        matched_cause = None

        if logs:
            if "timestamp" in logs.lower() or "time" in logs.lower():
                matched_cause = "时间戳偏差"
            elif "secret" in logs.lower() or "appsecret" in logs.lower():
                matched_cause = "AppSecret错误"
            elif "expired" in logs.lower():
                matched_cause = "Token已过期"

        self.logger.info(f"[BotAgent] 诊断错误 {error_code}: {knowledge['name']}")

        return {
            "agent": self.agent_name,
            "error_code": error_code,
            "error_name": knowledge["name"],
            "severity": knowledge["severity"],
            "known": True,
            "probable_cause": matched_cause or causes[0],
            "all_causes": causes,
            "solutions": solutions,
            "recommended_action": solutions[0],
        }

    def _health_check(self, payload: dict) -> dict:
        """Bot健康检查"""
        results = []
        score = 0
        max_score = sum(c["weight"] for c in self.HEALTH_CHECKS)

        for check in self.HEALTH_CHECKS:
            # 模拟检查结果（生产环境应执行实际命令）
            passed = True  # 占位
            results.append({
                "name": check["name"],
                "command": check["check"],
                "passed": passed,
                "weight": check["weight"],
            })
            if passed:
                score += check["weight"]

        health_pct = round((score / max_score) * 100, 1)

        return {
            "agent": self.agent_name,
            "health_percentage": health_pct,
            "status": "healthy" if health_pct > 80 else "degraded" if health_pct > 50 else "critical",
            "checks": results,
            "score": f"{score}/{max_score}",
        }

    def _fix_error(self, payload: dict) -> dict:
        """尝试自动修复错误"""
        error_code = str(payload.get("error_code", "4009"))

        # 对不同错误码执行不同修复策略
        fix_actions = {
            "4009": [
                "重新获取 AppAccessToken",
                "验证 config.yaml 中 QQ_APP_SECRET 格式",
                "同步系统时间",
            ],
        }

        actions = fix_actions.get(error_code, ["请手动排查"])
        fixed = False  # 占位——实际场景执行修复命令

        return {
            "agent": self.agent_name,
            "error_code": error_code,
            "actions_taken": actions,
            "fixed": fixed,
            "message": "修复尝试完成，请验证结果" if fixed else "自动修复未涵盖此场景，请按建议手动处理",
        }

    def _list_known_errors(self, payload: dict) -> dict:
        """列出所有已知错误码"""
        errors = [
            {
                "code": code,
                "name": info["name"],
                "severity": info["severity"],
            }
            for code, info in self.ERROR_KNOWLEDGE.items()
        ]
        return {"agent": self.agent_name, "known_errors": errors, "total": len(errors)}

    # ================================================================
    # 辅助
    # ================================================================

    def _extract_highlights(self, logs: str) -> List[str]:
        """从日志中提取关键行"""
        if not logs:
            return []
        highlights = []
        for line in logs.split("\n"):
            lower = line.lower()
            if any(kw in lower for kw in ["error", "fail", "exception", "timeout", "denied", "invalid"]):
                highlights.append(line.strip()[:200])
        return highlights[:5]
