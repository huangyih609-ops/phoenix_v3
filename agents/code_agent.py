"""
代码重构Agent - 前端UI代码重构
职责：前端HTML/CSS/JS代码分析、重构建议、模块化解耦、性能优化
支持：Hermes One-Click UI 面板架构分析
"""
import re
from typing import Any, Dict, List, Optional
from core.base_agent import BaseAgent
from core.message_bus import Message, MessageType
from utils.logger import PhoenixLogger


class CodeAgent(BaseAgent):
    """代码重构专业Agent"""

    agent_type = "code_refactor"
    agent_name = "code_agent"

    # ================================================================
    # 代码质量检查规则
    # ================================================================
    QUALITY_RULES = {
        "deep_nesting": {
            "pattern": r"(\s{16,}|\t{4,})",
            "severity": "warning",
            "message": "代码嵌套过深（>4层），建议提取函数或使用早返回模式",
        },
        "long_function": {
            "threshold_lines": 80,
            "severity": "warning",
            "message": "函数过长，建议拆分为多个小函数（单一职责）",
        },
        "inline_style": {
            "pattern": r'style\s*=\s*"[^"]{40,}"',
            "severity": "info",
            "message": "内联样式过长，建议提取到CSS文件中管理",
        },
        "hardcoded_value": {
            "pattern": r'(http://|https://)\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}',
            "severity": "warning",
            "message": "硬编码IP地址，建议提取为配置项",
        },
        "duplicate_code": {
            "severity": "warning",
            "message": "检测到重复代码块，建议提取为公共函数/组件",
        },
        "too_many_params": {
            "threshold": 5,
            "severity": "info",
            "message": "函数参数过多，建议封装为配置对象",
        },
    }

    # ================================================================
    # Hermes UI 特殊规则（基于记忆中的面板架构）
    # ================================================================
    HERMES_UI_RULES = {
        "panel_leak_check": {
            "check": "inline display:flex 覆盖 CSS display:none",
            "fix": "使用 visibility 或移除 inline style，让 CSS 类控制显示",
        },
        "switch_panel_id": {
            "pattern": r'switchPanel\(\s*[\'"]([^\'"]+)[\'"]',
            "rule": "ID规则: panel+name[0].upper()+name.slice(1)，连字符保留",
        },
        "nav_tab_structure": {
            "rule": "面板=index.html加nav-tab+panel-view div。switchPanel()有通用fallthrough",
        },
    }

    def _on_handle_message(self, message: Message) -> Optional[Dict[str, Any]]:
        payload = message.payload or {}
        action = payload.get("action", "analyze")

        handlers = {
            "analyze": self._analyze_code,
            "refactor_suggestions": self._refactor_suggestions,
            "check_best_practices": self._check_best_practices,
            "modularize_plan": self._modularize_plan,
            "validate_ui_rules": self._validate_hermes_ui,
        }

        handler = handlers.get(action, self._analyze_code)
        return handler(payload)

    # ================================================================
    # 核心处理
    # ================================================================

    def _analyze_code(self, payload: dict) -> dict:
        """分析代码质量"""
        code = payload.get("code", "")
        filename = payload.get("filename", "untitled")
        language = payload.get("language", self._detect_language(filename, code))

        issues = []

        # 检查嵌套深度
        nesting_issues = self._check_nesting(code)
        issues.extend(nesting_issues)

        # 检查硬编码
        hardcoded = self._check_hardcoded(code)
        issues.extend(hardcoded)

        # 函数长度检查
        if len(code.split("\n")) > 100:
            issues.append({
                "type": "file_too_long",
                "severity": "info",
                "message": f"文件 {len(code.split(chr(10)))} 行，建议拆分为多个模块",
            })

        # 计算质量分
        quality_score = self._calculate_quality_score(issues)

        self.logger.info(f"[CodeAgent] 分析 {filename}: {len(issues)}个问题, 质量分={quality_score}")

        return {
            "agent": self.agent_name,
            "filename": filename,
            "language": language,
            "issues": issues,
            "issue_count": len(issues),
            "quality_score": quality_score,
            "grade": self._get_grade(quality_score),
            "lines": len(code.split("\n")),
        }

    def _refactor_suggestions(self, payload: dict) -> dict:
        """提供重构建议"""
        code = payload.get("code", "")
        context = payload.get("context", {})
        goal = payload.get("goal", "improve_quality")

        suggestions = []

        # 模块化建议
        if len(code.split("\n")) > 150:
            suggestions.append({
                "type": "modularize",
                "priority": "high",
                "description": "文件过大，建议按功能拆分为独立模块",
                "example": "// 将 terminal 相关函数提取到 terminal-panel.js\n// 将 chat 相关函数提取到 chat-manager.js",
            })

        # 提取CSS变量
        if "color:" in code or "background:" in code or "#" in code:
            suggestions.append({
                "type": "css_variables",
                "priority": "medium",
                "description": "建议使用CSS变量统一管理颜色/尺寸，而不是硬编码值",
                "example": "--bg-primary: #1e1e2e; --text-primary: #cdd6f4;",
            })

        # 错误处理
        if "fetch(" in code or "async" in code:
            if "try" not in code and "catch" not in code:
                suggestions.append({
                    "type": "error_handling",
                    "priority": "high",
                    "description": "检测到异步调用但缺少 try-catch 错误处理",
                    "example": "try { const data = await fetchAPI(); } catch (e) { handleError(e); }",
                })

        return {
            "agent": self.agent_name,
            "suggestions": suggestions,
            "total": len(suggestions),
        }

    def _check_best_practices(self, payload: dict) -> dict:
        """检查最佳实践"""
        code = payload.get("code", "")
        language = payload.get("language", "javascript")

        practices = []

        checks = {
            "javascript": [
                ("使用const/let而非var", r'\bvar\s+'),
                ("使用===而非==", r'(?<![!=])==(?!=)'),
                ("避免console.log残留", r'console\.log\('),
                ("避免any类型", r':\s*any\b'),
                ("使用模板字符串", r'"\s*\+\s*\w+\s*\+\s*"'),
            ],
            "python": [
                ("使用f-string", r'"[^"]*"\s*%\s*\('),
                ("使用类型提示", r'def\s+\w+\([^)]*\):'),
                ("遵循PEP8命名", r'def\s+[A-Z]'),
            ],
            "css": [
                ("使用CSS变量", r'var\(--'),
                ("使用rem/em单位", r'\d+px'),
                ("使用flexbox/grid布局", r'float\s*:'),
            ],
        }

        for check_name, pattern in checks.get(language, []):
            if re.search(pattern, code):
                practices.append({
                    "check": check_name,
                    "status": "violated" if "避免" in check_name or "遵循" in check_name else "suggestion",
                })

        return {"agent": self.agent_name, "language": language, "practices": practices}

    def _modularize_plan(self, payload: dict) -> dict:
        """生成模块化拆分计划"""
        code = payload.get("code", "")
        filename = payload.get("filename", "module")

        lines = code.split("\n")
        functions = []

        # 识别函数/类定义
        func_pattern = r'(?:function|class|const|let|var)\s+(\w+)'
        for i, line in enumerate(lines):
            match = re.search(func_pattern, line)
            if match:
                functions.append({"name": match.group(1), "line": i + 1})

        # 按功能分组建议
        groups = {}
        for func in functions:
            name = func["name"].lower()
            if "panel" in name or "tab" in name:
                group = "panels"
            elif "chat" in name or "message" in name or "send" in name:
                group = "chat"
            elif "config" in name or "setting" in name or "env" in name:
                group = "config"
            elif "api" in name or "fetch" in name or "request" in name:
                group = "api"
            elif "event" in name or "click" in name or "handle" in name:
                group = "events"
            else:
                group = "utils"

            if group not in groups:
                groups[group] = []
            groups[group].append(func["name"])

        plan = [
            {"file": f"{group}.js", "functions": funcs, "description": f"{group}相关功能"}
            for group, funcs in groups.items()
        ]

        return {
            "agent": self.agent_name,
            "original_file": filename,
            "total_functions": len(functions),
            "suggested_modules": plan,
        }

    def _validate_hermes_ui(self, payload: dict) -> dict:
        """校验Hermes UI面板规则（基于记忆中的架构知识）"""
        code = payload.get("code", "")

        findings = []

        # 检查面板泄漏（inline display:flex 问题）
        if 'display:flex' in code and 'style=' in code:
            findings.append({
                "rule": "panel_leak_check",
                "found": True,
                "issue": self.HERMES_UI_RULES["panel_leak_check"]["check"],
                "fix": self.HERMES_UI_RULES["panel_leak_check"]["fix"],
                "severity": "critical",
            })

        # 检查switchPanel ID格式
        matches = re.findall(r"switchPanel\(\s*['\"]([^'\"]+)['\"]", code)
        if matches:
            for match in matches:
                findings.append({
                    "rule": "switch_panel_id",
                    "panel_id": match,
                    "expected_rule": self.HERMES_UI_RULES["switch_panel_id"]["rule"],
                })

        return {"agent": self.agent_name, "hermes_ui_findings": findings}

    # ================================================================
    # 辅助
    # ================================================================

    def _detect_language(self, filename: str, code: str) -> str:
        """检测代码语言"""
        ext_map = {
            ".html": "html", ".htm": "html",
            ".css": "css",
            ".js": "javascript", ".mjs": "javascript",
            ".py": "python",
            ".lua": "lua",
            ".toml": "toml",
            ".yaml": "yaml", ".yml": "yaml",
        }
        for ext, lang in ext_map.items():
            if filename.endswith(ext):
                return lang
        # 内容推断
        if "function " in code or "const " in code: return "javascript"
        if "def " in code or "import " in code: return "python"
        return "unknown"

    def _check_nesting(self, code: str) -> List[dict]:
        """检查嵌套深度"""
        issues = []
        for i, line in enumerate(code.split("\n"), 1):
            indent = len(line) - len(line.lstrip())
            if indent > 16:  # 4级缩进以上
                issues.append({
                    "type": "deep_nesting",
                    "severity": "warning",
                    "line": i,
                    "message": f"第{i}行嵌套深度={indent//4}层，建议提取",
                })
                if len(issues) >= 5:
                    break
        return issues

    def _check_hardcoded(self, code: str) -> List[dict]:
        """检查硬编码"""
        issues = []
        ips = re.findall(r'\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b', code)
        for ip in ips:
            if ip not in ("0.0.0.0", "127.0.0.1", "255.255.255.255"):
                issues.append({
                    "type": "hardcoded_ip",
                    "severity": "warning",
                    "message": f"硬编码IP: {ip}，建议提取为配置",
                })
        return issues[:5]

    def _calculate_quality_score(self, issues: List[dict]) -> int:
        """计算代码质量分（100满分）"""
        deductions = 0
        severity_weight = {"critical": 20, "warning": 10, "info": 5}
        for issue in issues:
            deductions += severity_weight.get(issue.get("severity", "info"), 5)
        return max(0, 100 - deductions)

    def _get_grade(self, score: int) -> str:
        """质量分 → 等级"""
        if score >= 90: return "A"
        if score >= 75: return "B"
        if score >= 60: return "C"
        if score >= 40: return "D"
        return "F"
