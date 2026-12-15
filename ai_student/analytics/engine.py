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
