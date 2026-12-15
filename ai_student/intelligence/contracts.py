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
