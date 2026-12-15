# Typlore V6.0 · 认知智能版

V6 不是把 V5 推倒重写，而是在成熟 V5 兼容内核之上增加一层**可审计的学习证据底座、学情分析与可选 AI 导师**。原有 4380 天模拟、MCTS、九字秘法、教材投喂、视频观察、模型设置与导出能力全部保留。

> 一句话：**V5 继续负责“练”，V6 负责“记住证据、解释现状、给出下一步”。**

![V6 智能驾驶舱](docs/v6_workbench.png)

![V6 诊断报告](docs/v6_diagnosis.png)

## 直接启动

- 桌面快捷方式：`F:\Typlore V6 智能版.lnk`
- 程序：`F:\ai学生\V6\Typlore_V6.exe`
- 源码启动：在本目录执行 `python V6.py`，或双击 `启动Typlore V6.bat`
- 第一次启动时，V6 会在后台把 `C:\ai_student_data\数据集`（或用户实际 V5 数据仓库）的学习事件幂等导入，不修改原文件。

启动后，主界面菜单栏会出现 **「V6 智能」**，原有「数据」菜单末尾也会加入 V6 入口（快捷键 `Ctrl+6`）：

- **V6 智能驾驶舱**：总览、到期复习、诊断报告、真实学习记录、导入与数据状态；
- **立即同步 V5 并生成快照**：把新的 V5 episode 写入 V6 并生成状态快照；
- **导入 V5 数据仓库到 V6…**：选择 V5 数据仓库目录手动导入；
- **生成 V6 离线诊断报告**：打开驾驶舱并生成报告。

## V6 新增能力

### 1. 证据底座（SQLite schema 2）

在 V6 基础数据底座上新增 4 张表，共 12 张表：

| 表 | 作用 | 写入语义 |
| --- | --- | --- |
| `students` / `student_states` / `state_snapshots` | 身份、当前状态、历史快照 | 快照只追加 |
| `learning_events` | 不可变学习事实 | 只追加（UPDATE/DELETE 触发器拒绝） |
| `assessments` | 每次练习的结果证据 | 只追加 |
| `knowledge_points` | 知识点定义 | 可维护 |
| `knowledge_states` | 由证据派生出的当前掌握度与复习时间 | **可变投影**，历史证据不被覆盖 |
| `state_transitions` | 状态变化与触发事件 | 只追加 |
| `analysis_reports` | 离线/AI 诊断报告与证据哈希 | 只追加 |
| `import_ledger` | V5 文件导入账本（哈希去重） | 追加 |
| `model_versions` | 模型/规则版本登记 | 可登记 |
| `app_settings` | 应用设置 | 可维护 |

数据来源严格分为 `real`、`self_reported`、`simulated`、`inferred`。V5 旧 episode 一律以 `simulated` 导入；AI 结论一律是 `inferred`。

### 2. V5 影子同步与幂等导入

- `LegacyV6Bridge` 在 V5 保存学习轨迹后读取新增 episode，写入 V6 事件、评估与知识点投影；
- 以 `episode_id` 生成稳定 V6 事件 ID（`v5ep-…`）与评估 ID（`v5as-…`），重复同步不会重复入库；
- V5 的 `skill_states.json`、`errors.jsonl`、`level_rating.json` 以完整快照与导入账本留档；
- 旧时间戳按“无时区的本地时间”解释并转成 UTC，原始时间保存在事件字段中；
- 无法解析的 JSONL 行会被计数并告警，不会伪装成成功；
- V5 的交互界面、学习公式、MCTS、九字秘法都未改写。

### 3. 学情分析与间隔复习

`LearningAnalytics` 基于数据库计算：平均掌握度、正确率、到期复习、薄弱知识点、高频错因、最近事件与来源分布。

- 复习间隔是透明的启发式：1 / 2 / 4 / 7 / 15 / 30 / 60 天，并按掌握度封顶；
- 掌握度是证据投影，不是标准化测评结果；
- 建议只作下一步行动参考，不做因果或高利害承诺。

### 4. 可选 AI 导师（证据约束）

- 在驾驶舱「诊断报告」标签选择 **外部 API（读取 V5 密钥设置）** 或 **本地 Ollama（读取 V5 模型设置）**；
- 模型只收到有界的证据快照，不会收到 API 密钥、本地文件列表或原始隐私文件；
- 强制要求模型返回 JSON，经 `DiagnosticReport` 校验后保存报告、模型版本与证据哈希；
- 模型返回格式错误、网络失败或被拒时，会明确提示并可改用离线规则诊断；
- V5 设置里修改模型名称即可切换；支持 OpenAI 兼容端点与 Ollama；
- **不配置模型也能完整使用离线诊断。**

### 5. 真实学习记录

驾驶舱「学习记录」可以手动记录一次真实学习（学科、知识点、动作、结果、用时、错误类型、备注）。

- 来源固定为 `self_reported`（用户自述）；
- 使用独立知识点 ID 系列，**不会把用户自述混入 V5 模拟掌握度**；
- 每次记录写入一条事件 + 一条评估 + 一条派生状态；
- 后续可以继续追加纠错记录，历史不被覆盖。

## 数据来源约定

| 来源 | 含义 | 典型入口 |
| --- | --- | --- |
| `real` | 可核验的真实采集或测评 | 由外部接入/导入明确提供 |
| `self_reported` | 用户手动记录 | 驾驶舱「学习记录」 |
| `simulated` | 规则模拟 | V5 模拟学生、旧 episode、影子同步 |
| `inferred` | 规则/模型推断 | 学情分析、AI 诊断报告 |

**任何 V5 模拟结果都不会自动升级为真实数据。** 报告中会醒目提示模拟来源边界。

## 命令行

V6 分析层不依赖 GUI、不需要第三方库：

```powershell
# 初始化 / 查看数据库
python V6.py --data init
python V6.py --data status
python V6.py --data students

# 导入 V5 数据仓库（幂等；force 可强制重扫）
python V6.py --data import-vault "C:\ai_student_data" --student-id student-local --name "小原"

# 查看知识点与到期复习
python V6.py --data knowledge --student-id student-local --due-only

# 记录一次自述学习
python V6.py --data record --subject 物理 --topic 匀变速直线运动 --outcome correct --minutes 15

# 离线诊断（默认把报告写入数据库）
python V6.py --data report --student-id student-local --out report.md

# 尝试 AI 诊断；读取 V5 配置；失败自动回退离线并明确提示
python V6.py --data report --student-id student-local --ai --ai-config "$env:USERPROFILE\.ai_student_config.json"

# 或通过环境变量 / 参数配置模型
$env:TYPLORE_AI_BASE_URL="https://api.deepseek.com/v1"
$env:TYPLORE_AI_MODEL="deepseek-chat"
$env:TYPLORE_AI_API_KEY="…"
python V6.py --data report --ai --json
```

AI 结果只有在调用成功时才会保存为 `ai_diagnosis` 报告；失败不会写入伪报告。密钥不会进入提示词或数据库。

## 代码结构

```text
V6.py                             启动器（V5 UI + V6 控件 / CLI）
ai_student_legacy.py              V5 兼容内核（未改写学习公式）
ai_student_v5/                    V5 模块化壳与 Provider
ai_student/
  storage/database.py             SQLite 存储与 schema 2
  storage/schema.sql              12 张表、索引、只追加触发器
  student/v5_adapter.py           V5 state.json 兼容适配器
  importers/legacy_vault.py       V5 数据仓库幂等导入器
  integration/legacy_bridge.py    V5 → V6 影子同步桥
  analytics/engine.py             学情分析、复习队列、行动建议
  analytics/report.py             离线诊断 Markdown/结构化报告
  intelligence/mentor.py          证据约束 AI 导师、JSON 校验与回退
  services/learning_service.py    手动真实学习记录
  ui/workbench.py                 V6 智能驾驶舱
  ui/v6_app.py                    V5 窗口扩展与后台同步
tests/                            28 项自动测试
V6_MIGRATION_PLAN.md              迁移路线与交付状态
V6_ARCHITECTURE.md                V6 架构与数据流
V6_RELEASE_NOTES.md               交付说明与验收结果
```

## 运行测试

```powershell
python -m unittest discover -s tests -v
# 或双击 运行V6测试.bat
```

当前自动测试 28 项，覆盖 schema 迁移、只追加约束、事务回滚、V5 导入幂等、时间戳规范化、掌握度投影、真实/模拟隔离、复习启发式、离线报告、AI JSON 校验与密钥不落库、OpenAI/Ollama 请求构造、影子同步、CLI。

原始 24 项 V5 兼容内核自检仍可运行：

```powershell
python -m ai_student_legacy --selftest
```

## 重要边界

1. V5 的 4380 天模拟、规则掌握度和 MCTS 奖励是程序模拟，不是真实学生成绩，也没有经过因果学习效果验证。
2. `knowledge_states` 是可重建的分析投影，单值掌握度不能替代完整证据链；评估、事件与快照才是历史。
3. 间隔复习和评分公式是透明启发式，不是经验证的心理学量表。
4. AI 导师只做证据归纳与建议，不替代教师判断；模型的 `confidence` 是自评，已做上限约束并标记 `inferred`。
5. 真实学生校准、课堂实验协议和跨设备身份合并仍属于后续工作；本版只提供真实记录入口和来源边界。
6. 不要把含真实姓名、人脸、联系方式的数据提交到公开仓库；V6 数据库位于 `数据/v6/`，默认被 `.gitignore` 忽略。
