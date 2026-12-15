# V6.1 学习流程

## 新业务闭环

1. 学生从空白状态创建，`knowledge_state` 为空。
2. 内容经 `ContentIngestor` 或 `MultimodalDatasetImporter` 转成学习事件。
3. 评估结果经 `StateEngine` 统一写入。
4. 状态引擎读取旧状态、写事件、写评估、计算新状态。
5. 写入 `StateTransition` 和 `StateSnapshot`。
6. 更新 `student_states` 当前状态。
7. 输出下一步行动。

## 旧 V5 兼容流程

V5 引擎继续运行自己的模拟，`LegacyV6Bridge` 观察 episode/skill，把模拟证据追加进 V6；来源强制为 `simulated`。这条路线暂时不完全生成逐条 transition，但会生成影子快照。

## 可追溯性

任何掌握度变化都能回到 `learning_events`、`assessments` 和 `state_transitions`；原始事件和评估不可更新、不可删除。
