"""
Phoenix v3 意图解析器
负责：自然语言输入 → 意图分类 + 关键实体提取 + 复杂度评估
支持：规则匹配 + 关键词加权 + 置信度评分
"""
import re
from enum import Enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from utils.logger import PhoenixLogger

logger = PhoenixLogger.get_logger("intent_parser")


class IntentType(Enum):
    """意图类型枚举——对应专业集群Agent"""
    TERMINAL_CONFIG = "terminal_config"     # Hermes终端配置美化
    BOT_OPERATION = "bot_operation"         # QQ机器人运维排错
    CODE_REFACTOR = "code_refactor"         # 前端UI代码重构
    KNOWLEDGE_QA = "knowledge_qa"           # 帕卡西知识库问答
    GENERAL = "general"                     # 通用指令（调度器自行处理）
    DANGEROUS = "dangerous"                 # 高危操作（需二次确认）


@dataclass
class Intent:
    """解析后的意图实体"""
    intent_type: IntentType
    confidence: float  # 置信度 0.0 ~ 1.0
    keywords: List[str] = field(default_factory=list)
    entities: Dict[str, str] = field(default_factory=dict)  # 实体提取
    is_complex: bool = False  # 是否需要多Agent协作
    raw_input: str = ""
    suggested_agent: str = ""  # 推荐的处理器Agent名称

    @property
    def is_dangerous(self) -> bool:
        return self.intent_type == IntentType.DANGEROUS


class IntentParser:
    """
    意图解析器
    策略：三层匹配（精确规则 → 关键词加权 → 上下文推断）
    """

    # ================================================================
    # 规则库：意图 → 关键词权重表
    # ================================================================
    INTENT_RULES: Dict[IntentType, List[Tuple[List[str], float]]] = {
        IntentType.TERMINAL_CONFIG: [
            (["终端", "terminal", "配置", "美化", "主题", "颜色", "字体", "配色", "命令行", "bash", "zsh", "prompt", "wezterm", "oh-my-posh", "starship"], 0.9),
            (["设置", "修改配置", "config", "样式", "界面"], 0.5),
        ],
        IntentType.BOT_OPERATION: [
            (["机器人", "bot", "QQ", "4009", "报错", "运维", "排错", "故障", "修复", "重启", "登录", "掉线", "在线", "连接", "go-cqhttp", "协议", "适配器"], 0.9),
            (["错误码", "异常", "日志", "排查", "debug", "报错信息"], 0.5),
        ],
        IntentType.CODE_REFACTOR: [
            (["代码", "重构", "code", "refactor", "前端", "UI", "HTML", "CSS", "JS", "JavaScript",
              "组件", "优化", "重写", "模块", "class", "函数", "接口", "架构", "面板",
              "index.html", "groupchat", "agent-manager"], 0.9),
            (["修改", "改进", "修复bug", "性能", "代码质量", "拆分", "解耦"], 0.5),
        ],
        IntentType.KNOWLEDGE_QA: [
            (["知识库", "文档", "知识", "帕卡西", "pakaxi", "查询", "搜索", "检索", "问",
              "什么是", "怎么", "如何", "解释", "说明", "帮助", "手册", "wiki", "RAG"], 0.9),
            (["资料", "信息", "记录", "笔记", "查找"], 0.5),
        ],
    }

    # 高危操作关键词（需要触发二次确认）—— 用正则词边界避免误匹配
    DANGEROUS_PATTERNS: List[str] = [
        r'\brm\b', r'\brm\s+-rf\b', r'\bdrop\b', r'\btruncate\b',
        r'\bdelete\b', r'\bremove\b', r'\bformat\b',
        r'\bshutdown\b', r'\brestart\b', r'\bkill\b',
        r'\boverwrite\b', r'\breset\b', r'\bclear\b',
        r'\bforce\b',
    ]
    DANGEROUS_CN_KEYWORDS: List[str] = [
        "删除", "移除", "格式化", "清空", "重置", "覆盖",
        "关机", "重启服务", "强制", "跳过所有",
    ]

    # 复杂度指示词（暗示需要多Agent协作）
    COMPLEXITY_KEYWORDS: List[str] = [
        "同时", "并且", "然后", "之后", "先...再", "以及",
        "完整流程", "全流程", "整套", "全部", "所有",
        "包括", "包含", "涉及", "跨",
        "and also", "both", "meanwhile", "full pipeline",
    ]

    def __init__(self):
        self._context_history: List[Intent] = []  # 上下文历史（用于消歧）

    # ================================================================
    # 解析主入口
    # ================================================================

    def parse(self, text: str, use_context: bool = True) -> Intent:
        """
        解析用户输入，返回意图实体

        参数：
            text: 用户原始输入文本
            use_context: 是否使用上下文历史消歧（连续对话场景）
        """
        text_lower = text.lower().strip()
        if not text_lower:
            return self._fallback_intent("（空输入）")

        # === 第1层：高危操作检测 ===
        if self._is_dangerous(text_lower):
            all_danger = self.DANGEROUS_PATTERNS + [re.escape(k) for k in self.DANGEROUS_CN_KEYWORDS]
            matched = [p for p in all_danger if re.search(p, text_lower)]
            return Intent(
                intent_type=IntentType.DANGEROUS,
                confidence=0.99,
                keywords=matched[:5],
                raw_input=text,
                suggested_agent="memory_validator",
            )

        # === 第2层：规则匹配（关键词权重评分） ===
        scores: Dict[IntentType, Tuple[float, List[str]]] = {}
        for intent_type, rule_groups in self.INTENT_RULES.items():
            total_score = 0.0
            matched_keywords = []
            for keywords, weight in rule_groups:
                hits = self._match_keywords(text_lower, keywords)
                if hits:
                    hit_ratio = len(hits) / len(keywords)
                    total_score += weight * hit_ratio
                    matched_keywords.extend(hits)
            if total_score > 0:
                scores[intent_type] = (min(total_score, 1.0), list(set(matched_keywords)))

        # === 第3层：上下文消歧 ===
        if use_context and self._context_history:
            scores = self._disambiguate_with_context(scores, text_lower)

        # === 决策：取最高分 ===
        if scores:
            best_type = max(scores, key=lambda t: scores[t][0])
            best_score, best_keywords = scores[best_type]
            intent = Intent(
                intent_type=best_type,
                confidence=round(best_score, 3),
                keywords=best_keywords,
                entities=self._extract_entities(text, best_type),
                is_complex=self._is_complex(text_lower),
                raw_input=text,
                suggested_agent=self._get_agent_for_intent(best_type),
            )
        else:
            intent = self._fallback_intent("（无匹配规则）")

        # 更新上下文历史
        self._context_history.append(intent)
        if len(self._context_history) > 10:
            self._context_history.pop(0)

        logger.debug(f"[IntentParser] 解析结果: {intent.intent_type.value} (置信度={intent.confidence})")
        return intent

    # ================================================================
    # 辅助方法
    # ================================================================

    def _match_keywords(self, text: str, keywords: List[str]) -> List[str]:
        """匹配关键词，返回命中的词列表"""
        return [kw for kw in keywords if kw.lower() in text]

    def _is_dangerous(self, text: str) -> bool:
        """检测是否包含高危操作（正则词边界 + 中文关键词）"""
        text_lower = text.lower()
        # 正则精确匹配（避免 wezterm 中的 rm 被误判）
        for pattern in self.DANGEROUS_PATTERNS:
            if re.search(pattern, text_lower):
                return True
        # 中文关键词子串匹配
        for kw in self.DANGEROUS_CN_KEYWORDS:
            if kw in text:
                return True
        return False

    def _is_complex(self, text: str) -> bool:
        """判断是否需要多Agent协作"""
        # 检查复杂度指示词
        if any(kw.lower() in text for kw in self.COMPLEXITY_KEYWORDS):
            return True
        # 检查是否有多个意图同时出现
        intent_count = 0
        for intent_type, rule_groups in self.INTENT_RULES.items():
            for keywords, weight in rule_groups:
                if self._match_keywords(text, keywords):
                    intent_count += 1
                    break
        return intent_count >= 2

    def _extract_entities(self, text: str, intent_type: IntentType) -> Dict[str, str]:
        """
        提取关键实体（文件名、错误码、配置项等）
        按意图类型采用不同的提取策略
        """
        entities = {}

        # 提取错误码
        error_match = re.search(r'\b(\d{4})\b', text)
        if error_match:
            entities["error_code"] = error_match.group(1)

        # 提取文件路径
        path_match = re.search(r'[\w./\\-]+\.\w{1,6}', text)
        if path_match:
            entities["file_path"] = path_match.group(0)

        # 提取配置项名
        config_match = re.search(r'([A-Z_]{3,}|[a-z_]+\.(yaml|json|toml|cfg|conf))', text)
        if config_match:
            entities["config_key"] = config_match.group(0)

        return entities

    def _disambiguate_with_context(self, scores: Dict, text: str) -> Dict:
        """
        基于上下文消除歧义
        如果多个意图分数接近（差距<0.2），参考最近历史意图
        """
        if len(scores) < 2:
            return scores

        sorted_scores = sorted(scores.items(), key=lambda x: x[1][0], reverse=True)
        top_score = sorted_scores[0][1][0]
        second_score = sorted_scores[1][1][0]

        # 分数差距小 → 存在歧义
        if (top_score - second_score) < 0.2 and self._context_history:
            last_intent = self._context_history[-1]
            if last_intent.intent_type in scores:
                # 提升最近意图的权重
                scores[last_intent.intent_type] = (
                    min(scores[last_intent.intent_type][0] + 0.15, 1.0),
                    scores[last_intent.intent_type][1],
                )
                logger.debug(f"[IntentParser] 上下文消歧: 提升 {last_intent.intent_type.value} 权重")

        return scores

    def _get_agent_for_intent(self, intent_type: IntentType) -> str:
        """意图类型 → Agent名称映射"""
        mapping = {
            IntentType.TERMINAL_CONFIG: "terminal_agent",
            IntentType.BOT_OPERATION: "bot_agent",
            IntentType.CODE_REFACTOR: "code_agent",
            IntentType.KNOWLEDGE_QA: "knowledge_agent",
            IntentType.GENERAL: "orchestrator",
        }
        return mapping.get(intent_type, "orchestrator")

    def _fallback_intent(self, reason: str) -> Intent:
        """兜底意图（无法匹配时）"""
        logger.info(f"[IntentParser] 兜底意图: {reason}")
        return Intent(
            intent_type=IntentType.GENERAL,
            confidence=0.3,
            raw_input=reason,
            suggested_agent="orchestrator",
        )

    def reset_context(self):
        """重置上下文历史"""
        self._context_history.clear()
