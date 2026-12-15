# Typlore V7（AI 学生）

V7 是一个从“空白学生”开始，通过学习事件、评估、状态迁移和长期轨迹逐步成长的 AI 学生系统。它不是普通题库或 AI 老师，核心是让 AI 自己成为学生。

## 启动

```powershell
cd "F:\ai学生\V6"
python ai学生v7.py
```

直接双击：

```text
F:\ai学生\ai学生v7.exe
```

## 数据命令

```powershell
python ai学生v7.py --data status
python ai学生v7.py --data import-dataset "F:\数据\students.jsonl"
python ai学生v7.py --data experiment
python ai学生v7.py --data trajectory --student-id student-local
python ai学生v7.py --data inspect-content "F:\课本"
python ai学生v7.py --data report --student-id student-local
```

## 核心结构

- `student/state.py`：统一 StudentState。
- `trajectory/events.py`：LearningEvent、StateTransition、StateSnapshot。
- `trajectory/assessments.py`：AssessmentRecord。
- `services/state_engine.py`：统一状态更新入口。
- `services/trajectory.py`：长期轨迹查询和还原。
- `importers/content_input.py`：课本、课件、视频等统一内容输入。
- `importers/multimodal.py`：多模态仿真学生数据导入。
- `experiments/uniform_acceleration.py`：三学生对照实验。
- `ui/v7_dashboard.py`：V7 驾驶舱。

## 数据来源原则

所有数据必须区分 `real`、`simulated`、`inferred`、`self_reported`。模拟学生数据只能用于模拟实验和流程验证，不能冒充真实学生效果。

## 测试

```powershell
python -m unittest discover -s tests -v
python ai学生v7.py --selftest
```
