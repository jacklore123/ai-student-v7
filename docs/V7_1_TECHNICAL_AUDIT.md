# Typlore V7.1 第一轮技术审计报告

审计时间：2026-12-16

本轮只做审计，不修改源代码。审计对象为 `F:\ai学生\V6`。

## A. 功能清单

### 已存在且可运行

| 功能 | 入口 | 状态 |
| --- | --- | --- |
| 统一学生状态 | `ai_student/student/state.py` | 可运行 |
| 知识状态投影与复习调度 | `ai_student/student/knowledge.py` | 可运行 |
| 学习事件 | `ai_student/trajectory/events.py` | 可运行 |
| 学习评估 | `ai_student/trajectory/assessments.py` | 可运行 |
| 状态转移和快照 | `ai_student/storage/database.py` | 可运行 |
| 统一状态引擎 | `ai_student/services/state_engine.py` | 可运行 |
| 手动学习记录 | `ai_student/services/learning_service.py` | 已接入状态引擎 |
| 长期轨迹 | `ai_student/services/trajectory.py` | 可运行 |
| 离线诊断 | `ai_student/analytics/*` | 可运行 |
| AI Mentor | `ai_student/intelligence/mentor.py` | 可运行 |
| V5 兼容内核 | `ai_student_legacy.py` | 可运行 |
| V5/V6 影子桥 | `ai_student/integration/legacy_bridge.py` | 可运行 |
| 教材/课件输入 | `ai_student/importers/content_input.py` | 文本可运行，多模态待解析 |
| 多模态数据集导入 | `ai_student/importers/multimodal.py` | JSONL/CSV 可运行 |
| 三学生实验 | `ai_student/experiments/uniform_acceleration.py` | 可运行 |
| V7 驾驶舱 | `ai_student/ui/v7_dashboard.py` | 可运行 |
| CLI | `ai_student/cli.py` | 可运行 |
| 单文件构建 | `tools/build_single_file.py` | 可运行 |

## B. 当前架构图

```mermaid
flowchart TD
    UI[V7 Dashboard] --> CLI[CLI]
    UI --> WB[V6 Workbench]
    WB --> LS[LearningService]
    LS --> SE[StateEngine]
    CLI --> SE
    Multimodal[MultimodalDatasetImporter] --> SE
    Experiment[UniformAccelerationExperiment] --> SE
    SE --> DB[(SQLite v3)]
    SE --> Trajectory[TrajectoryService]
    Legacy[V5 Legacy App] --> Bridge[LegacyV6Bridge]
    Bridge --> DB
    Content[ContentIngestor] --> UI
    Mentor[AI Mentor] --> DB
    Analytics[Analytics] --> DB
```

核心原则：新学习记录必须经过 `StateEngine.record_learning()`；旧 V5 通过 Bridge 写入 `simulated` 证据。

## C. 重复代码清单

| 重复点 | 位置 | 影响 | 建议 |
| --- | --- | --- | --- |
| 事件/评估写入 | `LearningService` 曾与 `StateEngine` 重复，已统一 | 已修复 | 继续禁止绕过 StateEngine |
| 时间戳解析 | `trajectory/events.py` 与 `student/knowledge.py` 各有 UTC 处理 | 双实现可能漂移 | 统一到一处 `timeutils` |
| 知识点创建 | `LearningService` 与 `MultimodalDatasetImporter` 各自创建 ID | 逻辑分散 | 抽 `KnowledgeRegistry` |
| V5 与 V6 的 `LearningEvent` | `ai_student_v5/domain.py` 和 `ai_student/trajectory/events.py` | 兼容层双模型 | 保留兼容，新增 adapter 测试 |
| 单文件生成器 | 内嵌全部源码 | 有意的分发副本 | 用同一构建脚本生成，不手改 |

## D. 潜在 Bug 清单

| 编号 | 文件/函数 | 问题 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| B1 | `services/state_engine.py::_recompute_baseline` | 初始快照可能已含种子知识状态，历史重放存在重复累计风险 | 重算结果可能高于真实历史 | 初始基准应只含认知/目标，不含知识投影 |
| B2 | `storage/database.py::record_state_transition` | `_require_student` 和当前状态校验在事务外 | 并发同学生时可能短暂不一致 | 全部放入原子事务，增加唯一约束 |
| B3 | `storage/database.py::_apply_assessment_to_knowledge` | 新字段从证据取数，缺省 fallback 依赖 outcome | 缺字段时解释性不足 | 显式记录使用的算法版本和输入 |
| B4 | `importers/content_input.py::_extract_text` | 视频、音频、图像只是登记，不生成学习事件 | 多模态输入尚未闭环 | V7.1 提供解析器接口和占位事件 |
| B5 | `ui/v7_dashboard.py::open_classic` | 经典窗口在第二个 Toplevel 中运行 | 资源占用高，生命周期管理不足 | 改为独立进程或单窗口分区 |
| B6 | `tools/build_single_file.py` | 单文件源码版本变化会覆盖源码解包目录 | 已避免删除目录，但需回归测试 | 增加“保留用户文件”测试 |
| B7 | `ai_student_legacy.py` | 大量 `except Exception: pass` | 错误可能静默丢失 | 加统一 logger，不改变 UI 流程 |

## E. 数据一致性风险

- 初始状态快照与知识状态种子可能在历史重算中重复累计，见 B1。
- `student_states` 当前状态和 `knowledge_states` 投影分属两个写入路径，必须始终由 StateEngine 同步。
- 旧 V5 影子同步只写 evidence 和 snapshot，未逐条写 transition；完整轨迹仍缺一段。
- 时间戳要求带时区，但 V5 旧数据保存为本地字符串，导入器已保守转换。
- 数据库备份仅在迁移前执行，日常运行没有自动恢复机制。

## F. 安全风险

- API key 以 JSON 文本保存在 `app_settings`，没有加密或系统凭据库。
- `deepseek_key.txt` 已被 `.gitignore` 排除，但运行时仍可能出现在用户目录。
- 导入器不执行远程内容，风险较低；模型响应已做长度和类型校验。
- 单文件源码包包含完整业务代码，需确认发布对象不含敏感配置。

## G. 缺失测试

- 带初始知识种子的历史重算。
- 并发事务和状态转移冲突。
- V5 影子桥逐条 StateTransition。
- 多模态视频/音频/图像的解析接口。
- 单文件升级保留用户文件。
- 文档输入 `.docx/.pptx/.pdf` 的解析。
- API 调用超时、限流和密钥脱敏回归。
- GUI 交互自动化。

## H. 必须保留的功能

- V5 GUI 和 4380 天模拟、九字秘法、教材投喂、视频观察。
- V6 数据底座、V6 智能驾驶舱、V5 影子同步。
- V7 统一状态、状态引擎、轨迹服务、实验。
- SQLite v3 和旧数据迁移。
- 单文件源码和 EXE。

## I. 可以重构的功能

- `StateEngine.recompute_state()`：改为纯历史重放并保存算法版本。
- `LearningPlanner`：从现有 `next_actions()` 抽出规则基线。
- 时间戳/JSON 工具统一到独立基础设施模块。
- 教材与多模态导入统一到 `KnowledgeRegistry`。

## J. 需要重新设计的功能

- 认知状态更新：目前只有规则基线，未来需要多模态观测和证据链。
- 自主学习决策：`next_actions()` 只是启发式，需升级为 `LearningPlanner` 的候选动作与评估闭环。
- 真实学生校准：目前没有真实匿名对照协议，不能声称已验证教学效果。
