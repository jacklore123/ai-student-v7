# Typlore V5.0 数据契约

本文描述 V5.0 当前实际读写的数据格式，以及 V6 适配时需要保留的语义。字段名以代码为准；同一字段在旧文件中可能缺失或含义不明。

## 1. 模块化事件层

`ai_student_v5.storage.JsonlLearningEventStore` 每行写一个 JSON 对象。`LearningEvent` 当前字段是：

| 字段 | 类型 | 含义 | 风险 |
| --- | --- | --- | --- |
| `kind` | string | `session_started`、`learning_recorded`、`session_finished` 等 | 不是 V6 的 `event_type` |
| `student_id` | string | 学生标识 | 兼容内核没有同一主键 |
| `skill` | string | 技能或知识点名称 | 可为空，缺少稳定 knowledge ID |
| `action` | string | 学习动作 | 可为空 |
| `outcome` | string | 结果文本 | 没有统一枚举 |
| `payload` | object | 前后掌握度等扩展数据 | 数据来源、证据、模型版本不在顶层 |
| `occurred_at` | ISO 字符串 | 事件时间 | 由 UTC 生成 |
| `event_id` | UUID hex | 单次事件标识 | 不能与旧 episode ID 保证同一语义 |
| `schema_version` | int | 当前为 1 | 与 V6 字符串版本不同 |

默认运行目录由 `AI_STUDENT_HOME` 覆盖；否则是 `%USERPROFILE%\.ai_student_v5`，事件文件为 `learning_events.jsonl`。

## 2. 兼容内核学习闭环

`LearningEpisode.FIELDS` 是：

```text
day, age, subject, chapter, skill, before_mastery,
learning_action, learning_material, question, student_answer,
correct, error_type, misconception, confusion, feedback,
correction, retry, retry_correct, after_mastery,
attention, fatigue, motivation, retention, timestamp, episode_id
```

其中 `day` 是 `sim_day`，不是自然日期；`timestamp` 当前是本地时间字符串，精度为秒；`before_mastery` 和 `after_mastery` 是模拟技能状态；`correct`、`retry_correct` 是规则模拟结果。文件通常为数据仓库的 `learning_episodes.jsonl`，每行追加一条 episode。

## 3. 技能、错误和记忆

`SkillState.to_dict()`：

```text
skill_id, skill_name, subject, chapter, mastery, confidence,
attempts, correct_count, error_count, last_seen,
forgetting_rate, misconception_count, successful_retry_count
```

`confidence` 在旧实现中是技能置信度，不是 V6 `StateTransition.confidence` 的同名字段。迁移时必须保留原名并增加语义说明，不能把两者悄悄合并。

`ErrorRecord.to_dict()`：

```text
skill, error_type, error_name, misconception,
first_seen, last_seen, count, corrected,
correction_method, recurrence_count
```

`memory_records.jsonl` 目前每行是字典：

```text
episode_ts, skill, mastery, retention, day, forgetting_rate
```

这几类文件分别写入 `skill_states.json`、`errors.jsonl`、`memory_records.jsonl`，没有跨文件事务。

## 4. 每日档案和轨迹

`DataVault.record_day()` 写每日 JSON，核心结构近似：

```text
基础: {绝对日, 年龄, 0-100岁数据轴, 学生, 年级, 认知阶段, 建立时间}
动作历史: []
视频片段: []
分析结果: []
最新快照: {时间, 维度, 成长分, 理想分, 等效榜样, 差距天数, 疲劳, 专注, 知识点}
```

`成长轨迹_4380天.csv` 的列是：

```text
绝对日,年龄,年级,认知阶段,成长分,理想分,等效榜样,
差距天数,疲劳,专注,动作,学科,知识点
```

这些值来自模拟引擎，不应默认作为真实学生的学习轨迹。

## 5. 评价和教材地图

`level_rating.json` 直接保存 `AIStudentEngine.level_rating()` 的字典，包含日期、年级、成长分、理想分、境界、榜位、等效年龄、差距、九字技能、建议等字段。该文件是快照，不是测评证据。

`material_map.json` / `MaterialBook.to_dict()` 的结构是：

```text
subject, title, files, chapters, stats
chapters[].title
chapters[].sections[].title
chapters[].sections[].points[]
chapters[].sections[].questions[[qno, text], ...]
```

教材投喂的来源文件、页码、哈希和人工确认状态目前没有完整字段。V6 导入时只能标记为“来自指定材料”，不能夸大为已核验教材事实。

## 6. 视频和模型产物

上传视频会生成采样帧、蒙太奇、Word/Markdown/JSON 档案；摄像头会按学习日保存视频片段和分析文本。视频文件本身可以标记为 `real`，模型对其学习状态的解释应标记为 `inferred`。模型配置和密钥不属于学习事件，不得写进事件 payload。

## 7. V5 数据缺口

| 缺口 | 影响 | V6 处理 |
| --- | --- | --- |
| 没有统一 `data_origin` | 无法区分真实、模拟、推断和自述 | 所有新事件强制校验；旧数据保守迁移 |
| 没有统一 `schema_version` | 字段漂移难追踪 | 新表保存 schema 版本和适配报告 |
| 没有身份表 | 同名或不同运行无法可靠合并 | 新增 `students`，旧名只作为显示名 |
| 没有状态快照事务 | 重开后难以回答“当时是什么状态” | 新增不可变 `state_snapshots` |
| 时间格式不统一 | 排序和区间查询容易出错 | V6 接受 ISO 8601，并在适配时记录原时间格式 |
| 文件覆盖且异常吞掉 | 历史可能静默丢失 | 旧文件原样留档，导入失败显式报告 |

## 8. 迁移规则

1. 原对象和原文件不删除。
2. 能确定含义的字段映射到 V6 明确字段；不能确定的字段放入 `legacy` 或 `unknown`。
3. 原 `confidence` 不自动变成状态更新置信度。
4. 没有来源证据的旧状态不标为 `real`。
5. 旧 `episodes`、`errors`、`trajectory` 和历史元数据即使不能转换成 V6 学习事件，也必须保存在原始快照中。
