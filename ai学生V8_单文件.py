#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Typlore V7 self-contained single-file source.

运行方式：
    python ai学生v7_单文件.py --version
    python ai学生v7_单文件.py --data status
"""
from __future__ import annotations

_SOURCES = {
    'ai_student/__init__.py': r'''
"""Typlore V6 data foundation.

This package is intentionally independent from the V5 GUI. It provides a
small, standard-library-only persistence layer that can run alongside V5 while
the existing learning runtime remains unchanged.
"""

from .storage.database import TyploreStore, default_database_path
from .trajectory.events import LearningEvent, StateTransition

__version__ = "6.0.0"

__all__ = [
    "LearningEvent",
    "StateTransition",
    "TyploreStore",
    "__version__",
    "default_database_path",
]

''',
    'ai_student/__main__.py': r'''
from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())

''',
    'ai_student/analytics/__init__.py': r'''
"""Analytics and decision support built on the V6 data foundation."""

from .engine import LearningAnalytics, stable_hash
from .report import build_offline_report, render_report_markdown

__all__ = [
    "LearningAnalytics",
    "build_offline_report",
    "render_report_markdown",
    "stable_hash",
]

''',
    'ai_student/analytics/engine.py': r'''
"""Deterministic learning analytics over V6 evidence.

Every value in a snapshot is traceable to stored events, assessments or the
derived knowledge projection.  Recommendations are transparent rules, not
validated causal effects of learning.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from ai_student.student.knowledge import KnowledgeStateRecord, parse_utc
from ai_student.storage.database import TyploreStore
from ai_student.student.models import DATA_ORIGINS
from ai_student.trajectory.events import normalize_timestamp, utc_now


ORIGIN_LABELS = {
    "real": "真实采集",
    "simulated": "程序模拟",
    "inferred": "模型/规则推断",
    "self_reported": "用户自述",
}

ERROR_META = {
    "concept": ("概念错误", "重新讲解概念并用生活类比"),
    "formula": ("公式错误", "重新推导公式并做变式练习"),
    "calc": ("计算错误", "放慢步骤、逐行验算"),
    "unit": ("单位错误", "强调单位量纲与换算"),
    "read": ("审题错误", "圈画关键条件、复述题意"),
    "reason": ("推理错误", "拆解为多步小问题逐步推理"),
    "forget": ("知识遗忘", "回看前置知识点并间隔复习"),
    "attention": ("注意力下降", "短暂休息后重新集中"),
    "fatigue": ("疲劳导致", "安排休息恢复"),
    "prereq": ("前置知识缺失", "回到前置知识补课"),
    "model": ("建模错误", "示范建模过程"),
    "misunderstand": ("不理解题意", "逐句翻译题意、举例说明"),
    "guess": ("随机猜错", "要求说明解题依据"),
}


def stable_hash(value: Any) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _mastery_item(state: KnowledgeStateRecord, now: str) -> Dict[str, Any]:
    overdue_days = 0
    if state.next_review_at:
        delta = parse_utc(now) - parse_utc(state.next_review_at)
        overdue_days = max(0, int(delta.total_seconds() // 86400))
    return {
        "knowledge_id": state.knowledge_id,
        "name": state.display_name,
        "subject": state.subject,
        "skill": state.name,
        "chapter": state.chapter,
        "mastery": round(state.mastery, 4),
        "mastery_pct": round(state.mastery * 100, 1),
        "confidence": round(state.confidence, 4),
        "attempts": state.attempts,
        "correct_count": state.correct_count,
        "error_count": state.error_count,
        "accuracy": round(state.accuracy, 4),
        "last_practiced_at": state.last_practiced_at,
        "next_review_at": state.next_review_at,
        "overdue_days": overdue_days,
        "data_origin": state.data_origin,
    }


class LearningAnalytics:
    def __init__(
        self,
        store: TyploreStore,
        now_factory: Callable[[], str] = utc_now,
    ) -> None:
        self.store = store
        self.now_factory = now_factory

    def snapshot(
        self,
        student_id: str,
        at: Optional[str] = None,
    ) -> Dict[str, Any]:
        student = self.store.get_student(student_id)
        if student is None:
            raise ValueError("student does not exist: " + student_id)
        now = normalize_timestamp(at or self.now_factory())
        events = self.store.query_events(student_id)
        assessments = self.store.query_assessments(student_id)
        knowledge = self.store.get_knowledge_states(student_id)

        origin_counts = Counter(event.data_origin for event in events)
        origin_summary = {origin: int(origin_counts.get(origin, 0)) for origin in DATA_ORIGINS}
        event_type_counts = dict(Counter(event.event_type for event in events))
        outcome_counts = dict(Counter(item.outcome for item in assessments))

        attempts = sum(state.attempts for state in knowledge)
        correct_count = sum(state.correct_count for state in knowledge)
        error_count = sum(state.error_count for state in knowledge)
        accuracy = (correct_count / float(attempts)) if attempts else 0.0
        average_mastery = (
            sum(state.mastery for state in knowledge) / len(knowledge)
            if knowledge
            else 0.0
        )

        due_states = [
            state
            for state in knowledge
            if state.next_review_at
            and parse_utc(state.next_review_at) <= parse_utc(now)
        ]
        due_states.sort(key=lambda state: (state.mastery, state.next_review_at or ""))
        due_items = [_mastery_item(state, now) for state in due_states]

        weak_states = [
            state for state in knowledge if state.attempts > 0 and state.mastery < 0.40
        ]
        weak_states.sort(key=lambda state: (state.mastery, -state.attempts))
        if not weak_states:
            weak_states = sorted(
                [state for state in knowledge if state.attempts > 0],
                key=lambda state: state.mastery,
            )[:3]
        weak_items = [_mastery_item(state, now) for state in weak_states[:12]]

        strong_states = [
            state
            for state in knowledge
            if state.attempts >= 2 and state.mastery >= 0.65
        ]
        strong_states.sort(key=lambda state: (-state.mastery, -state.attempts))
        if not strong_states:
            strong_states = sorted(
                [state for state in knowledge if state.attempts > 0],
                key=lambda state: -state.mastery,
            )[:2]
        strength_items = [_mastery_item(state, now) for state in strong_states[:8]]

        error_counter: Counter = Counter()
        misconception_counter: Counter = Counter()
        for assessment in assessments:
            evidence = assessment.evidence if isinstance(assessment.evidence, dict) else {}
            legacy = evidence.get("legacy") if isinstance(evidence.get("legacy"), dict) else {}
            error_type = str(
                legacy.get("error_type") or evidence.get("error_type") or ""
            ).strip()
            if error_type:
                error_counter[error_type] += 1
            misconception = str(
                legacy.get("misconception") or evidence.get("misconception") or ""
            ).strip()
            if misconception:
                misconception_counter[misconception] += 1
        error_patterns = []
        for error_type, count in error_counter.most_common(8):
            label, correction = ERROR_META.get(
                error_type, (error_type, "针对该错误类型做一次专项纠错")
            )
            error_patterns.append(
                {
                    "error_type": error_type,
                    "label": label,
                    "count": int(count),
                    "correction": correction,
                }
            )
        top_misconceptions = [
            {"text": text, "count": int(count)}
            for text, count in misconception_counter.most_common(5)
        ]

        knowledge_by_id = {state.knowledge_id: state for state in knowledge}
        event_dates = Counter(event.timestamp[:10] for event in events)
        recent_events = []
        for event in events[-10:]:
            state = knowledge_by_id.get(event.knowledge_id)
            recent_events.append(
                {
                    "event_id": event.event_id,
                    "timestamp": event.timestamp,
                    "event_type": event.event_type,
                    "subject": event.subject,
                    "knowledge": state.display_name if state else event.knowledge_id,
                    "action": event.action,
                    "data_origin": event.data_origin,
                    "day_index": event.day_index,
                }
            )

        real_evidence_events = int(
            origin_summary.get("real", 0) + origin_summary.get("self_reported", 0)
        )
        simulated_events = int(origin_summary.get("simulated", 0))
        if not events:
            quality_note = "尚无学习事件；任何诊断都只能给出采集建议，不能判断掌握水平。"
        elif real_evidence_events == 0:
            quality_note = (
                "当前事件全部来自程序模拟或模型推断，不能把这些掌握度当作真实学生水平；"
                "建议在 V6 驾驶舱补录真实学习记录后再看趋势。"
            )
        else:
            quality_note = (
                "真实/自述事件 %d 条、模拟事件 %d 条。诊断结论仍需结合来源判断，"
                "模拟部分只用于流程演练。" % (real_evidence_events, simulated_events)
            )

        metrics = {
            "events": len(events),
            "assessments": len(assessments),
            "knowledge_points": len(knowledge),
            "attempts": attempts,
            "correct_count": correct_count,
            "error_count": error_count,
            "accuracy": round(accuracy, 4),
            "average_mastery": round(average_mastery, 4),
            "due_reviews": len(due_states),
            "weak_points": len(weak_states),
            "active_days": len(event_dates),
            "real_evidence_events": real_evidence_events,
            "simulated_events": simulated_events,
            "last_event_at": events[-1].timestamp if events else None,
        }
        recommendations = self._recommendations(
            due_items, weak_items, error_patterns, metrics
        )
        snapshot = {
            "student": {
                "student_id": student.student_id,
                "display_name": student.display_name,
                "status": student.status,
            },
            "generated_at": now,
            "metrics": metrics,
            "origin_counts": origin_summary,
            "origin_labels": {
                origin: ORIGIN_LABELS[origin] for origin in DATA_ORIGINS
            },
            "event_type_counts": event_type_counts,
            "outcome_counts": outcome_counts,
            "error_patterns": error_patterns,
            "top_misconceptions": top_misconceptions,
            "weak_points": weak_items,
            "strengths": strength_items,
            "due_reviews": due_items[:12],
            "recommendations": recommendations,
            "recent_events": recent_events,
            "activity": [
                {"date": date, "count": int(count)}
                for date, count in sorted(event_dates.items())[-14:]
            ],
            "data_quality": {
                "has_real_evidence": real_evidence_events > 0,
                "note": quality_note,
                "dominant_origin": (
                    origin_counts.most_common(1)[0][0] if origin_counts else None
                ),
            },
        }
        return snapshot

    def _recommendations(
        self,
        due_items: List[Dict[str, Any]],
        weak_items: List[Dict[str, Any]],
        error_patterns: List[Dict[str, Any]],
        metrics: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        recommendations: List[Dict[str, Any]] = []
        seen_targets = set()
        for item in due_items[:3]:
            target = item["name"]
            if target in seen_targets:
                continue
            seen_targets.add(target)
            recommendations.append(
                {
                    "action": "间隔复习",
                    "target": target,
                    "knowledge_id": item["knowledge_id"],
                    "reason": "复习到期，当前掌握度 %.0f%%，已超期 %d 天"
                    % (item["mastery_pct"], item["overdue_days"]),
                }
            )
        for item in weak_items[:2]:
            target = item["name"]
            if target in seen_targets:
                continue
            seen_targets.add(target)
            recommendations.append(
                {
                    "action": "补弱精练",
                    "target": target,
                    "knowledge_id": item["knowledge_id"],
                    "reason": "掌握度 %.0f%%，练习 %d 次，正确 %d 次"
                    % (item["mastery_pct"], item["attempts"], item["correct_count"]),
                }
            )
        if error_patterns:
            top = error_patterns[0]
            recommendations.append(
                {
                    "action": "错因专项",
                    "target": top["label"],
                    "knowledge_id": "",
                    "reason": "累计出现 %d 次：%s" % (top["count"], top["correction"]),
                }
            )
        if metrics["due_reviews"] == 0 and metrics["weak_points"] == 0 and metrics["events"]:
            recommendations.append(
                {
                    "action": "保持节奏",
                    "target": "下一组新知识点",
                    "knowledge_id": "",
                    "reason": "当前没有到期复习或明显薄弱点，可适量推进新内容并记录真实证据",
                }
            )
        if not recommendations:
            recommendations.append(
                {
                    "action": "建立证据",
                    "target": "记录一次真实学习",
                    "knowledge_id": "",
                    "reason": "还没有可用于诊断的学习证据",
                }
            )
        return recommendations[:6]

''',
    'ai_student/analytics/report.py': r'''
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

''',
    'ai_student/cli.py': r'''
"""Command line for the Typlore V6 data, analytics and AI mentor layers."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from ai_student.importers.legacy_vault import V5VaultImporter
from ai_student.importers.content_input import ContentIngestor
from ai_student.importers.multimodal import MultimodalDatasetImporter
from ai_student.intelligence.mentor import (
    MentorConfig,
    MentorService,
    MentorUnavailable,
)
from ai_student.services.learning_service import LearningService
from ai_student.services.trajectory import TrajectoryService
from ai_student.storage.database import TyploreStore, default_database_path
from ai_student.student.v5_adapter import V5StateAdapter
from ai_student.trajectory.events import utc_now
from ai_student.experiments.uniform_acceleration import (
    UniformAccelerationExperiment,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ai_student",
        description="Typlore V6 证据底座、学习分析与 AI 导师（不启动 V5 图形界面）",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        help="数据库路径；默认是项目下的 数据/v6/typlore.db",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="创建或检查数据库")
    subparsers.add_parser("status", help="显示各表数量和 schema 状态")
    subparsers.add_parser("students", help="列出学生")

    import_parser = subparsers.add_parser("import-v5", help="导入 V5 state.json")
    import_parser.add_argument("path", metavar="STATE_JSON")
    import_parser.add_argument("--student-id", required=True)
    import_parser.add_argument("--name", help="显示名；默认读取旧 name 字段")

    vault_parser = subparsers.add_parser(
        "import-vault", help="导入 V5 数据仓库（episodes/skills/rating）"
    )
    vault_parser.add_argument("path", metavar="VAULT_DIR")
    vault_parser.add_argument("--student-id", default="student-local")
    vault_parser.add_argument("--name")
    vault_parser.add_argument(
        "--force", action="store_true", help="忽略导入账本，强制重新导入"
    )

    dataset_parser = subparsers.add_parser(
        "import-dataset", help="导入多模态仿真学生数据集 JSONL/CSV"
    )
    dataset_parser.add_argument("path", metavar="DATASET_FILE")
    dataset_parser.add_argument("--name-prefix", default="仿真学生")

    content_parser = subparsers.add_parser(
        "inspect-content", help="解析教材/课件/视频等统一内容输入"
    )
    content_parser.add_argument("path", metavar="FILE_OR_DIR")

    events_parser = subparsers.add_parser("events", help="查询学生的学习事件")
    events_parser.add_argument("--student-id", default="student-local")
    events_parser.add_argument("--start")
    events_parser.add_argument("--end")
    events_parser.add_argument("--event-type")
    events_parser.add_argument("--limit", type=int)

    knowledge_parser = subparsers.add_parser(
        "knowledge", help="查询知识点状态与到期复习"
    )
    knowledge_parser.add_argument("--student-id", default="student-local")
    knowledge_parser.add_argument("--subject")
    knowledge_parser.add_argument("--due-only", action="store_true")

    record_parser = subparsers.add_parser("record", help="记录一次自述学习")
    record_parser.add_argument("--student-id", default="student-local")
    record_parser.add_argument("--subject", required=True)
    record_parser.add_argument("--topic", required=True)
    record_parser.add_argument(
        "--outcome",
        choices=("correct", "partial", "incorrect", "unanswered"),
        default="correct",
    )
    record_parser.add_argument("--action", default="练习")
    record_parser.add_argument("--minutes", type=float)
    record_parser.add_argument("--notes", default="")
    record_parser.add_argument("--error-type", default="")
    record_parser.add_argument(
        "--origin",
        choices=("self_reported", "real"),
        default="self_reported",
    )

    report_parser = subparsers.add_parser(
        "report", help="生成离线诊断；加 --ai 尝试模型诊断"
    )
    report_parser.add_argument("--student-id", default="student-local")
    report_parser.add_argument("--at", help="诊断基准时间（ISO-8601，带时区）")
    report_parser.add_argument("--ai", action="store_true", help="调用已配置的模型")
    report_parser.add_argument("--ai-config", help="V5 配置 JSON 或专用 AI 配置 JSON")
    report_parser.add_argument("--api-url")
    report_parser.add_argument("--api-key-env", default="TYPLORE_AI_API_KEY")
    report_parser.add_argument("--model")
    report_parser.add_argument("--provider", default="remote")
    report_parser.add_argument("--out", help="把 Markdown 报告写入文件")
    report_parser.add_argument("--json", action="store_true", help="输出 JSON")
    report_parser.add_argument("--no-persist", action="store_true")

    reports_parser = subparsers.add_parser("reports", help="列出已保存诊断报告")
    reports_parser.add_argument("--student-id", default="student-local")
    reports_parser.add_argument("--limit", type=int, default=10)

    trajectory_parser = subparsers.add_parser(
        "trajectory", help="查询学生长期学习轨迹或状态对比"
    )
    trajectory_parser.add_argument("--student-id", default="student-local")
    trajectory_parser.add_argument("--at", help="某时刻状态")
    trajectory_parser.add_argument("--knowledge-id")
    trajectory_parser.add_argument(
        "--compare", nargs=2, metavar=("FIRST_AT", "SECOND_AT")
    )

    experiment_parser = subparsers.add_parser(
        "experiment", help="运行匀变速直线运动三学生模拟实验"
    )
    experiment_parser.add_argument("--seed", type=int, default=7)
    return parser


def _emit_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _config_from_file(path: str) -> MentorConfig:
    raw = json.loads(Path(path).expanduser().read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("AI config must be a JSON object")
    # Accept a V5 config file or a compact V6 AI config.
    if "remote" in raw or "local" in raw:
        remote = raw.get("remote") or {}
        local = raw.get("local") or {}
        if remote.get("url") and remote.get("model"):
            return MentorConfig(
                provider="remote",
                base_url=str(remote.get("url") or ""),
                model=str(remote.get("model") or ""),
                api_key=str(remote.get("key") or ""),
                source="v5-config.remote",
            )
        if local.get("base") and local.get("model"):
            return MentorConfig(
                provider="ollama",
                base_url=str(local.get("base") or ""),
                model=str(local.get("model") or ""),
                source="v5-config.local",
            )
    return MentorConfig(
        provider=str(raw.get("provider") or "remote"),
        base_url=str(raw.get("base_url") or raw.get("url") or ""),
        model=str(raw.get("model") or ""),
        api_key=str(raw.get("api_key") or raw.get("key") or ""),
        timeout_seconds=int(raw.get("timeout_seconds") or 120),
        temperature=float(raw.get("temperature") or 0.2),
        source="v6-ai-config",
    )


def _resolve_ai_config(args: argparse.Namespace) -> MentorConfig:
    if args.ai_config:
        return _config_from_file(args.ai_config)
    if args.api_url or args.model:
        return MentorConfig(
            provider=args.provider,
            base_url=args.api_url or "",
            model=args.model or "",
            api_key=os.environ.get(args.api_key_env, ""),
            source="cli",
        )
    env_base = os.environ.get("TYPLORE_AI_BASE_URL", "")
    env_model = os.environ.get("TYPLORE_AI_MODEL", "")
    env_key = os.environ.get("TYPLORE_AI_API_KEY", "")
    if env_base and env_model:
        return MentorConfig(
            provider=os.environ.get("TYPLORE_AI_PROVIDER", "remote"),
            base_url=env_base,
            model=env_model,
            api_key=env_key,
            source="env",
        )
    raise MentorUnavailable(
        "未配置 AI：请设置 TYPLORE_AI_BASE_URL/TYPLORE_AI_MODEL/"
        "TYPLORE_AI_API_KEY，或传入 --ai-config / --api-url / --model"
    )


def _write_report_output(args: argparse.Namespace, result) -> None:
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(result.markdown, encoding="utf-8")
    if args.json:
        _emit_json(
            {
                "report_id": result.report_id,
                "kind": result.report.kind,
                "data_origin": result.report.data_origin,
                "model_version": result.report.model_version,
                "confidence": result.report.confidence,
                "evidence_hash": result.evidence_hash,
                "persisted": result.persisted,
                "markdown": result.markdown,
                "structured": result.report.to_structured(),
            }
        )
    else:
        print(result.markdown)
        if result.persisted:
            print("\n报告编号：" + result.report_id)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    db_path = Path(args.db) if args.db else default_database_path()
    with TyploreStore(db_path) as store:
        if args.command == "init":
            _emit_json(store.validate_schema())
            print("数据库：" + str(store.db_path))
            return 0
        if args.command == "status":
            _emit_json(store.summary())
            return 0
        if args.command == "students":
            _emit_json(
                [
                    {
                        "student_id": student.student_id,
                        "display_name": student.display_name,
                        "status": student.status,
                        "created_at": student.created_at,
                        "updated_at": student.updated_at,
                    }
                    for student in store.list_students()
                ]
            )
            return 0
        if args.command == "import-v5":
            adapter = V5StateAdapter()
            adapted = adapter.read(Path(args.path))
            report = adapter.import_into(
                store,
                adapted,
                student_id=args.student_id,
                display_name=args.name,
            )
            _emit_json(report.to_dict())
            return 0
        if args.command == "import-vault":
            report = V5VaultImporter(store).import_vault(
                Path(args.path),
                student_id=args.student_id,
                display_name=args.name,
                force=args.force,
            )
            _emit_json(report)
            return 0
        if args.command == "import-dataset":
            report = MultimodalDatasetImporter(store).import_dataset(
                Path(args.path),
                display_name_prefix=args.name_prefix,
            )
            _emit_json(report)
            return 0
        if args.command == "inspect-content":
            documents = ContentIngestor().inspect_many([Path(args.path)])
            _emit_json([document.to_dict() for document in documents])
            return 0
        if args.command == "events":
            events = store.query_events(
                student_id=args.student_id,
                start=args.start,
                end=args.end,
                event_type=args.event_type,
                limit=args.limit,
            )
            _emit_json([event.to_dict() for event in events])
            return 0
        if args.command == "knowledge":
            states = store.get_knowledge_states(args.student_id, subject=args.subject)
            rows = []
            for state in states:
                if args.due_only and not state.is_due(utc_now()):
                    continue
                rows.append(state.to_dict())
            _emit_json(rows)
            return 0
        if args.command == "record":
            result = LearningService(store).record_manual_session(
                student_id=args.student_id,
                subject=args.subject,
                topic=args.topic,
                outcome=args.outcome,
                action=args.action,
                data_origin=args.origin,
                minutes=args.minutes,
                notes=args.notes,
                error_type=args.error_type,
            )
            _emit_json(result)
            return 0
        if args.command == "report":
            service = MentorService(store)
            if args.ai:
                try:
                    config = _resolve_ai_config(args)
                    result = service.diagnose(
                        args.student_id,
                        config,
                        at=args.at,
                        persist=not args.no_persist,
                    )
                except MentorUnavailable as exc:
                    print("AI 诊断不可用，已回退到离线规则诊断：" + str(exc))
                    result = service.offline_diagnose(
                        args.student_id,
                        at=args.at,
                        persist=not args.no_persist,
                    )
            else:
                result = service.offline_diagnose(
                    args.student_id,
                    at=args.at,
                    persist=not args.no_persist,
                )
            _write_report_output(args, result)
            return 0
        if args.command == "reports":
            _emit_json(
                [
                    {
                        "report_id": item["report_id"],
                        "kind": item["kind"],
                        "model_version": item["model_version"],
                        "data_origin": item["data_origin"],
                        "title": item["title"],
                        "created_at": item["created_at"],
                        "evidence_hash": item["evidence_hash"],
                    }
                    for item in store.list_analysis_reports(
                        args.student_id, limit=args.limit
                    )
                ]
            )
            return 0
        if args.command == "trajectory":
            service = TrajectoryService(store)
            if args.compare:
                _emit_json(
                    service.compare(
                        args.student_id, args.compare[0], args.compare[1]
                    )
                )
                return 0
            if args.knowledge_id:
                _emit_json(
                    service.knowledge_progression(
                        args.student_id, args.knowledge_id
                    )
                )
                return 0
            if args.at:
                _emit_json(service.state_at(args.student_id, args.at))
                return 0
            _emit_json(service.timeline(args.student_id))
            return 0
        if args.command == "experiment":
            _emit_json(
                UniformAccelerationExperiment(store, seed=args.seed).run()
            )
            return 0
    return 2

''',
    'ai_student/experiments/__init__.py': r'''
"""Reproducible simulated-student experiments."""

from .uniform_acceleration import UniformAccelerationExperiment

__all__ = ["UniformAccelerationExperiment"]

''',
    'ai_student/experiments/uniform_acceleration.py': r'''
"""Repeatable three-student experiment for 匀变速直线运动.

The experiment proves only that different initial states produce different
trajectories inside the simulator.  Blockers are inferred from observed
assessment evidence, not read from a preset ``blocker_hint``.  All generated
data are explicitly ``simulated``.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple
from uuid import uuid4

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent


SUBJECT = "物理"
CHAPTER = "必修一·匀变速直线运动"

KNOWLEDGE_POINTS = {
    "K-ACC-CONCEPT": {
        "name": "加速度概念",
        "difficulty": 0.35,
        "prerequisites": [],
    },
    "K-FORMULA": {
        "name": "匀变速运动公式",
        "difficulty": 0.55,
        "prerequisites": ["K-ACC-CONCEPT"],
    },
    "K-GRAPH": {
        "name": "v-t图像分析",
        "difficulty": 0.60,
        "prerequisites": ["K-ACC-CONCEPT"],
    },
    "K-TRANSFER": {
        "name": "追及相遇问题",
        "difficulty": 0.75,
        "prerequisites": ["K-FORMULA", "K-GRAPH"],
    },
}

STUDENTS = {
    "A": {
        "display_name": "学生A·数学基础好",
        "initial": {
            "K-ACC-CONCEPT": 0.20,
            "K-FORMULA": 0.45,
            "K-GRAPH": 0.40,
            "K-TRANSFER": 0.15,
        },
        "cognitive": {"attention": 0.82, "fatigue": 0.18, "motivation": 0.70},
        "initial_hypothesis": "加速度方向理解弱",
    },
    "B": {
        "display_name": "学生B·公式推导弱",
        "initial": {
            "K-ACC-CONCEPT": 0.50,
            "K-FORMULA": 0.15,
            "K-GRAPH": 0.35,
            "K-TRANSFER": 0.10,
        },
        "cognitive": {"attention": 0.75, "fatigue": 0.25, "motivation": 0.65},
        "initial_hypothesis": "公式推导与计算弱",
    },
    "C": {
        "display_name": "学生C·图像分析弱",
        "initial": {
            "K-ACC-CONCEPT": 0.55,
            "K-FORMULA": 0.45,
            "K-GRAPH": 0.10,
            "K-TRANSFER": 0.20,
        },
        "cognitive": {"attention": 0.70, "fatigue": 0.20, "motivation": 0.72},
        "initial_hypothesis": "v-t图像读图弱",
    },
}


def _ts(day: int, hour: int = 8) -> str:
    base = datetime(2026, 9, 1, hour, 0, 0, tzinfo=timezone.utc)
    return (
        (base + timedelta(days=day))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


class UniformAccelerationExperiment:
    """Fixed goal, different initial states, evidence-derived routes."""

    def __init__(self, store: TyploreStore, seed: int = 7) -> None:
        self.store = store
        self.seed = int(seed)
        self.run_id = (
            datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            + "-"
            + uuid4().hex[:6]
        )
        self.engine = StateEngine(store)

    def student_id(self, profile: str) -> str:
        return "exp-" + profile + "-" + self.run_id

    def _prepare_student(self, profile: str) -> None:
        spec = STUDENTS[profile]
        student_id = self.student_id(profile)
        if self.store.get_student(student_id) is None:
            self.store.create_student(
                student_id,
                spec["display_name"],
                metadata={
                    "age": 15.0,
                    "current_goal": "理解并应用匀变速直线运动",
                    "cognitive_state": {
                        **spec["cognitive"],
                        "confusion": 0.35,
                        "source": "simulated",
                        "algorithm_version": "experiment-profile/2",
                    },
                    "memory_state": {
                        "initial_hypothesis": spec["initial_hypothesis"],
                    },
                    "data_origin": "simulated",
                },
                timestamp=_ts(0),
            )
        for knowledge_id, point in KNOWLEDGE_POINTS.items():
            self.store.upsert_knowledge_point(
                knowledge_id=knowledge_id,
                subject=SUBJECT,
                chapter=CHAPTER,
                name=point["name"],
                description=point["name"],
                difficulty=point["difficulty"],
                prerequisites=point["prerequisites"],
                data_origin="simulated",
                timestamp=_ts(0),
            )
            self.store.seed_knowledge_state(
                student_id=student_id,
                knowledge_id=knowledge_id,
                mastery=spec["initial"][knowledge_id],
                confidence=0.65,
                data_origin="simulated",
                timestamp=_ts(0),
                understanding=spec["initial"][knowledge_id] * 0.8,
                application=spec["initial"][knowledge_id] * 0.6,
                transfer=spec["initial"][knowledge_id] * 0.4,
            )
        self.engine.ensure_state(student_id, _ts(0))

    def _outcome(self, rng: random.Random, profile: str, knowledge_id: str, step: int) -> str:
        initial = STUDENTS[profile]["initial"][knowledge_id]
        difficulty = KNOWLEDGE_POINTS[knowledge_id]["difficulty"]
        practice_effect = min(0.20, step * 0.025)
        chance = _clamp(initial + 0.35 - difficulty * 0.35 + practice_effect)
        if rng.random() < chance:
            return "correct"
        if rng.random() < 0.25:
            return "partial"
        return "incorrect"

    def _practice(
        self,
        profile: str,
        knowledge_id: str,
        day: int,
        step: int,
        action: str,
        rng: random.Random,
        delayed: bool = False,
    ) -> Dict[str, Any]:
        student_id = self.student_id(profile)
        point = KNOWLEDGE_POINTS[knowledge_id]
        outcome = self._outcome(rng, profile, knowledge_id, step)
        score = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}[outcome]
        evidence = {
            "profile": profile,
            "step": step,
            "delayed": delayed,
            "difficulty": point["difficulty"],
            "understanding": 0.2 + 0.8 * score,
            "application": 0.1 + 0.8 * score,
            "transfer": 0.0 if step < 2 else 0.1 + 0.6 * score,
            "error_type": "concept" if outcome == "incorrect" else "",
        }
        event = LearningEvent(
            student_id=student_id,
            timestamp=_ts(day),
            day_index=day,
            session_id=self.run_id,
            event_type="practice",
            subject=SUBJECT,
            knowledge_id=knowledge_id,
            action=action,
            input={
                "profile": profile,
                "step": step,
                "seed": self.seed,
                "question": point["name"] + "·模拟题",
                "delayed": delayed,
            },
            observation={"outcome": outcome},
            evidence_source="uniform_acceleration_experiment",
            data_origin="simulated",
            duration_seconds=20.0,
            data_source="simulated_experiment",
        )
        assessment = AssessmentRecord(
            student_id=student_id,
            knowledge_id=knowledge_id,
            timestamp=_ts(day),
            outcome=outcome,
            score=score,
            max_score=1.0,
            evidence=evidence,
            data_origin="simulated",
            model_version="experiment-rules/2",
            correctness=outcome == "correct",
            understanding=evidence["understanding"],
            application=evidence["application"],
            transfer=evidence["transfer"],
            difficulty=point["difficulty"],
            hints_used=1 if outcome == "incorrect" else 0,
            attempts=1,
        )
        result = self.engine.record_learning(
            student_id,
            event,
            assessment,
            confidence=0.9,
            update_method="experiment-evidence-route/2",
        )
        return {**result, "outcome": outcome, "knowledge_id": knowledge_id}

    def _infer_blockers(
        self,
        student_id: str,
        practices: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        errors: Dict[str, List[str]] = {}
        for item in practices:
            if item["outcome"] in ("incorrect", "partial"):
                errors.setdefault(item["knowledge_id"], []).append(item["outcome"])
        ranked = sorted(
            errors.items(),
            key=lambda pair: (-len(pair[1]), pair[0]),
        )
        blockers = []
        for knowledge_id, outcomes in ranked[:2]:
            point = KNOWLEDGE_POINTS[knowledge_id]
            blockers.append(
                {
                    "knowledge_id": knowledge_id,
                    "name": point["name"],
                    "observed_errors": len(outcomes),
                    "error_outcomes": outcomes,
                    "inference": "由模拟答题证据识别出的薄弱知识点",
                    "data_origin": "simulated",
                }
            )
        return blockers

    def _choose_actions(
        self,
        blockers: List[Dict[str, Any]],
        rng: random.Random,
    ) -> List[Dict[str, Any]]:
        actions: List[Dict[str, Any]] = []
        if not blockers:
            return [{"action": "推进新知", "target": "下一知识点", "reason": "无薄弱点"}]
        for index, blocker in enumerate(blockers):
            kind = ("专项重学", "变式练习", "迁移练习")[index % 3]
            actions.append(
                {
                    "action": kind,
                    "target": blocker["knowledge_id"],
                    "name": blocker["name"],
                    "reason": "薄弱点 " + blocker["name"],
                }
            )
        rng.shuffle(actions)
        return actions

    def run(self) -> Dict[str, Any]:
        for profile in STUDENTS:
            self._prepare_student(profile)

        return self.run_strategy("rule")

    def run_strategy(self, strategy: str = "rule") -> Dict[str, Any]:
        if strategy not in ("fixed", "random", "rule", "search"):
            raise ValueError("unsupported strategy: " + strategy)
        for profile in STUDENTS:
            self._prepare_student(profile)

        fixed_sequence = [
            ("K-ACC-CONCEPT", 1, "概念学习"),
            ("K-FORMULA", 2, "公式推导"),
            ("K-GRAPH", 3, "图像分析"),
            ("K-FORMULA", 4, "公式应用"),
            ("K-GRAPH", 5, "图像迁移"),
            ("K-TRANSFER", 6, "追及相遇"),
        ]
        per_student: Dict[str, Any] = {}
        for profile_index, profile in enumerate(STUDENTS):
            student_id = self.student_id(profile)
            rng = random.Random(self.seed * 1000 + profile_index)
            base_sequence = self._sequence_for(strategy, profile, rng, fixed_sequence)
            practices: List[Dict[str, Any]] = []
            for index, (knowledge_id, day, action) in enumerate(base_sequence, start=1):
                practices.append(
                    self._practice(profile, knowledge_id, day, index, action, rng)
                )

            blockers = self._infer_blockers(student_id, practices)
            selected_actions = self._choose_actions(blockers, random.Random(self.seed + profile_index))

            delayed_day = 13
            before_delay = next(
                item
                for item in practices
                if item["knowledge_id"] == "K-TRANSFER"
            )["after_state"]["knowledge_state"]["K-TRANSFER"]["mastery"]
            delayed = self._practice(
                profile,
                "K-TRANSFER",
                delayed_day,
                7,
                "延迟复测",
                rng,
                delayed=True,
            )
            after_delay = delayed["after_state"]["knowledge_state"]["K-TRANSFER"]["mastery"]
            states = self.store.get_knowledge_states(student_id)
            final_mastery = {
                state.knowledge_id: state.mastery for state in states
            }
            initial = STUDENTS[profile]["initial"]
            observed_errors = [
                {
                    "knowledge_id": item["knowledge_id"],
                    "outcome": item["outcome"],
                    "timestamp": item["after_state"].get("updated_at"),
                }
                for item in practices
                if item["outcome"] in ("incorrect", "partial")
            ]
            correct_count = sum(
                1 for item in practices + [delayed] if item["outcome"] == "correct"
            )
            answered = len(practices) + 1
            per_student[profile] = {
                "student_id": student_id,
                "display_name": STUDENTS[profile]["display_name"],
                "initial_state": {
                    "knowledge": initial,
                    "cognitive": STUDENTS[profile]["cognitive"],
                    "data_origin": "simulated",
                },
                "observed_errors": observed_errors,
                "inferred_blockers": blockers,
                "initial_hypothesis": STUDENTS[profile]["initial_hypothesis"],
                "selected_actions": selected_actions,
                "state_changes": {
                    "initial_mastery": sum(initial.values()) / len(initial),
                    "final_mastery": sum(final_mastery.values()) / len(final_mastery),
                    "transfer_before_delay": before_delay,
                    "transfer_after_delay": after_delay,
                },
                "delayed_review": {
                    "before": before_delay,
                    "after": after_delay,
                    "retention_ratio": after_delay / max(1e-9, before_delay),
                },
                "metrics": {
                    "correct_rate": correct_count / float(answered),
                    "mastery_gain": round(
                        sum(final_mastery.values()) / len(final_mastery)
                        - sum(initial.values()) / len(initial),
                        4,
                    ),
                },
                "trajectory": [
                    item["after_state"]["knowledge_state"][knowledge_id]["mastery"]
                    for item, (knowledge_id, _day, _action) in zip(
                        practices, base_sequence
                    )
                ],
                "data_origin": "simulated",
            }

        return {
            "experiment": "匀变速直线运动三学生证据驱动对照",
            "run_id": self.run_id,
            "seed": self.seed,
            "strategy": strategy,
            "data_origin": "simulated",
            "students": per_student,
            "conclusion": {
                "different_initial_states": True,
                "different_inferred_blockers": (
                    len(
                        {
                            tuple(
                                blocker["knowledge_id"]
                                for blocker in item["inferred_blockers"]
                            )
                            for item in per_student.values()
                        }
                    )
                    > 1
                ),
                "different_trajectories": (
                    len(
                        {
                            tuple(round(value, 4) for value in item["trajectory"])
                            for item in per_student.values()
                        }
                    )
                    > 1
                ),
                "limitation": "模拟环境内有效，不等同真实学生学习效果",
            },
        }

    def _sequence_for(
        self,
        strategy: str,
        profile: str,
        rng: random.Random,
        fixed_sequence: List[Tuple[str, int, str]],
    ) -> List[Tuple[str, int, str]]:
        if strategy == "fixed":
            return list(fixed_sequence)
        if strategy == "random":
            shuffled = list(fixed_sequence)
            rng.shuffle(shuffled)
            return shuffled
        if strategy == "search":
            ordered = sorted(
                fixed_sequence,
                key=lambda item: (
                    KNOWLEDGE_POINTS[item[0]]["difficulty"],
                    item[1],
                ),
            )
            return ordered
        # Rule: start from the weakest initial knowledge and keep fixed days.
        ordered = sorted(
            fixed_sequence,
            key=lambda item: STUDENTS[profile]["initial"][item[0]],
        )
        return ordered

    def compare_strategies(self) -> Dict[str, Any]:
        strategies = ("fixed", "random", "rule", "search")
        rows = []
        for strategy in strategies:
            experiment = UniformAccelerationExperiment(self.store, seed=self.seed)
            report = experiment.run_strategy(strategy)
            for profile, item in report["students"].items():
                rows.append(
                    {
                        "strategy": strategy,
                        "profile": profile,
                        "correct_rate": item["metrics"]["correct_rate"],
                        "mastery_gain": item["metrics"]["mastery_gain"],
                        "retention_ratio": item["delayed_review"]["retention_ratio"],
                    }
                )
        return {
            "run_id": self.run_id,
            "seed": self.seed,
            "strategies": list(strategies),
            "rows": rows,
            "data_origin": "simulated",
        }

''',
    'ai_student/importers/__init__.py': r'''
"""Importers for legacy Typlore V5 artifacts."""

from .legacy_vault import LegacyVaultPaths, V5VaultImporter, legacy_knowledge_id
from .content_input import ContentIngestor, MaterialDocument
from .multimodal import MultimodalDatasetError, MultimodalDatasetImporter

__all__ = [
    "LegacyVaultPaths",
    "ContentIngestor",
    "MaterialDocument",
    "MultimodalDatasetError",
    "MultimodalDatasetImporter",
    "V5VaultImporter",
    "legacy_knowledge_id",
]

''',
    'ai_student/importers/content_input.py': r'''
"""Unified content-input boundary for V7.

Textbook/lesson material enters through one interface.  The parser returns a
normalized ``MaterialDocument``; text is extracted when a standard library
parser exists, and video/audio/image files keep their original path and are
marked as pending multimodal analysis rather than being silently treated as
empty text.
"""

from __future__ import annotations

import csv
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


SUPPORTED_EXTENSIONS = {
    ".txt": "text",
    ".md": "text",
    ".json": "structured_text",
    ".jsonl": "structured_records",
    ".csv": "structured_records",
    ".docx": "word_text",
    ".pptx": "presentation_text",
    ".pdf": "pdf_text",
    ".mp4": "video",
    ".mov": "video",
    ".mkv": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
}


@dataclass
class MaterialDocument:
    source_path: str
    kind: str
    text: str = ""
    pages: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    pending_modalities: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "kind": self.kind,
            "text_chars": len(self.text),
            "pages": self.pages,
            "metadata": self.metadata,
            "warnings": self.warnings,
            "pending_modalities": self.pending_modalities,
        }


def _docx_text(path: Path) -> str:
    try:
        import docx
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("python-docx is required to read .docx") from exc
    document = docx.Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def _pptx_text(path: Path) -> str:
    try:
        from pptx import Presentation
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("python-pptx is required to read .pptx") from exc
    presentation = Presentation(str(path))
    parts: List[str] = []
    for number, slide in enumerate(presentation.slides, start=1):
        lines = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text.strip():
                lines.append(shape.text.strip())
        parts.append("【第%d页】\n%s" % (number, "\n".join(lines)))
    return "\n\n".join(parts)


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("pypdf is required to read .pdf") from exc
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(pages)


def _extract_text(path: Path, kind: str) -> str:
    if kind == "text":
        return path.read_text(encoding="utf-8-sig", errors="replace")
    if kind == "word_text":
        return _docx_text(path)
    if kind == "presentation_text":
        return _pptx_text(path)
    if kind == "pdf_text":
        return _pdf_text(path)
    if kind == "structured_text":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return json.dumps(data, ensure_ascii=False, indent=1)
    if kind == "structured_records":
        rows: List[str] = []
        if path.suffix.lower() == ".jsonl":
            with path.open("r", encoding="utf-8-sig") as handle:
                for line in handle:
                    if line.strip():
                        rows.append(json.dumps(json.loads(line), ensure_ascii=False))
        else:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    rows.append(json.dumps(row, ensure_ascii=False))
        return "\n".join(rows)
    return ""


class ContentIngestor:
    """Read a file/folder and produce normalized material documents."""

    def inspect(self, path: Path) -> MaterialDocument:
        path = Path(path).expanduser().resolve()
        suffix = path.suffix.lower()
        kind = SUPPORTED_EXTENSIONS.get(suffix, "unsupported")
        metadata = {
            "name": path.name,
            "size": path.stat().st_size if path.exists() else None,
            "extension": suffix,
        }
        if kind == "unsupported":
            return MaterialDocument(
                source_path=str(path),
                kind=kind,
                metadata=metadata,
                warnings=["不支持的文件类型：" + suffix],
            )
        if kind in ("video", "audio", "image"):
            return MaterialDocument(
                source_path=str(path),
                kind=kind,
                metadata=metadata,
                pending_modalities=[kind],
                warnings=["多模态文件已登记，等待后续视觉/语音解析器"],
            )
        text = _extract_text(path, kind)
        if len(text.strip()) < 40:
            warnings = ["文本内容过少，可能是扫描件或图片型教材"]
            pending = ["image"] if kind == "pdf_text" else []
        else:
            warnings = []
            pending = []
        return MaterialDocument(
            source_path=str(path),
            kind=kind,
            text=text,
            metadata=metadata,
            warnings=warnings,
            pending_modalities=pending,
        )

    def inspect_many(self, paths: List[Path]) -> List[MaterialDocument]:
        documents: List[MaterialDocument] = []
        for path in paths:
            path = Path(path)
            if path.is_dir():
                for child in sorted(path.rglob("*")):
                    if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                        documents.append(self.inspect(child))
            elif path.is_file():
                documents.append(self.inspect(path))
        return documents

''',
    'ai_student/importers/legacy_vault.py': r'''
"""Loss-aware, idempotent importer for the V5 data warehouse.

The V5 warehouse is a directory containing JSON/JSONL files such as
``learning_episodes.jsonl`` and ``skill_states.json``.  This importer never
changes those files.  It maps each episode into one V6 learning event and one
assessment, seeds the knowledge projection from ``skill_states.json`` when
available, and stores the full V5 metadata snapshot for later inspection.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ai_student.storage.database import TyploreStore
from ai_student.student.knowledge import format_utc
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, utc_now


def legacy_knowledge_id(subject: str, name: str) -> str:
    """Stable V6 identifier derived from a V5 subject + skill name pair."""

    payload = (subject or "").strip() + "\x1f" + (name or "").strip()
    return "v5-" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LegacyVaultPaths:
    root: Path
    dataset_dir: Path

    @property
    def episodes(self) -> Path:
        return self.dataset_dir / "learning_episodes.jsonl"

    @property
    def skills(self) -> Path:
        return self.dataset_dir / "skill_states.json"

    @property
    def errors(self) -> Path:
        return self.dataset_dir / "errors.jsonl"

    @property
    def memory(self) -> Path:
        return self.dataset_dir / "memory_records.jsonl"

    @property
    def level_rating(self) -> Path:
        return self.dataset_dir / "level_rating.json"

    @property
    def state_json(self) -> Path:
        for candidate in (
            self.root / "state.json",
            self.root / "数据" / "state.json",
            self.root / "state" / "state.json",
        ):
            if candidate.is_file():
                return candidate
        return self.root / "state.json"

    @classmethod
    def resolve(cls, path: Path) -> "LegacyVaultPaths":
        root = Path(path).expanduser().resolve()
        if root.is_file():
            root = root.parent
        if (root / "learning_episodes.jsonl").is_file():
            dataset = root
        elif (root / "数据集").is_dir():
            dataset = root / "数据集"
        else:
            # Allow passing a state / data folder that only contains state.json.
            dataset = root
        return cls(root=root, dataset_dir=dataset)

    def available_files(self) -> Dict[str, Path]:
        found = {}
        for name in ("episodes", "skills", "errors", "memory", "level_rating"):
            path = getattr(self, name)
            if path.is_file():
                found[name] = path
        return found


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp01(value: Any, default: float = 0.0) -> float:
    return max(0.0, min(1.0, _coerce_float(value, default)))


def _parse_legacy_timestamp(
    value: Any,
    fallback: str,
) -> Tuple[str, bool]:
    """Return a UTC timestamp and whether the fallback was used.

    V5 stores naive local timestamps with second precision.  A naive legacy
    value is interpreted in the machine's local timezone before conversion to
    UTC; this is recorded in the import report rather than silently treated as
    UTC.
    """

    if isinstance(value, str) and value.strip():
        text = value.strip()
        parse_text = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(parse_text)
            if parsed.tzinfo is None:
                parsed = parsed.astimezone()
            return format_utc(parsed), False
        except ValueError:
            return fallback, True
    return fallback, True


def _resolve_knowledge(episode: Dict[str, Any]) -> Tuple[str, str, str, str]:
    subject = str(episode.get("subject") or "unknown").strip() or "unknown"
    name = str(episode.get("skill") or episode.get("knowledge") or "").strip()
    if not name:
        name = "未命名知识点"
    chapter = str(episode.get("chapter") or "").strip()
    return legacy_knowledge_id(subject, name), subject, name, chapter


def _episode_outcome(episode: Dict[str, Any]) -> Optional[str]:
    correct = episode.get("correct")
    if correct is True:
        return "correct"
    if correct is False:
        return "retry_correct" if episode.get("retry_correct") else "incorrect"
    if episode.get("learning_action") == "xiuxi" or episode.get("question") == "(休息恢复)":
        return "rest"
    return None


def _episode_timestamp(episode: Dict[str, Any], fallback: str) -> Tuple[str, bool]:
    return _parse_legacy_timestamp(episode.get("timestamp"), fallback)


def _episode_id(episode: Dict[str, Any], raw_line: str) -> str:
    identifier = str(episode.get("episode_id") or "").strip()
    if identifier:
        return identifier
    return "line-" + _sha256_text(raw_line)[:24]


def _event_id_for_episode(episode_id: str) -> str:
    return "v5ep-" + episode_id


def _assessment_id_for_episode(episode_id: str) -> str:
    return "v5as-" + episode_id


@dataclass
class _FileImportResult:
    source_kind: str
    path: str
    sha256: str
    skipped_unchanged: bool = False
    report: Dict[str, Any] = field(default_factory=dict)


class V5VaultImporter:
    """Import a V5 warehouse into a TyploreStore without touching V5 files."""

    MODEL_VERSION = "v5-rule-engine"

    def __init__(self, store: TyploreStore, now: Optional[str] = None) -> None:
        self.store = store
        self.now = now or utc_now()
        self._warnings: List[str] = []

    def import_vault(
        self,
        vault_path: Path,
        student_id: str,
        display_name: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        paths = LegacyVaultPaths.resolve(vault_path)
        files = paths.available_files()
        if not files:
            raise ValueError(
                "未找到 V5 学习数据文件: " + str(paths.dataset_dir)
            )
        self._warnings = []
        if self.store.get_student(student_id) is None:
            inferred_name = self._infer_display_name(paths) or "V5 学生"
            self.store.create_student(
                student_id=student_id,
                display_name=display_name or inferred_name,
                metadata={
                    "importer": "V5VaultImporter/1",
                    "legacy_vault": str(paths.root),
                },
            )
        elif display_name:
            self.store.update_student_display_name(student_id, display_name)

        self.store.register_model_version(
            model_version=self.MODEL_VERSION,
            provider="typlore-local",
            model_name="AIStudentEngine",
            purpose="legacy-rule-simulation",
            metadata={"imported_from": "V5.0"},
            data_origin="simulated",
            timestamp=self.now,
        )

        hashes: Dict[str, str] = {}
        for name, path in files.items():
            hashes[name] = _sha256_file(path)

        episode_result = self._import_episodes(
            paths, student_id, files, hashes, force
        )
        skill_result = self._import_skills(
            paths, student_id, files, hashes, force, episode_result
        )

        snapshot_id = self._write_v5_snapshot(
            paths, student_id, files, hashes, episode_result, skill_result
        )

        report: Dict[str, Any] = {
            "ok": True,
            "student_id": student_id,
            "vault_root": str(paths.root),
            "dataset_dir": str(paths.dataset_dir),
            "source_hashes": hashes,
            "files": sorted(files),
            "episodes": episode_result.report,
            "skills": skill_result.report,
            "warnings": list(dict.fromkeys(self._warnings)),
            "snapshot_id": snapshot_id,
            "imported_at": self.now,
        }
        report["knowledge_states"] = len(
            self.store.get_knowledge_states(student_id)
        )
        return report

    # ----------------------------------------------------------- episodes --
    def _existing_event_ids(self, student_id: str) -> set:
        existing = set()
        for event in self.store.query_events(student_id):
            existing.add(event.event_id)
        return existing

    def _import_episodes(
        self,
        paths: LegacyVaultPaths,
        student_id: str,
        files: Dict[str, Path],
        hashes: Dict[str, str],
        force: bool,
    ) -> _FileImportResult:
        result = _FileImportResult(
            source_kind="v5.episodes",
            path=str(paths.episodes),
            sha256=hashes.get("episodes", ""),
        )
        if "episodes" not in files:
            result.report = {"present": False}
            return result
        if not force and self.store.find_import(
            student_id, "v5.episodes", result.sha256
        ) is not None:
            result.skipped_unchanged = True
            result.report = {"present": True, "skipped_unchanged": True}
            return result

        self._episode_rows: List[Dict[str, Any]] = []
        invalid = 0
        read = 0
        for line in paths.episodes.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            read += 1
            try:
                episode = json.loads(line)
            except json.JSONDecodeError:
                invalid += 1
                continue
            if not isinstance(episode, dict):
                invalid += 1
                continue
            self._episode_rows.append({"raw_line": line, "episode": episode})

        existing = self._existing_event_ids(student_id)
        imported_events = 0
        imported_assessments = 0
        already_imported = 0
        timestamp_fallbacks = 0
        episode_timestamps: Dict[str, str] = {}
        episode_day_timestamps: Dict[Tuple[str, int], str] = {}
        knowledge_points: Dict[str, Tuple[str, str, str]] = {}
        pending_events: List[LearningEvent] = []
        pending_assessments: List[AssessmentRecord] = []

        for item in self._episode_rows:
            episode = item["episode"]
            raw_line = item["raw_line"]
            episode_id = _episode_id(episode, raw_line)
            event_id = _event_id_for_episode(episode_id)
            if event_id in existing:
                already_imported += 1
                continue
            kp_id, subject, name, chapter = _resolve_knowledge(episode)
            knowledge_points[kp_id] = (subject, name, chapter)
            timestamp, fallback = _episode_timestamp(episode, self.now)
            if fallback:
                timestamp_fallbacks += 1
            day_index = max(0, _coerce_int(episode.get("day"), 0))
            outcome = _episode_outcome(episode)
            is_rest = outcome == "rest" or episode.get("learning_action") == "xiuxi"
            event_type = "rest" if is_rest else "practice"
            action = str(episode.get("learning_action") or "unknown")
            observation = {
                "correct": episode.get("correct"),
                "retry": episode.get("retry"),
                "retry_correct": episode.get("retry_correct"),
                "before_mastery": episode.get("before_mastery"),
                "after_mastery": episode.get("after_mastery"),
                "error_type": episode.get("error_type", ""),
                "misconception": episode.get("misconception", ""),
                "correction": episode.get("correction", ""),
                "attention": episode.get("attention"),
                "fatigue": episode.get("fatigue"),
                "motivation": episode.get("motivation"),
                "retention": episode.get("retention"),
                "day_semantics": "v5_sim_day",
                "legacy_timestamp": episode.get("timestamp"),
            }
            event = LearningEvent(
                event_id=event_id,
                student_id=student_id,
                timestamp=timestamp,
                day_index=day_index,
                session_id="legacy-v5",
                event_type=event_type,
                subject=subject,
                knowledge_id=kp_id,
                action=action,
                input={
                    "question": episode.get("question", ""),
                    "material": episode.get("learning_material", ""),
                    "legacy_skill_id": episode.get("skill"),
                    "legacy_day": episode.get("day"),
                },
                observation=observation,
                evidence_source="v5.learning_episodes.jsonl",
                data_origin="simulated",
                recorded_at=self.now,
            )
            pending_events.append(event)
            existing.add(event_id)
            episode_timestamps[kp_id] = max(
                timestamp, episode_timestamps.get(kp_id, timestamp)
            )
            key = (kp_id, day_index)
            episode_day_timestamps[key] = max(
                timestamp, episode_day_timestamps.get(key, timestamp)
            )
            if outcome in ("correct", "incorrect", "retry_correct", "rest"):
                score = {
                    "correct": 1.0,
                    "retry_correct": 0.5,
                    "incorrect": 0.0,
                    "rest": None,
                }[outcome]
                assessment = AssessmentRecord(
                    assessment_id=_assessment_id_for_episode(episode_id),
                    student_id=student_id,
                    knowledge_id=kp_id,
                    event_id=event_id,
                    timestamp=timestamp,
                    score=score,
                    max_score=None if score is None else 1.0,
                    outcome=outcome,
                    evidence={
                        "legacy": {
                            "episode_id": episode_id,
                            "skill": episode.get("skill"),
                            "day": episode.get("day"),
                            "before_mastery": episode.get("before_mastery"),
                            "after_mastery": episode.get("after_mastery"),
                            "error_type": episode.get("error_type", ""),
                            "misconception": episode.get("misconception", ""),
                            "correction": episode.get("correction", ""),
                            "retry": episode.get("retry"),
                            "retry_correct": episode.get("retry_correct"),
                            "source": "v5.learning_episodes.jsonl",
                        }
                    },
                    data_origin="simulated",
                    model_version=self.MODEL_VERSION,
                )
                pending_assessments.append(assessment)
            imported_events += 1

        with self.store.atomic():
            for kp_id, (subject, name, chapter) in knowledge_points.items():
                self.store.upsert_knowledge_point(
                    knowledge_id=kp_id,
                    subject=subject,
                    chapter=chapter,
                    name=name,
                    description="从 V5 学习闭环导入的知识点（模拟来源）",
                    data_origin="simulated",
                    metadata={
                        "legacy_source": "v5.learning_episodes.jsonl",
                        "source_subject": subject,
                    },
                    timestamp=self.now,
                )
            for event in pending_events:
                self.store.write_learning_event(event)
            for assessment in pending_assessments:
                self.store.record_assessment(
                    assessment,
                    update_knowledge=True,
                )
                imported_assessments += 1

        result.report = {
            "present": True,
            "read": read,
            "invalid_lines": invalid,
            "imported_events": imported_events,
            "imported_assessments": imported_assessments,
            "already_imported": already_imported,
            "timestamp_fallbacks": timestamp_fallbacks,
            "knowledge_points": len(knowledge_points),
        }
        if invalid:
            self._warnings.append(
                f"learning_episodes.jsonl 有 {invalid} 行无法解析，已跳过并保留原文件"
            )
        if timestamp_fallbacks:
            self._warnings.append(
                f"{timestamp_fallbacks} 条 episode 缺少可解析时间，使用导入时间作为事件时间"
            )
        self._episode_timestamps = episode_timestamps
        self._episode_day_timestamps = episode_day_timestamps
        self._episode_knowledge = knowledge_points
        if read or imported_events or imported_assessments or already_imported:
            self.store.record_import(
                student_id,
                "v5.episodes",
                str(paths.episodes),
                result.sha256,
                {
                    "counts": result.report,
                    "imported_at": self.now,
                    "data_origin": "simulated",
                },
                timestamp=self.now,
            )
        return result

    # ------------------------------------------------------------- skills --
    def _import_skills(
        self,
        paths: LegacyVaultPaths,
        student_id: str,
        files: Dict[str, Path],
        hashes: Dict[str, str],
        force: bool,
        episode_result: _FileImportResult,
    ) -> _FileImportResult:
        result = _FileImportResult(
            source_kind="v5.skills",
            path=str(paths.skills),
            sha256=hashes.get("skills", ""),
        )
        if "skills" not in files:
            result.report = {"present": False}
            return result
        if not force and self.store.find_import(
            student_id, "v5.skills", result.sha256
        ) is not None:
            result.skipped_unchanged = True
            result.report = {"present": True, "skipped_unchanged": True}
            return result
        try:
            raw = json.loads(paths.skills.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._warnings.append(
                "skill_states.json 无法解析，知识点掌握度仅使用 episode 评估投影"
            )
            result.report = {"present": True, "invalid": True}
            return result
        if isinstance(raw, dict):
            skill_values: Iterable[Dict[str, Any]] = [
                value for value in raw.values() if isinstance(value, dict)
            ]
        elif isinstance(raw, list):
            skill_values = [value for value in raw if isinstance(value, dict)]
        else:
            skill_values = []

        episode_timestamps = getattr(self, "_episode_timestamps", {})
        episode_day_timestamps = getattr(self, "_episode_day_timestamps", {})
        if not episode_timestamps:
            for event in self.store.query_events(student_id):
                if event.session_id != "legacy-v5" or not event.knowledge_id:
                    continue
                episode_timestamps[event.knowledge_id] = max(
                    event.timestamp,
                    episode_timestamps.get(event.knowledge_id, event.timestamp),
                )
                day_key = (event.knowledge_id, event.day_index)
                episode_day_timestamps[day_key] = max(
                    event.timestamp,
                    episode_day_timestamps.get(day_key, event.timestamp),
                )
        imported = 0
        with self.store.atomic():
            for skill in skill_values:
                subject = str(skill.get("subject") or "").strip()
                name = str(skill.get("skill_name") or skill.get("name") or "").strip()
                legacy_key = str(skill.get("skill_id") or "").strip()
                if not name and "::" in legacy_key:
                    subject = subject or legacy_key.split("::", 1)[0]
                    name = legacy_key.split("::", 1)[1]
                if not name:
                    continue
                subject = subject or "unknown"
                chapter = str(skill.get("chapter") or "").strip()
                kp_id = legacy_knowledge_id(subject, name)
                self.store.upsert_knowledge_point(
                    knowledge_id=kp_id,
                    subject=subject,
                    chapter=chapter,
                    name=name,
                    description="从 V5 skill_states.json 导入的知识点（模拟来源）",
                    data_origin="simulated",
                    metadata={"legacy_skill_id": legacy_key},
                    timestamp=self.now,
                )
                last_seen_day = skill.get("last_seen")
                last_practiced_at = None
                if last_seen_day is not None:
                    last_practiced_at = episode_day_timestamps.get(
                        (kp_id, _coerce_int(last_seen_day, -1))
                    )
                if last_practiced_at is None:
                    last_practiced_at = episode_timestamps.get(kp_id)
                self.store.seed_knowledge_state(
                    student_id=student_id,
                    knowledge_id=kp_id,
                    mastery=_clamp01(skill.get("mastery"), 0.0),
                    confidence=_clamp01(skill.get("confidence"), 0.5),
                    attempts=max(0, _coerce_int(skill.get("attempts"), 0)),
                    correct_count=max(0, _coerce_int(skill.get("correct_count"), 0)),
                    error_count=max(0, _coerce_int(skill.get("error_count"), 0)),
                    streak=max(0, _coerce_int(skill.get("streak"), 0)),
                    last_practiced_at=last_practiced_at,
                    forgetting_rate=_clamp01(skill.get("forgetting_rate"), 0.02),
                    data_origin="simulated",
                    timestamp=self.now,
                )
                imported += 1
        result.report = {
            "present": True,
            "imported_skills": imported,
            "source_skill_count": len(skill_values),
        }
        if imported:
            self.store.record_import(
                student_id,
                "v5.skills",
                str(paths.skills),
                result.sha256,
                {"counts": result.report, "imported_at": self.now},
                timestamp=self.now,
            )
        return result

    # ----------------------------------------------------------- snapshot --
    def _write_v5_snapshot(
        self,
        paths: LegacyVaultPaths,
        student_id: str,
        files: Dict[str, Path],
        hashes: Dict[str, str],
        episode_result: _FileImportResult,
        skill_result: _FileImportResult,
    ) -> str:
        errors: List[Any] = []
        rating: Dict[str, Any] = {}
        if "errors" in files:
            try:
                for line in paths.errors.read_text(encoding="utf-8-sig").splitlines():
                    if line.strip():
                        try:
                            row = json.loads(line)
                            if isinstance(row, dict):
                                errors.append(row)
                        except json.JSONDecodeError:
                            continue
            except UnicodeDecodeError:
                self._warnings.append("errors.jsonl 编码无法解析")
        if "level_rating" in files:
            try:
                loaded = json.loads(paths.level_rating.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    rating = loaded
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._warnings.append("level_rating.json 无法解析")

        latest_events = self.store.query_events(student_id)
        day_index = max((event.day_index for event in latest_events), default=0)
        state = {
            "adapter": "V5VaultImporter/1",
            "legacy_v5": {
                "vault_root": str(paths.root),
                "dataset_dir": str(paths.dataset_dir),
                "files": sorted(files),
                "source_hashes": hashes,
                "level_rating": rating,
                "errors": errors,
                "counts": {
                    "episodes": episode_result.report,
                    "skills": skill_result.report,
                    "errors": len(errors),
                },
                "warnings": list(dict.fromkeys(self._warnings)),
            },
            "data_origin": "simulated",
            "schema_version": "typlore.v6/1",
        }
        snapshot = self.store.write_state_snapshot(
            student_id=student_id,
            state=state,
            day_index=day_index,
            data_origin="simulated",
            source="v5_vault_import",
            source_schema_version="5.0",
            timestamp=self.now,
            make_current=True,
        )
        for name in ("errors", "level_rating"):
            if name in files:
                self.store.record_import(
                    student_id,
                    "v5." + name,
                    str(getattr(paths, name)),
                    hashes[name],
                    {"imported": True, "imported_at": self.now},
                    timestamp=self.now,
                )
        return snapshot.snapshot_id

    def _infer_display_name(self, paths: LegacyVaultPaths) -> Optional[str]:
        state_path = paths.state_json
        if state_path.is_file():
            try:
                data = json.loads(state_path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and data.get("name"):
                    return str(data["name"]).strip() or None
            except (json.JSONDecodeError, UnicodeDecodeError):
                return None
        return None

''',
    'ai_student/importers/multimodal.py': r'''
"""Import interface for future multimodal simulated-student datasets.

V6.1 does not yet interpret pixels, waveforms or transcripts.  It defines a
stable ingestion contract so a later V7/V8 component can feed those signals
without changing the evidence ledger.  Text/CSV/JSONL learning records are
imported today; non-text modality paths are validated and preserved in
``evidence.modalities`` for later training pipelines.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, normalize_timestamp


DATASET_SCHEMA_VERSION = "typlore.multimodal_dataset/1"
SUPPORTED_MODALITIES = ("text", "image", "audio", "video", "motion", "gaze", "bio")


class MultimodalDatasetError(ValueError):
    pass


def _digest(data: Dict[str, Any]) -> str:
    return hashlib.sha1(
        json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode(
            "utf-8"
        )
    ).hexdigest()[:16]


def validate_record(record: Dict[str, Any], line: int) -> Dict[str, Any]:
    if not isinstance(record, dict):
        raise MultimodalDatasetError("line %d: record must be a JSON object" % line)
    if not str(record.get("student_id") or "").strip():
        raise MultimodalDatasetError("line %d: missing student_id" % line)
    if not str(record.get("subject") or "").strip():
        raise MultimodalDatasetError("line %d: missing subject" % line)
    if not str(record.get("topic") or record.get("knowledge_id") or "").strip():
        raise MultimodalDatasetError("line %d: missing topic/knowledge_id" % line)
    outcome = str(record.get("outcome") or "unknown")
    if outcome not in ("correct", "incorrect", "partial", "retry_correct", "unanswered"):
        raise MultimodalDatasetError("line %d: unsupported outcome %s" % (line, outcome))
    modalities = record.get("modalities") or ["text"]
    if not isinstance(modalities, list):
        raise MultimodalDatasetError("line %d: modalities must be a list" % line)
    for modality in modalities:
        if modality not in SUPPORTED_MODALITIES:
            raise MultimodalDatasetError(
                "line %d: unsupported modality %s" % (line, modality)
            )
    timestamp = normalize_timestamp(
        str(record.get("timestamp") or "2026-01-01T00:00:00Z")
    )
    return {
        "student_id": str(record["student_id"]).strip(),
        "subject": str(record["subject"]).strip(),
        "topic": str(record.get("topic") or record.get("knowledge_id")).strip(),
        "chapter": str(record.get("chapter") or "").strip(),
        "outcome": outcome,
        "action": str(record.get("action") or "multimodal_practice").strip(),
        "duration_seconds": (
            float(record["duration_seconds"])
            if record.get("duration_seconds") is not None
            else None
        ),
        "modalities": modalities,
        "source": str(record.get("data_source") or record.get("source") or "multimodal_dataset"),
        "timestamp": timestamp,
        "day_index": max(0, int(record.get("day_index") or 0)),
        "evidence": dict(record.get("evidence") or {}),
        "media_paths": [
            str(path) for path in (record.get("media_paths") or []) if str(path).strip()
        ],
    }


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    records = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise MultimodalDatasetError(
                    "%s:%d invalid JSON: %s" % (path, line_number, exc)
                ) from exc
            records.append(validate_record(raw, line_number))
    return records


def read_csv(path: Path) -> List[Dict[str, Any]]:
    records = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for line_number, raw in enumerate(csv.DictReader(handle), start=2):
            if not raw:
                continue
            record: Dict[str, Any] = dict(raw)
            if record.get("evidence"):
                try:
                    record["evidence"] = json.loads(record["evidence"])
                except json.JSONDecodeError:
                    record["evidence"] = {"raw": record["evidence"]}
            if record.get("modalities"):
                record["modalities"] = [
                    item.strip()
                    for item in str(record["modalities"]).split("|")
                    if item.strip()
                ]
            if record.get("media_paths"):
                record["media_paths"] = [
                    item.strip()
                    for item in str(record["media_paths"]).split("|")
                    if item.strip()
                ]
            records.append(validate_record(record, line_number))
    return records


class MultimodalDatasetImporter:
    def __init__(self, store: TyploreStore) -> None:
        self.store = store
        self.engine = StateEngine(store)

    def read(self, path: Path) -> List[Dict[str, Any]]:
        suffix = path.suffix.lower()
        if suffix == ".jsonl":
            return read_jsonl(path)
        if suffix in (".csv", ".tsv"):
            return read_csv(path)
        raise MultimodalDatasetError(
            "unsupported dataset file; expected .jsonl, .csv or .tsv"
        )

    def import_dataset(
        self,
        path: Path,
        display_name_prefix: str = "仿真学生",
    ) -> Dict[str, Any]:
        path = Path(path)
        records = self.read(path)
        imported_events = 0
        imported_assessments = 0
        transitions = 0
        students: List[str] = []
        for item in records:
            student_id = item["student_id"]
            if self.store.get_student(student_id) is None:
                self.store.create_student(
                    student_id,
                    display_name=display_name_prefix + "·" + student_id,
                    metadata={
                        "source": "multimodal_dataset",
                        "data_origin": "simulated",
                    },
                    timestamp=item["timestamp"],
                )
                students.append(student_id)
            knowledge_id = self.store.find_knowledge_id(
                item["subject"], item["topic"]
            )
            if knowledge_id is None:
                knowledge_id = "multi-" + _digest(
                    {"subject": item["subject"], "topic": item["topic"]}
                )
            self.store.upsert_knowledge_point(
                knowledge_id=knowledge_id,
                subject=item["subject"],
                chapter=item["chapter"],
                name=item["topic"],
                description="由多模态仿真数据集创建",
                data_origin="simulated",
                timestamp=item["timestamp"],
            )
            event = LearningEvent(
                student_id=student_id,
                timestamp=item["timestamp"],
                day_index=item["day_index"],
                session_id="multimodal-" + uuid4().hex,
                event_type="practice",
                subject=item["subject"],
                knowledge_id=knowledge_id,
                action=item["action"],
                input={
                    "dataset": path.name,
                    "modalities": item["modalities"],
                    "media_paths": item["media_paths"],
                },
                observation={
                    "outcome": item["outcome"],
                    "evidence": item["evidence"],
                    "modalities": item["modalities"],
                },
                evidence_source="multimodal_dataset",
                data_origin="simulated",
                duration_seconds=item["duration_seconds"],
                data_source=item["source"],
            )
            assessment = AssessmentRecord(
                student_id=student_id,
                knowledge_id=knowledge_id,
                timestamp=item["timestamp"],
                outcome=item["outcome"],
                score={
                    "correct": 1.0,
                    "retry_correct": 0.5,
                    "partial": 0.5,
                    "incorrect": 0.0,
                    "unanswered": None,
                }[item["outcome"]],
                max_score=1.0,
                evidence={
                    **item["evidence"],
                    "modalities": item["modalities"],
                    "media_paths": item["media_paths"],
                    "dataset": path.name,
                },
                data_origin="simulated",
                model_version="multimodal-simulated/1",
            )
            self.engine.record_learning(
                student_id,
                event,
                assessment,
                confidence=0.8,
            )
            imported_events += 1
            imported_assessments += 1
            transitions += 1
        return {
            "dataset": str(path),
            "schema_version": DATASET_SCHEMA_VERSION,
            "records": len(records),
            "new_students": students,
            "imported_events": imported_events,
            "imported_assessments": imported_assessments,
            "state_transitions": transitions,
        }

''',
    'ai_student/integration/__init__.py': r'''
"""Integration points between the V5 compatibility kernel and V6."""

from .legacy_bridge import LegacyV6Bridge

__all__ = ["LegacyV6Bridge"]

''',
    'ai_student/integration/legacy_bridge.py': r'''
"""Shadow-sync the V5 compatibility engine into the V6 ledger.

The bridge never changes V5 state or learning formulas.  It reads actions
after V5 has processed them, writes idempotent V6 events/assessments, and
mirrors V5 skill snapshots into the derived knowledge projection.  Every
bridge write is labelled ``simulated`` because the V5 engine is a simulator.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ai_student.importers.legacy_vault import (
    V5VaultImporter,
    _assessment_id_for_episode,
    _episode_id,
    _episode_outcome,
    _episode_timestamp,
    _event_id_for_episode,
    _resolve_knowledge,
    legacy_knowledge_id,
)
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, utc_now


class LegacyV6Bridge:
    MODEL_VERSION = "v5-rule-engine"
    SESSION_ID = "v6-shadow"

    def __init__(
        self,
        store: TyploreStore,
        student_id: str = "student-local",
        display_name: Optional[str] = None,
        now_factory: Callable[[], str] = utc_now,
    ) -> None:
        self.store = store
        self.student_id = student_id
        self.display_name = display_name
        self.now_factory = now_factory
        self._lock = threading.RLock()
        self._initialized = False
        self._seen_event_ids: Set[str] = set()
        self._skill_fingerprints: Dict[str, Tuple[Any, ...]] = {}
        self._latest_event_time: Dict[str, str] = {}
        self._last_snapshot_day: Optional[int] = None
        self._model_registered = False
        self._ensure_student(display_name)

    def _ensure_student(self, display_name: Optional[str] = None) -> None:
        existing = self.store.get_student(self.student_id)
        if existing is None:
            self.store.create_student(
                student_id=self.student_id,
                display_name=(display_name or self.display_name or "本地学生"),
                metadata={
                    "bridge": "LegacyV6Bridge/1",
                    "semantics": "V5 compatibility engine shadow session",
                },
            )
        else:
            name = (display_name or self.display_name or "").strip()
            if name and name != existing.display_name:
                self.store.update_student_display_name(self.student_id, name)
        if not self._model_registered:
            try:
                self.store.register_model_version(
                    model_version=self.MODEL_VERSION,
                    provider="typlore-local",
                    model_name="AIStudentEngine",
                    purpose="legacy-rule-simulation",
                    metadata={"bridge": "LegacyV6Bridge/1"},
                    data_origin="simulated",
                    timestamp=self.now_factory(),
                )
                self._model_registered = True
            except Exception:
                # Model registration is bookkeeping; never block a learning action.
                pass

    def initialize(
        self,
        vault_root: Optional[Path] = None,
        import_vault: bool = True,
        display_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Prepare the bridge and optionally import an existing V5 warehouse."""

        with self._lock:
            self._ensure_student(display_name)
            report = None
            if import_vault and vault_root is not None:
                try:
                    report = V5VaultImporter(
                        self.store, now=self.now_factory()
                    ).import_vault(
                        Path(vault_root),
                        self.student_id,
                        display_name=display_name,
                    )
                except ValueError:
                    report = None
            self._mark_existing()
            self._initialized = True
            return report

    def _mark_existing(self) -> None:
        events = self.store.query_events(self.student_id)
        self._seen_event_ids = {event.event_id for event in events}
        latest: Dict[str, str] = {}
        for event in events:
            if event.knowledge_id:
                latest[event.knowledge_id] = max(
                    event.timestamp,
                    latest.get(event.knowledge_id, event.timestamp),
                )
        self._latest_event_time = latest
        for state in self.store.get_knowledge_states(self.student_id):
            self._latest_event_time.setdefault(
                state.knowledge_id, state.last_practiced_at or ""
            )
        self._skill_fingerprints = {}

    def sync_engine(
        self,
        engine: Any,
        take_snapshot: bool = False,
        display_name: Optional[str] = None,
    ) -> Dict[str, int]:
        """Append new V5 episodes/skill changes and optionally snapshot state."""

        with self._lock:
            if not self._initialized:
                self._ensure_student(display_name)
                self._mark_existing()
                self._initialized = True
            name = display_name or getattr(engine, "student_name", None)
            if name:
                self._ensure_student(name)
            new_events = 0
            new_assessments = 0
            new_skills = 0
            now = self.now_factory()
            episodes = list(getattr(engine, "episodes", []) or [])
            with self.store.atomic():
                for episode_obj in episodes:
                    if hasattr(episode_obj, "to_dict"):
                        episode = episode_obj.to_dict()
                    elif isinstance(episode_obj, dict):
                        episode = dict(episode_obj)
                    else:
                        continue
                    episode_id = _episode_id(episode, repr(episode))
                    event_id = _event_id_for_episode(episode_id)
                    if event_id in self._seen_event_ids:
                        continue
                    kp_id, subject, knowledge_name, chapter = _resolve_knowledge(episode)
                    self.store.upsert_knowledge_point(
                        knowledge_id=kp_id,
                        subject=subject,
                        chapter=chapter,
                        name=knowledge_name,
                        description="由 V5 引擎影子同步的知识点（模拟来源）",
                        data_origin="simulated",
                        metadata={"legacy_skill_id": episode.get("skill")},
                        timestamp=now,
                    )
                    timestamp, fallback = _episode_timestamp(episode, now)
                    day_index = max(0, int(episode.get("day") or 0))
                    outcome = _episode_outcome(episode)
                    is_rest = outcome == "rest" or episode.get("learning_action") == "xiuxi"
                    event = LearningEvent(
                        event_id=event_id,
                        student_id=self.student_id,
                        timestamp=timestamp,
                        day_index=day_index,
                        session_id=self.SESSION_ID,
                        event_type="rest" if is_rest else "practice",
                        subject=subject,
                        knowledge_id=kp_id,
                        action=str(episode.get("learning_action") or "unknown"),
                        input={
                            "question": episode.get("question", ""),
                            "material": episode.get("learning_material", ""),
                            "legacy_skill_id": episode.get("skill"),
                            "legacy_day": episode.get("day"),
                        },
                        observation={
                            "correct": episode.get("correct"),
                            "retry": episode.get("retry"),
                            "retry_correct": episode.get("retry_correct"),
                            "before_mastery": episode.get("before_mastery"),
                            "after_mastery": episode.get("after_mastery"),
                            "error_type": episode.get("error_type", ""),
                            "misconception": episode.get("misconception", ""),
                            "correction": episode.get("correction", ""),
                            "attention": episode.get("attention"),
                            "fatigue": episode.get("fatigue"),
                            "motivation": episode.get("motivation"),
                            "retention": episode.get("retention"),
                            "legacy_timestamp": episode.get("timestamp"),
                            "timestamp_fallback": fallback,
                            "day_semantics": "v5_sim_day",
                            "shadow": True,
                        },
                        evidence_source="v5.engine.shadow",
                        data_origin="simulated",
                        recorded_at=now,
                    )
                    self.store.write_learning_event(event)
                    new_events += 1
                    self._seen_event_ids.add(event_id)
                    self._latest_event_time[kp_id] = max(
                        timestamp, self._latest_event_time.get(kp_id, timestamp)
                    )
                    if outcome in ("correct", "incorrect", "retry_correct", "rest"):
                        score = {
                            "correct": 1.0,
                            "retry_correct": 0.5,
                            "incorrect": 0.0,
                            "rest": None,
                        }[outcome]
                        assessment = AssessmentRecord(
                            assessment_id=_assessment_id_for_episode(episode_id),
                            student_id=self.student_id,
                            knowledge_id=kp_id,
                            event_id=event_id,
                            timestamp=timestamp,
                            score=score,
                            max_score=None if score is None else 1.0,
                            outcome=outcome,
                            evidence={
                                "legacy": {
                                    "episode_id": episode_id,
                                    "skill": episode.get("skill"),
                                    "day": episode.get("day"),
                                    "before_mastery": episode.get("before_mastery"),
                                    "after_mastery": episode.get("after_mastery"),
                                    "error_type": episode.get("error_type", ""),
                                    "misconception": episode.get("misconception", ""),
                                    "correction": episode.get("correction", ""),
                                    "retry": episode.get("retry"),
                                    "retry_correct": episode.get("retry_correct"),
                                    "source": "v5.engine.shadow",
                                    "shadow": True,
                                }
                            },
                            data_origin="simulated",
                            model_version=self.MODEL_VERSION,
                        )
                        self.store.record_assessment(
                            assessment, update_knowledge=True
                        )
                        new_assessments += 1

                skills = list(getattr(engine, "skills", {}).values())
                for skill_obj in skills:
                    skill = (
                        skill_obj.to_dict()
                        if hasattr(skill_obj, "to_dict")
                        else dict(skill_obj)
                    )
                    legacy_id = str(skill.get("skill_id") or "")
                    fingerprint = (
                        round(float(skill.get("mastery") or 0.0), 6),
                        int(skill.get("attempts") or 0),
                        int(skill.get("correct_count") or 0),
                        int(skill.get("error_count") or 0),
                        skill.get("last_seen"),
                        round(float(skill.get("confidence") or 0.0), 6),
                    )
                    if self._skill_fingerprints.get(legacy_id) == fingerprint:
                        continue
                    subject = str(skill.get("subject") or "unknown")
                    name = str(skill.get("skill_name") or skill.get("name") or "").strip()
                    if not name:
                        if "::" in legacy_id:
                            subject, name = legacy_id.split("::", 1)
                        else:
                            continue
                    kp_id = legacy_knowledge_id(subject, name)
                    self.store.upsert_knowledge_point(
                        knowledge_id=kp_id,
                        subject=subject,
                        chapter=str(skill.get("chapter") or ""),
                        name=name,
                        description="由 V5 引擎影子同步的知识点（模拟来源）",
                        data_origin="simulated",
                        metadata={"legacy_skill_id": legacy_id},
                        timestamp=now,
                    )
                    self.store.seed_knowledge_state(
                        student_id=self.student_id,
                        knowledge_id=kp_id,
                        mastery=float(skill.get("mastery") or 0.0),
                        confidence=float(skill.get("confidence") or 0.5),
                        attempts=int(skill.get("attempts") or 0),
                        correct_count=int(skill.get("correct_count") or 0),
                        error_count=int(skill.get("error_count") or 0),
                        streak=0,
                        last_practiced_at=self._latest_event_time.get(kp_id) or None,
                        forgetting_rate=float(skill.get("forgetting_rate") or 0.02),
                        data_origin="simulated",
                        timestamp=now,
                    )
                    self._skill_fingerprints[legacy_id] = fingerprint
                    new_skills += 1

            snapshot_id = None
            if take_snapshot:
                snapshot_id = self.snapshot_engine(engine)
            return {
                "new_events": new_events,
                "new_assessments": new_assessments,
                "updated_skills": new_skills,
                "snapshot_id": snapshot_id,
            }

    def snapshot_engine(self, engine: Any) -> Optional[str]:
        with self._lock:
            now = self.now_factory()
            sim_day = max(0, int(getattr(engine, "sim_day", 0) or 0))
            try:
                rating = engine.level_rating()
            except Exception:
                rating = {}
            try:
                subject, topic, _ = engine.current_topic()
            except Exception:
                subject, topic = "", ""
            student = getattr(engine, "student", None)
            state = {
                "adapter": "V5EngineShadow/1",
                "student_name": getattr(engine, "student_name", ""),
                "grade": engine.grade_label()
                if hasattr(engine, "grade_label")
                else "",
                "sim_day": sim_day,
                "real_day": getattr(engine, "real_day", None),
                "current_topic": {"subject": subject, "topic": topic},
                "cognition": {
                    "dims": dict(getattr(student, "dims", {}) or {}),
                    "attention": getattr(student, "attention", None),
                    "fatigue": getattr(student, "fatigue", None),
                    "retention": getattr(student, "retention", None),
                },
                "level_rating": rating,
                "data_origin": "simulated",
                "schema_version": "typlore.v6/1",
            }
            snapshot = self.store.write_state_snapshot(
                student_id=self.student_id,
                state=state,
                day_index=sim_day,
                data_origin="simulated",
                source="v5_engine_shadow",
                source_schema_version="5.0",
                timestamp=now,
                make_current=True,
            )
            self._last_snapshot_day = sim_day
            return snapshot.snapshot_id

''',
    'ai_student/intelligence/__init__.py': r'''
"""Evidence-grounded diagnostic intelligence for V6.

The Mentor service lives in :mod:`ai_student.intelligence.mentor` and is
imported explicitly to avoid an analytics <-> contracts import cycle.
"""

from .contracts import DiagnosticReport

__all__ = ["DiagnosticReport"]

''',
    'ai_student/intelligence/contracts.py': r'''
"""Validated diagnostic-report contracts shared by offline and AI writers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ai_student.trajectory.events import normalize_timestamp, utc_now


def _text_list(value: Any, field_name: str, max_items: int = 12) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(field_name + " must be a list of strings")
    cleaned: List[str] = []
    for item in value:
        if isinstance(item, dict):
            # Models sometimes return {"text": ...}; preserve a readable form.
            item = item.get("text") or item.get("title") or item.get("reason") or ""
        text = str(item or "").strip()
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= max_items:
            break
    return cleaned


def _action_list(value: Any, max_items: int = 8) -> List[Dict[str, str]]:
    if value is None:
        return []
    if isinstance(value, (str, dict)):
        value = [value]
    if not isinstance(value, list):
        raise ValueError("next_actions must be a list")
    cleaned: List[Dict[str, str]] = []
    for item in value:
        if isinstance(item, str):
            action = {"title": item.strip()}
        elif isinstance(item, dict):
            action = {
                "title": str(item.get("title") or item.get("action") or "").strip(),
                "reason": str(item.get("reason") or "").strip(),
                "target": str(item.get("target") or item.get("knowledge") or "").strip(),
            }
        else:
            continue
        if action.get("title"):
            cleaned.append(action)
        if len(cleaned) >= max_items:
            break
    return cleaned


@dataclass
class DiagnosticReport:
    kind: str
    title: str
    summary: str
    strengths: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    next_actions: List[Dict[str, str]] = field(default_factory=list)
    socratic_questions: List[str] = field(default_factory=list)
    parent_advice: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    confidence: float = 0.5
    data_origin: str = "inferred"
    model_version: Optional[str] = None
    generated_at: str = field(default_factory=utc_now)

    def validate(self) -> "DiagnosticReport":
        self.kind = str(self.kind or "").strip()
        self.title = str(self.title or "").strip()
        self.summary = str(self.summary or "").strip()
        if not self.kind or not self.title or not self.summary:
            raise ValueError("kind, title and summary are required")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        self.confidence = float(self.confidence)
        self.strengths = _text_list(self.strengths, "strengths")
        self.risks = _text_list(self.risks, "risks")
        self.next_actions = _action_list(self.next_actions)
        self.socratic_questions = _text_list(
            self.socratic_questions, "socratic_questions"
        )
        self.parent_advice = _text_list(self.parent_advice, "parent_advice")
        self.limitations = _text_list(self.limitations, "limitations")
        self.generated_at = normalize_timestamp(self.generated_at)
        return self

    def to_structured(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "title": self.title,
            "summary": self.summary,
            "strengths": list(self.strengths),
            "risks": list(self.risks),
            "next_actions": [dict(item) for item in self.next_actions],
            "socratic_questions": list(self.socratic_questions),
            "parent_advice": list(self.parent_advice),
            "limitations": list(self.limitations),
            "confidence": self.confidence,
            "model_version": self.model_version,
            "data_origin": self.data_origin,
        }

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "DiagnosticReport":
        if not isinstance(value, dict):
            raise ValueError("diagnostic report must be a JSON object")
        report = cls(
            kind=str(value.get("kind") or "diagnosis"),
            title=str(value.get("title") or "Typlore V6 学情诊断"),
            summary=str(value.get("summary") or "").strip(),
            strengths=value.get("strengths") or [],
            risks=value.get("risks") or [],
            next_actions=value.get("next_actions") or [],
            socratic_questions=value.get("socratic_questions") or [],
            parent_advice=value.get("parent_advice") or [],
            limitations=value.get("limitations") or [],
            confidence=value.get("confidence", 0.5),
            data_origin=str(value.get("data_origin") or "inferred"),
            model_version=value.get("model_version"),
            generated_at=value.get("generated_at") or utc_now(),
        )
        return report.validate()


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)


def parse_json_object(text: str) -> Dict[str, Any]:
    """Extract one JSON object from a model response."""

    cleaned = _FENCE_RE.sub("", (text or "").strip()).strip()
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("model response did not contain a JSON object")
        value = json.loads(cleaned[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("model response JSON must be an object")
    return value

''',
    'ai_student/intelligence/mentor.py': r'''
"""Optional evidence-grounded AI mentor with strict provenance and fallback.

The model only receives a bounded analytics snapshot.  It never receives the
stored API key or arbitrary local files.  Its JSON answer is validated into a
typed report and stored with the evidence hash so a later reviewer can tell
which data the inference was based on.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from ai_student.analytics.engine import LearningAnalytics, stable_hash
from ai_student.analytics.report import (
    OFFLINE_MODEL_VERSION,
    build_offline_report,
    render_report_markdown,
)
from ai_student.intelligence.contracts import DiagnosticReport, parse_json_object
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import normalize_timestamp, utc_now


class MentorUnavailable(RuntimeError):
    """Raised when the optional external model cannot produce a diagnosis."""


@dataclass
class MentorConfig:
    provider: str = "remote"
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    timeout_seconds: int = 120
    temperature: float = 0.2
    source: str = "manual"

    def validate(self) -> "MentorConfig":
        self.provider = (self.provider or "remote").strip()
        self.base_url = (self.base_url or "").strip().rstrip("/")
        self.model = (self.model or "").strip()
        if not self.base_url:
            raise MentorUnavailable("AI 模型未配置：缺少接口地址")
        if not self.model:
            raise MentorUnavailable("AI 模型未配置：缺少模型名")
        if not 1 <= int(self.timeout_seconds) <= 600:
            raise ValueError("timeout_seconds must be between 1 and 600")
        if not 0.0 <= float(self.temperature) <= 2.0:
            raise ValueError("temperature must be between 0 and 2")
        return self

    @property
    def model_version(self) -> str:
        base = self.provider or "remote"
        return base + ":" + self.model

    def redacted(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "api_key": "***" if self.api_key else "",
            "timeout_seconds": self.timeout_seconds,
            "temperature": self.temperature,
            "source": self.source,
        }


@dataclass(frozen=True)
class DiagnosisResult:
    report_id: str
    report: DiagnosticReport
    markdown: str
    snapshot: Dict[str, Any]
    evidence_hash: str
    persisted: bool = True


_SYSTEM_PROMPT = """你是 Typlore V6 的学情诊断助手。你只能依据用户提供的证据快照进行推断。

强制规则：
1. 证据中的 real / self_reported / simulated / inferred 必须严格区分；模拟数据只能用于流程演练，不能写成真实学生水平。
2. 不编造证据中没有的分数、排名、课程、家庭信息或诊断。
3. 建议必须可执行、短小、可验证；优先复习到期和薄弱知识点。
4. 不把相关当因果，不做高利害判断。
5. 只输出一个 JSON 对象，不要 Markdown 代码块，不要额外解释。

JSON 字段：
{
  "summary": "2-4句中文结论",
  "strengths": ["最多4条"],
  "risks": ["最多5条"],
  "next_actions": [{"title": "行动", "reason": "理由", "target": "知识点"}],
  "socratic_questions": ["最多5个中文问题"],
  "parent_advice": ["最多3条给教师/家长的建议"],
  "limitations": ["最多4条数据边界"],
  "confidence": 0.0到1.0之间
}
"""


def _extract_content(data: Dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if choices:
        return str(((choices[0].get("message") or {}).get("content")) or "").strip()
    message = data.get("message") or {}
    return str(message.get("content") or "").strip()


def _http_error_message(error: Exception, api_key: str) -> str:
    if isinstance(error, urllib.error.HTTPError):
        body = ""
        try:
            body = error.read().decode("utf-8", "replace")
        except Exception:
            pass
        text = "HTTP %s %s" % (error.code, body[:500] if body else error.reason)
    else:
        text = str(error)
    if api_key:
        text = text.replace(api_key, "***")
    return text


def default_transport(config: MentorConfig, messages: List[Dict[str, str]]) -> str:
    """Call an OpenAI-compatible or Ollama chat endpoint with stdlib only."""

    headers = {"Content-Type": "application/json"}
    base = config.base_url.rstrip("/")
    ollama_native = (
        config.provider == "ollama"
        and "/v1" not in base
        and not base.endswith("/api/chat")
    )
    if ollama_native:
        url = base + "/api/chat"
        payload = {
            "model": config.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": config.temperature},
        }
    else:
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        payload = {
            "model": config.model,
            "messages": messages,
            "temperature": config.temperature,
            "stream": False,
        }
        if config.api_key:
            headers["Authorization"] = "Bearer " + config.api_key
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        raise MentorUnavailable(
            "AI 模型调用失败：" + _http_error_message(exc, config.api_key)
        ) from exc
    if not isinstance(data, dict):
        raise MentorUnavailable("AI 模型返回了非 JSON 响应")
    content = _extract_content(data)
    if not content:
        raise MentorUnavailable("AI 模型未返回内容")
    return content


class MentorService:
    def __init__(
        self,
        store: TyploreStore,
        transport: Optional[Callable[[MentorConfig, List[Dict[str, str]]], str]] = None,
        now_factory: Callable[[], str] = utc_now,
    ) -> None:
        self.store = store
        self.transport = transport or default_transport
        self.now_factory = now_factory

    def snapshot(self, student_id: str, at: Optional[str] = None) -> Dict[str, Any]:
        return LearningAnalytics(self.store, now_factory=self.now_factory).snapshot(
            student_id, at=at
        )

    def build_messages(self, snapshot: Dict[str, Any]) -> List[Dict[str, str]]:
        # Keep the payload bounded; the snapshot is already capped by analytics.
        evidence = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, indent=1)
        if len(evidence) > 24000:
            evidence = evidence[:24000] + "\n…（证据过长已截断）"
        user = (
            "以下证据快照由 Typlore V6 数据库生成，请按系统规则返回 JSON。\n\n"
            "```json\n" + evidence + "\n```"
        )
        return [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]

    def offline_diagnose(
        self,
        student_id: str,
        at: Optional[str] = None,
        persist: bool = True,
    ) -> DiagnosisResult:
        snapshot = self.snapshot(student_id, at=at)
        report = build_offline_report(snapshot)
        evidence_hash = stable_hash(snapshot)
        markdown = render_report_markdown(
            report, snapshot, "离线规则引擎（无需网络）"
        )
        self.store.register_model_version(
            model_version=OFFLINE_MODEL_VERSION,
            provider="typlore-local",
            model_name="OfflineRules",
            purpose="offline-diagnosis",
            metadata={"report_kind": report.kind},
            data_origin="inferred",
            timestamp=report.generated_at,
        )
        report_id = ""
        if persist:
            report_id = self.store.record_analysis_report(
                student_id=student_id,
                kind=report.kind,
                title=report.title,
                summary=report.summary,
                structured=report.to_structured(),
                markdown=markdown,
                evidence_hash=evidence_hash,
                data_origin=report.data_origin,
                model_version=report.model_version,
                timestamp=report.generated_at,
            )
        return DiagnosisResult(
            report_id=report_id,
            report=report,
            markdown=markdown,
            snapshot=snapshot,
            evidence_hash=evidence_hash,
            persisted=persist,
        )

    def diagnose(
        self,
        student_id: str,
        config: MentorConfig,
        at: Optional[str] = None,
        persist: bool = True,
    ) -> DiagnosisResult:
        config.validate()
        snapshot = self.snapshot(student_id, at=at)
        messages = self.build_messages(snapshot)
        raw = self.transport(config, messages)
        try:
            parsed = parse_json_object(raw)
            report = DiagnosticReport.from_dict(
                {
                    **parsed,
                    "kind": "ai_diagnosis",
                    "title": "Typlore V6 AI 学情诊断 · "
                    + snapshot["student"]["display_name"],
                    "data_origin": "inferred",
                    "model_version": config.model_version,
                    "confidence": min(0.90, max(0.0, float(parsed.get("confidence", 0.55)))),
                    "generated_at": self.now_factory(),
                }
            )
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise MentorUnavailable(
                "AI 模型返回内容无法解析为合格诊断 JSON：" + str(exc)[:200]
            ) from exc
        if not report.summary:
            raise MentorUnavailable("AI 模型未给出诊断摘要")
        report.limitations = list(report.limitations) + [
            snapshot["data_quality"]["note"],
            "AI 诊断由模型基于证据快照推断，置信度是模型自评，不是统计保证。",
        ]
        report.validate()
        evidence_hash = stable_hash(snapshot)
        markdown = render_report_markdown(
            report,
            snapshot,
            "AI 模型 %s（%s）" % (config.model, config.provider),
        )
        self.store.register_model_version(
            model_version=config.model_version,
            provider=config.provider,
            model_name=config.model,
            purpose="evidence-grounded-diagnosis",
            metadata={"temperature": config.temperature, "source": config.source},
            data_origin="inferred",
            timestamp=self.now_factory(),
        )
        report_id = ""
        if persist:
            report_id = self.store.record_analysis_report(
                student_id=student_id,
                kind=report.kind,
                title=report.title,
                summary=report.summary,
                structured=report.to_structured(),
                markdown=markdown,
                evidence_hash=evidence_hash,
                data_origin="inferred",
                model_version=config.model_version,
                timestamp=report.generated_at,
            )
        return DiagnosisResult(
            report_id=report_id,
            report=report,
            markdown=markdown,
            snapshot=snapshot,
            evidence_hash=evidence_hash,
            persisted=persist,
        )

''',
    'ai_student/services/__init__.py': r'''
"""Application services for V6."""

from .learning_service import LearningService
from .planner import LearningAction, LearningPlanner
from .state_engine import StateEngine
from .trajectory import TrajectoryService

__all__ = [
    "LearningAction",
    "LearningPlanner",
    "LearningService",
    "StateEngine",
    "TrajectoryService",
]

''',
    'ai_student/services/learning_service.py': r'''
"""Manual learning records and evidence entry for V6.

Manual records are deliberately labelled ``self_reported`` unless a caller
supplies a justified ``real`` origin.  The service never upgrades a simulated
V5 state to real evidence.
"""

from __future__ import annotations

import hashlib
from typing import Any, Callable, Dict, Optional
from uuid import uuid4

from ai_student.student.models import normalize_data_origin
from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import (
    LearningEvent,
    normalize_timestamp,
    utc_now,
)


OUTCOME_TO_ASSESSMENT = {
    "correct": "correct",
    "partial": "partial",
    "incorrect": "incorrect",
    "unanswered": "unanswered",
}

OUTCOME_TO_SCORE = {
    "correct": 1.0,
    "partial": 0.5,
    "incorrect": 0.0,
    "unanswered": None,
}


class LearningService:
    def __init__(
        self,
        store: TyploreStore,
        now_factory: Callable[[], str] = utc_now,
    ) -> None:
        self.store = store
        self.now_factory = now_factory

    def record_manual_session(
        self,
        student_id: str,
        subject: str,
        topic: str,
        outcome: str = "correct",
        action: str = "练习",
        data_origin: str = "self_reported",
        minutes: Optional[float] = None,
        notes: str = "",
        error_type: str = "",
        chapter: str = "",
        confidence: Optional[float] = None,
        timestamp: Optional[str] = None,
        day_index: Optional[int] = None,
        knowledge_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if self.store.get_student(student_id) is None:
            raise ValueError("student does not exist: " + student_id)
        subject = subject.strip()
        topic = topic.strip()
        if not subject or not topic:
            raise ValueError("subject and topic must not be empty")
        if outcome not in OUTCOME_TO_ASSESSMENT:
            raise ValueError(
                "outcome must be one of: " + ", ".join(OUTCOME_TO_ASSESSMENT)
            )
        origin = normalize_data_origin(data_origin)
        if origin == "inferred":
            raise ValueError("manual learning records cannot use data_origin=inferred")
        if minutes is not None and float(minutes) < 0:
            raise ValueError("minutes must not be negative")
        if confidence is not None and not 0.0 <= float(confidence) <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        now = normalize_timestamp(timestamp or self.now_factory())
        engine = StateEngine(self.store, now_factory=self.now_factory)
        if day_index is None:
            day_index = self.store.next_day_index(student_id)
        day_index = int(day_index)
        if day_index < 0:
            raise ValueError("day_index must not be negative")
        if knowledge_id is None:
            if origin in ("real", "self_reported"):
                # Never blend real/self-reported evidence into a simulated
                # knowledge state that came from the V5 simulator.
                knowledge_id = self.store.find_knowledge_id(
                    subject, topic, data_origins=("real", "self_reported")
                )
            else:
                knowledge_id = self.store.find_knowledge_id(subject, topic)
        if knowledge_id is None:
            digest = hashlib.sha1(
                (subject + "\x1f" + topic).encode("utf-8")
            ).hexdigest()[:16]
            knowledge_id = "manual-" + digest
            resolved_knowledge_id = knowledge_id
        else:
            resolved_knowledge_id = knowledge_id

        def prepare_knowledge() -> None:
            self.store.upsert_knowledge_point(
                knowledge_id=resolved_knowledge_id,
                subject=subject,
                chapter=chapter,
                name=topic,
                description="由 V6 学习记录创建",
                data_origin=origin,
                timestamp=now,
            )

        session_id = "manual-" + uuid4().hex
        event = LearningEvent(
            student_id=student_id,
            timestamp=now,
            day_index=day_index,
            session_id=session_id,
            event_type="practice" if outcome != "unanswered" else "study_note",
            subject=subject,
            knowledge_id=knowledge_id,
            action=action.strip() or "学习",
            input={
                "entry": "manual",
                "minutes": float(minutes) if minutes is not None else None,
                "notes": notes.strip(),
                "outcome": outcome,
                "self_reported_confidence": confidence,
            },
            observation={
                "outcome": outcome,
                "error_type": error_type.strip(),
                "notes": notes.strip(),
                "manual_entry": True,
            },
            evidence_source="manual." + origin,
            data_origin=origin,
            recorded_at=self.now_factory(),
        )
        assessment = AssessmentRecord(
            student_id=student_id,
            knowledge_id=knowledge_id,
            event_id=event.event_id,
            timestamp=now,
            score=OUTCOME_TO_SCORE[outcome],
            max_score=None if outcome == "unanswered" else 1.0,
            outcome=OUTCOME_TO_ASSESSMENT[outcome],
            evidence={
                "entry": "manual",
                "notes": notes.strip(),
                "minutes": float(minutes) if minutes is not None else None,
                "error_type": error_type.strip(),
                "self_reported_confidence": confidence,
            },
            data_origin=origin,
            model_version=None,
        )
        result = engine.record_learning(
            student_id,
            event,
            assessment,
            confidence=confidence if confidence is not None else 0.65,
            prepare=prepare_knowledge,
        )
        state = next(
            (
                item
                for item in self.store.get_knowledge_states(student_id)
                if item.knowledge_id == resolved_knowledge_id
            ),
            None,
        )
        return {
            "event_id": event.event_id,
            "assessment_id": assessment.assessment_id,
            "knowledge_id": resolved_knowledge_id,
            "knowledge_state": state.to_dict() if state else None,
            "data_origin": origin,
            "transition_id": result["transition_id"],
            "snapshot_id": result["snapshot_id"],
        }

''',
    'ai_student/services/planner.py': r'''
"""Rule-based learning planner for Typlore V7.1.

The planner is deliberately transparent.  It turns current state, knowledge
graph, prerequisites, goals, errors, retention due dates and time budget into
a ranked list of candidate actions.  MCTS and reinforcement learning can be
added behind the same interface later.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import utc_now


@dataclass(frozen=True)
class LearningAction:
    action: str
    knowledge_id: str
    target: str
    reason: str
    expected_effect: str
    evaluation: str
    update_basis: str
    priority: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "knowledge_id": self.knowledge_id,
            "target": self.target,
            "reason": self.reason,
            "expected_effect": self.expected_effect,
            "evaluation": self.evaluation,
            "update_basis": self.update_basis,
            "priority": self.priority,
        }


class LearningPlanner:
    """Deterministic baseline planner for one student."""

    def __init__(self, store: TyploreStore) -> None:
        self.store = store
        self.engine = StateEngine(store)

    def plan(
        self,
        student_id: str,
        time_budget_minutes: float = 60.0,
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        states = self.store.get_knowledge_states(student_id)
        by_id = {state.knowledge_id: state for state in states}
        points = {
            point["knowledge_id"]: point
            for point in self.store.list_knowledge_points()
        }
        assessments = self.store.query_assessments(student_id)
        errors = Counter(
            assessment.knowledge_id
            for assessment in assessments
            if assessment.knowledge_id
            and assessment.outcome in ("incorrect", "partial")
        )
        now = utc_now()
        candidates: List[LearningAction] = []

        for state in states:
            point = points.get(state.knowledge_id, {})
            if state.next_review_at and state.is_due(now):
                candidates.append(
                    LearningAction(
                        action="间隔复习",
                        knowledge_id=state.knowledge_id,
                        target=state.display_name,
                        reason="复习已到期",
                        expected_effect="恢复记忆保持并降低遗忘水平",
                        evaluation="延迟复测或快速测验",
                        update_basis="正确率、复习时间、保持率",
                        priority=100.0 + errors[state.knowledge_id] * 8.0,
                    )
                )
            if state.mastery < 0.50:
                candidates.append(
                    LearningAction(
                        action="补弱精练",
                        knowledge_id=state.knowledge_id,
                        target=state.display_name,
                        reason="掌握度低于 50%",
                        expected_effect="提升基础知识掌握",
                        evaluation="同知识点变式题",
                        update_basis="评估正确率与理解/应用分",
                        priority=80.0 + errors[state.knowledge_id] * 10.0,
                    )
                )

        learned = set(by_id)
        for knowledge_id, point in points.items():
            if knowledge_id in learned:
                continue
            prerequisites = point.get("prerequisites") or []
            unmet = [kid for kid in prerequisites if by_id.get(kid, None) is None or by_id[kid].mastery < 0.55]
            if unmet:
                continue
            candidates.append(
                LearningAction(
                    action="新知识学习",
                    knowledge_id=knowledge_id,
                    target=point.get("name") or knowledge_id,
                    reason="前置知识满足，可推进新知",
                    expected_effect="建立新概念并扩大知识覆盖",
                    evaluation="概念讲解后独立练习",
                    update_basis="掌握、理解、应用、迁移",
                    priority=45.0 + float(point.get("difficulty", 0.5)) * 20.0,
                )
            )

        unified = self.engine.get_state(student_id)
        if unified.cognitive_state.fatigue > 0.70:
            candidates.append(
                LearningAction(
                    action="休息",
                    knowledge_id="",
                    target="恢复注意力和疲劳",
                    reason="疲劳超过 70%",
                    expected_effect="降低疲劳，恢复学习效率",
                    evaluation="无评估，记录休息",
                    update_basis="疲劳、注意力",
                    priority=120.0,
                )
            )

        budget_left = max(1.0, float(time_budget_minutes))
        selected: List[LearningAction] = []
        for action in sorted(candidates, key=lambda item: (-item.priority, item.knowledge_id)):
            if len(selected) >= limit or budget_left < 5.0:
                break
            cost = {"休息": 10.0, "间隔复习": 15.0, "新知识学习": 25.0}.get(
                action.action, 20.0
            )
            if cost > budget_left and selected:
                continue
            budget_left -= cost
            selected.append(action)
        return [action.to_dict() for action in selected]

''',
    'ai_student/services/state_engine.py': r'''
"""Unified state-update engine for Typlore V6.1.

Every new learning action goes through ``record_learning`` so the same path
writes the event, assessment, transition, snapshot and current state.  The
legacy V5 engine remains the source for its simulated episodes; new manual
and multimodal entries use this engine instead of scattering update logic
across UI and services.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from ai_student.student.models import SCHEMA_VERSION, normalize_data_origin
from ai_student.student.state import (
    CognitiveState,
    KnowledgeState,
    LearningState,
    MemoryState,
    UnifiedStudentState,
    knowledge_state_from_record,
)
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import (
    LearningEvent,
    StateTransition,
    normalize_timestamp,
    utc_now,
)


STATE_ENGINE_VERSION = "typlore-state-engine/6.1"


class StateEngine:
    """Single write path for learning evidence and state transitions."""

    def __init__(
        self,
        store: TyploreStore,
        now_factory: Callable[[], str] = utc_now,
    ) -> None:
        self.store = store
        self.now_factory = now_factory

    def ensure_state(self, student_id: str, timestamp: Optional[str] = None) -> UnifiedStudentState:
        student = self.store.get_student(student_id)
        if student is None:
            raise ValueError("student does not exist: " + student_id)
        current = self.store.get_current_state(student_id)
        if current is not None and current.state:
            try:
                unified = UnifiedStudentState.from_dict(current.state)
                if unified.student_id == student_id:
                    return unified
            except (ValueError, TypeError):
                # A V5-shadow state is not a unified state. Build a fresh
                # unified view from persisted knowledge evidence instead.
                pass
        now = normalize_timestamp(timestamp or self.now_factory())
        unified = self.build_state(student_id, now)
        self.store.write_state_snapshot(
            student_id=student_id,
            state=unified.to_dict(),
            day_index=current.day_index if current else 0,
            data_origin=unified.data_origin,
            source="state_engine_initial",
            source_schema_version=unified.schema_version,
            timestamp=now,
            make_current=True,
        )
        return unified

    def build_state(
        self,
        student_id: str,
        timestamp: Optional[str] = None,
        include_knowledge: bool = True,
    ) -> UnifiedStudentState:
        student = self.store.get_student(student_id)
        if student is None:
            raise ValueError("student does not exist: " + student_id)
        now = normalize_timestamp(timestamp or self.now_factory())
        metadata = dict(student.metadata or {})
        current = self.store.get_current_state(student_id)
        current_state = None
        if current is not None and current.state:
            try:
                current_state = UnifiedStudentState.from_dict(current.state)
            except (ValueError, TypeError):
                current_state = None
        knowledge = (
            {
                record.knowledge_id: knowledge_state_from_record(record)
                for record in self.store.get_knowledge_states(student_id)
            }
            if include_knowledge
            else {}
        )
        cognitive_raw = (
            current_state.cognitive_state.to_dict()
            if current_state is not None
            else metadata.get("cognitive_state") or {}
        )
        learning_raw = (
            current_state.learning_state.to_dict()
            if current_state is not None
            else metadata.get("learning_state") or {}
        )
        memory_raw = (
            current_state.memory_state.to_dict()
            if current_state is not None
            else metadata.get("memory_state") or {}
        )
        state = UnifiedStudentState(
            student_id=student_id,
            age=float(metadata.get("age", 6.0)),
            current_goal=str(metadata.get("current_goal") or "建立可追踪的学习证据"),
            knowledge_state=knowledge,
            cognitive_state=CognitiveState.from_dict(cognitive_raw),
            learning_state=LearningState.from_dict(learning_raw),
            memory_state=MemoryState.from_dict(memory_raw),
            updated_at=now,
            data_origin=metadata.get("data_origin") or "inferred",
        )
        return state.validate()

    def get_state(self, student_id: str) -> UnifiedStudentState:
        current = self.store.get_current_state(student_id)
        if current is not None and current.state:
            try:
                return UnifiedStudentState.from_dict(current.state)
            except (ValueError, TypeError):
                pass
        return self.ensure_state(student_id)

    def record_learning(
        self,
        student_id: str,
        event: LearningEvent,
        assessment: AssessmentRecord,
        before_state: Optional[Dict[str, Any]] = None,
        confidence: Optional[float] = None,
        update_method: str = STATE_ENGINE_VERSION,
        prepare: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        if event.student_id != student_id or assessment.student_id != student_id:
            raise ValueError("event, assessment and student_id must match")
        if assessment.event_id and assessment.event_id != event.event_id:
            raise ValueError("assessment.event_id must match its learning event")
        with self.store.atomic():
            self.ensure_state(student_id, event.timestamp)
            before = before_state or self.get_state(student_id).to_dict()
            if prepare is not None:
                prepare()
            self.store.write_learning_event(event)
            assessment = AssessmentRecord(
                **{
                    **assessment.to_dict(),
                    "event_id": event.event_id,
                    "student_id": student_id,
                }
            )
            self.store.record_assessment(assessment, update_knowledge=True)
            after = self.build_state(student_id, event.timestamp).to_dict()
            after_unified = UnifiedStudentState.from_dict(after)
            self._update_cognitive(after_unified, event, assessment)
            after = after_unified.to_dict()
            transition = StateTransition(
                student_id=student_id,
                trigger_event_id=event.event_id,
                before_state=before,
                after_state=after,
                evidence={
                    "assessment_id": assessment.assessment_id,
                    "event_id": event.event_id,
                    "source": event.data_origin,
                    "assessment": assessment.to_dict(),
                },
                update_method=update_method,
                model_version=STATE_ENGINE_VERSION,
                confidence=float(
                    confidence
                    if confidence is not None
                    else assessment.evidence.get("confidence", 0.7)
                    if isinstance(assessment.evidence, dict)
                    else 0.7
                ),
                timestamp=event.timestamp,
            )
            snapshot = self.store.record_state_transition(transition)
        return {
            "event_id": event.event_id,
            "assessment_id": assessment.assessment_id,
            "transition_id": transition.transition_id,
            "snapshot_id": snapshot.snapshot_id if snapshot else None,
            "before_state": before,
            "after_state": after,
        }

    def _update_cognitive(
        self,
        state: UnifiedStudentState,
        event: LearningEvent,
        assessment: AssessmentRecord,
    ) -> None:
        """Transparent, evidence-bound cognitive-state adjustment.

        This is a deterministic rule model, not a real physiological
        measurement.  Values keep the event's data origin and are only
        written when evidence is available.
        """

        cognitive = state.cognitive_state
        evidence = assessment.evidence if isinstance(assessment.evidence, dict) else {}
        observation = event.observation if isinstance(event.observation, dict) else {}
        outcome = assessment.outcome

        attention_value = evidence.get("attention", observation.get("attention"))
        if attention_value is not None:
            cognitive.attention = max(0.0, min(1.0, float(attention_value)))
        fatigue_value = evidence.get("fatigue", observation.get("fatigue"))
        if fatigue_value is not None:
            cognitive.fatigue = max(0.0, min(1.0, float(fatigue_value)))
        motivation_value = evidence.get("motivation", observation.get("motivation"))
        if motivation_value is not None:
            cognitive.motivation = max(0.0, min(1.0, float(motivation_value)))
        confusion_value = evidence.get("confusion", observation.get("confusion"))
        if confusion_value is not None:
            cognitive.confusion = max(0.0, min(1.0, float(confusion_value)))

        duration = event.duration_seconds or 0.0
        if fatigue_value is None:
            cognitive.fatigue = max(
                0.0, min(1.0, cognitive.fatigue + min(0.12, duration / 6000.0))
            )
        if confusion_value is None:
            cognitive.confusion = max(
                0.0,
                min(
                    1.0,
                    cognitive.confusion + 0.10 if outcome == "incorrect"
                    else cognitive.confusion - 0.08 if outcome == "correct"
                    else cognitive.confusion,
                ),
            )
        if motivation_value is None:
            cognitive.motivation = max(
                0.0,
                min(
                    1.0,
                    cognitive.motivation + 0.04 if outcome == "correct"
                    else cognitive.motivation - 0.03 if outcome == "incorrect"
                    else cognitive.motivation,
                ),
            )
        cognitive.source = assessment.data_origin
        cognitive.timestamp = assessment.timestamp
        cognitive.algorithm_version = STATE_ENGINE_VERSION

    def recompute_state(
        self,
        student_id: str,
        at: Optional[str] = None,
        persist_snapshot: bool = True,
    ) -> Dict[str, Any]:
        """Rebuild a point-in-time state from immutable evidence.

        Recalculation does not overwrite events or assessments.  It returns a
        diagnostic state and can append a separate snapshot labelled
        ``recompute`` so reviewers can compare old and new algorithms.
        """

        timestamp = normalize_timestamp(at or self.now_factory())
        events = [
            event
            for event in self.store.query_events(student_id)
            if event.timestamp <= timestamp
        ]
        events.sort(key=lambda event: (event.timestamp, event.event_id))
        assessments = {
            assessment.event_id: assessment
            for assessment in self.store.query_assessments(student_id)
            if assessment.event_id
        }
        state = self._recompute_baseline(student_id, timestamp)
        for event in events:
            assessment = assessments.get(event.event_id)
            if assessment is None:
                continue
            normalized = assessment.normalized_score()
            if normalized is None:
                continue
            item = state.knowledge_state.get(event.knowledge_id)
            if item is None:
                item = KnowledgeState(
                    concept_id=event.knowledge_id,
                    name=event.knowledge_id,
                    subject=event.subject,
                    source="simulated",
                )
                state.knowledge_state[event.knowledge_id] = item
            alpha = 0.45
            item.mastery = max(0.0, min(1.0, item.mastery * (1 - alpha) + normalized * alpha))
            if assessment.understanding is not None:
                item.understanding = assessment.understanding
            if assessment.application is not None:
                item.application = assessment.application
            if assessment.transfer is not None:
                item.transfer = assessment.transfer
        state.updated_at = timestamp
        snapshot_id = None
        if persist_snapshot:
            snapshot = self.store.write_state_snapshot(
                student_id=student_id,
                state=state.to_dict(),
                day_index=max(
                    (event.day_index for event in events),
                    default=0,
                ),
                data_origin=state.data_origin,
                source="state_engine_recompute",
                source_schema_version=state.schema_version,
                timestamp=timestamp,
            )
            snapshot_id = snapshot.snapshot_id
        return {
            "at": timestamp,
            "state": state.to_dict(),
            "snapshot_id": snapshot_id,
            "replayed_events": len(events),
            "replayed_assessments": sum(
                1 for event in events if event.event_id in assessments
            ),
            "algorithm_version": STATE_ENGINE_VERSION,
        }

    def _recompute_baseline(
        self,
        student_id: str,
        timestamp: str,
    ) -> UnifiedStudentState:
        snapshots = self.store.query_snapshots(student_id)
        baseline = None
        for snapshot in snapshots:
            if snapshot.timestamp > timestamp:
                continue
            if snapshot.source in ("state_engine_initial", "state_engine_recompute"):
                baseline = snapshot.state
                break
        if baseline is None:
            for snapshot in snapshots:
                if snapshot.timestamp <= timestamp:
                    baseline = snapshot.state
                    break
        if baseline:
            try:
                state = UnifiedStudentState.from_dict(baseline)
                # Historical replay must start from a knowledge-empty state.
                # Initial snapshots may include a seeded projection that would
                # otherwise be double-counted when evidence is replayed.
                state.knowledge_state = {}
                state.updated_at = timestamp
                return state.validate()
            except (ValueError, TypeError):
                pass
        state = self.build_state(student_id, timestamp, include_knowledge=False)
        state.updated_at = timestamp
        return state

    def next_actions(self, student_id: str, limit: int = 5) -> List[Dict[str, Any]]:
        states = self.store.get_knowledge_states(student_id)
        now = self.now_factory()
        due = [
            item
            for item in states
            if item.next_review_at and item.is_due(now)
        ]
        due.sort(key=lambda item: (item.mastery, item.next_review_at or ""))
        weak = sorted(
            [item for item in states if item.mastery < 0.5],
            key=lambda item: (item.mastery, -item.attempts),
        )
        actions: List[Dict[str, Any]] = []
        seen = set()
        for item in due:
            key = ("review", item.knowledge_id)
            if key not in seen:
                seen.add(key)
                actions.append(
                    {
                        "action": "间隔复习",
                        "knowledge_id": item.knowledge_id,
                        "name": item.display_name,
                        "reason": "复习已到期",
                    }
                )
        for item in weak:
            key = ("remediate", item.knowledge_id)
            if key not in seen:
                seen.add(key)
                actions.append(
                    {
                        "action": "补弱精练",
                        "knowledge_id": item.knowledge_id,
                        "name": item.display_name,
                        "reason": "掌握度低于 50%",
                    }
                )
        if not actions:
            actions.append(
                {
                    "action": "推进新知",
                    "knowledge_id": "",
                    "name": "选择下一知识点",
                    "reason": "当前无到期复习或明显薄弱点",
                }
            )
        return actions[:limit]

''',
    'ai_student/services/trajectory.py': r'''
"""Long-term trajectory queries and reconstruction for V6.1."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import normalize_timestamp


class TrajectoryService:
    def __init__(self, store: TyploreStore) -> None:
        self.store = store
        self.engine = StateEngine(store)

    def timeline(self, student_id: str) -> Dict[str, Any]:
        return {
            "student_id": student_id,
            "events": [
                event.to_dict() for event in self.store.query_events(student_id)
            ],
            "assessments": [
                assessment.to_dict()
                for assessment in self.store.query_assessments(student_id)
            ],
            "snapshots": [
                snapshot.to_dict()
                for snapshot in self.store.query_snapshots(student_id)
            ],
        }

    def state_at(self, student_id: str, at: str) -> Dict[str, Any]:
        timestamp = normalize_timestamp(at)
        snapshots = [
            snapshot
            for snapshot in self.store.query_snapshots(student_id)
            if snapshot.timestamp <= timestamp
        ]
        if snapshots:
            snapshot = snapshots[-1]
            return {
                "source": snapshot.source,
                "timestamp": snapshot.timestamp,
                "state": snapshot.state,
            }
        return self.engine.recompute_state(
            student_id, at=timestamp, persist_snapshot=False
        )

    def knowledge_progression(
        self,
        student_id: str,
        knowledge_id: str,
    ) -> List[Dict[str, Any]]:
        rows = []
        for snapshot in self.store.query_snapshots(student_id):
            state = snapshot.state or {}
            knowledge_state = (
                state.get("knowledge_state")
                if isinstance(state, dict)
                else None
            )
            item = None
            if isinstance(knowledge_state, dict):
                item = knowledge_state.get(knowledge_id)
            if item:
                rows.append(
                    {
                        "timestamp": snapshot.timestamp,
                        "mastery": item.get("mastery"),
                        "understanding": item.get("understanding"),
                        "application": item.get("application"),
                        "transfer": item.get("transfer"),
                        "forgetting_level": item.get("forgetting_level"),
                    }
                )
        return rows

    def compare(
        self,
        student_id: str,
        first_at: str,
        second_at: str,
    ) -> Dict[str, Any]:
        first = self.state_at(student_id, first_at)["state"]
        second = self.state_at(student_id, second_at)["state"]
        first_ks = first.get("knowledge_state") or {}
        second_ks = second.get("knowledge_state") or {}
        keys = sorted(set(first_ks) | set(second_ks))
        differences = []
        for key in keys:
            old = first_ks.get(key) or {}
            new = second_ks.get(key) or {}
            old_mastery = old.get("mastery", 0.0)
            new_mastery = new.get("mastery", 0.0)
            if abs(float(new_mastery) - float(old_mastery)) >= 1e-6:
                differences.append(
                    {
                        "knowledge_id": key,
                        "before": old_mastery,
                        "after": new_mastery,
                        "delta": round(float(new_mastery) - float(old_mastery), 4),
                    }
                )
        return {
            "student_id": student_id,
            "first_at": normalize_timestamp(first_at),
            "second_at": normalize_timestamp(second_at),
            "differences": differences,
        }

''',
    'ai_student/storage/__init__.py': r'''
"""SQLite persistence for Typlore V6."""

from .database import TyploreStore, default_database_path

__all__ = ["TyploreStore", "default_database_path"]

''',
    'ai_student/storage/database.py': r'''
"""SQLite-backed V6 student and trajectory storage."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from uuid import uuid4

from ai_student.student.knowledge import (
    KnowledgeStateRecord,
    format_utc,
    next_review_at,
    parse_utc,
)
from ai_student.student.models import (
    SCHEMA_VERSION,
    StudentRecord,
    StudentStateRecord,
    ensure_json_object,
    normalize_data_origin,
)
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import (
    LEARNING_EVENT_SCHEMA_VERSION,
    LearningEvent,
    StateSnapshot,
    StateTransition,
    normalize_timestamp,
    utc_now,
)


DATABASE_SCHEMA_VERSION = 3
REQUIRED_TABLES = (
    "students",
    "student_states",
    "learning_events",
    "state_transitions",
    "state_snapshots",
    "knowledge_points",
    "assessments",
    "model_versions",
)
V6_EXTENSION_TABLES = (
    "knowledge_states",
    "analysis_reports",
    "import_ledger",
    "app_settings",
)
ALL_TABLES = REQUIRED_TABLES + V6_EXTENSION_TABLES
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else PROJECT_ROOT
)
DEFAULT_DATABASE_PATH = RUNTIME_ROOT / "数据" / "v6" / "typlore.db"
_data_override = os.environ.get("TYPLORE_DATA_DIR")
if _data_override:
    DEFAULT_DATABASE_PATH = Path(_data_override) / "v6" / "typlore.db"
SCHEMA_PATH = (
    Path(getattr(sys, "_MEIPASS")) / "ai_student" / "storage" / "schema.sql"
    if getattr(sys, "frozen", False)
    else Path(__file__).with_name("schema.sql")
)


def default_database_path() -> Path:
    return DEFAULT_DATABASE_PATH


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load_json(value: str) -> Any:
    return json.loads(value)


class TyploreStore:
    """Small transaction-oriented facade over the V6 SQLite database."""

    def __init__(self, db_path: Optional[Path] = None, initialize: bool = True) -> None:
        self.db_path = Path(db_path or default_database_path()).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._connection = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = FULL")
            if initialize:
                self.initialize_database()

    def __enter__(self) -> "TyploreStore":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("database connection is closed")
        return self._connection

    @contextmanager
    def atomic(self):
        """Group several store calls into one durable transaction.

        Nested calls are safe: only the outermost block commits or rolls back.
        """

        with self._lock:
            outermost = self._tx_depth == 0
            if outermost:
                self.connection.execute("BEGIN IMMEDIATE")
            self._tx_depth += 1
            try:
                yield self
            except BaseException:
                self._tx_depth -= 1
                if outermost:
                    try:
                        self.connection.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            else:
                self._tx_depth -= 1
                if outermost:
                    self.connection.execute("COMMIT")

    def initialize_database(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._lock:
            current = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
            if current > DATABASE_SCHEMA_VERSION:
                raise RuntimeError(
                    "database schema is newer than this program: "
                    + str(current)
                )
            if 0 < current < DATABASE_SCHEMA_VERSION:
                backup = str(self.db_path) + ".pre_v" + str(current) + ".bak"
                if not Path(backup).exists():
                    self.connection.execute("VACUUM INTO ?", (backup,))
            self.connection.executescript(schema)
            self._apply_migrations(current)
            self.connection.execute(
                "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(DATABASE_SCHEMA_VERSION),),
            )
            self.connection.execute(
                "PRAGMA user_version = " + str(DATABASE_SCHEMA_VERSION)
            )

    def _table_columns(self, table: str) -> set:
        rows = self.connection.execute("PRAGMA table_info(" + table + ")").fetchall()
        return {row["name"] for row in rows}

    def _add_column_if_missing(
        self, table: str, column: str, definition: str
    ) -> None:
        if column not in self._table_columns(table):
            self.connection.execute(
                "ALTER TABLE " + table + " ADD COLUMN " + column + " " + definition
            )

    def _apply_migrations(self, current: int) -> None:
        """Idempotently upgrade known V6 databases to schema 3.

        ``schema.sql`` already creates the final shape for fresh databases.
        These ALTER statements make older V1/V2 databases compatible without
        rewriting their existing evidence tables.
        """

        if current < 3:
            self._add_column_if_missing(
                "learning_events",
                "start_time",
                "TEXT",
            )
            self._add_column_if_missing(
                "learning_events",
                "end_time",
                "TEXT",
            )
            self._add_column_if_missing(
                "learning_events",
                "duration_seconds",
                "REAL CHECK (duration_seconds IS NULL OR duration_seconds >= 0)",
            )
            self._add_column_if_missing(
                "learning_events",
                "data_source",
                "TEXT NOT NULL DEFAULT 'manual'",
            )
            for column, definition in (
                ("correctness", "INTEGER CHECK (correctness IN (0, 1))"),
                (
                    "understanding",
                    "REAL CHECK (understanding IS NULL OR understanding BETWEEN 0 AND 1)",
                ),
                (
                    "application",
                    "REAL CHECK (application IS NULL OR application BETWEEN 0 AND 1)",
                ),
                (
                    "transfer",
                    "REAL CHECK (transfer IS NULL OR transfer BETWEEN 0 AND 1)",
                ),
                (
                    "difficulty",
                    "REAL CHECK (difficulty IS NULL OR difficulty BETWEEN 0 AND 1)",
                ),
                (
                    "hints_used",
                    "INTEGER NOT NULL DEFAULT 0 CHECK (hints_used >= 0)",
                ),
                (
                    "attempts",
                    "INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1)",
                ),
            ):
                self._add_column_if_missing("assessments", column, definition)
            for column, definition in (
                ("understanding", "REAL NOT NULL DEFAULT 0 CHECK (understanding BETWEEN 0 AND 1)"),
                ("application", "REAL NOT NULL DEFAULT 0 CHECK (application BETWEEN 0 AND 1)"),
                ("transfer", "REAL NOT NULL DEFAULT 0 CHECK (transfer BETWEEN 0 AND 1)"),
                (
                    "forgetting_level",
                    "REAL NOT NULL DEFAULT 0 CHECK (forgetting_level BETWEEN 0 AND 1)",
                ),
            ):
                self._add_column_if_missing("knowledge_states", column, definition)

    def validate_schema(self) -> Dict[str, Any]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            names = {row["name"] for row in rows}
            missing = [name for name in ALL_TABLES if name not in names]
            foreign_keys = self.connection.execute("PRAGMA foreign_keys").fetchone()[0]
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if missing:
            raise RuntimeError("missing tables: " + ", ".join(missing))
        if not foreign_keys:
            raise RuntimeError("SQLite foreign-key enforcement is disabled")
        return {
            "ok": True,
            "schema_version": int(version),
            "tables": list(REQUIRED_TABLES),
            "additional_tables": list(V6_EXTENSION_TABLES),
            "total_tables": len(ALL_TABLES),
            "foreign_keys": True,
        }

    def create_student(
        self,
        student_id: str,
        display_name: str,
        metadata: Optional[Dict[str, Any]] = None,
        status: str = "active",
        timestamp: Optional[str] = None,
    ) -> StudentRecord:
        now = normalize_timestamp(timestamp or utc_now())
        metadata = dict(metadata or {})
        record = StudentRecord(
            student_id=student_id.strip(),
            display_name=display_name.strip(),
            created_at=now,
            updated_at=now,
            status=status,
            metadata=metadata,
        )
        record.validate()
        with self._lock:
            try:
                self.connection.execute(
                    "INSERT INTO students("
                    "student_id, display_name, created_at, updated_at, status, "
                    "metadata_json, schema_version"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        record.student_id,
                        record.display_name,
                        record.created_at,
                        record.updated_at,
                        record.status,
                        _json(record.metadata),
                        record.schema_version,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("student already exists: " + record.student_id) from exc
        return record

    def get_student(self, student_id: str) -> Optional[StudentRecord]:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM students WHERE student_id = ?", (student_id,)
            ).fetchone()
        if row is None:
            return None
        return StudentRecord(
            student_id=row["student_id"],
            display_name=row["display_name"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            status=row["status"],
            metadata=_load_json(row["metadata_json"]),
            schema_version=row["schema_version"],
        )

    def _require_student(self, student_id: str) -> None:
        if self.get_student(student_id) is None:
            raise ValueError("student does not exist: " + student_id)

    def write_learning_event(self, event: LearningEvent) -> LearningEvent:
        self._require_student(event.student_id)
        with self._lock:
            try:
                self.connection.execute(
                    "INSERT INTO learning_events("
                    "event_id, student_id, timestamp, day_index, session_id, "
                    "event_type, subject, knowledge_id, action, input_json, "
                    "observation_json, evidence_source, data_origin, "
                    "schema_version, recorded_at, start_time, end_time, "
                    "duration_seconds, data_source"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.event_id,
                        event.student_id,
                        event.timestamp,
                        int(event.day_index),
                        event.session_id,
                        event.event_type,
                        event.subject,
                        event.knowledge_id,
                        event.action,
                        _json(event.input),
                        _json(event.observation),
                        event.evidence_source,
                        event.data_origin,
                        event.schema_version,
                        event.recorded_at,
                        event.start_time,
                        event.end_time,
                        event.duration_seconds,
                        event.data_source,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("learning event could not be written: " + str(exc)) from exc
        return event

    def _event_from_row(self, row: sqlite3.Row) -> LearningEvent:
        return LearningEvent(
            event_id=row["event_id"],
            student_id=row["student_id"],
            timestamp=row["timestamp"],
            day_index=row["day_index"],
            session_id=row["session_id"],
            event_type=row["event_type"],
            subject=row["subject"],
            knowledge_id=row["knowledge_id"],
            action=row["action"],
            input=_load_json(row["input_json"]),
            observation=_load_json(row["observation_json"]),
            evidence_source=row["evidence_source"],
            data_origin=row["data_origin"],
            schema_version=row["schema_version"],
            recorded_at=row["recorded_at"],
            start_time=row["start_time"] if "start_time" in row.keys() else None,
            end_time=row["end_time"] if "end_time" in row.keys() else None,
            duration_seconds=(
                row["duration_seconds"] if "duration_seconds" in row.keys() else None
            ),
            data_source=row["data_source"] if "data_source" in row.keys() else "manual",
        )

    def query_events(
        self,
        student_id: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[LearningEvent]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if start is not None:
            clauses.append("timestamp >= ?")
            params.append(normalize_timestamp(start))
        if end is not None:
            clauses.append("timestamp <= ?")
            params.append(normalize_timestamp(end))
        if event_type is not None:
            clauses.append("event_type = ?")
            params.append(event_type)
        sql = (
            "SELECT * FROM learning_events WHERE "
            + " AND ".join(clauses)
            + " ORDER BY timestamp, recorded_at, event_id"
        )
        if limit is not None:
            if int(limit) < 1:
                raise ValueError("limit must be at least 1")
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [self._event_from_row(row) for row in rows]

    def get_current_state(self, student_id: str) -> Optional[StudentStateRecord]:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM student_states WHERE student_id = ?", (student_id,)
            ).fetchone()
        if row is None:
            return None
        return StudentStateRecord(
            student_id=row["student_id"],
            state_version=row["state_version"],
            day_index=row["day_index"],
            state=_load_json(row["state_json"]),
            data_origin=row["data_origin"],
            source_schema_version=row["source_schema_version"],
            last_transition_id=row["last_transition_id"],
            updated_at=row["updated_at"],
        )

    def write_state_snapshot(
        self,
        student_id: str,
        state: Dict[str, Any],
        day_index: int,
        data_origin: str,
        source: str,
        source_schema_version: str,
        timestamp: Optional[str] = None,
        make_current: bool = False,
        transition_id: Optional[str] = None,
    ) -> StateSnapshot:
        self._require_student(student_id)
        ensure_json_object(state, "state")
        now = normalize_timestamp(timestamp or utc_now())
        snapshot = StateSnapshot(
            snapshot_id=uuid4().hex,
            student_id=student_id,
            timestamp=now,
            day_index=int(day_index),
            state=state,
            source=source,
            data_origin=normalize_data_origin(data_origin),
            transition_id=transition_id,
        )
        with self.atomic():
            self.connection.execute(
                "INSERT INTO state_snapshots("
                "snapshot_id, student_id, timestamp, day_index, state_json, "
                "source, data_origin, transition_id, created_at, schema_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    snapshot.snapshot_id,
                    snapshot.student_id,
                    snapshot.timestamp,
                    snapshot.day_index,
                    _json(snapshot.state),
                    snapshot.source,
                    snapshot.data_origin,
                    snapshot.transition_id,
                    snapshot.created_at,
                    SCHEMA_VERSION,
                ),
            )
            if make_current:
                self._upsert_current_state(
                    student_id=student_id,
                    day_index=snapshot.day_index,
                    state=snapshot.state,
                    data_origin=snapshot.data_origin,
                    source_schema_version=source_schema_version,
                    timestamp=snapshot.timestamp,
                    transition_id=transition_id,
                )
        return snapshot

    def _upsert_current_state(
        self,
        student_id: str,
        day_index: int,
        state: Dict[str, Any],
        data_origin: str,
        source_schema_version: str,
        timestamp: str,
        transition_id: Optional[str],
    ) -> None:
        self.connection.execute(
            "INSERT INTO student_states("
            "student_id, state_version, day_index, state_json, data_origin, "
            "source_schema_version, last_transition_id, updated_at"
            ") VALUES (?, 1, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(student_id) DO UPDATE SET "
            "state_version = student_states.state_version + 1, "
            "day_index = excluded.day_index, "
            "state_json = excluded.state_json, "
            "data_origin = excluded.data_origin, "
            "source_schema_version = excluded.source_schema_version, "
            "last_transition_id = excluded.last_transition_id, "
            "updated_at = excluded.updated_at",
            (
                student_id,
                int(day_index),
                _json(state),
                data_origin,
                source_schema_version,
                transition_id,
                timestamp,
            ),
        )

    def record_state_transition(
        self,
        transition: StateTransition,
        create_snapshot: bool = True,
    ) -> Optional[StateSnapshot]:
        with self.atomic():
            self._require_student(transition.student_id)
            current = self.get_current_state(transition.student_id)
            if current is not None and _json(current.state) != _json(transition.before_state):
                raise ValueError("before_state does not match the current student state")
            trigger = self.connection.execute(
                "SELECT student_id FROM learning_events WHERE event_id = ?",
                (transition.trigger_event_id,),
            ).fetchone()
            if trigger is None:
                raise ValueError("trigger_event_id does not exist")
            if trigger["student_id"] != transition.student_id:
                raise ValueError("trigger event belongs to another student")
            self.connection.execute(
                "INSERT INTO state_transitions("
                "transition_id, student_id, trigger_event_id, "
                "before_state_json, after_state_json, evidence_json, "
                "update_method, model_version, confidence, timestamp"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    transition.transition_id,
                    transition.student_id,
                    transition.trigger_event_id,
                    _json(transition.before_state),
                    _json(transition.after_state),
                    _json(transition.evidence),
                    transition.update_method,
                    transition.model_version,
                    transition.confidence,
                    transition.timestamp,
                ),
            )
            self._upsert_current_state(
                student_id=transition.student_id,
                day_index=int(transition.after_state.get("day_index", 0)),
                state=transition.after_state,
                data_origin=normalize_data_origin(
                    transition.after_state.get("data_origin", "inferred")
                ),
                source_schema_version=str(
                    transition.after_state.get("schema_version", SCHEMA_VERSION)
                ),
                timestamp=transition.timestamp,
                transition_id=transition.transition_id,
            )
            snapshot = None
            if create_snapshot:
                snapshot = self._insert_transition_snapshot(transition)
            return snapshot

    def _insert_transition_snapshot(self, transition: StateTransition) -> StateSnapshot:
        snapshot = StateSnapshot(
            snapshot_id=uuid4().hex,
            student_id=transition.student_id,
            timestamp=transition.timestamp,
            day_index=int(transition.after_state.get("day_index", 0)),
            state=transition.after_state,
            source="state_transition",
            data_origin=normalize_data_origin(
                transition.after_state.get("data_origin", "inferred")
            ),
            transition_id=transition.transition_id,
        )
        self.connection.execute(
            "INSERT INTO state_snapshots("
            "snapshot_id, student_id, timestamp, day_index, state_json, "
            "source, data_origin, transition_id, created_at, schema_version"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                snapshot.snapshot_id,
                snapshot.student_id,
                snapshot.timestamp,
                snapshot.day_index,
                _json(snapshot.state),
                snapshot.source,
                snapshot.data_origin,
                snapshot.transition_id,
                snapshot.created_at,
                SCHEMA_VERSION,
            ),
        )
        return snapshot

    def query_snapshots(
        self,
        student_id: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
    ) -> List[StateSnapshot]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if start is not None:
            clauses.append("timestamp >= ?")
            params.append(normalize_timestamp(start))
        if end is not None:
            clauses.append("timestamp <= ?")
            params.append(normalize_timestamp(end))
        sql = (
            "SELECT * FROM state_snapshots WHERE "
            + " AND ".join(clauses)
            + " ORDER BY timestamp, created_at, snapshot_id"
        )
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            StateSnapshot(
                snapshot_id=row["snapshot_id"],
                student_id=row["student_id"],
                timestamp=row["timestamp"],
                day_index=row["day_index"],
                state=_load_json(row["state_json"]),
                source=row["source"],
                data_origin=row["data_origin"],
                transition_id=row["transition_id"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def upsert_knowledge_point(
        self,
        knowledge_id: str,
        subject: str,
        chapter: str,
        name: str,
        description: str = "",
        difficulty: float = 0.5,
        prerequisites: Optional[Iterable[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        data_origin: str = "inferred",
        timestamp: Optional[str] = None,
    ) -> None:
        now = normalize_timestamp(timestamp or utc_now())
        knowledge_id = knowledge_id.strip()
        if not knowledge_id:
            raise ValueError("knowledge_id must not be empty")
        if not subject.strip() or not name.strip():
            raise ValueError("subject and name must not be empty")
        if not 0.0 <= float(difficulty) <= 1.0:
            raise ValueError("difficulty must be between 0 and 1")
        origin = normalize_data_origin(data_origin)
        with self._lock:
            self.connection.execute(
                "INSERT INTO knowledge_points("
                "knowledge_id, subject, chapter, name, description, difficulty, "
                "prerequisites_json, metadata_json, data_origin, created_at, "
                "updated_at, schema_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(knowledge_id) DO UPDATE SET "
                "subject = excluded.subject, chapter = excluded.chapter, "
                "name = excluded.name, description = excluded.description, "
                "difficulty = excluded.difficulty, "
                "prerequisites_json = excluded.prerequisites_json, "
                "metadata_json = excluded.metadata_json, "
                "data_origin = excluded.data_origin, updated_at = excluded.updated_at",
                (
                    knowledge_id,
                    subject.strip(),
                    chapter.strip(),
                    name.strip(),
                    description.strip(),
                    float(difficulty),
                    _json(list(prerequisites or [])),
                    _json(dict(metadata or {})),
                    origin,
                    now,
                    now,
                    SCHEMA_VERSION,
                ),
            )

    def find_knowledge_id(
        self,
        subject: str,
        name: str,
        data_origins: Optional[Iterable[str]] = None,
    ) -> Optional[str]:
        clauses = ["subject = ?", "name = ?"]
        params: List[Any] = [subject.strip(), name.strip()]
        if data_origins is not None:
            origins = [normalize_data_origin(origin) for origin in data_origins]
            if not origins:
                return None
            clauses.append(
                "data_origin IN (" + ",".join("?" for _ in origins) + ")"
            )
            params.extend(origins)
        with self._lock:
            row = self.connection.execute(
                "SELECT knowledge_id FROM knowledge_points "
                "WHERE " + " AND ".join(clauses) +
                " ORDER BY updated_at LIMIT 1",
                params,
            ).fetchone()
        return row["knowledge_id"] if row else None

    def register_model_version(
        self,
        model_version: str,
        provider: str,
        model_name: str,
        purpose: str,
        metadata: Optional[Dict[str, Any]] = None,
        data_origin: str = "inferred",
        active: bool = True,
        timestamp: Optional[str] = None,
    ) -> None:
        if not all(
            item.strip()
            for item in (model_version, provider, model_name, purpose)
        ):
            raise ValueError("model version, provider, model name and purpose are required")
        with self._lock:
            self.connection.execute(
                "INSERT INTO model_versions("
                "model_version, provider, model_name, purpose, metadata_json, "
                "data_origin, created_at, active"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(model_version) DO UPDATE SET "
                "provider = excluded.provider, model_name = excluded.model_name, "
                "purpose = excluded.purpose, metadata_json = excluded.metadata_json, "
                "data_origin = excluded.data_origin, active = excluded.active",
                (
                    model_version.strip(),
                    provider.strip(),
                    model_name.strip(),
                    purpose.strip(),
                    _json(dict(metadata or {})),
                    normalize_data_origin(data_origin),
                    normalize_timestamp(timestamp or utc_now()),
                    1 if active else 0,
                ),
            )

    # ------------------------------------------------------ students ----
    def update_student_display_name(self, student_id: str, display_name: str) -> None:
        if not display_name.strip():
            raise ValueError("display_name must not be empty")
        with self._lock:
            cursor = self.connection.execute(
                "UPDATE students SET display_name = ?, updated_at = ? "
                "WHERE student_id = ?",
                (display_name.strip(), utc_now(), student_id),
            )
            if cursor.rowcount == 0:
                raise ValueError("student does not exist: " + student_id)

    def list_students(self) -> List[StudentRecord]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT * FROM students ORDER BY created_at, student_id"
            ).fetchall()
        return [
            StudentRecord(
                student_id=row["student_id"],
                display_name=row["display_name"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                status=row["status"],
                metadata=_load_json(row["metadata_json"]),
                schema_version=row["schema_version"],
            )
            for row in rows
        ]

    def get_event_origin_counts(self, student_id: str) -> Dict[str, int]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT data_origin, COUNT(*) AS count FROM learning_events "
                "WHERE student_id = ? GROUP BY data_origin",
                (student_id,),
            ).fetchall()
        return {row["data_origin"]: int(row["count"]) for row in rows}

    def next_day_index(self, student_id: str) -> int:
        with self._lock:
            row = self.connection.execute(
                "SELECT MAX(day_index) AS max_day FROM learning_events "
                "WHERE student_id = ?",
                (student_id,),
            ).fetchone()
        if row is None or row["max_day"] is None:
            return 0
        return int(row["max_day"]) + 1

    # ---------------------------------------------------- assessments ----
    def record_assessment(
        self,
        assessment: AssessmentRecord,
        update_knowledge: bool = True,
    ) -> AssessmentRecord:
        self._require_student(assessment.student_id)
        with self.atomic():
            if assessment.knowledge_id:
                row = self.connection.execute(
                    "SELECT knowledge_id FROM knowledge_points WHERE knowledge_id = ?",
                    (assessment.knowledge_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(
                        "knowledge point does not exist: " + assessment.knowledge_id
                    )
            if assessment.event_id:
                row = self.connection.execute(
                    "SELECT student_id FROM learning_events WHERE event_id = ?",
                    (assessment.event_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("assessment event does not exist")
                if row["student_id"] != assessment.student_id:
                    raise ValueError("assessment event belongs to another student")
            try:
                self.connection.execute(
                    "INSERT INTO assessments("
                    "assessment_id, student_id, knowledge_id, event_id, timestamp, "
                    "score, max_score, outcome, evidence_json, data_origin, "
                    "model_version, schema_version, correctness, understanding, "
                    "application, transfer, difficulty, hints_used, attempts"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        assessment.assessment_id,
                        assessment.student_id,
                        assessment.knowledge_id,
                        assessment.event_id,
                        assessment.timestamp,
                        assessment.score,
                        assessment.max_score,
                        assessment.outcome,
                        _json(assessment.evidence),
                        assessment.data_origin,
                        assessment.model_version,
                        assessment.schema_version,
                        1 if assessment.correctness is True
                        else 0 if assessment.correctness is False else None,
                        assessment.understanding,
                        assessment.application,
                        assessment.transfer,
                        assessment.difficulty,
                        assessment.hints_used,
                        assessment.attempts,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("assessment could not be written: " + str(exc)) from exc
            if update_knowledge and assessment.knowledge_id:
                self._apply_assessment_to_knowledge(assessment)
        return assessment

    def _apply_assessment_to_knowledge(self, assessment: AssessmentRecord) -> None:
        normalized = assessment.normalized_score()
        if normalized is None:
            return
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM knowledge_states WHERE student_id = ? AND knowledge_id = ?",
                (assessment.student_id, assessment.knowledge_id),
            ).fetchone()
        prior_mastery = float(row["mastery"]) if row else 0.0
        attempts = int(row["attempts"]) if row else 0
        correct_count = int(row["correct_count"]) if row else 0
        error_count = int(row["error_count"]) if row else 0
        streak = int(row["streak"]) if row else 0
        forgetting_rate = float(row["forgetting_rate"]) if row else 0.02
        prior_understanding = float(row["understanding"]) if row else 0.0
        prior_application = float(row["application"]) if row else 0.0
        prior_transfer = float(row["transfer"]) if row else 0.0
        prior_forgetting_level = float(row["forgetting_level"]) if row else 0.0
        last_practiced_at = row["last_practiced_at"] if row else None

        if last_practiced_at:
            elapsed_days = max(
                0.0,
                (
                    parse_utc(assessment.timestamp) - parse_utc(last_practiced_at)
                ).total_seconds()
                / 86400.0,
            )
        else:
            elapsed_days = 0.0
        decay = min(0.50, max(0.0, forgetting_rate * elapsed_days))
        prior_mastery = max(0.0, prior_mastery * (1.0 - decay))

        alpha = max(0.20, 0.50 - 0.05 * min(attempts, 6))
        mastery = max(0.0, min(1.0, prior_mastery * (1.0 - alpha) + normalized * alpha))
        attempts += 1
        if assessment.outcome == "correct":
            correct_count += 1
            streak += 1
        elif assessment.outcome == "incorrect":
            error_count += 1
            streak = 0
        elif assessment.outcome in ("partial", "retry_correct"):
            streak = max(1, streak)
        origin_factor = {
            "real": 1.0,
            "self_reported": 0.85,
            "simulated": 0.80,
            "inferred": 0.65,
        }[assessment.data_origin]
        confidence = (
            0.35 + 0.55 * (attempts / float(attempts + 4))
        ) * origin_factor
        confidence = max(0.0, min(1.0, confidence))
        evidence = assessment.evidence if isinstance(assessment.evidence, dict) else {}

        def _blend(field: str, fallback: float, old: float) -> float:
            raw = evidence.get(field)
            if raw is None:
                raw = fallback
            try:
                target = max(0.0, min(1.0, float(raw)))
            except (TypeError, ValueError):
                target = fallback
            return max(0.0, min(1.0, old * (1.0 - alpha) + target * alpha))

        understanding = _blend("understanding", normalized, prior_understanding)
        application = _blend("application", normalized, prior_application)
        transfer_fallback = 0.8 if normalized >= 0.8 else 0.4 if normalized >= 0.5 else 0.0
        transfer = _blend("transfer", transfer_fallback, prior_transfer)
        forgetting_level = max(
            forgetting_rate * (1.0 - normalized),
            min(
                1.0,
                (prior_forgetting_level + decay) * (1.0 - 0.55 * normalized),
            ),
        )
        scheduled = next_review_at(assessment.timestamp, mastery, streak)
        self.connection.execute(
            "INSERT INTO knowledge_states("
            "student_id, knowledge_id, mastery, confidence, attempts, "
            "correct_count, error_count, streak, last_practiced_at, "
            "forgetting_rate, next_review_at, understanding, application, "
            "transfer, forgetting_level, data_origin, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(student_id, knowledge_id) DO UPDATE SET "
            "mastery = excluded.mastery, confidence = excluded.confidence, "
            "attempts = excluded.attempts, correct_count = excluded.correct_count, "
            "error_count = excluded.error_count, streak = excluded.streak, "
            "last_practiced_at = excluded.last_practiced_at, "
            "forgetting_rate = excluded.forgetting_rate, "
            "next_review_at = excluded.next_review_at, "
            "understanding = excluded.understanding, "
            "application = excluded.application, "
            "transfer = excluded.transfer, "
            "forgetting_level = excluded.forgetting_level, "
            "data_origin = excluded.data_origin, updated_at = excluded.updated_at",
            (
                assessment.student_id,
                assessment.knowledge_id,
                mastery,
                confidence,
                attempts,
                correct_count,
                error_count,
                streak,
                assessment.timestamp,
                forgetting_rate,
                scheduled,
                understanding,
                application,
                transfer,
                forgetting_level,
                assessment.data_origin,
                assessment.timestamp,
            ),
        )

    def seed_knowledge_state(
        self,
        student_id: str,
        knowledge_id: str,
        mastery: float,
        confidence: float = 0.5,
        attempts: int = 0,
        correct_count: int = 0,
        error_count: int = 0,
        streak: int = 0,
        last_practiced_at: Optional[str] = None,
        forgetting_rate: float = 0.02,
        data_origin: str = "simulated",
        timestamp: Optional[str] = None,
        understanding: float = 0.0,
        application: float = 0.0,
        transfer: float = 0.0,
        forgetting_level: float = 0.0,
    ) -> None:
        """Seed the derived projection from an imported skill snapshot."""

        self._require_student(student_id)
        self._require_knowledge_point(knowledge_id)
        last_seen = (
            normalize_timestamp(last_practiced_at) if last_practiced_at else None
        )
        scheduled = (
            next_review_at(last_seen, float(mastery), int(streak))
            if last_seen
            else None
        )
        now = normalize_timestamp(timestamp or utc_now())
        origin = normalize_data_origin(data_origin)
        with self._lock:
            self.connection.execute(
                "INSERT INTO knowledge_states("
                "student_id, knowledge_id, mastery, confidence, attempts, "
                "correct_count, error_count, streak, last_practiced_at, "
                "forgetting_rate, next_review_at, understanding, application, "
                "transfer, forgetting_level, data_origin, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(student_id, knowledge_id) DO UPDATE SET "
                "mastery = excluded.mastery, confidence = excluded.confidence, "
                "attempts = excluded.attempts, correct_count = excluded.correct_count, "
                "error_count = excluded.error_count, streak = excluded.streak, "
                "last_practiced_at = excluded.last_practiced_at, "
                "forgetting_rate = excluded.forgetting_rate, "
                "next_review_at = excluded.next_review_at, "
                "understanding = excluded.understanding, "
                "application = excluded.application, "
                "transfer = excluded.transfer, "
                "forgetting_level = excluded.forgetting_level, "
                "data_origin = excluded.data_origin, updated_at = excluded.updated_at",
                (
                    student_id,
                    knowledge_id,
                    max(0.0, min(1.0, float(mastery))),
                    max(0.0, min(1.0, float(confidence))),
                    max(0, int(attempts)),
                    max(0, int(correct_count)),
                    max(0, int(error_count)),
                    max(0, int(streak)),
                    last_seen,
                    max(0.0, min(1.0, float(forgetting_rate))),
                    scheduled,
                    max(0.0, min(1.0, float(understanding))),
                    max(0.0, min(1.0, float(application))),
                    max(0.0, min(1.0, float(transfer))),
                    max(0.0, min(1.0, float(forgetting_level))),
                    origin,
                    now,
                ),
            )

    def _require_knowledge_point(self, knowledge_id: str) -> None:
        with self._lock:
            row = self.connection.execute(
                "SELECT knowledge_id FROM knowledge_points WHERE knowledge_id = ?",
                (knowledge_id,),
            ).fetchone()
        if row is None:
            raise ValueError("knowledge point does not exist: " + knowledge_id)

    def query_assessments(
        self,
        student_id: str,
        knowledge_id: Optional[str] = None,
        limit: Optional[int] = None,
        newest_first: bool = False,
    ) -> List[AssessmentRecord]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if knowledge_id is not None:
            clauses.append("knowledge_id = ?")
            params.append(knowledge_id)
        order = "DESC" if newest_first else "ASC"
        sql = (
            "SELECT * FROM assessments WHERE "
            + " AND ".join(clauses)
            + " ORDER BY timestamp " + order + ", assessment_id " + order
        )
        if limit is not None:
            if int(limit) < 1:
                raise ValueError("limit must be at least 1")
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            AssessmentRecord(
                assessment_id=row["assessment_id"],
                student_id=row["student_id"],
                knowledge_id=row["knowledge_id"],
                event_id=row["event_id"],
                timestamp=row["timestamp"],
                score=row["score"],
                max_score=row["max_score"],
                outcome=row["outcome"],
                evidence=_load_json(row["evidence_json"]),
                data_origin=row["data_origin"],
                model_version=row["model_version"],
                schema_version=row["schema_version"],
                correctness=(
                    bool(row["correctness"])
                    if "correctness" in row.keys() and row["correctness"] is not None
                    else None
                ),
                understanding=(
                    row["understanding"]
                    if "understanding" in row.keys() and row["understanding"] is not None
                    else None
                ),
                application=(
                    row["application"]
                    if "application" in row.keys() and row["application"] is not None
                    else None
                ),
                transfer=(
                    row["transfer"]
                    if "transfer" in row.keys() and row["transfer"] is not None
                    else None
                ),
                difficulty=(
                    row["difficulty"]
                    if "difficulty" in row.keys() and row["difficulty"] is not None
                    else None
                ),
                hints_used=(
                    row["hints_used"] if "hints_used" in row.keys() else 0
                ),
                attempts=row["attempts"] if "attempts" in row.keys() else 1,
            )
            for row in rows
        ]

    def get_knowledge_states(
        self,
        student_id: str,
        subject: Optional[str] = None,
    ) -> List[KnowledgeStateRecord]:
        clauses = ["ks.student_id = ?"]
        params: List[Any] = [student_id]
        if subject:
            clauses.append("kp.subject = ?")
            params.append(subject)
        sql = (
            "SELECT ks.*, kp.subject, kp.name, kp.chapter "
            "FROM knowledge_states AS ks "
            "JOIN knowledge_points AS kp ON kp.knowledge_id = ks.knowledge_id "
            "WHERE " + " AND ".join(clauses) +
            " ORDER BY ks.mastery ASC, kp.subject ASC, kp.name ASC"
        )
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            KnowledgeStateRecord(
                student_id=row["student_id"],
                knowledge_id=row["knowledge_id"],
                subject=row["subject"],
                name=row["name"],
                chapter=row["chapter"],
                mastery=float(row["mastery"]),
                confidence=float(row["confidence"]),
                attempts=int(row["attempts"]),
                correct_count=int(row["correct_count"]),
                error_count=int(row["error_count"]),
                streak=int(row["streak"]),
                last_practiced_at=row["last_practiced_at"],
                forgetting_rate=float(row["forgetting_rate"]),
                next_review_at=row["next_review_at"],
                data_origin=row["data_origin"],
                updated_at=row["updated_at"],
                understanding=(
                    row["understanding"] if "understanding" in row.keys() else 0.0
                ),
                application=row["application"] if "application" in row.keys() else 0.0,
                transfer=row["transfer"] if "transfer" in row.keys() else 0.0,
                forgetting_level=(
                    row["forgetting_level"] if "forgetting_level" in row.keys() else 0.0
                ),
            )
            for row in rows
        ]

    def list_knowledge_points(
        self,
        subject: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if subject:
            clauses.append("subject = ?")
            params.append(subject)
        sql = "SELECT * FROM knowledge_points"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY subject, knowledge_id"
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            {
                "knowledge_id": row["knowledge_id"],
                "subject": row["subject"],
                "chapter": row["chapter"],
                "name": row["name"],
                "description": row["description"],
                "difficulty": float(row["difficulty"]),
                "prerequisites": _load_json(row["prerequisites_json"]),
                "metadata": _load_json(row["metadata_json"]),
                "data_origin": row["data_origin"],
            }
            for row in rows
        ]

    # ------------------------------------------------- analyses/reports ----
    def record_analysis_report(
        self,
        student_id: str,
        kind: str,
        title: str,
        summary: str,
        structured: Dict[str, Any],
        markdown: str,
        evidence_hash: str,
        data_origin: str = "inferred",
        model_version: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> str:
        self._require_student(student_id)
        ensure_json_object(structured, "structured")
        if not kind.strip() or not title.strip() or not summary.strip():
            raise ValueError("kind, title and summary are required")
        if not evidence_hash.strip():
            raise ValueError("evidence_hash must not be empty")
        report_id = uuid4().hex
        with self._lock:
            self.connection.execute(
                "INSERT INTO analysis_reports("
                "report_id, student_id, kind, model_version, data_origin, "
                "evidence_hash, title, summary, structured_json, markdown, "
                "created_at, schema_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report_id,
                    student_id,
                    kind.strip(),
                    model_version,
                    normalize_data_origin(data_origin),
                    evidence_hash.strip(),
                    title.strip(),
                    summary.strip(),
                    _json(structured),
                    markdown,
                    normalize_timestamp(timestamp or utc_now()),
                    SCHEMA_VERSION,
                ),
            )
        return report_id

    def list_analysis_reports(
        self,
        student_id: str,
        kind: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        sql = (
            "SELECT * FROM analysis_reports WHERE " + " AND ".join(clauses) +
            " ORDER BY created_at DESC, report_id DESC"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            {
                "report_id": row["report_id"],
                "student_id": row["student_id"],
                "kind": row["kind"],
                "model_version": row["model_version"],
                "data_origin": row["data_origin"],
                "evidence_hash": row["evidence_hash"],
                "title": row["title"],
                "summary": row["summary"],
                "structured": _load_json(row["structured_json"]),
                "markdown": row["markdown"],
                "created_at": row["created_at"],
                "schema_version": row["schema_version"],
            }
            for row in rows
        ]

    # -------------------------------------------------- import ledger ----
    def find_import(
        self,
        student_id: str,
        source_kind: str,
        source_sha256: str,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM import_ledger WHERE student_id = ? "
                "AND source_kind = ? AND source_sha256 = ?",
                (student_id, source_kind, source_sha256),
            ).fetchone()
        if row is None:
            return None
        return {
            "import_id": row["import_id"],
            "student_id": row["student_id"],
            "source_kind": row["source_kind"],
            "source_path": row["source_path"],
            "source_sha256": row["source_sha256"],
            "report": _load_json(row["report_json"]),
            "imported_at": row["imported_at"],
        }

    def record_import(
        self,
        student_id: str,
        source_kind: str,
        source_path: str,
        source_sha256: str,
        report: Dict[str, Any],
        timestamp: Optional[str] = None,
    ) -> str:
        self._require_student(student_id)
        if not source_kind.strip() or not source_sha256.strip():
            raise ValueError("source_kind and source_sha256 are required")
        with self.atomic():
            existing = self.find_import(student_id, source_kind, source_sha256)
            if existing is not None:
                return existing["import_id"]
            import_id = uuid4().hex
            self.connection.execute(
                "INSERT INTO import_ledger("
                "import_id, student_id, source_kind, source_path, source_sha256, "
                "report_json, imported_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    import_id,
                    student_id,
                    source_kind.strip(),
                    str(source_path),
                    source_sha256.strip(),
                    _json(report),
                    normalize_timestamp(timestamp or utc_now()),
                ),
            )
        return import_id

    def list_imports(
        self,
        student_id: str,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        sql = (
            "SELECT * FROM import_ledger WHERE student_id = ? "
            "ORDER BY imported_at DESC, import_id DESC"
        )
        params: List[Any] = [student_id]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            {
                "import_id": row["import_id"],
                "student_id": row["student_id"],
                "source_kind": row["source_kind"],
                "source_path": row["source_path"],
                "source_sha256": row["source_sha256"],
                "report": _load_json(row["report_json"]),
                "imported_at": row["imported_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------ settings ----
    def set_setting(self, key: str, value: Any, timestamp: Optional[str] = None) -> None:
        if not key.strip():
            raise ValueError("setting key must not be empty")
        with self._lock:
            self.connection.execute(
                "INSERT INTO app_settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key.strip(), _json(value), normalize_timestamp(timestamp or utc_now())),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self.connection.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return _load_json(row["value"])
        except ValueError:
            return default

    def summary(self) -> Dict[str, Any]:
        result = {"database": str(self.db_path)}
        with self._lock:
            for table in ALL_TABLES:
                count = self.connection.execute(
                    "SELECT COUNT(*) FROM " + table
                ).fetchone()[0]
                result[table] = int(count)
        result["schema"] = self.validate_schema()
        return result

''',
    'ai_student/student/__init__.py': r'''
"""Student identity, state, and legacy compatibility models."""

from .models import (
    DATA_ORIGINS,
    StudentRecord,
    StudentStateRecord,
    normalize_data_origin,
)
from .state import (
    CognitiveState,
    KnowledgeState,
    LearningState,
    MemoryState,
    UnifiedStudentState,
)

__all__ = [
    "DATA_ORIGINS",
    "CognitiveState",
    "KnowledgeState",
    "LearningState",
    "MemoryState",
    "StudentRecord",
    "StudentStateRecord",
    "UnifiedStudentState",
    "normalize_data_origin",
]

''',
    'ai_student/student/knowledge.py': r'''
"""Knowledge-state projection and review scheduling helpers.

The projection is a cache derived from assessment evidence.  It is mutable,
while the underlying learning events, assessments and snapshots stay
append-only.  Keeping this explicit matters: a student's current mastery may
be replaced, but the evidence that produced it is never overwritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional


REVIEW_INTERVALS_DAYS = (1, 2, 4, 7, 15, 30, 60)


def parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def format_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def review_interval_days(mastery: float, streak: int = 0) -> int:
    """Deterministic spaced-repetition interval.

    This is a transparent scheduling heuristic, not a validated learning
    effect model.  The interval grows with the number of successful reviews
    and is shortened for weak knowledge states.
    """

    mastery = max(0.0, min(1.0, float(mastery)))
    index = max(0, min(len(REVIEW_INTERVALS_DAYS) - 1, int(streak)))
    interval = REVIEW_INTERVALS_DAYS[index]
    if mastery < 0.30:
        interval = min(interval, 1)
    elif mastery < 0.55:
        interval = min(interval, 2)
    elif mastery < 0.75:
        interval = min(interval, 7)
    return max(1, int(interval))


def next_review_at(timestamp: str, mastery: float, streak: int = 0) -> str:
    return format_utc(
        parse_utc(timestamp)
        + timedelta(days=review_interval_days(mastery, streak))
    )


@dataclass(frozen=True)
class KnowledgeStateRecord:
    student_id: str
    knowledge_id: str
    subject: str
    name: str
    chapter: str
    mastery: float
    confidence: float
    attempts: int
    correct_count: int
    error_count: int
    streak: int
    last_practiced_at: Optional[str]
    forgetting_rate: float
    next_review_at: Optional[str]
    data_origin: str
    updated_at: str
    understanding: float = 0.0
    application: float = 0.0
    transfer: float = 0.0
    forgetting_level: float = 0.0

    def __post_init__(self) -> None:
        if not self.student_id.strip() or not self.knowledge_id.strip():
            raise ValueError("student_id and knowledge_id are required")
        if not 0.0 <= float(self.mastery) <= 1.0:
            raise ValueError("mastery must be between 0 and 1")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if int(self.attempts) < 0 or int(self.correct_count) < 0:
            raise ValueError("attempt counts must not be negative")
        if int(self.correct_count) > int(self.attempts):
            raise ValueError("correct_count must not exceed attempts")
        if int(self.error_count) < 0:
            raise ValueError("error_count must not be negative")
        for name in ("understanding", "application", "transfer", "forgetting_level"):
            value = float(getattr(self, name))
            if not 0.0 <= value <= 1.0:
                raise ValueError(name + " must be between 0 and 1")
            object.__setattr__(self, name, value)

    @property
    def display_name(self) -> str:
        subject = (self.subject or "").strip()
        name = (self.name or self.knowledge_id).strip()
        return (subject + "·" + name) if subject and subject not in name else name

    @property
    def accuracy(self) -> float:
        if self.attempts <= 0:
            return 0.0
        return float(self.correct_count) / float(self.attempts)

    def is_due(self, at: str) -> bool:
        if not self.next_review_at:
            return False
        return parse_utc(self.next_review_at) <= parse_utc(at)

    def to_dict(self) -> dict:
        return {
            "student_id": self.student_id,
            "knowledge_id": self.knowledge_id,
            "subject": self.subject,
            "name": self.name,
            "chapter": self.chapter,
            "mastery": self.mastery,
            "confidence": self.confidence,
            "attempts": self.attempts,
            "correct_count": self.correct_count,
            "error_count": self.error_count,
            "streak": self.streak,
            "last_practiced_at": self.last_practiced_at,
            "forgetting_rate": self.forgetting_rate,
            "next_review_at": self.next_review_at,
            "data_origin": self.data_origin,
            "updated_at": self.updated_at,
            "understanding": self.understanding,
            "application": self.application,
            "transfer": self.transfer,
            "forgetting_level": self.forgetting_level,
        }

''',
    'ai_student/student/models.py': r'''
"""Validated student-facing data objects for the V6 data foundation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


DATA_ORIGINS = ("real", "simulated", "inferred", "self_reported")
STUDENT_STATUSES = ("active", "paused", "archived")
SCHEMA_VERSION = "typlore.v6/1"


def normalize_data_origin(value: Optional[str], default: Optional[str] = None) -> str:
    origin = (value or default or "").strip()
    if origin not in DATA_ORIGINS:
        allowed = ", ".join(DATA_ORIGINS)
        raise ValueError("data_origin must be one of: " + allowed)
    return origin


def ensure_json_object(value: Any, field_name: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(field_name + " must be a JSON object")
    return value


@dataclass(frozen=True)
class StudentRecord:
    student_id: str
    display_name: str
    created_at: str
    updated_at: str
    status: str = "active"
    metadata: Dict[str, Any] = field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not self.student_id.strip():
            raise ValueError("student_id must not be empty")
        if not self.display_name.strip():
            raise ValueError("display_name must not be empty")
        if not self.created_at.strip() or not self.updated_at.strip():
            raise ValueError("student timestamps must not be empty")
        if self.status not in STUDENT_STATUSES:
            raise ValueError(
                "status must be one of: " + ", ".join(STUDENT_STATUSES)
            )
        ensure_json_object(self.metadata, "metadata")
        if not self.schema_version.strip():
            raise ValueError("schema_version must not be empty")


@dataclass(frozen=True)
class StudentStateRecord:
    student_id: str
    state_version: int
    day_index: Optional[int]
    state: Dict[str, Any]
    data_origin: str
    source_schema_version: str
    updated_at: str
    last_transition_id: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.student_id.strip():
            raise ValueError("student_id must not be empty")
        if int(self.state_version) < 1:
            raise ValueError("state_version must be at least 1")
        if self.day_index is not None and int(self.day_index) < 0:
            raise ValueError("day_index must not be negative")
        ensure_json_object(self.state, "state")
        object.__setattr__(self, "data_origin", normalize_data_origin(self.data_origin))
        if not self.source_schema_version.strip():
            raise ValueError("source_schema_version must not be empty")
        if not self.updated_at.strip():
            raise ValueError("updated_at must not be empty")

''',
    'ai_student/student/state.py': r'''
"""Unified Typlore student state for V6.1.

The V5 compatibility engine keeps its own in-memory ``StudentState``.  This
module defines one JSON-compatible contract for the V6 ledger so every new
learning pathway can write the same shape.  The existing V5 object is not
replaced; it is observed through the legacy bridge and snapshots.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from ai_student.student.models import normalize_data_origin


STATE_SCHEMA_VERSION = "typlore.student_state/1"
UNKNOWN_ALGORITHM = "typlore.unknown/1"


def _number(value: Any, default: float, low: float = 0.0, high: float = 1.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    return max(low, min(high, parsed))


def _text(value: Any, default: str = "") -> str:
    return str(value or default)


@dataclass
class KnowledgeState:
    """One knowledge point as part of the unified student state."""

    concept_id: str = ""
    name: str = ""
    subject: str = ""
    mastery: float = 0.0
    understanding: float = 0.0
    application: float = 0.0
    transfer: float = 0.0
    forgetting_level: float = 0.0
    confidence: float = 0.5
    source: str = "inferred"
    timestamp: str = ""
    algorithm_version: str = UNKNOWN_ALGORITHM

    def validate(self) -> "KnowledgeState":
        self.mastery = _number(self.mastery, 0.0)
        self.understanding = _number(self.understanding, 0.0)
        self.application = _number(self.application, 0.0)
        self.transfer = _number(self.transfer, 0.0)
        self.forgetting_level = _number(self.forgetting_level, 0.0)
        self.confidence = _number(self.confidence, 0.5)
        self.source = normalize_data_origin(self.source or "inferred")
        self.concept_id = _text(self.concept_id).strip()
        return self

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return asdict(self)

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "KnowledgeState":
        if not isinstance(value, dict):
            raise ValueError("KnowledgeState must be a JSON object")
        return cls(
            concept_id=_text(value.get("concept_id") or value.get("knowledge_id")),
            name=_text(value.get("name")),
            subject=_text(value.get("subject")),
            mastery=value.get("mastery", 0.0),
            understanding=value.get("understanding", 0.0),
            application=value.get("application", 0.0),
            transfer=value.get("transfer", 0.0),
            forgetting_level=value.get("forgetting_level", 0.0),
            confidence=value.get("confidence", 0.5),
            source=value.get("source") or value.get("data_origin") or "inferred",
            timestamp=_text(value.get("timestamp") or value.get("updated_at")),
            algorithm_version=_text(
                value.get("algorithm_version"), UNKNOWN_ALGORITHM
            ),
        ).validate()


@dataclass
class CognitiveState:
    attention: float = 0.8
    fatigue: float = 0.2
    motivation: float = 0.6
    confusion: float = 0.3
    source: str = "inferred"
    timestamp: str = ""
    algorithm_version: str = UNKNOWN_ALGORITHM

    def validate(self) -> "CognitiveState":
        self.attention = _number(self.attention, 0.8)
        self.fatigue = _number(self.fatigue, 0.2)
        self.motivation = _number(self.motivation, 0.6)
        self.confusion = _number(self.confusion, 0.3)
        self.source = normalize_data_origin(self.source or "inferred")
        return self

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return asdict(self)

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "CognitiveState":
        value = value if isinstance(value, dict) else {}
        return cls(
            attention=value.get("attention", 0.8),
            fatigue=value.get("fatigue", 0.2),
            motivation=value.get("motivation", 0.6),
            confusion=value.get("confusion", 0.3),
            source=value.get("source") or value.get("data_origin") or "inferred",
            timestamp=_text(value.get("timestamp")),
            algorithm_version=_text(value.get("algorithm_version"), UNKNOWN_ALGORITHM),
        ).validate()


@dataclass
class LearningState:
    current_subject: str = ""
    current_topic: str = ""
    current_activity: str = ""
    current_learning_stage: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "LearningState":
        value = value if isinstance(value, dict) else {}
        return cls(
            current_subject=_text(value.get("current_subject")),
            current_topic=_text(value.get("current_topic")),
            current_activity=_text(value.get("current_activity")),
            current_learning_stage=_text(value.get("current_learning_stage")),
        )


@dataclass
class MemoryState:
    recent_learning_events: List[Dict[str, Any]] = field(default_factory=list)
    important_experiences: List[Dict[str, Any]] = field(default_factory=list)
    known_blockers: List[Dict[str, Any]] = field(default_factory=list)
    learning_strategy_history: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "recent_learning_events": list(self.recent_learning_events),
            "important_experiences": list(self.important_experiences),
            "known_blockers": list(self.known_blockers),
            "learning_strategy_history": list(self.learning_strategy_history),
        }

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "MemoryState":
        value = value if isinstance(value, dict) else {}

        def items(key: str) -> List[Dict[str, Any]]:
            raw = value.get(key) or []
            return list(raw) if isinstance(raw, list) else []

        return cls(
            recent_learning_events=items("recent_learning_events"),
            important_experiences=items("important_experiences"),
            known_blockers=items("known_blockers"),
            learning_strategy_history=items("learning_strategy_history"),
        )


@dataclass
class UnifiedStudentState:
    student_id: str
    age: float = 6.0
    current_goal: str = ""
    knowledge_state: Dict[str, KnowledgeState] = field(default_factory=dict)
    cognitive_state: CognitiveState = field(default_factory=CognitiveState)
    learning_state: LearningState = field(default_factory=LearningState)
    memory_state: MemoryState = field(default_factory=MemoryState)
    updated_at: str = ""
    data_origin: str = "inferred"
    schema_version: str = STATE_SCHEMA_VERSION

    def validate(self) -> "UnifiedStudentState":
        if not self.student_id.strip():
            raise ValueError("student_id is required")
        self.cognitive_state.validate()
        for key, item in list(self.knowledge_state.items()):
            item.concept_id = item.concept_id or key
            item.validate()
        self.data_origin = normalize_data_origin(self.data_origin or "inferred")
        return self

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return {
            "student_id": self.student_id,
            "age": float(self.age),
            "current_goal": _text(self.current_goal),
            "knowledge_state": {
                key: item.to_dict() for key, item in sorted(self.knowledge_state.items())
            },
            "cognitive_state": self.cognitive_state.to_dict(),
            "learning_state": self.learning_state.to_dict(),
            "memory_state": self.memory_state.to_dict(),
            "updated_at": self.updated_at,
            "data_origin": self.data_origin,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "UnifiedStudentState":
        if not isinstance(value, dict):
            raise ValueError("UnifiedStudentState must be a JSON object")
        knowledge_raw = value.get("knowledge_state") or {}
        knowledge = {
            str(key): KnowledgeState.from_dict(item)
            for key, item in knowledge_raw.items()
            if isinstance(item, dict)
        }
        return cls(
            student_id=_text(value.get("student_id")),
            age=_number(value.get("age"), 6.0, 0.0, 120.0),
            current_goal=_text(value.get("current_goal")),
            knowledge_state=knowledge,
            cognitive_state=CognitiveState.from_dict(value.get("cognitive_state")),
            learning_state=LearningState.from_dict(value.get("learning_state")),
            memory_state=MemoryState.from_dict(value.get("memory_state")),
            updated_at=_text(value.get("updated_at")),
            data_origin=value.get("data_origin") or "inferred",
            schema_version=_text(value.get("schema_version"), STATE_SCHEMA_VERSION),
        ).validate()


def knowledge_state_from_record(record: Any) -> KnowledgeState:
    """Adapt a persisted ``KnowledgeStateRecord`` to the unified contract."""

    return KnowledgeState(
        concept_id=record.knowledge_id,
        name=record.name,
        subject=record.subject,
        mastery=record.mastery,
        understanding=getattr(record, "understanding", 0.0),
        application=getattr(record, "application", 0.0),
        transfer=getattr(record, "transfer", 0.0),
        forgetting_level=getattr(record, "forgetting_level", record.forgetting_rate),
        confidence=record.confidence,
        source=record.data_origin,
        timestamp=record.updated_at,
        algorithm_version=UNKNOWN_ALGORITHM,
    ).validate()

''',
    'ai_student/student/v5_adapter.py': r'''
"""Loss-aware adapter for V5 state JSON."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from ai_student.student.models import SCHEMA_VERSION, normalize_data_origin
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import LearningEvent, utc_now


KNOWN_FIELDS = {
    "version": "legacy_version",
    "saved": "legacy_saved_at",
    "name": "display_name",
    "subject": "subject",
    "mentor": "mentor",
    "day": "day_index",
    "dims": "cognitive_dimensions",
    "attention": "attention",
    "fatigue": "fatigue",
    "retention": "retention",
    "anxiety": "anxiety",
    "nine": "nine_skill_state",
    "knowledge": "knowledge_mastery",
    "exposures": "knowledge_exposures",
    "rl_weights": "action_weights",
    "total_tokens": "total_tokens",
    "episodes": "legacy_episodes",
    "errors": "legacy_errors",
    "trajectory": "legacy_trajectory",
    "meta": "legacy_meta",
    "data_origin": "data_origin",
    "schema_version": "source_schema_version",
}


@dataclass(frozen=True)
class AdaptedV5State:
    raw_state: Dict[str, Any]
    normalized_state: Dict[str, Any]
    unknown_fields: Dict[str, Any]
    field_status: Dict[str, str]
    warnings: List[str]
    data_origin: str
    source_path: Optional[str]
    source_sha256: str
    legacy_saved_at: Optional[str]

    def to_snapshot_state(self) -> Dict[str, Any]:
        """A complete snapshot payload: raw history is never discarded."""
        return {
            "adapter": "V5StateAdapter/1",
            "normalized_state": self.normalized_state,
            "legacy": {
                "raw_state": self.raw_state,
                "unknown_fields": self.unknown_fields,
                "field_status": self.field_status,
                "warnings": self.warnings,
                "source_path": self.source_path,
                "source_sha256": self.source_sha256,
                "saved_at": self.legacy_saved_at,
            },
            "data_origin": self.data_origin,
            "schema_version": SCHEMA_VERSION,
        }


@dataclass(frozen=True)
class V5ImportReport:
    student_id: str
    snapshot_id: str
    import_event_id: str
    preserved_fields: int
    unknown_fields: List[str]
    warnings: List[str]
    data_origin: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "student_id": self.student_id,
            "snapshot_id": self.snapshot_id,
            "import_event_id": self.import_event_id,
            "preserved_fields": self.preserved_fields,
            "unknown_fields": list(self.unknown_fields),
            "warnings": list(self.warnings),
            "data_origin": self.data_origin,
        }


class V5StateAdapter:
    """Read V5 `state.json` without changing or truncating its contents."""

    def __init__(self, default_data_origin: str = "simulated") -> None:
        self.default_data_origin = normalize_data_origin(default_data_origin)

    def read(self, path: Path) -> AdaptedV5State:
        source_path = Path(path).expanduser().resolve()
        raw_bytes = source_path.read_bytes()
        try:
            raw = json.loads(raw_bytes.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("V5 state is not valid UTF-8 JSON: " + str(source_path)) from exc
        adapted = self.adapt(raw, source_path=source_path)
        return AdaptedV5State(
            raw_state=adapted.raw_state,
            normalized_state=adapted.normalized_state,
            unknown_fields=adapted.unknown_fields,
            field_status=adapted.field_status,
            warnings=adapted.warnings,
            data_origin=adapted.data_origin,
            source_path=str(source_path),
            source_sha256=hashlib.sha256(raw_bytes).hexdigest(),
            legacy_saved_at=adapted.legacy_saved_at,
        )

    def adapt(
        self,
        raw_state: Mapping[str, Any],
        source_path: Optional[Path] = None,
    ) -> AdaptedV5State:
        if not isinstance(raw_state, Mapping):
            raise ValueError("V5 state root must be a JSON object")
        raw = dict(raw_state)
        normalized: Dict[str, Any] = {}
        unknown: Dict[str, Any] = {}
        field_status: Dict[str, str] = {}
        warnings: List[str] = []

        for key, value in raw.items():
            target = KNOWN_FIELDS.get(key)
            if target:
                if key != "data_origin":
                    normalized[target] = value
                field_status[key] = "mapped:" + target
            else:
                unknown[key] = value
                field_status[key] = "unknown"
                warnings.append("unknown field preserved under legacy.unknown_fields: " + key)

        explicit_origin = raw.get("data_origin")
        if not explicit_origin and isinstance(raw.get("meta"), dict):
            explicit_origin = raw["meta"].get("data_origin")
        if explicit_origin:
            try:
                origin = normalize_data_origin(str(explicit_origin))
            except ValueError:
                origin = self.default_data_origin
                warnings.append(
                    "invalid legacy data_origin preserved; import uses conservative default"
                )
        else:
            origin = self.default_data_origin
            warnings.append(
                "V5 state has no data_origin; conservatively imported as "
                + origin
            )

        normalized["data_origin"] = origin
        normalized["source_schema_version"] = str(
            raw.get("schema_version") or raw.get("version") or "unknown"
        )
        normalized["schema_version"] = SCHEMA_VERSION
        normalized["legacy_unknown_fields"] = unknown
        normalized["legacy_raw_state"] = raw

        saved_at = raw.get("saved")
        saved_at_text = str(saved_at) if saved_at is not None else None
        if saved_at_text:
            warnings.append(
                "legacy saved timestamp is preserved verbatim; V5 did not declare a timezone"
            )

        raw_source = str(Path(source_path).resolve()) if source_path else ""
        sha = hashlib.sha256(raw_bytes_digest(raw)).hexdigest()
        return AdaptedV5State(
            raw_state=raw,
            normalized_state=normalized,
            unknown_fields=unknown,
            field_status=field_status,
            warnings=warnings,
            data_origin=origin,
            source_path=raw_source or None,
            source_sha256=sha,
            legacy_saved_at=saved_at_text,
        )

    def import_into(
        self,
        store: TyploreStore,
        adapted: AdaptedV5State,
        student_id: str,
        display_name: Optional[str] = None,
    ) -> V5ImportReport:
        if store.get_student(student_id) is None:
            store.create_student(
                student_id=student_id,
                display_name=display_name
                or str(adapted.raw_state.get("name") or "V5 legacy student"),
                metadata={
                    "adapter": "V5StateAdapter/1",
                    "source_path": adapted.source_path,
                    "source_sha256": adapted.source_sha256,
                },
            )

        day_index = adapted.raw_state.get("day", 0)
        try:
            day_index = max(0, int(day_index))
        except (TypeError, ValueError):
            day_index = 0

        import_event = LearningEvent(
            student_id=student_id,
            timestamp=utc_now(),
            day_index=day_index,
            session_id="v5-legacy-import",
            event_type="legacy_state_imported",
            subject=str(adapted.raw_state.get("subject") or "unknown"),
            knowledge_id="",
            action="import_state",
            input={
                "source_path": adapted.source_path,
                "source_sha256": adapted.source_sha256,
            },
            observation={
                "field_status": adapted.field_status,
                "unknown_fields": adapted.unknown_fields,
                "warnings": adapted.warnings,
                "legacy_saved_at": adapted.legacy_saved_at,
            },
            evidence_source="v5.state_json",
            data_origin=adapted.data_origin,
        )
        store.write_learning_event(import_event)
        snapshot = store.write_state_snapshot(
            student_id=student_id,
            state=adapted.to_snapshot_state(),
            day_index=day_index,
            data_origin=adapted.data_origin,
            source="v5_state_adapter",
            source_schema_version=str(
                adapted.raw_state.get("schema_version")
                or adapted.raw_state.get("version")
                or "unknown"
            ),
            make_current=True,
        )
        return V5ImportReport(
            student_id=student_id,
            snapshot_id=snapshot.snapshot_id,
            import_event_id=import_event.event_id,
            preserved_fields=len(adapted.raw_state),
            unknown_fields=sorted(adapted.unknown_fields),
            warnings=adapted.warnings,
            data_origin=adapted.data_origin,
        )


def raw_bytes_digest(value: Mapping[str, Any]) -> bytes:
    """Canonical bytes used only when the adapter receives an in-memory object."""
    return json.dumps(
        dict(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

''',
    'ai_student/trajectory/__init__.py': r'''
"""Append-oriented learning trajectory contracts."""

from .events import LearningEvent, StateSnapshot, StateTransition

__all__ = ["LearningEvent", "StateSnapshot", "StateTransition"]

''',
    'ai_student/trajectory/assessments.py': r'''
"""Assessment evidence contracts for Typlore V6.

An assessment is the observed result of one practice event.  It is kept
separate from the learning event itself so that retrospective evidence,
manual records and imported legacy episodes can share one queryable shape
without changing the immutable event ledger.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional
from uuid import uuid4

from ai_student.student.models import ensure_json_object, normalize_data_origin
from ai_student.trajectory.events import normalize_timestamp


ASSESSMENT_SCHEMA_VERSION = "typlore.assessment/1"
ASSESSMENT_OUTCOMES = (
    "correct",
    "incorrect",
    "partial",
    "retry_correct",
    "unanswered",
    "rest",
    "unknown",
)


@dataclass(frozen=True)
class AssessmentRecord:
    student_id: str
    timestamp: str
    outcome: str
    evidence: Any
    data_origin: str
    knowledge_id: Optional[str] = None
    event_id: Optional[str] = None
    score: Optional[float] = None
    max_score: Optional[float] = None
    model_version: Optional[str] = None
    assessment_id: str = field(default_factory=lambda: uuid4().hex)
    schema_version: str = ASSESSMENT_SCHEMA_VERSION
    correctness: Optional[bool] = None
    understanding: Optional[float] = None
    application: Optional[float] = None
    transfer: Optional[float] = None
    difficulty: Optional[float] = None
    hints_used: int = 0
    attempts: int = 1

    def __post_init__(self) -> None:
        for name in ("student_id", "outcome", "assessment_id", "schema_version"):
            if not str(getattr(self, name) or "").strip():
                raise ValueError(name + " must not be empty")
        if self.outcome not in ASSESSMENT_OUTCOMES:
            raise ValueError(
                "outcome must be one of: " + ", ".join(ASSESSMENT_OUTCOMES)
            )
        ensure_json_object(self.evidence, "evidence")
        object.__setattr__(self, "data_origin", normalize_data_origin(self.data_origin))
        object.__setattr__(self, "timestamp", normalize_timestamp(self.timestamp))
        if self.max_score is not None and float(self.max_score) <= 0:
            raise ValueError("max_score must be positive")
        if self.score is not None:
            score = float(self.score)
            if score < 0:
                raise ValueError("score must not be negative")
            if self.max_score is not None and score > float(self.max_score) + 1e-9:
                raise ValueError("score must not exceed max_score")
            object.__setattr__(self, "score", score)
        if self.max_score is not None:
            object.__setattr__(self, "max_score", float(self.max_score))
        for name in ("understanding", "application", "transfer", "difficulty"):
            value = getattr(self, name)
            if value is not None:
                parsed = float(value)
                if not 0.0 <= parsed <= 1.0:
                    raise ValueError(name + " must be between 0 and 1")
                object.__setattr__(self, name, parsed)
        if int(self.hints_used) < 0 or int(self.attempts) < 1:
            raise ValueError("hints_used must be non-negative and attempts >= 1")
        object.__setattr__(self, "hints_used", int(self.hints_used))
        object.__setattr__(self, "attempts", int(self.attempts))

    def normalized_score(self) -> Optional[float]:
        if self.score is None:
            return {
                "correct": 1.0,
                "retry_correct": 0.5,
                "partial": 0.5,
                "incorrect": 0.0,
            }.get(self.outcome)
        if self.max_score:
            return max(0.0, min(1.0, float(self.score) / float(self.max_score)))
        return max(0.0, min(1.0, float(self.score)))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "assessment_id": self.assessment_id,
            "student_id": self.student_id,
            "knowledge_id": self.knowledge_id,
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "score": self.score,
            "max_score": self.max_score,
            "outcome": self.outcome,
            "evidence": self.evidence,
            "data_origin": self.data_origin,
            "model_version": self.model_version,
            "schema_version": self.schema_version,
            "correctness": self.correctness,
            "understanding": self.understanding,
            "application": self.application,
            "transfer": self.transfer,
            "difficulty": self.difficulty,
            "hints_used": self.hints_used,
            "attempts": self.attempts,
        }

''',
    'ai_student/trajectory/events.py': r'''
"""Versioned learning-event and state-transition contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

from ai_student.student.models import (
    SCHEMA_VERSION,
    ensure_json_object,
    normalize_data_origin,
)


LEARNING_EVENT_SCHEMA_VERSION = "typlore.learning_event/1"
STATE_TRANSITION_SCHEMA_VERSION = "typlore.state_transition/1"


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def normalize_timestamp(value: str) -> str:
    """Return a sortable UTC ISO-8601 timestamp.

    Timezone information is mandatory. Keeping all timestamps in UTC prevents
    two records with different offsets from being compared as plain strings.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO-8601 string")
    text = value.strip()
    parsed_text = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(parsed_text)
    except ValueError as exc:
        raise ValueError("timestamp is not valid ISO-8601: " + text) from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return (
        parsed.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _required_text(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(field_name + " must not be empty")
    return text


@dataclass(frozen=True)
class LearningEvent:
    student_id: str
    day_index: int
    session_id: str
    event_type: str
    subject: str
    knowledge_id: str
    action: str
    input: Any
    observation: Any
    evidence_source: str
    data_origin: str
    timestamp: str = field(default_factory=utc_now)
    event_id: str = field(default_factory=lambda: uuid4().hex)
    schema_version: str = LEARNING_EVENT_SCHEMA_VERSION
    recorded_at: str = field(default_factory=utc_now)
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    duration_seconds: Optional[float] = None
    data_source: str = "manual"

    def __post_init__(self) -> None:
        for field_name in (
            "student_id",
            "event_id",
            "session_id",
            "event_type",
            "evidence_source",
            "schema_version",
        ):
            _required_text(getattr(self, field_name), field_name)
        if int(self.day_index) < 0:
            raise ValueError("day_index must not be negative")
        origin = normalize_data_origin(self.data_origin)
        timestamp = normalize_timestamp(self.timestamp)
        recorded_at = normalize_timestamp(self.recorded_at)
        object.__setattr__(self, "data_origin", origin)
        object.__setattr__(self, "timestamp", timestamp)
        object.__setattr__(self, "recorded_at", recorded_at)
        _required_text(self.subject, "subject")
        _required_text(self.action, "action")
        if self.start_time is not None:
            object.__setattr__(self, "start_time", normalize_timestamp(self.start_time))
        if self.end_time is not None:
            object.__setattr__(self, "end_time", normalize_timestamp(self.end_time))
        if self.duration_seconds is not None:
            if float(self.duration_seconds) < 0:
                raise ValueError("duration_seconds must not be negative")
            object.__setattr__(self, "duration_seconds", float(self.duration_seconds))
        object.__setattr__(self, "data_source", str(self.data_source or "manual").strip())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "student_id": self.student_id,
            "timestamp": self.timestamp,
            "day_index": self.day_index,
            "session_id": self.session_id,
            "event_type": self.event_type,
            "subject": self.subject,
            "knowledge_id": self.knowledge_id,
            "action": self.action,
            "input": self.input,
            "observation": self.observation,
            "evidence_source": self.evidence_source,
            "data_origin": self.data_origin,
            "schema_version": self.schema_version,
            "recorded_at": self.recorded_at,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_seconds": self.duration_seconds,
            "data_source": self.data_source,
        }


@dataclass(frozen=True)
class StateTransition:
    student_id: str
    trigger_event_id: str
    before_state: Dict[str, Any]
    after_state: Dict[str, Any]
    evidence: Any
    update_method: str
    model_version: str
    confidence: float
    timestamp: str = field(default_factory=utc_now)
    transition_id: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self) -> None:
        for field_name in (
            "student_id",
            "trigger_event_id",
            "transition_id",
            "update_method",
            "model_version",
        ):
            _required_text(getattr(self, field_name), field_name)
        ensure_json_object(self.before_state, "before_state")
        ensure_json_object(self.after_state, "after_state")
        confidence = float(self.confidence)
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        object.__setattr__(self, "confidence", confidence)
        object.__setattr__(self, "timestamp", normalize_timestamp(self.timestamp))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "student_id": self.student_id,
            "trigger_event_id": self.trigger_event_id,
            "before_state": self.before_state,
            "after_state": self.after_state,
            "evidence": self.evidence,
            "update_method": self.update_method,
            "model_version": self.model_version,
            "confidence": self.confidence,
            "timestamp": self.timestamp,
            "schema_version": STATE_TRANSITION_SCHEMA_VERSION,
        }


@dataclass(frozen=True)
class StateSnapshot:
    snapshot_id: str
    student_id: str
    timestamp: str
    day_index: int
    state: Dict[str, Any]
    source: str
    data_origin: str
    transition_id: Optional[str] = None
    created_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        for field_name in (
            "snapshot_id",
            "student_id",
            "source",
            "created_at",
        ):
            _required_text(getattr(self, field_name), field_name)
        if int(self.day_index) < 0:
            raise ValueError("day_index must not be negative")
        ensure_json_object(self.state, "state")
        object.__setattr__(self, "data_origin", normalize_data_origin(self.data_origin))
        object.__setattr__(self, "timestamp", normalize_timestamp(self.timestamp))
        object.__setattr__(self, "created_at", normalize_timestamp(self.created_at))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "student_id": self.student_id,
            "timestamp": self.timestamp,
            "day_index": self.day_index,
            "state": self.state,
            "source": self.source,
            "data_origin": self.data_origin,
            "transition_id": self.transition_id,
            "created_at": self.created_at,
            "schema_version": SCHEMA_VERSION,
        }

''',
    'ai_student/ui/__init__.py': r'''
"""Tkinter UI for Typlore V6.

UI modules are imported only by GUI entry points; the analytics, storage and
mentor layers remain importable without a display.
"""

__all__ = []

''',
    'ai_student/ui/v6_app.py': r'''
"""V6 desktop shell: V5 GUI plus the new Typlore intelligence workbench."""

from __future__ import annotations

import json
import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Dict, Optional

import ai_student_legacy as legacy
from ai_student.importers.legacy_vault import V5VaultImporter
from ai_student.integration.legacy_bridge import LegacyV6Bridge
from ai_student.storage.database import TyploreStore
from ai_student.ui.workbench import V6Workbench


class TyploreV6App(legacy.App):
    """Extend the mature V5 window without changing its learning engine.

    The V6 bridge is additive: database failures only produce an in-app
    warning and never block the V5 desktop interface.
    """

    def __init__(self, root: tk.Misc) -> None:
        super().__init__(root)
        self._v6_store: Optional[TyploreStore] = None
        self._v6_bridge: Optional[LegacyV6Bridge] = None
        self._v6_workbench: Optional[V6Workbench] = None
        self._v6_ready = False
        self._v6_initial_sync_job = None
        self._v6_periodic_job = None
        self._v6_last_sync: Dict[str, Any] = {}
        self._v6_last_error: Optional[str] = None
        self._v6_import_report: Optional[Dict[str, Any]] = None
        self._v6_original_save = None
        self._v6_init_thread: Optional[threading.Thread] = None
        try:
            self._v6_store = TyploreStore()
            self._v6_bridge = LegacyV6Bridge(
                self._v6_store,
                student_id="student-local",
                display_name=self.engine.student_name,
            )
            self._v6_hook_vault()
            self._v6_install_ui()
            self._v6_initial_sync_job = self.root.after(2600, self._v6_start_initial_sync)
            self._v6_periodic_job = self.root.after(4500, self._v6_periodic_tick)
            if "--v6-smoke" in sys.argv:
                self._v6_smoke_attempts = 0
                try:
                    self.root.withdraw()
                except Exception:
                    pass
                self.root.after(6500, self._v6_smoke_run)
        except Exception as exc:  # keep V5 usable even if V6 storage fails
            self._v6_last_error = "V6 init failed: " + str(exc)
            self._v6_store = None
            self._v6_bridge = None
            try:
                self.think(
                    "TIP",
                    "⚠ V6 智能层初始化失败，但 V5 原有功能仍可正常使用："
                    + str(exc)[:160],
                )
            except Exception:
                pass

    # -------------------------------------------------------------- setup --
    def _v6_install_ui(self) -> None:
        menu = tk.Menu(self.menu, tearoff=0, font=(legacy.FONT, 9))
        menu.add_command(label="🧠 V6 智能驾驶舱", command=self.open_v6_workbench)
        menu.add_command(label="🔄 立即同步 V5 并生成快照", command=self.v6_sync_now)
        menu.add_command(label="📥 导入 V5 数据仓库到 V6…", command=self.import_v5_vault)
        menu.add_command(label="📄 生成 V6 离线诊断报告", command=self.v6_offline_report)
        menu.add_separator()
        menu.add_command(label="ℹ V6 数据底座状态", command=self.show_v6_status)
        self.menu.add_cascade(label="V6 智能", menu=menu)
        self.v6_menu = menu
        # Also surface the same entry in the existing 「数据」 menu, which is
        # where V5 users already look for trajectory/import tools.
        try:
            for index in range(self.menu.index("end") + 1):
                if self.menu.entrycget(index, "label") == "数据":
                    data_menu = self.menu.nametowidget(
                        self.menu.entrycget(index, "menu")
                    )
                    data_menu.add_separator()
                    data_menu.add_command(
                        label="🧠 V6 智能驾驶舱…", command=self.open_v6_workbench
                    )
                    break
        except Exception:
            pass
        try:
            self.root.bind(
                "<Control-Key-6>",
                lambda _event: (self.open_v6_workbench(), "break")[1],
            )
        except Exception:
            pass

    def _v6_hook_vault(self) -> None:
        self._v6_original_save = self.vault.save_learning_trajectory

        def save_and_sync(engine):
            result = self._v6_original_save(engine)
            if self._v6_ready and not self._closing and self._v6_bridge is not None:
                try:
                    self._v6_bridge.sync_engine(engine)
                except Exception as exc:
                    self._v6_note_error(exc)
            return result

        self.vault.save_learning_trajectory = save_and_sync

    # ---------------------------------------------------------- initial sync --
    def _v6_start_initial_sync(self) -> None:
        if self._closing or self._v6_store is None or self._v6_bridge is None:
            return
        self._v6_initial_sync_job = None

        def work() -> None:
            report = None
            error = None
            try:
                report = V5VaultImporter(self._v6_store).import_vault(
                    Path(self.vault.root),
                    student_id=self._v6_bridge.student_id,
                    display_name=self.engine.student_name,
                )
            except ValueError as exc:
                if "未找到" not in str(exc):
                    error = str(exc)
            except Exception as exc:
                error = str(exc)
            self.push_ui(lambda: self._v6_finish_initial_sync(report, error))

        self._v6_init_thread = threading.Thread(target=work, daemon=True)
        self._v6_init_thread.start()

    def _v6_finish_initial_sync(
        self, report: Optional[Dict[str, Any]], error: Optional[str]
    ) -> None:
        if self._closing or self._v6_store is None or self._v6_bridge is None:
            return
        self._v6_import_report = report
        if error:
            self._v6_note_error(error)
        try:
            self._v6_bridge.initialize(
                vault_root=None,
                import_vault=False,
                display_name=self.engine.student_name,
            )
            self._v6_ready = True
            stats = self._v6_bridge.sync_engine(self.engine, take_snapshot=True)
            self._v6_last_sync = stats
            if report and report.get("episodes", {}).get("imported_events"):
                self.think(
                    "SYS",
                    "🧠 Typlore V6 已连接：导入 V5 事件 %d 条、评估 %d 条、知识点 %d 个；"
                    "来源全部标记为 simulated"
                    % (
                        report["episodes"].get("imported_events", 0),
                        report["episodes"].get("imported_assessments", 0),
                        report.get("knowledge_states", 0),
                    ),
                )
            else:
                self.think(
                    "SYS",
                    "🧠 Typlore V6 已连接：影子同步完成（新增事件 %d 条）。"
                    % stats.get("new_events", 0),
                )
            if self._v6_workbench is not None:
                try:
                    self._v6_workbench.refresh()
                except Exception:
                    pass
        except Exception as exc:
            self._v6_note_error(exc)

    def _v6_periodic_tick(self) -> None:
        try:
            if (
                not self._closing
                and self._v6_ready
                and self._v6_bridge is not None
            ):
                stats = self._v6_bridge.sync_engine(self.engine)
                if stats.get("new_events") or stats.get("updated_skills"):
                    self._v6_last_sync = stats
        except Exception as exc:
            self._v6_note_error(exc)
        finally:
            if not self._closing:
                try:
                    self._v6_periodic_job = self.root.after(
                        4500, self._v6_periodic_tick
                    )
                except Exception:
                    self._v6_periodic_job = None

    def _v6_note_error(self, error: Any) -> None:
        text = str(error)
        self._v6_last_error = text
        if getattr(self, "_v6_last_notified", None) == text:
            return
        self._v6_last_notified = text
        try:
            self.think("TIP", "⚠ V6 同步提示：" + text[:160])
        except Exception:
            pass

    # ------------------------------------------------------------- actions --
    def _v6_require(self) -> bool:
        if self._v6_store is None or self._v6_bridge is None:
            messagebox.showinfo(
                "V6 不可用",
                "V6 数据底座初始化失败，请查看主界面的提示。\n"
                + (self._v6_last_error or ""),
                parent=self.root,
            )
            return False
        return True

    def open_v6_workbench(self) -> None:
        if not self._v6_require():
            return
        try:
            if self._v6_workbench is not None and self._v6_workbench.winfo_exists():
                self._v6_workbench.deiconify()
                self._v6_workbench.lift()
                self._v6_workbench.refresh()
                return
            self._v6_workbench = V6Workbench(self)
        except Exception as exc:
            messagebox.showerror("V6 驾驶舱打开失败", str(exc), parent=self.root)

    def v6_sync_now(self) -> None:
        if not self._v6_require():
            return
        try:
            if not self._v6_ready:
                self._v6_bridge.initialize(
                    vault_root=None,
                    import_vault=False,
                    display_name=self.engine.student_name,
                )
                self._v6_ready = True
            stats = self._v6_bridge.sync_engine(self.engine, take_snapshot=True)
            self._v6_last_sync = stats
            if self._v6_workbench is not None:
                self._v6_workbench.refresh()
            self.toast(
                "🧠 V6 已同步",
                "新增事件 %d，评估 %d，技能更新 %d。"
                % (
                    stats.get("new_events", 0),
                    stats.get("new_assessments", 0),
                    stats.get("updated_skills", 0),
                ),
                legacy.OK,
                4,
            )
        except Exception as exc:
            self._v6_note_error(exc)
            messagebox.showerror("V6 同步失败", str(exc), parent=self.root)

    def v6_offline_report(self) -> None:
        self.open_v6_workbench()
        if (
            self._v6_workbench is not None
            and self._v6_workbench.winfo_exists()
            and self._v6_ready
        ):
            self._v6_workbench.run_offline()

    def import_v5_vault(self) -> None:
        if not self._v6_require():
            return
        path = filedialog.askdirectory(
            title="选择 V5 数据仓库（包含 数据集 文件夹）",
            initialdir=str(self.vault.root),
            parent=self.root,
        )
        if not path:
            return
        self.toast("📥 V6 正在导入", str(path), legacy.WARN, 4)

        def work() -> None:
            report = None
            error = None
            try:
                report = V5VaultImporter(self._v6_store).import_vault(
                    Path(path),
                    student_id="student-local",
                    display_name=self.engine.student_name,
                )
            except Exception as exc:
                error = str(exc)
            self.push_ui(lambda: self._v6_import_done(report, error, path))

        threading.Thread(target=work, daemon=True).start()

    def _v6_import_done(
        self, report: Optional[Dict[str, Any]], error: Optional[str], path: str
    ) -> None:
        if error:
            messagebox.showerror("导入失败", error, parent=self.root)
            return
        if report:
            self._v6_import_report = report
            self.think(
                "SYS",
                "🧠 V6 导入完成：%s（事件 +%d，评估 +%d，知识点状态 %d）"
                % (
                    Path(path).name,
                    report.get("episodes", {}).get("imported_events", 0),
                    report.get("episodes", {}).get("imported_assessments", 0),
                    report.get("knowledge_states", 0),
                ),
            )
            self.toast(
                "📥 V5 导入完成",
                "旧数据仍保留在原文件；V6 仅新增事件和派生状态。",
                legacy.OK,
                5,
            )
        if self._v6_workbench is not None:
            self._v6_workbench.refresh()
        self.v6_sync_now()

    def show_v6_status(self) -> None:
        if not self._v6_require():
            return
        try:
            summary = self._v6_store.summary()
            payload = {
                "database": summary["database"],
                "schema_version": summary["schema"]["schema_version"],
                "tables": summary["schema"]["total_tables"],
                "students": summary["students"],
                "learning_events": summary["learning_events"],
                "assessments": summary["assessments"],
                "knowledge_states": summary["knowledge_states"],
                "analysis_reports": summary["analysis_reports"],
                "bridge_ready": self._v6_ready,
                "last_error": self._v6_last_error,
            }
            messagebox.showinfo(
                "Typlore V6 数据底座",
                json.dumps(payload, ensure_ascii=False, indent=2),
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("V6 状态读取失败", str(exc), parent=self.root)

    def _v6_smoke_run(self) -> None:
        """Undocumented packaging self-check: workbench + offline report."""

        self._v6_smoke_attempts = getattr(self, "_v6_smoke_attempts", 0) + 1
        if not self._v6_ready and self._v6_smoke_attempts < 40:
            self.root.after(500, self._v6_smoke_run)
            return
        result: Dict[str, Any] = {"ok": False, "ready": self._v6_ready}
        try:
            self.open_v6_workbench()
            workbench = self._v6_workbench
            if workbench is not None:
                workbench.withdraw()
                workbench.run_offline()
                result["workbench_opened"] = True
                result["markdown_chars"] = len(workbench._last_markdown)
                result["report_id"] = workbench._last_report_meta.get("report_id")
            if self._v6_store is not None:
                summary = self._v6_store.summary()
                result["learning_events"] = summary["learning_events"]
                result["assessments"] = summary["assessments"]
                result["knowledge_states"] = summary["knowledge_states"]
                result["analysis_reports"] = summary["analysis_reports"]
            result["v6_menu"] = any(
                self.menu.entrycget(index, "label") == "V6 智能"
                for index in range(self.menu.index("end") + 1)
            )
            result["data_menu_v6"] = False
            try:
                for index in range(self.menu.index("end") + 1):
                    if self.menu.entrycget(index, "label") == "数据":
                        data_menu = self.menu.nametowidget(
                            self.menu.entrycget(index, "menu")
                        )
                        result["data_menu_v6"] = any(
                            "V6 智能驾驶舱" in str(data_menu.entrycget(i, "label"))
                            for i in range(data_menu.index("end") + 1)
                            if data_menu.type(i) == "command"
                        )
                        break
            except Exception:
                pass
            result["ok"] = bool(
                result.get("workbench_opened")
                and result.get("markdown_chars", 0) > 100
                and result.get("analysis_reports", 0) > 0
                and result.get("v6_menu")
                and result.get("data_menu_v6")
            )
        except Exception as exc:
            result["error"] = str(exc)
        log_path = os.environ.get("AI_STUDENT_V6_SMOKE_LOG") or os.environ.get(
            "AI_STUDENT_SMOKE_LOG"
        )
        if log_path:
            try:
                Path(log_path).write_text(
                    json.dumps(result, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        self.root.after(300, self.close)

    # --------------------------------------------------------------- close --
    def _v6_flush(self) -> None:
        if self._v6_store is None or self._v6_bridge is None:
            return
        thread = self._v6_init_thread
        if thread is not None and thread.is_alive():
            # Let the initial import finish so we do not close SQLite while it
            # is still writing; the import is normally well under a second.
            thread.join(timeout=10.0)
        if not self._v6_ready:
            self._v6_bridge.initialize(
                vault_root=None,
                import_vault=False,
                display_name=self.engine.student_name,
            )
            self._v6_ready = True
        self._v6_bridge.sync_engine(self.engine, take_snapshot=True)

    def close(self) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            self._v6_flush()
        except Exception as exc:
            self._v6_last_error = "flush failed: " + str(exc)
        try:
            super().close()
        finally:
            try:
                if self._v6_store is not None:
                    self._v6_store.close()
            except Exception:
                pass

''',
    'ai_student/ui/v7_dashboard.py': r'''
"""Typlore V7 dashboard.

The dashboard is a modern shell over the same evidence-backed services.
The mature V5 learning engine remains available in a classic workbench
window; V7 does not silently delete or replace it.
"""

from __future__ import annotations

import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

import ai_student_legacy as legacy
from ai_student.experiments.uniform_acceleration import (
    UniformAccelerationExperiment,
)
from ai_student.importers.content_input import ContentIngestor
from ai_student.importers.multimodal import MultimodalDatasetImporter
from ai_student.intelligence.mentor import (
    MentorConfig,
    MentorService,
    MentorUnavailable,
)
from ai_student.services.trajectory import TrajectoryService
from ai_student.storage.database import TyploreStore


BG = "#080B12"
SIDE = "#0D121C"
CARD = "#111826"
CARD2 = "#151E30"
EDGE = "#253044"
TXT = "#EDF1F7"
SUB = "#8F9AB0"
ACC = "#7C93FF"
ACC2 = "#43D6B9"
WARN = "#E2B567"
BAD = "#E5868A"
FONT = "Microsoft YaHei UI"


class V7Dashboard:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.store = TyploreStore()
        self.content = ContentIngestor()
        self.multimodal = MultimodalDatasetImporter(self.store)
        self.trajectory = TrajectoryService(self.store)
        self.student_id = "student-local"
        self._classic_window = None
        self._build()
        self.refresh()

    def _build(self) -> None:
        self.root.title("Typlore · AI 学生 V7")
        self.root.geometry("1440x900")
        self.root.minsize(1180, 760)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("V7.Treeview", background=CARD, fieldbackground=CARD,
                        foreground=TXT, borderwidth=0, rowheight=26)
        style.configure("V7.Treeview.Heading", background=CARD2, foreground=TXT,
                        relief="flat", font=(FONT, 9, "bold"))

        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True)

        sidebar = tk.Frame(shell, bg=SIDE, width=210)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(
            sidebar,
            text="TYPLORE",
            bg=SIDE,
            fg=ACC,
            font=(FONT, 17, "bold"),
        ).pack(anchor="w", padx=22, pady=(24, 2))
        tk.Label(
            sidebar,
            text="AI 学生 · 成长操作系统",
            bg=SIDE,
            fg=SUB,
            font=(FONT, 9),
        ).pack(anchor="w", padx=22, pady=(0, 24))

        self.nav_buttons: Dict[str, tk.Button] = {}
        for key, label in (
            ("overview", "总览"),
            ("content", "统一内容输入"),
            ("experiment", "仿真实验"),
            ("api", "模型接口"),
            ("trajectory", "成长轨迹"),
        ):
            btn = tk.Button(
                sidebar,
                text=label,
                command=lambda k=key: self.show(k),
                bg=SIDE,
                fg=TXT,
                activebackground=ACC,
                activeforeground="#07111D",
                relief="flat",
                anchor="w",
                padx=22,
                pady=13,
                font=(FONT, 10),
                cursor="hand2",
                bd=0,
            )
            btn.pack(fill="x")
            self.nav_buttons[key] = btn
        tk.Button(
            sidebar,
            text="打开经典 V5 工作台",
            command=self.open_classic,
            bg="#1B2638",
            fg=TXT,
            activebackground=ACC,
            activeforeground="#07111D",
            relief="flat",
            padx=18,
            pady=12,
            font=(FONT, 9, "bold"),
            cursor="hand2",
            bd=0,
        ).pack(side="bottom", fill="x", padx=10, pady=14)

        body = tk.Frame(shell, bg=BG)
        body.pack(side="left", fill="both", expand=True)
        self.header = tk.Frame(body, bg=BG)
        self.header.pack(fill="x", padx=26, pady=(22, 12))
        tk.Label(
            self.header,
            text="从一个空白学生开始，长出可追踪的学习生命",
            bg=BG,
            fg=TXT,
            font=(FONT, 19, "bold"),
        ).pack(anchor="w")
        self.subtitle = tk.Label(
            self.header,
            text="",
            bg=BG,
            fg=SUB,
            font=(FONT, 9),
        )
        self.subtitle.pack(anchor="w", pady=(4, 0))

        self.pages = tk.Frame(body, bg=BG)
        self.pages.pack(fill="both", expand=True, padx=26, pady=(0, 18))
        self.page_frames: Dict[str, tk.Frame] = {}
        for key in self.nav_buttons:
            frame = tk.Frame(self.pages, bg=BG)
            self.page_frames[key] = frame
        self._build_overview(self.page_frames["overview"])
        self._build_content(self.page_frames["content"])
        self._build_experiment(self.page_frames["experiment"])
        self._build_api(self.page_frames["api"])
        self._build_trajectory(self.page_frames["trajectory"])
        self.status = tk.Label(
            body,
            text="就绪",
            bg=BG,
            fg=SUB,
            font=(FONT, 8),
        )
        self.status.pack(anchor="w", padx=28, pady=(0, 10))
        self.show("overview")

    def show(self, key: str) -> None:
        for name, frame in self.page_frames.items():
            frame.pack_forget()
            self.nav_buttons[name].configure(
                bg=SIDE,
                fg=TXT if name != key else "#07111D",
            )
        self.page_frames[key].pack(fill="both", expand=True)
        if key != "overview":
            self.nav_buttons[key].configure(bg=ACC, fg="#07111D")
        self.refresh()

    def _card(self, parent, label):
        card = tk.Frame(parent, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        tk.Label(card, text=label, bg=CARD, fg=SUB, font=(FONT, 9)).pack(
            anchor="w", padx=14, pady=(12, 0)
        )
        value = tk.Label(
            card, text="0", bg=CARD, fg=TXT, font=(FONT, 24, "bold")
        )
        value.pack(anchor="w", padx=14, pady=(4, 12))
        return card, value

    def _build_overview(self, page: tk.Frame) -> None:
        row = tk.Frame(page, bg=BG)
        row.pack(fill="x")
        cards = []
        for label in ("学生", "学习事件", "评估", "知识状态", "状态转移", "快照"):
            card, value = self._card(row, label)
            card.pack(side="left", fill="both", expand=True, padx=(0, 10))
            cards.append(value)
        self.cards = cards
        self.origin_label = tk.Label(page, text="", bg=BG, fg=SUB, font=(FONT, 9))
        self.origin_label.pack(anchor="w", pady=(10, 6))
        self.canvas = tk.Canvas(page, bg=CARD, height=240, highlightthickness=1,
                                highlightbackground=EDGE)
        self.canvas.pack(fill="x")
        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(12, 0))
        for text, command in (
            ("创建空白学生", self.create_blank_student),
            ("刷新数据", self.refresh),
            ("生成离线诊断", self.generate_report),
        ):
            tk.Button(
                actions, text=text, command=command, bg=ACC, fg="#07111D",
                activebackground=ACC2, relief="flat", padx=16, pady=10,
                font=(FONT, 9, "bold"), cursor="hand2",
            ).pack(side="left", padx=(0, 8))

    def _build_content(self, page: tk.Frame) -> None:
        tk.Label(page, text="统一内容输入", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            page,
            text="支持 TXT、MD、JSON、JSONL、CSV、DOCX、PPTX、PDF；视频/音频/图像会登记模态并等待解析器。",
            bg=BG, fg=SUB, font=(FONT, 9), justify="left",
        ).pack(anchor="w", pady=(4, 12))
        for text, command in (
            ("选择教材/课件并解析", self.inspect_content),
            ("导入多模态仿真学生数据集", self.import_dataset),
        ):
            tk.Button(
                page, text=text, command=command, bg=ACC, fg="#07111D",
                activebackground=ACC2, relief="flat", padx=16, pady=10,
                font=(FONT, 9, "bold"), cursor="hand2",
            ).pack(anchor="w", pady=4)
        self.content_output = tk.Text(page, bg=CARD, fg=TXT, insertbackground=TXT,
                                      relief="flat", font=(FONT, 9), wrap="word")
        self.content_output.pack(fill="both", expand=True, pady=(12, 0))
        self.content_output.configure(state="disabled")

    def _build_experiment(self, page: tk.Frame) -> None:
        tk.Label(page, text="仿真学生实验", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            page,
            text="三个不同初始状态的学生，同一学习目标和固定路线，只证明模拟环境内的轨迹差异。",
            bg=BG, fg=SUB, font=(FONT, 9), justify="left",
        ).pack(anchor="w", pady=(4, 12))
        tk.Button(
            page, text="运行匀变速直线运动实验", command=self.run_experiment,
            bg=ACC, fg="#07111D", activebackground=ACC2, relief="flat",
            padx=16, pady=10, font=(FONT, 9, "bold"), cursor="hand2",
        ).pack(anchor="w")
        self.experiment_output = tk.Text(page, bg=CARD, fg=TXT, insertbackground=TXT,
                                         relief="flat", font=(FONT, 9), wrap="word")
        self.experiment_output.pack(fill="both", expand=True, pady=(12, 0))
        self.experiment_output.configure(state="disabled")

    def _build_api(self, page: tk.Frame) -> None:
        tk.Label(page, text="大模型接口", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            page,
            text="兼容 OpenAI 接口和 Ollama。模型结论只作为 inferred 证据保存，不冒充真实观察。",
            bg=BG, fg=SUB, font=(FONT, 9), justify="left",
        ).pack(anchor="w", pady=(4, 12))
        fields = tk.Frame(page, bg=BG)
        fields.pack(fill="x")
        self.api_vars = {
            "provider": tk.StringVar(value="remote"),
            "base_url": tk.StringVar(),
            "model": tk.StringVar(),
            "api_key": tk.StringVar(),
        }
        for row, (key, label, width) in enumerate(
            (("provider", "Provider", 12), ("base_url", "Base URL", 48),
             ("model", "Model", 24), ("api_key", "API Key", 40))
        ):
            tk.Label(fields, text=label, bg=BG, fg=SUB, font=(FONT, 9)).grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            tk.Entry(
                fields, textvariable=self.api_vars[key], width=width, bg=CARD,
                fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9),
                show="*" if key == "api_key" else "",
            ).grid(row=row, column=1, sticky="ew", pady=4)
        fields.grid_columnconfigure(1, weight=1)
        for text, command in (("保存配置", self.save_api), ("离线诊断", self.generate_report),
                              ("调用模型诊断", self.run_ai_diagnosis)):
            tk.Button(
                page, text=text, command=command, bg=ACC, fg="#07111D",
                activebackground=ACC2, relief="flat", padx=16, pady=10,
                font=(FONT, 9, "bold"), cursor="hand2",
            ).pack(anchor="w", pady=4)

    def _build_trajectory(self, page: tk.Frame) -> None:
        tk.Label(page, text="成长轨迹", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        self.trajectory_tree = ttk.Treeview(
            page, columns=("time", "type", "subject", "origin"), show="headings",
            style="V7.Treeview",
        )
        for col, text in (("time", "时间"), ("type", "类型"), ("subject", "学科"),
                          ("origin", "来源")):
            self.trajectory_tree.heading(col, text=text)
            self.trajectory_tree.column(col, width=170, anchor="w")
        self.trajectory_tree.pack(fill="both", expand=True)

    def set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _summary(self) -> Dict[str, Any]:
        return self.store.summary()

    def refresh(self) -> None:
        try:
            summary = self._summary()
            for value, key in zip(
                self.cards,
                ("students", "learning_events", "assessments", "knowledge_states",
                 "state_transitions", "state_snapshots"),
            ):
                value.configure(text=str(summary.get(key, 0)))
            origins = self.store.get_event_origin_counts(self.student_id)
            self.origin_label.configure(
                text="数据来源："
                + "　".join(
                    "%s %d" % (label, origins.get(key, 0))
                    for key, label in (
                        ("real", "真实"),
                        ("self_reported", "自述"),
                        ("simulated", "模拟"),
                        ("inferred", "推断"),
                    )
                )
            )
            self.draw_mastery()
            self.set_status("数据库：" + str(self.store.db_path))
            self._refresh_trajectory()
        except Exception as exc:
            self.set_status("刷新失败：" + str(exc))

    def draw_mastery(self) -> None:
        self.canvas.delete("all")
        states = self.store.get_knowledge_states(self.student_id)
        if not states:
            self.canvas.create_text(
                700, 120, text="暂无知识状态。先创建空白学生并导入学习证据。",
                fill=SUB, font=(FONT, 10),
            )
            return
        width = max(800, self.canvas.winfo_width())
        height = max(200, self.canvas.winfo_height())
        left, right, top, bottom = 90, width - 40, 30, height - 50
        if len(states) > 8:
            states = sorted(states, key=lambda item: item.mastery, reverse=True)[:8]
        gap = (right - left) / max(1, len(states))
        for index, state in enumerate(states):
            x = left + index * gap + gap / 2
            value = max(0.0, min(1.0, float(state.mastery)))
            bar_height = value * (bottom - top)
            self.canvas.create_rectangle(
                x - 34, bottom - bar_height, x + 34, bottom,
                fill=ACC if value >= 0.6 else WARN if value >= 0.35 else BAD,
                outline="",
            )
            self.canvas.create_text(
                x, bottom + 18, text=state.name[:8], fill=TXT, font=(FONT, 8)
            )
            self.canvas.create_text(
                x, bottom - bar_height - 14,
                text="%d%%" % int(value * 100), fill=SUB, font=(FONT, 8)
            )

    def _refresh_trajectory(self) -> None:
        for item in self.trajectory_tree.get_children():
            self.trajectory_tree.delete(item)
        for event in self.store.query_events(self.student_id, limit=200):
            self.trajectory_tree.insert(
                "",
                "end",
                values=(
                    event.timestamp,
                    event.event_type,
                    event.subject,
                    event.data_origin,
                ),
            )

    def create_blank_student(self) -> None:
        self.store.create_student(
            "student-local",
            "空白学生",
            metadata={
                "age": 6.0,
                "current_goal": "从空白学生开始学习",
                "data_origin": "simulated",
            },
        )
        self.refresh()
        self.set_status("空白学生已创建：student-local")

    def inspect_content(self) -> None:
        paths = filedialog.askopenfilenames(
            title="选择教材、课件或视频",
            filetypes=[
                ("统一内容", "*.txt *.md *.json *.jsonl *.csv *.docx *.pptx *.pdf"),
                ("多模态", "*.mp4 *.mov *.mkv *.mp3 *.wav *.png *.jpg"),
                ("所有文件", "*.*"),
            ],
        )
        if not paths:
            return
        documents = self.content.inspect_many([Path(path) for path in paths])
        lines = ["解析结果", "=" * 48]
        for doc in documents:
            lines.append(
                "%s | %s | %d字符 | 模态=%s"
                % (
                    Path(doc.source_path).name,
                    doc.kind,
                    len(doc.text),
                    ",".join(doc.pending_modalities) or "text",
                )
            )
            for warning in doc.warnings:
                lines.append("  ⚠ " + warning)
        self._set_text(self.content_output, "\n".join(lines))
        self.set_status("已解析 %d 个输入" % len(documents))

    def import_dataset(self) -> None:
        path = filedialog.askopenfilename(
            title="选择仿真学生数据集",
            filetypes=[("数据集", "*.jsonl *.csv *.tsv"), ("所有文件", "*.*")],
        )
        if not path:
            return
        report = self.multimodal.import_dataset(Path(path))
        self._set_text(
            self.content_output, json.dumps(report, ensure_ascii=False, indent=2)
        )
        self.refresh()

    def run_experiment(self) -> None:
        self.set_status("正在运行三学生实验…")
        threading.Thread(target=self._run_experiment_worker, daemon=True).start()

    def _run_experiment_worker(self) -> None:
        try:
            report = UniformAccelerationExperiment(self.store).run()
            self.root.after(
                0,
                lambda: self._set_text(
                    self.experiment_output,
                    json.dumps(report, ensure_ascii=False, indent=2),
                ),
            )
            self.root.after(0, self.refresh)
        except Exception as exc:
            self.root.after(
                0,
                lambda: self._set_text(self.experiment_output, str(exc)),
            )

    def save_api(self) -> None:
        self.store.set_setting(
            "llm_provider",
            {key: var.get() for key, var in self.api_vars.items()},
        )
        self.set_status("模型接口配置已保存")

    def _mentor_config(self) -> MentorConfig:
        values = {key: var.get() for key, var in self.api_vars.items()}
        return MentorConfig(
            provider=values["provider"],
            base_url=values["base_url"],
            model=values["model"],
            api_key=values["api_key"],
        )

    def generate_report(self) -> None:
        try:
            result = MentorService(self.store).offline_diagnose(self.student_id)
            messagebox.showinfo(
                "Typlore 学情诊断",
                result.markdown,
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("诊断失败", str(exc), parent=self.root)

    def run_ai_diagnosis(self) -> None:
        try:
            config = self._mentor_config()
            result = MentorService(self.store).diagnose(self.student_id, config)
            messagebox.showinfo(
                "Typlore AI 诊断",
                result.markdown,
                parent=self.root,
            )
        except MentorUnavailable as exc:
            messagebox.showwarning(
                "模型不可用", str(exc) + "\n已回退到离线规则诊断。", parent=self.root
            )
            self.generate_report()
        except Exception as exc:
            messagebox.showerror("AI 诊断失败", str(exc), parent=self.root)

    def open_classic(self) -> None:
        if self._classic_window is not None and self._classic_window.winfo_exists():
            self._classic_window.deiconify()
            self._classic_window.lift()
            return
        top = tk.Toplevel(self.root)
        top.title("Typlore V5 经典学习工作台")
        top.geometry("1600x980")
        top.minsize(1240, 820)
        top.configure(bg=legacy.BG)
        try:
            legacy.App(top)
        except Exception as exc:
            messagebox.showerror("经典工作台打开失败", str(exc), parent=self.root)
            top.destroy()
            return
        self._classic_window = top

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def close(self) -> None:
        try:
            self.store.close()
        finally:
            self.root.destroy()


def run_v7(argv: Optional[List[str]] = None) -> int:
    if argv and argv[0] == "--data":
        from ai_student.cli import main as data_main

        return data_main(argv[1:])
    root = tk.Tk()
    V7Dashboard(root)
    root.mainloop()
    return 0

''',
    'ai_student/ui/workbench.py': r'''
"""Typlore V6 intelligence workbench integrated into the V5 desktop shell."""

from __future__ import annotations

import json
import os
import re
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, Optional

from ai_student.analytics.engine import ERROR_META, LearningAnalytics
from ai_student.intelligence.mentor import (
    DiagnosisResult,
    MentorConfig,
    MentorService,
    MentorUnavailable,
)
from ai_student.services.learning_service import LearningService
from ai_student.storage.database import TyploreStore


BG = "#0E1117"
PANEL = "#161A22"
PANEL2 = "#12161D"
EDGE = "#252B36"
TXT = "#E8EAEE"
SUB = "#8B919D"
ACC = "#7A8CFF"
OK = "#7E9A88"
WARN = "#A89A72"
BAD = "#A98383"
VIOLET = "#8A93B8"
INPUT_BG = "#10141B"
LOG_BG = "#0D1117"
FONT = "Microsoft YaHei UI"


OUTCOME_LABELS = {
    "做对": "correct",
    "部分正确": "partial",
    "做错": "incorrect",
    "未作答 / 只看了讲解": "unanswered",
}

ERROR_LABELS = {"（不指定）": ""}
ERROR_LABELS.update({meta[0]: code for code, meta in ERROR_META.items()})


def _readonly_text(parent: tk.Misc, **kwargs) -> tk.Text:
    frame = tk.Frame(parent, bg=PANEL)
    text = tk.Text(
        frame,
        width=1,
        wrap="word",
        bg=LOG_BG,
        fg=TXT,
        insertbackground=TXT,
        selectbackground="#26364A",
        relief="flat",
        padx=12,
        pady=10,
        font=(FONT, 10),
        highlightthickness=0,
        **kwargs,
    )
    scroll = ttk.Scrollbar(
        frame,
        orient="vertical",
        command=text.yview,
        style="V6.Vertical.TScrollbar",
    )
    text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    text.configure(state="disabled")
    frame.text = text  # type: ignore[attr-defined]
    return frame


def _set_text(text: tk.Text, value: str) -> None:
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.insert("1.0", value)
    text.configure(state="disabled")
    text.see("1.0")


def _set_markdown(text: tk.Text, markdown: str) -> None:
    """Render a small, safe subset of Markdown into a read-only Text widget."""

    text.configure(state="normal")
    text.delete("1.0", "end")
    text.tag_configure(
        "h1", font=(FONT, 15, "bold"), foreground=TXT, spacing1=4, spacing3=6
    )
    text.tag_configure(
        "h2", font=(FONT, 11, "bold"), foreground=ACC, spacing1=10, spacing3=4
    )
    text.tag_configure("quote", foreground=SUB, lmargin1=8, lmargin2=8)
    text.tag_configure("bullet", lmargin1=8, lmargin2=24)
    text.tag_configure("rule", foreground=EDGE)
    for raw_line in markdown.splitlines():
        if raw_line.startswith("## "):
            text.insert("end", raw_line[3:] + "\n", "h2")
        elif raw_line.startswith("# "):
            text.insert("end", raw_line[2:] + "\n", "h1")
        elif raw_line.startswith("> "):
            text.insert("end", "▸ " + raw_line[2:] + "\n", "quote")
        elif raw_line.startswith("- "):
            text.insert("end", "• " + raw_line[2:] + "\n", "bullet")
        elif raw_line.strip() == "---":
            text.insert("end", "─" * 36 + "\n", "rule")
        else:
            text.insert("end", raw_line + "\n")
    text.configure(state="disabled")
    text.see("1.0")


class V6Workbench(tk.Toplevel):
    """A single-window cockpit for evidence, records, diagnosis and import."""

    STUDENT_ID = "student-local"

    def __init__(self, app: Any) -> None:
        super().__init__(app.root)
        self.app = app
        self.store: TyploreStore = app._v6_store
        self.bridge = app._v6_bridge
        self.title("🧠 Typlore V6 智能驾驶舱")
        self.geometry("1160x800")
        self.minsize(980, 680)
        self.configure(bg=BG)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._busy = False
        self._last_markdown = ""
        self._last_structured: Optional[Dict[str, Any]] = None
        self._last_report_meta: Dict[str, Any] = {}
        self._loaded_latest_report = False
        self._refresh_job = None
        self._overview_text_data: Dict[str, Any] = {}
        self._build()
        self.refresh()
        self._schedule_refresh()

    # ------------------------------------------------------------ layout --
    def _build(self) -> None:
        header = tk.Frame(self, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
        header.pack(fill="x")
        tk.Label(
            header,
            text="🧠 V6 智能驾驶舱",
            bg=PANEL,
            fg=TXT,
            font=(FONT, 15, "bold"),
        ).pack(side="left", padx=14, pady=10)
        tk.Label(
            header,
            text="证据驱动的学习诊断 · 模拟与真实严格分离",
            bg=PANEL,
            fg=SUB,
            font=(FONT, 9),
        ).pack(side="left", padx=(4, 10))
        tk.Button(
            header,
            text="刷新",
            command=self.refresh,
            bg=PANEL2,
            fg=TXT,
            relief="flat",
            font=(FONT, 9),
            cursor="hand2",
            padx=10,
        ).pack(side="right", padx=10, pady=8)
        self.status = tk.Label(header, text="", bg=PANEL, fg=SUB, font=(FONT, 9))
        self.status.pack(side="right", padx=4)

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("V6.TNotebook", background=BG, borderwidth=0)
        style.configure(
            "V6.TNotebook.Tab",
            background=PANEL2,
            foreground=SUB,
            padding=(14, 7),
            font=(FONT, 10),
        )
        style.map(
            "V6.TNotebook.Tab",
            background=[("selected", PANEL)],
            foreground=[("selected", ACC)],
        )
        style.configure(
            "V6.Vertical.TScrollbar",
            troughcolor=LOG_BG,
            background=PANEL2,
            bordercolor=BG,
            darkcolor=PANEL,
            lightcolor=PANEL,
            arrowcolor=SUB,
            gripcount=0,
            arrowsize=12,
        )
        style.map(
            "V6.Vertical.TScrollbar",
            background=[("active", EDGE), ("pressed", ACC)],
        )

        self.notebook = ttk.Notebook(self, style="V6.TNotebook")
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)
        self._build_overview_tab()
        self._build_diagnosis_tab()
        self._build_record_tab()
        self._build_data_tab()

    def _new_tab(self, title: str) -> tk.Frame:
        frame = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(frame, text=title)
        return frame

    def _build_overview_tab(self) -> None:
        tab = self._new_tab(" 📊 总览 ")
        cards = tk.Frame(tab, bg=BG)
        cards.pack(fill="x", pady=(0, 8))
        self.metric_labels: Dict[str, tk.Label] = {}
        definitions = [
            ("events", "学习事件"),
            ("mastery", "平均掌握度"),
            ("due", "到期复习"),
            ("weak", "薄弱点"),
            ("knowledge", "知识点"),
            ("accuracy", "作答正确率"),
        ]
        for index, (key, label) in enumerate(definitions):
            cards.columnconfigure(index, weight=1)
            card = tk.Frame(cards, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
            card.grid(row=0, column=index, sticky="nsew", padx=(0, 6))
            tk.Label(card, text=label, bg=PANEL, fg=SUB, font=(FONT, 8)).pack(
                anchor="w", padx=10, pady=(8, 0)
            )
            value = tk.Label(card, text="—", bg=PANEL, fg=TXT, font=(FONT, 16, "bold"))
            value.pack(anchor="w", padx=10, pady=(0, 8))
            self.metric_labels[key] = value

        body = tk.Frame(tab, bg=BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        tk.Label(
            left, text="诊断摘要与行动建议", bg=BG, fg=ACC, font=(FONT, 10, "bold")
        ).pack(anchor="w", pady=(0, 4))
        self.overview_frame = _readonly_text(left, height=28)
        self.overview_frame.pack(fill="both", expand=True)

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        tk.Label(
            right, text="到期复习队列", bg=BG, fg=ACC, font=(FONT, 10, "bold")
        ).pack(anchor="w", pady=(0, 4))
        self.review_frame = _readonly_text(right, height=28)
        self.review_frame.pack(fill="both", expand=True)

    def _build_diagnosis_tab(self) -> None:
        tab = self._new_tab(" 🧠 诊断报告 ")
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.btn_offline = self._button(bar, "离线诊断（无需网络）", self.run_offline, ACC)
        self.btn_offline.pack(side="left", padx=(0, 6))
        self.btn_ai = self._button(bar, "AI 深度诊断", self.run_ai, "#C2C8FF")
        self.btn_ai.pack(side="left", padx=(0, 10))
        self.btn_export = self._button(bar, "导出报告", self.export_report, WARN)
        self.btn_export.pack(side="right")
        channel_bar = tk.Frame(tab, bg=BG)
        channel_bar.pack(fill="x", pady=(0, 2))
        tk.Label(channel_bar, text="AI 通道", bg=BG, fg=SUB, font=(FONT, 9)).pack(
            side="left", padx=(0, 6)
        )
        self.ai_choice_var = tk.StringVar(value="外部 API（读取 V5 密钥设置）")
        combo = ttk.Combobox(
            channel_bar,
            textvariable=self.ai_choice_var,
            state="readonly",
            width=28,
            values=("外部 API（读取 V5 密钥设置）", "本地 Ollama（读取 V5 模型设置）"),
            font=(FONT, 9),
        )
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda _event: self._update_ai_hint())

        self.ai_hint = tk.Label(
            tab, text="", bg=BG, fg=SUB, font=(FONT, 8), anchor="w", justify="left"
        )
        self.ai_hint.pack(fill="x", pady=(0, 4))
        self.diag_status = tk.Label(
            tab, text="", bg=BG, fg=WARN, font=(FONT, 9), anchor="w"
        )
        self.diag_status.pack(fill="x", pady=(0, 4))
        self.diagnosis_frame = _readonly_text(tab, height=30)
        self.diagnosis_frame.pack(fill="both", expand=True)
        self._update_ai_hint()

    def _build_record_tab(self) -> None:
        tab = self._new_tab(" 📝 学习记录 ")
        body = tk.Frame(tab, bg=BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=2)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, minsize=430)
        body.columnconfigure(1, minsize=360)

        form = tk.Frame(body, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        form.columnconfigure(1, weight=1)
        tk.Label(
            form, text="记录一次真实学习", bg=PANEL, fg=ACC, font=(FONT, 12, "bold")
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 2))
        tk.Label(
            form,
            text="来源固定标记为「用户自述 self_reported」，不会改写 V5 模拟数据。",
            bg=PANEL,
            fg=SUB,
            font=(FONT, 8),
            wraplength=330,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))
        row = 2

        def add_entry(label: str, widget: tk.Widget) -> None:
            nonlocal row
            tk.Label(form, text=label, bg=PANEL, fg=SUB, font=(FONT, 9)).grid(
                row=row, column=0, sticky="w", padx=12, pady=4
            )
            widget.grid(row=row, column=1, sticky="ew", padx=(0, 12), pady=4)
            row += 1

        self.rec_subject = ttk.Combobox(
            form,
            values=("物理", "数学", "语文", "英语", "化学", "生物", "历史", "地理", "政治"),
            font=(FONT, 9),
        )
        self.rec_subject.set("物理")
        add_entry("学科", self.rec_subject)
        self.rec_topic = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        add_entry("知识点", self.rec_topic)
        self.rec_action = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        self.rec_action.insert(0, "练习")
        add_entry("学习动作", self.rec_action)
        self.rec_outcome = ttk.Combobox(
            form, values=tuple(OUTCOME_LABELS), state="readonly", font=(FONT, 9)
        )
        self.rec_outcome.set("做对")
        add_entry("结果", self.rec_outcome)
        self.rec_minutes = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        add_entry("用时（分钟，可空）", self.rec_minutes)
        self.rec_error = ttk.Combobox(
            form, values=tuple(ERROR_LABELS), state="readonly", font=(FONT, 9)
        )
        self.rec_error.set("（不指定）")
        add_entry("错误类型（可空）", self.rec_error)
        self.rec_notes = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        add_entry("备注（可空）", self.rec_notes)
        self.rec_feedback = tk.Label(
            form, text="", bg=PANEL, fg=OK, font=(FONT, 8), wraplength=330, justify="left"
        )
        self.rec_feedback.grid(row=row, column=0, columnspan=2, sticky="w", padx=12, pady=(4, 0))
        row += 1
        self.btn_record = self._button(form, "保存真实学习记录", self.submit_record, ACC)
        self.btn_record.grid(row=row, column=0, columnspan=2, sticky="ew", padx=12, pady=(10, 12))

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        tk.Label(
            right, text="最近学习事件", bg=BG, fg=ACC, font=(FONT, 10, "bold")
        ).pack(anchor="w", pady=(0, 4))
        self.records_frame = _readonly_text(right, height=28)
        self.records_frame.pack(fill="both", expand=True)

    def _build_data_tab(self) -> None:
        tab = self._new_tab(" 🗄 数据与导入 ")
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self._button(bar, "同步 V5 并生成快照", self.sync_now, ACC).pack(
            side="left", padx=(0, 6)
        )
        self._button(bar, "导入 V5 数据仓库", self.import_vault, WARN).pack(
            side="left", padx=(0, 6)
        )
        self._button(bar, "刷新", self.refresh, VIOLET).pack(side="left", padx=(0, 6))
        tk.Button(
            bar,
            text="打开 V6 数据库目录",
            command=self.open_db_folder,
            bg=PANEL2,
            fg=SUB,
            relief="flat",
            font=(FONT, 9),
            cursor="hand2",
            padx=8,
        ).pack(side="right")
        self.data_frame = _readonly_text(tab, height=30)
        self.data_frame.pack(fill="both", expand=True)

    def _button(self, parent: tk.Misc, text: str, command, color: str) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=PANEL2,
            fg=color,
            activebackground="#26364A",
            activeforeground=color,
            relief="flat",
            font=(FONT, 9, "bold"),
            cursor="hand2",
            padx=10,
            pady=5,
        )

    # ----------------------------------------------------------- actions --
    def _student_record(self):
        return self.store.get_student(self.STUDENT_ID)

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        student = self._student_record()
        if student is None:
            self.status.configure(text="等待 V5 学生同步…")
            _set_text(
                self.overview_frame.text,
                "尚未发现本地 V5 学生。请先让主界面完成启动，V6 会自动读取 V5 数据仓库。",
            )
            return
        try:
            snapshot = LearningAnalytics(self.store).snapshot(self.STUDENT_ID)
        except Exception as exc:
            self.status.configure(text="读取失败：" + str(exc)[:60], fg=BAD)
            return
        metrics = snapshot["metrics"]
        self.metric_labels["events"].configure(text=str(metrics["events"]))
        self.metric_labels["mastery"].configure(
            text="%.0f%%" % (float(metrics["average_mastery"]) * 100)
        )
        self.metric_labels["due"].configure(
            text=str(metrics["due_reviews"]),
            fg=WARN if metrics["due_reviews"] else OK,
        )
        self.metric_labels["weak"].configure(
            text=str(metrics["weak_points"]),
            fg=BAD if metrics["weak_points"] else OK,
        )
        self.metric_labels["knowledge"].configure(text=str(metrics["knowledge_points"]))
        self.metric_labels["accuracy"].configure(
            text="%.0f%%" % (float(metrics["accuracy"]) * 100)
        )

        self._overview_text_data = snapshot
        lines = [
            "学生：" + student.display_name + "（" + student.student_id + "）",
            "数据边界：" + snapshot["data_quality"]["note"],
            "",
            "【下一步建议】",
        ]
        for index, item in enumerate(snapshot["recommendations"], start=1):
            lines.append("%d. %s：%s" % (index, item["action"], item["target"]))
            lines.append("   " + item["reason"])
        lines.extend(["", "【薄弱知识点】"])
        if snapshot["weak_points"]:
            for item in snapshot["weak_points"][:6]:
                lines.append(
                    "· %s  掌握 %.0f%% · 作答 %d 次 · 来源 %s"
                    % (
                        item["name"],
                        item["mastery_pct"],
                        item["attempts"],
                        item["data_origin"],
                    )
                )
        else:
            lines.append("· 暂无")
        lines.extend(["", "【高频错因】"])
        if snapshot["error_patterns"]:
            for item in snapshot["error_patterns"][:5]:
                lines.append(
                    "· %s ×%d → %s" % (item["label"], item["count"], item["correction"])
                )
        else:
            lines.append("· 暂无")
        lines.extend(["", "【已有优势】"])
        strong = [item for item in snapshot["strengths"] if item["mastery"] >= 0.5]
        if strong:
            for item in strong[:4]:
                lines.append("· %s  掌握 %.0f%%" % (item["name"], item["mastery_pct"]))
        else:
            lines.append("· 尚未形成高掌握度优势")
        lines.extend(["", "【最近事件】"])
        for event in snapshot["recent_events"][-6:]:
            lines.append(
                "· %s [%s] %s / %s"
                % (
                    event["timestamp"][:16].replace("T", " "),
                    event["data_origin"],
                    event["subject"],
                    event["action"],
                )
            )
        _set_text(self.overview_frame.text, "\n".join(lines))

        review_lines = [
            "共 %d 项到期复习%s"
            % (
                int(metrics["due_reviews"]),
                "" if not snapshot["due_reviews"] else "，按掌握度从低到高：",
            ),
            "",
        ]
        if snapshot["due_reviews"]:
            for index, item in enumerate(snapshot["due_reviews"], start=1):
                review_lines.append("%d. %s" % (index, item["name"]))
                review_lines.append(
                    "   掌握 %.0f%% · 超期 %d 天 · 来源 %s"
                    % (item["mastery_pct"], item["overdue_days"], item["data_origin"])
                )
        else:
            review_lines.append("暂无到期复习。")
        review_lines.extend(
            [
                "",
                "说明：复习间隔为可解释启发式（1/2/4/7/15/30/60 天），"
                "不是经过验证的学习效果模型。",
            ]
        )
        _set_text(self.review_frame.text, "\n".join(review_lines))

        record_lines = []
        for event in reversed(snapshot["recent_events"]):
            record_lines.append(
                "%s | %s | %s | 来源 %s"
                % (
                    event["timestamp"][:19].replace("T", " "),
                    event["subject"],
                    event["action"],
                    event["data_origin"],
                )
            )
        _set_text(self.records_frame.text, "\n".join(record_lines) or "尚无学习事件。")
        self._update_ai_hint()
        self._refresh_data_text(snapshot)
        self._load_latest_report_once()
        sync_mark = "已同步" if self.app._v6_ready else "首次同步中"
        self.status.configure(
            text="%s · %s" % (sync_mark, student.display_name),
            fg=OK if self.app._v6_ready else WARN,
        )

    def _refresh_data_text(self, snapshot: Dict[str, Any]) -> None:
        summary = self.store.summary()
        lines = [
            "数据库：" + str(self.store.db_path),
            "V5 数据仓库：" + str(self.app.vault.root),
            "Schema：" + str(summary["schema"]["schema_version"])
            + "（表 %d 张）" % summary["schema"]["total_tables"],
            "学生：" + snapshot["student"]["display_name"] + "（" + self.STUDENT_ID + "）",
            "",
            "【数量】",
        ]
        for table in (
            "learning_events",
            "assessments",
            "knowledge_states",
            "state_snapshots",
            "analysis_reports",
            "import_ledger",
        ):
            lines.append("· %s：%d" % (table, summary.get(table, 0)))
        lines.extend(["", "【事件来源】"])
        for origin, count in snapshot["origin_counts"].items():
            lines.append(
                "· %s（%s）：%d" % (snapshot["origin_labels"][origin], origin, count)
            )
        lines.extend(["", "【导入账本】"])
        imports = self.store.list_imports(self.STUDENT_ID, limit=8)
        if imports:
            for item in imports:
                counts = item["report"].get("counts", item["report"])
                lines.append(
                    "· %s ← %s  %s"
                    % (
                        item["source_kind"],
                        Path(item["source_path"]).name,
                        str(counts)[:180],
                    )
                )
        else:
            lines.append("· 暂无导入记录")
        lines.extend(
            [
                "",
                "说明：V5 数据仓库原文件不会被修改；旧 episodes 一律以 simulated 导入，"
                "skill_states 只写入派生投影。",
            ]
        )
        _set_text(self.data_frame.text, "\n".join(lines))

    def _load_latest_report_once(self) -> None:
        if self._loaded_latest_report:
            return
        self._loaded_latest_report = True
        try:
            reports = self.store.list_analysis_reports(self.STUDENT_ID, limit=1)
        except Exception:
            reports = []
        if reports:
            item = reports[0]
            self._last_markdown = item["markdown"]
            self._last_structured = item["structured"]
            self._last_report_meta = item
            _set_markdown(self.diagnosis_frame.text, item["markdown"])
            self.diag_status.configure(
                text="已载入上次报告：%s · %s" % (item["kind"], item["created_at"]),
                fg=SUB,
            )
        else:
            _set_text(
                self.diagnosis_frame.text,
                "还没有诊断报告。\n\n"
                "· 点击「离线诊断」：无需网络，基于规则生成报告并写入 V6 数据库。\n"
                "· 点击「AI 深度诊断」：仅把脱敏后的证据快照发送到 V5 中配置的模型；"
                "需要先在 V5「API密钥 / 模型设置」中配置模型。\n"
                "· 所有报告都标记为 inferred，不能自动升级为真实测评证据。",
            )

    def _update_ai_hint(self) -> None:
        if not hasattr(self, "ai_hint"):
            return
        choice = self.ai_choice_var.get()
        if "本地" in choice:
            try:
                base = self.app.local.base_var.get().strip()
                model = self.app.local.model_var.get().strip()
            except Exception:
                base, model = "", ""
            label = "本地 Ollama"
        else:
            try:
                base = self.app.remote.url_var.get().strip()
                model = self.app.remote.m_var.get().strip()
            except Exception:
                base, model = "", ""
            label = "外部 API"
        if base and model:
            self.ai_hint.configure(
                text="%s：%s / %s（密钥不进入提示词与 V6 数据库）" % (label, base, model)
            )
        else:
            self.ai_hint.configure(text=label + "：尚未在 V5 中配置地址或模型")

    def _mentor_config(self) -> MentorConfig:
        choice = self.ai_choice_var.get()
        if "本地" in choice:
            base = self.app.local.base_var.get().strip() or "http://127.0.0.1:11434"
            model = self.app.local.model_var.get().strip()
            if not model:
                raise MentorUnavailable("本地 Ollama 模型名未配置")
            return MentorConfig(
                provider="ollama",
                base_url=base,
                model=model,
                timeout_seconds=180,
                source="v5-ui.local",
            )
        base = self.app.remote.url_var.get().strip()
        model = self.app.remote.m_var.get().strip()
        key = self.app.remote.key_var.get().strip()
        if not base or not model:
            raise MentorUnavailable("外部 API 地址或模型名未配置（V5 设置）")
        return MentorConfig(
            provider="remote",
            base_url=base,
            model=model,
            api_key=key,
            timeout_seconds=180,
            source="v5-ui.remote",
        )

    def run_offline(self) -> None:
        if self._busy:
            return
        if self._student_record() is None:
            messagebox.showinfo("V6", "尚未同步本地学生。", parent=self)
            return
        try:
            self.diag_status.configure(text="正在生成离线诊断…", fg=WARN)
            result = MentorService(self.store).offline_diagnose(self.STUDENT_ID)
        except Exception as exc:
            messagebox.showerror("离线诊断失败", str(exc), parent=self)
            return
        self._show_result(result)
        self.refresh()

    def run_ai(self) -> None:
        if self._busy:
            return
        if self._student_record() is None:
            messagebox.showinfo("V6", "尚未同步本地学生。", parent=self)
            return
        try:
            config = self._mentor_config()
            config.validate()
        except Exception as exc:
            if messagebox.askyesno(
                "AI 未配置或配置不完整",
                str(exc) + "\n\n是否改用离线规则诊断？",
                parent=self,
            ):
                self.run_offline()
            return
        self._busy = True
        self.btn_ai.configure(state="disabled", text="AI 分析中…")
        self.diag_status.configure(
            text="正在调用 %s / %s（仅发送证据快照）…" % (config.provider, config.model),
            fg=WARN,
        )

        def work() -> None:
            result = None
            error = None
            try:
                result = MentorService(self.store).diagnose(self.STUDENT_ID, config)
            except Exception as exc:
                error = exc
            self.app.push_ui(lambda: self._ai_done(result, error))

        threading.Thread(target=work, daemon=True).start()

    def _ai_done(
        self, result: Optional[DiagnosisResult], error: Optional[BaseException]
    ) -> None:
        self._busy = False
        try:
            self.btn_ai.configure(state="normal", text="AI 深度诊断")
        except Exception:
            pass
        if error is not None:
            self.diag_status.configure(text="AI 诊断失败：" + str(error)[:120], fg=BAD)
            if messagebox.askyesno(
                "AI 诊断失败",
                str(error)[:600] + "\n\n是否改用离线规则诊断？",
                parent=self,
            ):
                self.run_offline()
            return
        if result is not None:
            self._show_result(result)
            self.refresh()

    def _show_result(self, result: DiagnosisResult) -> None:
        self._last_markdown = result.markdown
        self._last_structured = result.report.to_structured()
        self._last_report_meta = {
            "report_id": result.report_id,
            "kind": result.report.kind,
            "model_version": result.report.model_version,
            "data_origin": result.report.data_origin,
            "evidence_hash": result.evidence_hash,
            "created_at": result.report.generated_at,
        }
        _set_markdown(self.diagnosis_frame.text, result.markdown)
        self.diag_status.configure(
            text="诊断完成并写入 V6：%s · 报告 %s"
            % (result.report.kind, result.report_id or "未持久化"),
            fg=OK,
        )
        if hasattr(self.app, "toast"):
            self.app.toast("🧠 V6 诊断完成", "已保存报告并区分数据来源；可导出 Markdown。", OK, 4)

    def export_report(self) -> None:
        if not self._last_markdown:
            if messagebox.askyesno(
                "暂无报告", "还没有诊断报告，先生成一次离线诊断？", parent=self
            ):
                self.run_offline()
            return
        student = self._student_record()
        name = re.sub(r'[\\/:*?"<>|]+', "_", student.display_name if student else "student")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_dir = Path(self.store.db_path).parent / "reports"
        default_dir.mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出 V6 诊断报告",
            initialdir=str(default_dir),
            initialfile="%s_V6诊断_%s.md" % (name, stamp),
            defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("全部文件", "*.*")],
        )
        if not path:
            return
        target = Path(path)
        target.write_text(self._last_markdown, encoding="utf-8")
        companion = target.with_suffix(".json")
        companion.write_text(
            json.dumps(
                {
                    "meta": self._last_report_meta,
                    "structured": self._last_structured,
                    "markdown": self._last_markdown,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        self.diag_status.configure(text="已导出：" + str(target), fg=OK)
        if hasattr(self.app, "toast"):
            self.app.toast("📄 报告已导出", str(target), OK, 5)

    def submit_record(self) -> None:
        subject = self.rec_subject.get().strip()
        topic = self.rec_topic.get().strip()
        if not subject or not topic:
            self.rec_feedback.configure(text="请填写学科与知识点。", fg=BAD)
            return
        minutes_text = self.rec_minutes.get().strip()
        minutes: Optional[float] = None
        if minutes_text:
            try:
                minutes = float(minutes_text)
            except ValueError:
                self.rec_feedback.configure(text="用时必须是数字。", fg=BAD)
                return
        try:
            self.btn_record.configure(state="disabled")
            result = LearningService(self.store).record_manual_session(
                student_id=self.STUDENT_ID,
                subject=subject,
                topic=topic,
                outcome=OUTCOME_LABELS[self.rec_outcome.get()],
                action=self.rec_action.get().strip() or "练习",
                data_origin="self_reported",
                minutes=minutes,
                notes=self.rec_notes.get().strip(),
                error_type=ERROR_LABELS.get(self.rec_error.get(), ""),
            )
        except Exception as exc:
            messagebox.showerror("记录保存失败", str(exc), parent=self)
            return
        finally:
            try:
                self.btn_record.configure(state="normal")
            except Exception:
                pass
        state = result.get("knowledge_state") or {}
        self.rec_feedback.configure(
            text="已记录为 self_reported；当前掌握度 %.0f%%"
            % (float(state.get("mastery", 0.0)) * 100),
            fg=OK,
        )
        self.rec_topic.delete(0, "end")
        self.rec_notes.delete(0, "end")
        self.refresh()

    def sync_now(self) -> None:
        try:
            stats = self.bridge.sync_engine(self.app.engine, take_snapshot=True)
        except Exception as exc:
            messagebox.showerror("V6 同步失败", str(exc), parent=self)
            return
        self.status.configure(
            text="已同步：事件 +%d / 评估 +%d / 技能 %d"
            % (
                stats.get("new_events", 0),
                stats.get("new_assessments", 0),
                stats.get("updated_skills", 0),
            ),
            fg=OK,
        )
        self.refresh()

    def import_vault(self) -> None:
        if hasattr(self.app, "import_v5_vault"):
            self.app.import_v5_vault()
            self.after(1500, self.refresh)

    def open_db_folder(self) -> None:
        try:
            os.startfile(str(Path(self.store.db_path).parent))
        except Exception as exc:
            messagebox.showerror("打开失败", str(exc), parent=self)

    # ------------------------------------------------------------ timing --
    def _schedule_refresh(self) -> None:
        try:
            self._refresh_job = self.after(4000, self._auto_refresh)
        except Exception:
            self._refresh_job = None

    def _auto_refresh(self) -> None:
        try:
            if self.winfo_exists() and self.winfo_viewable() and not self._busy:
                self.refresh()
        except Exception:
            pass
        self._schedule_refresh()

    def _on_close(self) -> None:
        try:
            self.withdraw()
        except Exception:
            pass

''',
    'ai_student_legacy.py': r'''
# -*- coding: utf-8 -*-
r"""
================================================================================
 AI学生 · 教育预测引擎  (AI STUDENT · Educational Prediction Engine)
================================================================================
 设计依据(发明专利思想):
   一种基于ai学生的教育预测模型的建构方法
   · 0-100岁学习者模型 -> 6-18岁 K12 子集(4380天) -> 标准学生模型
   · 空白学生体(剥离知识、保留认知规律) + 榜样模型知识库(终点)
   · 蒙特卡洛树搜索(MCTS) + UCB 路径规划, 起点=学生学情, 终点=榜样知识库
   · S型成长曲线(参考"高斯模型/4380天核心代码"的生长曲线)
   · 双时间轴进度条: 实际年龄 <-> 榜样等效年龄, 动态纠偏
   · 时间压缩算法: 把4380天学习过程压缩到秒级模拟验证
   · 摄像头视觉感知模块(学习状态观测, 预留外接摄像头源)

 程序四大分区(图形界面):
   [1] 本地大模型区   —— 启动时自动探测并调用本地 Ollama 大模型(默认 deepseek-r1:7b)
   [2] 外部大模型API区 —— 接入 OpenAI 兼容外部 API(DeepSeek/OpenAI/Kimi 等)
   [3] 思考区         —— AI学生的实时"思维链"日志(感知/比对/规划/决策/生长)
   [4] 成长进度区     —— 榜样模型进度条 + 当下学生进度条 + S型成长曲线
   顶栏: 学生信息(姓名/年级/学习状态) | 右上角: 摄像头模块(笔记本/外接)

 运行:  python ai学生.py            (图形界面)
        python ai学生.py --selftest (逻辑自检, 无窗口)
        python ai学生.py --smoke    (GUI 冒烟测试, 无窗口闪现)
        python ai学生.py --test-video "C:\videos\test.mp4"
                                    (命令行跑完整视频分析链路并生成档案)

 v2 修复要点:
   ① 数据仓库统一英文路径 C:\ai_student_data(中文路径会让 OpenCV 静默失败);
   ② 上传视频先复制到英文临时路径, 图片一律 imencode+tofile / fromfile+imdecode;
   ③ 外部 API: 300s 超时 + 3 次重试 + 密钥脱敏 + "测试连接";
   ④ 视觉模型自动判定, 不支持视觉时自动降级为"画面统计+文本"(不报错);
   ⑤ 本地与外部双通道并行分析, 进度实时回写思考区与状态栏;
    ⑥ Word 档案优先 python-docx(A4/2cm 页边距/可嵌采样帧), 缺失自动回退内置 OOXML;
    ⑦ 新增 --test-video 命令行自检; 保留 --selftest / --smoke。

 v3 核心升级(学习轨迹系统):
    ① 新增 LearningEpisode 学习事件闭环: 学习→评估→错误→纠正→再试→掌握度更新→记录;
    ② 新增 SkillState(具体技能掌握度) 与 ErrorRecord(错误/认知误区), 与 StudentState 分层;
    ③ 4380天压缩模拟 / 手动打卡 / MCTS / 自动领航 均产生结构化学习事件;
    ④ 数据仓库新增 learning_episodes.jsonl / skill_states.json / errors.jsonl /
       memory_records.jsonl, 支持启动回读与数据驱动进化;
    ⑤ GUI 新增「学习轨迹」窗口(技能掌握度 + 最近学习事件 + 高频错误堵点);
    ⑥ 界面改为 Codex 式静谧深色风格(单一强调色, 去饱和, 不花哨)。

 v4 核心升级(物理学习修炼化):
    ① 九字秘法: 删/解/秒/分/合/列/推/创/造 九式各有独立修为与段位
       (初窥/小成/大成/圆满), 点一格即"修炼一式", 复用完整学习闭环并单独记账;
    ② 榜样模型的境界体系: 启蒙境→立榜境→分科境→精进境
       (对应 0-6/6-12/12-15/15-18 岁), 修为跨过门槛时触发「突破」事件;
    ③ 统一评价标准: 把学情量化为「相当于榜样几岁的水平 + 境界 + 榜位/100」,
       可导出为数据(数据集/level_rating.json) —— 不以分数计量, 以水平计量;
    ④ 榜样 6-18 岁里程碑时间轴(ROLE_TIMELINE): 给出"已达成的节点"与"下一个目标";
    ⑤ GUI 新增「🀄 修炼 · 境界榜位 · 九字秘法」窗口(境界阶梯 + 九宫格秘法面板);
    ⑥ 高中物理模型清单(「创」式演化对象): 首批准入 22 个, 目标 108 个。

 v4.1 核心升级(教材投喂, 课本与练习驱动):
    ① 教材投喂: 把课本/练习(.pdf/.docx/.txt/.md/图片)扫成「章→节→知识点→习题」
       的知识地图(自动过滤页眉、目录、断号, 处理中文硬换行), 落盘 material_map.json;
    ② 自动学习: 空白学生体按真实课本顺序逐日学习 —— 有题就做题, 没题就精读知识点,
       全部复用 v3 的学习闭环与 v4 的九字秘法/境界榜位;
    ③ 学生视角的思考过程: 读题→划关键词→删→解/分/合/列→路线→复盘(错因/纠正/掌握度),
       实时写进思考区, 并把真实题干写进 LearningEpisode;
    ④ 视觉模型接口(预留并已可用): 图片/扫描页 → 视觉模型"看课本"转写 → 同一套流程;
       本地 Ollama 视觉或外部 OpenAI 兼容视觉接口均可, 缺失时自动降级跳过;
    ⑤ 命令行: python ai学生_v4.py --ingest "课本.pdf或文件夹" [--study 10] [--out 目录]。

 本文件为单文件自包含程序: 不依赖任何外部数据文件, 配置自动保存在
 %USERPROFILE%\.ai_student_config.json (可随时删除, 不影响运行)。
================================================================================
"""

import os
import sys
import json
import math
import time
import random
import threading
import queue
import datetime
import subprocess
import urllib.request
import urllib.error
import urllib.parse
import base64
import hashlib
import re
import shutil
import uuid
import zipfile

# ----------------------------------------------------------------- tkinter ---
import tkinter as tk
import tkinter.messagebox
from tkinter import ttk
from tkinter import font as tkfont
from collections import deque

# 打包成 exe(windowed) 时 stdout 可能仍是 GBK, 打印 emoji/中文会 UnicodeEncodeError
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 摄像头视觉模块依赖(缺失时自动降级为占位画面, 不影响主程序)
try:
    import cv2                      # noqa: E402  OpenCV(打包 exe 时内置)
    HAVE_CV2 = True
except Exception:
    cv2 = None
    HAVE_CV2 = False
try:
    from PIL import Image, ImageTk  # noqa: E402  Pillow(打包 exe 时内置)
    HAVE_PIL = True
except Exception:
    Image = ImageTk = None
    HAVE_PIL = False

try:
    import docx as _docx_pkg        # noqa: E402  python-docx(生成 Word 档案)
    HAVE_DOCX = True
except Exception:
    _docx_pkg = None
    HAVE_DOCX = False

try:                                     # 高DPI 清晰显示(Win)
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

APP_NAME = "AI学生 · 教育预测引擎"
APP_VER = "4.1.0"
CFG_PATH = os.path.join(os.path.expanduser("~"), ".ai_student_config.json")

# =============================================================== 基础工具 =====

def clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else (hi if x > hi else x)

def now_ms():
    return time.time() * 1000.0

def now_str():
    return datetime.datetime.now().strftime("%H:%M:%S")

def est_tokens(text):
    """中文为主文本的 Token 粗估。"""
    if not text:
        return 0
    return max(1, int(len(text) * 0.55) + int(sum(1 for c in text if ord(c) > 127) * 0.35))

# ======================================================= 榜样模型知识库 ========
# 对应权利要求4: 榜样模型知识库(终点), 精确到天/阶段的成长轨迹数据化建模

ROLE_MODELS = {
    "newton": {
        "key": "newton", "label": "ai牛顿 · 物理学", "emoji": "🍎",
        "subjects": ("数学", "物理"),
        "desc": "艾萨克·牛顿(Isaac Newton) 0-24岁成长模型：感知观察 -> 规则实验 -> 模型建立 -> 公理体系推理",
        "milestones": [
            (6,  "童年大量动手制作机械模型, 积累感性经验"),
            (12, "沉迷读书与实验, 建立规则化思考习惯"),
            (19, "进入剑桥, 系统学习欧氏几何与自然哲学"),
            (22, "发明流数术(微积分)雏形, 建立力学模型雏形"),
            (24, "完成光学实验与万有引力思想萌芽, 形成公理推理能力"),
        ],
    },
    "gauss": {
        "key": "gauss", "label": "ai高斯 · 数学", "emoji": "📐",
        "subjects": ("数学", "物理"),
        "desc": "卡尔·弗里德里希·高斯(Carl F. Gauss) 0-24岁成长模型：以数感与规律发现为核心的成长轨迹",
        "milestones": [
            (3,  "幼年展现惊人计算敏感度, 感知数字规律"),
            (10, "课堂上秒解1+2+...+100, 掌握等差规律建模"),
            (17, "证明二次互反律, 建立数论模型体系"),
            (20, "完成正十七边形尺规作图, 推理能力成熟"),
            (24, "系统整理数论著作《算术研究》, 形成公理化数学体系"),
        ],
    },
    "curie": {
        "key": "curie", "label": "ai居里 · 科学", "emoji": "🧪",
        "subjects": ("化学", "物理", "生物"),
        "desc": "玛丽·居里(Marie Curie) 0-24岁成长模型：实验观察与跨学科融合的成长轨迹",
        "milestones": [
            (6,  "童年博览群书, 培养敏锐观察力"),
            (16, "以金质奖章毕业, 规则学习能力突出"),
            (19, "自学物理化学, 进入实验科学领域"),
            (24, "系统研究放射现象, 建立实验-理论双驱动模型"),
        ],
    },
}

# ------------------------------------------------------- 境界体系(v4) --------
# 对应 PPT「榜样模型的境界划分」: 0-6岁想象力与专注力 → 6-12岁引入榜样模型 →
# 12-15岁选择学科、学习学科规则 → 15-18岁发展学科并比对历史科学家的进度条。
# 本引擎模拟 6-18 岁(4380天), 故「启蒙境」位于模拟区间之前, 作为起点前史保留,
# 使"实际境界"与"水平境界"可以在同一把尺子上比较。

REALMS = [
    {"key": "meng", "name": "启蒙境", "emoji": "🌱", "age": (0, 6),
     "day": (-6 * 365, 0),
     "desc": "培养想象力与专注力",
     "focus": "感知 · 专注 · 动手",
     "task": "以观察、动手、语言积累建立学习兴趣"},
    {"key": "libang", "name": "立榜境", "emoji": "🌿", "age": (6, 12),
     "day": (0, 6 * 365),
     "desc": "引入学习榜样模型(ai牛顿 / ai高斯)",
     "focus": "榜样模仿 · 规则内化",
     "task": "用榜样模型锚定目标, 把焦虑换成超越前人的动力"},
    {"key": "fenke", "name": "分科境", "emoji": "🌳", "age": (12, 15),
     "day": (6 * 365, 9 * 365),
     "desc": "选择学科方向, 学习该学科的规则",
     "focus": "学科规则 · 模型建立",
     "task": "按学科规则建立模型, 打通前置知识链条"},
    {"key": "jingjin", "name": "精进境", "emoji": "🏛", "age": (15, 18),
     "day": (9 * 365, 12 * 365),
     "desc": "发展学科专长, 与历史科学家的进度条实时比对",
     "focus": "专长发展 · 超越前人",
     "task": "对标榜样同期的记录, 用更短的时间突破"},
]

# 境內修为段位(修炼语汇: 对应 PPT「进度条/成就感体系」)
RANK_TIERS = [(0.00, "初窥"), (0.30, "小成"), (0.60, "大成"), (0.85, "圆满")]


def realm_of_day(day):
    """按学习天数取境界; 超出模拟区间时钳位到首境/末境。"""
    for r in REALMS:
        if r["day"][0] <= day < r["day"][1]:
            return r
    return REALMS[0] if day < REALMS[0]["day"][0] else REALMS[-1]


def realm_index(day):
    return REALMS.index(realm_of_day(day))


def realm_of_key(key):
    for r in REALMS:
        if r["key"] == key:
            return r
    return REALMS[0]


def tier_of(frac):
    """境界内进度(0..1) → 段位名(入门/初通/熟练/贯通)。"""
    name = RANK_TIERS[0][1]
    for lo, nm in RANK_TIERS:
        if frac >= lo:
            name = nm
    return name


def next_realm_of(day):
    idx = realm_index(day)
    return REALMS[idx + 1] if idx + 1 < len(REALMS) else None


# ------------------------------------------- 榜样 6-18 岁里程碑时间轴 --------
# 把 ROLE_MODELS 的粗里程碑细化为"可对齐到天"的时间轴, 供双时间轴比对与
# 「下一个目标」提示使用。条目: (周岁, 里程碑, 能力目标, 侧重学科)。
# 说明: 这是教学用简化里程碑, 年龄按史料近似, 只保留与学习建模相关的节点,
# 不追求传记细节的完整与精确。

ROLE_TIMELINE = {
    "newton": [
        (6,  "童年动手制作风车、水钟、日晷", "以机械模型积累感性经验", "物理"),
        (12, "沉迷读书与实验, 建立规则化思考习惯", "把观察变成可重复的规则", "物理"),
        (15, "在文法学校系统学习拉丁语与数学", "掌握语言与数学两套符号规则", "数学"),
        (17, "离开学校回家务农, 仍坚持自学与观察实验", "自学习惯稳定: 观察→记录→验证", "物理"),
        (19, "进入剑桥, 系统学习欧氏几何与自然哲学", "把规则升格为可证明的体系", "数学"),
        (22, "发明流数术(微积分)雏形, 建立力学模型雏形", "用变化率描述运动", "数学"),
        (24, "完成光学实验与万有引力思想萌芽", "形成公理推理能力", "物理"),
    ],
    "gauss": [
        (7,  "进入小学, 心算与规律发现能力远超同龄", "以数感直接发现规律", "数学"),
        (10, "课堂上秒解 1+2+…+100, 掌握等差规律建模", "把规律写成通式", "数学"),
        (12, "自学代数与几何, 开始追问公理是否可靠", "从运用规则转向质疑规则", "数学"),
        (15, "独立推导级数与数论结论", "用分析工具处理整数问题", "数学"),
        (17, "证明二次互反律, 建立数论模型体系", "把零散结论连成体系", "数学"),
        (18, "掌握高等分析与数论工具, 系统构造证明", "形成公理化数学体系雏形", "数学"),
        (20, "完成正十七边形尺规作图", "推理能力成熟, 直达构造", "数学"),
        (24, "系统整理数论著作《算术研究》", "形成完整的公理化体系", "数学"),
    ],
    "curie": [
        (6,  "童年博览群书, 培养敏锐观察力", "以阅读扩展感知范围", "综合"),
        (10, "进入寄宿学校, 成绩常年第一", "以自律维持稳定学习节奏", "综合"),
        (13, "对物理与化学实验产生浓厚兴趣", "从书本走向动手实验", "化学"),
        (16, "以金质奖章毕业, 规则学习能力突出", "把学科规则学到可迁移", "综合"),
        (18, "在受限环境里仍坚持自学实验方法", "在缺少条件时自己创造条件", "物理"),
        (19, "自学物理化学, 进入实验科学领域", "实验与理论双线并进", "化学"),
        (24, "系统研究放射现象, 建立实验-理论双驱动模型", "以实验反推理论模型", "物理"),
    ],
}

# ======================================================= 九字秘法(v4核心) =====
# 「物理学习 = 修炼」: 九个字是物理学习的九式秘法, 每式各有独立的修为(掌握度)。
# 释义取自设计原稿(PPT第30页), 未作改写; engine 动作是每式在当前引擎里的
# 落地动作(用于复用已跑通的认知生长与学习闭环机制)。
# 条目: key / 字 / 名 / 释义 / 修炼要点 / 落地动作 / 侧重维度 / 所属境界

NINE_ARTS = [
    {"key": "shan", "ch": "删", "name": "图像化拆解",
     "tip": "文字转图像, 转完一句删一句",
     "key_point": "读一句→画一笔→删一句, 只留图和数, 把题干从文字负担变成图形余量",
     "action": "jiangjie", "dims": ("PER", "MOD"), "realm": "libang"},
    {"key": "jie", "ch": "解", "name": "方程求解",
     "tip": "方程解的思维, 例如必修一的知三求二",
     "key_point": "把已知量/未知量/方程一一对应; 运动学五个量, 知三求二",
     "action": "liti", "dims": ("RUL", "REA"), "realm": "libang"},
    {"key": "miao", "ch": "秒", "name": "二级结论速判",
     "tip": "结合常见的二级结论, 秒杀适合的题",
     "key_point": "先把结论推导过一遍再记; 用时必须能说清适用条件, 否则不许秒",
     "action": "liti", "dims": ("REA", "INT"), "realm": "fenke"},
    {"key": "fen", "ch": "分", "name": "隔离受力",
     "tip": "受力分析 + 正交分解 + 隔离法(分析有几个接触点, 每一点都可能有力)",
     "key_point": "数接触点→逐点找力→画受力图→正交分解, 一步不许跳",
     "action": "liti", "dims": ("MOD", "REA"), "realm": "fenke"},
    {"key": "he", "ch": "合", "name": "整体简力",
     "tip": "整体法, 简化受力",
     "key_point": "系统内力的成对性先想清, 再决定整体还是隔离, 把受力项减到最少",
     "action": "fansi", "dims": ("MOD", "RUL"), "realm": "fenke"},
    {"key": "lie", "ch": "列", "name": "坐标列式",
     "tip": "按照坐标系列出平衡状态方程",
     "key_point": "建系→投影→逐轴列方程, 未知数与方程个数对齐后才动笔算",
     "action": "liti", "dims": ("RUL", "MOD"), "realm": "fenke"},
    {"key": "tui", "ch": "推", "name": "公式体系推导",
     "tip": "对课本的公式进行记忆编程, 以图像化的去推导出所有的公式体系",
     "key_point": "不背结论背来路: 从一个母公式推出一整片公式, 形成可自我恢复的公式体系",
     "action": "fansi", "dims": ("RUL", "REA", "INT"), "realm": "jingjin"},
    {"key": "chuang", "ch": "创", "name": "模型演化",
     "tip": "高中108个物理模型, 在脑海里演化这些模型, 进行理想化模拟",
     "key_point": "把题目归到模型上, 在脑中跑一遍理想化过程, 再回到题目条件",
     "action": "hudong", "dims": ("MOD", "INT"), "realm": "jingjin"},
    {"key": "zao", "ch": "造", "name": "动手造物",
     "tip": "动手做物理实体, 去改变世界",
     "key_point": "把模型做出来: 斜面、轨道、杠杆、电路, 用真实误差修正头脑里的理想化",
     "action": "hudong", "dims": ("PER", "INT"), "realm": "jingjin"},
]
ART_BY_KEY = {a["key"]: a for a in NINE_ARTS}
ART_BY_CH = {a["ch"]: a for a in NINE_ARTS}
ART_SEQ = [a["ch"] for a in NINE_ARTS]           # 删解秒分合列推创造
ART_SKILL_PREFIX = "秘法::"


def art_skill_id(key):
    return ART_SKILL_PREFIX + key


def art_of_skill_id(skill_id):
    """由技能ID反查九字秘法条目(非秘法则返回 None)。"""
    if not skill_id:
        return None
    key = skill_id.split(ART_SKILL_PREFIX, 1)[-1] if ART_SKILL_PREFIX in skill_id else ""
    return ART_BY_KEY.get(key)


# --------------------------------------------- 高中物理模型清单(九字「创」) ---
# 首批准入模型, 供「创」式演化练习使用; 逐步补全至设计稿所述的 108 个模型。

PHYSICS_MODELS = [
    "斜面模型", "传送带模型", "连接体模型", "板块模型", "弹簧模型",
    "轻绳轻杆模型", "平抛运动", "圆周运动临界", "竖直圆轨道", "万有引力与卫星",
    "功与能综合", "机车启动", "碰撞模型", "子弹打木块", "绳球与杆球",
    "电容器动态分析", "带电粒子电场偏转", "带电粒子磁场圆周", "电磁感应单杆",
    "电磁感应双杆", "变压器模型", "安培力平衡",
]
PHYSICS_MODEL_TARGET = 108      # 设计目标: 高中108个物理模型

# ==================================================== 教材投喂(课本与练习) =====
# 把"真正的课本与练习"喂给引擎: 扫描 → 切章/节/知识点/习题 → 空白学生体按真实
# 内容顺序逐日自动学习, 并把学习时的思考过程完整写出来。
# 支持 .txt/.md(零依赖) · .docx(解压读取, 零依赖) · .pdf(可选 pypdf)。
# 教材属于外部数据, 不写死在程序里; 解析结果落到 数据集/material_map.json。

# 图片/扫描页走视觉模型(像真人一样"看"课本); 其余格式直接读文字
MATERIAL_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff")
MATERIAL_EXT = (".txt", ".md", ".markdown", ".docx", ".pdf") + MATERIAL_IMAGE_EXT

# 章 / 节 / 栏目 / 题号 的识别规则(人教版教材与常见讲义通用)
RE_CHAPTER = re.compile(r"^\s*第\s*([一二三四五六七八九十百]+)\s*章[\s、.：:]*(.{0,34})")
RE_SECTION = re.compile(
    r"^\s*(?:第\s*([一二三四五六七八九十]+)\s*节|(\d{1,2})\s*[.．]\s*(\d{1,2}))"
    r"[\s、.：:]+([^\d]{2,26})$")          # 标题里不允许再出现数字(排除 0.02 s 这类量值)
# 只有"真正的课后练习"栏目才切题; 思考与讨论/做一做/科学漫步属于正文
RE_BLOCK = re.compile(r"^\s*(练习与应用|复习与提高|问题与练习|课后练习)\s*[（(]?\s*$")
RE_QUESTION = re.compile(r"^\s*(\d{1,2})\s*[.．、]\s*(.{8,})")
RE_PAGE_NOISE = re.compile(r"^\s*(?:\d{1,3}\s*[|｜]\s*)?高中物理[^\n]{0,14}$")
RE_FIG_ONLY = re.compile(r"^\s*图\s*\d+[-－.]\d+[^\n]{0,24}$")
# 目录行(带页码)与短标题: 目录/页眉会大量干扰, 需要专门识别
RE_TOC_LINE = re.compile(r"(?:[.．·…]{3,}|\s{3,})\s*\d{1,3}\s*$")
RE_HEAD_TAIL_NO = re.compile(r"\s*\d{1,3}\s*$")

# 物理关键词(用于审题时"划关键词"与判断题型)
PHY_KEYWORDS = (
    "速度", "加速度", "位移", "路程", "时间", "平均速度", "瞬时速度", "自由落体",
    "重力", "弹力", "摩擦力", "受力", "合力", "分力", "平衡", "牛顿", "质量", "密度",
    "压强", "浮力", "功", "功率", "机械能", "动能", "势能", "动量", "冲量",
    "圆周运动", "平抛", "斜面", "弹簧", "绳", "杆", "滑轮", "传送带", "板块",
    "电场", "电荷", "电压", "电流", "电阻", "电容", "电路", "欧姆", "磁场",
    "磁通量", "安培", "洛伦兹", "电磁感应", "感应电动势", "变压器",
    "折射", "反射", "透镜", "波长", "频率", "光子", "光电效应", "原子核", "半衰期",
    "温度", "内能", "热量", "比热容",
)
QUESTION_KINDS = (
    ("实验", ("实验", "测量", "器材", "步骤", "记录", "作图", "图像")),
    ("说明", ("说明", "解释", "为什么", "原因", "判断", "分析")),
    ("证明", ("证明", "推导", "验证")),
    ("计算", ("求", "计算", "多少", "多大", "等于", "比值")),
)


def read_text_auto(path):
    """按常见中文编码依次尝试读取文本文件。"""
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except Exception:
            continue
    return ""


def read_docx_text(path):
    """零依赖读取 .docx: docx 即 zip, 直接取 word/document.xml 的文本。"""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except Exception:
        return ""
    xml = (xml.replace("</w:p>", "\n").replace("<w:br/>", "\n")
              .replace("<w:tab/>", " "))
    return re.sub(r"<[^>]+>", "", xml)


def read_pdf_text(path, max_pages=0):
    """可选: 提取 PDF 文字(pypdf); 未安装时返回空并给出原因。"""
    try:
        from pypdf import PdfReader
    except Exception:
        return "", "缺少 pypdf(可 pip install pypdf 后重试)"
    try:
        rd = PdfReader(path)
        out = []
        for i, pg in enumerate(rd.pages):
            if max_pages and i >= max_pages:
                break
            out.append(pg.extract_text() or "")
        return "\n".join(out), ""
    except Exception as e:
        return "", str(e)


# ------------------------------------------- 视觉模型"看课本"(v4.1 接口) -----
# 设计目标: 让 ai学生 像真人一样, 直接"看"课本页面与练习照片去学习。
# 链路: 页面图片/扫描页 → 视觉模型转写(保持题号与设问) → 进入同一套切分与学习流程。
# 本地 Ollama 视觉(如 llava / qwen2.5-vl)或外部 OpenAI 兼容视觉接口均可, 缺失时自动降级为跳过。

VISION_READ_PROMPT = (
    "你在扮演一个正在读书的学生。请把这一页教材/练习的内容转写出来:\n"
    "1) 逐字转写页面上的可见文字, 公式用纯文本表示(例如 v=v0+at、F=ma);\n"
    "2) 按「章节标题 / 概念定义 / 例题 / 习题」分段, 保留原编号;\n"
    "3) 题目只转写题号与设问, 不要自己解答;\n"
    "4) 看不清的地方写 [不清], 不要编造内容。\n"
    "只输出转写结果。"
)


def render_pdf_pages(path, out_dir, dpi=120, max_pages=0):
    """把 PDF 页面渲染成 PNG, 供视觉模型"看课本"。

    优先用 poppler 的 pdftoppm(装了就能用), 否则退回抽取 PDF 内嵌图片。
    """
    imgs = []
    try:
        os.makedirs(out_dir, exist_ok=True)
    except Exception:
        return imgs
    exe = shutil.which("pdftoppm")
    if exe:
        prefix = os.path.join(out_dir, "page")
        cmd = [exe, "-r", str(int(dpi)), "-png"]
        if max_pages:
            cmd += ["-f", "1", "-l", str(int(max_pages))]
        cmd += [path, prefix]
        try:
            subprocess.run(cmd, capture_output=True, timeout=900)
            base = os.path.basename(prefix)
            imgs = [os.path.join(out_dir, fn) for fn in sorted(os.listdir(out_dir))
                    if fn.startswith(base) and fn.lower().endswith(".png")]
        except Exception:
            imgs = []
    if not imgs:                      # 退路: 抽取 PDF 内嵌图片
        try:
            from pypdf import PdfReader
            rd = PdfReader(path)
            for i, pg in enumerate(rd.pages):
                if max_pages and i >= max_pages:
                    break
                for j, im in enumerate(getattr(pg, "images", []) or []):
                    fn = os.path.join(out_dir, "embed_%03d_%d_%s"
                                      % (i, j, getattr(im, "name", "img")))
                    with open(fn, "wb") as f:
                        f.write(im.data)
                    imgs.append(fn)
        except Exception:
            pass
    return imgs


def vision_read_page(image_path, cfg=None, prompt=None):
    """用视觉模型读一页教材/练习, 返回 (转写文本, 失败原因)。"""
    cfg = cfg or {}
    b64 = b64_image(image_path)
    if not b64:
        return "", "无法读取图片"
    prompt = prompt or VISION_READ_PROMPT
    r_url = (cfg.get("remote_url") or "").strip()
    r_key = (cfg.get("remote_key") or "").strip()
    r_mod = (cfg.get("remote_model") or "").strip()
    if r_url and r_key and r_mod and vision_capable(r_mod):
        try:
            return LLMClient.remote_chat_vision(r_url, r_key, r_mod, prompt,
                                                b64, temperature=0.2), ""
        except Exception as e:
            return "", "外部视觉接口失败: %s" % e
    base = (cfg.get("local_base") or LOCAL_DEFAULT).strip()
    model = (cfg.get("local_model") or LOCAL_MODEL_DEFAULT).strip()
    if not vision_capable(model):
        return "", "当前模型不支持视觉(本地可用 llava / qwen2.5-vl 等)"
    try:
        msgs = [{"role": "user", "content": prompt}]
        return LLMClient.ollama_chat(base, model, msgs, temperature=0.2,
                                     timeout=300, image_b64=b64), ""
    except Exception as e:
        return "", "本地视觉模型失败: %s" % e


def merge_paragraphs(lines, max_len=150):
    """把硬换行的文本粘回自然段(按句末标点或长度断句)。"""
    buf, out = "", []
    for ln in lines:
        s = ln.strip()
        if not s:
            if buf:
                out.append(buf)
                buf = ""
            continue
        buf = (buf + s) if buf else s
        if len(buf) >= max_len or buf[-1:] in "。；？！":
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


class MaterialBook:
    """教材知识地图: 章 → 节 → 知识点(段落) + 习题(题干)。"""

    def __init__(self, subject="物理", title=""):
        self.subject = subject
        self.title = title
        self.files = []       # [{name, kind, chars, note}]
        self.chapters = []    # [{title, sections:[{title, points:[], questions:[(号,题干)]}]}]

    # ------------------------------------------------------------ 构建 ----
    def section(self, chap=None, sec=None):
        chap = (chap or "").strip() or None      # 空串按"沿用上一级"处理
        sec = (sec or "").strip() or None
        if not self.chapters or (chap is not None and self.chapters[-1]["title"] != chap):
            self.chapters.append({"title": chap or "（未分章）", "sections": []})
        c = self.chapters[-1]
        if not c["sections"] or (sec is not None and c["sections"][-1]["title"] != sec):
            c["sections"].append({"title": sec or "（未分节）", "points": [],
                                  "questions": []})
        return c["sections"][-1]

    def add_point(self, text, chap=None, sec=None):
        t = (text or "").strip()
        cjk = sum(1 for c in t if "\u4e00" <= c <= "\u9fff")
        if cjk >= 12 and len(re.findall(r"\d\s*[.．]", t)) < 2:   # 排除目录/标题行
            self.section(chap, sec)["points"].append(t)

    def add_question(self, text, qno="", chap=None, sec=None):
        t = (text or "").strip()
        if sum(1 for c in t if "\u4e00" <= c <= "\u9fff") >= 8:   # 排除表格/数字碎片
            self.section(chap, sec)["questions"].append([str(qno), t])

    # ------------------------------------------------------------ 查询 ----
    def flat_points(self):
        out = []
        for c in self.chapters:
            for s in c["sections"]:
                for p in s["points"]:
                    out.append((c["title"], s["title"], p))
        return out

    def flat_questions(self):
        out = []
        for c in self.chapters:
            for s in c["sections"]:
                for q in s["questions"]:
                    out.append((c["title"], s["title"], q[0], q[1]))
        return out

    def stats(self):
        n_sec = sum(len(c["sections"]) for c in self.chapters)
        pts = self.flat_points()
        qs = self.flat_questions()
        return {"chapters": len(self.chapters), "sections": n_sec,
                "points": len(pts), "questions": len(qs),
                "point_chars": sum(len(p[2]) for p in pts),
                "question_chars": sum(len(q[3]) for q in qs),
                "files": len(self.files), "subject": self.subject}

    def to_dict(self):
        return {"subject": self.subject, "title": self.title, "files": self.files,
                "chapters": self.chapters, "stats": self.stats()}

    @staticmethod
    def from_dict(d):
        b = MaterialBook(d.get("subject", "物理"), d.get("title", ""))
        b.files = d.get("files", [])
        b.chapters = d.get("chapters", [])
        return b

    def save(self, path):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, ensure_ascii=False, indent=1)
            return path
        except Exception:
            return None


class MaterialIngestor:
    """把课本/练习文件扫描成教材知识地图(章→节→知识点→习题)。"""

    def __init__(self, subject="物理", max_pdf_pages=0, vision_cfg=None,
                 use_vision=True, vision_max_pages=6):
        self.subject = subject
        self.max_pdf_pages = max_pdf_pages
        self.vision_cfg = vision_cfg or {}
        self.use_vision = use_vision
        self.vision_max_pages = vision_max_pages
        self.notes = []
        self.vision_pages = 0      # 成功"看"过的页数
        self.vision_fail = 0

    # ------------------------------------------------------------ 读文件 ----
    def read_file(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext in MATERIAL_EXT[:3]:
            return read_text_auto(path), "文本"
        if ext == ".docx":
            return read_docx_text(path), "Word"
        if ext == ".pdf":
            txt, err = read_pdf_text(path, self.max_pdf_pages)
            if err:
                self.notes.append("%s: %s" % (os.path.basename(path), err))
            if len((txt or "").strip()) < 200 and self.use_vision:
                txt2 = self.read_pdf_by_vision(path)      # 无文字层 → 用视觉看
                if txt2:
                    return txt2, "PDF(视觉)"
            return txt, "PDF"
        if ext in MATERIAL_IMAGE_EXT:
            if not self.use_vision:
                return "", "图片(未启用视觉)"
            txt, err = vision_read_page(path, self.vision_cfg)
            if err:
                self.vision_fail += 1
                self.notes.append("%s: %s" % (os.path.basename(path), err))
                return "", "图片(视觉失败)"
            self.vision_pages += 1
            return txt, "图片(视觉)"
        return "", "跳过"

    def read_pdf_by_vision(self, path):
        """扫描版 PDF: 渲染页面 → 视觉模型逐页转写(像真人翻书看)。"""
        tmp = os.path.join(os.environ.get("TEMP") or os.path.expanduser("~"),
                           "ai_student_pages",
                           re.sub(r"[^\w.-]", "_", os.path.basename(path))[:40])
        pages = render_pdf_pages(path, tmp, max_pages=self.vision_max_pages)
        if not pages:
            self.notes.append("%s: 无法渲染页面(需 poppler 的 pdftoppm, 或用有文字层的 PDF)"
                              % os.path.basename(path))
            return ""
        out = []
        for pg in pages:
            txt, err = vision_read_page(pg, self.vision_cfg)
            if err:
                self.vision_fail += 1
                self.notes.append("%s: %s" % (os.path.basename(pg), err))
                break
            self.vision_pages += 1
            out.append(txt)
        return "\n".join(out)

    def list_files(self, paths):
        out = []
        for p in paths:
            if os.path.isdir(p):
                for root, _dirs, files in os.walk(p):
                    for fn in sorted(files):
                        if os.path.splitext(fn)[1].lower() in MATERIAL_EXT:
                            out.append(os.path.join(root, fn))
            elif os.path.isfile(p) and os.path.splitext(p)[1].lower() in MATERIAL_EXT:
                out.append(p)
        return out

    # ------------------------------------------------------------ 切分 ----
    @staticmethod
    def _clean_lines(text):
        out = []
        for ln in (text or "").splitlines():
            s = ln.replace("\u3000", " ").strip()
            if not s or RE_PAGE_NOISE.match(s) or RE_FIG_ONLY.match(s):
                continue
            if RE_TOC_LINE.search(s):          # 目录行 / 带页码的页眉
                continue
            out.append(s)
        return out

    @staticmethod
    def _norm_head(s):
        """规范化标题: 去掉尾部页码与多余空白(页眉常带页码)。"""
        return RE_HEAD_TAIL_NO.sub("", (s or "").strip()).strip()

    def segment_file(self, book, path):
        text, kind = self.read_file(path)
        name = os.path.basename(path)
        if not text:
            book.files.append({"name": name, "kind": kind, "chars": 0, "note": "无文本"})
            return
        book.files.append({"name": name, "kind": kind, "chars": len(text), "note": ""})
        lines = self._clean_lines(text)
        # 有章标题的(课本): 先跳过封面/目录/编写说明; 无章标题的(练习卷/讲义): 直接进正文
        has_chap = any(RE_CHAPTER.match(s) for s in lines)
        chap = sec = None
        mode = "front" if has_chap else "body"     # front | body | exercise
        buf, qno, qno_int = [], "", 0

        def flush():
            nonlocal buf, qno
            if not buf:
                return
            if mode == "exercise" and qno:
                book.add_question(" ".join(buf), qno, chap, sec)
            elif mode == "body":
                for para in merge_paragraphs(buf):
                    if sum(1 for c in para if "\u4e00" <= c <= "\u9fff") >= 6:
                        book.add_point(para, chap, sec)
            buf, qno = [], ""

        for s in lines:
            m_ch = RE_CHAPTER.match(s)
            if m_ch:
                title = self._norm_head("第%s章 %s" % (m_ch.group(1), m_ch.group(2)))
                if chap and (title == chap or chap.startswith(title[:8])):
                    continue                        # 每页页眉重复 → 丢弃
                flush()
                chap, sec, mode = title, None, "body"
                continue
            m_se = RE_SECTION.match(s)
            if m_se:
                title = self._norm_head(m_se.group(4) or s)
                if len(title) < 2 or (sec and title == sec):
                    continue                        # 页眉重复 / 无效标题
                flush()
                sec, mode = title, "body"
                continue
            if RE_BLOCK.match(s):
                flush()
                mode, qno_int = "exercise", 0
                continue
            if mode == "front":
                continue                            # 正文之前的封面/目录/编写说明
            m_q = RE_QUESTION.match(s)
            if mode == "exercise" and m_q:
                n = int(m_q.group(1))
                if qno_int and n != qno_int + 1:
                    # 题号断了 → 说明练习块已结束(后面是正文/实验步骤), 退出做题模式
                    flush()
                    mode = "body"
                    buf.append(s)
                    continue
                flush()
                qno, qno_int, buf = m_q.group(1), n, [m_q.group(2)]
                continue
            buf.append(s)
        flush()

    def ingest(self, paths, title=""):
        book = MaterialBook(self.subject, title or "教材投喂")
        for p in self.list_files(paths):
            try:
                self.segment_file(book, p)
            except Exception as e:
                self.notes.append("%s: %s" % (os.path.basename(p), e))
        self.prune(book)
        if self.vision_pages or self.vision_fail:
            self.notes.append("视觉模型: 成功读取 %d 页, 失败 %d 页"
                              % (self.vision_pages, self.vision_fail))
        return book

    @staticmethod
    def prune(book, min_chars=400):
        """清理封面/目录/页眉造成的空壳章节: 内容过少的章与节直接丢掉。"""
        keep_ch = []
        for c in book.chapters:
            secs = []
            for s in c["sections"]:
                chars = (sum(len(p) for p in s["points"])
                         + sum(len(q[1]) for q in s["questions"]))
                if len(s["points"]) >= 4 or s["questions"] or chars >= min_chars:
                    secs.append(s)
            c["sections"] = secs
            if secs:
                keep_ch.append(c)
        book.chapters = keep_ch
        return book

# --------------------------------------------------- 6-18岁 K12 知识池 --------
# 对应权利要求2/9: 4380个数据子集按时间序列排布, 知识点构成"知识地图"

GRADES = ["小学一年级", "小学二年级", "小学三年级", "小学四年级", "小学五年级",
          "小学六年级", "初中一年级", "初中二年级", "初中三年级",
          "高中一年级", "高中二年级", "高中三年级"]

KNOWLEDGE_POOL = {
    "数学": ["数的认识与比较", "20以内加减法", "乘法口诀", "除法与余数", "四则混合运算",
            "分数与小数", "倍数与因数", "图形周长面积", "简易方程", "负数与数轴",
            "百分数与比例", "观察物体与方位", "长方体与正方体", "圆的认识",
            "有理数运算", "整式与去括号", "一元一次方程", "二元一次方程组", "不等式与不等式组",
            "平面直角坐标系", "一次函数", "三角形全等", "勾股定理", "平行四边形",
            "分式与分式方程", "二次根式", "一元二次方程", "二次函数", "相似三角形",
            "锐角三角函数", "圆与切线", "统计与概率基础", "反比例函数", "集合与逻辑用语",
            "幂函数指数函数", "对数函数", "三角函数图像性质", "平面向量", "数列与等差等比",
            "导数与单调性", "排列组合", "空间立体几何基础"],
    "物理": ["自然观察与测量", "长度时间的测量", "运动快慢描述", "声音的产生传播",
            "光的直线传播", "光的反射", "光的折射", "透镜与成像", "物态变化",
            "质量与密度", "力的作用效果", "重力弹力摩擦力", "牛顿第一定律", "二力平衡",
            "压强与液体压强", "大气压强", "浮力与阿基米德原理", "功与功率",
            "杠杆与滑轮", "机械能及其转化", "内能与比热容", "电流电路概念",
            "欧姆定律", "电功率与焦耳定律", "电与磁", "磁场对电流的作用",
            "机械运动图像", "受力分析综合", "能量守恒思想"],
    "化学": ["物质的变化与性质", "空气与氧气", "水的组成净化", "分子原子离子",
            "元素周期表初步", "化学式与化合价", "质量守恒定律", "化学方程式",
            "碳和碳的氧化物", "燃烧与灭火", "金属与金属材料", "溶液与溶解度",
            "酸碱指示剂", "酸的性质", "碱的性质", "盐与化肥", "化学与生活",
            "离子反应入门", "氧化还原入门", "化学反应速率初步"],
    "生物": ["认识生物与细胞", "显微镜使用", "植物结构层次", "光合作用与呼吸作用",
            "人体营养与消化", "血液循环系统", "人体呼吸系统", "人体泌尿系统",
            "神经调节与反射", "激素调节", "动物的运动行为", "细菌真菌病毒",
            "生物多样性", "遗传变异初步", "生态系统", "生物技术入门"],
    "语文": ["拼音与识字", "词语积累", "句子与标点", "阅读启蒙", "看图写话",
            "古诗文背诵", "记叙文阅读", "说明文阅读", "议论文阅读", "文言文入门",
            "作文结构训练", "名著导读", "现代文精读", "古诗词鉴赏", "文言文进阶",
            "散文小说阅读", "写作立意与素材", "文化常识"],
    "英语": ["字母与自然拼读", "基础词汇300", "简单句型", "日常对话", "现在进行时",
            "一般过去时", "一般将来时", "比较级最高级", "阅读入门", "书面表达基础",
            "宾语从句入门", "定语从句入门", "非谓语动词入门", "虚拟语气初步",
            "完形填空技巧", "阅读理解策略", "写作进阶", "听力策略"],
}

# =============================================================== 成长曲线 =====
# 对应权利要求8/9: L-系统/S型生长算法模拟认知发展, 双时间轴比对
# 参考代码(4380天核心/高斯模型): ideal = 5 / (1 + exp(-10*(x-0.5)))

HORIZON_DAYS = 4380.0   # 12年 x 365天  (K12, 6-18岁)


def grade_of_day(sim_day):
    """sim_day(0..4379) 对应年级下标。"""
    g = int(clamp(math.floor(sim_day / 365.0), 0, 11))
    return g


def age_of_day(sim_day):
    """6岁 + sim_day/365 → (年, 天) 显示用。"""
    total = max(0, sim_day)
    years = int(total // 365) + 6
    days = int(total % 365)
    return years, days


def age_str(sim_day):
    y, d = age_of_day(sim_day)
    return "%d岁%d天" % (y, d)


def stage_of_day(sim_day):
    """认知发展阶段(参考 4380 天核心代码的认知阶段阈值)。"""
    if sim_day < 700:
        return "感知积累期", "🌱"
    elif sim_day < 1500:
        return "规则内化期", "🌿"
    elif sim_day < 2400:
        return "模型建立期", "🌳"
    else:
        return "公理推理期", "🏛"


class GrowthCurve:
    """S型理想成长曲线: 满分 5.0(参考代码注释: 逻辑回归曲线模拟早期缓慢、
    中期爆发、后期平稳)。"""

    @staticmethod
    def ideal(sim_day, horizon=HORIZON_DAYS):
        x = clamp(sim_day / horizon, 0.0, 1.0)
        return 5.0 / (1.0 + math.exp(-10.0 * (x - 0.5)))

    @staticmethod
    def inverse(score):
        """由成长分(0..5)反解达到该水平的等效天数(双时间轴核心)。"""
        s = clamp(score, 1e-6, 5.0 - 1e-6)
        x = 0.5 - math.log(5.0 / s - 1.0) / 10.0
        return clamp(x, 0.0, 1.0) * HORIZON_DAYS

# ====================================================== 认知状态(空白学生体) ==
# 对应权利要求5: 剥离知识内容、保留认知发展规律与学习行为模式的空白学生体
# 参考代码(AlphaGo Zero迁移工程): level/attention/fatigue/thinking_speed + 教学动作

DIM_KEYS = ["PER", "RUL", "MOD", "REA", "INT"]
DIM_NAMES = {"PER": "感知力", "RUL": "规则理解", "MOD": "建模能力",
             "REA": "推理能力", "INT": "科学直觉"}
DIM_ICONS = {"PER": "👁", "RUL": "🧩", "MOD": "🧱", "REA": "⚖", "INT": "💡"}

# (id, 名称, 图标, 各维基础增益, 疲劳增量, 注意力增量)
# 增益数值按"每天一次主要学习行为"标定, 并经效率×(1-当前维)衰减, 保证渐进收敛。
ACTIONS = [
    ("jiangjie", "讲解精读", "📖", {"PER": 0.030, "RUL": 0.012}, 0.05, -0.02),
    ("liti",    "例题演练", "🧮", {"RUL": 0.030, "MOD": 0.016, "REA": 0.006}, 0.08, -0.05),
    ("fansi",   "反思总结", "🧠", {"RUL": 0.008, "MOD": 0.012, "REA": 0.020, "INT": 0.008}, 0.02, -0.02),
    ("hudong",  "互动探究", "🤝", {"PER": 0.012, "MOD": 0.022, "REA": 0.006, "INT": 0.012}, 0.05, 0.05),
    ("xiuxi",   "休息恢复", "😴", {}, -0.45, 0.12),
]
ACT_BY_ID = {a[0]: a for a in ACTIONS}

STAGE_SPEED = {"感知积累期": 1.0, "规则内化期": 1.2, "模型建立期": 1.5, "公理推理期": 2.0}


class StudentState:
    """空白学生体: 不含具体知识, 只保留认知发展规律与学习行为模式。"""

    def __init__(self):
        # 空白学生体初始态(6岁感知期, 对齐榜样曲线的起点)
        self.dims = {"PER": 0.08, "RUL": 0.02, "MOD": 0.02, "REA": 0.01, "INT": 0.01}
        self.attention = 0.85          # 注意力
        self.fatigue = 0.15            # 疲劳度 0-1
        self.retention = 1.0           # 记忆保持率
        self.thinking_speed = 1.0      # 思维速度(随认知阶段成长)

    def aggregate(self):
        return sum(self.dims.values()) / len(self.dims)

    def score5(self):
        return self.aggregate() * 5.0

    def snapshot(self):
        return [self.dims[k] for k in DIM_KEYS], self.attention, self.fatigue, \
               self.retention, self.thinking_speed

    def load_snapshot(self, snap):
        dims, self.attention, self.fatigue, self.retention, self.thinking_speed = snap
        for i, k in enumerate(DIM_KEYS):
            self.dims[k] = dims[i]

    # -- 模拟克隆(供 MCTS 推演, 不污染真实状态) --------------------------------
    def clone(self):
        s = StudentState()
        s.dims = dict(self.dims)
        s.attention, s.fatigue = self.attention, self.fatigue
        s.retention, s.thinking_speed = self.retention, self.thinking_speed
        return s

    def apply(self, action_id, difficulty, stage_name, target=1.0, weight=1.0):
        """执行一次教学动作, 返回 (效果明细, 疲劳提醒, 效率, 契合度)。
        difficulty: 知识点难度(0..1, 最近发展区: 略高于当前水平时增益最大);
        target: 榜样曲线在当天给出的维度上限(0..1), 学生只能向标尺逼近 →
        保证"以榜样成长曲线为准绳"的收敛语义;
        weight: 数据驱动层拟合出的该动作策略权重(默认1.0)。"""
        act = ACT_BY_ID[action_id]
        eff = self.attention * (1.0 - 0.55 * self.fatigue) * (0.85 + 0.15 * self.retention)
        speed = STAGE_SPEED.get(stage_name, 1.0)
        skill = self.aggregate()
        zone = math.exp(-2.6 * ((difficulty - skill) - 0.18) ** 2)   # i+1 区最优
        zone = clamp(zone, 0.25, 1.0)
        details, fatigue_note = [], False

        for dim, base in act[3].items():
            room = max(0.0, min(target, 0.995) - self.dims[dim])
            g = base * eff * speed * zone * room * weight
            old = self.dims[dim]
            self.dims[dim] = min(0.995, old + g)
            if g > 1e-4:
                details.append((dim, g))
        # 疲劳 / 注意力 / 保持率
        self.fatigue = clamp(self.fatigue + act[4])
        self.attention = clamp(self.attention + act[5])
        if act[4] > 0.03:
            self.retention = clamp(self.retention - 0.0015, 0.70, 1.0)
        if action_id == "fansi":
            self.retention = clamp(self.retention + 0.015, 0.70, 1.0)
        # 过夜恢复(每次行为跨过一天)
        self.fatigue = self.fatigue * 0.55
        self.attention = self.attention + (0.88 - self.attention) * 0.22
        if self.fatigue > 0.62:
            fatigue_note = True
        return details, fatigue_note, eff, zone

    def night_decay(self):
        self.fatigue *= 0.55
        self.attention = self.attention + (0.88 - self.attention) * 0.22


# ==================================================== 学习轨迹系统 (v3) =======
# 核心升级: 从"学生状态模拟器"升级为可记录"如何学习 / 如何犯错 / 如何纠正 /
# 掌握度如何变化"的学习轨迹系统。职责边界清晰, 与既有 StudentState 不冲突:
#   StudentState     = 学生整体状态(认知维度 / 注意力 / 疲劳 / 记忆) —— 保留
#   SkillState       = 学生对某个具体知识 / 技能的掌握状态(会/不会)
#   ErrorRecord      = 某技能上反复出现的错误 / 认知误区
#   LearningEpisode  = 一次完整学习闭环(学习→评估→错误→纠正→掌握度更新→记录)
#   MemoryRecord     = 记忆 / 遗忘事件(遗忘曲线, 以 dict 记录)

ERROR_CATALOG = [
    ("concept", "概念错误", "对核心概念理解有误", "重新讲解概念并用生活类比"),
    ("formula", "公式错误", "公式记忆或选用错误", "重新推导公式并做变式练习"),
    ("calc", "计算错误", "计算过程粗心出错", "放慢步骤、逐行验算"),
    ("unit", "单位错误", "单位换算或标注遗漏", "强调单位量纲与换算"),
    ("read", "审题错误", "未抓住题目关键条件", "圈画关键条件、复述题意"),
    ("reason", "推理错误", "逻辑推理链条断裂", "拆解为多步小问题逐步推理"),
    ("forget", "知识遗忘", "前置知识记忆消退", "回看前置知识点并间隔复习"),
    ("attention", "注意力下降", "专注不足导致出错", "短暂休息后重新集中"),
    ("fatigue", "疲劳导致", "疲劳状态下判断力下降", "安排休息恢复"),
    ("prereq", "前置知识缺失", "缺少必要的前置技能", "回到前置知识补课"),
    ("model", "建模错误", "无法把问题抽象为模型", "示范建模过程"),
    ("misunderstand", "不理解题意", "读不懂题目要求", "逐句翻译题意、举例说明"),
    ("guess", "随机猜错", "凭感觉猜测", "要求说明解题依据"),
]
ERROR_BY_ID = {e[0]: e for e in ERROR_CATALOG}


def skill_id_of(subject, topic):
    """技能稳定标识(JSON 友好, 避免中文路径问题)。"""
    return "%s::%s" % (subject, topic)


class SkillState:
    """学生对某个具体知识/技能的掌握状态(会/不会 的量化层)。
    与 StudentState(整体状态)明确分离, 二者不冲突、不重复。"""

    def __init__(self, skill_id, skill_name, subject="", chapter=""):
        self.skill_id = skill_id
        self.skill_name = skill_name
        self.subject = subject
        self.chapter = chapter
        self.mastery = 0.0
        self.confidence = 0.5
        self.attempts = 0
        self.correct_count = 0
        self.error_count = 0
        self.last_seen = None
        self.forgetting_rate = 0.02
        self.misconception_count = 0
        self.successful_retry_count = 0

    def record_attempt(self, correct, retry_correct=False):
        self.attempts += 1
        if correct:
            self.correct_count += 1
        else:
            self.error_count += 1
        if retry_correct:
            self.successful_retry_count += 1

    def apply_forgetting(self, gap_days):
        """间隔复习遗忘: 越久未见, 掌握度衰减越多(遗忘曲线近似)。"""
        if gap_days is None or gap_days <= 0:
            return
        decay = self.forgetting_rate * min(gap_days, 365) / 365.0
        self.mastery = max(0.0, self.mastery - decay)

    def update_mastery(self, delta, correct=False, retry_correct=False):
        """按评估结果更新掌握度与置信度, 并维护计数器。"""
        self.record_attempt(correct, retry_correct)
        self.mastery = clamp(self.mastery + delta, 0.0, 1.0)
        if self.attempts > 0:
            target_conf = 0.5 + 0.5 * (self.correct_count / self.attempts)
            self.confidence = clamp(self.confidence * 0.7 + target_conf * 0.3, 0.0, 1.0)

    def to_dict(self):
        return {
            "skill_id": self.skill_id, "skill_name": self.skill_name,
            "subject": self.subject, "chapter": self.chapter,
            "mastery": round(self.mastery, 4),
            "confidence": round(self.confidence, 4),
            "attempts": self.attempts, "correct_count": self.correct_count,
            "error_count": self.error_count, "last_seen": self.last_seen,
            "forgetting_rate": self.forgetting_rate,
            "misconception_count": self.misconception_count,
            "successful_retry_count": self.successful_retry_count,
        }

    @classmethod
    def from_dict(cls, d):
        s = cls(d.get("skill_id", ""), d.get("skill_name", ""),
                d.get("subject", ""), d.get("chapter", ""))
        s.mastery = clamp(float(d.get("mastery", 0.0)), 0, 1)
        s.confidence = clamp(float(d.get("confidence", 0.5)), 0, 1)
        s.attempts = int(d.get("attempts", 0))
        s.correct_count = int(d.get("correct_count", 0))
        s.error_count = int(d.get("error_count", 0))
        s.last_seen = d.get("last_seen")
        s.forgetting_rate = float(d.get("forgetting_rate", 0.02))
        s.misconception_count = int(d.get("misconception_count", 0))
        s.successful_retry_count = int(d.get("successful_retry_count", 0))
        return s


class ErrorRecord:
    """某个技能上反复出现的错误/认知误区(回答"学生为什么不会 / 卡在哪里")。"""

    def __init__(self, skill_id, error_type, error_name="",
                 misconception="", correction_method=""):
        self.skill = skill_id
        self.error_type = error_type
        self.error_name = error_name or error_type
        self.misconception = misconception
        self.first_seen = None
        self.last_seen = None
        self.count = 0
        self.corrected = False
        self.correction_method = correction_method
        self.recurrence_count = 0

    def hit(self, day):
        self.count += 1
        if self.first_seen is None:
            self.first_seen = day
        if self.last_seen is not None and day > self.last_seen:
            self.recurrence_count += 1
        self.last_seen = day

    def mark_corrected(self):
        self.corrected = True

    def key(self):
        return "%s||%s" % (self.skill, self.error_type)

    def to_dict(self):
        return {
            "skill": self.skill, "error_type": self.error_type,
            "error_name": self.error_name, "misconception": self.misconception,
            "first_seen": self.first_seen, "last_seen": self.last_seen,
            "count": self.count, "corrected": self.corrected,
            "correction_method": self.correction_method,
            "recurrence_count": self.recurrence_count,
        }

    @classmethod
    def from_dict(cls, d):
        r = cls(d.get("skill", ""), d.get("error_type", ""),
                d.get("error_name", ""), d.get("misconception", ""),
                d.get("correction_method", ""))
        r.first_seen = d.get("first_seen")
        r.last_seen = d.get("last_seen")
        r.count = int(d.get("count", 0))
        r.corrected = bool(d.get("corrected", False))
        r.recurrence_count = int(d.get("recurrence_count", 0))
        return r


class LearningEpisode:
    """一次完整学习闭环的结构化记录(可落盘 jsonl, 供大模型训练 / 分析)。"""

    FIELDS = ("day", "age", "subject", "chapter", "skill", "before_mastery",
              "learning_action", "learning_material", "question", "student_answer",
              "correct", "error_type", "misconception", "confusion", "feedback",
              "correction", "retry", "retry_correct", "after_mastery",
              "attention", "fatigue", "motivation", "retention",
              "timestamp", "episode_id")

    def __init__(self, **kw):
        for f in self.FIELDS:
            setattr(self, f, kw.get(f))

    def to_dict(self):
        return {f: getattr(self, f) for f in self.FIELDS}

    @classmethod
    def from_dict(cls, d):
        return cls(**{f: d.get(f) for f in cls.FIELDS})


# ==================================================== 教育版 MCTS 规划器 =======
# 对应权利要求2/10: MCTS+UCB 动态路径规划, 模拟推演"动作->奖励->回传",
# 奖励函数=与榜样对齐度(参考 AlphaGo Zero 迁移工程 alignment_reward)

class MCTSNode:
    __slots__ = ("state", "parent", "action", "children", "visits", "value")

    def __init__(self, state, parent=None, action=None):
        self.state = state          # StudentState 快照
        self.parent = parent
        self.action = action
        self.children = []
        self.visits = 0
        self.value = 0.0

    def ucb(self, c=1.4):
        if self.visits == 0:
            return float("inf")
        return self.value / self.visits + c * math.sqrt(
            math.log(self.parent.visits + 1) / self.visits)


class MCTSPlanner:
    """在教育仿真里做一步"模拟推演", 选择最优教学动作; 全部在克隆状态上运行,
    不修改真实学生。迭代次数自适应: 以时间预算为约束, 机器越快迭代越多。"""

    ACT_IDS = [a[0] for a in ACTIONS]

    def __init__(self, iterations=46, depth=4, time_budget_ms=70, min_iters=24):
        self.iterations = iterations
        self.depth = depth
        self.time_budget_ms = time_budget_ms
        self.min_iters = min_iters
        self.last_iters = iterations

    @staticmethod
    def _reward(st, day):
        """对齐奖励 = 能力水平 × 思维速度 × (1-|疲劳-0.3|) + 贴近理想曲线。"""
        agg = st.aggregate()
        align = agg * st.thinking_speed * (1.0 - abs(st.fatigue - 0.3))
        close = -abs(st.score5() - GrowthCurve.ideal(day)) * 0.35
        return align + close

    def decide(self, student, real_day, difficulty, stage_name, weights=None):
        t0 = now_ms()
        target = GrowthCurve.ideal(real_day) / 5.0
        root = MCTSNode(student.clone())
        root.visits = 1
        actions = self.ACT_IDS
        it = 0
        while True:
            if it >= self.min_iters and (now_ms() - t0) >= self.time_budget_ms:
                break
            if it >= 220:
                break
            it += 1
            # select
            node = root
            while node.children:
                node = max(node.children, key=lambda n: n.ucb())
            # expand: 以当前真实状态展开全部动作子节点(共享同一父状态以控规模)
            if not node.children:
                for a in actions:
                    s = student.clone()
                    w = weights.get(a, 1.0) if weights else 1.0
                    s.apply(a, difficulty, stage_name, target, w)
                    node.children.append(MCTSNode(s, node, a))
            # rollout
            leaf = random.choice(node.children)
            s = leaf.state.clone()
            for _ in range(self.depth):
                a = random.choice(actions)
                if s.fatigue > 0.75:
                    a = "xiuxi"
                w = weights.get(a, 1.0) if weights else 1.0
                s.apply(a, difficulty, stage_name, target, w)
            reward = self._reward(s, real_day)
            # backprop
            n = leaf
            while n:
                n.visits += 1
                n.value += reward
                n = n.parent
        self.last_iters = it
        # 自适应: 按本轮每迭代耗时, 把下一次迭代数收敛到时间预算内
        cost = max(0.01, (now_ms() - t0) / max(1, it))
        self.iterations = int(clamp(self.time_budget_ms / cost * 0.85, 24, 200))
        stats = sorted(((c.action, c.visits, c.value / max(1, c.visits))
                        for c in root.children),
                       key=lambda x: -x[1])
        best = stats[0][0] if stats else "jiangjie"
        return best, stats, now_ms() - t0

    @staticmethod
    def greedy_decide(student, difficulty, stage_name, day, weights=None):
        """快速启发式决策(用于大规模时间压缩模拟, 秒级跑完数千天)。"""
        if student.fatigue > 0.62:
            return "xiuxi"
        target = GrowthCurve.ideal(day) / 5.0
        eff = student.attention * (1.0 - 0.55 * student.fatigue)
        skill = student.aggregate()
        zone = math.exp(-2.6 * ((difficulty - skill) - 0.18) ** 2)
        best, best_v = "jiangjie", -1.0
        for aid in MCTSPlanner.ACT_IDS:
            act = ACT_BY_ID[aid]
            v = 0.0
            for dim, base in act[3].items():
                v += base * eff * max(0.0, target - student.dims[dim])
            v *= zone * (0.8 + 0.4 * random.random())
            if weights:
                v *= weights.get(aid, 1.0)
            if aid == "xiuxi":
                v = (student.fatigue - 0.2) * 2.0
            if v > best_v:
                best_v, best = v, aid
        return best


# ============================================================ 学生状态机 ======

class CognitiveStatus:
    """多维认知状态(对应权利要求10: 知识掌握度/认知发展度/心理匹配度)。"""

    def __init__(self, st: StudentState):
        self.st = st

    @property
    def knowledge(self):
        return self.st.aggregate()

    @property
    def cognitive(self):
        # 认知发展度: 高层能力(建模+推理+直觉)占比加权
        d = self.st.dims
        return (d["MOD"] * 0.4 + d["REA"] * 0.4 + d["INT"] * 0.2)

    @property
    def psychology(self):
        # 心理匹配度: 低疲劳 + 高注意 + 高保持 → 学习心理状态健康度
        return clamp(1.0 - self.st.fatigue * 0.5, 0, 1) * 0.5 + \
               self.st.attention * 0.3 + self.st.retention * 0.2

# ============================================================ AI学生引擎 ======

class AIStudentEngine:
    """ai学生引擎: 起点=学生初始学情(年级/姓名/状态), 终点=榜样模型知识库,
    中间路径由 MCTS/启发式动态规划; 全程产出思考日志事件流。"""

    def __init__(self, on_change=None):
        self.on_change = on_change
        self.role_key = "newton"
        self.grade_idx = 6                 # 默认: 初中一年级 (12岁起点)
        self.student_name = "小原"
        self.learn_state = "专注探究"
        self.student = StudentState()
        self.sim_day = 0                   # 引擎指导下的学习天数(打卡/模拟)
        self.history = deque(maxlen=3000)  # 思考日志事件
        self.perf_history = deque(maxlen=5000)  # (real_day, score5) 成长轨迹
        self.traj_rows = []                # 4380天逐日轨迹行(CSV 数据集)
        self.chat_mem_local = deque(maxlen=10)
        self.chat_mem_remote = deque(maxlen=10)
        self.last_plan = None
        self.topic_idx = 0
        self.auto_lesson_count = 0
        self.last_action = None
        self._finished_announced = False
        self.mcts = MCTSPlanner()                  # 自适应时间预算的路径规划器
        self.action_weights = {a[0]: 1.0 for a in ACTIONS}   # 数据驱动策略权重
        self.data_driven = False                   # 是否已从档案拟合权重
        self._t0 = None
        # ---- 学习轨迹系统状态(v3) ----
        self.skills = {}            # skill_id -> SkillState
        self.errors = {}            # error_key -> ErrorRecord
        self.episodes = []          # [LearningEpisode, ...]
        self.memory_records = []    # [dict, ...] 记忆/遗忘事件
        self._episode_flushed = 0
        self._memory_flushed = 0
        # ---- 修炼体系状态(v4): 九字秘法 + 境界/榜位 ----
        self._art_hint = None           # 当前正在修炼的秘法(结果记入该式独立修为)
        self._level_realm_seen = None   # 已到过的水平境界下标(用于触发"突破")
        # ---- 教材投喂状态(v4.1): 课本/练习驱动的自动学习 ----
        self.material = None            # MaterialBook 或 None
        self.mat_point = 0              # 知识点游标
        self.mat_question = 0           # 已做的教材题数
        self._q_seen = set()            # 已做过的题干指纹
        self._pending_question = ""     # 本轮正在做的教材题(写入 episode)

    # ------------------------------------------------------------ 基础 ----
    def role(self):
        return ROLE_MODELS[self.role_key]

    @property
    def base_days(self):
        return self.grade_idx * 365

    @property
    def allowed_exec(self):
        """从当前入学起点到 K12 顶点可执行的总学习日(4380-base)。"""
        return int(HORIZON_DAYS - self.base_days)

    @property
    def real_day(self):
        return int(min(HORIZON_DAYS - 1, self.base_days + self.sim_day))

    @property
    def remain_days(self):
        return max(0, int(self.allowed_exec - self.sim_day))

    def push_traj_row(self, action_id):
        """逐日记录一行成长轨迹(0-100岁数据轴)。"""
        try:
            subj, topic, _ = self.current_topic()
            equiv, gap, score, ideal = self.dual_timeline()
            self.traj_rows.append({
                "abs": abs_day_of(self), "age": age_str(self.real_day),
                "grade": self.grade_label(), "stage": self.stage()[0],
                "score": score, "ideal": ideal, "equiv": age_str(equiv),
                "gap": gap, "fat": round(self.student.fatigue, 4),
                "att": round(self.student.attention, 4),
                "act": ACT_BY_ID[action_id][1],
                "subj": subj, "topic": topic,
                "realm": realm_of_day(self.real_day)["name"],
                "rank": self.level_rating()["rank"],
                "dims": [round(self.student.dims[k], 4) for k in DIM_KEYS]})
            if len(self.traj_rows) > 6000:
                del self.traj_rows[0]
        except Exception:
            pass

    def emit(self, kind, msg, dur_ms=None):
        self.history.append((kind, msg, dur_ms))
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    # ---------------------------------------------------- 学年 / 知识点游标 --
    def grade_label(self):
        return GRADES[grade_of_day(self.real_day)]

    def stage(self):
        return stage_of_day(self.real_day)

    def current_subject(self):
        if self.material is not None:
            return self.material.subject
        d = self.real_day
        role = self.role()
        focus = list(role["subjects"])
        if d < 700:                       # 低龄: 基础三科为主
            seq = ["语文", "数学", "英语", "数学", "语文"]
        elif d < 2400:
            seq = focus + ["语文", "英语"] + focus
        else:
            seq = focus + focus + ["语文"]
        return seq[(d // 9) % len(seq)]

    def current_topic(self):
        if self.material is not None:
            pts = self.material.flat_points()
            if pts:
                i = int(clamp(self.mat_point, 0, len(pts) - 1))
                return self.material.subject, pts[i][2][:26], i / float(len(pts))
        subj = self.current_subject()
        pool = KNOWLEDGE_POOL[subj]
        idx = (int(self.real_day // 3) + grade_of_day(self.real_day) * 3) % len(pool)
        return subj, pool[idx], idx / float(len(pool))

    def difficulty_of_topic(self):
        if self.material is not None:
            pts = self.material.flat_points()
            if pts:
                i = int(clamp(self.mat_point, 0, len(pts) - 1))
                pos = i / float(len(pts))
                ln = len(pts[i][2])
                return float(clamp(0.30 + 0.50 * pos + min(0.15, ln / 2000.0), 0.20, 0.95))
        _, _, frac = self.current_topic()
        return 0.35 + 0.55 * frac

    def milestone_note(self, real_day):
        """榜样模型中当前所处成长里程碑描述。"""
        age_y = real_day / 365.0 + 6.0
        ms = self.role()["milestones"]
        note = None
        for a, txt in ms:
            if age_y >= a:
                note = (a, txt)
            else:
                break
        if note is None:
            return "出生 ~ 学龄前: 以感知与语言积累为主"
        return "≈%d岁: %s" % (note[0], note[1])

    # ------------------------------------------------- 境界 · 榜位(v4) ------
    def realm(self):
        """按实际年龄所处的修炼境界。"""
        return realm_of_day(self.real_day)

    def role_timeline_note(self):
        """榜样时间轴: 返回 (已达成的里程碑列表, 下一个目标 或 None)。"""
        age_y = self.real_day / 365.0 + 6.0
        tl = ROLE_TIMELINE.get(self.role_key, [])
        done, nxt = [], None
        for item in tl:
            if age_y >= item[0]:
                done.append(item)
            elif nxt is None:
                nxt = item
        return done, nxt

    def _art_skill(self, key):
        """九字秘法某一式的修为(独立技能层, 随 skill_states.json 落盘)。"""
        art = ART_BY_KEY.get(key)
        if art is None:
            return None
        sid = art_skill_id(key)
        sk = self.skills.get(sid)
        if sk is None:
            sk = SkillState(sid, "%s·%s" % (art["ch"], art["name"]), "秘法",
                            realm_of_key(art["realm"])["name"])
            self.skills[sid] = sk
        return sk

    def art_mastery(self, key):
        sk = self.skills.get(art_skill_id(key))
        return sk.mastery if sk else 0.0

    def arts_summary(self):
        """九字秘法总览: 每式的修为/段位/修炼次数。"""
        out = []
        for art in NINE_ARTS:
            sk = self.skills.get(art_skill_id(art["key"]))
            m = sk.mastery if sk else 0.0
            out.append({
                "key": art["key"], "ch": art["ch"], "name": art["name"],
                "tip": art["tip"], "key_point": art["key_point"],
                "realm_key": art["realm"],
                "realm": realm_of_key(art["realm"])["name"],
                "mastery": round(m, 4), "tier": tier_of(m),
                "uses": (sk.attempts if sk else 0),
                "ok": (sk.correct_count if sk else 0),
                "err": (sk.error_count if sk else 0),
            })
        return out

    def current_model(self):
        """「创」式当前应该演化的物理模型(按修为推进)。"""
        score = self.student.score5()
        idx = int(clamp(score / 5.0, 0.0, 1.0) * (len(PHYSICS_MODELS) - 1))
        return PHYSICS_MODELS[int(idx)]

    def level_rating(self):
        """统一评价标准(v4): 修为 → 境界 / 段位 / 榜位 / 榜样等效水平 / 九字秘法。

        对应设计原稿: 不以分数计量而以水平计量; 可量化为"榜样几岁的水平";
        以 ai学生 作为同一把尺子, 给出境界内的榜位。返回值可直接落盘/导出/喂模型。
        """
        d = int(self.real_day)
        equiv_day, gap, score, ideal = self.dual_timeline()
        cur = realm_of_day(d)
        lvl = realm_of_day(equiv_day)
        lo, hi = lvl["day"]
        pos = clamp((equiv_day - lo) / max(1.0, float(hi - lo)), 0.0, 1.0)
        cross = realm_index(equiv_day) - realm_index(d)
        if cross > 0:
            trend, tcol = "越境 %d 级" % cross, OK
        elif cross < 0:
            trend, tcol = "待追 %d 级" % (-cross), BAD
        else:
            trend, tcol = "同境", WARN
        arts = self.arts_summary()
        avg = sum(a["mastery"] for a in arts) / float(len(arts)) if arts else 0.0
        unlocked = sum(1 for a in arts
                       if realm_index(realm_of_key(a["realm"])["day"][0]) <= realm_index(equiv_day))
        done, nxt = self.role_timeline_note()
        nr = next_realm_of(d)
        return {
            "day": d, "age": age_str(d), "grade": self.grade_label(),
            "score5": round(score, 3), "ideal5": round(ideal, 3),
            "realm": cur["key"], "realm_name": cur["name"], "realm_emoji": cur["emoji"],
            "level_realm": lvl["key"], "level_realm_name": lvl["name"],
            "level_realm_emoji": lvl["emoji"],
            "tier": tier_of(pos), "rank": int(round(pos * 100)),
            "rank_pos": round(pos, 4),
            # 跨境界的全局榜位(境界下标×100 + 境界内榜位), 便于横向比较与排序
            "rank_global": realm_index(equiv_day) * 100 + int(round(pos * 100)),
            "equiv_day": round(equiv_day, 1), "equiv_age": age_str(equiv_day),
            "gap_days": int(gap), "cross": int(cross), "trend": trend,
            "role": self.role_key, "role_label": self.role()["label"],
            "focus": cur["focus"], "task": cur["task"],
            "next_realm": (nr["name"] if nr else "已出师(K12终点)"),
            "milestone_done": [t[1] for t in done[-3:]],
            "milestone_next": (nxt[1] if nxt else ""),
            "milestone_next_age": (nxt[0] if nxt else None),
            "milestone_next_goal": (nxt[2] if nxt else ""),
            "arts": arts, "arts_avg": round(avg, 4),
            "arts_unlocked": unlocked, "arts_total": len(arts),
            "model": self.current_model(),
            "model_total": PHYSICS_MODEL_TARGET,
            "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _check_breakthrough(self):
        """修为跨过境界门槛 → 触发「突破」事件(修炼语汇, 对应 PPT 的进度条成就感)。"""
        try:
            rating = self.level_rating()
            idx = REALMS.index(realm_of_key(rating["level_realm"]))
            if self._level_realm_seen is None:
                self._level_realm_seen = idx
                return
            if idx > self._level_realm_seen:
                self._level_realm_seen = idx
                nxt = REALMS[idx + 1]["name"] if idx + 1 < len(REALMS) else "出师"
                self.emit("GOAL", "🌟 突破! 修为越过「%s」→ 当前水平境界「%s%s」"
                                  "(等效 %s %s · 榜位 %d/100); 下一境: %s"
                          % (REALMS[idx - 1]["name"], rating["level_realm_emoji"],
                             rating["level_realm_name"], rating["role_label"],
                             rating["equiv_age"], rating["rank"], nxt))
        except Exception:
            pass

    def practice_art(self, key, source="九字秘法"):
        """修炼一式秘法(推进1个学习日): 复用完整学习闭环, 结果记入该式独立修为。"""
        art = ART_BY_KEY.get(key)
        if art is None:
            return None, []
        self._art_hint = key
        try:
            ev = self.perform_action(art["action"], source="%s·%s" % (source, art["ch"]))
        finally:
            self._art_hint = None
        return art, (ev or [])

    # ------------------------------------------------ 教材投喂 · 自动学习 -----
    def load_material(self, book, reset=True):
        """装载教材知识地图(课本+练习), 之后 current_topic 走真实教材内容。"""
        self.material = book
        if reset:
            self.mat_point = 0
            self.mat_question = 0
            self._q_seen = set()
        self.emit("GOAL", "📚 教材已投喂: %s | 章%d 节%d 知识点%d 练习%d题"
                  % (book.title or book.subject, book.stats()["chapters"],
                     book.stats()["sections"], book.stats()["points"],
                     book.stats()["questions"]))
        return self.material_stats()

    def material_stats(self):
        if self.material is None:
            return {}
        pts = self.material.flat_points()
        st = dict(self.material.stats())
        i = int(clamp(self.mat_point, 0, max(0, len(pts) - 1)))
        st["point_cursor"] = i
        st["chapter_now"] = pts[i][0] if pts else ""
        st["section_now"] = pts[i][1] if pts else ""
        st["questions_done"] = self.mat_question
        return st

    def current_question(self):
        """当前节尚未做过的教材题(题干); 没有则返回 ""。"""
        if self.material is None:
            return ""
        qs = self.material.flat_questions()
        if not qs:
            return ""
        pts = self.material.flat_points()
        chap = sec = ""
        if pts:
            i = int(clamp(self.mat_point, 0, len(pts) - 1))
            chap, sec = pts[i][0], pts[i][1]
        for ch, se, _qno, qt in qs:                 # 优先: 当前节
            if ch == chap and se == sec and not self._q_done(qt):
                return qt
        for _ch, _se, _qno, qt in qs:               # 退化: 任意未做题
            if not self._q_done(qt):
                return qt
        return ""

    def _q_done(self, qt):
        return (qt or "").strip()[:40] in self._q_seen

    def _art_for_question(self, qtext):
        """按题干特征挑一式最该练的秘法。"""
        t = qtext or ""
        if any(k in t for k in ("受力", "平衡", "摩擦", "斜面", "绳", "杆", "拉力",
                                "支持力", "浮力", "压强")):
            return "fen"
        if any(k in t for k in ("证明", "推导", "验证", "公式")):
            return "tui"
        if any(k in t for k in ("实验", "测量", "作图", "轨道", "模型", "传送带")):
            return "chuang"
        if any(k in t for k in ("下列说法", "正确的是", "错误的是", "判断")):
            return "miao"
        if any(k in t for k in ("求", "计算", "多少", "多大", "速度", "加速度",
                                "位移", "时间")):
            return "jie"
        return "shan"

    def _analyze_question(self, qtext):
        """审题分析: 关键词 / 题型 / 已知量 / 目标量。"""
        t = qtext or ""
        kw = [k for k in PHY_KEYWORDS if k in t][:6]
        kind = "计算"
        for name, words in QUESTION_KINDS:
            if any(w in t for w in words):
                kind = name
                break
        given = re.findall(
            r"([A-Za-z\u4e00-\u9fa5]{1,4})\s*[=＝]\s*(-?\d+(?:\.\d+)?)\s*"
            r"([A-Za-z%°℃/²³·]{0,4})", t)
        asked = re.findall(r"(?:求|计算|问|探究)[:：]?\s*([^。？?；;]{2,26})", t)
        return {"kind": kind, "kw": kw, "given": given, "asked": asked}

    def material_think_chain(self, qtext):
        """一道题的思考过程(学生视角): 读题 → 删 → 解/分/合/列 → 路线。"""
        a = self._analyze_question(qtext)
        art_key = self._art_for_question(qtext)
        stage, icon = self.stage()
        head = (qtext or "").strip().replace("\n", " ")
        ev = [("SENSE", "📖 读题(第%d个学习日 · %s%s): %s"
               % (self.sim_day + 1, icon, stage,
                  head[:70] + ("…" if len(head) > 70 else "")))]
        if a["kw"]:
            ev.append(("SENSE", "🔎 划关键词: %s | 初判题型: %s | 该练的字: %s"
                       % ("、".join(a["kw"]), a["kind"],
                          ART_BY_KEY[art_key]["ch"])))
        ev.append(("ACT", "🀄 删: 把题干一句一句转成图与量, 转完的句子从脑子里删掉"
                   + ("; 抄出已知: " + ", ".join("%s=%s%s" % (g[0], g[1], g[2])
                                                for g in a["given"][:4])
                      if a["given"] else "")))
        if a["asked"]:
            ev.append(("PLAN", "🎯 要问的是: %s" % "；".join(a["asked"][:2])))
        arts = [art_key]
        if a["kind"] == "计算":
            arts += ["jie", "lie"]
        elif a["kind"] == "实验":
            arts += ["chuang", "lie"]
        elif a["kind"] in ("说明", "证明"):
            arts += ["tui", "miao"]
        else:
            arts += ["jie", "lie"]
        for k in dict.fromkeys(arts):
            if k == art_key:
                continue
            ev.append(("CURVE", "🀄 顺手过一遍「%s·%s」: %s"
                       % (ART_BY_KEY[k]["ch"], ART_BY_KEY[k]["name"],
                          ART_BY_KEY[k]["key_point"][:44])))
        ev.append(("PLAN", "🧭 本题路线: %s → 动笔"
                   % "→".join(ART_BY_KEY[k]["ch"] for k in dict.fromkeys(arts))))
        return ev

    def material_read_chain(self, topic):
        """精读一个知识点时的思考过程。"""
        st, icon = self.stage()
        tp = (topic or "").replace("\n", " ")
        return [
            ("SENSE", "📖 精读知识点(第%d个学习日 · %s%s): %s"
             % (self.sim_day + 1, icon, st, tp[:60])),
            ("ACT", "✏ 划线: 先找定义句与条件句(「当…时」「在…条件下」)"),
            ("ACT", "❓ 自问: 这个结论是从哪一步推出来的? 换个条件还成立吗?"),
            ("ACT", "🀄 推: 从母公式把它推一遍, 不背结论背来路"),
            ("CURVE", "🗺 归位: 挂到已有知识上(当前模型: %s)" % self.current_model()),
        ]

    def material_review_events(self, ep):
        """做完题后的复盘: 对/错 → 错因 → 纠正 → 掌握度与修为。"""
        if ep is None:
            return []
        ev = []
        if ep.correct:
            ev.append(("CURVE", "✓ 做对了: 「%s」掌握 %.0f%%→%.0f%%"
                       % ((ep.skill or "")[:20], (ep.before_mastery or 0) * 100,
                          (ep.after_mastery or 0) * 100)))
        else:
            ev.append(("TIP", "✗ 卡住了: %s —— %s"
                       % (ep.error_type or "错误", (ep.misconception or "")[:56])))
            if ep.correction:
                ev.append(("ACT", "🔁 纠正: %s" % ep.correction[:56]))
            if ep.retry_correct:
                ev.append(("CURVE", "✓ 重试后做出来了: 掌握 %.0f%%→%.0f%%"
                           % ((ep.before_mastery or 0) * 100,
                              (ep.after_mastery or 0) * 100)))
            else:
                ev.append(("TIP", "⏳ 这道还没通: 记下这个坎, 明天用「解」和「列」再练"))
        r = self.level_rating()
        ev.append(("STAGE", "📈 修为 %.2f/5 · %s%s·%s · 榜位 %d/100 · 等效 %s %s"
                   % (r["score5"], r["level_realm_emoji"], r["level_realm_name"],
                      r["tier"], r["rank"], r["role_label"], r["equiv_age"])))
        return ev

    def study_material_day(self, source="📚教材自动学习"):
        """教材驱动的一个学习日: 有题就做题, 没题就精读下一个知识点。

        返回这一天的完整思考事件列表(同时已写入思考日志与学习轨迹)。
        """
        if self.material is None:
            ev = [("TIP", "⚠ 还没投喂教材: 打开「📚 教材投喂 · 自动学习」选择课本/练习文件夹")]
            for e in ev:
                self.emit(*e)
            return ev
        if self.sim_day >= self.allowed_exec:
            self.emit("GOAL", "🏁 本学段的学习日已用完, 可切换年级或重置进度后继续")
            return []
        q = self.current_question()
        ev, act_ev = [], []
        if q:
            pre = self.material_think_chain(q)
            art_key = self._art_for_question(q)
            self._pending_question = q
            try:
                _art, act_ev = self.practice_art(art_key, source=source)
            finally:
                self._pending_question = ""
            self._q_seen.add(q.strip()[:40])
            self.mat_question += 1
        else:
            pre = self.material_read_chain(self.current_topic()[1])
            _art, act_ev = self.practice_art("shan", source=source)
            self.mat_point += 1
        for e in pre:
            self.emit(*e)
        post = self.material_review_events(self.episodes[-1] if self.episodes else None)
        for e in post:
            self.emit(*e)
        ev = pre + list(act_ev or []) + post
        return ev

    # ------------------------------------------------------ 双时间轴比对 ----
    def dual_timeline(self):
        """返回 (等效榜样天数, 超前/落后天数, 学生分5, 理想分5)。"""
        score = self.student.score5()
        ideal = GrowthCurve.ideal(self.real_day)
        equiv_day = min(GrowthCurve.inverse(score), HORIZON_DAYS - 1)
        gap_days = int(round(equiv_day - self.real_day))
        return equiv_day, gap_days, score, ideal

    def gap_status(self):
        _, gap, score, ideal = self.dual_timeline()
        if score >= ideal * 0.998 and gap >= 0:
            return "超前", OK
        if gap < -45:
            return "落后", BAD
        return "跟跑", WARN

    # -------------------------------------------------- 数据驱动层: 拟合 ----
    def fit_from_rows(self, rows):
        """从历史档案(逐日轨迹)拟合各教学动作的实际效果权重 → 数据驱动进化。
        逻辑: 统计相邻两天成长分增量按动作归因, 与全局均值比较后缩放为权重。"""
        try:
            rows = [r for r in rows if r.get("score") is not None]
            if len(rows) < 40:
                return 0
            label2id = {a[1]: a[0] for a in ACTIONS}
            per_act = {a[0]: [] for a in ACTIONS}
            for i in range(len(rows) - 1):
                try:
                    d = float(rows[i + 1]["score"]) - float(rows[i]["score"])
                    a = label2id.get(rows[i].get("act") or "")
                    if a in per_act:
                        per_act[a].append(d)
                except Exception:
                    continue
            means = {}
            for a, vals in per_act.items():
                means[a] = sum(vals) / len(vals) if vals else None
            have = [v for v in means.values() if v is not None]
            if not have:
                return 0
            gmean = sum(have) / len(have)
            new_w = {}
            for a, v in means.items():
                if v is None:
                    new_w[a] = 1.0
                    continue
                # 效果高于全局均值的动作获得更大权重(0.75~1.25), 平滑更新
                raw = 1.0 + (v - gmean) * 30.0
                new_w[a] = clamp(raw, 0.75, 1.25)
            old = self.action_weights
            for a in new_w:
                self.action_weights[a] = old[a] * 0.4 + new_w[a] * 0.6
            self.data_driven = True
            return len(rows)
        except Exception:
            return 0

    # ------------------------------------------------------ 学习行为执行 ----
    def perform_action(self, action_id, source="手动打卡", note=True):
        """真实执行一次教学动作(推进1个学习日), 返回思考事件列表。"""
        if self.sim_day >= self.allowed_exec:
            if not self._finished_announced:
                self._finished_announced = True
                self.emit("GOAL", "🏁 全部K12学习日(共%d天)已执行完毕! 空白学生体已长成, "
                                 "可切换榜样模型/年级继续探索。" % self.allowed_exec)
            return
        subj, topic, _ = self.current_topic()
        diff = self.difficulty_of_topic()
        stage, icon = self.stage()
        target = GrowthCurve.ideal(self.real_day) / 5.0
        w = self.action_weights.get(action_id, 1.0)
        details, tired, eff, zone = self.student.apply(action_id, diff, stage,
                                                       target, w)
        act = ACT_BY_ID[action_id]
        self.topic_idx += 1
        self.sim_day += 1
        self.auto_lesson_count += 1
        self.last_action = action_id
        self.perf_history.append((self.real_day, round(self.student.score5(), 4)))
        self.push_traj_row(action_id)
        ev = []
        ev.append(("SENSE", "👁 感知: %s, 目标知识点「%s·%s」(难度%.2f), 专注%.0f%% 疲劳%.0f%%"
                   % (subj, subj, topic, diff, self.student.attention * 100,
                      self.student.fatigue * 100)))
        ev.append(("ACT", "%s 执行「%s%s」 吸收效率×%.2f, 最近发展区契合×%.2f"
                   % (icon, act[1], act[1], eff, zone)))
        gain_txt = ", ".join("「%s」+%.3f" % (DIM_NAMES[k], g) for k, g in details)
        ev.append(("CURVE", "📈 生长: %s" % (gain_txt if gain_txt else "身心恢复, 疲劳缓解")))
        ev.append(("STAGE", "🪜 阶段: %s%s | 第%d个学习日(剩余%d天) | 年级:%s"
                   % (icon, stage, self.sim_day, self.remain_days, self.grade_label())))
        if tired:
            ev.append(("TIP", "💡 纠偏提示: 疲劳偏高, 榜样模型建议先「休息恢复」再继续, 避免无效学习。"))
        if note:
            for e in ev:
                self.emit(*e)
        self._assess_and_record(action_id, quiet=not note)
        self._check_breakthrough()
        return ev

    # ------------------------------------------------------ 学习轨迹闭环(v3) --
    def get_or_create_skill(self, subject=None, topic=None, chapter=None):
        """按学科+知识点取得(或创建)一个具体技能的掌握状态。"""
        subject = subject or self.current_subject()
        if topic is None:
            _, topic, _ = self.current_topic()
        sid = skill_id_of(subject, topic)
        sk = self.skills.get(sid)
        if sk is None:
            sk = SkillState(sid, topic, subject, chapter or self.grade_label())
            self.skills[sid] = sk
        return sk

    def _pick_error(self, skill, diff):
        """按技能掌握度与学生状态, 从错误目录中挑一个'最可能'的错误类型。"""
        low = skill.mastery < 0.30
        tired = self.student.fatigue > 0.60
        cand = []
        for eid, name, mis, cor in ERROR_CATALOG:
            w = 1.0
            if tired and eid in ("fatigue", "attention"):
                w += 2.0
            if low and eid in ("prereq", "concept", "misunderstand", "forget"):
                w += 1.5
            if not low and eid in ("calc", "unit", "read", "model", "reason", "guess"):
                w += 1.0
            cand.append((w, eid, name, mis, cor))
        total = sum(w for w, *_ in cand)
        r = random.random() * total
        acc = 0.0
        for w, eid, name, mis, cor in cand:
            acc += w
            if r <= acc:
                return eid, name, mis, cor
        return cand[-1][1], cand[-1][2], cand[-1][3], cand[-1][4]

    def _record_error(self, skill, error_id, error_name, misconception, correction):
        key = "%s||%s" % (skill.skill_id, error_id)
        rec = self.errors.get(key)
        if rec is None:
            rec = ErrorRecord(skill.skill_id, error_id, error_name,
                              misconception, correction)
            self.errors[key] = rec
        rec.hit(self.sim_day)
        skill.misconception_count += 1

    def _skill_gain(self, action_id, skill, diff, correct, retry_correct):
        """由 学习行为 + 学生状态 + 评估结果 共同决定技能掌握度变化。
        (合理模拟机制; 接口保留, 未来可替换为真实轨迹数据训练的模型)"""
        base = {"jiangjie": 0.06, "liti": 0.10, "fansi": 0.04,
                "hudong": 0.08, "xiuxi": 0.0}[action_id]
        eff = self.student.attention * (1.0 - 0.5 * self.student.fatigue)
        zone = clamp(math.exp(-2.6 * ((diff - skill.mastery) - 0.18) ** 2), 0.25, 1.0)
        gain = base * eff * zone * (1.0 - skill.mastery)
        if correct:
            pass
        elif retry_correct:
            gain *= 0.55
        else:
            gain *= 0.25
        return gain

    def _memory_record(self, skill):
        return {"episode_ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "skill": skill.skill_id, "mastery": round(skill.mastery, 4),
                "retention": round(self.student.retention, 4), "day": self.sim_day,
                "forgetting_rate": skill.forgetting_rate}

    def _assess_and_record(self, action_id, quiet=False):
        """在已执行一次教学动作后, 完成『评估→错误→纠正→再试→掌握度更新→记录』
        学习闭环, 生成一条 LearningEpisode。返回 episode 或 None。"""
        try:
            subject, topic, _ = self.current_topic()
            skill = self.get_or_create_skill(subject, topic)
            if skill.last_seen is not None and self.sim_day > skill.last_seen:
                skill.apply_forgetting(self.sim_day - skill.last_seen)
            before = skill.mastery
            diff = self.difficulty_of_topic()
            act = ACT_BY_ID[action_id]
            rest = (action_id == "xiuxi")
            correct = None
            error_id = error_name = misconception = correction = ""
            confusion = feedback = ""
            question = student_answer = ""
            retry = retry_correct = False
            if not rest:
                question = "【%s·%s】请完成「%s」的练习(难度 %.2f)" % (
                    subject, skill.chapter, topic, diff)
                if self._pending_question:      # 教材投喂: 记录真实题目
                    qt = self._pending_question.strip().replace("\n", " ")
                    question = "【教材题】%s" % (qt[:170] + ("…" if len(qt) > 170 else ""))
                p = skill.mastery * self.student.attention * (1.0 - 0.45 * self.student.fatigue)
                p = clamp(p, 0.04, 0.97)
                correct = random.random() < p
                if correct:
                    student_answer = "作答正确(模拟): 已掌握「%s」的解法" % topic
                    feedback = "反馈: 解答正确, 强化并进入下一难度"
                else:
                    error_id, error_name, misconception, correction = self._pick_error(skill, diff)
                    self._record_error(skill, error_id, error_name, misconception, correction)
                    confusion = misconception
                    feedback = "反馈: 发现错误「%s」" % error_name
                    student_answer = "作答错误(模拟): %s" % misconception
                    retry = True
                    p2 = clamp((skill.mastery + 0.25) * self.student.attention
                               * (1.0 - 0.35 * self.student.fatigue), 0.10, 0.98)
                    retry_correct = random.random() < p2
                gain = self._skill_gain(action_id, skill, diff, correct, retry_correct)
                skill.update_mastery(gain, correct=correct, retry_correct=retry_correct)
                if self._art_hint:                    # 同步记入九字秘法的独立修为
                    art = ART_BY_KEY.get(self._art_hint)
                    a_sk = self._art_skill(self._art_hint) if art else None
                    if art and a_sk is not None:
                        a_before = a_sk.mastery
                        a_gain = self._skill_gain(art["action"], a_sk, diff,
                                                  correct, retry_correct)
                        a_sk.update_mastery(a_gain, correct=correct,
                                            retry_correct=retry_correct)
                        a_sk.last_seen = self.sim_day
                        self.memory_records.append(self._memory_record(a_sk))
                        if not quiet:
                            mark = "✓" if correct else ("✓重试" if retry_correct else "✗")
                            self.emit("PLAN", "🀄 秘法「%s·%s」修炼: %s 修为 %.0f%%→%.0f%% (%s)"
                                      % (art["ch"], art["name"], mark, a_before * 100,
                                         a_sk.mastery * 100, tier_of(a_sk.mastery)))
            else:
                student_answer = "(休息恢复, 无测评)"
                question = "(休息恢复)"
            skill.last_seen = self.sim_day
            motivation = clamp(self.student.attention * (1.0 - 0.4 * self.student.fatigue)
                               * (1.0 + STATE_EFFECT.get(self.learn_state, 0.0)), 0, 1)
            material_label = act[1]
            if self._art_hint and ART_BY_KEY.get(self._art_hint):
                material_label = "秘法·%s | %s" % (ART_BY_KEY[self._art_hint]["ch"], act[1])
            if self._pending_question:
                material_label += " | 教材题"
            ep = LearningEpisode(
                day=self.sim_day, age=round(6.0 + self.real_day / 365.0, 3),
                subject=subject, chapter=skill.chapter, skill=topic,
                before_mastery=round(before, 4), learning_action=action_id,
                learning_material=material_label, question=question,
                student_answer=student_answer, correct=correct, error_type=error_id,
                misconception=misconception, confusion=confusion, feedback=feedback,
                correction=correction, retry=retry, retry_correct=retry_correct,
                after_mastery=round(skill.mastery, 4),
                attention=round(self.student.attention, 4),
                fatigue=round(self.student.fatigue, 4),
                motivation=round(motivation, 4),
                retention=round(self.student.retention, 4),
                timestamp=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                episode_id=uuid.uuid4().hex)
            self.episodes.append(ep)
            self.memory_records.append(self._memory_record(skill))
            if not quiet:
                if rest:
                    self.emit("SENSE", "🧭 学习轨迹: 「%s」休息恢复, 掌握度保持 %.0f%%"
                              % (topic, skill.mastery * 100))
                else:
                    status = "✓正确" if correct else ("✓重试后正确" if retry_correct else "✗仍错误")
                    self.emit("SENSE", "🧭 学习轨迹: 「%s」%s %s %.0f%%→%.0f%%"
                              % (topic, act[1], status, before * 100, skill.mastery * 100))
            return ep
        except Exception:
            return None

    def trajectory_summary(self, n=20):
        """最近学习事件的文本摘要(供 GUI 展示)。"""
        lines = []
        for ep in reversed(self.episodes[-n:]):
            tag = ("✓" if ep.correct is True else ("✗" if ep.correct is False else "—"))
            line = "[第%d天] %s·%s | %s%s | 掌握 %.0f%%→%.0f%%" % (
                ep.day, ep.subject, ep.skill, ep.learning_material, tag,
                (ep.before_mastery or 0) * 100, (ep.after_mastery or 0) * 100)
            if ep.correct is False:
                line += " | 错误:%s" % (ep.error_type or "")
                if ep.retry_correct:
                    line += " | 重试后正确"
            lines.append(line)
        return lines


    # ------------------------------------------------------ MCTS 规划建议 ----
    def plan_mcts(self):
        stage, _ = self.stage()
        best, stats, ms = self.mcts.decide(
            self.student, self.real_day, self.difficulty_of_topic(), stage,
            weights=self.action_weights)
        subj, topic, _ = self.current_topic()
        rows = []
        rows.append(("PLAN", "🧭 路径规划(MCTS×%d迭代·自适应时间预算%dms, %.0fms): 在「%s·%s」节点扩展%d个教学动作分支, UCB回溯"
                     % (self.mcts.last_iters, self.mcts.time_budget_ms, ms,
                        subj, topic, len(stats))))
        detail = ", ".join("「%s」访问%d次/均值%.3f" % (ACT_BY_ID[a][1], v, q)
                           for a, v, q in stats)
        rows.append(("MCTS", "🌲 决策树: %s" % detail))
        if self.data_driven:
            _order = {a[0]: i for i, a in enumerate(ACTIONS)}
            rows.append(("STATUS", "🧬 数据驱动权重: %s" % ", ".join(
                "%s×%.2f" % (ACT_BY_ID[a][1], w)
                for a, w in sorted(self.action_weights.items(),
                                   key=lambda kv: _order[kv[0]]))))
        _, gap, score, ideal = self.dual_timeline()
        rows.append(("GOAL", "🎯 榜样比对: 学生成长分%.2f/5 vs %s同龄理想%.2f/5 → %s %d天"
                     % (score, self.role()["label"], ideal, self.gap_status()[0], abs(gap))))
        rows.append(("PLAN", "✅ 决策: 推荐动作「%s%s」, 下一知识锚点: %s·%s"
                     % (ACT_BY_ID[best][2], ACT_BY_ID[best][1], subj, topic)))
        for e in rows:
            self.emit(*e)
        self.last_plan = (best, subj, topic)
        return best

    # ---------------------------------------------------- 时间压缩模拟 ------
    def simulate_days(self, total_days, chunk=24, sink=None, stop_flag=None):
        """把 total_days 天的学习过程压缩到秒级跑完(对应专利: 时间压缩算法 /
        几分钟模拟十几年的有效性验证)。sink: 每推进 chunk 天回调一批事件。"""
        t0 = now_ms()
        done, fatigue_hits, rest_used = 0, 0, 0
        completed = False
        while done < total_days and not (stop_flag and stop_flag.is_set()):
            if self.sim_day >= self.allowed_exec:
                completed = True
                break
            batch = []
            for _ in range(chunk):
                if self.sim_day >= self.allowed_exec:
                    completed = True
                    break
                stage, _ = self.stage()
                diff = self.difficulty_of_topic()
                aid = MCTSPlanner.greedy_decide(self.student, diff, stage,
                                                self.real_day,
                                                self.action_weights)
                target = GrowthCurve.ideal(self.real_day) / 5.0
                w = self.action_weights.get(aid, 1.0)
                details, tired, _, _ = self.student.apply(aid, diff, stage,
                                                          target, w)
                self.topic_idx += 1
                self.sim_day += 1
                self.last_action = aid
                self.perf_history.append((self.real_day, round(self.student.score5(), 4)))
                self.push_traj_row(aid)
                self._assess_and_record(aid, quiet=True)
                done += 1
                if self.sim_day == self.allowed_exec:
                    self.emit("GOAL", "🏁 时间压缩: 全部%d个K12学习日执行完毕, 空白学生体长成!" % self.allowed_exec)
                if tired:
                    fatigue_hits += 1
                if aid == "xiuxi":
                    rest_used += 1
                if done == 1 or done % 50 == 0 or done == total_days:
                    act = ACT_BY_ID[aid]
                    gtxt = ", ".join("%s+%.3f" % (DIM_NAMES[k], g) for k, g in details[:3])
                    batch.append(("CURVE", "📈 压缩模拟 第%d天: %s「%s」(疲劳%.0f%% 专注%.0f%%) %s"
                                  % (done, act[2], act[1], self.student.fatigue * 100,
                                     self.student.attention * 100, gtxt)))
            if batch and sink:
                try:
                    sink(batch)
                except Exception:
                    pass
        ms = now_ms() - t0
        self.emit("SYSTEM", "⚙ 时间压缩算法: %d天学习过程 %.0fms 模拟完毕 (每毫秒≈%d天), "
                  "休息干预%d次, 疲劳告警%d次%s"
                  % (done, ms, max(1, int(done / max(1, ms))), rest_used, fatigue_hits,
                     " | ✅ 路径有效性验证: 终点可达" if completed else ""))
        return done

    # ------------------------------------------------------- 提示语构建 -----
    def role_facts(self):
        return "\n".join("  · %s" % t for _, t in self.role()["milestones"])

    def persona(self):
        stage, icon = self.stage()
        subj, topic, _ = self.current_topic()
        equiv_day, gap, score, ideal = self.dual_timeline()
        ey, ed = age_of_day(equiv_day)
        r = self.level_rating()
        return {
            "student": "%s·%s·%s" % (self.student_name, GRADES[grade_of_day(self.real_day)],
                                     self.learn_state),
            "state": "认知阶段:%s%s | 年龄:%s | 成长分:%.2f/5.0 | 疲劳:%.0f%% 专注:%.0f%%"
                     % (icon, stage, age_str(self.real_day), score,
                        self.student.fatigue * 100, self.student.attention * 100),
            "role": "榜样模型:%s —— 你的等效水平≈榜样 %s (%s%d天); 当前任务知识点:「%s·%s」"
                    % (self.role()["label"], age_str(equiv_day), self.gap_status()[0], abs(gap),
                       subj, topic),
            "cultivate": "修炼定位: 实际境界 %s%s / 水平境界 %s%s · %s · 榜位 %d/100 · "
                         "九字秘法平均修为 %.0f%%(%d/%d式已解锁) · 当前应演化的物理模型「%s」"
                         % (r["realm_emoji"], r["realm_name"],
                            r["level_realm_emoji"], r["level_realm_name"],
                            r["trend"], r["rank"], r["arts_avg"] * 100,
                            r["arts_unlocked"], r["arts_total"], r["model"]),
        }

    def build_system_prompt(self):
        p = self.persona()
        return (
            "你是「AI学生」教育预测引擎的成长导师。学生信息如下:\n"
            "- 学生: %(student)s\n"
            "- 实时学情: %(state)s\n"
            "- 路径比对: %(role)s\n"
            "- 修炼定位: %(cultivate)s\n"
            "榜样成长里程碑: \n%(facts)s\n\n"
            "教学法要求(专利启发式/项目式设计):\n"
            "1. 用苏格拉底式提问引导, 先给思路与拆解步骤, 不直接倾倒整题答案;\n"
            "2. 结合学生当前认知阶段与学习状态调整讲解深度;\n"
            "3. 学生焦虑时先共情(可引用其与榜样的差距给予鼓励), 再给最近发展区内的小任务;\n"
            "4. 物理题一律按九字秘法组织思路: 删(文字转图像)→解(知三求二)→"
            "分(隔离受力)→合(整体简力)→列(坐标列式)→秒(二级结论); 需要时用推(公式体系)、"
            "创(模型演化)、造(动手造物); 讲完要指出学生这一题练的是哪几个字;\n"
            "5. 跨学科联系(如物理规律->数学工具->生活现象), 回答控制在400字内, 中文。"
            % {"facts": self.role_facts(), **p}
        )

    def topic_hint_text(self):
        subj, topic, _ = self.current_topic()
        return "%s·%s" % (subj, topic)

# ======================================================= 配置持久化(轻量) =====

def cfg_load(path=CFG_PATH):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def cfg_save(data, path=CFG_PATH):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ============================================================ 界面主题 ========
# 风格: Codex 式静谧深色界面 — 单一强调色 + 大面积中性灰, 去饱和、不花哨,
# 色彩仅用于"交互/主信息"与极简的状态区分, 信息层级靠留白、灰阶与字号。
BG       = "#0E1117"
PANEL    = "#161A22"
PANEL2   = "#12161D"
EDGE     = "#252B36"
TXT      = "#E8EAEE"
SUB      = "#8B919D"
ACC      = "#7A8CFF"      # 单一强调色(静谧靛蓝)
OK       = "#7E9A88"      # 低调绿灰
WARN     = "#A89A72"      # 低调沙金
BAD      = "#A98383"      # 低调砖红
VIOLET   = "#8A93B8"      # 低调灰蓝(等效榜样等中性标记)
INPUT_BG = "#10141B"
CHIP_BG  = "#1B2029"
LOG_BG   = "#0D1117"
FONT     = "Microsoft YaHei UI"
THINK_COLORS = {
    "SYS":   SUB, "SENSE": "#9AA6B8", "ACT": "#A2ADBD", "CURVE": "#8F9AAC",
    "STAGE": "#8A95A8", "PLAN": "#A6B1C1", "MCTS": "#939FAF", "GOAL": ACC,
    "TIP":   "#B3BDCB", "MODEL": "#9CA8B8", "CAM": "#8993A4", "STATUS": "#96A1B1",
}


def hex_rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(h1, h2, t):
    a, b = hex_rgb(h1), hex_rgb(h2)
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class RoundedRect:
    """在 canvas 上绘制圆角矩形 / 圆角渐变条 / 圆点。"""

    @staticmethod
    def poly(cv, x0, y0, x1, y1, r, **kw):
        pts = []
        r = max(0, min(r, (x1 - x0) / 2.0, (y1 - y0) / 2.0))
        for px, py in ((x0 + r, y0), (x1 - r, y0), (x1, y0), (x1, y0 + r),
                       (x1, y1 - r), (x1, y1), (x1 - r, y1), (x0 + r, y1),
                       (x0, y1), (x0, y1 - r), (x0, y0 + r), (x0, y0)):
            pts += [px, py]
        return cv.create_polygon(pts, smooth=True, **kw)

    @staticmethod
    def rect(cv, x0, y0, x1, y1, r, **kw):
        RoundedRect.poly(cv, x0, y0, x1, y1, r, **kw)

    @staticmethod
    def bar(cv, x0, y0, x1, y1, r, frac, color, bg=EDGE, border=None):
        """进度条(支持圆角): frac 0..1, 平滑渐变充填。"""
        RoundedRect.rect(cv, x0, y0, x1, y1, r, fill=bg, outline=bg)
        w = (x1 - x0) * clamp(frac, 0.0, 1.0)
        if w < r * 2 and w > 0:
            RoundedRect.rect(cv, x0, y0, x0 + w, y1, r if w >= r else w / 2.0,
                             fill=color, outline=color)
        elif w > 0:
            c0 = mix(color, "#FFFFFF", 0.12)
            RoundedRect.rect(cv, x0, y0, x0 + w, y1, r, fill=c0, outline=c0)
        if border:
            RoundedRect.rect(cv, x0, y0, x1, y1, r, outline=border, width=1)

    @staticmethod
    def dot(cv, cx, cy, rr, color, outline=None):
        cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=color,
                       outline=outline or color)


class ChatLog(tk.Text):
    """聊天记录区(带标签着色、自动滚动、清除)。"""

    def __init__(self, master, height=8, **kw):
        super().__init__(master, height=height, wrap="word", state="disabled",
                         bg=LOG_BG, fg=TXT, insertbackground=ACC,
                         relief="flat", bd=0, padx=12, pady=10,
                         font=(FONT, 10), spacing1=2, spacing3=4, **kw)
        for t in ("user", "ai", "err", "sys", "meta"):
            self.tag_config(t, foreground={"user": ACC, "ai": TXT,
                                            "err": BAD, "sys": SUB,
                                            "meta": SUB}[t])
        self.tag_config("bold", font=(FONT, 10, "bold"))

    def add(self, who, text):
        who = who if who in ("user", "ai", "err", "sys", "meta") else "meta"
        self.configure(state="normal")
        self.insert("end", who + "  ", ("bold", who) if who != "meta" else (who,))
        for seg in text.split("\n"):
            self.insert("end", seg + "\n", (who,))
        self.insert("end", "\n")
        self.configure(state="disabled")
        self.see("end")

    def clear(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")


# ==================================================== 大模型 HTTP 客户端 =====

class LLMClient:
    """本地 Ollama / 外部 OpenAI 兼容 API (仅标准库 urllib)。"""

    @staticmethod
    def _post_json(url, payload, headers=None, timeout=180):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    @staticmethod
    def _get_json(url, timeout=8):
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    @staticmethod
    def _http_err(err):
        """把 urllib 异常转成可读文本(带服务端返回体, 便于定位问题)。"""
        body = ""
        try:
            body = err.read().decode("utf-8", "ignore")
        except Exception:
            body = ""
        code = getattr(err, "code", "")
        why = getattr(err, "reason", err)
        return "HTTP %s %s" % (code, (body[:300] if body else why))

    @staticmethod
    def ollama_chat(base, model, messages, temperature=0.7, timeout=240,
                    image_b64=None):
        base = base.strip().rstrip("/") or "http://127.0.0.1:11434"
        msgs = [dict(m) for m in messages]
        if image_b64:                       # Ollama 视觉: user 消息附带 images
            last = msgs[-1]
            last.setdefault("images", []).append(image_b64)
        out = LLMClient._post_json(base + "/api/chat", {
            "model": model, "messages": msgs, "stream": False,
            "options": {"temperature": temperature}}, timeout=timeout)
        return (out.get("message") or {}).get("content", "") or "(模型未返回内容)"

    @staticmethod
    def ollama_tags(base):
        base = base.strip().rstrip("/") or "http://127.0.0.1:11434"
        out = LLMClient._get_json(base + "/api/tags")
        return [m["name"] for m in out.get("models", [])]

    @staticmethod
    def remote_chat(base_url, api_key, model, messages, temperature=0.7,
                    timeout=300, retries=3):
        """OpenAI 兼容文本接口: 超时 300s, 失败自动重试(默认 3 次)。"""
        base_url = (base_url or "").strip().rstrip("/")
        if not base_url:
            raise RuntimeError("外部 API 未配置: 请先在「API密钥/模型设置」"
                               "填写接口地址(如 https://api.deepseek.com/v1)")
        url = base_url if base_url.endswith("/chat/completions") \
            else base_url + "/chat/completions"
        headers = {}
        if (api_key or "").strip():
            headers["Authorization"] = "Bearer " + api_key.strip()
        last = None
        tries = max(1, int(retries))
        for i in range(tries):
            try:
                out = LLMClient._post_json(url, {
                    "model": model, "messages": messages,
                    "temperature": temperature, "stream": False},
                    headers=headers, timeout=timeout)
                try:
                    return out["choices"][0]["message"]["content"]
                except Exception:
                    return str(out)[:2000]
            except urllib.error.HTTPError as e:
                last = RuntimeError(LLMClient._http_err(e))
                if getattr(e, "code", 0) in (400, 401, 403, 404, 422):
                    break                       # 参数/鉴权类错误重试无意义
            except Exception as e:
                last = e
            if i < tries - 1:
                time.sleep(1.5 * (i + 1))
        raise RuntimeError("外部API调用失败(密钥 %s): %s" % (mask_key(api_key), last))

    @staticmethod
    def remote_chat_vision(base_url, api_key, model, text, image_b64,
                           temperature=0.3, timeout=300, retries=3):
        """OpenAI 兼容视觉接口: 文本 + 图片(base64 data URI) 一起发送。"""
        base_url = (base_url or "").strip().rstrip("/")
        if not base_url:
            raise RuntimeError("外部 API 未配置: 视觉通道需要填写接口地址")
        url = base_url if base_url.endswith("/chat/completions") \
            else base_url + "/chat/completions"
        headers = {}
        if (api_key or "").strip():
            headers["Authorization"] = "Bearer " + api_key.strip()
        content = [{"type": "text", "text": text},
                   {"type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64," + image_b64}}]
        last = None
        tries = max(1, int(retries))
        for i in range(tries):
            try:
                out = LLMClient._post_json(url, {
                    "model": model,
                    "messages": [{"role": "user", "content": content}],
                    "temperature": temperature, "stream": False},
                    headers=headers, timeout=timeout)
                try:
                    return out["choices"][0]["message"]["content"]
                except Exception:
                    raise RuntimeError("视觉接口返回异常: %s" % str(out)[:300])
            except urllib.error.HTTPError as e:
                last = RuntimeError(LLMClient._http_err(e))
                if getattr(e, "code", 0) in (400, 401, 403, 404, 422):
                    break
            except Exception as e:
                last = e
            if i < tries - 1:
                time.sleep(1.5 * (i + 1))
        raise RuntimeError("外部API视觉调用失败(密钥 %s): %s"
                           % (mask_key(api_key), last))

# ==================================================== 分区容器控件 ===========

class ZoneCard(tk.Frame):
    """圆角分区卡片: 标题条 + 内容。"""

    def __init__(self, master, title, accent, body=None, **kw):
        super().__init__(master, bg=PANEL, highlightbackground=EDGE,
                         highlightthickness=1, **kw)
        self.accent = accent
        self.title = title
        head = tk.Frame(self, bg=PANEL2)
        head.pack(fill="x")
        self.dot = tk.Canvas(head, width=10, height=14, bg=PANEL2,
                             highlightthickness=0)
        self.dot.pack(side="left", padx=(12, 4), pady=8)
        RoundedRect.dot(self.dot, 5, 7, 4, accent)
        tk.Label(head, text=title, bg=PANEL2, fg=TXT, font=(FONT, 10, "bold")) \
            .pack(side="left")
        self.head_right = tk.Frame(head, bg=PANEL2)
        self.head_right.pack(side="right", padx=8)
        self.body = tk.Frame(self, bg=PANEL)
        self.body.pack(fill="both", expand=True, padx=6, pady=(2, 6))
        if body is not None:
            body(self.body)

    def add_head(self, widget):
        widget.pack(side="right", padx=2)


# ==================================================== 大模型分区(基类) =======

class ModelZone(ZoneCard):
    """本地/外部大模型对话分区共同逻辑: 气泡日志 + 输入行 + 后台调用。"""

    ZONE_ID = "base"

    def __init__(self, master, app, title, accent, hint=""):
        self.app = app
        self.busy = False
        super().__init__(master, title, accent)
        self.hint = hint
        self.log = ChatLog(self.body, height=9)
        self.log.pack(fill="both", expand=True)
        self.entry_row = tk.Frame(self.body, bg=PANEL)
        self.entry_row.pack(fill="x", pady=(6, 2))
        self.input = tk.Entry(self.entry_row, bg="#0E131B", fg=TXT,
                              insertbackground=ACC, relief="flat",
                              font=(FONT, 10))
        self.input.pack(side="left", fill="x", expand=True, ipady=6)
        self.input.bind("<Return>", lambda e: self.send())
        self.btn = tk.Button(self.entry_row, text="发送 ▶", command=self.send,
                             bg=accent, fg="#0B0E16", activebackground=accent,
                             relief="flat", font=(FONT, 9, "bold"),
                             padx=14, cursor="hand2")
        self.btn.pack(side="left", padx=(6, 0))
        self.build_config_ui()
        self.append_sys("就绪。%s" % hint)

    # ---- 子类可覆盖: 配置行 UI ----
    def build_config_ui(self):
        pass

    def append_sys(self, text):
        self.log.add("sys", text)

    def set_busy(self, flag, text=None):
        self.busy = flag
        self.btn.configure(state="disabled" if flag else "normal",
                           text="思考中…" if flag else "发送 ▶")

    def build_request_snapshot(self):
        """主线程内快照请求参数, 子线程只读快照(避免跨线程访问 tk 变量)。"""
        raise NotImplementedError

    def ask_model(self, snap, messages, cb_ok, cb_err):
        """子类实现: 后台请求模型; cb_ok(text, ms) / cb_err(msg) 在主线程。"""
        raise NotImplementedError

    def send(self):
        if self.busy:
            return
        text = self.input.get().strip()
        if not text:
            return
        self.input.delete(0, "end")
        self.log.add("user", text)
        self.set_busy(True)
        self.app.think("MODEL", "🤖 学生提问已提交「%s…」(%d字), 生成提示词并请求大模型…"
                       % (text[:18], len(text)))
        messages = [{"role": "system", "content": self.app.engine.build_system_prompt()}]
        mem = getattr(self.app.engine, self.mem_attr)
        messages += list(mem)
        messages.append({"role": "user", "content": text})
        self._last_user = text
        try:
            snap = self.build_request_snapshot()
        except Exception as e:
            snap = None
            self.app.think("TIP", "💡 请求参数缺失: %s" % e)

        def done_ok(out):
            content, ms = out
            mem.append({"role": "user", "content": text})
            mem.append({"role": "assistant", "content": content})
            self.set_busy(False)
            self.log.add("ai", content)
            self.app.think("MODEL", "🤖 大模型应答完成(%.1fs, 约%d Token), 已加入学生对话记忆"
                           % (ms / 1000.0, est_tokens(content)))

        def done_err(err):
            self.set_busy(False)
            self.log.add("err", "调用失败: %s" % err)
            self.app.think("MODEL", "⚠ 大模型调用失败: %s" % err)
            self.app.think("TIP", "💡 检查网络/地址/密钥, 或切换本地模型通道; 引擎离线成长(打卡/压缩模拟/MCTS)不受影响。")

        self.app.go_thread(lambda: self.ask_model(snap, messages, done_ok, done_err))


# ------------------------------------------------ 分区1: 本地大模型(Ollama) ---
LOCAL_DEFAULT = "http://127.0.0.1:11434"
LOCAL_MODEL_DEFAULT = "deepseek-r1:7b"
REMOTE_PRESETS = [
    ("DeepSeek(深度求索)", "https://api.deepseek.com/v1", "deepseek-chat"),
    ("阿里云百炼·通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "qwen-plus"),
    ("阿里云百炼·视觉(qwen-vl-plus)",
     "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-vl-plus"),
    ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    ("Kimi(月之暗面)", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    ("通义千问(阿里)", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    ("智谱GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
]


class LocalZone(ModelZone):
    """分区1: 启动时自动探测并调用本地大模型(默认 deepseek-r1:7b)。"""
    ZONE_ID = "local"
    mem_attr = "chat_mem_local"

    def __init__(self, master, app):
        super().__init__(master, app, "① 本地大模型 · Ollama(deepseek-r1:7b)",
                         ACC,
                         "启动时已自动探测本机 Ollama, 消息默认路由到本地模型")
        self.state = "probing"
        self.detected_models = []

    def build_config_ui(self):
        bar = tk.Frame(self.body, bg=PANEL)
        bar.pack(fill="x", pady=(0, 4))
        self.status_dot = tk.Canvas(bar, width=12, height=14, bg=PANEL,
                                    highlightthickness=0)
        self.status_dot.pack(side="left", padx=(2, 2))
        self.status_txt = tk.Label(bar, text="探测本地模型…", bg=PANEL, fg=SUB,
                                   font=(FONT, 9))
        self.status_txt.pack(side="left")
        tk.Label(bar, text="模型:", bg=PANEL, fg=SUB, font=(FONT, 9)) \
            .pack(side="left", padx=(10, 2))
        self.model_var = tk.StringVar(value=LOCAL_MODEL_DEFAULT)
        self.model_cb = ttk.Combobox(bar, textvariable=self.model_var, width=18,
                                     font=(FONT, 9), values=[LOCAL_MODEL_DEFAULT])
        self.model_cb.pack(side="left")
        self.probe_btn = tk.Button(bar, text="重试探测", command=lambda
                                   b=self.app.cfg_local_base():
                                   self.app.go_thread(lambda: self.probe(b)),
                                   bg=PANEL2, fg=ACC, relief="flat",
                                   activebackground=PANEL2, font=(FONT, 9),
                                   cursor="hand2")
        self.probe_btn.pack(side="left", padx=(8, 0))
        self.launch_btn = tk.Button(bar, text="启动Ollama", command=self.try_launch,
                                    bg=PANEL2, fg=ACC, relief="flat",
                                    activebackground=PANEL2, font=(FONT, 9),
                                    cursor="hand2")
        self.launch_btn.pack(side="left", padx=(4, 0))
        tk.Label(bar, text="地址:", bg=PANEL, fg=SUB, font=(FONT, 9)) \
            .pack(side="left", padx=(8, 2))
        self.base_var = tk.StringVar(value=LOCAL_DEFAULT)
        e_base = tk.Entry(bar, textvariable=self.base_var, bg="#0E131B",
                          fg=TXT, relief="flat", font=(FONT, 8), width=16)
        e_base.pack(side="left")
        e_base.bind("<FocusOut>", lambda _e: self.app.cfg_dirty())
        tk.Label(bar, text="", bg=PANEL).pack(side="left", expand=True)

    # ---- 探测 / 状态(均在守护线程执行, UI 操作经 push_ui 回主线程) ----
    def set_status(self, color, text):
        self.app.push_ui(lambda: self._set_status(color, text))

    def _set_status(self, color, text):
        self.status_txt.configure(text=text, fg=color)
        RoundedRect.dot(self.status_dot, 6, 7, 4, color)
        self.app.status_set(color, "本地模型: " + text)

    def probe(self, base=None):
        if base is None:               # 调用方必须在主线程快照地址(tk变量不可跨线程读)
            base = self.app.cfg_local_base()
        try:
            models = LLMClient.ollama_tags(base)
        except Exception as e:
            self.app.push_ui(lambda: self._probe_fail(str(e)))
            return
        self.app.push_ui(lambda: self._probe_ok(models))

    def _probe_ok(self, models):
        self.detected_models = list(models)
        vals = models or [LOCAL_MODEL_DEFAULT]
        self.model_cb.configure(values=vals)
        pref = next((m for m in models if "deepseek" in m.lower()), None)
        if pref is None:
            pref = next((m for m in models if "r1" in m.lower() or "qwen" in m.lower()),
                        None) or (models[0] if models else LOCAL_MODEL_DEFAULT)
        if self.model_var.get() not in models:
            self.model_var.set(pref)
        self._set_status(OK, "已连接 ✓ %d个本地模型, 默认 %s" % (len(models), pref))
        self.append_sys("本地大模型已就绪: %s (Ollama)" % ", ".join(models[:5]))
        self.app.think("MODEL", "✅ 本地大模型通道就绪: %s, 当前选择 %s"
                       % (", ".join(models[:6]) or "无", pref))
        self.app.cfg_dirty()

    def _probe_fail(self, err):
        self.detected_models = []
        self._set_status(BAD, "未连接 · 未检测到本机 Ollama")
        self.append_sys("探测失败: %s" % err[:160])
        self.app.think("MODEL", "⚠ 本地大模型探测失败: %s\n   → 1) 启动 Ollama  2) 执行 ollama pull deepseek-r1:7b  3) 点「重试探测」" % err)

    def try_launch(self):
        try:
            import shutil
            exe = shutil.which("ollama")
            if not exe:
                raise FileNotFoundError("未找到 ollama 程序")
            subprocess.Popen([exe, "serve"], creationflags=0x08000000)
            self.append_sys("已尝试启动 Ollama serve… 稍候点击「重试探测」。")
        except Exception as e:
            self.append_sys("无法自动启动: %s (请手动打开 Ollama 桌面程序)" % e)
            self.app.think("TIP", "💡 请手动启动 Ollama: 开始菜单搜索 Ollama 运行, 之后执行 ollama pull deepseek-r1:7b")

    # ---- 请求 ----
    def build_request_snapshot(self):
        return (self.app.cfg_local_base(),
                self.model_var.get().strip() or LOCAL_MODEL_DEFAULT)

    def ask_model(self, snap, messages, cb_ok, cb_err):
        base, model = snap

        def work():
            t0 = now_ms()
            try:
                out = LLMClient.ollama_chat(base, model, messages)
                return out, now_ms() - t0
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8")[:200]
                except Exception:
                    pass
                raise RuntimeError("本地模型 HTTP %s: %s" % (e.code, body))
            except Exception as e:
                raise RuntimeError("无法访问本地模型(%s): %s" % (base, e))
        try:
            out = work()
            self.app.push_ui(lambda: cb_ok(out))
        except Exception as e:
            self.app.push_ui(lambda: cb_err(str(e)))


# ------------------------------------------- 分区2: 外部大模型 API 区 ---------
class RemoteZone(ModelZone):
    ZONE_ID = "remote"
    mem_attr = "chat_mem_remote"

    def __init__(self, master, app):
        self._loaded_preset = False
        super().__init__(master, app, "② 外部大模型 API · OpenAI兼容",
                         VIOLET,
                         "接入 DeepSeek / OpenAI / Kimi / 通义 等云端大模型")
        self.set_status(SUB, "未配置密钥")

    def build_config_ui(self):
        bar = tk.Frame(self.body, bg=PANEL)
        bar.pack(fill="x")
        tk.Label(bar, text="接口:", bg=PANEL, fg=SUB, font=(FONT, 9)) \
            .pack(side="left")
        self.preset_var = tk.StringVar()
        self.preset_cb = ttk.Combobox(bar, textvariable=self.preset_var,
                                      width=14, font=(FONT, 9),
                                      values=[p[0] for p in REMOTE_PRESETS],
                                      state="readonly")
        self.preset_cb.pack(side="left")
        self.preset_cb.bind("<<ComboboxSelected>>", self.apply_preset)
        self.test_btn = tk.Button(bar, text="测试连接", command=self.test_conn,
                                  bg=PANEL2, fg=ACC, relief="flat",
                                  font=(FONT, 9), cursor="hand2")
        self.test_btn.pack(side="right")
        self.status_dot = tk.Canvas(bar, width=12, height=14, bg=PANEL,
                                    highlightthickness=0)
        self.status_dot.pack(side="right", padx=4)
        self.status_txt = tk.Label(bar, text="", bg=PANEL, fg=SUB, font=(FONT, 9))
        self.status_txt.pack(side="right")
        form = tk.Frame(self.body, bg=PANEL)
        form.pack(fill="x", pady=(2, 4))
        for i, (lab, key) in enumerate((("地址", "base"), ("密钥", "key"),
                                        ("模型", "model"))):
            tk.Label(form, text=lab, bg=PANEL, fg=SUB, font=(FONT, 9)) \
                .grid(row=0, column=i * 2, sticky="e", padx=(0, 3))
            if key == "base":
                self.url_var = tk.StringVar()
                e = tk.Entry(form, textvariable=self.url_var, bg="#0E131B",
                             fg=TXT, relief="flat", font=(FONT, 9), width=34)
                e.grid(row=0, column=i * 2 + 1, sticky="we", padx=(0, 8))
                e.bind("<FocusOut>", self.cfg_dirty)
            elif key == "key":
                self.key_var = tk.StringVar()
                e = tk.Entry(form, textvariable=self.key_var, bg="#0E131B",
                             fg=TXT, relief="flat", show="●", font=(FONT, 9),
                             width=30)
                e.grid(row=0, column=i * 2 + 1, sticky="we", padx=(0, 8))
                e.bind("<FocusOut>", self.cfg_dirty)
            else:
                self.m_var = tk.StringVar()
                e = tk.Entry(form, textvariable=self.m_var, bg="#0E131B",
                             fg=TXT, relief="flat", font=(FONT, 9), width=22)
                e.grid(row=0, column=i * 2 + 1, sticky="we", padx=(0, 8))
                e.bind("<FocusOut>", self.cfg_dirty)
        form.columnconfigure(3, weight=1)
        self.apply_preset(None)
        if not self._loaded_preset:
            self.preset_var.set(REMOTE_PRESETS[0][0])
            self.url_var.set(REMOTE_PRESETS[0][1])
            self.m_var.set(REMOTE_PRESETS[0][2])

    def cfg_dirty(self, _e=None):
        self.app.cfg_dirty()

    def apply_preset(self, _e=None):
        name = self.preset_var.get()
        for n, url, m in REMOTE_PRESETS:
            if n == name:
                self.url_var.set(url)
                self.m_var.set(m)
                break

    def set_status(self, color, text):
        self.app.push_ui(lambda: self._set_status(color, text))

    def _set_status(self, color, text):
        self.status_txt.configure(text=text, fg=color)
        RoundedRect.dot(self.status_dot, 6, 7, 4, color)
        self.app.status_set(color, "外部API: " + text)

    # ---- 请求 ----
    def build_request_snapshot(self):
        return (self.url_var.get().strip(), self.key_var.get().strip(),
                self.m_var.get().strip())

    def ask_model(self, snap, messages, cb_ok, cb_err):
        url, key, model = snap

        def work():
            if not url:
                raise RuntimeError("请先填写接口地址(如 https://api.deepseek.com/v1)")
            t0 = now_ms()
            out = LLMClient.remote_chat(url, key, model, messages)
            return out, now_ms() - t0
        try:
            out = work()
            self.app.push_ui(lambda: cb_ok(out))
        except Exception as e:
            self.app.push_ui(lambda: cb_err(str(e)))

    def test_conn(self):
        if self.busy:
            return
        self._set_status(WARN, "测试中…")
        self.test_btn.configure(state="disabled")
        try:
            snap = self.build_request_snapshot()
        except Exception:
            snap = ("", "", "")
        url, key, model = snap

        def work():
            try:
                return LLMClient.remote_chat(
                    url, key, model,
                    [{"role": "user", "content": "你好, 请只回复: 连接成功"}])
            except Exception as e:
                return "ERR:" + str(e)

        def done(out):
            self.test_btn.configure(state="normal")
            if out.startswith("ERR:"):
                self._set_status(BAD, "失败")
                self.log.add("err", "连接测试失败: " + out[4:])
                self.app.think("MODEL", "⚠ 外部API连接测试失败: %s" % out[4:])
            else:
                self._set_status(OK, "连接成功 ✓")
                self.log.add("sys", "连接测试通过, 模型回复: %s" % out[:120])
                self.app.think("MODEL", "✅ 外部大模型API通道测试通过, 返回: %s" % out[:80])

        def run():
            out = work()
            self.app.push_ui(lambda: done(out))
        self.app.go_thread(run)

# ==================================================== 分区3: 思考区 ==========

class ThinkZone(ZoneCard):
    """③ 思考区: AI学生的实时思维链(感知/阶段/比对/规划/决策/生长…)。"""

    def __init__(self, master, app):
        self.app = app
        super().__init__(master, "③ 思考区 · AI学生思维链", "#9AA6B8")
        for text, cmd in (("清空", self.clear_all), ("导出…", self.export)):
            tk.Button(self.head_right, text=text, command=cmd, bg=PANEL2,
                      fg=ACC, relief="flat", font=(FONT, 9), cursor="hand2",
                      padx=6).pack(side="left", padx=2)
        self.text = tk.Text(self.body, wrap="word", state="disabled",
                            bg=LOG_BG, fg=TXT, relief="flat", bd=0,
                            padx=10, pady=6, font=(FONT, 9), spacing1=0,
                            spacing3=1, cursor="arrow")
        self.text.pack(fill="both", expand=True)
        for k, c in THINK_COLORS.items():
            self.text.tag_config("k_" + k, foreground=c)
        self.text.tag_config("tm", foreground="#6B7482")
        self.text.tag_config("dur", foreground="#6B7482")
        self.lines = 0

    def feed(self, kind, msg, dur=None, ts=None):
        ts = ts or now_str()
        self.text.configure(state="normal")
        pre = "[" + ts + "] "
        dur_s = (" (%.0fms)" % dur) if dur else ""
        self.text.insert("end", pre, "tm")
        self.text.insert("end", msg + dur_s + "\n",
                         ("k_" + kind) if kind in THINK_COLORS else ())
        self.lines += 1
        if self.lines > 2600:
            self.text.delete("1.0", "20.0")
            self.lines -= 20
        self.text.configure(state="disabled")
        self.text.see("end")

    def feed_event(self, ev):
        kind, msg, dur = ev
        self.feed(kind, msg, dur)

    def clear_all(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self.lines = 0

    def export(self):
        from tkinter import filedialog
        default = os.path.join(os.path.expanduser("~"),
                               "ai学生思考日志_%s.txt"
                               % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        path = filedialog.asksaveasfilename(title="导出思考日志",
                                            initialfile=os.path.basename(default),
                                            initialdir=os.path.dirname(default),
                                            defaultextension=".txt",
                                            filetypes=[("文本文件", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                for kind, msg, dur in self.app.engine.history:
                    f.write("[%s] %s\n" % (kind, msg))
            self.feed("SYS", "📁 思考日志已导出: %s" % path)
        except Exception as e:
            self.feed("SYS", "⚠ 导出失败: %s" % e)


# ==================================================== 分区4: 成长进度区 =======

class TBar(tk.Canvas):
    """双时间轴进度条(榜样 vs 学生), 平滑动画。"""

    def __init__(self, master, label, color, height=46):
        super().__init__(master, bg=PANEL, highlightthickness=0, height=height)
        self.label, self.color = label, color
        self.cur, self.target = 0.0, 0.0
        self.caption = ""
        self._cap_last = None

    def set_target(self, frac, caption=None):
        self.target = clamp(frac, 0.0, 1.0)
        if caption is not None:
            self.caption = caption

    def animate(self):
        d = self.target - self.cur
        if abs(d) > 0.0004:
            self.cur += d * 0.16
        else:
            self.cur = self.target
        if self.caption != self._cap_last or abs(d) > 0.0004:
            self._cap_last = self.caption
            self._draw()

    def _draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 10:
            return
        self.delete("all")
        y0, y1 = 24.0, h - 8.0
        bw = w - 16.0
        RoundedRect.bar(self, 8, y0, 8 + bw, y1, (y1 - y0) / 2.0, self.cur,
                        self.color, bg=mix(EDGE, "#232936", 0.5),
                        border=EDGE)
        self.create_text(10, 10, anchor="w", text=self.label, fill=TXT,
                         font=(FONT, 9, "bold"))
        self.create_text(w - 10, 10, anchor="e",
                         text="%.1f%%" % (self.cur * 100), fill=self.color,
                         font=(FONT, 9, "bold"))
        if self.caption:
            self.create_text(10, y0 + (y1 - y0) / 2.0 + 1, anchor="w",
                             text=self.caption, fill=SUB, font=(FONT, 7))
        if self.cur > 0.003:
            self.create_text(8 + bw * self.cur / 2.0, (y0 + y1) / 2.0,
                             text="", font=(FONT, 6))


class ProgressZone(ZoneCard):
    """④ 成长进度: 榜样进度条 + 学生进度条 + S型成长曲线 + 教学动作面板。"""

    def __init__(self, master, app):
        self.app = app
        self.sim_stop = threading.Event()
        self.sim_running = False
        super().__init__(master, "④ 成长进度 · 双时间轴", "#8F9DAE")
        b = self.body
        self.line0 = tk.Label(b, text="", bg=PANEL, fg=SUB, font=(FONT, 8),
                              anchor="w")
        self.line0.pack(fill="x", padx=6)
        self.bar_model = TBar(b, "🌟 榜样模型同龄完成度(终点: 知识库)", WARN, 44)
        self.bar_model.pack(fill="x", padx=4, pady=(2, 0))
        self.bar_stu = TBar(b, "🎓 当下学生综合成长分(起点: 初始学情)", ACC, 44)
        self.bar_stu.pack(fill="x", padx=4, pady=(2, 0))
        self.gap_lab = tk.Label(b, text="", bg=PANEL, fg=SUB, font=(FONT, 8),
                                anchor="w")
        self.gap_lab.pack(fill="x", padx=6, pady=(2, 0))
        self.curve = tk.Canvas(b, bg=PANEL, highlightthickness=0, height=140)
        self.curve.pack(fill="x", padx=4)
        self.curve.bind("<Configure>", lambda e: self._draw_curve())
        row_a = tk.Frame(b, bg=PANEL)
        row_a.pack(fill="x", pady=(4, 0), padx=2)
        for aid in ("jiangjie", "liti", "fansi", "hudong", "xiuxi"):
            a = ACT_BY_ID[aid]
            tk.Button(row_a, text="%s %s" % (a[2], a[1]), command=lambda x=aid:
                      self.app.do_action(x), bg=PANEL2, fg=TXT, relief="flat",
                      activebackground="#202634", font=(FONT, 9), padx=4,
                      cursor="hand2").pack(side="left", expand=True, fill="x",
                                            padx=2)
        row_b = tk.Frame(b, bg=PANEL)
        row_b.pack(fill="x", pady=(3, 2), padx=2)
        tk.Button(row_b, text="🎯 MCTS规划并执行最优路径", command=self.mcts_go,
                  bg=mix(PANEL2, "#1D2434", 0.5), fg=ACC, relief="flat",
                  font=(FONT, 9), cursor="hand2").pack(side="left", padx=2,
                                                       ipady=2)
        tk.Button(row_b, text="📚4380天档案", command=lambda:
                  self.app.archive_all_btn(), bg=PANEL2, fg=VIOLET,
                  relief="flat", font=(FONT, 9), cursor="hand2") \
            .pack(side="left", padx=(4, 0), ipady=2)
        self.pilot_var = tk.BooleanVar(value=False)
        tk.Checkbutton(row_b, text="✈ 自动领航", variable=self.pilot_var,
                       command=self.toggle_pilot, bg=PANEL, fg=ACC,
                       selectcolor=PANEL2, activebackground=PANEL,
                       activeforeground=ACC, font=(FONT, 9), cursor="hand2",
                       relief="flat", bd=0, highlightthickness=0) \
            .pack(side="left", padx=(8, 0))
        tk.Label(row_b, text="⚡压缩模拟", bg=PANEL, fg=WARN,
                 font=(FONT, 9)).pack(side="left", padx=(8, 2))
        self.sim_n = tk.Spinbox(row_b, from_=30, to=4380, increment=30,
                                width=6, bg="#0E131B", fg=TXT, relief="flat",
                                buttonbackground="#202634", font=(FONT, 9))
        self.sim_n.delete(0, "end")
        self.sim_n.insert(0, "365")
        self.sim_n.pack(side="left")
        self.sim_btn = tk.Button(row_b, text="▶ 开始", command=self.sim_toggle,
                                 bg="#1C2622", fg="#9DB9A8", relief="flat",
                                 font=(FONT, 9, "bold"), cursor="hand2",
                                 padx=8)
        self.sim_btn.pack(side="left", padx=(4, 0))

    # ------------------------------------------------ 引擎动作入口 ----------
    def mcts_go(self):
        if self.sim_running:
            return
        self.app.think("SYS", "🌲 正在推演最优教学动作(蒙特卡洛树搜索)…")
        self.app.root.after(30, self.app.engine.plan_mcts)
        self.app.root.after(400, self.app.maybe_apply_plan)

    def toggle_pilot(self):
        if self.pilot_var.get():
            self.app.think("SYS", "✈ 自动领航已开启: 引擎将按MCTS/启发式逐日驱动空白学生体成长(每2秒=1个学习日)")
            self.app.schedule_pilot()
        else:
            self.app.think("SYS", "✈ 自动领航已关闭")

    def sim_toggle(self):
        if self.sim_running:
            self.sim_stop.set()
            return
        try:
            n = int(self.sim_n.get())
        except Exception:
            n = 365
        n = int(clamp(n, 1, 4380))
        self.sim_running = True
        self.sim_stop.clear()
        self.sim_btn.configure(text="■ 停止", bg="#291E1E", fg="#C09B9B")
        self.app.think("SYS", "⚡ 时间压缩模拟启动: 目标%d天, 即将在数秒内跑完并验证路径有效性…" % n)
        self.app.think("GOAL", "🎯 终点参照: %s 知识库; 若模拟结束成长分接近同龄理想线 → 路径有效"
                       % self.app.engine.role()["label"])

        def work():
            def sink(batch):
                self.app.push_ui(lambda: self._sim_sink(batch))
            try:
                self.app.engine.simulate_days(n, chunk=60, sink=sink,
                                              stop_flag=self.sim_stop)
            except Exception as e:
                self.app.push_ui(lambda: self.app.think("SYS", "⚠ 模拟异常: %s" % e))
            finally:
                self.app.push_ui(self._sim_done)
        threading.Thread(target=work, daemon=True).start()

    def _sim_sink(self, batch):
        for ev in batch:
            self.app.think_text(*ev)
        self.app.engine_ui_refresh()

    def _sim_done(self):
        self.sim_running = False
        self.sim_btn.configure(text="▶ 开始", bg="#1C2622", fg="#9DB9A8")
        self.pilot_var.set(False)
        try:                                    # 4380天数据集落盘
            csv_p = self.app.vault.save_csv(self.app.engine)
            traj = self.app.vault.save_learning_trajectory(self.app.engine)
            self.app.vault.save_level_rating(self.app.engine)
            if csv_p:
                self.app.toast("📊 4380天数据集已归档",
                               "逐日成长轨迹已写入:\n%s\n(数据仓库按学习日存放视频/分析/片段数据, "
                               "0-100岁规范见「数据规范_0-100岁.txt」)" % csv_p, VIOLET, 10)
            # 自动生成 4380 天逐日档案(Word+Markdown+JSON)
            n_fit = self.app.engine.fit_from_rows(self.app.engine.traj_rows)
            if n_fit:
                self.app.think("SYS", "🧬 数据驱动层: 本轮模拟%d天轨迹已回读拟合, "
                                      "教学动作权重已更新(下次学习即生效)" % n_fit)
            if traj:
                self.app.think("SYS", "🧭 学习轨迹已落盘: %d条事件 / %d技能 / %d错误记录 / %d记忆事件"
                               % (traj.get("episodes", 0), traj.get("skills", 0),
                                  traj.get("errors", 0), traj.get("memory", 0)))
            if len(self.app.engine.traj_rows) >= 100:
                self.app.archive_all_btn(auto=True)
        except Exception:
            pass
        self.app.engine_ui_refresh()

    # ------------------------------------------------ 图形绘制 ----------
    def set_targets(self):
        """按引擎当前学情刷新两条进度条目标(榜样同龄理想 vs 学生实际)。"""
        eng = self.app.engine
        score = eng.student.score5()
        ideal = GrowthCurve.ideal(eng.real_day)
        equiv_day, gap = eng.dual_timeline()[:2]
        self.bar_model.set_target(
            ideal / 5.0,
            caption="同龄里程碑: %s" % eng.milestone_note(eng.real_day)[:42])
        self.bar_stu.set_target(
            score / 5.0,
            caption="等效榜样 %s · %s %d天 · 成长分%.2f" % (
                age_str(equiv_day), eng.gap_status()[0], abs(gap), score))

    def refresh(self):
        """由 App 每 ~80ms 调用: 双进度条动画 + 顶栏信息。"""
        self.set_targets()
        self.bar_model.animate()
        self.bar_stu.animate()
        self.gap_lab.configure(text=self._gap_text())

    def _gap_text(self):
        eng = self.app.engine
        equiv_day, gap, score, ideal = eng.dual_timeline()
        st, col = eng.gap_status()
        cur_grade = eng.grade_label()
        r = eng.level_rating()
        return ("双时间轴 | 实际: %s(%s) | 等效榜样: %s | %s %d天 | 阶段: %s%s | "
                "修炼: %s%s·%s 榜位%d/100 | "
                "剩余K12: %d天   \t当前知识点: %s"
                % (age_str(eng.real_day), cur_grade, age_str(equiv_day), st,
                   abs(gap), eng.stage()[1], eng.stage()[0],
                   r["level_realm_emoji"], r["level_realm_name"], r["tier"], r["rank"],
                   eng.remain_days, eng.topic_hint_text()))

    def _draw_curve(self):
        c = self.curve
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40 or h < 40:
            return
        c.delete("all")
        eng = self.app.engine
        ml, mr, mt, mb = 6, 10, 8, 26
        pw, ph = w - ml - mr, h - mt - mb
        def X(d): return ml + d / HORIZON_DAYS * pw
        def Y(s): return mt + (1.0 - clamp(s / 5.0, 0, 1)) * ph
        # 网格 + 年龄轴
        for d in range(0, int(HORIZON_DAYS) + 1, 365):
            c.create_line(X(d), mt, X(d), mt + ph, fill="#232936", dash=(1, 4))
        for d in range(0, int(HORIZON_DAYS) + 1, 730):
            c.create_line(X(d), mt + ph, X(d), mt + ph + 4, fill=SUB)
            c.create_text(X(d), mt + ph + 8, text="%d岁" % (6 + d // 365),
                          fill=SUB, font=(FONT, 7))
        # 理想榜样线(S型)
        pts = []
        for i in range(0, 91):
            d = i / 90.0 * HORIZON_DAYS
            pts += [X(d), Y(GrowthCurve.ideal(d))]
        c.create_line(pts, fill=WARN, width=2)
        c.create_text(ml + pw - 2, mt + 4, anchor="ne", text="— 榜样理想生长线(S型)",
                      fill=WARN, font=(FONT, 7))
        # 学生实际轨迹
        hist = list(eng.perf_history)
        if hist:
            pts2 = []
            for d, s in hist:
                pts2 += [X(d), Y(s)]
            if len(pts2) >= 4:
                c.create_line(pts2, fill=ACC, width=2)
            d0, s0 = hist[-1]
            c.create_oval(X(d0) - 4, Y(s0) - 4, X(d0) + 4, Y(s0) + 4,
                          fill="#FFFFFF", outline=ACC, width=2)
            c.create_text(X(d0) + 6, Y(s0) - 10, anchor="w", fill=TXT,
                          text="你", font=(FONT, 8, "bold"))
        # 等效榜样年龄刻度(双时间轴)
        equiv_day, gap, _, _ = eng.dual_timeline()
        c.create_line(X(equiv_day), mt, X(equiv_day), mt + ph,
                      fill=VIOLET, dash=(4, 3))
        c.create_text(X(equiv_day), mt + ph + 8, text="⇤等效%s" % age_str(equiv_day),
                      fill=VIOLET, font=(FONT, 7))
        # 认知维度迷你条(底部)
        dims = eng.student.dims
        cell = pw / 5.0
        for i, k in enumerate(DIM_KEYS):
            x0 = ml + cell * i + 4
            v = clamp(dims[k], 0, 1)
            c.create_text(x0, mt + ph + 16, anchor="w",
                          text="%s%s %.0f%%" % (DIM_ICONS[k], DIM_NAMES[k], v * 100),
                          fill=SUB, font=(FONT, 7))
            RoundedRect.bar(c, x0 + 52, mt + ph + 19, x0 + cell - 6, mt + ph + 23,
                            2, v, mix(ACC, VIOLET, i / 4.0), bg=mix(EDGE, "#232936", 0.5))

# ==================================================== 摄像头模块 =============
# 需求: 一键打开本机摄像头 / 录制视频并存储 / 双模型分析
#      (常规分析=本地模型, 加强评估打分=外部大模型API) / 结果实时驱动进度条

# 数据仓库: 统一英文路径(OpenCV 在 Windows 下对中文路径支持差, 会静默失败)
CAM_DIR = r"C:\ai_student_data"
try:                                        # 无写权限时自动降级, 仍保持英文路径
    os.makedirs(CAM_DIR, exist_ok=True)
except Exception:
    CAM_DIR = os.path.join(os.path.expanduser("~"), "ai_student_data")
    try:
        os.makedirs(CAM_DIR, exist_ok=True)
    except Exception:
        pass
AGE0_DAYS = 6 * 365            # 6岁 = 出生后第2190天(0-100岁数据轴起点)


def abs_day_of(engine):
    """学生在0-100岁(36500天)数据轴上的绝对日: 6-18岁K12段=2190..6569。"""
    try:
        return AGE0_DAYS + int(engine.real_day)
    except Exception:
        return AGE0_DAYS


def day_label(absd):
    y, d = absd // 365, absd % 365
    return "D%05d_%d岁%d天" % (absd, y, d)


def _xml_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def docx_build(path, title, blocks):
    """零依赖生成 Word 文档(docx=zip+OOXML)。blocks: [(style, text)...]
    style ∈ h1/h2/h3/p/li; 纯标准库实现, Word/WPS 可直接打开。"""
    import zipfile
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    paras = []
    for style, text in blocks:
        t = _xml_escape(text)
        if style == "h1":
            paras.append('<w:p><w:pPr><w:spacing w:before="120" w:after="120"/>'
                         '</w:pPr><w:r><w:rPr><w:b/><w:sz w:val="36"/>'
                         '<w:color w:val="1F4E79"/></w:rPr>'
                         '<w:t xml:space="preserve">%s</w:t></w:r></w:p>' % t)
        elif style == "h2":
            paras.append('<w:p><w:pPr><w:spacing w:before="80" w:after="80"/>'
                         '</w:pPr><w:r><w:rPr><w:b/><w:sz w:val="28"/>'
                         '<w:color w:val="2E74B5"/></w:rPr>'
                         '<w:t xml:space="preserve">%s</w:t></w:r></w:p>' % t)
        elif style == "h3":
            paras.append('<w:p><w:pPr><w:spacing w:before="60" w:after="40"/>'
                         '</w:pPr><w:r><w:rPr><w:b/><w:sz w:val="24"/>'
                         '<w:color w:val="404040"/></w:rPr>'
                         '<w:t xml:space="preserve">%s</w:t></w:r></w:p>' % t)
        elif style == "li":
            paras.append('<w:p><w:pPr><w:ind w:left="360"/></w:pPr><w:r>'
                         '<w:rPr><w:sz w:val="21"/></w:rPr>'
                         '<w:t xml:space="preserve">• %s</w:t></w:r></w:p>' % t)
        else:
            paras.append('<w:p><w:r><w:rPr><w:sz w:val="21"/></w:rPr>'
                         '<w:t xml:space="preserve">%s</w:t></w:r></w:p>' % t)
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>%s'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/>'
           '</w:sectPr></w:body></w:document>' % "".join(paras))
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
          'content-types"><Default Extension="rels" ContentType="application/'
          'vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/'
          'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
            ' Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", xml)
    return path


def docx_build_rich(path, title, blocks, images=()):
    """生成 Word 档案: 优先 python-docx(A4/2cm 页边距/可嵌采样帧),
    未安装 python-docx 时自动回退到内置零依赖 OOXML 实现。"""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    if HAVE_DOCX:
        try:
            from docx import Document
            from docx.shared import Cm
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            doc = Document()
            sec = doc.sections[0]
            sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)       # A4
            for a in ("top_margin", "bottom_margin", "left_margin",
                      "right_margin"):
                setattr(sec, a, Cm(2.0))                               # 页边距 2cm
            h = doc.add_heading(str(title), level=0)
            h.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for style, text in blocks:
                if style in ("h1", "h2", "h3"):
                    doc.add_heading(str(text), level=int(style[1]))
                elif style == "li":
                    doc.add_paragraph(str(text), style="List Bullet")
                else:
                    doc.add_paragraph(str(text))
            for img_path, caption in (images or ()):
                try:
                    if img_path and os.path.exists(img_path):
                        doc.add_picture(img_path, width=Cm(16.0))
                        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                        doc.add_paragraph(str(caption))
                except Exception:
                    doc.add_paragraph("(图片未能嵌入: %s)" % caption)
            doc.save(path)
            return path
        except Exception:
            pass
    return docx_build(path, title, blocks)


def md_build(path, title, sections):
    """Markdown 档案: sections = [(h2标题, [行...])...]"""
    lines = ["# %s" % title, ""]
    for head, rows in sections:
        lines.append("## %s" % head)
        lines.append("")
        for r in rows:
            lines.append("- %s" % r)
        lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


class DataVault:
    """ai学生数据仓库(0-100岁 ai数据人 持久化层):
        ai学生_数据仓库/
         ├ 影像/D00001_0岁0天/…        —— 视频片段(按学习日时间戳存放)
         ├ 分析/D00001_0岁0天/…        —— 抓帧与双模型分析结果(按日)
         ├ 数据集/D00001.json…         —— 每日片段数据(逐日结构化记录)
         ├ 数据集/成长轨迹_4380天.csv   —— K12 4380天逐日轨迹
         └ 数据集/数据规范_0-100岁.txt  —— 通用数据结构说明(通向0-100岁ai数据学生)
    """

    def __init__(self):
        self.root = CAM_DIR
        self._lk = threading.Lock()

    def ensure(self):
        for sub in ("影像", "分析", "数据集"):
            os.makedirs(os.path.join(self.root, sub), exist_ok=True)
        return self.root

    def day_dir(self, engine, sub):
        absd = abs_day_of(engine)
        p = os.path.join(self.root, sub, day_label(absd))
        os.makedirs(p, exist_ok=True)
        return p

    def video_path(self, engine):
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        return os.path.join(self.day_dir(engine, "影像"),
                            "视频_%s_%s.mp4" % (day_label(abs_day_of(engine)), ts))

    def snapshot_path(self, engine):
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        return os.path.join(self.day_dir(engine, "分析"),
                            "抓帧_%s_%s.jpg" % (day_label(abs_day_of(engine)), ts))

    def day_json(self, engine):
        absd = abs_day_of(engine)
        return os.path.join(self.root, "数据集", "%s.json" % day_label(absd))

    def record_day(self, engine, section, payload):
        """按学习日写入/更新片段数据(视频/分析/动作 追加到当日记录)。"""
        try:
            with self._lk:
                self.ensure()
                absd = abs_day_of(engine)
                p = self.day_json(engine)
                data = {}
                if os.path.exists(p):
                    try:
                        with open(p, "r", encoding="utf-8") as f:
                            data = json.load(f)
                    except Exception:
                        data = {}
                if "基础" not in data:
                    data["基础"] = {"绝对日": absd, "年龄": age_str(engine.real_day),
                                    "0-100岁数据轴": "0~36500天",
                                    "学生": engine.student_name,
                                    "年级": engine.grade_label(),
                                    "认知阶段": engine.stage()[0],
                                    "建立时间": datetime.datetime.now().strftime(
                                        "%Y-%m-%d %H:%M:%S")}
                data.setdefault("动作历史", [])
                if section == "action":
                    data["动作历史"].append(payload)
                data.setdefault("视频片段", [])
                if section == "video":
                    data["视频片段"].append(payload)
                data.setdefault("分析结果", [])
                if section == "analysis":
                    data["分析结果"].append(payload)
                data["最新快照"] = {
                    "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "维度": {k: round(v, 4) for k, v in engine.student.dims.items()},
                    "成长分": round(engine.student.score5(), 4),
                    "理想分": round(GrowthCurve.ideal(engine.real_day), 4),
                    "等效榜样": age_str(engine.dual_timeline()[0]),
                    "差距天数": engine.dual_timeline()[1],
                    "疲劳": round(engine.student.fatigue, 4),
                    "专注": round(engine.student.attention, 4),
                    "知识点": "%s·%s" % (engine.current_subject(),
                                       engine.current_topic()[1])}
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
            return p
        except Exception:
            return None

    def save_csv(self, engine):
        """4380天逐日成长轨迹 CSV(压缩模拟后必存, 也是数据集主线)。"""
        try:
            self.ensure()
            p = os.path.join(self.root, "数据集", "成长轨迹_4380天.csv")
            rows = engine.traj_rows
            if not rows:
                return p
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                f.write("绝对日,年龄,年级,认知阶段,成长分,理想分,等效榜样,差距天数,"
                        "疲劳,专注,动作,学科,知识点\n")
                for r in rows:
                    f.write("%(abs)d,%(age)s,%(grade)s,%(stage)s,%(score).4f,"
                            "%(ideal).4f,%(equiv)s,%(gap)d,%(fat).4f,%(att).4f,"
                            "%(act)s,%(subj)s,%(topic)s\n" % r)
            return p
        except Exception:
            return None

    # -------------------------------------------- 按日档案(Word+Markdown) ---
    def day_doc_dir(self, engine):
        p = os.path.join(self.root, "数据集", day_label(abs_day_of(engine)))
        os.makedirs(p, exist_ok=True)
        return p

    def day_doc_blocks(self, label, base, snap, actions, videos, analyses):
        """组装当日学情档案内容(Word 与 Markdown 共用)。"""
        h1 = "%s 学情档案 · AI学生" % label
        blocks = [(h1 if False else "h1", h1),
                  ("p", "生成时间: %s | 本档案由 AI学生引擎自动生成, "
                        "服务于大模型后期数据存储与训练(可回读进化)。"
                        % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))]
        secs = [("一、基础信息", base), ("二、认知快照", snap),
                ("三、当日学习动作", actions or ["(当日暂无手动打卡)"]),
                ("四、视频片段", videos or ["(当日未录制)"]),
                ("五、双模型分析结果", analyses or ["(当日未分析)"])]
        sections = []
        for head, rows in secs:
            sections.append((head, rows))
            blocks.append(("h2", head))
            for r in rows:
                blocks.append(("li", r))
        return blocks, sections

    def _day_payloads(self, engine):
        p = self.day_json(engine)
        data = {}
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}
        base = data.get("基础") or {
            "绝对日": abs_day_of(engine), "年龄": age_str(engine.real_day),
            "学生": engine.student_name, "年级": engine.grade_label(),
            "认知阶段": engine.stage()[0]}
        snap = data.get("最新快照") or {}
        base_rows = ["%s: %s" % (k, v) for k, v in base.items()]
        snap_rows = (["维度: %s" % ", ".join("%s=%.3f" % (DIM_NAMES[k], v)
                                            for k, v in (snap.get("维度") or {}).items())]
                     if snap.get("维度") else [])
        for k in ("成长分", "理想分", "等效榜样", "差距天数", "疲劳", "专注", "知识点"):
            if snap.get(k) is not None:
                snap_rows.append("%s: %s" % (k, snap[k]))
        acts = ["%s | 动作:%s | 学科:%s | 知识点:%s" % (
            a.get("时间", ""), a.get("动作", ""), a.get("学科", ""),
            a.get("知识点", "")) for a in data.get("动作历史", [])]
        vids = ["%s | %s (%.0f秒)" % (v.get("时间", ""), os.path.basename(
            str(v.get("文件", ""))), float(v.get("时长秒") or 0))
            for v in data.get("视频片段", [])]
        ans = ["%s | 综合评分:%s\n    常规观察: %s\n    加强评分: %s" % (
            a.get("时间", ""), a.get("综合评分", "N/A"),
            (a.get("本地常规观察") or "(无)")[:120],
            (a.get("外部加强评分") or "(无)")[:120])
            for a in data.get("分析结果", [])]
        return base_rows, snap_rows, acts, vids, ans

    def archive_day(self, engine):
        """生成/更新当日档案: 文件夹 数据集/D#####_X岁X天/ 内放 .md/.docx/.json。"""
        try:
            label = day_label(abs_day_of(engine))
            d = self.day_doc_dir(engine)
            base_rows, snap_rows, acts, vids, ans = self._day_payloads(engine)
            blocks, sections = self.day_doc_blocks(
                label, base_rows, snap_rows, acts, vids, ans)
            md_build(os.path.join(d, "%s_学情档案.md" % label), label + " 学情档案",
                     sections)
            docx_build(os.path.join(d, "%s_学情档案.docx" % label),
                       label + " 学情档案", blocks)
            src = self.day_json(engine)
            if os.path.exists(src):
                import shutil
                shutil.copy(src, os.path.join(d, "%s.json" % label))
            return d
        except Exception:
            return None

    def row_to_blocks(self, r):
        """由轨迹行(压缩模拟)生成档案内容。"""
        label = day_label(r["abs"])
        base = ["绝对日: %d" % r["abs"], "年龄: %s" % r["age"],
                "年级: %s" % r["grade"], "认知阶段: %s" % r["stage"]]
        snap = ["成长分: %.4f/5 | 理想分: %.4f/5" % (r["score"], r["ideal"]),
                "等效榜样: %s | 差距: %+d天" % (r["equiv"], r["gap"]),
                "疲劳: %.3f | 专注: %.3f" % (r["fat"], r["att"]),
                "维度: %s" % ", ".join("%s=%.3f" % (DIM_NAMES[DIM_KEYS[i]], v)
                                     for i, v in enumerate(r.get("dims", []))
                                     if i < 5)]
        acts = ["压缩模拟执行「%s」: %s·%s" % (r["act"], r["subj"], r["topic"])]
        return self.day_doc_blocks(label, base, snap, acts, [], [])

    def build_all_docs(self, engine, progress=None, stop_flag=None):
        """把 6-18岁 4380 天逐日生成档案(文件夹+文件名自动命名), 返回统计。"""
        seen, ok = {}, 0
        rows = list(engine.traj_rows)
        total = len(rows)
        if progress:
            progress(0, total, "开始")
        for i, r in enumerate(rows):
            if stop_flag and stop_flag.is_set():
                break
            seen[r["abs"]] = r
        uniq = sorted(seen.values(), key=lambda r: r["abs"])
        for i, r in enumerate(uniq):
            if stop_flag and stop_flag.is_set():
                break
            try:
                label = day_label(r["abs"])
                d = os.path.join(self.root, "数据集", label)
                os.makedirs(d, exist_ok=True)
                blocks, sections = self.row_to_blocks(r)
                md_build(os.path.join(d, "%s_学情档案.md" % label),
                         label + " 学情档案", sections)
                docx_build(os.path.join(d, "%s_学情档案.docx" % label),
                           label + " 学情档案", blocks)
                with open(os.path.join(d, "%s.json" % label), "w",
                          encoding="utf-8") as f:
                    json.dump(r, f, ensure_ascii=False, indent=1)
                ok += 1
                if progress and (i % 100 == 0 or i == len(uniq) - 1):
                    progress(ok, len(uniq), None)
            except Exception:
                continue
        return ok, len(uniq)

    def build_corpus(self, engine):
        """生成大模型训练语料 jsonl(逐日一条, 含维度/动作/话题)。"""
        try:
            self.ensure()
            p = os.path.join(self.root, "数据集", "训练语料_4380天.jsonl")
            n = 0
            with open(p, "w", encoding="utf-8") as f:
                for r in engine.traj_rows:
                    f.write(json.dumps({
                        "abs_day": r["abs"], "age": r["age"], "grade": r["grade"],
                        "stage": r["stage"], "score": r["score"],
                        "ideal": r["ideal"], "gap": r["gap"],
                        "fatigue": r["fat"], "attention": r["att"],
                        "action": r["act"], "subject": r["subj"],
                        "topic": r["topic"], "dims": r.get("dims", [])},
                        ensure_ascii=False) + "\n")
                    n += 1
            return p, n
        except Exception:
            return None, 0

    # ------------------------------------------------ 回读与进化 ----
    def scan(self):
        """扫描数据仓库, 返回可回读统计(供引擎进化)。"""
        stats = {"days": 0, "docs": 0, "videos": 0, "analyses": 0, "latest": None}
        try:
            self.ensure()
            for f in os.listdir(os.path.join(self.root, "数据集")):
                fp = os.path.join(self.root, "数据集", f)
                if f.startswith("D") and f.endswith(".json") and os.path.isfile(fp):
                    stats["days"] += 1
                    stats["latest"] = fp
                elif os.path.isdir(fp):
                    n = len([x for x in os.listdir(fp) if x.endswith(".docx")])
                    stats["docs"] += n
            for sub in ("影像", "分析"):
                base = os.path.join(self.root, sub)
                if os.path.isdir(base):
                    for d in os.listdir(base):
                        dp = os.path.join(base, d)
                        if os.path.isdir(dp):
                            cnt = len(os.listdir(dp))
                            if sub == "影像":
                                stats["videos"] += cnt
                            else:
                                stats["analyses"] += cnt
            return stats
        except Exception:
            return stats

    def load_day(self, engine):
        """读取当前学习日的片段数据(json)。"""
        try:
            p = self.day_json(engine)
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return None

    def load_trajectory(self):
        """回读 4380天成长轨迹 CSV → 轨迹行列表(供数据驱动拟合/进化)。"""
        try:
            import csv
            p = os.path.join(self.root, "数据集", "成长轨迹_4380天.csv")
            if not os.path.exists(p):
                return []
            rows = []
            with open(p, "r", encoding="utf-8-sig", newline="") as f:
                rd = csv.DictReader(f)
                for r in rd:
                    try:
                        rows.append({
                            "abs": int(r["绝对日"]), "age": r["年龄"],
                            "grade": r["年级"], "stage": r["认知阶段"],
                            "score": float(r["成长分"]), "ideal": float(r["理想分"]),
                            "equiv": r["等效榜样"], "gap": int(r["差距天数"]),
                            "fat": float(r["疲劳"]), "att": float(r["专注"]),
                            "act": r["动作"], "subj": r["学科"],
                            "topic": r["知识点"]})
                    except Exception:
                        continue
            return rows
        except Exception:
            return []

    def write_manifest(self):
        """0-100岁 ai数据学生 通用数据结构说明(一次写入)。"""
        try:
            self.ensure()
            p = os.path.join(self.root, "数据集", "数据规范_0-100岁.txt")
            if os.path.exists(p):
                return p
            doc = (
                "AI学生数据仓库 · 0-100岁 ai数据学生(ai数据人) 通用数据结构规范\n"
                "=" * 60 + "\n"
                "1. 时间轴: 按出生第0天~第36500天(0-100岁)连续编号; 6-18岁K12段\n"
                "   为绝对日 2190~6569 (4380天, 12年×365天, 与专利一致)。\n"
                "2. 每日片段数据(三格式自动生成, 文件夹与文件名按日自动命名):\n"
                "   数据集/D#####_X岁X天/D#####_X岁X天_学情档案.md   (Markdown)\n"
                "   数据集/D#####_X岁X天/D#####_X岁X天_学情档案.docx (Word文档)\n"
                "   数据集/D#####_X岁X天/D#####.json               (结构化记录)\n"
                "3. 视频与画面: 影像/ 与 分析/ 目录按天存放, 文件名带第N天+时间戳。\n"
                "4. 成长轨迹: 数据集/成长轨迹_4380天.csv 逐日一行; 训练语料:\n"
                "   数据集/训练语料_4380天.jsonl (逐日一条, 可直接喂给大模型训练)。\n"
                "5. 回读进化: 程序启动时扫描本仓库, 按历史档案执行经验回放, 提升\n"
                "   学生保持率(记忆)等参数 —— 数据越积累, ai学生越聪明。\n"
                "6. 扩展: 同一数据结构可直接覆盖18-24岁(高等教育/职业训练)乃至\n"
                "   0-100岁全龄段, 汇聚后即为该学生的「ai数据人」; 行业化后成为\n"
                "   行业专有知识库, 与专利『ai数据人的通用数据结构』一致。\n"
                "=" * 60 + "\n")
            with open(p, "w", encoding="utf-8") as f:
                f.write(doc)
            return p
        except Exception:
            return None


    # ------------------------------------------------ 学习轨迹持久化(v3) ----
    def episodes_path(self):
        return os.path.join(self.root, "数据集", "learning_episodes.jsonl")

    def skills_path(self):
        return os.path.join(self.root, "数据集", "skill_states.json")

    def errors_path(self):
        return os.path.join(self.root, "数据集", "errors.jsonl")

    def memory_path(self):
        return os.path.join(self.root, "数据集", "memory_records.jsonl")

    def rating_path(self):
        return os.path.join(self.root, "数据集", "level_rating.json")

    def save_level_rating(self, engine):
        """落盘统一评价标准快照: 境界/段位/榜位/榜样等效年龄/九字秘法修为。"""
        try:
            self.ensure()
            with open(self.rating_path(), "w", encoding="utf-8") as f:
                json.dump(engine.level_rating(), f, ensure_ascii=False, indent=1)
            return self.rating_path()
        except Exception:
            return None

    def save_learning_trajectory(self, engine):
        """把 学习事件/技能状态/错误记录/记忆事件 落盘(增量追加, 可反复调用)。"""
        try:
            self.ensure()
            new_eps = engine.episodes[engine._episode_flushed:]
            if new_eps:
                with open(self.episodes_path(), "a", encoding="utf-8") as f:
                    for ep in new_eps:
                        f.write(json.dumps(ep.to_dict(), ensure_ascii=False) + "\n")
                engine._episode_flushed = len(engine.episodes)
            with open(self.skills_path(), "w", encoding="utf-8") as f:
                json.dump({sid: s.to_dict() for sid, s in engine.skills.items()},
                          f, ensure_ascii=False, indent=1)
            with open(self.errors_path(), "w", encoding="utf-8") as f:
                for r in engine.errors.values():
                    f.write(json.dumps(r.to_dict(), ensure_ascii=False) + "\n")
            new_mem = engine.memory_records[engine._memory_flushed:]
            if new_mem:
                with open(self.memory_path(), "a", encoding="utf-8") as f:
                    for m in new_mem:
                        f.write(json.dumps(m, ensure_ascii=False) + "\n")
                engine._memory_flushed = len(engine.memory_records)
            return {"episodes": len(new_eps), "skills": len(engine.skills),
                    "errors": len(engine.errors), "memory": len(new_mem)}
        except Exception:
            return None

    def load_learning_trajectory(self, engine):
        """启动回读: 恢复技能状态/错误记录/历史学习事件(经验回放与数据驱动进化)。"""
        loaded = {"skills": 0, "errors": 0, "episodes": 0, "memory": 0}
        try:
            self.ensure()
            sp = self.skills_path()
            if os.path.exists(sp):
                with open(sp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    for sid, d in data.items():
                        engine.skills[sid] = SkillState.from_dict(d)
                    loaded["skills"] = len(data)
            ep_p = self.episodes_path()
            if os.path.exists(ep_p):
                with open(ep_p, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            engine.episodes.append(LearningEpisode.from_dict(json.loads(line)))
                            loaded["episodes"] += 1
                        except Exception:
                            pass
                engine._episode_flushed = len(engine.episodes)
            er_p = self.errors_path()
            if os.path.exists(er_p):
                with open(er_p, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            r = ErrorRecord.from_dict(json.loads(line))
                            engine.errors[r.key()] = r
                            loaded["errors"] += 1
                        except Exception:
                            pass
            mem_p = self.memory_path()
            if os.path.exists(mem_p):
                with open(mem_p, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            engine.memory_records.append(json.loads(line))
                            loaded["memory"] += 1
                        except Exception:
                            pass
                engine._memory_flushed = len(engine.memory_records)
        except Exception:
            pass
        return loaded


def vision_capable(model_name):
    """粗略判断模型是否支持图像输入(视觉模型)。"""
    n = (model_name or "").lower()
    for k in ("vl", "vision", "llava", "minicpm", "4o", "4v", "glm-4v",
              "qwen-vl", "qwen2-vl", "qwen2.5-vl", "gemini", "claude",
              "internvl", "moondream", "deepseek-vl", "gpt-5", "step-",
              "pixtral", "yi-vl", "cogvlm", "omni", "phi-3.5-vision",
              "phi-4-multimodal", "vision-preview", "multimodal", "janus"):
        if k in n:
            return True
    return False


class CameraWorker(threading.Thread):
    """摄像头采集线程: 预览帧 + 画面统计 + 视频录制(可选), 全程守护线程。"""

    def __init__(self, panel, source):
        super().__init__(daemon=True)
        self.panel = panel
        self.source = source
        self.stop_evt = threading.Event()
        self.fail_msg = None
        self.writer = None
        self.rec_path = None
        self.frames_total = 0

    def stop(self):
        self.stop_evt.set()

    def run(self):
        global cv2
        app = self.panel.app
        try:
            if not HAVE_CV2:
                raise RuntimeError("程序缺少 OpenCV 组件(打包版应内置), 无法打开摄像头")
            if self.source is None or str(self.source).strip() == "":
                raise RuntimeError("摄像头源为空")
            src = str(self.source).strip()
            cap = None
            used_backend = "ANY"
            if src.isdigit():
                idx = int(src)
                # 后端链式回退: DSHOW → MSMF → ANY (兼容各机型/驱动)
                tried = []
                for bk in ("DSHOW", "MSMF", "ANY"):
                    try:
                        if bk == "DSHOW":
                            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
                        elif bk == "MSMF":
                            cap = cv2.VideoCapture(idx, cv2.CAP_MSMF)
                        else:
                            cap = cv2.VideoCapture(idx)
                        if cap.isOpened():
                            used_backend = bk
                            break
                        tried.append(bk)
                        cap.release()
                        cap = None
                    except Exception:
                        tried.append(bk)
                        cap = None
                if cap is None or not cap.isOpened():
                    raise RuntimeError(self._fail_hint(tried))
            else:
                cap = cv2.VideoCapture(src)
                used_backend = "URL/RTSP"
                if not cap.isOpened():
                    raise RuntimeError("无法打开摄像头源(%s)。请检查 RTSP/HTTP 地址、账号密码与网络, "
                                       "或改回本机摄像头编号 0" % src)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
            prev_gray = None
            tick = 0
            no_frame = 0
            first_frame_done = False
            while not self.stop_evt.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    no_frame += 1
                    if no_frame >= 40:      # ~4秒无画面 → 判定失败(占用/隐私/权限)
                        raise RuntimeError(
                            "摄像头已打开但取不到画面。常见原因: ①Windows隐私设置禁止桌面应用使用摄像头"
                            "(设置→隐私和安全性→摄像头→开启「允许桌面应用访问摄像头」) ②摄像头正被其他"
                            "程序占用(视频会议/浏览器/OBS/本程序多开) ③安全软件拦截。处理后重新打开即可。")
                    time.sleep(0.1)
                    continue
                no_frame = 0
                if not first_frame_done:
                    first_frame_done = True
                    app.push_ui(lambda: self.panel.on_first_frame(used_backend))
                # 画面统计(活跃度/亮度), 用于文本类模型的常规分析
                small = cv2.resize(frame, (80, 56))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                bri = float(gray.mean()) / 255.0
                act = 0.0
                if prev_gray is not None:
                    act = float(cv2.absdiff(gray, prev_gray).mean()) / 255.0
                prev_gray = gray
                self.panel.last_metrics = (round(act, 3), round(bri, 3))
                self.panel.last_frame = frame
                # 预览(镜像)帧
                disp = cv2.flip(frame, 1)
                rgb = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
                if HAVE_PIL:
                    img = Image.fromarray(rgb)
                    img = img.resize((self.panel.pw, self.panel.ph), Image.LANCZOS)
                    try:
                        self.panel.fq.put_nowait((img, self.frames_total))
                    except Exception:
                        try:
                            self.panel.fq.get_nowait()
                        except Exception:
                            pass
                        try:
                            self.panel.fq.put_nowait((img, self.frames_total))
                        except Exception:
                            pass
                # 录制
                if self.panel.rec_requested and self.writer is None:
                    if self._open_writer(frame):
                        app.push_ui(lambda: self.panel.on_record_started(self.rec_path))
                if self.panel.rec_requested and self.writer is not None:
                    self.writer.write(frame)
                    self.frames_total += 1
                elif not self.panel.rec_requested and self.writer is not None:
                    self._close_writer()
                    app.push_ui(lambda: self.panel.on_record_stopped(self.rec_path, self.frames_total))
                    self.frames_total = 0
                tick += 1
                if tick % 90 == 0:      # 每~10s 推送一条视觉感知事件
                    app.push_ui(lambda a=act, b=bri:
                                app.think("CAM", "📷 视觉感知: 画面活跃度%.0f%%, 亮度%.0f%% "
                                                  "(用于本地模型常规学情分析)" % (a * 100, b * 100)))
                time.sleep(0.09)
        except Exception as e:
            self.fail_msg = str(e)
        finally:
            self._close_writer()
            try:
                cap.release()
            except Exception:
                pass
            app.push_ui(self.panel.on_worker_end)
            if self.fail_msg:
                app.push_ui(lambda: self.panel.on_worker_fail(self.fail_msg))

    def _open_writer(self, first_frame):
        try:
            h, w = first_frame.shape[:2]
            w4 = (w // 2) * 2
            h4 = (h // 2) * 2
            path = None
            try:                                    # 数据仓库按天存放
                path = self.panel.app.vault.video_path(self.panel.app.engine)
            except Exception:
                path = None
            if not path:
                name = ascii_safe(self.panel.app.engine.student_name, "student")
                os.makedirs(CAM_DIR, exist_ok=True)
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                path = os.path.join(CAM_DIR, "record_%s_%s.mp4" % (name, ts))
            # 先写到英文临时路径(规避 cv2.VideoWriter 中文路径静默失败), 停止后搬运
            temp_dir = os.path.join(CAM_DIR, "temp")
            try:
                os.makedirs(temp_dir, exist_ok=True)
            except Exception:
                temp_dir = CAM_DIR
            for codec, ext in (("mp4v", "mp4"), ("MJPG", "avi")):
                try:
                    tmp = os.path.join(temp_dir,
                                       "rec_%s.%s" % (uuid.uuid4().hex, ext))
                    wr = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*codec), 12.0,
                                         (w4, h4))
                    if wr.isOpened():
                        self.writer = wr
                        self.rec_tmp = tmp
                        self.rec_path = path if ext == "mp4" else \
                            path.replace(".mp4", ".avi")
                        return True
                except Exception:
                    continue
            return False
        except Exception:
            return False

    def _close_writer(self):
        try:
            if self.writer is not None:
                self.writer.release()
        except Exception:
            pass
        self.writer = None
        # 英文临时文件 → 最终(可能含中文)路径: Python 文件操作支持中文, OpenCV 不参与
        tmp = getattr(self, "rec_tmp", None)
        dst = getattr(self, "rec_path", None)
        self.rec_tmp = None
        if tmp and dst:
            try:
                d = os.path.dirname(dst)
                if d:
                    os.makedirs(d, exist_ok=True)
                if os.path.exists(tmp):
                    shutil.move(tmp, dst)
            except Exception:
                try:
                    os.replace(tmp, dst)
                except Exception:
                    pass


def re_safe_name(name):
    import re as _re
    return _re.sub(r"[\\/:*?\"<>| ]+", "_", str(name or "学生")).strip("_") or "学生"


# ================================ 中文路径 / 视觉 / 网络 兼容工具 =============
# 背景: Windows 下 OpenCV 对含中文的路径支持差 —— cv2.imwrite / cv2.VideoCapture /
#      cv2.VideoWriter 经常"静默失败"(不报错, 但文件没写出来)。以下工具统一规避:
#      ① 视频先复制到英文临时目录再交给 OpenCV; ② 图片一律 imencode+tofile /
#      fromfile+imdecode; ③ 文件名统一转 ASCII 安全字符; ④ 密钥只显示首尾4位。

def ascii_safe(name, default="file", keep=48):
    """把(可能含中文的)名称转成 ASCII 安全文件名, 保持可读且唯一。"""
    raw = str(name or "")
    s = re.sub(r"[^0-9A-Za-z_-]+", "_", raw).strip("_")
    s = re.sub(r"_{2,}", "_", s)[:keep].strip("_")
    if not s:
        s = "%s_%s" % (default,
                       hashlib.md5(raw.encode("utf-8", "ignore")).hexdigest()[:6])
    return s


def mask_key(key):
    """思考区/日志中不出现完整 API Key(只保留前4位与后4位)。"""
    k = str(key or "").strip()
    if not k:
        return "(未配置)"
    if len(k) <= 8:
        return "*" * len(k)
    return "%s****%s" % (k[:4], k[-4:])


def imwrite_u(path, img, quality=88):
    """写图片: imencode + tofile(兼容中文路径, 不依赖 cv2.imwrite)。"""
    if img is None or not HAVE_CV2:
        return False
    try:
        ok, buf = cv2.imencode(".jpg", img,
                               [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        if not ok:
            return False
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        buf.tofile(path)                 # numpy 走宽字符 API, 支持中文路径
        return True
    except Exception:
        return False


def imread_u(path):
    """读图片: fromfile + imdecode(兼容中文路径)。"""
    import numpy as np
    try:
        data = np.fromfile(path, dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None


def b64_image(path):
    """读取图片文件返回 base64 字符串(供视觉模型使用)。"""
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")
    except Exception:
        return None


def stage_video(path):
    """把(可能含中文路径的)视频复制到英文临时目录, 返回(临时路径, 临时目录)。"""
    ext = os.path.splitext(str(path))[1].lower()
    if ext not in (".mp4", ".avi", ".mov", ".mkv", ".wmv", ".flv", ".m4v",
                   ".webm", ".mpg", ".mpeg", ".ts", ".3gp"):
        ext = ".mp4"
    temp_dir = os.path.join(CAM_DIR, "temp")
    os.makedirs(temp_dir, exist_ok=True)
    dst = os.path.join(temp_dir, "input_%s%s" % (uuid.uuid4().hex, ext))
    shutil.copyfile(path, dst)
    return dst, temp_dir


def parse_score(text):
    """从模型回复中提取 0-100 专注评分(取不到返回 None)。"""
    t = str(text or "")
    for pat in (r"专注评分[:：]?\s*(\d{1,3})", r"评分[:：]?\s*(\d{1,3})",
                r"score[^0-9]{0,6}(\d{1,3})", r"(?<!\d)(\d{1,3})(?!\d)\s*分"):
        m = re.search(pat, t, re.I)
        if m:
            try:
                v = int(m.group(1))
                if 0 <= v <= 100:
                    return v
            except Exception:
                pass
    return None


# =========================================== 上传视频 → 双模型 → 档案 =========
# 链路: 中文路径视频 → 英文临时副本 → 采样6帧+蒙太奇 → 本地常规观察 ‖ 外部加强
#      评分 → Word/Markdown/JSON 档案。GUI 与 --test-video 共用这一份实现。

VIDEO_SAMPLES = 6


def video_default_cfg():
    """两个模型通道的配置: 配置文件 + 环境变量兜底(不硬编码任何密钥)。

    可选环境变量: AI_STUDENT_API_URL / AI_STUDENT_API_KEY / AI_STUDENT_API_MODEL
                   AI_STUDENT_LOCAL_BASE / AI_STUDENT_LOCAL_MODEL
    """
    c = cfg_load()
    loc = c.get("local", {}) or {}
    rem = c.get("remote", {}) or {}
    return {"local_base": str(os.environ.get("AI_STUDENT_LOCAL_BASE")
                              or loc.get("base") or LOCAL_DEFAULT),
            "local_model": str(os.environ.get("AI_STUDENT_LOCAL_MODEL")
                               or loc.get("model") or LOCAL_MODEL_DEFAULT),
            "remote_url": str(os.environ.get("AI_STUDENT_API_URL")
                              or rem.get("url") or ""),
            "remote_key": str(os.environ.get("AI_STUDENT_API_KEY")
                              or rem.get("key") or ""),
            "remote_model": str(os.environ.get("AI_STUDENT_API_MODEL")
                                or rem.get("model") or "")}


def resolved_cfg(cfg=None):
    """界面快照(可能为空或读取失败) + 配置文件/环境变量兜底; 空值不覆盖有效值。"""
    out = video_default_cfg()
    for k, v in (cfg or {}).items():
        if str(v or "").strip():
            out[k] = v
    return out


def _video_info_line(info, vision_ok=True):
    """画面统计一行描述; 模型不支持视觉时明确写出降级说明。"""
    s_ = ("时长%.0f秒, 采样%d帧, 画面活跃度%.0f%%, 亮度%.0f%%"
          % (info.get("时长秒", 0), info.get("采样帧", 0),
             info.get("活跃度均值", 0) * 100, info.get("亮度均值", 0) * 100))
    if not vision_ok:
        s_ += "，当前模型不支持图像输入，以下为画面统计与采样说明。"
    return s_


def run_video_analysis(path, cfg=None, log=None, on_stage=None, do_remote=True):
    """完整视频分析链路(无 GUI 依赖, 便于命令行验证)。

    返回 dict: ok / folder / info / local / remote / score / files / error。
    任何一路失败都不中断: 档案照常生成, 失败原因写入档案与思考区。
    """
    cfg = resolved_cfg(cfg)
    res = {"ok": False, "folder": None, "info": {}, "local": "", "remote": "",
           "score": None, "files": [], "error": "", "temp": None}

    def say(kind, msg):
        if log:
            try:
                log(kind, msg)
            except Exception:
                pass

    def stage(msg):
        if on_stage:
            try:
                on_stage(msg)
            except Exception:
                pass

    if not HAVE_CV2:
        res["error"] = "缺少 OpenCV(opencv-python) 组件, 无法读取视频"
        say("CAM", "⚠ " + res["error"])
        return res
    src = str(path or "")
    if not src or not os.path.exists(src):
        res["error"] = "找不到视频文件: %s" % src
        say("CAM", "⚠ " + res["error"])
        return res
    temp_video = None
    try:
        # ① 复制到英文临时路径(规避 OpenCV 中文路径静默失败)
        stage("采样中: 复制到英文临时路径…")
        temp_video, _tdir = stage_video(src)
        res["temp"] = temp_video
        say("SYS", "① 视频已复制到英文临时路径: %s" % os.path.basename(temp_video))
        cap = cv2.VideoCapture(temp_video)
        try:
            if not cap.isOpened():
                raise RuntimeError("OpenCV 无法打开该视频(格式不支持或文件损坏)")
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 25.0
            dur = total / fps
            fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            n = min(VIDEO_SAMPLES, max(2, total))
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            safe = ascii_safe(os.path.splitext(os.path.basename(src))[0], "video")
            folder = os.path.join(CAM_DIR, "上传视频", "%s_%s" % (safe, ts))
            os.makedirs(folder, exist_ok=True)
            idxs = [int(total * (i + 0.5) / n) for i in range(n)]
            frames, acts, saved = [], [], []
            prev_gray = None
            for i, idx in enumerate(idxs):
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, fr = cap.read()
                if not ok or fr is None:
                    continue
                frames.append(fr)
                small = cv2.resize(fr, (80, 56))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                bri = float(gray.mean()) / 255.0
                act = 0.0
                if prev_gray is not None:
                    act = float(cv2.absdiff(gray, prev_gray).mean()) / 255.0
                prev_gray = gray
                acts.append((act, bri))
                fp = os.path.join(folder, "frame_%02d.jpg" % (i + 1))   # 英文名
                if imwrite_u(fp, fr):
                    saved.append(fp)
        finally:
            cap.release()
        if not frames:
            raise RuntimeError("视频没有可解码的画面(采样帧全为空)")
        say("SENSE", "② 采样完成: %d 帧已保存(frame_01.jpg…)" % len(saved))
        act_avg = sum(a for a, _b in acts) / max(1, len(acts))
        bri_avg = sum(b for _a, b in acts) / max(1, len(acts))
        while len(frames) < 6:                    # 帧数不足时补齐 2x3 蒙太奇
            frames.append(frames[-1])
        rows = [cv2.hconcat(frames[0:3]), cv2.hconcat(frames[3:6])]
        montage = None
        for r in rows:
            r2 = cv2.resize(r, (900, max(1, int(900 * r.shape[0] / r.shape[1]))))
            montage = r2 if montage is None else cv2.vconcat([montage, r2])
        mp = os.path.join(folder, "montage.jpg")
        if imwrite_u(mp, montage):
            saved.append(mp)
        b64 = b64_image(mp)
        info = {"文件": os.path.basename(src), "时长秒": round(dur, 1),
                "帧率": round(fps, 1), "总帧": total,
                "分辨率": "%dx%d" % (fw, fh), "采样帧": len(acts),
                "活跃度均值": round(act_avg, 3), "亮度均值": round(bri_avg, 3)}
        res["info"] = info
        # ② 双通道并行: 本地Ollama(常规观察) ‖ 外部API(加强评分)
        ev1, ev2 = threading.Event(), threading.Event()

        def chan_local():
            base = cfg.get("local_base") or LOCAL_DEFAULT
            lmodel = cfg.get("local_model") or LOCAL_MODEL_DEFAULT
            try:
                stage("调用本地模型(常规观察): %s" % lmodel)
                vis = lmodel if vision_capable(lmodel) else None
                prompt = ("你是「AI学生」学习行为分析员。这是学生上传的一段学习视频"
                          "(%s)。请给出『常规观察结论』: 学生在视频中的学习状态、"
                          "可能的行为模式与改进建议(≤150字, 中文, 不编造细节)。"
                          % _video_info_line(info))
                if vis and b64:
                    res["local"] = LLMClient.ollama_chat(
                        base, vis, [{"role": "user", "content": prompt}],
                        image_b64=b64, timeout=300).strip()
                    say("MODEL", "③ 本地视觉模型 %s 完成常规观察" % vis)
                else:
                    res["local"] = LLMClient.ollama_chat(
                        base, lmodel, [{"role": "user", "content": prompt}],
                        timeout=300).strip()
                    say("MODEL", "③ 本地模型 %s(文本通道)完成常规观察" % lmodel)
            except Exception as e:
                res["local"] = "常规分析失败: %s" % e
                say("MODEL", "⚠ 本地常规观察失败(不影响档案生成): %s" % e)
            finally:
                ev1.set()

        def chan_remote():
            url = (cfg.get("remote_url") or "").strip()
            key = (cfg.get("remote_key") or "").strip()
            model = (cfg.get("remote_model") or "").strip()
            try:
                if not do_remote or not (url and model):
                    res["remote"] = ("外部 API 未配置, 加强评分跳过"
                                     "(请在「🔑API密钥/模型设置」填 地址+密钥+模型)")
                    say("MODEL", "⚠ 外部 API 未配置, 加强评分跳过; 请点工具栏"
                                 "「🔑API密钥」填写 地址/密钥/模型 后重试(档案已生成)")
                    return
                stage("调用外部 API(加强评分): %s" % model)
                vok = vision_capable(model)
                say("MODEL", "④ 外部通道: 模型 %s · 密钥 %s · 视觉输入 %s"
                    % (model, mask_key(key), "是" if (vok and b64) else "否"))
                prompt = ("你是教育评估专家。基于学生上传学习视频的多帧采样(%s), "
                          "给出加强评估:\n专注评分: 0-100整数\n状态等级: 高度专注/"
                          "基本专注/轻度分心/明显走神/疲劳困倦\n一句话建议: ≤40字"
                          % _video_info_line(info, bool(vok and b64)))
                if vok and b64:
                    res["remote"] = LLMClient.remote_chat_vision(
                        url, key, model, prompt, b64, timeout=300).strip()
                else:
                    res["remote"] = LLMClient.remote_chat(
                        url, key, model, [{"role": "user", "content": prompt}],
                        timeout=300).strip()
                res["score"] = parse_score(res["remote"])
                say("MODEL", "⑤ 外部加强评分完成%s" % (
                    " · 专注评分 %s" % res["score"]
                    if res["score"] is not None else ""))
            except Exception as e:
                res["remote"] = "加强评分失败: %s" % e
                say("MODEL", "⚠ 外部加强评分失败(不影响档案生成): %s" % e)
            finally:
                ev2.set()

        t1 = threading.Thread(target=chan_local, daemon=True)
        t2 = threading.Thread(target=chan_remote, daemon=True)
        t1.start()
        t2.start()
        ev1.wait(420)
        ev2.wait(420)
        # ③ 生成 AI学生档案: Word + Markdown + JSON
        stage("生成档案: Word / Markdown / JSON…")
        label = "AI学生档案_%s" % ts
        secs = [("一、视频信息", ["%s: %s" % (k, v) for k, v in info.items()]),
                ("二、常规观察(本地模型)", [res["local"] or "(未执行)"]),
                ("三、加强评分(外部API)", [res["remote"] or "(未执行)"]),
                ("四、综合建议", [
                    "专注评分: %s" % (res["score"]
                                      if res["score"] is not None else "未取得"),
                    "本地通道看行为、外部通道做量化, 两者互为校验; "
                    "评分已同步驱动成长进度条。",
                    "请结合视频中的实际学习行为调整学习节奏与休息安排。"])]
        md_p = os.path.join(folder, "%s.md" % label)
        md_build(md_p, label, secs)
        blk = [("p", "视频: %s | %s" % (info["文件"], _video_info_line(info)))]
        for head, rows_ in secs:
            blk.append(("h2", head))
            for r in rows_:
                blk.append(("li", r))
        imgs = [(mp, "多帧蒙太奇(采样帧拼贴)")]
        for p in saved[:3]:
            if p != mp and p.endswith(".jpg"):
                imgs.append((p, "采样帧"))
        dx_p = os.path.join(folder, "%s.docx" % label)
        docx_build_rich(dx_p, label, blk, images=imgs)
        js_p = os.path.join(folder, "%s.json" % label)
        with open(js_p, "w", encoding="utf-8") as f:
            json.dump({"信息": info, "常规观察": res["local"],
                       "加强评分": res["remote"], "综合评分": res["score"],
                       "采样帧": [os.path.basename(x) for x in saved],
                       "生成时间": datetime.datetime.now().strftime(
                           "%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
        res["folder"] = folder
        res["files"] = [dx_p, md_p, js_p] + saved
        res["ok"] = True
        say("SYS", "⑥ 档案已生成(Word/Markdown/JSON/采样帧/蒙太奇): %s" % folder)
    except Exception as e:
        res["error"] = str(e)
        say("CAM", "⚠ 视频分析失败: %s" % e)
    finally:
        try:
            if temp_video and os.path.exists(temp_video):
                os.remove(temp_video)             # 清理临时视频
        except Exception:
            pass
    return res


class CameraPanel(tk.Frame):
    """右上角摄像头模块: 一键打开 / 录制存储 / 本地+外部双模型视觉分析。"""

    def __init__(self, master, app):
        super().__init__(master, bg=PANEL, highlightbackground=EDGE,
                         highlightthickness=1, width=352)
        self.app = app
        self.pack_propagate(False)
        self.worker = None
        self.rec_requested = False
        self.recording = False
        self.analyzing = False
        self.last_frame = None
        self.last_metrics = (0.0, 0.0)
        self.fq = queue.Queue(maxsize=2)
        self._photo = None
        self.pw, self.ph = 336, 176

        # ---- 标题行 ----
        head = tk.Frame(self, bg=PANEL2)
        head.pack(fill="x")
        tk.Canvas(head, width=10, height=14, bg=PANEL2, highlightthickness=0) \
            .pack(side="left", padx=(10, 4), pady=8)
        tk.Label(head, text="📷 摄像头 · 视觉学情感知", bg=PANEL2, fg=TXT,
                 font=(FONT, 10, "bold")).pack(side="left")
        self.st_label = tk.Label(head, text="待开启", bg=PANEL2, fg=SUB,
                                 font=(FONT, 8))
        self.st_label.pack(side="right", padx=8)

        # ---- 画面 ----
        self.video = tk.Label(self, bg="#050A14", fg=SUB, text="",
                              font=(FONT, 9), compound="center",
                              anchor="center")
        self.video.pack(fill="x", padx=6, pady=(4, 2))
        self.draw_placeholder("摄像头未开启\n点击下方「一键打开摄像头」\n支持外接: 源填 1/2… 或 RTSP/HTTP 地址")

        # ---- 按钮行1 ----
        r1 = tk.Frame(self, bg=PANEL)
        r1.pack(fill="x", padx=6)
        self.open_btn = tk.Button(r1, text="📷 一键打开摄像头", command=self.toggle,
                                  bg="#1C2433", fg=ACC, relief="flat",
                                  font=(FONT, 9, "bold"), cursor="hand2")
        self.open_btn.pack(side="left", expand=True, fill="x", padx=(0, 2))
        self.rec_btn = tk.Button(r1, text="● 开始录制", command=self.rec_toggle,
                                 bg="#26221C", fg="#C2B08C", relief="flat",
                                 font=(FONT, 9, "bold"), cursor="hand2",
                                 state="disabled")
        self.rec_btn.pack(side="left", expand=True, fill="x", padx=2)
        self.ai_btn = tk.Button(r1, text="🤖 AI双模型分析", command=self.ai_analyze,
                                bg="#1C2622", fg="#9DB9A8", relief="flat",
                                font=(FONT, 9, "bold"), cursor="hand2",
                                state="disabled")
        self.ai_btn.pack(side="left", expand=True, fill="x", padx=(2, 0))

        # ---- 按钮行2 ----
        r2 = tk.Frame(self, bg=PANEL)
        r2.pack(fill="x", padx=6, pady=(2, 0))
        tk.Label(r2, text="源:", bg=PANEL, fg=SUB, font=(FONT, 8)).pack(side="left")
        self.src_var = tk.StringVar(value="0")
        e = tk.Entry(r2, textvariable=self.src_var, bg="#0E131B", fg=TXT,
                     relief="flat", font=(FONT, 8), width=7)
        e.pack(side="left", padx=(2, 2))
        self.apply_btn = tk.Button(r2, text="应用", command=self.apply_source,
                                   bg=PANEL2, fg=ACC, relief="flat",
                                   font=(FONT, 8), cursor="hand2")
        self.apply_btn.pack(side="left")
        self.rec_lab = tk.Label(r2, text="未在录制", bg=PANEL, fg=SUB,
                                font=(FONT, 8), anchor="w")
        self.rec_lab.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.folder_btn = tk.Button(r2, text="📂记录夹", command=self.open_folder,
                                    bg=PANEL2, fg=ACC, relief="flat",
                                    font=(FONT, 8), cursor="hand2")
        self.folder_btn.pack(side="right")

        # ---- 算力通道 / 实时同步分析行 ----
        r3 = tk.Frame(self, bg=PANEL)
        r3.pack(fill="x", padx=6, pady=(3, 0))
        tk.Label(r3, text="☁ 算力:", bg=PANEL, fg=SUB, font=(FONT, 8)) \
            .pack(side="left")
        self.cloud_var = tk.StringVar(value="本机优先")
        cb = ttk.Combobox(r3, textvariable=self.cloud_var, width=11,
                          values=("本机优先", "阿里云百炼·视觉", "阿里云EAS·自定义"),
                          state="readonly", font=(FONT, 8))
        cb.pack(side="left", padx=(2, 6))
        cb.bind("<<ComboboxSelected>>", self.cloud_selected)
        self.assess_btn = tk.Button(r3, text="⚡本机算力评估", command=self.assess_local,
                                    bg=PANEL2, fg=ACC, relief="flat",
                                    font=(FONT, 8), cursor="hand2")
        self.assess_btn.pack(side="left")
        self.rt_var = tk.BooleanVar(value=False)
        tk.Checkbutton(r3, text="🔄实时双模型同步分析", variable=self.rt_var,
                       command=self.rt_toggle, bg=PANEL, fg=TXT,
                       selectcolor=PANEL2, activebackground=PANEL,
                       activeforeground=TXT, font=(FONT, 8), cursor="hand2",
                       relief="flat", bd=0, highlightthickness=0) \
            .pack(side="right")
        self.rt_iv = tk.Spinbox(r3, from_=8, to=240, increment=5, width=3,
                                bg=INPUT_BG, fg=TXT, relief="flat",
                                buttonbackground="#202634", font=(FONT, 8))
        self.rt_iv.delete(0, "end")
        self.rt_iv.insert(0, "15")
        self.rt_iv.pack(side="right", padx=(2, 0))
        tk.Label(r3, text="秒/轮", bg=PANEL, fg=SUB, font=(FONT, 8)) \
            .pack(side="right", padx=(0, 4))

        # ---- 状态提示 ----
        self.info = tk.Label(self, text="分析链路: 本地常规观察 ‖ 外部加强评分(双通道并行) → 实时刷新进度条",
                             bg=PANEL, fg="#6B7482", font=(FONT, 7), anchor="w")
        self.info.pack(fill="x", padx=8, pady=(2, 4))
        # 实时分析循环句柄
        self._rt_job = None
        self._closing = False
        self.llm_tok_s = 0.0
        self._tok_ema = None

    # ------------------------------------------------ 基础控制 ----------
    def draw_placeholder(self, text):
        self.video.configure(image="", text=text, fg=SUB)

    def cam_active(self):
        return self.worker is not None and self.worker.is_alive()

    def toggle(self):
        if self.cam_active():
            self.stop_camera()
        else:
            self.start_camera()

    def start_camera(self):
        if self.cam_active():
            return
        if self.rec_requested:
            self.rec_requested = False
        self.draw_placeholder("正在打开摄像头…")
        self.st_label.configure(text="打开中…", fg=WARN)
        self.worker = CameraWorker(self, self.src_var.get())
        self.worker.start()

    def stop_camera(self):
        if self.worker is not None:
            w = self.worker
            self.worker = None
            if self.rec_requested:
                self.rec_requested = False
            w.stop()
        self.recording = False
        self.rec_btn.configure(text="● 开始录制", state="disabled")
        self.ai_btn.configure(state="disabled")
        self.st_label.configure(text="已关闭", fg=SUB)
        self.rec_lab.configure(text="未在录制", fg=SUB)
        self.draw_placeholder("摄像头已关闭\n再次点击「一键打开摄像头」")

    def apply_source(self):
        self.stop_camera()
        self.start_camera()

    def on_worker_end(self):
        if self.worker is None or not self.worker.is_alive():
            self.worker = None
            self.recording = False
            self.rec_btn.configure(text="● 开始录制", state="disabled")
            self.ai_btn.configure(state="disabled")

    def on_worker_fail(self, msg):
        self.worker = None
        self.st_label.configure(text="打开失败", fg=BAD)
        self.draw_placeholder("摄像头打开失败\n%s" % msg)
        self.app.think("CAM", "⚠ 摄像头打开失败: %s" % msg)

    # ------------------------------------------------ 视频帧显示 ----------
    def tick(self):
        """由 App 每 ~70ms 调用: 显示最新预览帧。"""
        try:
            img, _n = self.fq.get_nowait()
        except Exception:
            return
        if HAVE_PIL:
            self._photo = ImageTk.PhotoImage(img)
            self.video.configure(image=self._photo, text="")

    # ------------------------------------------------ 录制控制 ----------
    def rec_toggle(self):
        if not self.cam_active():
            return
        if not self.recording and not self.rec_requested:
            self.rec_requested = True
            self.rec_btn.configure(text="◼ 停止录制", bg="#291E1E", fg="#C09B9B")
            self.rec_lab.configure(text="等待写入…", fg=WARN)
        elif self.recording:
            self.rec_requested = False
            self.rec_btn.configure(text="● 开始录制", bg="#26221C", fg="#C2B08C")
            self.rec_lab.configure(text="正在保存…", fg=WARN)
        # recording 状态由 worker 线程回调切换

    def on_record_started(self, path):
        self.recording = True
        self.rec_lab.configure(text="● 录制中: %s" % os.path.basename(path), fg=OK)
        self.st_label.configure(text="录制中", fg=OK)
        self.app.think("CAM", "🎥 开始录制学习影像 → %s" % path)

    def on_record_stopped(self, path, frames):
        self.recording = False
        self.rec_btn.configure(text="● 开始录制", bg="#26221C", fg="#C2B08C")
        self.rec_lab.configure(text="已保存 %d 帧" % frames, fg=SUB)
        self.st_label.configure(text="待开启" if not self.cam_active() else "运行中", fg=SUB)
        try:                                # 按学习日写入视频片段索引
            self.app.vault.record_day(self.app.engine, "video", {
                "文件": path, "帧数": frames, "时长秒": round(frames / 12.0, 1),
                "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        except Exception:
            pass
        self.app.think("CAM", "💾 录制完成: %s (%d帧≈%.0f秒) — 已按学习日归档至数据仓库"
                       % (path, frames, frames / 12.0))

    def open_folder(self):
        try:
            os.makedirs(CAM_DIR, exist_ok=True)
            os.startfile(CAM_DIR)
        except Exception as e:
            self.app.think("CAM", "⚠ 无法打开记录夹: %s" % e)

    # ------------------------------------------------ 双模型并行视觉分析 ----
    def ai_analyze(self):
        """单帧双模型同步分析(并行: 本地‖外部)。"""
        if self.analyzing:
            return
        if not self.cam_active():
            self.app.toast("📷 摄像头未开启", "请先点击「一键打开摄像头」, 再进行视觉分析", WARN)
            return
        self._cycle("单帧双模型分析")

    def rt_toggle(self):
        """🔄 实时双模型同步分析开关。"""
        if self.rt_var.get():
            if not self.cam_active():
                self.start_camera()
            self.app.toast("🔄 实时同步分析已开启",
                           "每 %s 秒对实时画面做一轮「本地‖外部」双模型并行分析, 结果实时刷新进度条"
                           % self.rt_iv.get(), OK)
            self.app.cfg_dirty()
        else:
            self.app.toast("🔄 实时同步分析已关闭", "", SUB)
            self.app.cfg_dirty()
        self._rt_pump()

    def _rt_pump(self):
        if not self.rt_var.get() or self._closing:
            return
        delay = 1200 if not self.cam_active() else 400
        try:
            interval = max(5, min(600, int(self.rt_iv.get()))) * 1000
        except Exception:
            interval = 15000
        self._rt_job = self.app.root.after(delay, self._rt_step)
        self._rt_interval_ms = interval

    def _rt_step(self):
        self._rt_job = None
        if not self.rt_var.get():
            return
        if self.analyzing:
            self._rt_pump()          # 上一轮仍在跑 → 稍后再来, 不重叠
            return
        if not self.cam_active():
            self._rt_pump()
            return
        self._cycle("实时轮")
        self._rt_job = self.app.root.after(self._rt_interval_ms, self._rt_step)

    def _capture_snap(self):
        if not self.cam_active():
            return None
        frame = self.last_frame
        if frame is None or not HAVE_CV2:
            return None
        if self.recording or self.rec_requested:
            self.rec_requested = False
        try:
            snap = self.app.vault.snapshot_path(self.app.engine)
        except Exception:
            os.makedirs(CAM_DIR, exist_ok=True)
            snap = os.path.join(CAM_DIR, "frame_%s.jpg"
                                % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        # imencode + tofile: 兼容中文路径, 不会像 cv2.imwrite 那样静默失败
        if imwrite_u(snap, frame):
            return snap
        return None

    def _cycle(self, tag):
        """一轮完整分析: 抓帧 → 本地‖外部两通道并行 → 合并→评分→进度条→左上角弹窗。"""
        if self.analyzing:
            return
        snap = self._capture_snap()
        if not snap:
            self.app.think("CAM", "⚠ 本轮分析无可用画面, 已跳过")
            return
        act, bri = self.last_metrics
        student = self.app.engine.persona()
        local_snap = self.app.local.build_request_snapshot() if \
            hasattr(self.app, "local") else ("", "")
        remote_snap = self.app.remote.build_request_snapshot() if \
            hasattr(self.app, "remote") else ("", "", "")
        cloud_opt = self.cloud_var.get()
        base, lmodel = local_snap
        r_url, r_key, r_model = remote_snap
        self.analyzing = True
        self.ai_btn.configure(state="disabled")
        self.info.configure(text="%s进行中: 本地‖外部 双通道并行…" % tag, fg=WARN)
        res = {"local": None, "lerr": None, "remote": None, "rerr": None,
               "score": None}
        ev_local, ev_remote = threading.Event(), threading.Event()

        # -------- 通道A: 常规学情观察(本地 Ollama 优先; 云模式下可路由云端) ----
        detected = list(getattr(self.app.local, "detected_models", []) or [])

        def chan_local():
            try:
                prompt = self._prompt_regular(snap, act, bri, student)
                t0 = now_ms()
                out = None
                used = None
                if cloud_opt == "本机优先":
                    # 本地优先: 有视觉模型则看图, 否则文本统计观察
                    vis_model = None
                    if lmodel and vision_capable(lmodel):
                        vis_model = lmodel
                    else:
                        vis_model = next((m for m in detected
                                          if vision_capable(m)), None)
                    if vis_model:
                        b64 = self._read_b64(snap)
                        out = LLMClient.ollama_chat(base, vis_model,
                                                    [{"role": "user", "content": prompt}],
                                                    image_b64=b64, timeout=300)
                        used = "本地视觉模型:%s" % vis_model
                    elif lmodel:
                        out = LLMClient.ollama_chat(base, lmodel,
                                                    [{"role": "user", "content": prompt}],
                                                    timeout=300)
                        used = "本地文本模型:%s" % lmodel
                    elif detected:
                        out = LLMClient.ollama_chat(base, detected[0],
                                                    [{"role": "user", "content": prompt}],
                                                    timeout=300)
                        used = "本地文本模型:%s" % detected[0]
                elif r_url and r_key and r_model:
                    # 云算力模式: 常规观察走云端(文本, 轻量)
                    out = LLMClient.remote_chat(r_url, r_key, r_model,
                                                [{"role": "user", "content": prompt}],
                                                timeout=300)
                    used = "云算力文本:%s" % r_model
                if out:
                    res["local"] = (out or "").strip()
                    dur = now_ms() - t0
                    tok = est_tokens(res["local"])
                    inst = tok / max(1.0, dur) * 1000.0
                    self._tok_ema = inst if self._tok_ema is None \
                        else self._tok_ema * 0.6 + inst * 0.4
                    self.llm_tok_s = self._tok_ema
                    if used:
                        self.app.push_ui(lambda u=used: self.app.think(
                            "CAM", "🧠 常规观察通道: %s (%.1f token/s)"
                            % (u, self._tok_ema)))
                else:
                    res["lerr"] = "本机模型未连接且未配置云算力 → 常规通道跳过"
            except Exception as e:
                res["lerr"] = str(e)
            finally:
                ev_local.set()

        # -------- 通道B: 外部大模型 · 加强评估与打分(与通道A并行) ----------
        def chan_remote():
            try:
                if not (r_url and r_key and r_model):
                    res["rerr"] = "外部API未配置(②区: 地址/密钥/模型) → 加强评分跳过"
                    return
                prompt = self._prompt_score(snap, act, bri, student)
                if vision_capable(r_model):
                    b64 = self._read_b64(snap)
                    out = LLMClient.remote_chat_vision(r_url, r_key, r_model,
                                                       prompt, b64, timeout=300)
                else:
                    out = LLMClient.remote_chat(r_url, r_key, r_model,
                                                [{"role": "user", "content": prompt}],
                                                timeout=300)
                res["remote"] = (out or "").strip()
                res["score"] = self._parse_score(res["remote"])
            except Exception as e:
                res["rerr"] = str(e)
            finally:
                ev_remote.set()

        def merger():
            threading.Thread(target=chan_local, daemon=True).start()
            threading.Thread(target=chan_remote, daemon=True).start()
            ev_local.wait()
            ev_remote.wait()
            self._integrate(tag, snap, act, bri, student, res, cloud_opt)

        self.app.go_thread(merger)

    # -------- 提示词 ----
    def _prompt_regular(self, snap, act, bri, student):
        return ("你是「AI学生」系统的视觉学情观察员(常规分析通道)。学习画面统计:\n"
                "- 画面活跃度 %.0f%%(动作幅度) | 亮度 %.0f%%\n- 抓帧: %s\n学生: %s | %s\n\n"
                "输出『常规学情观察结论』: 当下状态(专注/困倦/分心/正常) + 下一步引导"
                "(≤150字, 中文, 不编造画面细节)。"
                % (act * 100, bri * 100, os.path.basename(snap),
                   student["student"], student["state"]))

    def _prompt_score(self, snap, act, bri, student):
        return ("你是教育评估专家(加强评分通道, 与常规观察通道并行)。对这名学生的本次学习状态"
                "做加强评估打分:\n- 活跃度 %.0f%% | 亮度 %.0f%%\n- 学生: %s\n\n"
                "输出格式(严格遵守):\n专注评分: 0-100整数\n状态等级: 高度专注/基本专注/轻度分心/"
                "明显走神/疲劳困倦\n一句话建议: ≤40字"
                % (act * 100, bri * 100, student["student"]))

    @staticmethod
    def _read_b64(snap):
        import base64
        with open(snap, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")

    # -------- 结果合并: 双通道→评分→进度条→左上角弹窗 --------
    def _integrate(self, tag, snap, act, bri, student, res, cloud_opt):
        app = self.app
        local_txt, remote_txt = res["local"], res["remote"]
        score = res["score"]
        # 日志分流到两个对话分区 + 思考区
        if local_txt:
            app.push_ui(lambda: app.local.log.add("ai", "【视觉·常规观察·本地】\n" + local_txt))
        if remote_txt:
            app.push_ui(lambda: app.remote.log.add("ai", "【视觉·加强评分·外部】\n" + remote_txt[:900]))
        if res["lerr"]:
            app.push_ui(lambda: app.think("CAM", "⏭ [常规通道] %s" % res["lerr"]))
        if res["rerr"]:
            app.push_ui(lambda: app.think("CAM", "⏭ [评分通道] %s" % res["rerr"]))
        if local_txt:
            app.push_ui(lambda: app.think("CAM", "🧠 常规观察(本地): %s" % local_txt[:300]))
        if remote_txt:
            app.push_ui(lambda: app.think("CAM", "🎯 加强评分(外部): %s" % remote_txt[:300]))
        # 本地算力实测记录(评估用)
        self._save_analysis_log(snap, act, bri, local_txt, remote_txt, score)
        # 整合驱动进度条
        def done():
            note = self._apply_score_ui(score, remote_txt or local_txt)
            self.analyzing = False
            st = "正常" if self.cam_active() else "已关闭"
            self.ai_btn.configure(state="normal" if self.cam_active() else "disabled")
            self.info.configure(text="%s完成 ✓ 评分已整合 | 摄像头:%s" % (tag, st), fg=OK)
            title = "🎯 %s完成 · 加强评分 %s" % (tag, ("%d分" % score) if score is not None else "N/A")
            body = note
            if local_txt:
                body += "\n常规观察: " + local_txt[:80] + ("…" if len(local_txt) > 80 else "")
            self.app.toast(title, body, VIOLET if score else ACC, 6)
            if self.llm_tok_s and self.llm_tok_s < 6.0:
                self.app.toast("⚡ 本机算力偏弱", "本地实测约 %.1f token/s。建议点「⚡本机算力评估」查看结论, 或切换 ☁ 阿里云算力模式增强视觉分析" % self.llm_tok_s, WARN, 9)
        app.push_ui(done)

    def _apply_score_ui(self, score, text):
        """评分/观察 → 学生状态与进度条联动(主线程)。"""
        app = self.app
        eng = app.engine
        st = eng.student
        if score is None:
            st.attention = clamp(st.attention + 0.01)
            note = "常规观察驱动: 注意力校准 +1%, 成长进度保持平稳"
        else:
            st.attention = clamp(st.attention * 0.5 + score / 100.0 * 0.5)
            st.retention = clamp(st.retention * 0.6 + score / 100.0 * 0.4, 0.5, 1.0)
            if score >= 70:
                g = (score - 70) / 30.0 * 0.004
                for k in DIM_KEYS:
                    st.dims[k] = min(1.0, st.dims[k] + g * (1.0 - st.dims[k]))
                note = ("评分 %d分(≥70) → 专注/保持上调, 认知微量生长+%.3f, 学生进度条已实时推进"
                        % (score, g))
            elif score < 45:
                st.fatigue = min(1.0, st.fatigue + 0.03)
                note = ("评分 %d分(<45) → 疑似疲劳/走神, 疲劳度上调; 建议休息或切换学习状态"
                        % score)
            else:
                note = "评分 %d分 → 学情平稳, 维持当前学习路径" % score
        eng.emit("GOAL", "🎯 %s" % note)
        app.engine_ui_refresh()
        return note

    def _parse_score(self, text):
        import re as _re
        m = _re.search(r"[评分|评分[:：\s]*]?\s*(\d{1,3})\s*分", text)
        if not m:
            m = _re.search(r"(?<!\d)(\d{1,3})(?!\d)\s*分", text)
        if not m:
            m = _re.search(r"score[^0-9]{0,6}(\d{1,3})", text, _re.I)
        if m:
            try:
                s = int(m.group(1))
                if 0 <= s <= 100:
                    return s
            except Exception:
                pass
        return None

    def _apply_score(self, score, text):
        """(保留的简单版本, 主流程已改用 _apply_score_ui)"""
        return self._apply_score_ui(score, text)

    def _save_analysis_log(self, snap, act, bri, local_text, ext_text, score):
        try:
            eng = self.app.engine
            folder = self.app.vault.day_dir(eng, "分析")
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            p = os.path.join(folder, "分析结果_%s.txt" % ts)
            with open(p, "w", encoding="utf-8") as f:
                f.write("时间: %s | 学生: %s\n" % (datetime.datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"), eng.student_name))
                f.write("学习日: %s | 抓帧: %s | 活跃度%.0f%% 亮度%.0f%%\n"
                        % (day_label(abs_day_of(eng)), os.path.basename(snap),
                           act * 100, bri * 100))
                f.write("【本地·常规观察】\n%s\n" % (local_text or "(未执行)"))
                f.write("【外部·加强评分】\n%s\n" % (ext_text or "(未执行)"))
                f.write("综合评分: %s\n" % (score if score is not None else "N/A"))
            self.app.vault.record_day(eng, "analysis", {
                "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "抓帧": snap, "结果文件": p,
                "活跃度": round(act, 3), "亮度": round(bri, 3),
                "本地常规观察": (local_text or "")[:2000],
                "外部加强评分": (ext_text or "")[:2000],
                "综合评分": score})
        except Exception:
            pass

    def _analysis_done(self):
        self.analyzing = False
        self.ai_btn.configure(state="normal" if self.cam_active() else "disabled")
        self.info.configure(text="分析完成 ✓ 评分已整合, 成长进度条已更新",
                            fg=OK)

    # ============================================ 云算力 / 本机算力评估 ======
    BAILIAN_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    BAILIAN_MODEL = "qwen-vl-plus"

    def cloud_selected(self, _e=None):
        mode = self.cloud_var.get()
        app = self.app
        app.cfg_dirty()
        if mode == "阿里云百炼·视觉":
            app.remote.url_var.set(self.BAILIAN_URL)
            app.remote.m_var.set(self.BAILIAN_MODEL)
            try:
                app.remote.preset_var.set("通义千问(阿里)")
            except Exception:
                pass
            app.toast("☁ 阿里云百炼 · 云端算力已接管视觉通道",
                      "接口已切至 DashScope(qwen-vl-plus)。请在②外部API区粘贴「阿里云百炼API-Key」"
                      "并点「测试连接」; 实时分析将自动改用云端视觉大模型(本地通道继续并行)", ACC, 10)
            app.think("CAM", "☁ 算力模式→阿里云百炼: 视觉加强评分走 qwen-vl-plus; "
                             "请确保②区密钥为百炼API-Key")
        elif mode == "阿里云EAS·自定义":
            app.toast("☁ 阿里云EAS 自定义端点模式",
                      "在②外部API区填写: 接口地址=EAS调用地址(https://…aliyuncs.com/api/predict/…) "
                      "或兼容OpenAI的 /v1 地址; 密钥=EAS Token; 模型=EAS部署的模型名", ACC, 10)
            app.think("CAM", "☁ 算力模式→阿里云EAS: 请在②区配置自定义推理端点")
        else:
            app.toast("💻 算力模式→本机优先", "常规观察优先使用本地 Ollama, "
                      "外部通道仍做加强评分; 本地不足时可点「⚡本机算力评估」获得结论", ACC, 7)
            app.think("CAM", "☁ 算力模式→本机优先: 本地模型常规观察 ‖ 外部模型加强评分")

    # ------------------------------------------------ 本机算力评估 ----
    def assess_local(self):
        if self.analyzing:
            return
        self.assess_btn.configure(state="disabled")
        self.app.go_thread(self._assess_worker)

    def _assess_worker(self):
        app = self.app
        out_lines = []
        cpu = os.cpu_count() or 0
        ram_gb = 0
        gpu_name, vram_gb = None, 0
        try:                                        # RAM
            import ctypes as _c
            from ctypes import wintypes

            class _M(_c.Structure):
                _fields_ = [("dwLength", wintypes.DWORD),
                            ("dwMemoryLoad", wintypes.DWORD),
                            ("ullTotalPhys", _c.c_ulonglong),
                            ("ullAvailPhys", _c.c_ulonglong),
                            ("ullTotalPageFile", _c.c_ulonglong),
                            ("ullAvailPageFile", _c.c_ulonglong),
                            ("ullTotalVirtual", _c.c_ulonglong),
                            ("ullAvailVirtual", _c.c_ulonglong),
                            ("ullAvailExtendedVirtual", _c.c_ulonglong)]
            m = _M()
            m.dwLength = _c.sizeof(_M)
            if _c.windll.kernel32.GlobalMemoryStatusEx(_c.byref(m)):
                ram_gb = m.ullTotalPhys // (1024 ** 3)
        except Exception:
            pass
        try:                                        # NVIDIA GPU
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total",
                 "--format=csv,noheader"],
                capture_output=True, text=True, timeout=6,
                creationflags=0x08000000)
            if r.returncode == 0 and r.stdout.strip():
                gpu_name = r.stdout.strip().splitlines()[0].split(",")[0].strip()
                try:
                    vram_gb = float(r.stdout.strip().splitlines()[0].split(",")[1]
                                    .replace("MiB", "").strip()) / 1024.0
                except Exception:
                    vram_gb = 0.0
        except Exception:
            pass
        # 评分
        pts = 0
        if cpu >= 8:
            pts += 1
        if ram_gb >= 16:
            pts += 1
        if vram_gb >= 8:
            pts += 2
        elif vram_gb >= 4:
            pts += 1
        if pts >= 3 and vram_gb >= 4:
            tier = "A"
        elif pts >= 2:
            tier = "B"
        else:
            tier = "C"
        advice = {
            "A": "本机算力充足: 本地可流畅运行 7B~14B 文本模型, 亦可尝试轻量视觉模型(llava/qwen2.5vl)。",
            "B": "本机算力中等: 本地适合 ≤7B 文本模型的常规观察; 视觉理解/大模型加强评分建议由外部或阿里云算力承担。",
            "C": "本机算力紧张: 本地仅适合轻量文本任务。建议开启「阿里云百炼·视觉」或EAS端点, 由云端GPU完成视觉分析。",
        }[tier]
        out_lines.append("CPU 核数: %d | 内存: %d GB" % (cpu, ram_gb))
        out_lines.append("GPU: %s (%d GB VRAM)" % (gpu_name or "未检测到NVIDIA独显", vram_gb))
        out_lines.append("本地模型: %s | 实测吞吐: %.1f token/s"
                         % (", ".join(app.local.detected_models[:4]) or "未连接Ollama",
                            self.llm_tok_s))
        out_lines.append("算力等级: %s | %s" % (tier, advice))
        title = "⚡ 本机算力评估 · 等级%s" % tier
        body = "\n".join(out_lines)

        def done():
            self.assess_btn.configure(state="normal")
            app.think("CAM", "⚡ 本机算力评估:\n" + body)
            color = OK if tier == "A" else (WARN if tier == "B" else BAD)
            app.toast(title, body, color, 14)
            if tier in ("B", "C"):
                app.toast("☁ 建议借用阿里云算力", "点右上角摄像头「算力」下拉框 → 阿里云百炼·视觉, "
                          "粘贴百炼API-Key后, 视觉加强评分即由云端GPU执行", ACC, 14)
        app.push_ui(done)

    # ------------------------------------------------ 视频上传分析 ----
    def analyze_video_file(self, path, busy_hint="📁 视频上传分析"):
        """上传本地视频 → 采样多帧 → 本地‖外部双模型并行分析 → 生成AI学生档案。"""
        if self.analyzing:
            self.app.toast(busy_hint, "上一轮分析仍在进行, 请稍候", WARN, 5)
            return
        if not HAVE_CV2:
            self.app.toast(busy_hint, "缺少 OpenCV 组件, 无法读取视频", BAD, 6)
            return
        self.analyzing = True
        self.info.configure(text="%s: 采样帧+双模型并行分析…" % busy_hint, fg=WARN)
        # ★ 配置快照必须在主线程取: tk 变量不可跨线程读, 否则子线程会抛
        #   RuntimeError("main thread is not in main loop") 而静默死掉。
        try:
            base, lmodel = self.app.local.build_request_snapshot()
        except Exception:
            base, lmodel = LOCAL_DEFAULT, LOCAL_MODEL_DEFAULT
        try:
            r_url, r_key, r_model = self.app.remote.build_request_snapshot()
        except Exception:
            r_url, r_key, r_model = "", "", ""
        cfg = {"local_base": base, "local_model": lmodel,
               "remote_url": r_url, "remote_key": r_key,
               "remote_model": r_model}

        def on_stage(msg):              # 状态栏: 采样中→本地模型→外部API→档案
            self.app.push_ui(lambda: self.info.configure(
                text="%s: %s" % (busy_hint, msg), fg=WARN))

        def log(kind, msg):             # 思考区是 tk 控件 → 必须回主线程写
            self.app.push_ui(lambda: self.app.think(kind, msg))

        def work():
            res = run_video_analysis(path, cfg=cfg, on_stage=on_stage, log=log)
            ok = bool(res.get("ok"))
            self.app.push_ui(lambda: self.app.status_set(
                ACC if ok else BAD, "视频分析: %s" % ("完成" if ok else "失败")))
            if ok:
                folder = res.get("folder")
                info = res.get("info") or {}
                self.app.push_ui(lambda: self._video_done(folder, info, res))
            else:
                err = res.get("error") or "未知错误"
                self.app.push_ui(lambda: self._video_fail(err))

        self.app.go_thread(work)

    def _video_done(self, folder, info, res):
        self.analyzing = False
        self.info.configure(text="视频分析完成 ✓ AI学生档案已生成", fg=OK)
        score = res.get("score")
        self._apply_score_ui(score, (res.get("remote") or "") + (res.get("local") or ""))
        if res.get("local"):
            self.app.think("CAM", "📁 视频常规观察: %s" % res["local"][:220])
        if res.get("remote"):
            self.app.think("CAM", "🎯 视频加强评分: %s" % res["remote"][:220])
        self.app.toast("📁 AI学生档案已生成",
                       "「%s」(%.0f秒) 双模型分析完成%s\n档案: %s\n(评分已实时驱动进度条)"
                       % (info["文件"], info["时长秒"],
                          (" · 评分%d分" % score) if score is not None else "",
                          folder), VIOLET, 12)
        self.app.think("SYS", "📁 视频档案目录: %s (含 Word/Markdown/JSON/采样帧/蒙太奇)" % folder)

    def _video_fail(self, msg):
        self.analyzing = False
        self.info.configure(text="视频分析失败", fg=BAD)
        self.app.toast("📁 视频分析失败", msg[:240], BAD, 10)
        self.app.think("CAM", "⚠ 视频上传分析失败: %s" % msg)

    def close(self):
        self._closing = True
        if self._rt_job is not None:
            try:
                self.app.root.after_cancel(self._rt_job)
            except Exception:
                pass
            self._rt_job = None
        self.stop_camera()

STATE_OPTS = ["专注探究", "巩固练习", "反思总结", "困惑求助", "劳逸结合"]
STATE_EFFECT = {"专注探究": 0.05, "巩固练习": 0.0, "反思总结": -0.02,
                "困惑求助": -0.06, "劳逸结合": 0.03}


class TopInfoBar(tk.Frame):
    """顶部学生信息: 姓名/年级/学习状态/榜样模型 + 实时状态徽章。"""

    def __init__(self, master, app):
        super().__init__(master, bg=PANEL, highlightbackground=EDGE,
                         highlightthickness=1)
        self.app = app
        eng = app.engine
        # ---- 标题行 ----
        r0 = tk.Frame(self, bg=PANEL)
        r0.pack(fill="x", padx=12, pady=(8, 2))
        tk.Label(r0, text="🎓 AI学生 · 教育预测引擎", bg=PANEL, fg=TXT,
                 font=(FONT, 13, "bold")).pack(side="left")
        tk.Label(r0, text="专利思想: 起点=学生学情 | 终点=榜样知识库 | MCTS路径 | 双时间轴",
                 bg=PANEL, fg=SUB, font=(FONT, 8)).pack(side="left", padx=12)
        tk.Label(r0, text=datetime.datetime.now().strftime("%Y-%m-%d"),
                 bg=PANEL, fg=SUB, font=(FONT, 8)).pack(side="right")
        tk.Button(r0, text="💾 保存设置", command=app.save_cfg, bg=PANEL2,
                  fg=ACC, relief="flat", font=(FONT, 8), cursor="hand2"
                  ).pack(side="right", padx=4)
        # ---- 信息编辑行 ----
        r1 = tk.Frame(self, bg=PANEL)
        r1.pack(fill="x", padx=12, pady=2)
        for lab, w in (("👦 姓名:", 1), ("📚 年级:", 2), ("💪 学习状态:", 3),
                       ("🏆 榜样模型:", 4)):
            tk.Label(r1, text=lab, bg=PANEL, fg=SUB, font=(FONT, 9)).pack(side="left")
            if w == 1:
                self.name_var = tk.StringVar(value=eng.student_name)
                ent = tk.Entry(r1, textvariable=self.name_var, width=8,
                               bg="#0E131B", fg=TXT, relief="flat",
                               font=(FONT, 9), insertbackground=ACC)
                ent.pack(side="left", padx=(2, 10), ipady=2)
                self.name_var.trace_add("write", lambda *a: self.on_name())
            elif w == 2:
                self.grade_var = tk.StringVar(value=GRADES[eng.grade_idx])
                cb = ttk.Combobox(r1, textvariable=self.grade_var, width=10,
                                  values=GRADES, state="readonly",
                                  font=(FONT, 9))
                cb.pack(side="left", padx=(2, 10))
                cb.bind("<<ComboboxSelected>>", self.on_grade)
            elif w == 3:
                self.state_var = tk.StringVar(value=eng.learn_state)
                cb = ttk.Combobox(r1, textvariable=self.state_var, width=9,
                                  values=STATE_OPTS, state="readonly",
                                  font=(FONT, 9))
                cb.pack(side="left", padx=(2, 10))
                cb.bind("<<ComboboxSelected>>", self.on_state)
            else:
                self.role_keys = list(ROLE_MODELS.keys())
                self.role_var = tk.StringVar(
                    value="%s %s" % (ROLE_MODELS[eng.role_key]["emoji"],
                                     ROLE_MODELS[eng.role_key]["label"]))
                cb = ttk.Combobox(r1, textvariable=self.role_var,
                                  width=17,
                                  values=["%s %s" % (ROLE_MODELS[k]["emoji"],
                                                     ROLE_MODELS[k]["label"])
                                          for k in self.role_keys],
                                  state="readonly", font=(FONT, 9))
                cb.pack(side="left", padx=(2, 4))
                cb.bind("<<ComboboxSelected>>", self.on_role)
        # ---- 徽章行 ----
        self.chips = {}
        r2 = tk.Frame(self, bg=PANEL)
        r2.pack(fill="x", padx=12, pady=(2, 0))
        for key in ("age", "grade", "stage", "score", "equiv", "gap",
                    "fatigue", "attention", "remain", "topic"):
            lab = tk.Label(r2, bg=CHIP_BG, fg=SUB, font=(FONT, 8), padx=8,
                           pady=2, anchor="center")
            lab.pack(side="left", padx=(0, 6))
            self.chips[key] = lab
        # ---- 任务/里程碑行 ----
        r3 = tk.Frame(self, bg=PANEL)
        r3.pack(fill="x", padx=12, pady=(3, 8))
        self.task_lab = tk.Label(r3, text="", bg=PANEL, fg=WARN,
                                 font=(FONT, 8), anchor="w")
        self.task_lab.pack(side="left", fill="x", expand=True)

    # ---- 事件 ----
    def on_name(self):
        v = self.name_var.get().strip() or "小原"
        self.app.engine.student_name = v
        self.app.cfg_dirty()

    def on_grade(self, _e=None):
        idx = GRADES.index(self.grade_var.get())
        eng = self.app.engine
        old = eng.grade_idx
        eng.grade_idx = idx
        eng.sim_day = min(eng.sim_day, eng.allowed_exec)
        eng._finished_announced = False
        eng.emit("STATUS", "📊 学情校准: 年级 %s→%s (起点=%s, 可执行学习日%d, 剩余%d天)"
                 % (GRADES[old], GRADES[idx], age_str(eng.base_days),
                    eng.allowed_exec, eng.remain_days))
        self.app.cfg_dirty()

    def on_state(self, _e=None):
        eng = self.app.engine
        v = self.state_var.get()
        old = eng.learn_state
        eng.learn_state = v
        d = STATE_EFFECT.get(v, 0.0)
        if d:
            eng.student.attention = clamp(eng.student.attention + d)
            eng.emit("SENSE", "👁 学习状态: %s→%s, 注意力%s%.0f%%(视觉分析基准同步更新)"
                     % (old, v, "+" if d >= 0 else "", d * 100))
        self.app.cfg_dirty()

    def on_role(self, _e=None):
        eng = self.app.engine
        val = self.role_var.get()
        for k in self.role_keys:
            r = ROLE_MODELS[k]
            if val.startswith(r["emoji"]):
                eng.role_key = k
                break
        eng.emit("GOAL", "🎯 榜样模型切换: 终点 = %s | %s" % (eng.role()["label"],
                                                            eng.role()["desc"]))
        self.app.cfg_dirty()

    # ---- 刷新徽章(每秒多次, 只改文本) ----
    def refresh(self):
        eng = self.app.engine
        equiv_day, gap, score, ideal = eng.dual_timeline()
        st, col = eng.gap_status()
        ch = self.chips
        ch["age"].configure(text="📅 %s" % age_str(eng.real_day))
        ch["grade"].configure(text="📚 %s" % eng.grade_label())
        ch["stage"].configure(text="%s %s" % (eng.stage()[1], eng.stage()[0]))
        ch["score"].configure(text="⭐ 成长分 %.2f/5" % score, fg=ACC)
        ch["equiv"].configure(text="🏁 等效榜样 %s" % age_str(equiv_day), fg=VIOLET)
        ch["gap"].configure(text="%s %d天" % (st, abs(gap)), fg=col)
        ch["fatigue"].configure(text="😴 疲劳 %.0f%%" % (eng.student.fatigue * 100),
                                fg=WARN if eng.student.fatigue > 0.6 else SUB)
        ch["attention"].configure(text="👀 专注 %.0f%%" % (eng.student.attention * 100),
                                  fg=OK if eng.student.attention > 0.6 else SUB)
        ch["remain"].configure(text="⏳ 剩%d天" % eng.remain_days)
        ch["topic"].configure(text="📖 %s" % eng.topic_hint_text())
        self.task_lab.configure(text="🎯 当前任务: 掌握「%s」· 榜样里程碑: %s"
                                % (eng.current_topic()[1], eng.milestone_note(eng.real_day)))

# ==================================================== 左上角信息弹窗 =========

class Toaster:
    """窗口左上角弹出的通知卡片(清爽无边框堆叠, 自动消失)。"""

    MAX_CARDS = 4

    def __init__(self, root, y_provider):
        self.root = root
        self.y_provider = y_provider
        self.cards = []          # 每项: (frame, expire_job)
        self.frame = tk.Frame(root, bg=BG)
        self.frame.place(x=14, y=10)

    def show(self, title, body, color=ACC, ttl=7):
        card = tk.Frame(self.frame, bg=PANEL, highlightbackground=EDGE,
                        highlightthickness=1)
        tk.Canvas(card, width=8, height=10, bg=PANEL, highlightthickness=0) \
            .pack(side="left", padx=(8, 2), pady=6)
        tk.Label(card, text=title, bg=PANEL, fg=color,
                 font=(FONT, 9, "bold")).pack(side="top", anchor="w",
                                              padx=(2, 10), pady=(6, 0))
        if body:
            tk.Label(card, text=body, bg=PANEL, fg=TXT, justify="left",
                     wraplength=430, font=(FONT, 8), anchor="w").pack(
                side="top", anchor="w", padx=(10, 10), pady=(1, 6))
        job = self.root.after(int(ttl * 1000), lambda: self.dismiss(card))
        self.cards.append((card, job))
        self._rebuild()

    def dismiss(self, card):
        for c, j in self.cards:
            if c is card:
                try:
                    self.root.after_cancel(j)
                except Exception:
                    pass
                self.cards.remove((c, j))
                break
        self._rebuild()

    def _rebuild(self):
        for c, _j in self.cards:
            c.pack_forget()
        y = int(self.y_provider()) + 10 if self.y_provider else 10
        self.frame.place(x=14, y=y)
        for c, _j in list(reversed(self.cards[-self.MAX_CARDS:])):
            c.pack(side="top", fill="x", pady=(0, 6))
        self.frame.lift()
        if not self.cards:
            self.frame.place_forget()


# ==================================================== 新手引导动画 ===========

class GuideOverlay(tk.Canvas):
    """全屏引导层: 聚光灯高亮目标控件 + 呼吸边框动画 + 分步解说卡片, 自动播放。"""

    def __init__(self, app):
        super().__init__(app.root, bg="#0A0C10", highlightthickness=0,
                         cursor="hand2")
        self.app = app
        self.steps = self._build_steps()
        self.idx = 0
        self._job = None
        self._pulse = 0
        self.visible = False
        self._nav_done = False
        app.root.bind("<Configure>", lambda e: self._redraw())

    def _build_steps(self):
        a = self.app
        return [
            (a.btn_cam, "📷 摄像头 · 一键打开",
             "程序启动会自动打开本机摄像头(源=0)。此按钮一键开/关;\n画面、录制与实时双模型分析在「摄像头窗口」(菜单→摄像头)。"),
            (a.btn_rec, "● 录制学习视频",
             "一键开始/停止录制。视频自动按「学习日+时间戳」命名,\n存入数据仓库 影像/ 目录, 与当日档案联动。"),
            (a.btn_api, "🔑 API密钥 · 模型设置",
             "打开设置窗口: 填外部大模型API密钥(DeepSeek/阿里云百炼/\nOpenAI…)并测试连接; 本地Ollama启动时自动探测(默认 deepseek-r1:7b)。"),
            (a.btn_up, "📁 上传视频 → AI学生档案",
             "选择本地视频(mp4/avi/mov…), 采样多帧后由 本地‖外部 两个大模型\n并行分析画面, 生成AI学生档案(Word/Markdown/JSON), 评分实时驱动进度条。"),
            (a.btn_chat, "💬 双模型对话",
             "打开对话窗口: 左侧本地Ollama, 右侧外部大模型API;\n提问后, 思考区同步展示AI学生的思维链。"),
            (a.btn_arch, "📚 4380天档案",
             "一键把6-18岁4380天逐日生成 Word+Markdown+JSON 档案与训练语料\n(jsonl), 供大模型训练; 程序启动会回读档案并自我进化。"),
            (a.progress, "🎯 成长进度区",
             "双时间轴进度条: 榜样同龄完成度 vs 学生综合成长;\n下方: 五类教学动作打卡 · MCTS规划并执行 · 自动领航 · 压缩模拟\n(数秒跑完4380天) · S曲线展示成长轨迹与等效年龄。"),
            (a.thinkzone, "🧠 思考区",
             "AI学生思维链全程可视化: 感知→榜样比对→路径规划(MCTS)→\n教学决策→纠偏; 重要通知在左上角弹出, 约7秒自动消失。"),
            (None, "📦 数据仓库 · 0-100岁目标",
             "所有数据按天存放于 %s\n训练语料可直接喂大模型; 每次启动回读档案 → 经验回放+\n数据驱动权重 = 越用越聪明。最终目标: 0-100岁 ai数据学生。" % CAM_DIR),
        ]

    def restart(self, auto=False):
        self.idx = 0
        self.visible = True
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self)
        self._redraw()
        self._schedule()

    def _target_box(self):
        w = self.steps[self.idx][0]
        if w is None or not w.winfo_exists() or not w.winfo_ismapped():
            return None
        try:
            x0 = w.winfo_rootx() - self.app.root.winfo_rootx()
            y0 = w.winfo_rooty() - self.app.root.winfo_rooty()
            return (x0 - 8, y0 - 8, x0 + w.winfo_width() + 8,
                    y0 + w.winfo_height() + 8)
        except Exception:
            return None

    def _redraw(self):
        if not self.visible:
            return
        self.delete("draw")
        w = self.winfo_width() or self.app.root.winfo_width()
        h = self.winfo_height() or self.app.root.winfo_height()
        if w < 10 or h < 10:
            return
        box = self._target_box()
        # 半透明压暗(四块遮罩围出聚光区)
        fill = "#0A0C10"
        if box:
            x0, y0, x1, y1 = box
            for rect in ((0, 0, w, y0), (0, y1, w, h), (0, y0, x0, y1),
                         (x1, y0, w, y1)):
                self.create_rectangle(*rect, fill=fill, stipple="gray50",
                                      outline="", tags="draw")
            col = ACC if self._pulse % 2 == 0 else VIOLET
            self.create_rectangle(x0, y0, x1, y1, outline=col, width=3,
                                  tags="draw")
        else:
            self.create_rectangle(0, 0, w, h, fill=fill, stipple="gray50",
                                  outline="", tags="draw")
        # 解说卡片
        title, desc = self.steps[self.idx][1], self.steps[self.idx][2]
        lines = desc.split("\n")
        cw = min(680, w - 60)
        lh = 17
        card_h = 66 + lh * len(lines)
        cx, cy = w / 2.0, h - card_h - 70
        RoundedRect.rect(self, cx - cw / 2, cy, cx + cw / 2, cy + card_h, 10,
                         fill=PANEL, outline=ACC, width=2, tags="draw")
        self.create_text(cx, cy + 24, text="%d / %d · %s"
                         % (self.idx + 1, len(self.steps), title),
                         fill=ACC, font=(FONT, 11, "bold"), tags="draw")
        for i, ln in enumerate(lines):
            self.create_text(cx, cy + 52 + i * lh, text=ln, fill=TXT,
                             font=(FONT, 9), anchor="n", justify="center",
                             tags="draw")
        # 导航按钮(只创建一次, 不参与重绘删除, 避免销毁挂起事件崩溃)
        if not self._nav_done:
            self.create_window(cx - 160, cy + card_h + 22, tags="nav",
                               window=self._mk_btn("← 上一步", self.prev))
            self.create_window(cx, cy + card_h + 22, tags="nav",
                               window=self._mk_btn("下一步 →", self.next))
            self.create_window(cx + 160, cy + card_h + 22, tags="nav",
                               window=self._mk_btn("跳过引导 ✕", self.skip))
            self._nav_done = True

    def _mk_btn(self, text, cmd):
        b = tk.Button(self, text=text, command=cmd, bg=PANEL2, fg=TXT,
                      relief="flat", font=(FONT, 9, "bold"), cursor="hand2",
                      padx=10, pady=2)
        return b

    def _schedule(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(7000, self.next)
        self._pulse += 1
        self.after(450, self._pulse_tick)

    def _pulse_tick(self):
        if self.visible:
            self._redraw()
            self.after(450, self._pulse_tick)

    def prev(self):
        self.idx = max(0, self.idx - 1)
        self._redraw()
        self._schedule()

    def next(self):
        if self.idx >= len(self.steps) - 1:
            self.skip()
            return
        self.idx += 1
        self._redraw()
        self._schedule()

    def skip(self):
        self.visible = False
        try:
            self.place_forget()
        except Exception:
            pass
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        try:
            self.app.cfg["guide_done"] = 1
            self.app.cfg_dirty()
        except Exception:
            pass
        self.app.toast("🎬 引导完成", "菜单「帮助→新手引导动画」可随时再看一遍; "
                       "「帮助→使用文档」查看完整图文说明", ACC, 7)


# ==================================================== 使用文档生成 ===========

def write_usage_doc(vault):
    """生成图文使用文档(Markdown + Word), 返回 docx 路径。"""
    try:
        vault.ensure()
        md_p = os.path.join(vault.root, "使用文档.md")
        doc_p = os.path.join(vault.root, "使用文档.docx")
        sections = [
            ("一、快速开始", [
                "双击 ai学生.exe 启动。程序会自动: ①探测本地Ollama大模型(默认 deepseek-r1:7b) ②打开本机摄像头 ③回读数据仓库档案并自我进化。",
                "界面: 顶部=菜单栏+工具栏(功能集成), 下方仅保留「思考区」与「成长进度区」两处核心信息, 其余功能收纳在三个窗口: 摄像头窗口 / 双模型对话 / API设置。"]),
            ("二、顶栏与菜单(功能总入口)", [
                "工具栏按钮: 📷摄像头一键打开 · ●录制 · 🔑API密钥 · 📁上传视频 · 💬双模型对话 · 📚4380天档案 · 🎬引导。",
                "顶栏右侧: 学生信息(姓名/年级/学习状态/榜样模型), 修改即生效并自动保存。",
                "菜单栏: 文件(保存/导出思考日志/打开数据仓库/退出) · 学生(重置进度) · 模型(API设置/探测/测试) · 摄像头(窗口/开录/实时分析/算力评估/算力通道) · 数据(上传视频/生成档案/使用文档) · 帮助(引导动画/使用文档/关于)。"]),
            ("三、摄像头(一键打开)", [
                "点「📷一键打开摄像头」或菜单 摄像头→一键打开; 启动时也会自动打开(源=0)。",
                "外接摄像头: 在摄像头窗口把「源」改为 1/2… 后点应用; 网络摄像头填 RTSP/HTTP 地址。",
                "录制: 点「●录制」再点一次停止; 视频自动按「学习日+时间戳」命名, 存入数据仓库 影像/ 目录。",
                "实时双模型同步分析: 摄像头窗口勾选「🔄实时双模型同步分析」并设周期(默认15秒), 每轮 本地‖外部 两通道并行, 评分实时驱动进度条, 结果在左上角弹窗。",
                "打不开摄像头时, 按画面提示检查: Windows隐私设置允许桌面应用、关闭占用摄像头的程序、换源; 点「⚡本机算力评估」可得硬件等级与建议。"]),
            ("四、API密钥与模型设置", [
                "菜单 模型→🔑API密钥/模型设置 打开设置窗口: 本地Ollama地址/模型 + 探测; 外部API预设(DeepSeek/OpenAI/Kimi/通义/智谱)填地址/密钥/模型后点测试连接。",
                "阿里云百炼(视觉加强评分): 点「🔑API密钥」→「☁ 百炼·视觉 qwen-vl-plus」一键填好地址与模型 → 粘贴百炼API-Key →「🖼 测试视觉」验证; 摄像头窗口「☁算力」选 阿里云百炼·视觉 亦可。",
                "阿里云EAS: 选 阿里云EAS·自定义, 在API设置填 EAS调用地址/EAS Token/模型名。"]),
            ("五、上传视频 → 双模型分析 → AI学生档案", [
                "菜单 数据→上传视频(或工具栏📁): 选择 mp4/avi/mov/mkv/wmv。",
                "程序自动: 采样6帧 → 生成多帧蒙太奇 → 本地大模型常规观察 ‖ 外部大模型加强评分(0-100) 并行 → 生成AI学生档案(Word+Markdown+JSON+采样帧), 存入数据仓库 上传视频/ 目录, 评分实时驱动进度条。"]),
            ("六、双模型对话", [
                "工具栏「💬双模型对话」: 左侧=本地Ollama(默认 deepseek-r1:7b, 自动探测), 右侧=外部大模型API。",
                "发送问题后: 大模型回复在对应窗口; 思考区同步显示 感知→榜样比对→路径规划→决策 的思维链。"]),
            ("七、成长进度区(双时间轴)", [
                "两条进度条: 🌟榜样同龄完成度(终点=榜样知识库) vs 🎓学生综合成长分(起点=初始学情), 附等效榜样年龄与超前/落后天数。",
                "五个教学动作(讲解/例题/反思/互动/休息)=按天打卡, 每天推进一个学习日; MCTS按钮=规划并自动执行最优路径; ✈自动领航=引擎每1.5秒自主决策一天; ⚡压缩模拟=数秒跑完4380天并验证路径有效性。",
                "S型曲线: 理想榜样线(橙色) 与 你的成长轨迹(青色), 紫色刻度=等效榜样年龄。"]),
            ("八、思考区与左上角弹窗", [
                "思考区=AI学生思维链(感知/阶段/生长/规划/决策/榜样比对/纠偏), 可导出为txt。",
                "重要通知(评分/评估/档案)在窗口左上角弹出, 约7秒自动消失。"]),
            ("九、4380天数据仓库与进化(0-100岁目标)", [
                "数据仓库: %s  结构: 影像/ 分析/ 按天存放; 数据集/ 含逐日JSON与档案。",
                "「📚4380天档案」=一键把6-18岁4380天逐日生成 Word+Markdown+JSON 档案 + 成长轨迹CSV + 训练语料jsonl(可直接喂大模型训练)。",
                "回读进化: 每次启动读取历史档案 → 经验回放(保持率提升) + 数据驱动层(从轨迹拟合教学动作权重) → 档案越多 ai学生越聪明; 数据规范见 数据规范_0-100岁.txt, 同一结构可扩展至0-100岁 ai数据学生。"]),
            ("十、常见问题", [
                "摄像头无法打开: ①Windows 设置→隐私和安全性→摄像头→允许桌面应用 ②关闭占用摄像头的程序 ③外接摄像头改源1/2 ④查看摄像头窗口内的诊断提示。",
                "本地模型未连接: 安装 Ollama 并运行, 再执行 ollama pull deepseek-r1:7b, 点①区「重试探测」。",
                "外部API失败: 检查密钥/地址/模型名与账户余额; 视觉评分需视觉模型(qwen-vl-plus/gpt-4o等)。",
                "配置与数据位置: 配置 %s ; 数据 %s 。"]),
        ]
        md_build(md_p, "AI学生 · 使用文档", sections)
        blocks = [("h1", "AI学生 · 教育预测引擎 使用文档"),
                  ("p", "生成时间: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))]
        for head, rows in sections:
            blocks.append(("h2", head))
            for r in rows:
                blocks.append(("li", r))
        docx_build(doc_p, "AI学生 · 使用文档", blocks)
        return doc_p
    except Exception:
        return None


# ==================================================== 学习轨迹窗口(v3) ======

class TrajectoryPanel(tk.Frame):
    """⑤ 学习轨迹窗口: 技能掌握度 + 最近学习事件(学习闭环) + 错误堵点。"""

    def __init__(self, master, app):
        super().__init__(master, bg=PANEL)
        self.app = app
        head = tk.Frame(self, bg=PANEL2)
        head.pack(fill="x")
        tk.Label(head, text="🧭 学习轨迹 · 学习闭环记录", bg=PANEL2, fg=TXT,
                 font=(FONT, 10, "bold")).pack(side="left", padx=10, pady=8)
        for text, cmd in (("刷新", self.refresh), ("导出…", self.export)):
            tk.Button(head, text=text, command=cmd, bg=PANEL2, fg=ACC,
                      relief="flat", font=(FONT, 9), cursor="hand2",
                      padx=6).pack(side="right", padx=2, pady=6)
        self.text = tk.Text(self, wrap="word", bg=LOG_BG, fg=TXT, relief="flat",
                            bd=0, padx=10, pady=6, font=(FONT, 9))
        self.text.pack(fill="both", expand=True)
        self.text.tag_config("skill", foreground=ACC)
        self.text.tag_config("err", foreground=BAD)
        self.text.tag_config("ok", foreground=OK)
        self.text.tag_config("meta", foreground=SUB)
        self.refresh()

    def _fmt_episode(self, ep):
        tag = ("✓" if ep.correct is True else ("✗" if ep.correct is False else "—"))
        line = ("[第%d天] %s·%s | %s%s | 掌握 %s%%→%s%%" % (
            ep.day, ep.subject, ep.skill, ep.learning_material, tag,
            int((ep.before_mastery or 0) * 100), int((ep.after_mastery or 0) * 100)))
        if ep.correct is False:
            line += " | 错误:%s" % (ep.error_type or "")
            if ep.retry_correct:
                line += " | 重试后正确"
        return line + "\n"

    def refresh(self):
        eng = self.app.engine
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("end", "当前技能掌握度(共%d个技能):\n" % len(eng.skills), "meta")
        for sid, sk in list(eng.skills.items())[-12:]:
            self.text.insert("end", "  %s · 掌握度 %.0f%% · 练习%d次 正确%d 错误%d\n"
                             % (sk.skill_name, sk.mastery * 100, sk.attempts,
                                sk.correct_count, sk.error_count), "skill")
        if eng.errors:
            self.text.insert("end", "\n高频错误 / 认知堵点:\n", "meta")
            top = sorted(eng.errors.values(), key=lambda r: -r.count)[:8]
            for r in top:
                self.text.insert("end", "  %s · %s ×%d (复发%d)\n"
                                 % (r.skill, r.error_name, r.count,
                                    r.recurrence_count), "err")
        self.text.insert("end", "\n最近学习事件(倒序):\n", "meta")
        for ep in reversed(eng.episodes[-30:]):
            self.text.insert("end", self._fmt_episode(ep),
                             "err" if ep.correct is False else "ok")
        self.text.configure(state="disabled")
        self.text.see("end")

    def export(self):
        from tkinter import filedialog
        default = os.path.join(os.path.expanduser("~"),
                               "ai学生学习轨迹_%s.jsonl"
                               % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        path = filedialog.asksaveasfilename(
            title="导出学习轨迹", initialfile=os.path.basename(default),
            initialdir=os.path.dirname(default), defaultextension=".jsonl",
            filetypes=[("JSONL", "*.jsonl"), ("文本文件", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                for ep in self.app.engine.episodes:
                    f.write(json.dumps(ep.to_dict(), ensure_ascii=False) + "\n")
            self.app.toast("🧭 学习轨迹已导出",
                           "%d 条事件\n%s" % (len(self.app.engine.episodes), path),
                           ACC, 8)
        except Exception as e:
            self.app.toast("🧭 导出失败", str(e), BAD, 8)


# ============================================================ 修炼窗口 =======

class LevelPanel(tk.Frame):
    """⑥ 修炼窗口: 境界阶梯 + 榜位 + 九字秘法(删解秒分合列推创造)。"""

    def __init__(self, master, app):
        super().__init__(master, bg=PANEL)
        self.app = app
        head = tk.Frame(self, bg=PANEL2)
        head.pack(fill="x")
        tk.Label(head, text="🀄 修炼 · 境界榜位 · 九字秘法", bg=PANEL2, fg=TXT,
                 font=(FONT, 10, "bold")).pack(side="left", padx=10, pady=8)
        for text, cmd in (("刷新", self.refresh), ("导出…", self.export)):
            tk.Button(head, text=text, command=cmd, bg=PANEL2, fg=ACC,
                      relief="flat", font=(FONT, 9), cursor="hand2",
                      padx=6).pack(side="right", padx=2, pady=6)

        self.rank_cv = tk.Canvas(self, bg=PANEL, highlightthickness=0, height=74)
        self.rank_cv.pack(fill="x", padx=8, pady=(6, 0))
        self.rank_cv.bind("<Configure>", lambda e: self._draw_rank())

        tip = tk.Label(self, text="点下面任意一个字即为「修炼一式」: 推进1个学习日, "
                                  "并记入该式的独立修为与段位。",
                       bg=PANEL, fg=SUB, font=(FONT, 8), anchor="w")
        tip.pack(fill="x", padx=10)
        self.arts_frame = tk.Frame(self, bg=PANEL)
        self.arts_frame.pack(fill="x", padx=8, pady=(2, 0))
        self.art_btns = {}
        for i, art in enumerate(NINE_ARTS):
            b = tk.Button(self.arts_frame, text="", height=3, justify="center",
                          command=lambda k=art["key"]: self.app.practice_art(k),
                          bg=PANEL2, fg=TXT, relief="flat", font=(FONT, 9),
                          cursor="hand2", activebackground="#202634")
            b.grid(row=i // 5, column=i % 5, padx=3, pady=3, sticky="nsew")
            self.art_btns[art["key"]] = b
        for c in range(5):
            self.arts_frame.columnconfigure(c, weight=1)

        self.text = tk.Text(self, wrap="word", bg=LOG_BG, fg=TXT, relief="flat",
                            bd=0, padx=10, pady=6, font=(FONT, 9), height=13)
        self.text.pack(fill="both", expand=True, padx=8, pady=6)
        for tag, col in (("bl", ACC), ("ok", OK), ("warn", WARN),
                         ("bad", BAD), ("meta", SUB)):
            self.text.tag_config(tag, foreground=col)
        self.refresh()

    # ------------------------------------------------------ 榜位可视化 ----
    def _draw_rank(self):
        c = self.rank_cv
        w, h = c.winfo_width(), c.winfo_height()
        if w < 80 or h < 40:
            return
        c.delete("all")
        try:
            r = self.app.engine.level_rating()
        except Exception:
            return
        ml, mr = 12, 12
        # 榜位进度条(境界内)
        RoundedRect.bar(c, ml, 26, w - mr, 44, 8, r["rank_pos"], ACC, "#1B2029", EDGE)
        c.create_text(ml, 14, text="%s %s · 段位 %s · 榜位 %d/100"
                      % (r["level_realm_emoji"], r["level_realm_name"],
                         r["tier"], r["rank"]),
                      anchor="w", fill=TXT, font=(FONT, 9, "bold"))
        c.create_text(w - mr, 14, text="等效 %s %s"
                      % (r["role_label"], r["equiv_age"]),
                      anchor="e", fill=VIOLET, font=(FONT, 9))
        # 四境界刻度
        pw = w - ml - mr
        for i, rm in enumerate(REALMS):
            x = ml + pw * (i / float(len(REALMS)))
            rs = realm_index(r["equiv_day"])
            col = ACC if i == rs else EDGE
            c.create_line(x, 50, x, 58, fill=col)
            c.create_text(x + 3, 63, text="%s%s" % (rm["emoji"], rm["name"]),
                          anchor="w", fill=(TXT if i == rs else SUB), font=(FONT, 8))
        c.create_text(w - mr, 63, text="实际境界 %s%s · %s"
                      % (r["realm_emoji"], r["realm_name"], r["trend"]),
                      anchor="e", fill=SUB, font=(FONT, 8))

    # ---------------------------------------------------------- 刷新 ----
    def refresh(self):
        eng = self.app.engine
        try:
            r = eng.level_rating()
        except Exception:
            return
        # 九宫格: 每一式的修为与段位
        for a in r["arts"]:
            m = a["mastery"]
            col = OK if m >= 0.85 else (ACC if m >= 0.6 else
                                        (WARN if m >= 0.3 else TXT))
            btn = self.art_btns.get(a["key"])
            if btn is not None:
                btn.configure(text="%s %s\n%s %.0f%%"
                                   % (a["ch"], a["name"], a["tier"], m * 100),
                              fg=col)
        # 明细
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", "修为 %.2f / 5.00   |   实际境界 %s%s(%s)   |   水平境界 %s%s   |   %s\n"
                 % (r["score5"], r["realm_emoji"], r["realm_name"], r["grade"],
                    r["level_realm_emoji"], r["level_realm_name"], r["trend"]), "bl")
        t.insert("end", "统一量度: 你现在的水平 ≈ %s %s · %s · 榜位 %d/100(境界内 %s)\n"
                 % (r["role_label"], r["equiv_age"], r["tier"], r["rank"], r["tier"]), "meta")
        t.insert("end", "与同龄(实际年龄)相比: %s   |   距 K12 顶点还剩 %d 天   |   下一境: %s\n"
                 % (r["trend"], eng.remain_days, r["next_realm"]), "meta")
        t.insert("end", "\n当前境界要务: %s —— %s\n" % (r["focus"], r["task"]), "warn")
        t.insert("end", "九字秘法总修为 %.0f%% (%d/%d 式已解锁)\n"
                 % (r["arts_avg"] * 100, r["arts_unlocked"], r["arts_total"]), "bl")
        for a in r["arts"]:
            t.insert("end", "  %s %s(%s·%s) 修为 %.0f%% · %s · 修炼%d次(对%d/错%d)\n"
                     % (a["ch"], a["name"], a["realm"], a["tier"], a["mastery"] * 100,
                        a["tip"], a["uses"], a["ok"], a["err"]),
                     ("ok" if a["mastery"] >= 0.6 else
                      ("warn" if a["mastery"] >= 0.25 else "bad")))
        t.insert("end", "\n榜样时间轴(%s):\n" % r["role_label"], "bl")
        for txt in r["milestone_done"]:
            t.insert("end", "  ✓ %s\n" % txt, "ok")
        if r["milestone_next"]:
            t.insert("end", "  → 下一目标(约%d岁): %s%s\n"
                     % (r["milestone_next_age"], r["milestone_next"],
                        ("  [%s]" % r["milestone_next_goal"]) if r["milestone_next_goal"] else ""),
                     "warn")
        t.insert("end", "\n「创」式当前应演化的物理模型: %s   (模型库 %d/%d)\n"
                 % (r["model"], len(PHYSICS_MODELS), r["model_total"]), "bl")
        t.configure(state="disabled")

    def export(self):
        from tkinter import filedialog
        default = os.path.join(os.path.expanduser("~"),
                               "ai学生_修炼档案_%s.json"
                               % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        path = filedialog.asksaveasfilename(
            title="导出修炼档案", initialfile=os.path.basename(default),
            initialdir=os.path.dirname(default), defaultextension=".json",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.app.engine.level_rating(), f,
                          ensure_ascii=False, indent=1)
            self.app.toast("🀄 修炼档案已导出", path, ACC, 8)
        except Exception as e:
            self.app.toast("🀄 导出失败", str(e), BAD, 8)


# ============================================================ 主程序 App ====

class App:
    """AI学生 图形主程序: 顶栏学生信息+摄像头 | 四分区(GUI) | 状态栏。"""

    def __init__(self, root):
        self.root = root
        self._closing = False
        self.cfg = cfg_load()
        self.ui_q = queue.Queue()
        self.engine = AIStudentEngine()
        self.vault = DataVault()
        self.vault.ensure()
        self.vault.write_manifest()
        self._load_cfg_to_engine()
        self._feed_idx = 0
        self._save_job = None
        self._pilot_next = 0.0
        self._curve_key = None
        self._archiving = False
        self._last_arch_abs = None
        self._guide = None
        self.material_days_left = 0        # 教材自动学习剩余天数(0=未在跑)

        # ---------- 样式(干净利落) ----------
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TCombobox", fieldbackground=INPUT_BG, background="#232C3A",
                        foreground=TXT, arrowcolor=ACC, bordercolor=EDGE,
                        lightcolor=EDGE, darkcolor=EDGE, selectbackground="#1A2230",
                        selectforeground=TXT, padding=2)
        style.map("TCombobox", fieldbackground=[("readonly", INPUT_BG)])
        root.option_add("*TCombobox*Listbox.background", "#1A2230")
        root.option_add("*TCombobox*Listbox.foreground", TXT)
        root.option_add("*TCombobox*Listbox.selectBackground", "#26364A")
        root.option_add("*Menu.background", PANEL2)
        root.option_add("*Menu.foreground", TXT)
        root.option_add("*Menu.activeBackground", "#26364A")
        root.option_add("*Menu.activeForeground", TXT)
        root.configure(bg=BG)

        # ================= 菜单栏(传统软件式, 功能高度集成) =================
        mb = tk.Menu(root, tearoff=0, font=(FONT, 9))
        m_file = tk.Menu(mb, tearoff=0, font=(FONT, 9))
        m_file.add_command(label="💾 保存设置", command=self.save_cfg)
        m_file.add_command(label="📤 导出思考日志", command=lambda: self.thinkzone.export())
        m_file.add_command(label="📂 打开数据仓库", command=lambda: self.camera.open_folder())
        m_file.add_separator()
        m_file.add_command(label="退出", command=self.close)
        mb.add_cascade(label="文件", menu=m_file)
        m_stu = tk.Menu(mb, tearoff=0, font=(FONT, 9))
        m_stu.add_command(label="♻ 重置学习进度(重新开始)", command=self.reset_progress)
        mb.add_cascade(label="学生", menu=m_stu)
        m_model = tk.Menu(mb, tearoff=0, font=(FONT, 9))
        m_model.add_command(label="🔑 API密钥 / 模型设置…", command=self.open_settings)
        m_model.add_command(label="探测本地 Ollama 模型",
                            command=lambda b=self.cfg_local_base():
                            self.go_thread(lambda: self.local.probe(b)))
        m_model.add_command(label="测试外部 API 连接", command=lambda: self.remote.test_conn())
        mb.add_cascade(label="模型", menu=m_model)
        m_cam = tk.Menu(mb, tearoff=0, font=(FONT, 9))
        m_cam.add_command(label="📷 摄像头窗口…", command=self.open_camera_dlg)
        m_cam.add_command(label="一键打开/关闭摄像头", command=self.toggle_camera)
        m_cam.add_command(label="开始/停止录制", command=lambda: self.camera.rec_toggle())
        m_cam.add_command(label="🔄 实时双模型同步分析", command=lambda: (self.camera.rt_var.set(True), self.camera.rt_toggle()))
        m_cam.add_command(label="⚡ 本机算力评估", command=lambda: self.camera.assess_local())
        m_cam.add_separator()
        m_cam.add_command(label="☁ 算力: 本机优先", command=lambda: self.set_cloud("本机优先"))
        m_cam.add_command(label="☁ 算力: 阿里云百炼·视觉", command=lambda: self.set_cloud("阿里云百炼·视觉"))
        m_cam.add_command(label="☁ 算力: 阿里云EAS·自定义", command=lambda: self.set_cloud("阿里云EAS·自定义"))
        mb.add_cascade(label="摄像头", menu=m_cam)
        m_data = tk.Menu(mb, tearoff=0, font=(FONT, 9))
        m_data.add_command(label="📁 上传视频 → 双模型分析 → AI学生档案", command=self.upload_video)
        m_data.add_command(label="📚 生成 4380天 档案(Word+MD+JSON+语料)", command=self.archive_all_btn)
        m_data.add_command(label="📂 打开数据仓库", command=lambda: self.camera.open_folder())
        m_data.add_command(label="🧭 学习轨迹窗口…", command=self.open_traj)
        m_data.add_command(label="🀄 修炼 · 境界榜位 · 九字秘法…", command=self.open_level)
        m_data.add_command(label="📚 教材投喂 · 自动学习…", command=self.ingest_material)
        m_data.add_command(label="📖 使用文档(生成并打开)", command=self.open_usage_doc)
        mb.add_cascade(label="数据", menu=m_data)
        m_help = tk.Menu(mb, tearoff=0, font=(FONT, 9))
        m_help.add_command(label="🎬 新手引导动画", command=self.start_guide)
        m_help.add_command(label="📖 使用文档", command=self.open_usage_doc)
        m_help.add_command(label="关于", command=lambda: tk.messagebox.showinfo(
            "关于", "%s v%s\n专利思想: ai学生教育预测模型\n数据仓库: %s"
            % (APP_NAME, APP_VER, CAM_DIR)))
        mb.add_cascade(label="帮助", menu=m_help)
        root.configure(menu=mb)
        self.menu = mb

        # ================= 顶栏工具栏(集成大部分功能) =================
        bar = tk.Frame(root, bg=PANEL, highlightbackground=EDGE,
                       highlightthickness=1)
        bar.pack(fill="x")
        self.toolbar = bar
        self.btn_cam = tk.Button(bar, text="📷 一键打开摄像头", command=self.toggle_camera,
                                 bg="#1C2433", fg=ACC, relief="flat",
                                 font=(FONT, 9, "bold"), cursor="hand2")
        self.btn_cam.pack(side="left", padx=(10, 2), pady=6)
        self.btn_rec = tk.Button(bar, text="● 录制", command=lambda: self.camera.rec_toggle(),
                                 bg=PANEL2, fg="#C2B08C", relief="flat",
                                 font=(FONT, 9), cursor="hand2")
        self.btn_rec.pack(side="left", padx=2, pady=6)
        self.btn_api = tk.Button(bar, text="🔑 API密钥", command=self.open_settings,
                                 bg=PANEL2, fg=ACC, relief="flat",
                                 font=(FONT, 9, "bold"), cursor="hand2")
        self.btn_api.pack(side="left", padx=2, pady=6)
        self.btn_up = tk.Button(bar, text="📁 上传视频", command=self.upload_video,
                                bg=PANEL2, fg=WARN, relief="flat",
                                font=(FONT, 9, "bold"), cursor="hand2")
        self.btn_up.pack(side="left", padx=2, pady=6)
        self.btn_chat = tk.Button(bar, text="💬 双模型对话", command=self.open_chat,
                                  bg=PANEL2, fg=TXT, relief="flat",
                                  font=(FONT, 9), cursor="hand2")
        self.btn_chat.pack(side="left", padx=2, pady=6)
        self.btn_arch = tk.Button(bar, text="📚 4380天档案", command=self.archive_all_btn,
                                  bg=PANEL2, fg=VIOLET, relief="flat",
                                  font=(FONT, 9), cursor="hand2")
        self.btn_arch.pack(side="left", padx=2, pady=6)
        self.btn_traj = tk.Button(bar, text="🧭 学习轨迹", command=self.open_traj,
                                  bg=PANEL2, fg=TXT, relief="flat",
                                  font=(FONT, 9), cursor="hand2")
        self.btn_traj.pack(side="left", padx=2, pady=6)
        self.btn_level = tk.Button(bar, text="🀄 修炼·九字秘法", command=self.open_level,
                                   bg="#1C2433", fg=ACC, relief="flat",
                                   font=(FONT, 9, "bold"), cursor="hand2")
        self.btn_level.pack(side="left", padx=2, pady=6)
        self.btn_mat = tk.Button(bar, text="📚 教材投喂", command=self.toggle_material,
                                 bg=PANEL2, fg=WARN, relief="flat",
                                 font=(FONT, 9, "bold"), cursor="hand2")
        self.btn_mat.pack(side="left", padx=2, pady=6)
        self.btn_guide = tk.Button(bar, text="🎬 引导", command=self.start_guide,
                                   bg=PANEL2, fg=TXT, relief="flat",
                                   font=(FONT, 9), cursor="hand2")
        self.btn_guide.pack(side="left", padx=2, pady=6)
        # ---- 学生信息(内嵌顶栏右侧, 少数信息外露) ----
        self.name_var = tk.StringVar(value=self.engine.student_name)
        tk.Label(bar, text="👦", bg=PANEL, font=(FONT, 9)).pack(side="right", padx=(0, 1))
        e_name = tk.Entry(bar, textvariable=self.name_var, width=7, bg=INPUT_BG,
                          fg=TXT, relief="flat", font=(FONT, 9),
                          insertbackground=ACC)
        e_name.pack(side="right", padx=(0, 6), pady=6, ipady=2)
        self.name_var.trace_add("write", lambda *a: self._on_name())
        self.grade_var = tk.StringVar(value=GRADES[self.engine.grade_idx])
        cb_g = ttk.Combobox(bar, textvariable=self.grade_var, width=9,
                            values=GRADES, state="readonly", font=(FONT, 9))
        cb_g.pack(side="right", padx=2, pady=6)
        cb_g.bind("<<ComboboxSelected>>", self._on_grade)
        self.state_var = tk.StringVar(value=self.engine.learn_state)
        cb_s = ttk.Combobox(bar, textvariable=self.state_var, width=8,
                            values=STATE_OPTS, state="readonly", font=(FONT, 9))
        cb_s.pack(side="right", padx=2, pady=6)
        cb_s.bind("<<ComboboxSelected>>", self._on_state)
        self.role_keys = list(ROLE_MODELS.keys())
        self.role_var = tk.StringVar(value="%s %s" % (
            ROLE_MODELS[self.engine.role_key]["emoji"],
            ROLE_MODELS[self.engine.role_key]["label"]))
        cb_r = ttk.Combobox(bar, textvariable=self.role_var, width=15,
                            values=["%s %s" % (ROLE_MODELS[k]["emoji"],
                                               ROLE_MODELS[k]["label"])
                                    for k in self.role_keys],
                            state="readonly", font=(FONT, 9))
        cb_r.pack(side="right", padx=2, pady=6)
        cb_r.bind("<<ComboboxSelected>>", self._on_role)
        # ---- 关键徽章行(仅少数信息) ----
        chip_row = tk.Frame(bar, bg=PANEL)
        chip_row.pack(fill="x", padx=10, pady=(0, 6))
        self.chips = {}
        for key in ("cam", "score", "equiv", "gap", "stage", "remain", "fat", "att"):
            lab = tk.Label(chip_row, bg=CHIP_BG, fg=SUB, font=(FONT, 8), padx=7,
                           pady=1, anchor="center")
            lab.pack(side="left", padx=(0, 5))
            self.chips[key] = lab
        tk.Label(chip_row, text="", bg=PANEL).pack(side="left", expand=True)

        # ================= 主区(仅思考区 + 成长进度) =================
        main = tk.Frame(root, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)
        main.columnconfigure(0, weight=3)
        main.columnconfigure(1, weight=2)
        main.rowconfigure(0, weight=1)
        self.thinkzone = ThinkZone(main, self)
        self.thinkzone.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self.progress = ProgressZone(main, self)
        self.progress.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

        # ================= 三个功能窗口(初始隐藏, 工具栏唤起) ==========
        # 摄像头窗口
        dlg_c = tk.Toplevel(root)
        dlg_c.title("📷 摄像头 · 录制与双模型实时分析")
        dlg_c.geometry("396x470")
        dlg_c.configure(bg=BG)
        self.camera = CameraPanel(dlg_c, self)
        self.camera.pack(fill="both", expand=True, padx=6, pady=6)
        dlg_c.withdraw()
        self.dlg_camera = dlg_c
        # 双模型对话窗口
        dlg_t = tk.Toplevel(root)
        dlg_t.title("💬 双模型对话 · 本地 deepseek-r1:7b ‖ 外部API")
        dlg_t.geometry("1100x580")
        dlg_t.configure(bg=BG)
        self.local = LocalZone(dlg_t, self)
        self.local.grid(row=0, column=0, sticky="nsew", padx=(6, 3), pady=6)
        self.remote = RemoteZone(dlg_t, self)
        self.remote.grid(row=0, column=1, sticky="nsew", padx=(3, 6), pady=6)
        dlg_t.columnconfigure(0, weight=1)
        dlg_t.columnconfigure(1, weight=1)
        dlg_t.rowconfigure(0, weight=1)
        dlg_t.withdraw()
        self.dlg_chat = dlg_t
        # API密钥/模型设置窗口
        dlg_s = tk.Toplevel(root)
        dlg_s.title("🔑 API密钥 · 模型设置")
        dlg_s.geometry("600x360")
        dlg_s.configure(bg=BG)
        self.settings_dlg = dlg_s
        self._build_settings(dlg_s)
        dlg_s.withdraw()
        # 学习轨迹窗口
        dlg_tr = tk.Toplevel(root)
        dlg_tr.title("🧭 学习轨迹 · 学习闭环记录")
        dlg_tr.geometry("720x560")
        dlg_tr.configure(bg=BG)
        self.traj = TrajectoryPanel(dlg_tr, self)
        self.traj.pack(fill="both", expand=True, padx=6, pady=6)
        dlg_tr.withdraw()
        self.dlg_traj = dlg_tr
        # 修炼窗口(境界榜位 + 九字秘法)
        dlg_lv = tk.Toplevel(root)
        dlg_lv.title("🀄 修炼 · 境界榜位 · 九字秘法")
        dlg_lv.geometry("880x640")
        dlg_lv.configure(bg=BG)
        self.level = LevelPanel(dlg_lv, self)
        self.level.pack(fill="both", expand=True, padx=6, pady=6)
        dlg_lv.withdraw()
        self.dlg_level = dlg_lv

        self.status = tk.Label(root, text="启动中…", bg=PANEL2, fg=SUB,
                               font=(FONT, 8), anchor="w", padx=12, pady=3)
        self.status.pack(fill="x", side="bottom")

        self.toaster = Toaster(root, lambda: (bar.winfo_height() or 120) + 34)

        # ---------- 恢复用户设置到控件 ----------
        self._apply_cfg_to_ui()
        try:                                # 外部API未配置 → 给一次明确指引
            if not (self.remote.key_var.get() or "").strip():
                self.think("TIP", "外部API未配置: 点工具栏「🔑API密钥」→ 填 地址/密钥/模型"
                                  " → 保存并关闭; 之后上传视频才会做外部加强评分"
                                  "(不配置也能生成档案)")
                self.toast("🔑 外部API未配置",
                           "点工具栏「🔑 API密钥」→ 填 地址/密钥/模型 → 保存并关闭;\n"
                           "之后上传视频才会做外部加强评分(不配置也能生成档案)",
                           WARN, 10)
        except Exception:
            pass
        self.status_set(SUB, "就绪 · 引擎启动")
        root.protocol("WM_DELETE_WINDOW", self.close)
        # ---------- 启动序列 ----------
        root.after(500, lambda b=self.cfg_local_base():
                   self.go_thread(lambda: self.local.probe(b)))
        root.after(1200, self._welcome)
        root.after(1600, self._startup_camera)
        self._tick()

    # ------------------------------------------------ 工具栏/窗口 ----
    def _on_name(self):
        v = self.name_var.get().strip() or "小原"
        self.engine.student_name = v
        self.cfg_dirty()

    def _on_grade(self, _e=None):
        idx = GRADES.index(self.grade_var.get())
        eng = self.engine
        old = eng.grade_idx
        eng.grade_idx = idx
        eng.sim_day = min(eng.sim_day, eng.allowed_exec)
        eng._finished_announced = False
        eng.emit("STATUS", "📊 学情校准: 年级 %s→%s (起点=%s, 剩余%d天)"
                 % (GRADES[old], GRADES[idx], age_str(eng.base_days),
                    eng.remain_days))
        self.cfg_dirty()

    def _on_state(self, _e=None):
        eng = self.engine
        v = self.state_var.get()
        old = eng.learn_state
        eng.learn_state = v
        d = STATE_EFFECT.get(v, 0.0)
        if d:
            eng.student.attention = clamp(eng.student.attention + d)
            eng.emit("SENSE", "👁 学习状态: %s→%s, 注意力%s%.0f%%"
                     % (old, v, "+" if d >= 0 else "", d * 100))
        self.cfg_dirty()

    def _on_role(self, _e=None):
        eng = self.engine
        for k in self.role_keys:
            r = ROLE_MODELS[k]
            if self.role_var.get().startswith(r["emoji"]):
                eng.role_key = k
                break
        eng.emit("GOAL", "🎯 榜样模型切换: 终点 = %s | %s"
                 % (eng.role()["label"], eng.role()["desc"]))
        self.cfg_dirty()

    def toolbar_refresh(self):
        eng = self.engine
        ch = self.chips
        equiv_day, gap, score, ideal = eng.dual_timeline()
        st, col = eng.gap_status()
        cam_on = self.camera.cam_active()
        rec = self.camera.recording
        ch["cam"].configure(
            text="📷 摄像头: %s" % ("●录制中" if rec else ("运行中" if cam_on else "已关闭")),
            fg=(OK if (cam_on and not rec) else (BAD if not cam_on else WARN)))
        ch["score"].configure(text="⭐ 成长分 %.2f/5" % score, fg=ACC)
        ch["equiv"].configure(text="🏁 等效榜样 %s" % age_str(equiv_day), fg=VIOLET)
        ch["gap"].configure(text="%s %d天" % (st, abs(gap)), fg=col)
        ch["stage"].configure(text="%s %s" % (eng.stage()[1], eng.stage()[0]))
        ch["remain"].configure(text="⏳ 剩%d天" % eng.remain_days)
        ch["fat"].configure(text="😴 %.0f%%" % (eng.student.fatigue * 100),
                            fg=WARN if eng.student.fatigue > 0.6 else SUB)
        ch["att"].configure(text="👀 %.0f%%" % (eng.student.attention * 100))
        self.btn_cam.configure(text="📷 关闭摄像头" if cam_on else "📷 一键打开摄像头")

    def toggle_camera(self):
        if self.camera.cam_active():
            self.camera.stop_camera()
        else:
            self.camera.start_camera()
            self.open_camera_dlg()
        self.toolbar_refresh()

    def open_camera_dlg(self):
        try:
            self.dlg_camera.deiconify()
            self.dlg_camera.lift()
        except Exception:
            pass

    def open_chat(self):
        try:
            self.dlg_chat.deiconify()
            self.dlg_chat.lift()
        except Exception:
            pass

    def open_traj(self):
        try:
            self.traj.refresh()
            self.dlg_traj.deiconify()
            self.dlg_traj.lift()
        except Exception:
            pass

    def open_level(self):
        try:
            self.level.refresh()
            self.dlg_level.deiconify()
            self.dlg_level.lift()
            self.vault.save_level_rating(self.engine)
        except Exception:
            pass

    def open_settings(self):
        try:
            self.settings_dlg.deiconify()
            self.settings_dlg.lift()
        except Exception:
            pass

    def set_cloud(self, mode):
        self.camera.cloud_var.set(mode)
        self.camera.cloud_selected()

    def reset_progress(self):
        if not tk.messagebox.askyesno(
                "重置学习进度", "将清空当前学习进度(维度/天数/轨迹)并从当前年级重新开始,\n"
                "数据仓库中的历史档案不会被删除。确定?"):
            return
        eng = self.engine
        eng.student = StudentState()
        eng.sim_day = 0
        eng.auto_lesson_count = 0
        eng.perf_history.clear()
        eng.traj_rows.clear()
        eng.skills.clear()
        eng.errors.clear()
        eng.episodes.clear()
        eng.memory_records.clear()
        eng._episode_flushed = 0
        eng._memory_flushed = 0
        eng._finished_announced = False
        eng.emit("SYS", "♻ 学习进度已重置: 空白学生体重新出发(%s)"
                 % GRADES[eng.grade_idx])
        self.save_cfg()
        self.engine_ui_refresh()
        self.toast("♻ 已重置", "空白学生体已重新出发; 历史档案保留在数据仓库", ACC, 6)

    def upload_video(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(
            title="选择要分析的学习视频",
            filetypes=[("视频文件", "*.mp4 *.avi *.mov *.mkv *.wmv"),
                       ("所有文件", "*.*")])
        if not path:
            return
        self.toast("📁 开始视频分析",
                   "将采样多帧, 由本地‖外部两个大模型并行分析并生成AI学生档案…", ACC, 8)
        self.camera.analyze_video_file(path)

    def open_usage_doc(self):
        try:
            p = write_usage_doc(self.vault)
            if p and os.path.exists(p):
                os.startfile(p)
                self.toast("📖 使用文档", "已生成并打开:\n%s" % p, ACC, 8)
        except Exception as e:
            self.toast("📖 使用文档", "打开失败: %s" % e, BAD, 8)

    def start_guide(self, auto=False):
        if auto:
            try:
                if self.cfg.get("guide_done"):
                    return
            except Exception:
                pass
        if not hasattr(self, "_guide") or self._guide is None:
            self._guide = GuideOverlay(self)
        self._guide.restart(auto)

    def _build_settings(self, top):
        """🔑 API密钥/模型设置

        ① 本地 Ollama 地址/模型; ② 外部 API(预设→地址→API密钥→模型→测试连接)。
        密钥输入框常显且可点「显示」核对, 测试/保存结果直接反馈在本窗口内。
        """
        try:
            top.geometry("780x620")
            top.minsize(700, 540)
        except Exception:
            pass
        body = tk.Frame(top, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        tk.Label(body, text="🔑 API密钥 · 模型设置", bg=BG, fg=TXT,
                 font=(FONT, 13, "bold")).grid(row=0, column=0, columnspan=6,
                                               sticky="w")
        tk.Label(body, text="外部大模型API用于「上传视频→加强评分」与视觉分析; "
                            "配置保存在 %s" % CFG_PATH,
                 bg=BG, fg=SUB, font=(FONT, 8), justify="left", wraplength=720) \
            .grid(row=1, column=0, columnspan=6, sticky="w", pady=(2, 8))

        # ---------------- ① 本地 Ollama ----------------
        tk.Label(body, text="① 本地大模型 (Ollama)", bg=BG, fg=ACC,
                 font=(FONT, 10, "bold")).grid(row=2, column=0, columnspan=6,
                                               sticky="w", pady=(6, 2))
        tk.Label(body, text="地址:", bg=BG, fg=SUB, font=(FONT, 9)).grid(
            row=3, column=0, sticky="e", padx=(0, 6))
        e1 = tk.Entry(body, textvariable=self.local.base_var, width=36,
                      bg=INPUT_BG, fg=TXT, relief="flat", font=(FONT, 9),
                      insertbackground=ACC)
        e1.grid(row=3, column=1, columnspan=2, sticky="we", padx=(0, 12), ipady=3)
        tk.Label(body, text="模型:", bg=BG, fg=SUB, font=(FONT, 9)).grid(
            row=3, column=3, sticky="e", padx=(0, 6))
        e2 = tk.Entry(body, textvariable=self.local.model_var, width=20,
                      bg=INPUT_BG, fg=TXT, relief="flat", font=(FONT, 9),
                      insertbackground=ACC)
        e2.grid(row=3, column=4, sticky="we", padx=(0, 12), ipady=3)
        tk.Button(body, text="探测", command=lambda b=self.cfg_local_base():
                  self.go_thread(lambda: self.local.probe(b)), bg=PANEL2, fg=ACC,
                  relief="flat", font=(FONT, 9), cursor="hand2", padx=10).grid(
            row=3, column=5, sticky="e")

        # ---------------- ② 外部大模型 API ----------------
        tk.Label(body, text="② 外部大模型 API (上传视频加强评分 / 视觉分析)",
                 bg=BG, fg=VIOLET, font=(FONT, 10, "bold")).grid(
            row=4, column=0, columnspan=6, sticky="w", pady=(16, 2))
        tk.Label(body, text="接口预设:", bg=BG, fg=SUB, font=(FONT, 9)).grid(
            row=5, column=0, sticky="e", padx=(0, 6))
        cb = ttk.Combobox(body, textvariable=self.remote.preset_var, width=20,
                          values=[p[0] for p in REMOTE_PRESETS],
                          state="readonly", font=(FONT, 9))
        cb.grid(row=5, column=1, sticky="we", padx=(0, 12))
        cb.bind("<<ComboboxSelected>>", self.remote.apply_preset)
        tk.Button(body, text="应用预设", command=self.remote.apply_preset,
                  bg=PANEL2, fg=ACC, relief="flat", font=(FONT, 9),
                  cursor="hand2", padx=10).grid(row=5, column=2, sticky="w")

        tk.Label(body, text="接口地址:", bg=BG, fg=SUB, font=(FONT, 9)).grid(
            row=6, column=0, sticky="e", padx=(0, 6), pady=(6, 0))
        e4 = tk.Entry(body, textvariable=self.remote.url_var, width=54,
                      bg=INPUT_BG, fg=TXT, relief="flat", font=(FONT, 9),
                      insertbackground=ACC)
        e4.grid(row=6, column=1, columnspan=5, sticky="we", padx=(0, 12),
                pady=(6, 0), ipady=3)

        tk.Label(body, text="API密钥:", bg=BG, fg=WARN, font=(FONT, 9, "bold")) \
            .grid(row=7, column=0, sticky="e", padx=(0, 6), pady=(6, 0))
        self.key_entry = tk.Entry(body, textvariable=self.remote.key_var, width=54,
                                  bg=INPUT_BG, fg=TXT, relief="flat",
                                  font=(FONT, 10), show="*",
                                  insertbackground=ACC)
        self.key_entry.grid(row=7, column=1, columnspan=3, sticky="we",
                            pady=(6, 0), ipady=4)
        self.show_key_var = tk.BooleanVar(value=False)
        tk.Checkbutton(body, text="显示", variable=self.show_key_var,
                       command=self._toggle_key_show, bg=BG, fg=SUB,
                       selectcolor=BG, activebackground=BG, activeforeground=TXT,
                       font=(FONT, 9), cursor="hand2").grid(
            row=7, column=4, sticky="w", padx=(8, 0), pady=(6, 0))
        tk.Button(body, text="测试连接", command=self._test_api_from_settings,
                  bg=PANEL2, fg=ACC, relief="flat", font=(FONT, 9),
                  cursor="hand2", padx=10).grid(row=7, column=5, sticky="e",
                                                padx=(6, 0), pady=(6, 0))
        tk.Label(body, text="把整段密钥粘贴进来即可(可含 sk- 前缀); Ctrl+V 粘贴",
                 bg=BG, fg=SUB, font=(FONT, 8)).grid(row=8, column=1,
                                                     columnspan=3, sticky="w",
                                                     padx=(2, 0))
        tk.Button(body, text="🖼 测试视觉", command=self._test_api_vision,
                  bg=PANEL2, fg=VIOLET, relief="flat", font=(FONT, 9),
                  cursor="hand2", padx=8).grid(row=8, column=5, sticky="e",
                                               pady=(2, 0))

        tk.Label(body, text="模型名:", bg=BG, fg=SUB, font=(FONT, 9)).grid(
            row=9, column=0, sticky="e", padx=(0, 6), pady=(6, 0))
        e3 = tk.Entry(body, textvariable=self.remote.m_var, width=30,
                      bg=INPUT_BG, fg=TXT, relief="flat", font=(FONT, 9),
                      insertbackground=ACC)
        e3.grid(row=9, column=1, sticky="we", padx=(0, 12), pady=(6, 0), ipady=3)
        tk.Label(body, text="视觉评分填 qwen-vl-plus / gpt-4o; 纯文本填 deepseek-chat",
                 bg=BG, fg=SUB, font=(FONT, 8)).grid(row=9, column=2,
                                                     columnspan=3, sticky="w",
                                                     pady=(6, 0))

        self.api_state = tk.Label(body, text="", bg=BG, fg=SUB, font=(FONT, 9),
                                  justify="left", wraplength=720)
        self.api_state.grid(row=10, column=0, columnspan=6, sticky="w",
                            pady=(12, 0))

        tk.Label(body, text="☁ 阿里云百炼(DashScope): 先在阿里云百炼控制台创建API-Key, "
                            "点下面「百炼·视觉」自动填好地址与 qwen-vl-plus, 再把"
                            "API-Key粘到「API密钥」→ 保存; 用「🖼 测试视觉」验证",
                 bg=BG, fg=SUB, font=(FONT, 8), justify="left", wraplength=720) \
            .grid(row=11, column=0, columnspan=6, sticky="w", pady=(14, 2))

        tk.Button(body, text="☁ 百炼·文本 qwen-plus",
                  command=lambda: self._fill_bailian("qwen-plus"), bg=PANEL2,
                  fg=WARN, relief="flat", font=(FONT, 9), cursor="hand2",
                  padx=8).grid(row=12, column=0, sticky="w", pady=(10, 0))
        tk.Button(body, text="☁ 百炼·视觉 qwen-vl-plus",
                  command=lambda: self._fill_bailian("qwen-vl-plus"), bg=PANEL2,
                  fg=WARN, relief="flat", font=(FONT, 9), cursor="hand2",
                  padx=8).grid(row=12, column=1, sticky="w", pady=(10, 0))
        tk.Button(body, text="📂 直接编辑配置文件", command=self._open_cfg_file,
                  bg=PANEL2, fg=SUB, relief="flat", font=(FONT, 9),
                  cursor="hand2", padx=10).grid(row=12, column=2, columnspan=2,
                                                sticky="w", pady=(10, 0))
        tk.Button(body, text="💾 保存并关闭",
                  command=lambda: self._save_settings(top), bg="#1C2433",
                  fg=ACC, relief="flat", font=(FONT, 10, "bold"),
                  cursor="hand2", padx=14).grid(row=12, column=4, columnspan=2,
                                                sticky="e", pady=(10, 0))
        for c in (1, 2, 4):
            body.columnconfigure(c, weight=1)
        for w in (e1, e2, e3, e4, self.key_entry):
            w.bind("<FocusOut>", lambda _e: self.cfg_dirty())
            w.bind("<Return>", lambda _e: self._save_settings(top))
        self.refresh_api_state()

    def _toggle_key_show(self):
        """显示/隐藏 API 密钥输入框内容。"""
        try:
            self.key_entry.configure(show="" if self.show_key_var.get() else "*")
        except Exception:
            pass

    def refresh_api_state(self):
        """设置窗口内显示: 外部API是否已配置完整(地址+密钥+模型)。"""
        try:
            url = self.remote.url_var.get().strip()
            key = self.remote.key_var.get().strip()
            model = self.remote.m_var.get().strip()
        except Exception:
            return
        ok = bool(url and key and model)
        if ok:
            txt = "✅ 外部API已配置: %s · %s · 密钥 %s" % (url, model, mask_key(key))
        else:
            txt = ("⚠ 外部API未配置完整(需要 地址 + API密钥 + 模型名): "
                   "地址%s · 密钥%s · 模型%s"
                   % ("✓" if url else "✗", "✓" if key else "✗",
                      "✓" if model else "✗"))
        if hasattr(self, "api_state"):
            try:
                self.api_state.configure(text=txt, fg=(OK if ok else WARN))
            except Exception:
                pass

    def _save_settings(self, top=None):
        """保存配置并明确反馈"存了什么"。"""
        try:
            self.save_cfg()
        except Exception as e:
            self.toast("🔑 保存失败", str(e), BAD, 8)
            return
        self.refresh_api_state()
        try:
            url = self.remote.url_var.get().strip()
            key = self.remote.key_var.get().strip()
            model = self.remote.m_var.get().strip()
        except Exception:
            url = key = model = ""
        if hasattr(self, "api_state"):
            try:
                self.api_state.configure(
                    text=("💾 已保存到 %s\n地址: %s · 模型: %s · 密钥: %s"
                          % (CFG_PATH, url or "(空)", model or "(空)",
                             mask_key(key))), fg=(OK if key else WARN))
            except Exception:
                pass
        self.think("MODEL", "🔑 外部API设置已保存: 地址=%s 模型=%s 密钥=%s"
                   % (url or "(空)", model or "(空)", mask_key(key)))
        self.toast("🔑 已保存API设置",
                   "地址: %s\n模型: %s\n密钥: %s\n上传视频时外部通道即按此配置执行"
                   % (url or "(空)", model or "(空)", mask_key(key)), ACC, 9)
        if top is not None:
            try:
                top.withdraw()
            except Exception:
                pass

    def _test_api_from_settings(self):
        """测试连接: 结果写回设置窗口(聊天窗口平时隐藏, 那里看不到反馈)。"""
        try:
            url, key, model = self.remote.build_request_snapshot()
        except Exception:
            url, key, model = "", "", ""
        try:
            if not url or not model:
                self.api_state.configure(text="⚠ 请先填写接口地址与模型名", fg=BAD)
                return
            self.api_state.configure(text="⏳ 正在测试连接(最长300秒)…", fg=WARN)
        except Exception:
            pass
        self.think("MODEL", "🔌 测试外部API: %s · %s · 密钥 %s"
                   % (url, model, mask_key(key)))

        def work():
            try:
                out = LLMClient.remote_chat(
                    url, key, model,
                    [{"role": "user", "content": "你好, 请只回复: 连接成功"}],
                    timeout=60)
                return ("ok", str(out))
            except Exception as e:
                return ("err", str(e))

        def done(kind, out):
            try:
                if kind == "ok":
                    self.api_state.configure(text="✅ 连接成功: %s" % out[:150],
                                             fg=OK)
                    self.toast("🔑 外部API连接成功", "模型: %s\n回复: %s"
                               % (model, out[:80]), OK, 8)
                    self.think("MODEL", "✅ 外部API测试通过(%s): %s"
                               % (model, out[:80]))
                else:
                    self.api_state.configure(text="❌ 连接失败: %s" % out[:300],
                                             fg=BAD)
                    self.toast("🔑 外部API连接失败", out[:220], BAD, 10)
                    self.think("MODEL", "⚠ 外部API测试失败: %s" % out[:200])
            except Exception:
                pass

        def run():
            r = work()
            self.push_ui(lambda: done(*r))
        self.go_thread(run)

    def _open_cfg_file(self):
        """用记事本直接编辑配置文件(填 remote.key 后保存, 重启程序生效)。"""
        try:
            self.save_cfg()
            if not os.path.exists(CFG_PATH):
                cfg_save({}, CFG_PATH)
            try:
                subprocess.Popen(["notepad.exe", CFG_PATH])
            except Exception:
                os.startfile(CFG_PATH)
            self.toast("🔑 配置文件已打开",
                       "把 remote 段里的 key 填成你的API密钥, 保存后回程序点"
                       "「保存并关闭」", ACC, 12)
        except Exception as e:
            self.toast("🔑 打开配置文件失败", str(e), BAD, 8)


    def _fill_bailian(self, model=None):
        """一键填入阿里云百炼(DashScope OpenAI兼容)地址与模型, 并把光标送到密钥框。"""
        m = model or CameraPanel.BAILIAN_MODEL
        if "vl" in m:
            self.set_cloud("阿里云百炼·视觉")      # 先切算力模式(它会改地址/模型)
        self.remote.url_var.set(CameraPanel.BAILIAN_URL)
        self.remote.m_var.set(m)
        try:                                     # 预设名放最后, 保证不被覆盖
            self.remote.preset_var.set(
                "阿里云百炼·视觉(qwen-vl-plus)" if "vl" in m
                else "阿里云百炼·通义千问")
        except Exception:
            pass
        self.cfg_dirty()
        try:
            self.key_entry.focus_set()
        except Exception:
            pass
        self.refresh_api_state()
        self.toast("☁ 阿里云百炼已填好",
                   "地址: %s\n模型: %s\n现在把「阿里云百炼API-Key」粘贴到上面的"
                   "「API密钥」框 → 保存并关闭" % (CameraPanel.BAILIAN_URL, m),
                   ACC, 12)
        self.think("MODEL", "☁ 已切换到阿里云百炼: %s · %s(把百炼API-Key填进密钥框即可)"
                   % (CameraPanel.BAILIAN_URL, m))

    def _test_api_vision(self):
        """用一张合成测试图走一遍"发图→视觉模型回答", 直接验证视觉通道。"""
        try:
            url, key, model = self.remote.build_request_snapshot()
        except Exception:
            url, key, model = "", "", ""
        if not url or not model:
            try:
                self.api_state.configure(text="⚠ 请先填写接口地址与模型名", fg=BAD)
            except Exception:
                pass
            return
        if not vision_capable(model):
            try:
                self.api_state.configure(
                    text="⚠ 该模型名看不出视觉能力: %s(视觉请用 qwen-vl-plus / gpt-4o)"
                    % model, fg=WARN)
            except Exception:
                pass
        else:
            try:
                self.api_state.configure(text="🖼 正在把测试图发给 %s …" % model, fg=WARN)
            except Exception:
                pass
        self.think("MODEL", "🖼 视觉通道测试: %s · %s · 密钥 %s"
                   % (url, model, mask_key(key)))

        def make_img():
            if not HAVE_CV2:
                return None
            import numpy as np
            img = np.zeros((240, 320, 3), dtype=np.uint8)
            img[:, :] = (60, 60, 60)
            cv2.rectangle(img, (20, 150), (300, 210), (90, 90, 120), -1)
            cv2.circle(img, (160, 90), 40, (0, 200, 255), -1)
            p = os.path.join(CAM_DIR, "temp", "vision_test.jpg")
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
            except Exception:
                pass
            return p if imwrite_u(p, img) else None

        def work():
            try:
                p = make_img()
                b64 = b64_image(p) if p else None
                if not b64:
                    return ("err", "无法生成测试图片(OpenCV不可用)")
                out = LLMClient.remote_chat_vision(
                    url, key, model,
                    "这是一张测试图片。请一句话描述你看到的形状与颜色, 并回复"
                    "「视觉通道正常」。", b64, timeout=90)
                return ("ok", str(out))
            except Exception as e:
                return ("err", str(e))

        def done(kind, out):
            try:
                if kind == "ok":
                    self.api_state.configure(text="✅ 视觉通道正常: %s" % out[:150],
                                             fg=OK)
                    self.toast("🖼 视觉通道正常", "模型 %s 回复: %s"
                               % (model, out[:80]), OK, 9)
                    self.think("MODEL", "✅ 视觉通道测试通过(%s): %s"
                               % (model, out[:80]))
                else:
                    self.api_state.configure(text="❌ 视觉测试失败: %s" % out[:300],
                                             fg=BAD)
                    self.toast("🖼 视觉测试失败", out[:220], BAD, 10)
                    self.think("MODEL", "⚠ 视觉通道测试失败: %s" % out[:200])
            except Exception:
                pass

        def run():
            r = work()
            self.push_ui(lambda: done(*r))
        self.go_thread(run)

    # ------------------------------------------------ 配置 ----
    def _load_cfg_to_engine(self):
        eng = self.engine
        c = self.cfg.get("student", {})
        eng.student_name = str(c.get("name", "小原"))[:12] or "小原"
        g = c.get("grade")
        if g in GRADES:
            eng.grade_idx = GRADES.index(g)
        else:
            eng.grade_idx = int(clamp(int(c.get("grade_idx", 6)), 0, 11))
        if c.get("state") in STATE_OPTS:
            eng.learn_state = c["state"]
        rk = c.get("role")
        if rk in ROLE_MODELS:
            eng.role_key = rk
        s = self.cfg.get("sim", {})
        eng.sim_day = int(clamp(int(s.get("day", 0)), 0, HORIZON_DAYS - 1))
        dims = s.get("dims")
        if isinstance(dims, dict):
            for k in DIM_KEYS:
                if k in dims:
                    eng.student.dims[k] = clamp(float(dims[k]), 0.0, 1.0)
        eng.student.attention = clamp(float(s.get("attention", 0.85)), 0, 1)
        eng.student.fatigue = clamp(float(s.get("fatigue", 0.15)), 0, 1)
        eng.student.retention = clamp(float(s.get("retention", 1.0)), 0.4, 1)
        eng.auto_lesson_count = int(s.get("lessons", 0))

    def _apply_cfg_to_ui(self):
        try:
            self.name_var.set(self.engine.student_name)
            self.grade_var.set(GRADES[self.engine.grade_idx])
            self.state_var.set(self.engine.learn_state)
            self.role_var.set("%s %s" % (ROLE_MODELS[self.engine.role_key]["emoji"],
                                         ROLE_MODELS[self.engine.role_key]["label"]))
        except Exception:
            pass
        try:
            self.local.base_var.set(str(self.cfg.get("local", {}).get("base",
                                    LOCAL_DEFAULT)))
            m = self.cfg.get("local", {}).get("model")
            if m:
                self.local.model_var.set(str(m))
        except Exception:
            pass
        try:
            r = self.cfg.get("remote", {})
            if r.get("url"):
                self.remote.url_var.set(str(r["url"]))
            if r.get("key"):
                self.remote.key_var.set(str(r["key"]))
            if r.get("model"):
                self.remote.m_var.set(str(r["model"]))
        except Exception:
            pass
        try:
            cm = self.cfg.get("camera", {})
            self.camera.src_var.set(str(cm.get("source", "0")))
            if cm.get("cloud") in ("本机优先", "阿里云百炼·视觉", "阿里云EAS·自定义"):
                self.camera.cloud_var.set(cm["cloud"])
            if cm.get("interval"):
                try:
                    self.camera.rt_iv.delete(0, "end")
                    self.camera.rt_iv.insert(0, str(int(cm["interval"])))
                except Exception:
                    pass
        except Exception:
            pass

    def cfg_dirty(self):
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(1600, self.save_cfg)

    def save_cfg(self):
        self._save_job = None
        eng = self.engine
        cfg = {"student": {"name": eng.student_name,
                           "grade": GRADES[eng.grade_idx],
                           "grade_idx": eng.grade_idx,
                           "state": eng.learn_state, "role": eng.role_key},
               "sim": {"day": eng.sim_day, "lessons": eng.auto_lesson_count,
                       "attention": round(eng.student.attention, 4),
                       "fatigue": round(eng.student.fatigue, 4),
                       "retention": round(eng.student.retention, 4),
                       "dims": {k: round(eng.student.dims[k], 4)
                                for k in DIM_KEYS}}}
        try:
            cfg["local"] = {"base": self.local.base_var.get(),
                            "model": self.local.model_var.get()}
        except Exception:
            pass
        try:
            cfg["remote"] = {"url": self.remote.url_var.get(),
                             "key": self.remote.key_var.get(),
                             "model": self.remote.m_var.get()}
        except Exception:
            pass
        try:
            cfg["camera"] = {"source": self.camera.src_var.get(),
                             "cloud": self.camera.cloud_var.get(),
                             "auto": True,
                             "interval": self.camera.rt_iv.get()}
        except Exception:
            pass
        cfg_save(cfg, CFG_PATH)

    def cfg_local_base(self):
        try:
            return self.local.base_var.get().strip() or LOCAL_DEFAULT
        except Exception:
            return LOCAL_DEFAULT

    # ------------------------------------------------ 线程与队列 ----
    def go_thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def push_ui(self, fn):
        try:
            self.ui_q.put(fn)
        except Exception:
            pass

    def _drain_ui(self):
        for _ in range(64):
            try:
                fn = self.ui_q.get_nowait()
            except Exception:
                return
            try:
                fn()
            except Exception:
                pass

    def think(self, kind, msg, dur=None):
        self.engine.emit(kind, msg, dur)
        self.feed_pending()

    def think_text(self, kind, msg):
        """思考区直接输出(不入引擎历史, 用于压缩模拟等批量日志)。"""
        try:
            self.thinkzone.feed(kind, msg)
        except Exception:
            pass

    def feed_pending(self):
        h = self.engine.history
        try:
            while self._feed_idx < len(h):
                ev = h[self._feed_idx]
                self._feed_idx += 1
                self.thinkzone.feed(ev[0], ev[1], ev[2] if len(ev) > 2 else None)
        except Exception:
            pass

    def toast(self, title, body="", color=ACC, ttl=7):
        try:
            self.toaster.show(title, body, color, ttl)
        except Exception:
            pass

    def status_set(self, color, text):
        try:
            self.status.configure(text="● %s" % text, fg=color)
        except Exception:
            pass

    # ------------------------------------------------ 引擎联动 ----
    def engine_ui_refresh(self):
        self.feed_pending()
        try:
            self.progress.set_targets()
        except Exception:
            pass
        try:
            self.toolbar_refresh()
        except Exception:
            pass
        try:                                  # 修炼面板(窗口已创建且可见时刷新)
            if self.dlg_level.state() != "withdrawn":
                self.level.refresh()
        except Exception:
            pass

    def do_action(self, aid):
        if self.engine.real_day >= HORIZON_DAYS - 1:
            self.toast("🏁 K12 全部完成", "已学满4380天; 可切换榜样模型/年级继续", VIOLET)
            return
        eng = self.engine
        subj, topic, _ = eng.current_topic()
        eng.perform_action(aid, "④面板打卡")
        try:
            self.vault.record_day(eng, "action", {
                "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "动作": ACT_BY_ID[aid][1], "学科": subj, "知识点": topic,
                "成长分": round(eng.student.score5(), 4),
                "学习日序号": eng.sim_day})
            # 学习日切换 → 生成/更新当日档案(Word+Markdown+JSON 三格式)
            absd = abs_day_of(eng)
            if absd != self._last_arch_abs:
                self._last_arch_abs = absd
                self.vault.archive_day(eng)
            if eng.sim_day % 100 == 0:
                self.vault.save_csv(eng)
            self.vault.save_learning_trajectory(eng)
        except Exception:
            pass
        self.engine_ui_refresh()

    def practice_art(self, key):
        """修炼一式九字秘法: 推进1个学习日, 并把结果记入该式的独立修为。"""
        art = ART_BY_KEY.get(key)
        if art is None:
            return
        eng = self.engine
        if eng.real_day >= HORIZON_DAYS - 1:
            self.toast("🏁 K12 全部完成", "已学满4380天; 可切换榜样模型/年级继续", VIOLET)
            return
        got, _ev = eng.practice_art(key, source="🀄修炼面板")
        if not got:
            return
        subj, topic, _ = eng.current_topic()
        try:
            self.vault.record_day(eng, "action", {
                "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "秘法·%s" % art["ch"], "学科": subj, "知识点": topic,
                "成长分": round(eng.student.score5(), 4),
                "学习日序号": eng.sim_day})
            self.vault.save_learning_trajectory(eng)
            self.vault.save_level_rating(eng)
        except Exception:
            pass
        sk = eng.skills.get(art_skill_id(key))
        m = sk.mastery if sk else 0.0
        self.toast("🀄 秘法「%s·%s」修炼" % (art["ch"], art["name"]),
                   "%s\n当前修为 %.0f%% · 段位 %s\n%s"
                   % (art["tip"], m * 100, tier_of(m), art["key_point"]), ACC, 6)
        self.engine_ui_refresh()

    # -------------------------------------------- 教材投喂 · 自动学习 -------
    def toggle_material(self):
        if getattr(self, "material_days_left", 0) > 0:
            self.stop_material()
        else:
            self.ingest_material()

    def ingest_material(self):
        """选择课本/练习(文件夹或单个文件) → 扫描切分 → 装载并开始自动学习。"""
        from tkinter import filedialog
        path = filedialog.askdirectory(
            title="选择课本/练习所在文件夹(若只想投一个文件, 点取消后再选)")
        if not path:
            path = filedialog.askopenfilename(
                title="选择单个课本/练习文件",
                filetypes=[("教材/练习", "*.pdf *.docx *.txt *.md *.png *.jpg *.jpeg"),
                           ("全部文件", "*.*")])
        if not path:
            return
        self.think("SYS", "📚 教材投喂: 正在扫描并切分 %s …" % path)
        self.toast("📚 正在解析教材", "%s\nPDF 需 pypdf; 图片/扫描页需视觉模型" % path,
                   ACC, 6)

        def work():
            ing = MaterialIngestor()
            bk = ing.ingest([path],
                            title=os.path.basename(str(path).rstrip("\\/")) or "教材")
            self.push_ui(lambda: self._material_ready(bk, ing))

        self.go_thread(work)

    def _material_ready(self, book, ing):
        st = book.stats()
        self.engine.load_material(book)
        try:
            self.vault.ensure()
            book.save(os.path.join(CAM_DIR, "数据集", "material_map.json"))
            self.vault.save_level_rating(self.engine)
        except Exception:
            pass
        for n in ing.notes[:4]:
            self.think("TIP", "⚠ %s" % n)
        self.think("GOAL", "📚 知识地图: 章%d 节%d 知识点%d 练习%d题 — 开始按真实课本自动学习"
                   % (st["chapters"], st["sections"], st["points"], st["questions"]))
        self.toast("📚 教材已装载",
                   "章%d 节%d 知识点%d 练习%d题\n接下来按课本顺序自动学习(点按钮可停)"
                   % (st["chapters"], st["sections"], st["points"], st["questions"]),
                   ACC, 8)
        self.material_days_left = 30
        self._material_tick()

    def _material_tick(self):
        try:
            if self._closing or getattr(self, "material_days_left", 0) <= 0:
                self.btn_mat.configure(text="📚 教材投喂")
                return
            self.material_days_left -= 1
            self.btn_mat.configure(text="⏸ 停止(%d天)" % self.material_days_left)
            self.engine.study_material_day()
        except Exception as e:
            self.think("TIP", "⚠ 自动学习中断: %s" % e)
            self.material_days_left = 0
        self.engine_ui_refresh()
        if getattr(self, "material_days_left", 0) > 0:
            self.root.after(1400, self._material_tick)

    def stop_material(self):
        self.material_days_left = 0
        self.btn_mat.configure(text="📚 教材投喂")
        self.think("SYS", "⏸ 教材自动学习已暂停(再点「📚 教材投喂」可继续投喂其它材料)")

    def archive_all_btn(self, auto=False):
        """一键把 6-18岁 4380 天逐日生成档案(Word+Markdown+JSON+训练语料)。"""
        if self._archiving:
            self.toast("📚 档案生成中", "正在后台生成 4380 天档案, 请稍候…", WARN, 5)
            return
        if not self.engine.traj_rows:
            self.toast("📚 暂无轨迹数据", "请先打卡/MCTS/压缩模拟几天, 再生成档案", WARN, 6)
            return
        self._archiving = True

        def progress(ok, total, tag):
            if tag:
                self.push_ui(lambda: self.status_set(WARN, "📚 4380天档案生成开始…"))
            else:
                self.push_ui(lambda: self.think_text(
                    "SYS", "📚 档案生成进度: %d/%d 天" % (ok, total)))

        def work():
            try:
                ok, total = self.vault.build_all_docs(self.engine, progress)
                corp_p, n = self.vault.build_corpus(self.engine)
                self.vault.save_learning_trajectory(self.engine)
                self.push_ui(lambda: self.toast(
                    "📚 4380天档案生成完成",
                    "逐日档案 %d/%d 天(Word+Markdown+JSON) + 训练语料 %d 条\n%s"
                    % (ok, total, n, self.vault.root), VIOLET, 12))
                self.push_ui(lambda: self.think_text(
                    "SYS", "📚 数据集已就绪: %d天档案(三格式) + 训练语料 %d条 → 可用于大模型训练, "
                           "程序下次启动将回读并经验回放进化" % (ok, n)))
            except Exception as e:
                self.push_ui(lambda: self.toast("📚 档案生成失败", str(e)[:200], BAD, 8))
            finally:
                self._archiving = False
        self.go_thread(work)

    def maybe_apply_plan(self):
        eng = self.engine
        if eng.last_plan:
            aid = eng.last_plan[0]
            eng.last_plan = None
            eng.perform_action(aid, "MCTS最优路径")
            self.engine_ui_refresh()

    # ------------------------------------------------ 周期任务 ----
    def _tick(self):
        if self._closing:
            return
        self._drain_ui()
        try:
            self.camera.tick()
        except Exception:
            pass
        try:
            self.progress.refresh()
        except Exception:
            pass
        try:
            self.toolbar_refresh()
        except Exception:
            pass
        # 曲线按需重绘(引擎推进时才重画, 避免每帧重建)
        key = (len(self.engine.perf_history), int(self.engine.real_day))
        if key != self._curve_key:
            self._curve_key = key
            try:
                self.progress._draw_curve()
            except Exception:
                pass
        # 自动领航
        if self.progress.pilot_var.get() and not self.progress.sim_running \
                and time.time() >= self._pilot_next:
            self._pilot_next = time.time() + 1.5
            self.pilot_step()
        self.root.after(80, self._tick)

    def pilot_step(self):
        eng = self.engine
        if eng.real_day >= HORIZON_DAYS - 1:
            self.progress.pilot_var.set(False)
            self.toast("🏁 自动领航结束", "4380天K12学习历程全部完成, 空白学生体已长成", VIOLET)
            return
        stage, _ = eng.stage()
        if eng.auto_lesson_count % 7 == 0:
            eng.plan_mcts()
            aid = eng.last_plan[0] if eng.last_plan else "jiangjie"
            eng.last_plan = None
        else:
            aid = MCTSPlanner.greedy_decide(eng.student, eng.difficulty_of_topic(),
                                            stage, eng.real_day,
                                            eng.action_weights)
        eng.perform_action(aid, "自动领航", note=False)
        try:
            if eng.sim_day % 10 == 0:
                self.vault.record_day(eng, "action", {
                    "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "动作": ACT_BY_ID[aid][1], "来源": "自动领航",
                    "成长分": round(eng.student.score5(), 4)})
            absd = abs_day_of(eng)
            if absd != self._last_arch_abs:
                self._last_arch_abs = absd
                self.vault.archive_day(eng)
            if eng.sim_day % 200 == 0:
                self.vault.save_csv(eng)
        except Exception:
            pass
        self.engine_ui_refresh()
        self.toast("✈ 自动领航 第%d天" % eng.sim_day,
                   "执行「%s」 · 成长分 %.2f/5 · %s"
                   % (ACT_BY_ID[aid][1], eng.student.score5(),
                      eng.topic_hint_text()), ACC, 3)

    # ------------------------------------------------ 启动/关闭 ----
    def _welcome(self):
        eng = self.engine
        eng.emit("SYS", "🎓 %s v%s 启动 | 空白学生体: %s · %s · 榜样终点:%s"
                % (APP_NAME, APP_VER, eng.student_name,
                   GRADES[eng.grade_idx], eng.role()["label"]))
        eng.emit("STATUS", "📊 起点学情: %s(%s) | 剩余K12学习日 %d | 成长分 %.2f/5"
                % (age_str(eng.real_day), eng.grade_label(), eng.remain_days,
                   eng.student.score5()))
        eng.emit("GOAL", "🎯 终点参照: %s | %s" % (eng.role()["label"],
                                                 eng.milestone_note(eng.real_day)))
        # ---- 回读数据仓库 → 经验回放进化 ----
        try:
            stats = self.vault.scan()
            if stats.get("days"):
                boost = min(0.12, 0.01 * math.log(1 + stats["days"]))
                eng.student.retention = clamp(eng.student.retention + boost, 0.5, 1.0)
                eng.emit("SYS", "📚 数据仓库回读: 已读取 %d 天历史档案(%d份Word/%d段视频/"
                         "%d份分析), 经验回放启动 → 记忆保持率 +%.1f%%"
                         % (stats["days"], stats.get("docs", 0),
                            stats.get("videos", 0), stats.get("analyses", 0),
                            boost * 100))
                eng.emit("GOAL", "🧬 进化机制: 档案越多 → ai学生越强; 目标: 0-100岁ai数据学生"
                         " (当前K12段=绝对日%d~6569)" % AGE0_DAYS)
            rows = self.vault.load_trajectory()
            n = eng.fit_from_rows(rows)
            loaded = self.vault.load_learning_trajectory(eng)
            if loaded and (loaded.get("episodes") or loaded.get("skills")
                           or loaded.get("errors")):
                eng.emit("SYS", "🧭 学习轨迹回读: %d技能 / %d错误 / %d学习事件 已恢复, "
                                "经验回放继续"
                         % (loaded.get("skills", 0), loaded.get("errors", 0),
                            loaded.get("episodes", 0)))
            if n:
                _ord = {a[0]: i for i, a in enumerate(ACTIONS)}
                eng.emit("SYS", "🧬 数据驱动层: 已回读%d天轨迹并拟合教学动作权重 → %s"
                         % (n, ", ".join("%s×%.2f" % (ACT_BY_ID[a][1], w)
                                        for a, w in sorted(
                                            eng.action_weights.items(),
                                            key=lambda kv: _ord[kv[0]]))))
        except Exception:
            pass
        self.feed_pending()
        self.toast("🎓 %s 已就绪" % APP_NAME,
                   "①本地模型自动探测(默认 deepseek-r1:7b) | ②外部API加强评分 | "
                   "④打卡/MCTS/压缩模拟 | 摄像头: 一键打开·录制·双模型实时分析 | "
                   "数据仓库: %s" % CAM_DIR, ACC, 12)

    def _startup_camera(self):
        try:
            self.camera.start_camera()
        except Exception:
            pass

    def close(self):
        if self._closing:
            return
        self._closing = True
        try:
            self.progress.sim_stop.set()
        except Exception:
            pass
        try:
            self.camera.close()
        except Exception:
            pass
        try:
            self.vault.save_csv(self.engine)
            self.vault.save_learning_trajectory(self.engine)
        except Exception:
            pass
        self.save_cfg()
        try:
            self.root.destroy()
        except Exception:
            pass


# ============================================================ 自检 ===========

def run_selftest():
    """逻辑自检(无界面): 成长曲线/MCTS/学生生长/时间压缩/配置等。"""
    log = []
    fails = 0
    total_checks = [0]

    def check(name, ok, detail=""):
        nonlocal fails
        total_checks[0] += 1
        if not ok:
            fails += 1
        log.append("[%s] %s %s" % ("PASS" if ok else "FAIL", name, detail))
        print("[%s] %s %s" % ("PASS" if ok else "FAIL", name, detail))

    # 1) S型曲线单调 + 反函数往返
    ok_curve = True
    for i in range(0, 101):
        d = i / 100.0 * HORIZON_DAYS
        v = GrowthCurve.ideal(d)
        if not (0 <= v <= 5):
            ok_curve = False
        d2 = GrowthCurve.inverse(v)
        if abs(d2 - d) > 3.0:
            ok_curve = False
    ok_curve = ok_curve and GrowthCurve.ideal(0) < GrowthCurve.ideal(2000) < \
        GrowthCurve.ideal(4379)
    check("成长曲线: 单调有界且反函数往返", ok_curve)

    # 2) 空白学生体: 5000次随机教学行为(含休息), 边界与单调性
    st = StudentState()
    before = st.aggregate()
    ok_bounds, up = True, 0
    for i in range(5000):
        aid = ACTIONS[i % 5][0] if i % 7 else "xiuxi"
        d = 0.3 + (i % 100) / 100.0 * 0.6
        st.apply(aid, d, "规则内化期")
        if not all(0 <= st.dims[k] <= 1.0 for k in DIM_KEYS) or \
                not (0 <= st.fatigue <= 1.0) or not (0 <= st.attention <= 1.0):
            ok_bounds = False
    check("空白学生体: 状态有界", ok_bounds,
          "期末 aggregate=%.4f (起始%.4f)" % (st.aggregate(), before))

    # 3) MCTS 决策 + 自适应迭代
    t0 = now_ms()
    eng_t = AIStudentEngine()
    best, stats, ms = MCTSPlanner(iterations=46, depth=4).decide(
        eng_t.student, eng_t.real_day, eng_t.difficulty_of_topic(), eng_t.stage()[0])
    ok_mcts = best in ACT_BY_ID and len(stats) == len(ACTIONS) and ms < 3000
    check("MCTS决策: 返回合法动作且快速", ok_mcts,
          "best=%s %.0fms" % (best, ms))
    best2, _s2, _ms2 = eng_t.mcts.decide(
        eng_t.student, eng_t.real_day, eng_t.difficulty_of_topic(),
        eng_t.stage()[0], weights=eng_t.action_weights)
    check("MCTS自适应: 迭代数随时间预算收敛", 24 <= eng_t.mcts.last_iters <= 220,
          "last_iters=%d (预算%dms)" % (eng_t.mcts.last_iters,
                                       eng_t.mcts.time_budget_ms))

    # 4) 时间压缩: 从小一(6岁)完整模拟4380天
    eng = AIStudentEngine()
    eng.grade_idx = 0
    t0 = now_ms()
    done = eng.simulate_days(4380, chunk=200)
    dur = now_ms() - t0
    final = eng.student.score5()
    ideal_f = GrowthCurve.ideal(eng.real_day)
    ok_sim = done == 4380 and 0.5 < final <= 5.0 and len(eng.perf_history) > 500
    check("时间压缩: 4380天模拟完整性与成长收敛", ok_sim,
          "done=%d 用时%.0fms 成长分=%.3f/5 同龄理想=%.3f" % (done, dur, final, ideal_f))
    if not ok_sim:
        log.append("模拟轨迹: " + str(list(eng.perf_history)[::400][:14]))
    # 各认知阶段均被触发
    stages = set()
    for d in range(0, 4380, 40):
        stages.add(stage_of_day(d)[0])
    check("认知阶段演进: 四阶段齐备", len(stages) == 4, str(sorted(stages)))
    # 双时间轴
    equiv, gap, sc, iv = eng.dual_timeline()
    check("双时间轴: 等效年龄在有效区间", 0 <= equiv <= HORIZON_DAYS - 1,
          "gap=%d天 score=%.2f" % (gap, sc))
    # 数据驱动层: 从4380天轨迹拟合动作权重
    n_fit = eng.fit_from_rows(eng.traj_rows)
    w_ok = n_fit >= 1000 and all(0.75 <= w <= 1.25
                                 for w in eng.action_weights.values())
    check("数据驱动层: 轨迹回读拟合动作权重", w_ok and eng.data_driven,
          "拟合%d天, 权重=%s" % (n_fit, ", ".join(
              "%.2f" % w for w in eng.action_weights.values())))

    # 4.5) 学习轨迹系统(v3): 4380天压缩模拟应产生大量学习事件与技能状态
    ok_traj = (len(eng.episodes) >= 1000 and len(eng.skills) >= 1
               and len(eng.memory_records) >= 1000)
    check("学习轨迹: 4380天压缩模拟产生学习事件", ok_traj,
          "episodes=%d skills=%d errors=%d memory=%d"
          % (len(eng.episodes), len(eng.skills), len(eng.errors),
             len(eng.memory_records)))

    # 4.6) SkillState / ErrorRecord / LearningEpisode 闭环与持久化往返
    eng_v = AIStudentEngine()
    eng_v.grade_idx = 6
    eng_v.sim_day = 120
    subj, topic, _ = eng_v.current_topic()
    sk0 = eng_v.get_or_create_skill(subj, topic)
    before0 = sk0.mastery
    ep0 = eng_v._assess_and_record("liti", quiet=True)
    after_skill = eng_v.get_or_create_skill(subj, topic)
    ok_ep = (ep0 is not None and ep0.skill == topic and ep0.episode_id
             and abs(ep0.before_mastery - before0) < 1e-6
             and ep0.after_mastery is not None)
    ok_skill = after_skill.attempts >= 1 and 0.0 <= after_skill.mastery <= 1.0
    check("学习轨迹: LearningEpisode 闭环与 SkillState 更新", ok_ep and ok_skill,
          "事件%d条 掌握%.3f→%.3f" % (len(eng_v.episodes), before0,
                                       after_skill.mastery))
    eng_v._record_error(after_skill, "formula", "公式错误", "公式记忆有误", "重新推导")
    rec = ErrorRecord("x::y", "calc", "计算错误", "计算粗心", "逐行验算")
    rec.hit(3); rec.hit(5); rec.hit(5)
    check("学习轨迹: ErrorRecord 记录与复发统计",
          rec.count == 3 and rec.recurrence_count >= 1,
          "count=%d recurrence=%d" % (rec.count, rec.recurrence_count))
    import tempfile as _tf4
    import shutil as _shutil
    vroot2 = os.path.join(_tf4.gettempdir(), "ai_student_traj_test")
    _shutil.rmtree(vroot2, ignore_errors=True)
    v3 = DataVault()
    v3.root = vroot2
    v3.ensure()
    eng_v._episode_flushed = 0
    eng_v._memory_flushed = 0
    v3.save_learning_trajectory(eng_v)
    files_ok = (os.path.exists(v3.episodes_path()) and
                os.path.exists(v3.skills_path()) and
                os.path.exists(v3.errors_path()) and
                os.path.exists(v3.memory_path()))
    eng_v2 = AIStudentEngine()
    loaded = v3.load_learning_trajectory(eng_v2)
    load_ok = (loaded and loaded.get("episodes", 0) >= 1
               and loaded.get("skills", 0) >= 1)
    check("学习轨迹: 持久化与回读(episodes/skills/errors/memory)",
          files_ok and load_ok, str(loaded))
    _shutil.rmtree(vroot2, ignore_errors=True)

    # 5) 知识点游标多样性
    eng3 = AIStudentEngine()
    subs = set()
    for dd in range(0, 1600, 20):
        eng3.sim_day = dd
        subs.add(eng3.current_subject())
    check("知识点游标: 学科轮换覆盖多科", len(subs) >= 3, str(sorted(subs)))

    # 6) 提示词
    p = eng_t.build_system_prompt()
    check("导师提示词构建", eng_t.student_name in p and "AI学生" in p,
          "%d字" % len(p))

    # 7) 配置往返
    import tempfile
    tpath = os.path.join(tempfile.gettempdir(), "ai_student_cfg_test.json")
    cfg_save({"a": 1, "学生": "小原"}, tpath)
    back = cfg_load(tpath)
    check("配置存取往返", back.get("a") == 1 and back.get("学生") == "小原", tpath)
    try:
        os.remove(tpath)
    except Exception:
        pass

    # 8) 按日档案: Word+Markdown+JSON 自动生成 & 回读
    import tempfile as _tf
    import shutil
    vroot = os.path.join(_tf.gettempdir(), "ai_student_vault_test")
    shutil.rmtree(vroot, ignore_errors=True)
    vault = DataVault()
    vault.root = vroot
    vault.ensure()
    vault.write_manifest()
    eng.record_test_flag = None
    vault.record_day(eng, "action", {"时间": "2026-01-01 00:00:00",
                                     "动作": "反思总结", "学科": "物理",
                                     "知识点": "万有引力"})
    d = vault.archive_day(eng)
    ok_docs = False
    if d:
        ok_docs = (os.path.exists(os.path.join(d, os.path.basename(
            vault.day_json(eng)).replace(".json", "_学情档案.md"))) and
            os.path.exists(os.path.join(d, os.path.basename(
                vault.day_json(eng)).replace(".json", "_学情档案.docx"))))
    corp_p, n = vault.build_corpus(eng)
    stats = vault.scan()
    check("按日档案: 三格式生成 + 语料 + 回读扫描",
          ok_docs and n > 100 and stats.get("days", 0) >= 1 and
          stats.get("docs", 0) >= 1,
          "语料%d条, 档案%d天, %s" % (n, stats.get("days", 0), vroot))
    shutil.rmtree(vroot, ignore_errors=True)

    # 8) 摄像头可用性(仅提示)
    if HAVE_CV2:
        cap = None
        try:
            cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            ok_cam = cap.isOpened()
        except Exception:
            ok_cam = False
        if cap is not None:
            cap.release()
        print("[INFO] 本机摄像头可用: %s (自检不依赖摄像头)" % ok_cam)
        log.append("[INFO] 本机摄像头可用: %s" % ok_cam)
    else:
        print("[INFO] OpenCV 未安装, 跳过摄像头探测")
        log.append("[INFO] OpenCV 未安装, 跳过摄像头探测")

    # 9) 中文路径 + 上传视频链路: 合成视频(中文名/中文目录) → 完整分析 → 档案
    if HAVE_CV2:
        import tempfile as _tf3
        probe_dir = os.path.join(_tf3.gettempdir(), "ai学生_中文目录_自检")
        old_cam = globals().get("CAM_DIR")
        try:
            shutil.rmtree(probe_dir, ignore_errors=True)
            os.makedirs(probe_dir, exist_ok=True)
            import numpy as _np
            src_video = os.path.join(probe_dir, "自检视频_中文名.mp4")
            writer = None
            for codec, ext in (("mp4v", ".mp4"), ("MJPG", ".avi")):
                try:
                    cand = os.path.join(probe_dir, "自检视频_中文名" + ext)
                    writer = cv2.VideoWriter(cand, cv2.VideoWriter_fourcc(*codec),
                                             12.0, (320, 240))
                    if writer.isOpened():
                        src_video = cand
                        break
                    writer.release()
                    writer = None
                except Exception:
                    writer = None
            ok_syn = False
            if writer is not None:
                for i in range(48):
                    fr = _np.full((240, 320, 3), 40, dtype=_np.uint8)
                    cv2.circle(fr, (40 + (i * 5) % 260, 120), 26, (0, 200, 255), -1)
                    writer.write(fr)
                writer.release()
                ok_syn = True
            globals()["CAM_DIR"] = os.path.join(probe_dir, "data vault")
            res_v = run_video_analysis(
                src_video,
                cfg={"local_base": "http://127.0.0.1:9",   # 未监听端口 → 立即失败
                     "local_model": LOCAL_MODEL_DEFAULT,
                     "remote_url": "", "remote_key": "", "remote_model": ""},
                do_remote=False) if ok_syn else {"ok": False}
            folder_v = res_v.get("folder") or ""
            names = os.listdir(folder_v) if os.path.isdir(folder_v) else []
            docx_ok = False
            for fn in names:
                if fn.endswith(".docx"):
                    try:
                        with zipfile.ZipFile(os.path.join(folder_v, fn)) as z:
                            docx_ok = "word/document.xml" in z.namelist()
                    except Exception:
                        docx_ok = False
            frames_ok = any(fn.startswith("frame_") for fn in names)
            md_ok = any(fn.endswith(".md") for fn in names)
            js_ok = any(fn.endswith(".json") for fn in names)
            check("上传视频链路: 中文路径→英文临时→采样6帧→档案(Word/MD/JSON)",
                  bool(ok_syn and res_v.get("ok") and docx_ok and frames_ok
                       and md_ok and js_ok),
                  "档案=%s · Word=%s 采样帧=%s MD=%s JSON=%s"
                  % (os.path.basename(folder_v), docx_ok, frames_ok, md_ok, js_ok))
        except Exception as e:
            check("上传视频链路: 中文路径→英文临时→采样6帧→档案(Word/MD/JSON)",
                  False, "异常: %s" % e)
        finally:
            if old_cam:
                globals()["CAM_DIR"] = old_cam
            shutil.rmtree(probe_dir, ignore_errors=True)
    else:
        print("[INFO] OpenCV 未安装, 跳过上传视频链路自检")
        log.append("[INFO] OpenCV 未安装, 跳过上传视频链路自检")

    # 16) 境界体系: 四境首尾相接, 连续覆盖 6-18 岁
    ok_realm = True
    for i in range(len(REALMS) - 1):
        if REALMS[i]["day"][1] != REALMS[i + 1]["day"][0]:
            ok_realm = False
    ok_realm = (ok_realm and REALMS[0]["day"][0] < 0
                and REALMS[-1]["day"][1] == 12 * 365
                and [r["age"][0] for r in REALMS] == [0, 6, 12, 15])
    seq = [realm_of_day(d)["name"] for d in (0, 2189, 2190, 3284, 3285, 4379, 99999)]
    ok_realm = ok_realm and seq == ["立榜境", "立榜境", "分科境", "分科境",
                                    "精进境", "精进境", "精进境"]
    check("境界体系: 四境连续覆盖 6-18 岁", ok_realm,
          "→".join(seq[:6]) + " (越界钳位=%s)" % seq[-1])

    # 17) 统一评价标准: 修为提升 → 水平境界与榜位单调不降
    eng_r = AIStudentEngine()
    eng_r.grade_idx = 0
    prev_key, ok_rank, n_step = -1, True, 0
    for _ in range(44):
        r = eng_r.level_rating()
        key = r["rank_global"]
        if key < prev_key:
            ok_rank = False
        prev_key = key
        n_step += 1
        eng_r.simulate_days(100, chunk=100)
    r = eng_r.level_rating()
    check("统一评价: 修为提升→水平境界/榜位单调不降", ok_rank,
          "期末 修为%.2f → %s%s·%s 榜位%d/100(全局%d) 等效%s %s · 采样%d次"
          % (r["score5"], r["level_realm_emoji"], r["level_realm_name"],
             r["tier"], r["rank"], r["rank_global"], r["role_label"],
             r["equiv_age"], n_step))

    # 18) 九字秘法: 九式各有独立修为, 且与知识点技能分层
    eng_a = AIStudentEngine()
    eng_a.grade_idx = 0
    for a in NINE_ARTS:
        eng_a.practice_art(a["key"])
    arts = eng_a.arts_summary()
    kp_skills = [s for s in eng_a.skills if not s.startswith(ART_SKILL_PREFIX)]
    ok_art = (len(arts) == 9 and len(kp_skills) >= 1
              and all(x["mastery"] > 0 for x in arts)
              and all(eng_a.skills.get(art_skill_id(a["key"])) is not None
                      for a in NINE_ARTS))
    check("九字秘法: 九式独立修为且与知识点技能分层", ok_art,
          "九式均>0 · 平均修为%.0f%% · 知识点技能%d个"
          % (sum(x["mastery"] for x in arts) / 9 * 100, len(kp_skills)))

    # 19) 修炼档案落盘: 统一评价标准可导出且字段完整
    ok_dump, note_dump = False, ""
    try:
        import tempfile as _tf5
        dv = DataVault()
        dv.root = os.path.join(_tf5.gettempdir(), "ai_student_rating_test")
        p = dv.save_level_rating(eng_a)
        need = ("realm_name", "level_realm_name", "tier", "rank", "rank_global",
                "equiv_age", "trend", "arts", "arts_avg", "model", "next_realm",
                "milestone_done")
        data = {}
        if p and os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        ok_dump = (bool(p) and all(k in data for k in need)
                   and len(data.get("arts", [])) == 9)
        note_dump = "%s · 字段%d项 · 九式%d" % (os.path.basename(p or ""),
                                              len(data), len(data.get("arts", [])))
        shutil.rmtree(dv.root, ignore_errors=True)
    except Exception as e:
        note_dump = "异常: %s" % e
    check("修炼档案: 统一评价标准落盘(level_rating.json)", ok_dump, note_dump)

    # 20-22) 教材投喂 + 自动学习(内置样例, 不依赖外部文件)
    try:
        import tempfile as _tf6
        mdir = os.path.join(_tf6.gettempdir(), "ai_student_material_test")
        os.makedirs(mdir, exist_ok=True)
        txt_p = os.path.join(mdir, "样例教材.txt")
        with open(txt_p, "w", encoding="utf-8") as f:
            f.write("\n".join([
                "第一章 运动的描述",
                "1.1 质点 参考系",
                "在研究物体运动时，如果物体的大小和形状对所研究的问题没有影响，",
                "就可以把它看成一个有质量的点，这样的点叫作质点。",
                "第一章 运动的描述",                       # 页眉重复 → 必须过滤
                "练习与应用",
                "1. 以下各种说法中，哪些指时间间隔？哪些指时刻？",
                "2. 某市出租汽车的收费标准是 2.00 元/km，其中的千米说的是路程还是位移？",
                "实验：探究小车速度随时间变化的规律",
                "1. 了解打点计时器的构造，然后把它固定好。",  # 题号断裂 → 不算题
                "第二章 匀变速直线运动的研究",
                "1. 匀变速直线运动的速度与时间的关系",
                "速度公式描述了速度随时间的变化规律，是运动学的核心关系式之一。",
            ]))
        ing_m = MaterialIngestor()
        bk = ing_m.ingest([txt_p], title="样例教材")
        st_m = bk.stats()
        qs_m = bk.flat_questions()
        names_m = [c["title"] for c in bk.chapters]
        ok_mat = (st_m["points"] >= 2 and len(qs_m) >= 2
                  and names_m.count("第一章 运动的描述") == 1
                  and not any("打点计时器" in q[3] for q in qs_m))
        check("教材投喂: 切分章/节/知识点/习题(过滤页眉与断号)", ok_mat,
              "章%d 节%d 知识点%d 练习%d · 同名章=%d"
              % (st_m["chapters"], st_m["sections"], st_m["points"],
                 len(qs_m), names_m.count("第一章 运动的描述")))

        eng_m = AIStudentEngine()
        eng_m.grade_idx = 0
        eng_m.load_material(bk)
        for _ in range(4):
            eng_m.study_material_day(source="🧪自检")
        eps_m = [e for e in eng_m.episodes if "教材题" in (e.question or "")]
        n_art = sum(1 for a in NINE_ARTS if eng_m.art_mastery(a["key"]) > 0)
        check("教材自动学习: 真实题干进入学习事件并产生秘法修为",
              len(eng_m.episodes) >= 3 and bool(eps_m) and n_art >= 1,
              "学习事件%d条 · 含教材题%d条 · 已练秘法%d式"
              % (len(eng_m.episodes), len(eps_m), n_art))

        p_map = bk.save(os.path.join(mdir, "material_map.json"))
        ok_map = bool(p_map) and os.path.exists(p_map)
        if ok_map:
            with open(p_map, "r", encoding="utf-8") as f:
                d_map = json.load(f)
            ok_map = d_map.get("stats", {}).get("questions") == len(qs_m)
        check("教材知识地图: material_map.json 可落盘回读", ok_map,
              os.path.basename(p_map or ""))
        shutil.rmtree(mdir, ignore_errors=True)
    except Exception as e:
        check("教材投喂: 切分章/节/知识点/习题(过滤页眉与断号)", False, "异常: %s" % e)
        check("教材自动学习: 真实题干进入学习事件并产生秘法修为", False, "见上条异常")
        check("教材知识地图: material_map.json 可落盘回读", False, "见上条异常")

    print("-" * 66)
    print("SELFTEST RESULT: %s (%d/%d)" % (
        "ALL PASS" if fails == 0 else "%d FAILED" % fails,
        total_checks[0] - fails, total_checks[0]))
    env = os.environ.get("AI_STUDENT_TEST_LOG")
    if env:
        try:
            with open(env, "w", encoding="utf-8") as f:
                f.write("\n".join(log))
                f.write("\nRESULT: %s\n" % ("ALL PASS" if fails == 0 else "FAILED"))
        except Exception:
            pass
    return 1 if fails else 0


# ============================================================ 入口 ===========

def cli_test_video(path, do_remote=True):
    """命令行执行完整视频分析链路(无 GUI), 便于验证"上传视频→档案"。"""
    print("=" * 66)
    print("AI学生 · 视频分析链路命令行自检")
    print("视频: %s" % path)
    print("-" * 66)
    res = run_video_analysis(
        path, do_remote=do_remote,
        log=lambda kind, msg: print("  [%s] %s" % (kind, msg)),
        on_stage=lambda msg: print("  ... %s" % msg))
    if not res.get("ok"):
        print("-" * 66)
        print("结果: 失败 —— %s" % (res.get("error") or "未知错误"))
        return 1
    info = res.get("info") or {}
    print("-" * 66)
    print("视频信息: %s" % json.dumps(info, ensure_ascii=False))
    print("采样帧数: %s" % info.get("采样帧"))
    print("本地观察: %s" % (res.get("local") or "(未执行)"))
    print("外部评分: %s" % (res.get("remote") or "(未执行)"))
    print("综合评分: %s" % (res.get("score")
                          if res.get("score") is not None else "未取得"))
    print("档案路径: %s" % res.get("folder"))
    print("档案文件: %s" % ", ".join(os.path.basename(p)
                                     for p in res.get("files", [])))
    print("=" * 66)
    return 0


def cli_ingest(paths, subject="物理", study_days=0, out_dir="", use_vision=False):
    """命令行: 投喂教材(课本/练习) → 输出知识地图, 可选立刻自动学习若干天。"""
    print("=" * 66)
    print("教材投喂 · 知识地图构建")
    print("=" * 66)
    t0 = now_ms()
    ing = MaterialIngestor(subject=subject, use_vision=use_vision)
    book = ing.ingest(paths, title="命令行投喂")
    dur = now_ms() - t0
    st = book.stats()
    print("文件 %d 个 | 章 %d | 节 %d | 知识点 %d | 练习 %d 题 | 耗时 %.0f ms"
          % (st["files"], st["chapters"], st["sections"], st["points"],
             st["questions"], dur))
    print("文本量: 知识点 %d 字 | 题目 %d 字"
          % (st["point_chars"], st["question_chars"]))
    for n in ing.notes[:8]:
        print("  注意:", n)
    print("-" * 66)
    print("章节目录(示例):")
    for c in book.chapters[:6]:
        print("  %s" % c["title"])
        for s in c["sections"][:5]:
            print("     - %s (知识点%d · 练习%d)"
                  % (s["title"], len(s["points"]), len(s["questions"])))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        print("知识地图已保存:", book.save(os.path.join(out_dir, "material_map.json")))
    if study_days > 0:
        eng = AIStudentEngine()
        eng.grade_idx = 0                       # 从小学一年级(6岁)开始长
        eng.load_material(book)
        print("-" * 66)
        print("自动学习 %d 天(学生视角的思考过程):" % study_days)
        for i in range(study_days):
            ev = eng.study_material_day(source="🧪命令行")
            print("\n【第 %d 天】" % (i + 1))
            for e in ev:
                print("   [%s] %s" % (e[0], e[1]))
        r = eng.level_rating()
        print("-" * 66)
        print("阶段结果: 修为 %.2f/5 | %s%s·%s | 榜位 %d/100 | 等效 %s %s | 九字平均 %.0f%%"
              % (r["score5"], r["level_realm_emoji"], r["level_realm_name"],
                 r["tier"], r["rank"], r["role_label"], r["equiv_age"],
                 r["arts_avg"] * 100))
    print("=" * 66)
    return 0


def main(argv):
    if "--selftest" in argv:
        return run_selftest()
    for i, a in enumerate(list(argv)):          # 命令行视频自检(无窗口)
        if a == "--test-video" and i + 1 < len(argv):
            return cli_test_video(argv[i + 1], "--no-remote" not in argv)
        if a.startswith("--test-video="):
            return cli_test_video(a.split("=", 1)[1], "--no-remote" not in argv)
    for i, a in enumerate(list(argv)):          # 命令行: 教材投喂(+可选自动学习)
        if a == "--ingest":
            rest = argv[i + 1:]
            paths, study, out_dir = [], 0, ""
            k = 0
            while k < len(rest):
                b = rest[k]
                if b == "--study" and k + 1 < len(rest):
                    try:
                        study = int(rest[k + 1])
                    except Exception:
                        study = 0
                    k += 2
                    continue
                if b == "--out" and k + 1 < len(rest):
                    out_dir = rest[k + 1]
                    k += 2
                    continue
                if not b.startswith("--"):
                    paths.append(b)
                k += 1
            if not paths:
                print('用法: python ai学生_v4.py --ingest "课本.pdf或文件夹" '
                      '[--study 10] [--out 输出目录]')
                return 2
            return cli_ingest(paths, study_days=study, out_dir=out_dir)
    root = tk.Tk()
    root.title("%s v%s" % (APP_NAME, APP_VER))
    root.geometry("1600x980")
    root.minsize(1240, 820)
    root.configure(bg=BG)
    app = App(root)
    smoke = "--smoke" in argv
    if smoke:
        root.withdraw()
        root.after(1800, app.close)
        root.after(2600, lambda: root.quit())
    try:
        root.mainloop()
    except Exception as e:
        print("MAINLOOP ERR:", e)
        return 1
    if smoke:
        env = os.environ.get("AI_STUDENT_SMOKE_LOG")
        if env:
            try:
                with open(env, "w", encoding="utf-8") as f:
                    f.write("SMOKE OK\n")
            except Exception:
                pass
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

''',
    'ai_student_v5.py': r'''
"""AI Student v5 desktop entry point.

The mature v4 engine remains available as a compatibility kernel while new
features are migrated to the modular application layer one bounded context at
a time.
"""

import json
import sys

import ai_student_legacy as legacy
from ai_student_v5.diagnostics import health_json
from ai_student_v5.runtime import RuntimeFacade


APP_NAME = "AI学生 · 教育预测引擎"
APP_VERSION = "5.0.0"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--version" in argv:
        print("AI Student v{}".format(APP_VERSION))
        return 0
    if "--health" in argv:
        print(health_json())
        return 0

    runtime = RuntimeFacade()
    runtime.bootstrap()
    if "--runtime-status" in argv:
        print(json.dumps(runtime.summary(), ensure_ascii=False, indent=2))
        return 0

    legacy.APP_NAME = APP_NAME
    legacy.APP_VER = APP_VERSION
    return legacy.main(argv)


if __name__ == "__main__":
    sys.exit(main())

''',
    'ai_student_v5/__init__.py': r'''
"""AI Student v5 modular runtime."""

from .domain import LearningEvent, StudentProfile
from .runtime import RuntimeFacade

__all__ = ["LearningEvent", "StudentProfile", "RuntimeFacade"]
__version__ = "5.0.0"

''',
    'ai_student_v5/application.py': r'''
"""Application services that coordinate domain events and infrastructure."""

from .domain import LearningEvent, StudentProfile
from .ports import LearningEventStore


class LearningApplication:
    def __init__(self, store: LearningEventStore):
        self.store = store

    def start_session(self, profile: StudentProfile, subject=""):
        profile.validate()
        event = LearningEvent(
            kind="session_started",
            student_id=profile.student_id,
            skill="",
            action="",
            outcome="started",
            payload={
                "display_name": profile.display_name,
                "grade": profile.grade,
                "subject": subject or profile.subject,
                "goals": list(profile.goals),
            },
        )
        self.store.append(event)
        return event

    def record_learning(
        self,
        student_id,
        skill,
        action,
        outcome,
        before_mastery=None,
        after_mastery=None,
        **payload
    ):
        if not skill.strip():
            raise ValueError("skill must not be empty")
        if not action.strip():
            raise ValueError("action must not be empty")
        data = dict(payload)
        if before_mastery is not None:
            data["before_mastery"] = float(before_mastery)
        if after_mastery is not None:
            data["after_mastery"] = float(after_mastery)
        event = LearningEvent(
            kind="learning_recorded",
            student_id=student_id,
            skill=skill,
            action=action,
            outcome=outcome,
            payload=data,
        )
        self.store.append(event)
        return event

    def end_session(self, student_id, summary=""):
        event = LearningEvent(
            kind="session_finished",
            student_id=student_id,
            outcome="finished",
            payload={"summary": summary},
        )
        self.store.append(event)
        return event

''',
    'ai_student_v5/diagnostics.py': r'''
"""Dependency, storage and data-contract health checks."""

import importlib
import json
import os
import platform
import sys
from pathlib import Path


OPTIONAL_MODULES = ("numpy", "cv2", "PIL", "docx", "pypdf")


def dependency_status():
    result = {}
    for name in OPTIONAL_MODULES:
        try:
            module = importlib.import_module(name)
            result[name] = {
                "available": True,
                "version": getattr(module, "__version__", "unknown"),
            }
        except Exception as exc:
            result[name] = {
                "available": False,
                "error": "{}: {}".format(type(exc).__name__, exc),
            }
    return result


def default_runtime_dir():
    override = os.environ.get("AI_STUDENT_HOME")
    if override:
        return Path(override)
    return Path.home() / ".ai_student_v5"


def health_report(version="5.0.0"):
    runtime_dir = default_runtime_dir()
    return {
        "product": "AI Student",
        "version": version,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "runtime_dir": str(runtime_dir),
        "runtime_dir_writable": os.access(str(runtime_dir.parent), os.W_OK),
        "dependencies": dependency_status(),
        "architecture": {
            "domain": "versioned dataclasses",
            "storage": "local-first JSONL event store",
            "providers": "OpenAI-compatible adapter + provider catalog",
            "legacy_runtime": "AI Student v4 compatibility kernel",
        },
    }


def health_json(version="5.0.0"):
    return json.dumps(health_report(version), ensure_ascii=False, indent=2)

''',
    'ai_student_v5/domain.py': r'''
"""Stable domain contracts for the AI Student runtime."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict
from uuid import uuid4


def utc_now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class StudentProfile:
    student_id: str
    display_name: str
    grade: str = ""
    subject: str = ""
    goals: tuple = ()

    def validate(self):
        if not self.student_id.strip():
            raise ValueError("student_id must not be empty")
        if not self.display_name.strip():
            raise ValueError("display_name must not be empty")


@dataclass(frozen=True)
class LearningEvent:
    kind: str
    student_id: str
    skill: str = ""
    action: str = ""
    outcome: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    occurred_at: str = field(default_factory=utc_now_iso)
    event_id: str = field(default_factory=lambda: uuid4().hex)
    schema_version: int = 1

    def validate(self):
        if not self.kind.strip():
            raise ValueError("event kind must not be empty")
        if not self.student_id.strip():
            raise ValueError("event student_id must not be empty")

    def to_dict(self):
        self.validate()
        return asdict(self)

''',
    'ai_student_v5/ports.py': r'''
"""Ports decouple application logic from storage, tutors and retrieval."""

from typing import Iterable, List, Protocol

from .domain import LearningEvent


class LearningEventStore(Protocol):
    def append(self, event: LearningEvent) -> None:
        ...

    def load(self) -> Iterable[LearningEvent]:
        ...


class TutorProvider(Protocol):
    @property
    def name(self) -> str:
        ...

    def complete(self, messages: List[dict], temperature: float = 0.2) -> str:
        ...


class KnowledgeSource(Protocol):
    def search(self, query: str, limit: int = 8) -> List[dict]:
        ...

''',
    'ai_student_v5/providers.py': r'''
"""Provider catalog and a safe stdlib-only OpenAI-compatible adapter."""

import json
import urllib.request
from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    model: str
    api_key: str = ""
    timeout: int = 300

    def redacted(self):
        return {
            "name": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "api_key": "***" if self.api_key else "",
            "timeout": self.timeout,
        }


class OpenAICompatibleProvider:
    def __init__(self, config):
        self.config = config

    @property
    def name(self):
        return self.config.name

    def complete(self, messages, temperature=0.2):
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = "Bearer " + self.config.api_key
        request = urllib.request.Request(
            self.config.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        choices = data.get("choices") or []
        if not choices:
            return ""
        return ((choices[0].get("message") or {}).get("content") or "").strip()


PROVIDER_CATALOG = {
    "ollama": {"base_url": "http://127.0.0.1:11434/v1", "model": "deepseek-r1:7b"},
    "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-chat"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4.1-mini"},
    "kimi": {"base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k"},
    "qwen": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
}

''',
    'ai_student_v5/runtime.py': r'''
"""Runtime facade used by the v5 desktop entry point."""

from .application import LearningApplication
from .diagnostics import default_runtime_dir, health_report
from .domain import LearningEvent, StudentProfile
from .storage import JsonlLearningEventStore


class RuntimeFacade:
    def __init__(self, runtime_dir=None):
        self.runtime_dir = runtime_dir or default_runtime_dir()
        self.event_store = JsonlLearningEventStore(self.runtime_dir / "learning_events.jsonl")
        self.application = LearningApplication(self.event_store)

    def bootstrap(self):
        event = LearningEvent(
            kind="runtime_started",
            student_id="system",
            outcome="ready",
            payload={
                "health": health_report(),
                "compatibility_engine": "ai_student_legacy",
            },
        )
        self.event_store.append(event)
        return event

    def summary(self):
        return self.event_store.summarize()

''',
    'ai_student_v5/storage.py': r'''
"""Local-first event storage with a versioned JSONL format."""

import json
import os
import threading
from pathlib import Path
from typing import Iterable, List

from .domain import LearningEvent


class JsonlLearningEventStore:
    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, event: LearningEvent) -> None:
        event.validate()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def load(self) -> Iterable[LearningEvent]:
        if not self.path.exists():
            return []
        events = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                    event = LearningEvent(**raw)
                    event.validate()
                    events.append(event)
                except Exception as exc:
                    raise ValueError(
                        "invalid event at {}:{}: {}".format(self.path, line_number, exc)
                    )
        return events

    def summarize(self) -> dict:
        events = list(self.load())
        by_kind = {}
        students = set()
        for event in events:
            by_kind[event.kind] = by_kind.get(event.kind, 0) + 1
            students.add(event.student_id)
        return {
            "path": str(self.path),
            "events": len(events),
            "students": len(students),
            "by_kind": by_kind,
        }

''',
    'ai学生V8.py': r'''
"""Typlore V8 entry point.

Usage:
    python ai学生V8.py                      启动 V8 驾驶舱
    python ai学生V8.py --data status        V7.1 数据/实验命令行
    python ai学生V8.py --selftest           兼容内核自检
    python ai学生V8.py --smoke              GUI 冒烟测试
"""

from __future__ import annotations

import sys
import tkinter as tk

from ai_student.cli import main as data_main
from ai_student.ui.v7_dashboard import V7Dashboard


APP_NAME = "Typlore · AI学生"
APP_VERSION = "8.0.0-v7.1"


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--data"]:
        return data_main(arguments[1:])
    if "--version" in arguments:
        print("Typlore V" + APP_VERSION)
        return 0
    if "--selftest" in arguments:
        import ai_student_legacy as legacy

        return legacy.main(["--selftest"])

    smoke = "--smoke" in arguments
    root = tk.Tk()
    app = V7Dashboard(root)
    if smoke:
        root.withdraw()
        root.after(1600, app.close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

''',
    'ai学生v7.py': r'''
"""Typlore V7 entry point.

Usage:
    python ai学生v7.py                      启动 V7 驾驶舱
    python ai学生v7.py --data status        V6.1 数据/实验命令行
    python ai学生v7.py --selftest           兼容内核自检
    python ai学生v7.py --smoke              GUI 冒烟测试
"""

from __future__ import annotations

import sys
import tkinter as tk

from ai_student.cli import main as data_main
from ai_student.ui.v7_dashboard import V7Dashboard


APP_NAME = "Typlore · AI学生"
APP_VERSION = "7.0.0-v6.1"


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--data"]:
        return data_main(arguments[1:])
    if "--version" in arguments:
        print("Typlore V" + APP_VERSION)
        return 0
    if "--selftest" in arguments:
        import ai_student_legacy as legacy

        return legacy.main(["--selftest"])

    smoke = "--smoke" in arguments
    root = tk.Tk()
    app = V7Dashboard(root)
    if smoke:
        root.withdraw()
        root.after(1600, app.close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

''',
}

_SCHEMA = "PRAGMA foreign_keys = ON;\n\nCREATE TABLE IF NOT EXISTS schema_meta (\n    key TEXT PRIMARY KEY,\n    value TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS students (\n    student_id TEXT PRIMARY KEY,\n    display_name TEXT NOT NULL,\n    created_at TEXT NOT NULL,\n    updated_at TEXT NOT NULL,\n    status TEXT NOT NULL DEFAULT 'active'\n        CHECK (status IN ('active', 'paused', 'archived')),\n    metadata_json TEXT NOT NULL DEFAULT '{}',\n    schema_version TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS student_states (\n    student_id TEXT PRIMARY KEY\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    state_version INTEGER NOT NULL DEFAULT 1 CHECK (state_version >= 1),\n    day_index INTEGER CHECK (day_index IS NULL OR day_index >= 0),\n    state_json TEXT NOT NULL,\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    source_schema_version TEXT NOT NULL,\n    last_transition_id TEXT,\n    updated_at TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS learning_events (\n    event_id TEXT PRIMARY KEY,\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    timestamp TEXT NOT NULL,\n    day_index INTEGER NOT NULL CHECK (day_index >= 0),\n    session_id TEXT NOT NULL,\n    event_type TEXT NOT NULL,\n    subject TEXT NOT NULL,\n    knowledge_id TEXT NOT NULL DEFAULT '',\n    action TEXT NOT NULL,\n    input_json TEXT NOT NULL,\n    observation_json TEXT NOT NULL,\n    evidence_source TEXT NOT NULL,\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    schema_version TEXT NOT NULL,\n    recorded_at TEXT NOT NULL,\n    start_time TEXT,\n    end_time TEXT,\n    duration_seconds REAL CHECK (duration_seconds IS NULL OR duration_seconds >= 0),\n    data_source TEXT NOT NULL DEFAULT 'manual'\n);\n\nCREATE TABLE IF NOT EXISTS state_transitions (\n    transition_id TEXT PRIMARY KEY,\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    trigger_event_id TEXT NOT NULL\n        REFERENCES learning_events(event_id) ON DELETE RESTRICT,\n    before_state_json TEXT NOT NULL,\n    after_state_json TEXT NOT NULL,\n    evidence_json TEXT NOT NULL,\n    update_method TEXT NOT NULL,\n    model_version TEXT NOT NULL,\n    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),\n    timestamp TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS state_snapshots (\n    snapshot_id TEXT PRIMARY KEY,\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    timestamp TEXT NOT NULL,\n    day_index INTEGER NOT NULL CHECK (day_index >= 0),\n    state_json TEXT NOT NULL,\n    source TEXT NOT NULL,\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    transition_id TEXT\n        REFERENCES state_transitions(transition_id) ON DELETE RESTRICT,\n    created_at TEXT NOT NULL,\n    schema_version TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS knowledge_points (\n    knowledge_id TEXT PRIMARY KEY,\n    subject TEXT NOT NULL,\n    chapter TEXT NOT NULL DEFAULT '',\n    name TEXT NOT NULL,\n    description TEXT NOT NULL DEFAULT '',\n    difficulty REAL NOT NULL DEFAULT 0.5 CHECK (difficulty >= 0 AND difficulty <= 1),\n    prerequisites_json TEXT NOT NULL DEFAULT '[]',\n    metadata_json TEXT NOT NULL DEFAULT '{}',\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    created_at TEXT NOT NULL,\n    updated_at TEXT NOT NULL,\n    schema_version TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS assessments (\n    assessment_id TEXT PRIMARY KEY,\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    knowledge_id TEXT\n        REFERENCES knowledge_points(knowledge_id) ON DELETE RESTRICT,\n    event_id TEXT\n        REFERENCES learning_events(event_id) ON DELETE RESTRICT,\n    timestamp TEXT NOT NULL,\n    score REAL,\n    max_score REAL CHECK (max_score IS NULL OR max_score > 0),\n    outcome TEXT NOT NULL,\n    evidence_json TEXT NOT NULL,\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    model_version TEXT,\n    schema_version TEXT NOT NULL,\n    correctness INTEGER CHECK (correctness IN (0, 1)),\n    understanding REAL CHECK (understanding IS NULL OR understanding BETWEEN 0 AND 1),\n    application REAL CHECK (application IS NULL OR application BETWEEN 0 AND 1),\n    transfer REAL CHECK (transfer IS NULL OR transfer BETWEEN 0 AND 1),\n    difficulty REAL CHECK (difficulty IS NULL OR difficulty BETWEEN 0 AND 1),\n    hints_used INTEGER NOT NULL DEFAULT 0 CHECK (hints_used >= 0),\n    attempts INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1)\n);\n\nCREATE TABLE IF NOT EXISTS model_versions (\n    model_version TEXT PRIMARY KEY,\n    provider TEXT NOT NULL,\n    model_name TEXT NOT NULL,\n    purpose TEXT NOT NULL,\n    metadata_json TEXT NOT NULL DEFAULT '{}',\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    created_at TEXT NOT NULL,\n    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))\n);\n\n-- V6 schema 2: derived knowledge projection.  This table is intentionally\n-- mutable; the evidence lives in assessments / learning_events.\nCREATE TABLE IF NOT EXISTS knowledge_states (\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    knowledge_id TEXT NOT NULL\n        REFERENCES knowledge_points(knowledge_id) ON DELETE RESTRICT,\n    mastery REAL NOT NULL CHECK (mastery >= 0 AND mastery <= 1),\n    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),\n    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),\n    correct_count INTEGER NOT NULL DEFAULT 0 CHECK (correct_count >= 0),\n    error_count INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),\n    streak INTEGER NOT NULL DEFAULT 0 CHECK (streak >= 0),\n    last_practiced_at TEXT,\n    forgetting_rate REAL NOT NULL DEFAULT 0.02\n        CHECK (forgetting_rate >= 0 AND forgetting_rate <= 1),\n    next_review_at TEXT,\n    understanding REAL NOT NULL DEFAULT 0 CHECK (understanding BETWEEN 0 AND 1),\n    application REAL NOT NULL DEFAULT 0 CHECK (application BETWEEN 0 AND 1),\n    transfer REAL NOT NULL DEFAULT 0 CHECK (transfer BETWEEN 0 AND 1),\n    forgetting_level REAL NOT NULL DEFAULT 0 CHECK (forgetting_level BETWEEN 0 AND 1),\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    updated_at TEXT NOT NULL,\n    PRIMARY KEY (student_id, knowledge_id)\n);\n\nCREATE TABLE IF NOT EXISTS analysis_reports (\n    report_id TEXT PRIMARY KEY,\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    kind TEXT NOT NULL,\n    model_version TEXT,\n    data_origin TEXT NOT NULL\n        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),\n    evidence_hash TEXT NOT NULL,\n    title TEXT NOT NULL,\n    summary TEXT NOT NULL,\n    structured_json TEXT NOT NULL,\n    markdown TEXT NOT NULL,\n    created_at TEXT NOT NULL,\n    schema_version TEXT NOT NULL\n);\n\nCREATE TABLE IF NOT EXISTS import_ledger (\n    import_id TEXT PRIMARY KEY,\n    student_id TEXT NOT NULL\n        REFERENCES students(student_id) ON DELETE RESTRICT,\n    source_kind TEXT NOT NULL,\n    source_path TEXT NOT NULL,\n    source_sha256 TEXT NOT NULL,\n    report_json TEXT NOT NULL,\n    imported_at TEXT NOT NULL,\n    UNIQUE (student_id, source_kind, source_sha256)\n);\n\nCREATE TABLE IF NOT EXISTS app_settings (\n    key TEXT PRIMARY KEY,\n    value TEXT NOT NULL,\n    updated_at TEXT NOT NULL\n);\n\nCREATE INDEX IF NOT EXISTS idx_learning_events_student_time\n    ON learning_events(student_id, timestamp);\nCREATE INDEX IF NOT EXISTS idx_learning_events_student_day\n    ON learning_events(student_id, day_index);\nCREATE INDEX IF NOT EXISTS idx_learning_events_type\n    ON learning_events(student_id, event_type);\nCREATE INDEX IF NOT EXISTS idx_state_transitions_student_time\n    ON state_transitions(student_id, timestamp);\nCREATE INDEX IF NOT EXISTS idx_state_snapshots_student_time\n    ON state_snapshots(student_id, timestamp);\nCREATE INDEX IF NOT EXISTS idx_assessments_student_time\n    ON assessments(student_id, timestamp);\nCREATE INDEX IF NOT EXISTS idx_assessments_student_knowledge\n    ON assessments(student_id, knowledge_id, timestamp);\nCREATE INDEX IF NOT EXISTS idx_assessments_event\n    ON assessments(event_id);\nCREATE INDEX IF NOT EXISTS idx_knowledge_states_review\n    ON knowledge_states(student_id, next_review_at);\nCREATE INDEX IF NOT EXISTS idx_analysis_reports_student_time\n    ON analysis_reports(student_id, created_at);\nCREATE INDEX IF NOT EXISTS idx_import_ledger_student\n    ON import_ledger(student_id, source_kind);\n\nCREATE TRIGGER IF NOT EXISTS learning_events_no_update\nBEFORE UPDATE ON learning_events\nBEGIN\n    SELECT RAISE(ABORT, 'learning_events are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS learning_events_no_delete\nBEFORE DELETE ON learning_events\nBEGIN\n    SELECT RAISE(ABORT, 'learning_events are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS state_transitions_no_update\nBEFORE UPDATE ON state_transitions\nBEGIN\n    SELECT RAISE(ABORT, 'state_transitions are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS state_transitions_no_delete\nBEFORE DELETE ON state_transitions\nBEGIN\n    SELECT RAISE(ABORT, 'state_transitions are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS state_snapshots_no_update\nBEFORE UPDATE ON state_snapshots\nBEGIN\n    SELECT RAISE(ABORT, 'state_snapshots are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS state_snapshots_no_delete\nBEFORE DELETE ON state_snapshots\nBEGIN\n    SELECT RAISE(ABORT, 'state_snapshots are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS analysis_reports_no_update\nBEFORE UPDATE ON analysis_reports\nBEGIN\n    SELECT RAISE(ABORT, 'analysis_reports are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS analysis_reports_no_delete\nBEFORE DELETE ON analysis_reports\nBEGIN\n    SELECT RAISE(ABORT, 'analysis_reports are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS assessments_no_update\nBEFORE UPDATE ON assessments\nBEGIN\n    SELECT RAISE(ABORT, 'assessments are append-only');\nEND;\n\nCREATE TRIGGER IF NOT EXISTS assessments_no_delete\nBEFORE DELETE ON assessments\nBEGIN\n    SELECT RAISE(ABORT, 'assessments are append-only');\nEND;\n"

import hashlib as _hashlib
import os as _os
import runpy as _runpy
import sys as _sys
from pathlib import Path as _Path


def _is_project(path: _Path) -> bool:
    return (
        (path / 'ai学生V8.py').is_file()
        and (path / 'ai_student_legacy.py').is_file()
        and (path / 'ai_student').is_dir()
    )


def _digest() -> str:
    digest = _hashlib.sha256()
    for name in sorted(_SOURCES):
        digest.update(name.encode('utf-8'))
        digest.update(b'\0')
        digest.update(_SOURCES[name].encode('utf-8'))
        digest.update(b'\0')
    digest.update(_SCHEMA.encode('utf-8'))
    return digest.hexdigest()[:16]


def _materialize(base: _Path, digest: str) -> _Path:
    marker = base / '.bundle.sha256'
    if marker.is_file() and marker.read_text(encoding='utf-8').strip() == digest:
        return base
    base.mkdir(parents=True, exist_ok=True)
    for name, content in _SOURCES.items():
        target = base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')
    (base / 'ai_student' / 'storage' / 'schema.sql').write_text(
        _SCHEMA, encoding='utf-8'
    )
    marker.write_text(digest, encoding='utf-8')
    return base


def _project_root() -> _Path:
    here = _Path(__file__).resolve().parent
    for candidate in (here, here / 'V6'):
        if _is_project(candidate):
            return candidate
    return _materialize(here / 'TyploreV7_源码解包', _digest())


def _run() -> None:
    here = _Path(__file__).resolve().parent
    _os.environ.setdefault('TYPLORE_DATA_DIR', str(here / 'TyploreV7_数据'))
    root = _project_root()
    _sys.path.insert(0, str(root))
    _runpy.run_path(str(root / 'ai学生V8.py'), run_name='__main__')


if __name__ == '__main__':
    _run()
