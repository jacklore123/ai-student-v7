# Typlore V5.0 全面审计

审计日期：2026-12-14

## 1. 审计范围与基线

本次以用户提供的 GitHub 仓库 `jacklore123/ai-student-v4` 的 `main` 分支作为正式 V5.0 源码基线。审计时远端最新提交为 `a78afef585`（`docs: align v5 release asset names`），本地对应源码目录为：

```text
F:\ai学生\ai-student-v4-main\ai-student-v4-main
```

工作区里另有 `F:\ai学生\AI学生v5\`，它是较早的单文件工作副本；其中包含 4380 天数据生成、视频观察、九字范式库和匀变速七日 Demo。它与正式仓库不是同一个 Git 工作树。本审计以正式仓库为迁移对象，同时把旧副本作为行为参考，避免误把历史实验数据当成正式学生档案。

原运行时原则是“绞杀式重构”：`ai_student_v5.py` 只负责启动，新增能力进入 `ai_student_v5/` 模块，成熟功能继续由 `ai_student_legacy.py` 兼容内核承载。

## 2. 运行基线

审计前确认 Python 为 3.12.10，SQLite 为 3.49.1。正式仓库的现有测试与自检结果如下：

- `python -m unittest discover -s tests -v`：5/5 通过。
- `python -m ai_student_legacy --selftest`：24/24 通过。
- `python ai_student_v5.py --health`：可输出运行目录、依赖版本和模块状态。
- 兼容内核自检中的 4380 天压缩模拟完成，生成了 4380 条 episode、107 个技能、1210 条错误记录和 4380 条记忆记录。

这些数字只证明程序链路可运行和模拟数据能够生成，不证明模拟掌握度等于真实学生效果。

## 3. 目录与调用关系

```text
ai_student_v5.py
  ├─ ai_student_v5/runtime.py         启动运行环境、写 runtime_started
  │    ├─ diagnostics.py              依赖、目录、可写性诊断
  │    ├─ storage.py                  JSONL 事件读写
  │    └─ application.py              会话与学习动作编排
  │         ├─ domain.py              StudentProfile / LearningEvent
  │         └─ ports.py               存储、模型和知识源接口
  ├─ ai_student_v5/providers.py       OpenAI 兼容模型调用
  └─ ai_student_legacy.py             成熟 GUI、模拟、MCTS、投喂、视频与分析
       ├─ AIStudentEngine             学生运行状态和动作执行
       ├─ DataVault                   JSON/CSV/JSONL/Word 持久化
       ├─ MaterialIngestor            教材读取和切分
       ├─ MCTSPlanner                 动作规划
       └─ LLMClient / CameraPanel     模型与视频观察
```

模块化层与兼容内核目前是两条并行的数据路径：模块化层写 `~\.ai_student_v5\learning_events.jsonl`，兼容内核写数据仓库中的 `learning_episodes.jsonl`。两者没有统一的 `student_id`、状态投影和迁移账本。

## 4. 核心模块审计

| 模块 | 输入 | 输出 | 调用关系 | 现存问题 | 迁移风险 |
| --- | --- | --- | --- | --- | --- |
| `StudentState` | 当前认知维度、注意力、疲劳、保持率；动作、知识点难度、榜样目标 | 更新后的五维认知状态、疲劳/注意力、学习效果明细 | 由 `AIStudentEngine.perform_action()` 和 `simulate_days()` 调用 | 只有认知状态，没有身份、学科知识掌握总表或数据来源；“真实/模拟”无法从对象本身判断 | 直接替换会改变模拟公式和 UI 依赖；只能旁路适配 |
| 成长引擎 | `StudentState.apply()`、`GrowthCurve.ideal()`、`MCTSPlanner.greedy_decide()` | 动作效果、轨迹行、episode | `perform_action()` 先调规划器，再更新学生，最后调 `_assess_and_record()` | 正式仓库没有名为 `GrowthEngine` 的类；成长逻辑分散。旧副本有该类但实现不同 | 统一命名前必须先建立两套状态适配，不可把旧副本字段强塞进正式对象 |
| `Episode` | 学习动作、题目、答题结果、前后掌握度、学生状态、时间 | `LearningEpisode` JSON 对象 | `_assess_and_record()` 生成，`DataVault.save_learning_trajectory()` 追加到 JSONL | 正式仓库没有 `Episode` 类，实际等价物是 `LearningEpisode`；没有 `data_origin`、`session_id`、统一 schema 版本 | 把“Episode”机械映射成新事件会混淆学习闭环与原始行为；迁移时保留两者语义 |
| `MCTSPlanner` | 学生快照、绝对学习日、难度、阶段、动作权重 | 最优动作、统计、迭代耗时 | `plan_mcts()`、`simulate_days()` 调用 | 奖励函数是模拟值；没有实验证据证明教学质量提升；策略权重会写回运行状态 | 不能因为接数据库而改写奖励公式；新底座只记录原动作和证据 |
| Rater / 评价 | `StudentState`、课程/榜样曲线、技能状态 | 知识量、等效年龄、榜位、境界、纠偏建议 | `AIStudentEngine.level_rating()` 与 `dual_timeline()` 生成；`DataVault.save_level_rating()` 存 JSON | 正式仓库没有 `Rater` 类；评价字段由引擎方法返回；confidence 没有独立于掌握度定义 | 迁移时保留 `level_rating.json` 原值，不把榜位误写成测评分数 |
| 4380 天时间轴 | `HORIZON_DAYS=4380`、年级起点、sim_day | 年级、年龄、认知阶段、轨迹 CSV、逐日档案 | `AIStudentEngine` 推进；`DataVault` 导出 | 年龄使用 365 天近似；压缩模拟与真实学校校历不同；旧副本还有 4380 个逐日文件夹 | 新库的 `day_index` 必须附时间语义，不能与自然日期或 `sim_day` 混为一谈 |
| 教材投喂 | txt/md/docx/pdf/图片、视觉模型配置 | `MaterialBook`：章、节、知识点、题目、来源文件统计 | `MaterialIngestor` 扫描/读取/切分；`AIStudentEngine.load_material()` 装入；自动动作写入 `LearningEpisode` | PDF/扫描页依赖可选组件和视觉模型；切分是启发式；题目和原文来源没有稳定 ID | 不能把切分结果自动标为真实教材事实；新库需要来源、页码/定位和人工确认状态 |
| 视频观察 | 摄像头帧或 mp4/avi/mov/mkv/wmv 文件 | 录像、采样帧、双模型分析文本、Word/Markdown/JSON 档案 | `CameraWorker` 采集；`run_video_analysis()` 分析；`DataVault.record_day()` 或上传目录归档 | 画面统计和模型描述是推断；存在外部模型调用；错误多被界面提示吸收 | 新事件必须标 `data_origin=real` 仅限实际采集部分，模型结论应标 `inferred` |
| 模块化事件层 | `StudentProfile`、`LearningEvent` | JSONL 行 | `LearningApplication` 与 `RuntimeFacade` 写入 | `LearningEvent` 字段与 V6 契约不一致；没有 SQLite、外键、状态变化或快照 | 直接改类会破坏原测试；需新增 V6 模型和适配器 |
| 数据仓库 | 引擎状态、轨迹、技能、错误、视频分析 | JSON、CSV、JSONL、TXT、DOCX，写入用户数据目录 | `DataVault` 由 GUI 启动、关闭、模拟和视频分析调用 | 文件覆盖、异常吞掉、时间格式不统一；`learning_episodes.jsonl` 可能重复加载 | 迁移必须保留原文件；导入时记录原路径、哈希和未解析字段 |

正式仓库的用户界面通过 `ai_student_legacy.main()` 启动，九个主功能仍保留在兼容内核中：模拟、九字修炼、路径规划、教材投喂、验证、视频观察、对话、设置和评价。V6 数据底座不能替换这些入口，只能旁路记录和读取。

## 5. 数据与持久化现状

- SQLite：当前正式仓库没有 SQLite 数据库，也没有 schema/migration 机制。
- JSON：`level_rating.json`、`skill_states.json` 和逐日档案存在“整文件覆盖”写入。
- CSV：`成长轨迹_4380天.csv` 由内存轨迹整体写出。
- JSONL：模块化 `learning_events.jsonl` 与兼容内核 `learning_episodes.jsonl` 均采用追加写入，但没有统一主键、数据来源和状态快照事务。
- DOCX/TXT：日报、教材地图和使用文档由兼容内核生成。
- 时间：一部分使用本地时间字符串，一部分使用 UTC；V5 JSONL 事件没有时区保证。

高风险点是 `DataVault.load_learning_trajectory()` 和 `_analyze_and_record()` 等多处 `except` 会静默跳过坏记录或返回 `None`。因此“文件存在”不能证明记录完整。V6 导入必须显式报告失败条数，并把原文件整体留档。

## 6. API、模型与外部依赖

兼容内核的 `LLMClient` 支持本地 Ollama 和 OpenAI 兼容 API；模块化 `OpenAICompatibleProvider` 提供统一 `complete()`。二者都可能产生需要标记为 `inferred` 的结论。密钥配置、网络失败和视频视觉分析均不是稳定的学习事实来源。

可选依赖包括 numpy、opencv-python、Pillow、python-docx、pypdf；缺失时部分功能应降级。V6 SQLite 底座只依赖 Python 标准库，不能因此要求安装新的大模型或数据库服务。

## 7. 测试与启动现状

| 入口 | 用途 | 当前结果 |
| --- | --- | --- |
| `python ai_student_v5.py` | 启动 GUI | 入口存在，审计不打开长期 GUI |
| `python ai_student_v5.py --version` | 版本 | V5.0.0 |
| `python ai_student_v5.py --health` | 环境诊断 | 通过 |
| `python ai_student_v5.py --runtime-status` | 模块化事件摘要 | 通过运行时可写 |
| `python -m ai_student_legacy --selftest` | 24 项功能自检 | 24/24 通过 |
| `python -m unittest discover -s tests -v` | 现有架构测试 | 5/5 通过 |
| `--smoke` | GUI 冒烟 | 需 Windows 图形环境 |

## 8. 审计结论

V5.0 是一个“模块化壳 + 成熟单文件兼容内核”的过渡系统。它具备可运行的模拟、规划、评价、教材、视频和多种文件导出能力，但学习事实、状态变化和学生身份没有统一数据契约。当前不能宣称已具备长期可回放的学生成长轨迹，也不能把压缩模拟结果当作真实学习效果。

本阶段只应新增旁路 SQLite 数据底座、统一事件结构、状态变化记录和 V5 状态适配器。不要改写 `StudentState.apply()`、`GrowthCurve.ideal()`、MCTS 奖励或任何现有 UI 行为。
