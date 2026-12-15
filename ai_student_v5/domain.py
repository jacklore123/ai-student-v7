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
