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
