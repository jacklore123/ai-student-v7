"""Import interface for future multimodal simulated-student datasets.

V6.1 does not yet interpret pixels, waveforms or transcripts.  It defines a
stable ingestion contract so a later V7/V8 component can feed those signals
without changing the evidence ledger.  Text/CSV/JSONL learning records are
imported today; non-text modality paths are validated and preserved in
``evidence.modalities`` for later training pipelines.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, normalize_timestamp


DATASET_SCHEMA_VERSION = "typlore.multimodal_dataset/1"
SUPPORTED_MODALITIES = ("text", "image", "audio", "video", "motion", "gaze", "bio")


class MultimodalDatasetError(ValueError):
    pass


def _digest(data: Dict[str, Any]) -> str:
    return hashlib.sha1(
        json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode(
            "utf-8"
        )
    ).hexdigest()[:16]


def validate_record(record: Dict[str, Any], line: int) -> Dict[str, Any]:
    if not isinstance(record, dict):
        raise MultimodalDatasetError("line %d: record must be a JSON object" % line)
    if not str(record.get("student_id") or "").strip():
        raise MultimodalDatasetError("line %d: missing student_id" % line)
    if not str(record.get("subject") or "").strip():
        raise MultimodalDatasetError("line %d: missing subject" % line)
    if not str(record.get("topic") or record.get("knowledge_id") or "").strip():
        raise MultimodalDatasetError("line %d: missing topic/knowledge_id" % line)
    outcome = str(record.get("outcome") or "unknown")
    if outcome not in ("correct", "incorrect", "partial", "retry_correct", "unanswered"):
        raise MultimodalDatasetError("line %d: unsupported outcome %s" % (line, outcome))
    modalities = record.get("modalities") or ["text"]
    if not isinstance(modalities, list):
        raise MultimodalDatasetError("line %d: modalities must be a list" % line)
    for modality in modalities:
        if modality not in SUPPORTED_MODALITIES:
            raise MultimodalDatasetError(
                "line %d: unsupported modality %s" % (line, modality)
            )
    timestamp = normalize_timestamp(
        str(record.get("timestamp") or "2026-01-01T00:00:00Z")
    )
    return {
        "student_id": str(record["student_id"]).strip(),
        "subject": str(record["subject"]).strip(),
        "topic": str(record.get("topic") or record.get("knowledge_id")).strip(),
        "chapter": str(record.get("chapter") or "").strip(),
        "outcome": outcome,
        "action": str(record.get("action") or "multimodal_practice").strip(),
        "duration_seconds": (
            float(record["duration_seconds"])
            if record.get("duration_seconds") is not None
            else None
        ),
        "modalities": modalities,
        "source": str(record.get("data_source") or record.get("source") or "multimodal_dataset"),
        "timestamp": timestamp,
        "day_index": max(0, int(record.get("day_index") or 0)),
        "evidence": dict(record.get("evidence") or {}),
        "media_paths": [
            str(path) for path in (record.get("media_paths") or []) if str(path).strip()
        ],
    }


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    records = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise MultimodalDatasetError(
                    "%s:%d invalid JSON: %s" % (path, line_number, exc)
                ) from exc
            records.append(validate_record(raw, line_number))
    return records


def read_csv(path: Path) -> List[Dict[str, Any]]:
    records = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for line_number, raw in enumerate(csv.DictReader(handle), start=2):
            if not raw:
                continue
            record: Dict[str, Any] = dict(raw)
            if record.get("evidence"):
                try:
                    record["evidence"] = json.loads(record["evidence"])
                except json.JSONDecodeError:
                    record["evidence"] = {"raw": record["evidence"]}
            if record.get("modalities"):
                record["modalities"] = [
                    item.strip()
                    for item in str(record["modalities"]).split("|")
                    if item.strip()
                ]
            if record.get("media_paths"):
                record["media_paths"] = [
                    item.strip()
                    for item in str(record["media_paths"]).split("|")
                    if item.strip()
                ]
            records.append(validate_record(record, line_number))
    return records


class MultimodalDatasetImporter:
    def __init__(self, store: TyploreStore) -> None:
        self.store = store
        self.engine = StateEngine(store)

    def read(self, path: Path) -> List[Dict[str, Any]]:
        suffix = path.suffix.lower()
        if suffix == ".jsonl":
            return read_jsonl(path)
        if suffix in (".csv", ".tsv"):
            return read_csv(path)
        raise MultimodalDatasetError(
            "unsupported dataset file; expected .jsonl, .csv or .tsv"
        )

    def import_dataset(
        self,
        path: Path,
        display_name_prefix: str = "仿真学生",
    ) -> Dict[str, Any]:
        path = Path(path)
        records = self.read(path)
        imported_events = 0
        imported_assessments = 0
        transitions = 0
        students: List[str] = []
        for item in records:
            student_id = item["student_id"]
            if self.store.get_student(student_id) is None:
                self.store.create_student(
                    student_id,
                    display_name=display_name_prefix + "·" + student_id,
                    metadata={
                        "source": "multimodal_dataset",
                        "data_origin": "simulated",
                    },
                    timestamp=item["timestamp"],
                )
                students.append(student_id)
            knowledge_id = self.store.find_knowledge_id(
                item["subject"], item["topic"]
            )
            if knowledge_id is None:
                knowledge_id = "multi-" + _digest(
                    {"subject": item["subject"], "topic": item["topic"]}
                )
            self.store.upsert_knowledge_point(
                knowledge_id=knowledge_id,
                subject=item["subject"],
                chapter=item["chapter"],
                name=item["topic"],
                description="由多模态仿真数据集创建",
                data_origin="simulated",
                timestamp=item["timestamp"],
            )
            event = LearningEvent(
                student_id=student_id,
                timestamp=item["timestamp"],
                day_index=item["day_index"],
                session_id="multimodal-" + uuid4().hex,
                event_type="practice",
                subject=item["subject"],
                knowledge_id=knowledge_id,
                action=item["action"],
                input={
                    "dataset": path.name,
                    "modalities": item["modalities"],
                    "media_paths": item["media_paths"],
                },
                observation={
                    "outcome": item["outcome"],
                    "evidence": item["evidence"],
                    "modalities": item["modalities"],
                },
                evidence_source="multimodal_dataset",
                data_origin="simulated",
                duration_seconds=item["duration_seconds"],
                data_source=item["source"],
            )
            assessment = AssessmentRecord(
                student_id=student_id,
                knowledge_id=knowledge_id,
                timestamp=item["timestamp"],
                outcome=item["outcome"],
                score={
                    "correct": 1.0,
                    "retry_correct": 0.5,
                    "partial": 0.5,
                    "incorrect": 0.0,
                    "unanswered": None,
                }[item["outcome"]],
                max_score=1.0,
                evidence={
                    **item["evidence"],
                    "modalities": item["modalities"],
                    "media_paths": item["media_paths"],
                    "dataset": path.name,
                },
                data_origin="simulated",
                model_version="multimodal-simulated/1",
            )
            self.engine.record_learning(
                student_id,
                event,
                assessment,
                confidence=0.8,
            )
            imported_events += 1
            imported_assessments += 1
            transitions += 1
        return {
            "dataset": str(path),
            "schema_version": DATASET_SCHEMA_VERSION,
            "records": len(records),
            "new_students": students,
            "imported_events": imported_events,
            "imported_assessments": imported_assessments,
            "state_transitions": transitions,
        }
