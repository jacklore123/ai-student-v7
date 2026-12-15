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
