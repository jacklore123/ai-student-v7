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
