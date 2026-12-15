"""Loss-aware adapter for V5 state JSON."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from ai_student.student.models import SCHEMA_VERSION, normalize_data_origin
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import LearningEvent, utc_now


KNOWN_FIELDS = {
    "version": "legacy_version",
    "saved": "legacy_saved_at",
    "name": "display_name",
    "subject": "subject",
    "mentor": "mentor",
    "day": "day_index",
    "dims": "cognitive_dimensions",
    "attention": "attention",
    "fatigue": "fatigue",
    "retention": "retention",
    "anxiety": "anxiety",
    "nine": "nine_skill_state",
    "knowledge": "knowledge_mastery",
    "exposures": "knowledge_exposures",
    "rl_weights": "action_weights",
    "total_tokens": "total_tokens",
    "episodes": "legacy_episodes",
    "errors": "legacy_errors",
    "trajectory": "legacy_trajectory",
    "meta": "legacy_meta",
    "data_origin": "data_origin",
    "schema_version": "source_schema_version",
}


@dataclass(frozen=True)
class AdaptedV5State:
    raw_state: Dict[str, Any]
    normalized_state: Dict[str, Any]
    unknown_fields: Dict[str, Any]
    field_status: Dict[str, str]
    warnings: List[str]
    data_origin: str
    source_path: Optional[str]
    source_sha256: str
    legacy_saved_at: Optional[str]

    def to_snapshot_state(self) -> Dict[str, Any]:
        """A complete snapshot payload: raw history is never discarded."""
        return {
            "adapter": "V5StateAdapter/1",
            "normalized_state": self.normalized_state,
            "legacy": {
                "raw_state": self.raw_state,
                "unknown_fields": self.unknown_fields,
                "field_status": self.field_status,
                "warnings": self.warnings,
                "source_path": self.source_path,
                "source_sha256": self.source_sha256,
                "saved_at": self.legacy_saved_at,
            },
            "data_origin": self.data_origin,
            "schema_version": SCHEMA_VERSION,
        }


@dataclass(frozen=True)
class V5ImportReport:
    student_id: str
    snapshot_id: str
    import_event_id: str
    preserved_fields: int
    unknown_fields: List[str]
    warnings: List[str]
    data_origin: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "student_id": self.student_id,
            "snapshot_id": self.snapshot_id,
            "import_event_id": self.import_event_id,
            "preserved_fields": self.preserved_fields,
            "unknown_fields": list(self.unknown_fields),
            "warnings": list(self.warnings),
            "data_origin": self.data_origin,
        }


class V5StateAdapter:
    """Read V5 `state.json` without changing or truncating its contents."""

    def __init__(self, default_data_origin: str = "simulated") -> None:
        self.default_data_origin = normalize_data_origin(default_data_origin)

    def read(self, path: Path) -> AdaptedV5State:
        source_path = Path(path).expanduser().resolve()
        raw_bytes = source_path.read_bytes()
        try:
            raw = json.loads(raw_bytes.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("V5 state is not valid UTF-8 JSON: " + str(source_path)) from exc
        adapted = self.adapt(raw, source_path=source_path)
        return AdaptedV5State(
            raw_state=adapted.raw_state,
            normalized_state=adapted.normalized_state,
            unknown_fields=adapted.unknown_fields,
            field_status=adapted.field_status,
            warnings=adapted.warnings,
            data_origin=adapted.data_origin,
            source_path=str(source_path),
            source_sha256=hashlib.sha256(raw_bytes).hexdigest(),
            legacy_saved_at=adapted.legacy_saved_at,
        )

    def adapt(
        self,
        raw_state: Mapping[str, Any],
        source_path: Optional[Path] = None,
    ) -> AdaptedV5State:
        if not isinstance(raw_state, Mapping):
            raise ValueError("V5 state root must be a JSON object")
        raw = dict(raw_state)
        normalized: Dict[str, Any] = {}
        unknown: Dict[str, Any] = {}
        field_status: Dict[str, str] = {}
        warnings: List[str] = []

        for key, value in raw.items():
            target = KNOWN_FIELDS.get(key)
            if target:
                if key != "data_origin":
                    normalized[target] = value
                field_status[key] = "mapped:" + target
            else:
                unknown[key] = value
                field_status[key] = "unknown"
                warnings.append("unknown field preserved under legacy.unknown_fields: " + key)

        explicit_origin = raw.get("data_origin")
        if not explicit_origin and isinstance(raw.get("meta"), dict):
            explicit_origin = raw["meta"].get("data_origin")
        if explicit_origin:
            try:
                origin = normalize_data_origin(str(explicit_origin))
            except ValueError:
                origin = self.default_data_origin
                warnings.append(
                    "invalid legacy data_origin preserved; import uses conservative default"
                )
        else:
            origin = self.default_data_origin
            warnings.append(
                "V5 state has no data_origin; conservatively imported as "
                + origin
            )

        normalized["data_origin"] = origin
        normalized["source_schema_version"] = str(
            raw.get("schema_version") or raw.get("version") or "unknown"
        )
        normalized["schema_version"] = SCHEMA_VERSION
        normalized["legacy_unknown_fields"] = unknown
        normalized["legacy_raw_state"] = raw

        saved_at = raw.get("saved")
        saved_at_text = str(saved_at) if saved_at is not None else None
        if saved_at_text:
            warnings.append(
                "legacy saved timestamp is preserved verbatim; V5 did not declare a timezone"
            )

        raw_source = str(Path(source_path).resolve()) if source_path else ""
        sha = hashlib.sha256(raw_bytes_digest(raw)).hexdigest()
        return AdaptedV5State(
            raw_state=raw,
            normalized_state=normalized,
            unknown_fields=unknown,
            field_status=field_status,
            warnings=warnings,
            data_origin=origin,
            source_path=raw_source or None,
            source_sha256=sha,
            legacy_saved_at=saved_at_text,
        )

    def import_into(
        self,
        store: TyploreStore,
        adapted: AdaptedV5State,
        student_id: str,
        display_name: Optional[str] = None,
    ) -> V5ImportReport:
        if store.get_student(student_id) is None:
            store.create_student(
                student_id=student_id,
                display_name=display_name
                or str(adapted.raw_state.get("name") or "V5 legacy student"),
                metadata={
                    "adapter": "V5StateAdapter/1",
                    "source_path": adapted.source_path,
                    "source_sha256": adapted.source_sha256,
                },
            )

        day_index = adapted.raw_state.get("day", 0)
        try:
            day_index = max(0, int(day_index))
        except (TypeError, ValueError):
            day_index = 0

        import_event = LearningEvent(
            student_id=student_id,
            timestamp=utc_now(),
            day_index=day_index,
            session_id="v5-legacy-import",
            event_type="legacy_state_imported",
            subject=str(adapted.raw_state.get("subject") or "unknown"),
            knowledge_id="",
            action="import_state",
            input={
                "source_path": adapted.source_path,
                "source_sha256": adapted.source_sha256,
            },
            observation={
                "field_status": adapted.field_status,
                "unknown_fields": adapted.unknown_fields,
                "warnings": adapted.warnings,
                "legacy_saved_at": adapted.legacy_saved_at,
            },
            evidence_source="v5.state_json",
            data_origin=adapted.data_origin,
        )
        store.write_learning_event(import_event)
        snapshot = store.write_state_snapshot(
            student_id=student_id,
            state=adapted.to_snapshot_state(),
            day_index=day_index,
            data_origin=adapted.data_origin,
            source="v5_state_adapter",
            source_schema_version=str(
                adapted.raw_state.get("schema_version")
                or adapted.raw_state.get("version")
                or "unknown"
            ),
            make_current=True,
        )
        return V5ImportReport(
            student_id=student_id,
            snapshot_id=snapshot.snapshot_id,
            import_event_id=import_event.event_id,
            preserved_fields=len(adapted.raw_state),
            unknown_fields=sorted(adapted.unknown_fields),
            warnings=adapted.warnings,
            data_origin=adapted.data_origin,
        )


def raw_bytes_digest(value: Mapping[str, Any]) -> bytes:
    """Canonical bytes used only when the adapter receives an in-memory object."""
    return json.dumps(
        dict(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
