# AI Student v5 架构

> V6.0 在保留本架构的基础上增加了证据底座、影子同步、分析层与智能驾驶舱，
> 最新架构见 [V6_ARCHITECTURE.md](V6_ARCHITECTURE.md)。

## 目标

v5 采用“绞杀式重构”，而不是一次性重写成熟产品：

- 保留 v4 已实现的模拟、GUI、教材投喂和模型接入。
- 将新增能力建立在可测试、可替换的模块边界上。
- 后续按领域逐步迁移，降低一次重写导致功能倒退的风险。

## 分层

```text
ai_student_v5.py
  ├─ ai_student_v5/runtime.py
  │    ├─ application.py       用例编排
  │    ├─ domain.py            学生、学习事件等领域对象
  │    ├─ ports.py             存储、模型、知识检索接口
  │    ├─ storage.py           JSONL 本地事件仓库
  │    ├─ providers.py         OpenAI 兼容模型适配器
  │    └─ diagnostics.py       依赖与运行环境诊断
  └─ ai_student_legacy.py       v4 成熟功能兼容内核
```

## 设计原则

1. **领域与基础设施解耦**  
   应用层只依赖端口，不直接依赖 Ollama、OpenAI 或具体文件格式。

2. **学习事件是一等数据**  
   每次学习动作、错误、纠正和掌握度变化均可写入版本化 JSONL，供训练、分析和回放。

3. **Provider 可替换**  
   本地 Ollama 和云端兼容接口共用统一契约，密钥仅保留在运行时。

4. **失败关闭**  
   损坏的 JSONL 不会被静默忽略；数据契约错误会显式报告。

5. **兼容优先**  
   v4 GUI 和学习引擎在新架构完成迁移前继续工作，不因重构牺牲现有功能。

## 开源项目借鉴

- DeepTutor：统一智能体循环、分层记忆、Provider 适配、插件化能力与稳定回退。
- EduAgent：学生 persona、行为的认知/情感状态、多模态学习数据与可复现实验。
- 本项目原有思想：4380 天成长模拟、榜样对齐、九字秘法、学习轨迹闭环。

## 迁移路线

- v5.0：引入领域事件、存储端口、Provider 契约、诊断与测试；继续使用 v4 兼容内核。
- v5.1：将 `StudentState`、`SkillState`、`LearningEpisode` 迁移到领域包。
- v5.2：将 MCTS 规划器和教材投喂拆成独立服务。
- v5.3：将 Tkinter 单文件拆成 UI 模块，并加入可回放会话工作台。
