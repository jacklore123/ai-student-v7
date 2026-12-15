# V6.1 数据库迁移

当前 `user_version=3`。新增字段：

- `learning_events`: start_time, end_time, duration_seconds, data_source
- `assessments`: correctness, understanding, application, transfer, difficulty, hints_used, attempts
- `knowledge_states`: understanding, application, transfer, forgetting_level

迁移采用 `schema.sql` 定义全新库最终结构，旧库用幂等 `ALTER TABLE` 补列。`_apply_migrations()` 会检查当前 `user_version`，重复执行不破坏数据。

重要历史记录不可更新/删除：learning_events、assessments、state_transitions、state_snapshots、analysis_reports 均有触发器保护。
