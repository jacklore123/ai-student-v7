# Typlore V6.0 认知智能版 · 发布与验收说明

发布日期：2026-12-14

## 1. 交付物

| 文件 | 说明 |
| --- | --- |
| `Typlore_V6.exe` | Windows 桌面主程序（V5 完整界面 + V6 智能驾驶舱） |
| `F:\Typlore V6 智能版.lnk` | 桌面快捷方式，目标为本目录 EXE |
| `README_V6.md` | 使用说明、命令行与边界 |
| `V6_ARCHITECTURE.md` | 架构、数据流与来源语义 |
| `V6_RELEASE_NOTES.md` | 本文件 |
| `V6_MIGRATION_PLAN.md` | 阶段 1–4 完成情况和阶段 5 边界 |
| `启动Typlore V6.bat` | 优先启动 `Typlore_V6.exe`，否则回退 `python V6.py` |
| `运行V6测试.bat` | 运行自动测试 |
| `初始化V6数据库.bat` | 初始化/检查 V6 数据库 |

最终 EXE：

- 大小：80,985,077 字节
- SHA-256：`43BE2A873510BEB79D01F6667B49469D51D4EE94FCF01D34ACBA9FC84D66F35F`

阶段 1 的 `Typlore_V6_Stage1.exe` 与对应 spec 已移入 `build\archive_stage1\` 作为历史产物，不再作为交付入口。

## 2. 最终实现

1. SQLite schema 2，共 12 张表；新增 `knowledge_states`、`analysis_reports`、`import_ledger`、`app_settings`。
2. 学习事件、评估、状态变化、状态快照、诊断报告均由触发器保护为只追加。
3. V5 数据仓库幂等导入：旧 episode → V6 事件 + 评估，旧技能 → 派生投影；错误、评价与文件哈希留档。
4. V5 影子同步桥：V5 保存轨迹后增量同步，来源恒为 `simulated`。
5. 可解释学情分析：掌握度投影、到期复习、薄弱点、高频错因、行动建议与来源提示。
6. 可选 AI 导师：OpenAI 兼容 / 本地 Ollama，证据约束提示词，JSON 校验，证据哈希与模型版本登记，失败回退离线诊断。
7. 手动真实学习记录：来源固定 `self_reported`，与 V5 模拟知识点分命名空间。
8. V6 智能驾驶舱：总览、到期复习、离线/AI 诊断、Markdown 与 JSON 导出、学习记录、导入账本与数据状态。
9. 入口：顶部「V6 智能」菜单、「数据」菜单末尾、`Ctrl+6`；V6 初始化失败不阻断 V5。

## 3. 自动测试

| 项目 | 结果 |
| --- | --- |
| `python -m unittest discover -s tests -v` | **28/28 通过** |
| `python -m ai_student_legacy --selftest` | **24/24 通过** |
| 源码 `python V6.py --smoke` | `SMOKE OK` |
| 源码 `python V6.py --v6-smoke` | 工作台打开、离线报告写入、双菜单存在 |
| EXE `Typlore_V6.exe --smoke` | `SMOKE OK`，退出码 0 |
| EXE `Typlore_V6.exe --v6-smoke` | 退出码 0，工作台与报告验收通过 |

EXE 的 `--v6-smoke` 结果（最终构建）：

```json
{
  "ok": true,
  "ready": true,
  "workbench_opened": true,
  "markdown_chars": 1509,
  "learning_events": 3784,
  "assessments": 3784,
  "knowledge_states": 108,
  "analysis_reports": 6,
  "v6_menu": true,
  "data_menu_v6": true
}
```

## 4. 本机 V5 数据导入验收

对本机 `C:\ai_student_data\数据集` 实际导入结果：

- 旧 episode：3784 条读取，3784 条导入为 V6 事件，3784 条评估；
- `skill_states.json`：78 个技能快照写入派生投影；
- 知识点：108 个；
- 导入账本：4 类来源（episodes / skills / errors / level_rating）；
- 全部旧数据标记 `simulated`；
- 第二次导入走导入账本，无重复事件；
- 离线诊断成功生成 Markdown 报告并写入 `analysis_reports`。

这些数字只证明导入链路与统计链路可用，**不证明 V5 模拟掌握度等于真实学习效果**。

## 5. AI 链路验证说明

- 使用受控假模型验证了：证据提示词构造、JSON 解析、字段校验、置信度上限、模型版本登记、报告持久化、密钥不进入提示词与数据库、异常与非法 JSON 不写报告。
- 使用 mock HTTP 验证了 OpenAI 兼容端点与 Ollama `/api/chat` 的请求构造和密钥脱敏。
- 本次验收**没有**代替用户调用外部付费 API；实际在驾驶舱点击「AI 深度诊断」时，会使用 V5 中当前配置的模型与密钥。未配置或调用失败时，界面会让用户确认后回退离线诊断。

## 6. 已知边界

- 真实学生校准、课堂实验与效果验证未在本版本完成。
- 间隔复习与掌握度投影是透明启发式，不是标准化心理测量。
- 导入器保留无法解析行的告警，不尝试臆测其内容。
- 本机默认 V6 数据库已有本次验收产生的模拟数据和多份离线报告；它们均可通过数据库、导入账本和来源字段追溯。
