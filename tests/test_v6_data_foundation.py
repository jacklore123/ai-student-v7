import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from ai_student.storage.database import TyploreStore
from ai_student.student.models import DATA_ORIGINS
from ai_student.student.v5_adapter import V5StateAdapter
from ai_student.trajectory.events import (
    LearningEvent,
    StateTransition,
)


class V6DataFoundationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "typlore.db"
        self.store = TyploreStore(self.db_path)

    def tearDown(self):
        self.store.close()
        self.tempdir.cleanup()

    def _student(self):
        return self.store.create_student("student-001", "测试学生")

    def _event(self, origin="real", event_id="event-001", timestamp=None):
        return LearningEvent(
            event_id=event_id,
            student_id="student-001",
            timestamp=timestamp or "2026-12-14T08:00:00+08:00",
            day_index=100,
            session_id="session-001",
            event_type="practice",
            subject="物理",
            knowledge_id="K001",
            action="solve",
            input={"question": "示例题"},
            observation={"correct": True},
            evidence_source="unit-test",
            data_origin=origin,
        )

    def test_create_student(self):
        student = self._student()
        self.assertEqual(student.student_id, "student-001")
        self.assertEqual(self.store.get_student("student-001").display_name, "测试学生")

    def test_write_learning_event(self):
        self._student()
        event = self._event()
        self.store.write_learning_event(event)
        rows = self.store.query_events("student-001")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].input["question"], "示例题")

    def test_query_events_by_student_and_time(self):
        self._student()
        self.store.create_student("student-002", "另一学生")
        self.store.write_learning_event(
            self._event("real", "e1", "2026-12-14T08:00:00+08:00")
        )
        self.store.write_learning_event(
            self._event("simulated", "e2", "2026-12-15T08:00:00+08:00")
        )
        other = LearningEvent(
            event_id="e3",
            student_id="student-002",
            timestamp="2026-12-14T09:00:00+08:00",
            day_index=1,
            session_id="other",
            event_type="practice",
            subject="物理",
            knowledge_id="K001",
            action="solve",
            input={},
            observation={},
            evidence_source="unit-test",
            data_origin="self_reported",
        )
        self.store.write_learning_event(other)
        rows = self.store.query_events(
            "student-001",
            start="2026-12-14T08:00:00+08:00",
            end="2026-12-14T23:59:59+08:00",
        )
        self.assertEqual([row.event_id for row in rows], ["e1"])

    def test_write_state_transition_and_snapshot(self):
        self._student()
        self.store.write_state_snapshot(
            student_id="student-001",
            state={"day_index": 10, "mastery": {"K001": 0.2}, "data_origin": "real"},
            day_index=10,
            data_origin="real",
            source="initial",
            source_schema_version="test/1",
            timestamp="2026-12-14T08:00:00+08:00",
            make_current=True,
        )
        event = self._event()
        self.store.write_learning_event(event)
        transition = StateTransition(
            student_id="student-001",
            trigger_event_id=event.event_id,
            before_state={"day_index": 10, "mastery": {"K001": 0.2}, "data_origin": "real"},
            after_state={"day_index": 11, "mastery": {"K001": 0.3}, "data_origin": "real"},
            evidence={"result": "correct"},
            update_method="rule-evaluation",
            model_version="no-model",
            confidence=0.8,
            timestamp="2026-12-14T09:00:00+08:00",
        )
        snapshot = self.store.record_state_transition(transition)
        self.assertIsNotNone(snapshot)
        current = self.store.get_current_state("student-001")
        self.assertEqual(current.state["mastery"]["K001"], 0.3)
        snapshots = self.store.query_snapshots("student-001")
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(snapshots[-1].transition_id, transition.transition_id)

    def test_history_survives_close_and_reopen(self):
        self._student()
        event = self._event()
        self.store.write_learning_event(event)
        self.store.close()
        reopened = TyploreStore(self.db_path)
        try:
            rows = reopened.query_events("student-001")
            self.assertEqual(len(rows), 1)
        finally:
            reopened.close()
        self.store = TyploreStore(self.db_path)

    def test_learning_events_cannot_be_overwritten(self):
        self._student()
        self.store.write_learning_event(self._event())
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.connection.execute(
                "UPDATE learning_events SET action = 'changed' "
                "WHERE event_id = 'event-001'"
            )
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.connection.execute(
                "DELETE FROM learning_events WHERE event_id = 'event-001'"
            )
        self.assertEqual(self.store.query_events("student-001")[0].action, "solve")

    def test_v5_adapter_preserves_original_and_unknown_fields(self):
        state_path = Path(self.tempdir.name) / "state.json"
        original = {
            "version": "5.0.0",
            "saved": "2026-10-28 08:48:45",
            "name": "小原",
            "day": 3285,
            "attention": 0.72,
            "episodes": [{"day": 1, "action": "read"}],
            "future_field": {"kept": True},
        }
        state_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        adapted = V5StateAdapter().read(state_path)
        self.assertEqual(adapted.raw_state, original)
        self.assertEqual(adapted.normalized_state["day_index"], 3285)
        self.assertEqual(adapted.unknown_fields["future_field"], {"kept": True})
        self.assertEqual(adapted.data_origin, "simulated")
        self.assertTrue(
            any("V5 state has no data_origin" in item for item in adapted.warnings)
        )

    def test_import_v5_state_creates_loss_aware_snapshot(self):
        state_path = Path(self.tempdir.name) / "legacy-state.json"
        original = {
            "name": "旧学生",
            "subject": "物理",
            "day": 12,
            "episodes": [{"day": 1}],
            "unknown_metric": 99,
        }
        state_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        adapter = V5StateAdapter()
        adapted = adapter.read(state_path)
        report = adapter.import_into(
            self.store,
            adapted,
            student_id="legacy-001",
        )
        snapshot = self.store.query_snapshots("legacy-001")[0]
        self.assertEqual(report.unknown_fields, ["unknown_metric"])
        self.assertEqual(snapshot.state["legacy"]["raw_state"], original)
        self.assertEqual(report.data_origin, "simulated")

    def test_all_data_origins_are_distinct_and_enforced(self):
        self._student()
        self.assertEqual(set(DATA_ORIGINS), {
            "real", "simulated", "inferred", "self_reported"
        })
        for index, origin in enumerate(DATA_ORIGINS, start=1):
            event = self._event(origin, "origin-" + str(index))
            self.store.write_learning_event(event)
        rows = self.store.query_events("student-001")
        self.assertEqual(
            {row.data_origin for row in rows},
            {"real", "simulated", "inferred", "self_reported"},
        )
        with self.assertRaises(ValueError):
            self._event("unknown", "bad-origin")

    def test_schema_contains_required_tables_and_foreign_keys(self):
        info = self.store.validate_schema()
        self.assertTrue(info["ok"])
        self.assertTrue(info["foreign_keys"])
        self.assertEqual(len(info["tables"]), 8)

    def test_transition_confidence_is_separate_from_mastery(self):
        self._student()
        event = self._event()
        self.store.write_learning_event(event)
        with self.assertRaises(ValueError):
            StateTransition(
                student_id="student-001",
                trigger_event_id=event.event_id,
                before_state={"mastery": 0.1},
                after_state={"mastery": 0.2},
                evidence={},
                update_method="rule",
                model_version="no-model",
                confidence=1.2,
            )
        transition = StateTransition(
            student_id="student-001",
            trigger_event_id=event.event_id,
            before_state={"mastery": 0.1},
            after_state={"mastery": 0.2},
            evidence={},
            update_method="rule",
            model_version="no-model",
            confidence=0.69,
        )
        self.assertEqual(transition.confidence, 0.69)
        self.assertNotIn("mastery", transition.to_dict())


if __name__ == "__main__":
    unittest.main()
