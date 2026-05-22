"""
知识库检索Agent - 帕卡西知识库智能问答
职责：知识库RAG检索、语义匹配、答案生成、文档索引管理
"""
import re
import time
from typing import Any, Dict, List, Optional
from core.base_agent import BaseAgent
from core.message_bus import Message, MessageType
from utils.logger import PhoenixLogger


class KnowledgeAgent(BaseAgent):
    """知识库检索专业Agent"""

    agent_type = "knowledge_qa"
    agent_name = "knowledge_agent"

    def __init__(self, name: str = None, bus=None):
        super().__init__(name, bus)
        # 内建知识库索引（轻量级，可扩展为向量数据库）
        self._knowledge_base: Dict[str, Dict] = {}
        self._init_default_knowledge()

    def _init_default_knowledge(self):
        """初始化内建知识条目"""
        defaults = {
            "phoenix_v3_arch": {
                "title": "Phoenix v3 三层架构设计",
                "content": """
                Phoenix v3 采用三层多智能体融合架构：
                第一层（中枢调度层）：Orchestrator负责意图识别、任务拆解、智能分发
                第二层（专业集群层）：4个专业Agent（终端配置、机器人运维、代码重构、知识库检索）
                第三层（记忆校验层）：MemoryValidator负责上下文留存、操作合法性校验、异常拦截

                通信方式：MessageBus 发布/订阅模式，异步非阻塞。
                安全机制：自动备份、版本回滚、高危操作二次确认。
                """,
                "tags": ["架构", "设计", "Agent", "通信"],
            },
            "qq_4009_error": {
                "title": "QQ Bot 4009 报错排查指南",
                "content": """
                4009 错误表示 Token校验失败或 AppSecret 不匹配。

                排查步骤：
                1. 登录 QQ开放平台 (q.qq.com) 查看 AppSecret
                2. 检查 config.yaml 中 QQ_APP_ID 和 QQ_APP_SECRET 是否正确
                3. 同步系统时间：w32tm /resync
                4. 验证 Token 有效期（2小时），确保自动刷新机制正常
                5. 使用 getAppAccessToken 接口测试 Token 是否有效

                常见原因：时间偏差超过5分钟、Secret填写错误、Token过期未刷新。
                """,
                "tags": ["QQ", "4009", "报错", "Bot", "Token"],
            },
            "hermes_ui_panel_rules": {
                "title": "Hermes One-Click UI 面板开发规则",
                "content": """
                Hermes One-Click 面板开发核心规则：

                1. 面板结构：index.html 中添加 nav-tab 按钮 + panel-view div
                2. switchPanel() 函数有通用 fallthrough，自动激活新面板
                3. ID命名规则：panel + name首字母大写 + name剩余部分（连字符保留）
                   例：panelTodos, panelGroupChat

                致命陷阱：
                - inline display:flex 会覆盖 CSS display:none，导致面板泄漏
                - 解决方法：使用 visibility 或移除 inline style，让 CSS 控制显示状态

                布局原则：
                - 全宽面板优先，避免拥挤在侧边栏
                - 独立面板，不要重复造聊天框
                - 深色主题统一使用 CSS 变量
                """,
                "tags": ["Hermes", "UI", "面板", "CSS", "switchPanel"],
            },
            "wezterm_config": {
                "title": "WezTerm 终端配置指南",
                "content": """
                WezTerm 配置文件：~/.wezterm.lua

                推荐配置：
                - 配色方案：Catppuccin Mocha / Tokyo Night
                - 字体：JetBrains Mono 或 Cascadia Code
                - 透明度：0.88~0.92
                - 字体大小：13~14

                MSYS2 bash 环境注意事项：
                - write_file/patch 可能注入 \\r\\r\\n 三重回车
                - 修复：Windows原生Python shutil.copy 重写文件
                - 验证：Python 读取检查 triple CR count
                """,
                "tags": ["WezTerm", "终端", "配置", "MSYS2", "字体"],
            },
        }
        for key, entry in defaults.items():
            self.add_knowledge(key, entry)

    # ================================================================
    # 核心处理
    # ================================================================

    def _on_handle_message(self, message: Message) -> Optional[Dict[str, Any]]:
        payload = message.payload or {}
        action = payload.get("action", "search")

        handlers = {
            "search": self._search,
            "ask": self._answer_question,
            "add": self._add_entry,
            "list": self._list_entries,
            "delete": self._delete_entry,
        }

        handler = handlers.get(action, self._search)
        return handler(payload)

    def _search(self, payload: dict) -> dict:
        """搜索知识库"""
        query = payload.get("query", "")
        top_k = payload.get("top_k", 5)
        min_score = payload.get("min_score", 0.1)

        results = self._semantic_search(query, top_k, min_score)

        self.logger.info(f"[KnowledgeAgent] 搜索 '{query[:50]}': {len(results)}个结果")
        return {
            "agent": self.agent_name,
            "query": query,
            "results": results,
            "total": len(results),
        }

    def _answer_question(self, payload: dict) -> dict:
        """智能问答（搜索+答案合成）"""
        question = payload.get("question", "")
        context = payload.get("context", "")

        # 搜索相关知识
        search_results = self._semantic_search(question, top_k=3)

        if not search_results:
            return {
                "agent": self.agent_name,
                "question": question,
                "found": False,
                "answer": "抱歉，知识库中暂无相关信息。",
                "suggestion": "请尝试使用不同关键词搜索，或补充知识库条目。",
            }

        # 合成答案（取最佳匹配）
        best = search_results[0]
        answer = best.get("content", "")

        # 如果置信度不够高，标注为不确定
        confidence = best.get("score", 0)
        certainty = "high" if confidence > 0.7 else "medium" if confidence > 0.4 else "low"

        return {
            "agent": self.agent_name,
            "question": question,
            "found": True,
            "answer": answer.strip(),
            "confidence": confidence,
            "certainty": certainty,
            "source": best.get("title", ""),
            "related": [r["title"] for r in search_results[1:3]],
        }

    def _add_entry(self, payload: dict) -> dict:
        """添加知识条目"""
        key = payload.get("key", f"entry_{int(time.time())}")
        entry = {
            "title": payload.get("title", ""),
            "content": payload.get("content", ""),
            "tags": payload.get("tags", []),
        }
        self.add_knowledge(key, entry)

        self.logger.info(f"[KnowledgeAgent] 添加知识: {entry['title']}")
        return {"agent": self.agent_name, "action": "added", "key": key, "title": entry["title"]}

    def _list_entries(self, payload: dict) -> dict:
        """列出知识库条目"""
        entries = [
            {"key": k, "title": v["title"], "tags": v.get("tags", [])}
            for k, v in self._knowledge_base.items()
        ]
        return {"agent": self.agent_name, "entries": entries, "total": len(entries)}

    def _delete_entry(self, payload: dict) -> dict:
        """删除知识条目"""
        key = payload.get("key", "")
        if key in self._knowledge_base:
            title = self._knowledge_base.pop(key)["title"]
            return {"agent": self.agent_name, "action": "deleted", "key": key, "title": title}
        return {"agent": self.agent_name, "action": "not_found", "key": key}

    # ================================================================
    # 搜索算法（关键词匹配 + 简单TF-IDF加权）
    # ================================================================

    def _semantic_search(self, query: str, top_k: int = 5, min_score: float = 0.1) -> List[dict]:
        """语义搜索（简化版TF-IDF加权匹配）"""
        if not query or not self._knowledge_base:
            return []

        query_terms = self._tokenize(query)

        scored = []
        for key, entry in self._knowledge_base.items():
            score = self._calculate_relevance(query_terms, entry)
            if score >= min_score:
                scored.append({
                    "key": key,
                    "title": entry["title"],
                    "content": entry["content"],
                    "tags": entry.get("tags", []),
                    "score": round(score, 3),
                })

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]

    def _tokenize(self, text: str) -> List[str]:
        """简易中文/英文分词"""
        # 提取中英文词汇
        tokens = re.findall(r'[\u4e00-\u9fff]+|[a-zA-Z0-9_]+', text.lower())
        # 去重+去停用词
        stopwords = {"的", "是", "在", "了", "和", "或", "the", "is", "a", "an", "in", "of", "to", "and", "or"}
        return [t for t in tokens if t not in stopwords]

    def _calculate_relevance(self, query_terms: List[str], entry: dict) -> float:
        """计算查询与条目的相关性得分"""
        title_text = entry.get("title", "")
        content_text = entry.get("content", "")
        tags = entry.get("tags", [])

        # 标题匹配（权重x3）
        title_tokens = self._tokenize(title_text)
        title_hits = sum(1 for qt in query_terms if any(qt in tt for tt in title_tokens))
        title_score = (title_hits / max(len(query_terms), 1)) * 3.0

        # 内容匹配（权重x1）
        content_lower = content_text.lower()
        content_hits = sum(1 for qt in query_terms if qt in content_lower)
        content_score = (content_hits / max(len(query_terms), 1))

        # 标签匹配（权重x2）
        tag_hits = sum(1 for qt in query_terms if any(qt in t.lower() for t in tags))
        tag_score = (tag_hits / max(len(query_terms), 1)) * 2.0

        # 总分归一化到0~1
        total = title_score + content_score + tag_score
        return min(total / 6.0, 1.0)

    # ================================================================
    # 知识库管理
    # ================================================================

    def add_knowledge(self, key: str, entry: dict):
        """添加知识条目到库"""
        self._knowledge_base[key] = {
            "title": entry.get("title", ""),
            "content": entry.get("content", ""),
            "tags": entry.get("tags", []),
            "added_at": time.time(),
        }

    def remove_knowledge(self, key: str) -> bool:
        """移除知识条目"""
        if key in self._knowledge_base:
            del self._knowledge_base[key]
            return True
        return False

    def get_knowledge(self, key: str) -> Optional[dict]:
        """获取单条知识"""
        return self._knowledge_base.get(key)

    def size(self) -> int:
        """知识库条目数"""
        return len(self._knowledge_base)
