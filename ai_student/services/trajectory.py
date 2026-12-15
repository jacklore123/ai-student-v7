"""Long-term trajectory queries and reconstruction for V6.1."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import normalize_timestamp


class TrajectoryService:
    def __init__(self, store: TyploreStore) -> None:
        self.store = store
        self.engine = StateEngine(store)

    def timeline(self, student_id: str) -> Dict[str, Any]:
        return {
            "student_id": student_id,
            "events": [
                event.to_dict() for event in self.store.query_events(student_id)
            ],
            "assessments": [
                assessment.to_dict()
                for assessment in self.store.query_assessments(student_id)
            ],
            "snapshots": [
                snapshot.to_dict()
                for snapshot in self.store.query_snapshots(student_id)
            ],
        }

    def state_at(self, student_id: str, at: str) -> Dict[str, Any]:
        timestamp = normalize_timestamp(at)
        snapshots = [
            snapshot
            for snapshot in self.store.query_snapshots(student_id)
            if snapshot.timestamp <= timestamp
        ]
        if snapshots:
            snapshot = snapshots[-1]
            return {
                "source": snapshot.source,
                "timestamp": snapshot.timestamp,
                "state": snapshot.state,
            }
        return self.engine.recompute_state(
            student_id, at=timestamp, persist_snapshot=False
        )

    def knowledge_progression(
        self,
        student_id: str,
        knowledge_id: str,
    ) -> List[Dict[str, Any]]:
        rows = []
        for snapshot in self.store.query_snapshots(student_id):
            state = snapshot.state or {}
            knowledge_state = (
                state.get("knowledge_state")
                if isinstance(state, dict)
                else None
            )
            item = None
            if isinstance(knowledge_state, dict):
                item = knowledge_state.get(knowledge_id)
            if item:
                rows.append(
                    {
                        "timestamp": snapshot.timestamp,
                        "mastery": item.get("mastery"),
                        "understanding": item.get("understanding"),
                        "application": item.get("application"),
                        "transfer": item.get("transfer"),
                        "forgetting_level": item.get("forgetting_level"),
                    }
                )
        return rows

    def compare(
        self,
        student_id: str,
        first_at: str,
        second_at: str,
    ) -> Dict[str, Any]:
        first = self.state_at(student_id, first_at)["state"]
        second = self.state_at(student_id, second_at)["state"]
        first_ks = first.get("knowledge_state") or {}
        second_ks = second.get("knowledge_state") or {}
        keys = sorted(set(first_ks) | set(second_ks))
        differences = []
        for key in keys:
            old = first_ks.get(key) or {}
            new = second_ks.get(key) or {}
            old_mastery = old.get("mastery", 0.0)
            new_mastery = new.get("mastery", 0.0)
            if abs(float(new_mastery) - float(old_mastery)) >= 1e-6:
                differences.append(
                    {
                        "knowledge_id": key,
                        "before": old_mastery,
                        "after": new_mastery,
                        "delta": round(float(new_mastery) - float(old_mastery), 4),
                    }
                )
        return {
            "student_id": student_id,
            "first_at": normalize_timestamp(first_at),
            "second_at": normalize_timestamp(second_at),
            "differences": differences,
        }
