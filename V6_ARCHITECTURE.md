# Typlore V6 架构与数据流

## 1. 分层

```text
V6.py
  ├─ ai_student_legacy.App（V5 成熟 GUI / 模拟 / MCTS / 教材 / 视频）
  │    └─ TyploreV6App（V6 扩展子类，不改写 V5 方法）
  │         ├─ LegacyV6Bridge      影子同步
  │         ├─ V6Workbench         V6 驾驶舱
  │         └─ V5VaultImporter     旧数据导入
  ├─ ai_student_v5/                 V5 模块化壳与 Provider
  └─ ai_student/                    V6 领域、存储、分析、智能
       ├─ storage/                 SQLite schema 2
       ├─ importers/               V5 state / vault 适配
       ├─ integration/             V5 → V6 影子桥
       ├─ analytics/               可解释统计与复习队列
       ├─ intelligence/            证据约束 AI 导师
       ├─ services/                真实学习记录
       └─ ui/                      Tkinter 驾驶舱
```

V5 兼容内核仍是唯一的“学习执行引擎”。V6 旁路读取 V5 已产生的结果，不复制其学习公式，也不阻止旧功能运行。

## 2. 数据流

```text
V5 episode / skill_states
        │ 幂等导入 / 影子同步（data_origin=simulated）
        ▼
learning_events ── assessments ── knowledge_states（派生投影）
        │
        ├─ state_snapshots      引擎/导入时的完整状态留档
        ├─ import_ledger        文件哈希与导入报告
        └─ model_versions       规则/模型版本

驾驶舱手动记录（data_origin=self_reported）
        │ 独立知识点命名空间，不混入模拟投影
        ▼
learning_events + assessments → knowledge_states

evidence snapshot（LearningAnalytics）
        ├─ 离线规则 → DiagnosticReport（inferred）
        └─ 可选模型 → JSON 校验 → DiagnosticReport（inferred）
                              │
                              ▼
                     analysis_reports + evidence_hash
```

## 3. 存储契约

### 3.1 不可变历史

以下表由 SQLite 触发器拒绝 UPDATE / DELETE：

- `learning_events`
- `assessments`
- `state_transitions`
- `state_snapshots`
- `analysis_reports`

旧值需要修正时只能追加新事件/新评估；不能覆盖历史。

### 3.2 可变投影

`knowledge_states` 是从评估证据计算的当前视图，主键为 `(student_id, knowledge_id)`。它包含：

- 掌握度与技能置信度（两者分开）；
- 尝试次数、正确次数、错误次数、连续正确次数；
- 最近练习时间、遗忘率、下次复习时间；
- 来源标记与更新时间。

`confidence` 在这里表示**对掌握度估计的置信度**，不是学生的分数，也不用于自动排名。V6 的 `StateTransition.confidence` 则指状态更新的可信程度；两者语义不同，文档与 UI 中分开显示。

### 3.3 时间语义

- V6 新事件使用带时区的 ISO-8601，并统一规范成 UTC；
- V5 旧 timezone-naive 时间按机器本地时区解释，原值保留在事件字段中；
- V5 `day` 是 `sim_day`，不是自然日期；V6 保留并标注 `day_semantics=v5_sim_day`；
- 新手动记录按事件序列分配 `day_index`，真实发生时间由 `timestamp` 表示。

## 4. 来源与证据强度

| 来源 | 允许进入报告？ | 说明 |
| --- | --- | --- |
| `real` | 是 | 可核验的真实数据；当前版本只保留入口，不自动从 V5 生成 |
| `self_reported` | 是 | 驾驶舱手动记录；单独知识点命名空间 |
| `simulated` | 是，但明确标注 | V5 模拟轨迹、旧 skill 快照 |
| `inferred` | 是，但明确标注 | 规则报告、模型报告 |

`V5VaultImporter` 永不把旧数据标成 `real`。`LearningService` 在真实/自述记录与模拟知识点重名时创建新的知识点 ID，避免来源混杂。

## 5. AI 导师边界

- 仅支持用户显式触发的诊断，不在后台自动调用模型；
- 输入是一份有界的 `LearningAnalytics.snapshot()`，不包含密钥、完整本地文件或未选择的隐私材料；
- 返回必须是 JSON，至少包含 `summary`；经 `DiagnosticReport` 规范化后保存；
- 模型调用失败或格式错误不会生成伪报告；
- 报告固定标记 `data_origin=inferred`，模型版本和证据哈希随报告保存；
- 置信度被限制在 `[0, 0.90]`，并明确声明是模型自评；
- 离线规则诊断不依赖网络，是任何模型配置失败时的安全回退。

## 6. 失败隔离

- V6 数据库初始化失败：主界面只显示提示，V5 全部功能继续使用；
- 数据库写入失败：影子同步桥捕获并提示，不阻断 V5 保存动作；
- 导入文件部分损坏：坏行计数、保留原文件、报告告警；
- AI 失败：仅影响当前诊断，可回退离线诊断；
- 关闭窗口：先同步影子数据并写快照，再关闭连接，异常不阻断退出。

## 7. 与后续阶段的关系

本版本已经完成并实装了原迁移计划中阶段 2–4 的可用实现（影子写入、导入、可回放投影和报告读取）。阶段 5 的真实课堂/测评校准仍未完成，因此：

- 任何模拟或自述数据都不能被表述为“实验验证过的学习效果”；
- 真实校准需要新的实验协议、匿名对照与人工审阅；
- 本版本只负责让证据可追溯、建议可解释、模型调用可审计。
