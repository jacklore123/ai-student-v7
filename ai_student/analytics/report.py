"""Offline, rule-based diagnostic reports with V6 provenance."""

from __future__ import annotations

from typing import Any, Dict, List

from ai_student.intelligence.contracts import DiagnosticReport


OFFLINE_MODEL_VERSION = "typlore-offline-rules/6.0"


def build_offline_report(snapshot: Dict[str, Any]) -> DiagnosticReport:
    student = snapshot["student"]
    metrics = snapshot["metrics"]
    name = student["display_name"]
    events = int(metrics["events"])
    due = int(metrics["due_reviews"])
    weak = int(metrics["weak_points"])
    average_pct = float(metrics["average_mastery"]) * 100
    accuracy_pct = float(metrics["accuracy"]) * 100

    if events == 0:
        summary = (
            "「%s」目前还没有学习事件。V6 无法判断真实掌握水平，"
            "第一步应记录一次真实学习（学科、知识点、结果与用时），再生成诊断。"
            % name
        )
    else:
        summary = (
            "「%s」已积累 %d 条学习事件、%d 条评估和 %d 个知识点状态；"
            "平均掌握度约 %.0f%%，作答正确率约 %.0f%%。当前有 %d 项复习到期、"
            "%d 个薄弱知识点。%s"
            % (
                name,
                events,
                int(metrics["assessments"]),
                int(metrics["knowledge_points"]),
                average_pct,
                accuracy_pct,
                due,
                weak,
                "建议优先处理到期复习和最高频错因。"
                if (due or weak)
                else "可保持节奏，并继续补充真实学习证据。",
            )
        )

    strengths: List[str] = []
    strong_items = [
        item for item in snapshot["strengths"] if float(item["mastery"]) >= 0.50
    ]
    for item in strong_items[:3]:
        strengths.append(
            "%s：掌握度 %.0f%%，已练习 %d 次"
            % (item["name"], item["mastery_pct"], item["attempts"])
        )
    if not strengths and events:
        strengths.append(
            "已经建立可追踪的学习档案，能够持续比较与纠偏；目前尚未形成高掌握度优势。"
        )
    if not strengths:
        strengths.append("尚未形成可判断的掌握优势。")

    risks: List[str] = []
    if due:
        risks.append("有 %d 个知识点复习到期，继续拖延会削弱保持。" % due)
    if weak:
        risks.append("有 %d 个知识点的掌握度低于 40%%。" % weak)
    for pattern in snapshot["error_patterns"][:3]:
        risks.append(
            "%s累计 %d 次，建议：%s"
            % (pattern["label"], pattern["count"], pattern["correction"])
        )
    if not snapshot["data_quality"]["has_real_evidence"]:
        risks.append("当前没有真实或用户自述证据，所有掌握度只能视为模拟推演。")
    if not risks:
        risks.append("当前未发现明显风险，但样本量仍然有限，不宜据此做高利害判断。")

    next_actions = [
        {
            "title": item["action"] + "：" + item["target"],
            "reason": item["reason"],
            "target": item["target"],
        }
        for item in snapshot["recommendations"][:6]
    ]

    questions: List[str] = []
    focus = (
        snapshot["weak_points"][:1]
        + snapshot["due_reviews"][:1]
        + snapshot["strengths"][:1]
    )
    for item in focus:
        questions.append(
            "你能不看笔记，用自己的话解释「%s」的关键条件和适用场景吗？"
            % item["name"]
        )
        questions.append(
            "在「%s」这类题中，你最容易卡在哪一步？当时是怎么想的？"
            % item["name"]
        )
    if len(focus) >= 1:
        questions.append(
            "如果改动「%s」中的一个条件，原来的结论还成立吗？为什么？"
            % focus[0]["name"]
        )
    if not questions:
        questions = [
            "今天学的哪一个概念，你能用生活例子讲给家人听？",
            "哪一道题虽然做对了，但你说不清为什么？",
            "明天准备先复习哪一项，为什么？",
        ]

    parent_advice = [
        "先请孩子复述思路，再一起看答案；不要用本次模拟掌握度直接评价真实水平。",
        "复习优先于加量：把到期复习拆成 10–15 分钟的短时任务。",
        "每次真实学习后补录一条记录，连续两周后再比较趋势。",
    ]
    limitations = [snapshot["data_quality"]["note"]]
    limitations.append(
        "本报告由离线规则生成，依据间隔复习启发式和可解释统计；"
        "它不是标准化测评，也没有经过因果学习效果验证。"
    )
    if metrics["assessments"] < 10 and events > 0:
        limitations.append("评估样本不足 10 条，掌握度与正确率波动会很大。")

    data_quality = snapshot["data_quality"]
    if events == 0:
        confidence = 0.20
    elif data_quality["has_real_evidence"]:
        confidence = min(0.78, 0.48 + min(0.20, events / 500.0))
    else:
        confidence = 0.38

    return DiagnosticReport(
        kind="offline_diagnosis",
        title="Typlore V6 学情诊断 · " + name,
        summary=summary,
        strengths=strengths,
        risks=risks,
        next_actions=next_actions,
        socratic_questions=questions[:5],
        parent_advice=parent_advice,
        limitations=limitations,
        confidence=confidence,
        data_origin="inferred",
        model_version=OFFLINE_MODEL_VERSION,
        generated_at=snapshot["generated_at"],
    ).validate()


def render_report_markdown(
    report: DiagnosticReport,
    snapshot: Dict[str, Any],
    generation_label: str,
) -> str:
    metrics = snapshot["metrics"]
    origin_counts = snapshot["origin_counts"]
    origin_labels = snapshot["origin_labels"]
    lines = [
        "# " + report.title,
        "",
        "- 生成时间（UTC）：" + report.generated_at,
        "- 生成方式：" + generation_label,
        "- 数据来源标记：" + report.data_origin,
        "- 状态置信度：" + ("%.0f%%" % (report.confidence * 100)),
        "",
        "## 证据概况",
        "",
        "- 学习事件：%d 条；评估：%d 条；知识点：%d 个"
        % (
            int(metrics["events"]),
            int(metrics["assessments"]),
            int(metrics["knowledge_points"]),
        ),
        "- 平均掌握度：%.1f%%；作答正确率：%.1f%%"
        % (float(metrics["average_mastery"]) * 100, float(metrics["accuracy"]) * 100),
        "- 到期复习：%d 项；薄弱知识点：%d 个；活跃日期：%d 天"
        % (
            int(metrics["due_reviews"]),
            int(metrics["weak_points"]),
            int(metrics["active_days"]),
        ),
        "- 事件来源："
        + "，".join(
            "%s %d 条" % (origin_labels[origin], int(count))
            for origin, count in origin_counts.items()
        ),
        "",
        "> 数据边界：" + snapshot["data_quality"]["note"],
        "",
        "## 核心结论",
        "",
        report.summary,
        "",
        "## 已有优势",
        "",
    ]
    lines.extend("- " + item for item in (report.strengths or ["暂无"]))
    lines.extend(["", "## 风险与盲点", ""])
    lines.extend("- " + item for item in (report.risks or ["暂无"]))
    lines.extend(["", "## 下一步行动", ""])
    if report.next_actions:
        for index, item in enumerate(report.next_actions, start=1):
            reason = (" —— " + item["reason"]) if item.get("reason") else ""
            lines.append("%d. %s%s" % (index, item["title"], reason))
    else:
        lines.append("- 暂无")
    lines.extend(["", "## 苏格拉底式提问", ""])
    lines.extend("- " + item for item in (report.socratic_questions or ["暂无"]))
    lines.extend(["", "## 给教师 / 家长的建议", ""])
    lines.extend("- " + item for item in (report.parent_advice or ["暂无"]))
    lines.extend(["", "## 数据边界与限制", ""])
    lines.extend("- " + item for item in (report.limitations or ["暂无"]))
    if report.model_version:
        lines.extend(["", "---", "", "模型/规则版本：" + report.model_version])
    lines.append("")
    return "\n".join(lines)
