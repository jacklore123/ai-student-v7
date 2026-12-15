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
