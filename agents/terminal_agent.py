"""
终端配置Agent - Hermes终端配置美化
职责：处理终端主题、配色方案、字体配置、Prompt美化等终端相关任务
"""
import json
from typing import Any, Dict, Optional
from core.base_agent import BaseAgent
from core.message_bus import Message, MessageType, MessagePriority
from utils.logger import PhoenixLogger
from utils.helpers import safe_execute


class TerminalAgent(BaseAgent):
    """终端配置专业Agent"""

    agent_type = "terminal_config"
    agent_name = "terminal_agent"

    # 支持的终端配置模板
    CONFIG_TEMPLATES = {
        "wezterm": {
            "color_scheme": "Catppuccin Mocha",
            "font": "JetBrains Mono",
            "font_size": 13,
            "window_background_opacity": 0.92,
        },
        "oh_my_posh": {
            "theme": "catppuccin",
            "segments": ["session", "path", "git", "executiontime", "exit"],
        },
        "starship": {
            "format": "$all",
            "add_newline": True,
        },
    }

    # 常见终端错误与修复方案
    TROUBLESHOOTING = {
        "font_not_found": "安装 JetBrains Mono 字体: winget install JetBrains.Mono",
        "theme_not_applied": "检查配置文件路径: ~/.wezterm.lua 或 ~/.config/wezterm/wezterm.lua",
        "color_distorted": "确认终端色彩空间设置为 TrueColor (24-bit)",
        "slow_startup": "精简 oh-my-posh 主题段数或切换至 starship",
    }

    def _on_handle_message(self, message: Message) -> Optional[Dict[str, Any]]:
        payload = message.payload or {}
        action = payload.get("action", "analyze")

        handlers = {
            "analyze": self._analyze_config,
            "generate": self._generate_config,
            "validate": self._validate_config,
            "troubleshoot": self._troubleshoot,
            "list_themes": self._list_themes,
        }

        handler = handlers.get(action, self._analyze)
        return handler(payload)

    # ================================================================
    # 核心处理
    # ================================================================

    def _analyze_config(self, payload: dict) -> dict:
        """分析当前终端配置状态"""
        terminal_type = payload.get("terminal", "wezterm")
        current = payload.get("current_config", {})

        issues = []
        suggestions = []

        # 检查字体配置
        if not current.get("font"):
            issues.append("未配置字体")
            suggestions.append("推荐使用 JetBrains Mono 或 Cascadia Code")

        # 检查配色方案
        if not current.get("color_scheme"):
            issues.append("未配置配色方案")
            suggestions.append("推荐使用 Catppuccin Mocha / Tokyo Night")

        # 检查透明背景
        if current.get("window_background_opacity", 1.0) > 0.95:
            suggestions.append("建议设置窗口透明度 0.88~0.92，提升视觉体验")

        template = self.CONFIG_TEMPLATES.get(terminal_type, {})

        self.logger.info(f"[TerminalAgent] 分析完成: {len(issues)}个问题, {len(suggestions)}个建议")
        return {
            "agent": self.agent_name,
            "terminal_type": terminal_type,
            "issues": issues,
            "suggestions": suggestions,
            "recommended_template": template,
            "status": "ok" if not issues else "needs_attention",
        }

    def _generate_config(self, payload: dict) -> dict:
        """生成终端配置"""
        terminal_type = payload.get("terminal", "wezterm")
        preferences = payload.get("preferences", {})

        template = dict(self.CONFIG_TEMPLATES.get(terminal_type, {}))
        template.update(preferences)

        config_text = self._render_config(terminal_type, template)

        self.logger.info(f"[TerminalAgent] 生成 {terminal_type} 配置完成")
        return {
            "agent": self.agent_name,
            "terminal_type": terminal_type,
            "config": template,
            "config_text": config_text,
            "save_path": f"~/.{terminal_type}.lua" if terminal_type != "oh_my_posh" else "~/oh-my-posh-theme.json",
        }

    def _validate_config(self, payload: dict) -> dict:
        """校验配置文件"""
        config = payload.get("config", {})
        terminal_type = payload.get("terminal", "wezterm")

        errors = []
        warnings = []

        # 基本字段校验
        required_fields = {
            "wezterm": ["font", "font_size", "color_scheme"],
            "oh_my_posh": ["theme"],
            "starship": ["format"],
        }

        for field in required_fields.get(terminal_type, []):
            if field not in config:
                errors.append(f"缺少必需字段: {field}")

        # 字体大小校验
        font_size = config.get("font_size", 0)
        if font_size and (font_size < 8 or font_size > 48):
            warnings.append(f"字体大小 {font_size} 可能不合理（建议8~48）")

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
        }

    def _troubleshoot(self, payload: dict) -> dict:
        """终端问题排查"""
        issue = payload.get("issue", "")
        terminal = payload.get("terminal", "")

        # 关键词匹配排查方案
        matched = None
        for key, solution in self.TROUBLESHOOTING.items():
            if key.replace("_", " ") in issue.lower():
                matched = {"key": key, "solution": solution}
                break

        return {
            "agent": self.agent_name,
            "issue": issue,
            "diagnosis": matched or {
                "key": "unknown",
                "solution": "请提供更详细的错误描述或截图"
            },
        }

    def _list_themes(self, payload: dict) -> dict:
        """列出可用主题"""
        themes = [
            {"name": "Catppuccin Mocha", "type": "dark", "rating": 5},
            {"name": "Catppuccin Latte", "type": "light", "rating": 5},
            {"name": "Tokyo Night", "type": "dark", "rating": 5},
            {"name": "Gruvbox Dark", "type": "dark", "rating": 4},
            {"name": "Nord", "type": "dark", "rating": 4},
            {"name": "Dracula", "type": "dark", "rating": 4},
            {"name": "Solarized Dark", "type": "dark", "rating": 4},
            {"name": "One Dark", "type": "dark", "rating": 4},
        ]
        return {"agent": self.agent_name, "themes": themes, "total": len(themes)}

    # ================================================================
    # 辅助
    # ================================================================

    def _render_config(self, terminal_type: str, config: dict) -> str:
        """渲染配置为文本"""
        if terminal_type == "wezterm":
            return self._render_wezterm(config)
        elif terminal_type == "oh_my_posh":
            return json.dumps(config, indent=2, ensure_ascii=False)
        elif terminal_type == "starship":
            return self._render_starship(config)
        return str(config)

    def _render_wezterm(self, config: dict) -> str:
        """渲染WezTerm Lua配置"""
        return f'''-- Phoenix v3 Generated WezTerm Config
local wezterm = require 'wezterm'
return {{
  font = wezterm.font("{config.get('font', 'JetBrains Mono')}", {{weight="Regular"}}),
  font_size = {config.get('font_size', 13.0)},
  color_scheme = "{config.get('color_scheme', 'Catppuccin Mocha')}",
  window_background_opacity = {config.get('window_background_opacity', 0.92)},
  window_decorations = "RESIZE",
  use_fancy_tab_bar = false,
  tab_bar_at_bottom = false,
  enable_scroll_bar = true,
  window_padding = {{left = 8, right = 8, top = 8, bottom = 8}},
}}
'''

    def _render_starship(self, config: dict) -> str:
        """渲染Starship TOML配置"""
        return f'''# Phoenix v3 Generated Starship Config
format = "$all"
add_newline = {str(config.get('add_newline', True)).lower()}
'''
