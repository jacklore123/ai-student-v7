import sqlite3
import tempfile
import unittest
from pathlib import Path

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, StateTransition


class V71AConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "typlore.db"
        self.store = TyploreStore(self.db_path)
        self.store.create_student(
            "s1", "一致性学生",
            metadata={"age": 15.0, "data_origin": "simulated"},
        )
        self.store.upsert_knowledge_point(
            "k1", "物理", "第一章", "加速度", data_origin="simulated"
        )
        self.engine = StateEngine(self.store)

    def tearDown(self):
        self.store.close()
        self.tempdir.cleanup()

    def _evidence(self, event_id, timestamp, outcome, day):
        event = LearningEvent(
            event_id=event_id,
            student_id="s1",
            timestamp=timestamp,
            day_index=day,
            session_id="s",
            event_type="practice",
            subject="物理",
            knowledge_id="k1",
            action="练习",
            input={"question": event_id},
            observation={"outcome": outcome},
            evidence_source="test",
            data_origin="simulated",
        )
        assessment = AssessmentRecord(
            student_id="s1",
            knowledge_id="k1",
            event_id=event_id,
            timestamp=timestamp,
            outcome=outcome,
            score=1.0 if outcome == "correct" else 0.0,
            max_score=1.0,
            evidence={"error_type": "" if outcome == "correct" else "concept"},
            data_origin="simulated",
            model_version="test",
            correctness=outcome == "correct",
        )
        return event, assessment

    def test_initialization_append_and_recompute_are_consistent(self):
        initial = self.engine.ensure_state("s1", "2026-12-16T08:00:00Z")
        self.assertEqual(initial.knowledge_state, {})

        event, assessment = self._evidence(
            "e1", "2026-12-16T08:00:00Z", "incorrect", 1
        )
        self.engine.record_learning("s1", event, assessment)

        current = self.store.get_knowledge_states("s1")[0]
        self.assertEqual(current.attempts, 1)
        self.assertEqual(current.mastery, 0.0)

        first = self.engine.recompute_state(
            "s1", at="2026-12-16T08:00:00Z", persist_snapshot=False
        )
        second = self.engine.recompute_state(
            "s1", at="2026-12-16T08:00:00Z", persist_snapshot=False
        )
        self.assertEqual(first["state"], second["state"])
        self.assertEqual(
            first["state"]["knowledge_state"]["k1"]["mastery"], 0.0
        )

    def test_seeded_recompute_does_not_double_count(self):
        self.store.seed_knowledge_state(
            "s1", "k1", mastery=0.4, data_origin="simulated"
        )
        event, assessment = self._evidence(
            "e1", "2026-12-16T08:00:00Z", "correct", 1
        )
        self.engine.record_learning("s1", event, assessment)
        recomputed = self.engine.recompute_state(
            "s1", at="2026-12-16T08:00:00Z", persist_snapshot=False
        )
        # One correct answer from empty knowledge baseline: 0.45.
        self.assertAlmostEqual(
            recomputed["state"]["knowledge_state"]["k1"]["mastery"], 0.45
        )
        self.assertEqual(recomputed["replayed_events"], 1)

    def test_continuous_events_accumulate_once(self):
        for index, (event_id, outcome, day) in enumerate(
            (
                ("e1", "incorrect", 1),
                ("e2", "correct", 2),
            ),
            start=1,
        ):
            event, assessment = self._evidence(
                event_id,
                "2026-12-%02dT08:00:00Z" % (15 + day),
                outcome,
                day,
            )
            self.engine.record_learning("s1", event, assessment)
        state = self.store.get_knowledge_states("s1")[0]
        self.assertEqual(state.attempts, 2)
        self.assertEqual(len(self.store.query_events("s1")), 2)

    def test_stale_transition_conflict_is_rejected(self):
        self.engine.ensure_state("s1", "2026-12-16T08:00:00Z")
        initial = self.engine.get_state("s1").to_dict()

        event1, assessment1 = self._evidence(
            "e1", "2026-12-16T08:00:00Z", "correct", 1
        )
        self.engine.record_learning("s1", event1, assessment1)

        event2, _assessment2 = self._evidence(
            "e2", "2026-12-16T09:00:00Z", "incorrect", 2
        )
        self.store.write_learning_event(event2)
        stale = StateTransition(
            student_id="s1",
            trigger_event_id="e2",
            before_state=initial,
            after_state=initial,
            evidence={},
            update_method="test",
            model_version="test",
            confidence=0.5,
            timestamp="2026-12-16T09:00:00Z",
        )
        with self.assertRaises(ValueError):
            self.store.record_state_transition(stale)

    def test_old_database_is_compatible_with_current_schema(self):
        self.store.close()
        connection = sqlite3.connect(str(self.db_path))
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
        connection.close()
        reopened = TyploreStore(self.db_path)
        try:
            self.assertEqual(reopened.validate_schema()["schema_version"], 3)
        finally:
            reopened.close()
        self.store = TyploreStore(self.db_path)


if __name__ == "__main__":
    unittest.main()
