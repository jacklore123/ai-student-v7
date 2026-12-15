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
from ai_student.services.state_engine import STATE_ENGINE_VERSION, StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import (
    LearningEvent,
    StateTransition,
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
        engine.ensure_state(student_id, now)
        before_state = engine.get_state(student_id).to_dict()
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
            self.store.upsert_knowledge_point(
                knowledge_id=knowledge_id,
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
        self.store.write_learning_event(event)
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
        self.store.record_assessment(assessment, update_knowledge=True)
        state = next(
            (
                item
                for item in self.store.get_knowledge_states(student_id)
                if item.knowledge_id == knowledge_id
            ),
            None,
        )
        after_state = engine.build_state(student_id, now).to_dict()
        transition = StateTransition(
            student_id=student_id,
            trigger_event_id=event.event_id,
            before_state=before_state,
            after_state=after_state,
            evidence={
                "assessment_id": assessment.assessment_id,
                "event_id": event.event_id,
                "source": origin,
            },
            update_method=STATE_ENGINE_VERSION,
            model_version=STATE_ENGINE_VERSION,
            confidence=float(
                confidence
                if confidence is not None
                else 0.65
            ),
            timestamp=now,
        )
        snapshot = self.store.record_state_transition(transition)
        return {
            "event_id": event.event_id,
            "assessment_id": assessment.assessment_id,
            "knowledge_id": knowledge_id,
            "knowledge_state": state.to_dict() if state else None,
            "data_origin": origin,
            "transition_id": transition.transition_id,
            "snapshot_id": snapshot.snapshot_id if snapshot else None,
        }
