# V6.1 重构方案

## 已完成

- 阶段 1：统一 StudentState。
- 阶段 2：LearningEvent、AssessmentRecord 扩展。
- 阶段 3：StateEngine。
- 阶段 4：StateTransition、StateSnapshot 接入。
- 阶段 5：TrajectoryService。
- 阶段 6：schema v3 可重复迁移。
- 阶段 7：33 项自动化测试。
- 阶段 8：三学生实验。

## 后续

- 把 V5 影子同步逐条接入 transition。
- 为未来 GoalManager、KnowledgeGraph、BlockerDetector、PathPlanner、ActionSelector、ProgressEvaluator 定义真实接口。
- 把认知状态改为多模态观测驱动。
- 增加真实学生校准协议。

原则：不删除旧模块，不制造空壳；算法版本保留历史结果。
