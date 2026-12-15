# Typlore V6.1 架构

V6.1 采用模块化单体：每个上下文只依赖清晰接口，数据库是唯一的证据事实源。旧 V5 引擎作为兼容内核，新能力通过旁路与桥接逐步替代。

核心分层：

```text
presentation  → ui/v7_dashboard.py, ui/v6_app.py, legacy App
application   → services/state_engine.py, services/trajectory.py
domain        → student/state.py, trajectory/events.py, trajectory/assessments.py
infrastructure→ storage/database.py, importers/*
intelligence  → intelligence/mentor.py, analytics/*
experiment    → experiments/*
```

面向十万行代码的约束：不在 UI 中计算掌握度；不在导入器直接改状态；任何新状态来源都必须标明 `real/simulated/inferred/self_reported`，并带置信度、时间戳和算法版本。
