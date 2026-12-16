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
