# Typlore V6.0 渐进式迁移计划

## 1. 目标与不变量

V6 的目标是让学习轨迹、学生状态和历史证据能够长期保存、查询和纠正。迁移采用旁路新增、逐步接线的绞杀式路线，不推倒 V5。

不变量：

- 原有 GUI、教材投喂、视频观察、九字范式、模型调用和模拟入口继续可用。
- 不改动未经实验验证的学习效果公式。
- 不把预设成长曲线、规则评分或 4380 天模拟称为真实学习效果。
- 所有新事件区分 `real`、`simulated`、`inferred`、`self_reported`。
- 历史记录只追加，不覆盖；旧数据无法解释时保留到 legacy/unknown。
- 每个阶段都有可在初学者电脑上运行的测试命令。

## 2. 分阶段路线

### 阶段 0：审计基线（本次已完成）

交付：

- `V5_AUDIT.md`
- `V5_FEATURES.md`
- `V5_DATA_SCHEMA.md`
- `V6_MIGRATION_PLAN.md`

验收：现有 5 个模块测试和 24 项兼容内核自检通过；确认 V6 不依赖 GUI、网络或第三方库。

### 阶段 1：V6 数据底座（本次完成范围）

新增 `ai_student/` 包和根目录 `tests/` 测试，提供：

- SQLite schema 与初始化；
- 学生身份、当前状态、学习事件、状态变化、历史快照；
- 知识点、测评、模型版本的基础表；
- `LearningEvent` 和 `StateTransition` 统一结构；
- 事件追加、按学生/时间查询、状态变化与快照查询；
- V5 JSON 状态适配器和导入留档；
- 数据来源枚举与约束；
- 简单命令行：初始化、状态摘要、V5 导入、事件查询。

本阶段不接 GUI，不改变 `ai_student_legacy.py` 的行为。

### 阶段 2：只读兼容接线

在 V5 启动时以只读方式调用 V5 adapter，显示发现但尚未导入的旧状态；增加数据库健康检查。任何数据库写入失败只提示，不阻断原程序。

验收重点：原 GUI 冒烟、教材、视频、模型设置仍可用；数据库坏文件不会拖垮主程序。

### 阶段 3：影子写入

在不替换现有 JSONL 的前提下，将新学习动作同时写入 V6：

```text
旧 LearningEpisode / SkillState / 每日档案
        + 新 learning_events
        + 新 state_transitions
        + 新 state_snapshots
```

先只对可确定来源的动作启用。读取仍以 V5 为准，任何差异进入核对报告。

### 阶段 4：可回放读取

建立从 V6 事件投影当前状态的功能，并与 V5 快照逐字段比较。只有连续多轮差异为空且用户明确批准后，才让 UI 优先读 V6。

### 阶段 5：真实证据与校准

接入真实课堂、测评和匿名对照数据的设计、采集与验证。该阶段需要新的实验协议，不属于本次基础底座交付。

## 3. V6 数据关系

```text
students
  ├─ student_states (当前状态)
  ├─ learning_events (不可变学习事实)
  │    └─ assessments (可选测评细分)
  ├─ state_transitions (触发事件与前后状态)
  └─ state_snapshots (不可变历史快照)

knowledge_points ── assessments
model_versions ── state_transitions
schema_meta ── 数据库结构版本
```

`learning_events.event_id` 是外部稳定标识；`state_transitions.trigger_event_id` 指向触发事件；`confidence` 只表示系统对本次状态更新的判断可信程度。它不是学生掌握度，也不是技能置信度。

## 4. 兼容策略

`V5StateAdapter` 采用“原样保留 + 显式映射”：

1. 读取 JSON 对象和原文件哈希。
2. 将能确定的字段映射到 V6 状态载荷。
3. 不能识别的字段放入 `legacy.unknown_fields`，原始完整对象保留在 `legacy.raw_state`。
4. 识别 `data_origin`；若不存在，默认 `simulated` 并注明这是保守推断。
5. 现有 `episodes`、`errors`、`trajectory`、`meta` 不截断。
6. 导入时先写不可变快照，再按需写可追踪的学习事件。
7. 旧时间戳保持原文，同时记录解析状态；缺失时间不被伪造成真实事件时间。

## 5. 数据库位置

新底座默认数据库：

```text
F:\ai学生\ai-student-v4-main\ai-student-v4-main\数据\v6\typlore.db
```

可通过命令行 `--db` 或代码构造参数改用其他路径。测试只使用临时目录，不污染正式数据库。

## 6. 测试门槛

阶段 1 至少覆盖：

1. 创建学生；
2. 写入学习事件；
3. 按学生和时间查询；
4. 写入状态变化；
5. 查询历史状态快照；
6. 关闭后重开仍能读取；
7. 修改历史事件被拒绝；
8. V5 状态适配后原字段仍可见；
9. 四种数据来源可区分；
10. SQLite 外键和 schema 初始化正确。

所有测试应使用标准库 `unittest` 与 `tempfile`，无需模型密钥和网络。

## 7. 风险与未解决事项

- V5 和旧单文件副本状态字段不完全一致，正式接线前需用真实旧存档做迁移样本。
- 旧 JSONL 没有统一学生 ID，跨运行身份合并需要显式映射，不能按姓名猜。
- 旧 episode 的规则“正确/错误”是模拟结果，迁移后仍需保留 `simulated`。
- `confidence` 至少有“技能置信度”和“状态更新置信度”两种语义，后续 UI 必须分开显示。
- 旧教材/视频产物的来源定位和人工核验状态不足。
- V6 事件投影器、遗忘、纠错策略和真实校准不在本次范围。

## 8. 回滚策略

本阶段所有代码是新增文件，数据库在独立 `数据\v6` 目录，旧入口未改动。删除或停用新底座不会影响 V5。若后续出现兼容问题，只需停止接线并保留数据库和迁移报告，不删除历史证据。

## 9. 阶段 1 实施结果

2026-12-14 已完成第一阶段数据底座：

- 新增 `ai_student/student/`、`ai_student/trajectory/`、`ai_student/storage/` 和测试。
- 默认数据库已初始化为 `数据\v6\typlore.db`。
- 8 张必需表与 6 个不可变历史触发保护已启用。
- V5 `state.json` 临时库导入烟测成功，20 个原有字段进入完整快照，来源保守标记为 `simulated`。
- 自动化测试 16/16 通过，其中 V5 原测试 5 项、V6 新增测试 11 项；V5 兼容内核自检 24/24 通过。

初学者可用命令：

```powershell
cd "F:\ai学生\ai-student-v4-main\ai-student-v4-main"
python -m ai_student init
python -m ai_student status
python -m unittest discover -s tests -v
```

## 10. V6.0 最终交付结果（阶段 2–4 实装，阶段 5 保留边界）

2026-12-14 在阶段 1 基础上继续完成并交付：

- **阶段 2（兼容接线）**：`V6.py` 通过 `TyploreV6App` 子类扩展 V5 窗口，新增「V6 智能」菜单、工具栏入口与驾驶舱；数据库失败只提示、不阻断 V5。
- **阶段 3（影子写入）**：`LegacyV6Bridge` 在 V5 保存学习轨迹后同步新增 episode、assessment 和变化后的 skill；使用稳定事件 ID，重复同步不重复写入；来源恒为 `simulated`。
- **阶段 4（可回放读取）**：`LearningAnalytics` 读取事件/评估/投影/快照，生成到期复习、薄弱点、错因、建议和证据哈希；离线与 AI 诊断报告写入只追加的 `analysis_reports`。
- **历史导入**：`V5VaultImporter` 幂等导入 V5 仓库的 episodes、skills、errors、level_rating；坏行计数并告警，原文件不改。
- **真实证据入口**：驾驶舱可添加 `self_reported` 学习记录；真实/自述知识点与模拟知识点分命名空间，防止把模拟掌握度升级成真实。
- **AI 导师**：仅在用户显式点击时调用 V5 已配置的外部 API 或本地 Ollama；证据快照有界，密钥不进提示词/数据库，失败回退离线规则。
- **阶段 5 边界**：真实课堂、测评协议、匿名对照与效果校准本版不做；已有真实记录入口仅用于积累可追溯证据，不能宣称学习效果已被实验验证。

最终验证（源码与 Windows EXE）：

- 28 项自动测试通过（原 V5 架构 5 项、阶段 1 数据底座 11 项、V6 认知智能 12 项）；
- V5 兼容内核 24/24 自检通过；
- V6 驾驶舱 GUI 冒烟通过；
- 本机 V5 数据仓库 3784 条旧 episode 幂等导入并通过离线诊断验收；
- Windows EXE 打包与双击启动验收记录见 `V6_RELEASE_NOTES.md`。
