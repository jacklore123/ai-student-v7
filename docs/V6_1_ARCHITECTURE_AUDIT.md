# V6.1 架构审计

## 结论

现有 V6 已经具备可用的数据底座，但学生状态仍存在多套视角：V5 的 `StudentState`、V6 的 `KnowledgeStateRecord`、存储层 `student_states.state_json` 和桥接层快照。V6.1 不删除这些兼容结构，而是新增统一 `UnifiedStudentState`，让新业务走一条路径，旧数据通过适配器进入。

## 一次学习的真实调用链

```text
UI/CLI
  → StateEngine.ensure_state()
  → write_learning_event()
  → record_assessment(update_knowledge=True)
  → StateEngine.build_state()
  → record_state_transition()
  → state_snapshots + student_states
  → next_actions()
```

评估会真实影响 `knowledge_states`；每次新学习都会生成 transition 和 snapshot。旧 V5 引擎仍是模拟数据来源，标记为 `simulated`。

## 已解决的问题

- 事件、评估、转移、快照变成不可变追加记录。
- 新学习活动接入统一状态引擎。
- 遗忘、理解、应用、迁移、难度、提示次数进入计算与存储。
- 数据库从 v2 迁移到 v3，可重复执行。

## 尚未解决的问题

- V5 影子同步仍主要记录 evidence 与 snapshot，尚未逐条生成 transition。
- 认知状态仍主要来自元数据/导入，还没有从视频、音频等真实多模态信号计算。
- MCTS、强化学习、策略进化仍停留在旧引擎和接口层。
- 三学生实验只验证模拟环境，不能验证真实教学效果。
