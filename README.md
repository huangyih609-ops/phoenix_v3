# Phoenix v3 · 三层多智能体融合架构

> **解决单智能体上下文混乱、工具调用低效、运行状态丢失、运维排错缓慢问题**

---

## 一、项目概述

Phoenix v3 是一个**三层多智能体融合架构**程序，统一承载四大业务场景：

| 场景 | 负责Agent | 说明 |
|------|-----------|------|
| 🖥️ Hermes终端配置美化 | TerminalAgent | WezTerm/Starship/Oh-My-Posh 配置分析、生成、校验 |
| 🤖 QQ机器人运维排错 | BotAgent | 4009等常见错误码诊断、健康检查、自动修复 |
| 🔧 前端UI代码重构 | CodeAgent | HTML/CSS/JS 代码质量分析、模块化建议、Hermes面板规则校验 |
| 📚 帕卡西知识库问答 | KnowledgeAgent | 语义搜索、智能问答、知识条目管理 |

---

## 二、目录结构

```
phoenix_v3/
├── main.py                     # 主入口（交互模式/单次任务/演示/管理）
├── setup.py                    # 安装配置
├── requirements.txt            # 依赖清单（仅 pyyaml）
│
├── config/                     # 配置层
│   ├── settings.py             # 配置中心（单例，支持YAML+环境变量）
│   └── agent_config.yaml       # Agent配置文件
│
├── core/                       # 核心层
│   ├── message_bus.py          # 消息总线（发布/订阅+优先级队列）
│   ├── base_agent.py           # Agent基类（生命周期+指标+自愈）
│   ├── intent_parser.py        # 意图解析器（规则匹配+上下文消歧）
│   ├── orchestrator.py         # 中枢调度Agent（任务拆解+智能路由）
│   └── memory_validator.py     # 记忆校验Agent（上下文+安全拦截）
│
├── agents/                     # 专业集群Agent层
│   ├── terminal_agent.py       # 终端配置Agent
│   ├── bot_agent.py            # 机器人运维Agent
│   ├── code_agent.py           # 代码重构Agent
│   └── knowledge_agent.py      # 知识库检索Agent
│
├── safety/                     # 安全模块
│   ├── backup_manager.py       # 自动备份管理器
│   ├── rollback_manager.py     # 版本回滚管理器
│   └── operation_guard.py      # 操作防护守卫
│
├── storage/                    # 持久化存储
│   └── context_store.py        # 上下文存储（JSON+内存缓存）
│
├── utils/                      # 工具模块
│   ├── logger.py               # 统一日志（控制台+文件轮转）
│   └── helpers.py              # 通用辅助（安全执行+计时器+单例）
│
├── tests/                      # 测试套件
│   └── test_core.py            # 核心模块27组单元测试
│
├── backups/                    # 备份快照目录（自动生成）
├── logs/                       # 日志文件目录（自动生成）
└── storage/data/               # 持久化数据目录（自动生成）
```

---

## 三、三层架构详解

### 第一层：中枢调度Agent (Orchestrator)

```
用户输入 → IntentParser(意图解析) → 安全检查(MemoryValidator)
                                    ↓
                        简单任务 → 直接路由到专业Agent
                        复杂任务 → 拆解子任务 → 并行/串行分发 → 结果聚合
```

- **意图识别**：规则匹配+关键词加权+上下文消歧，5种意图类型
- **任务拆解**：根据意图类型自动生成有序子任务列表
- **智能路由**：按优先级自动分发到对应专业Agent
- **结果聚合**：收集子任务结果，统一返回

### 第二层：专业集群Agent

| Agent | 输入示例 | 处理流程 | 输出 |
|-------|---------|---------|------|
| TerminalAgent | "帮我美化WezTerm终端配色" | 配置分析→模板生成→配置校验 | WezTerm .lua 完整配置 |
| BotAgent | "QQ机器人4009报错" | 错误码匹配→原因分析→解决方案 | 诊断报告+修复建议 |
| CodeAgent | "重构这段前端代码" | 质量扫描→嵌套/硬编码检查→模块化建议 | 质量分+问题列表+拆分计划 |
| KnowledgeAgent | "帕卡西知识库架构设计" | 分词→TF-IDF匹配→答案合成 | 搜索结果+置信度+知识源 |

### 第三层：记忆校验Agent (MemoryValidator)

- **上下文留存**：LRU缓存+自动压缩+持久化到磁盘
- **安全校验**：4层防护（白名单→危险模式→自定义规则→关键词确认）
- **操作拦截**：正则精确匹配危险操作，返回拦截原因+确认要求

---

## 四、安全机制

### 1. 自动备份

```python
# 手动备份
python main.py --backup

# 更新前自动备份
backup_manager.create_pre_update_snapshot("config", files=[...])

# 查看备份列表
python main.py --backup-list
```

每次模块更新/配置修改/代码改动后自动存档版本快照，保留最近20个版本（可配置）。

### 2. 版本回滚

```python
# 回滚到上一版本
python main.py --rollback

# 回滚到指定版本
python main.py --rollback-to v_20250101_120000_000

# 标记稳定版本
python main.py --mark-stable
```

程序出现报错/配置错乱/运行异常时，一键回溯至上一稳定可用版本。

### 3. 操作防护

5级风险分类：
- **SAFE**：读取/查询/状态 → 直接放行
- **LOW**：修改非关键配置 → 轻量确认
- **MEDIUM**：修改关键配置/安装包 → 确认+冷却
- **HIGH**：删除/覆盖/清空 → 二次确认+长冷却
- **CRITICAL**：格式化/删库/重置全部 → 强制确认+最长冷却

---

## 五、快速启动

### 前提条件

- Python 3.8+
- 安装依赖：`pip install -r requirements.txt`

### 启动方式

```bash
# 1. 交互模式（推荐）
python main.py

# 2. 单次任务模式
python main.py --task "QQ机器人4009报错排查"

# 3. 功能演示
python main.py --demo

# 4. 系统状态
python main.py --stats

# 5. 健康检查
python main.py --health
```

### 交互模式命令

```
help         显示帮助
stats        查看系统状态
health       健康检查
backup       手动备份
backups      列出备份
rollback     回滚到上一版本
clear        清空上下文
quit/exit    退出
```

---

## 六、备份回滚操作详细说明

### 创建备份

```python
from safety.backup_manager import BackupManager

bm = BackupManager()

# 方式1：手动创建快照
snap = bm.create_snapshot(
    files=["config/settings.py", "config/agent_config.yaml"],
    description="升级前备份",
    trigger="pre_update",
)

# 方式2：便捷方法
snap = bm.create_pre_update_snapshot("terminal_agent", files=["agents/terminal_agent.py"])

# 查看所有快照
for s in bm.list_snapshots():
    print(f"{s['version_id']} - {s['timestamp']} - {s['description']}")

# 对比两个版本
diff = bm.diff_snapshots("v_20250101_100000", "v_20250101_120000")
```

### 回滚操作

```python
from safety.rollback_manager import RollbackManager
from safety.backup_manager import BackupManager

bm = BackupManager()
rm = RollbackManager(bm)

# 回滚到上一版本
record = rm.rollback_to_previous(reason="配置出错")

# 回滚到指定版本
record = rm.rollback("v_20250101_100000_000")

# 回滚到最近稳定版本
rm.mark_stable("v_20250101_100000_000", reason="验证通过")
record = rm.rollback_to_latest_stable()

# 注册健康检查 + 自动检测回滚
rm.register_health_check(lambda: check_database_connection())
rm.register_health_check(lambda: check_api_endpoint())
record = rm.auto_detect_and_rollback()  # 任一检查失败→自动回滚

# 查看回滚历史
for h in rm.get_history():
    print(f"{h['to']} ← {h['from']}: {h['reason']} {'✅' if h['success'] else '❌'}")
```

### 操作防护使用

```python
from safety.operation_guard import OperationGuard

guard = OperationGuard()

# 检查操作是否安全
result = guard.guard("delete_file")
print(result)  # {'allowed': False, 'requires_confirmation': True, 'message': '⚠️ ...'}

# 用户确认后执行
result = guard.guard("delete_file", user_confirmed=True)
print(result)  # {'allowed': True}

# 自动分类风险
risk = guard.classify_operation("delete all config files")
print(risk)  # RiskLevel.HIGH

# 查看审计日志
for entry in guard.get_audit_log(limit=10):
    print(f"{entry['operation']} → {entry['result']}")
```

---

## 七、运行测试

```bash
cd phoenix_v3
python -m unittest tests.test_core -v
```

当前测试覆盖：
- 消息总线：发布订阅、广播、优先级排序、过期清理、队列淘汰
- 意图解析：5种意图识别、危险操作检测、复杂任务判断、上下文消歧、兜底
- Agent基类：生命周期、消息处理、指标追踪
- 记忆校验器：上下文存取、安全放行/拦截、LRU压缩
- 调度器：意图解析集成、简单路由、复杂规划、状态报告
- 配置模块：默认值、单例模式

---

## 八、架构设计原则

| 原则 | 实现 |
|------|------|
| **模块化解耦** | 每个Agent独立文件，通过消息总线通信，可热插拔 |
| **容错自愈** | BaseAgent自动重试+状态恢复+降级处理 |
| **可观测性** | 每个Agent实时指标（成功率、平均耗时、错误数） |
| **安全优先** | 4层防护+操作审计+备份回滚+隔离执行 |
| **低Token损耗** | 上下文自动压缩、消息TTL过期、意图精准路由 |

---

## 九、扩展新Agent

只需4步：

```python
# 1. 创建新Agent文件 agents/my_agent.py
from core.base_agent import BaseAgent

class MyAgent(BaseAgent):
    agent_type = "my_service"
    agent_name = "my_agent"

    def _on_handle_message(self, message):
        # 实现你的逻辑
        return {"result": "done"}

# 2. 在 main.py PhoenixV3.__init__() 中注册
self.my_agent = MyAgent()
self.my_agent.start()
self._agents.append(self.my_agent)

# 3. 在 config/agent_config.yaml 中添加配置
agents:
  my_service:
    name: "我的新Agent"
    enabled: true
    priority: 3

# 4. 在 IntentParser.INTENT_RULES 中添加意图规则
```

---

## 十、项目依赖

```
pyyaml >= 6.0          # 配置文件解析
Python >= 3.8          # 标准库（dataclasses, enum, json, hashlib, unittest, pathlib...）
```

**零外部服务依赖** — 所有功能均为Python标准库实现，无需数据库、无需消息队列、无需外部API。

---

**Phoenix v3** · 三层多智能体融合架构 · 让你的AI工作流井然有序
