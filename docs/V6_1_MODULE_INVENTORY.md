# V6.1 模块清单

| 模块 | 职责 | 本次变化 |
| --- | --- | --- |
| `ai_student/student/state.py` | 统一学生状态结构 | 新增 |
| `ai_student/student/knowledge.py` | 知识状态投影与复习调度 | 扩展理解/应用/迁移/遗忘 |
| `ai_student/trajectory/events.py` | 学习事件和状态转移 | 扩展时间、时长、数据源 |
| `ai_student/trajectory/assessments.py` | 评估证据 | 扩展 correctness 等字段 |
| `ai_student/services/state_engine.py` | 统一状态更新入口 | 新增 |
| `ai_student/services/trajectory.py` | 轨迹查询、还原、对比 | 新增 |
| `ai_student/importers/multimodal.py` | 多模态仿真数据集输入 | 新增 |
| `ai_student/importers/content_input.py` | 教材/课件统一输入 | 新增 |
| `ai_student/experiments/uniform_acceleration.py` | 三学生实验 | 新增 |
| `ai_student/ui/v7_dashboard.py` | V7 现代驾驶舱 | 新增 |
| `ai_student/storage/database.py` | SQLite 与迁移 | schema v3 |

兼容保留：`ai_student_legacy.py`、`ai_student_v5/`、`importers/legacy_vault.py`、`integration/legacy_bridge.py`、原 V6 分析与 AI 导师模块。
