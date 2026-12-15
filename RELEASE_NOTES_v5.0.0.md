# AI学生 v5.0.0

## 架构

- 引入模块化领域层：`StudentProfile`、版本化 `LearningEvent`。
- 引入应用层：会话开始、学习记录、会话结束统一编排。
- 引入端口层：学习事件存储、模型提供者、知识源。
- 新增本地优先 JSONL 学习事件仓库。
- 新增 OpenAI 兼容 Provider 适配器和 Provider 目录。
- v4 成熟 GUI、学习模拟、MCTS、九字秘法、教材投喂保留为兼容内核。

## 稳定性与可观测性

- 新增 `--version`、`--health`、`--runtime-status`。
- 新增 5 项架构自动测试和 GitHub Actions CI。
- 完整 v4 引擎自检 24/24 通过。
- 运行环境和可选依赖可以直接诊断。

## 发布文件

- `AI_Student_v5.0_Win7-11_x64.exe`
- `AI_Student_v5.0_Win7-11_x86.exe`

## 验证

- 源码在 Python 3.8 x86/x64 下通过自检。
- 两个单文件 EXE 均通过 GUI 冒烟测试。
- 二进制通过 GitHub Release 分发，不进入源码提交。
