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
