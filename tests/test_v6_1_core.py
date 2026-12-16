import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ai_student.experiments.uniform_acceleration import (
    UniformAccelerationExperiment,
)
from ai_student.importers.content_input import ContentIngestor
from ai_student.importers.multimodal import MultimodalDatasetImporter
from ai_student.services.state_engine import StateEngine
from ai_student.services.planner import LearningPlanner
from ai_student.services.trajectory import TrajectoryService
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent


class V61CoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "typlore.db"
        self.store = TyploreStore(self.db_path)

    def tearDown(self):
        self.store.close()
        self.tempdir.cleanup()

    def _prepare_student(self):
        self.store.create_student(
            "s1", "测试学生",
            metadata={
                "age": 15.0,
                "current_goal": "学会匀变速直线运动",
                "data_origin": "simulated",
            },
        )
        self.store.upsert_knowledge_point(
            "k1", "物理", "第一章", "加速度", data_origin="simulated"
        )

    def _evidence(self):
        event = LearningEvent(
            student_id="s1",
            timestamp="2026-12-15T08:00:00Z",
            day_index=1,
            session_id="s",
            event_type="practice",
            subject="物理",
            knowledge_id="k1",
            action="练习",
            input={"question": "q"},
            observation={"outcome": "incorrect"},
            evidence_source="test",
            data_origin="simulated",
        )
        assessment = AssessmentRecord(
            student_id="s1",
            knowledge_id="k1",
            timestamp="2026-12-15T08:00:00Z",
            outcome="incorrect",
            score=0.0,
            max_score=1.0,
            evidence={"error_type": "concept"},
            data_origin="simulated",
            model_version="test",
            correctness=False,
            understanding=0.2,
            application=0.1,
            transfer=0.0,
            difficulty=0.4,
            hints_used=1,
            attempts=1,
        )
        return event, assessment

    def test_state_engine_creates_complete_transition_chain(self):
        self._prepare_student()
        event, assessment = self._evidence()
        result = StateEngine(self.store).record_learning("s1", event, assessment)
        self.assertTrue(result["transition_id"])
        self.assertTrue(result["snapshot_id"])
        snapshots = self.store.query_snapshots("s1")
        self.assertGreaterEqual(len(snapshots), 2)
        states = self.store.get_knowledge_states("s1")
        self.assertEqual(states[0].attempts, 1)
        self.assertGreater(states[0].forgetting_level, 0.0)

    def test_failed_assessment_rolls_back_orphan_event(self):
        self._prepare_student()
        event, assessment = self._evidence()
        with mock.patch.object(
            self.store,
            "record_assessment",
            side_effect=RuntimeError("injected assessment failure"),
        ):
            with self.assertRaises(RuntimeError):
                StateEngine(self.store).record_learning("s1", event, assessment)
        self.assertEqual(self.store.query_events("s1"), [])
        self.assertEqual(self.store.query_assessments("s1"), [])
        self.assertEqual(self.store.query_snapshots("s1"), [])

    def test_recompute_is_deterministic_and_does_not_double_count(self):
        self._prepare_student()
        event, assessment = self._evidence()
        StateEngine(self.store).record_learning("s1", event, assessment)
        engine = StateEngine(self.store)
        first = engine.recompute_state(
            "s1", at="2026-12-15T08:00:00Z", persist_snapshot=False
        )
        second = engine.recompute_state(
            "s1", at="2026-12-15T08:00:00Z", persist_snapshot=False
        )
        self.assertEqual(first["state"], second["state"])
        self.assertEqual(first["state"], second["state"])
        self.assertEqual(first["replayed_events"], 1)
        self.assertEqual(second["replayed_events"], 1)
        self.assertEqual(
            first["state"]["knowledge_state"]["k1"]["mastery"],
            second["state"]["knowledge_state"]["k1"]["mastery"],
        )

    def test_recompute_with_seeded_initial_state_starts_empty(self):
        self._prepare_student()
        self.store.seed_knowledge_state(
            "s1", "k1", mastery=0.4, data_origin="simulated"
        )
        event, assessment = self._evidence()
        StateEngine(self.store).record_learning("s1", event, assessment)
        result = StateEngine(self.store).recompute_state(
            "s1", at="2026-12-15T08:00:00Z", persist_snapshot=False
        )
        # One incorrect assessment from empty baseline: mastery = 0.
        self.assertEqual(result["state"]["knowledge_state"]["k1"]["mastery"], 0.0)

    def test_learning_planner_returns_explainable_actions(self):
        self._prepare_student()
        self.store.seed_knowledge_state(
            "s1", "k1", mastery=0.3, data_origin="simulated"
        )
        actions = LearningPlanner(self.store).plan("s1")
        self.assertTrue(actions)
        self.assertIn("action", actions[0])
        self.assertIn("expected_effect", actions[0])
        self.assertIn("evaluation", actions[0])
        self.assertIn("update_basis", actions[0])

    def test_trajectory_can_reconstruct_and_compare(self):
        self._prepare_student()
        event, assessment = self._evidence()
        StateEngine(self.store).record_learning("s1", event, assessment)
        event2 = LearningEvent(
            student_id="s1",
            timestamp="2026-12-16T08:00:00Z",
            day_index=2,
            session_id="s",
            event_type="practice",
            subject="物理",
            knowledge_id="k1",
            action="练习",
            input={"question": "q2"},
            observation={"outcome": "correct"},
            evidence_source="test",
            data_origin="simulated",
        )
        assessment2 = AssessmentRecord(
            student_id="s1",
            knowledge_id="k1",
            timestamp="2026-12-16T08:00:00Z",
            outcome="correct",
            score=1.0,
            max_score=1.0,
            evidence={"error_type": ""},
            data_origin="simulated",
            model_version="test",
            correctness=True,
        )
        StateEngine(self.store).record_learning("s1", event2, assessment2)
        service = TrajectoryService(self.store)
        timeline = service.timeline("s1")
        self.assertEqual(len(timeline["events"]), 2)
        state = service.state_at("s1", "2026-12-15T08:00:00Z")["state"]
        self.assertEqual(state["student_id"], "s1")
        progression = service.knowledge_progression("s1", "k1")
        self.assertTrue(progression)
        compare = service.compare(
            "s1",
            "2026-12-15T08:00:00Z",
            "2026-12-16T08:00:01Z",
        )
        self.assertTrue(compare["differences"])

    def test_multimodal_dataset_import_uses_single_state_path(self):
        dataset = Path(self.tempdir.name) / "students.jsonl"
        dataset.write_text(
            json.dumps(
                {
                    "student_id": "sim-1",
                    "subject": "物理",
                    "topic": "加速度",
                    "outcome": "correct",
                    "day_index": 1,
                    "timestamp": "2026-12-15T08:00:00Z",
                    "modalities": ["text", "video"],
                    "media_paths": ["clip.mp4"],
                    "evidence": {"attention": 0.8},
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        report = MultimodalDatasetImporter(self.store).import_dataset(dataset)
        self.assertEqual(report["imported_events"], 1)
        self.assertEqual(report["state_transitions"], 1)
        self.assertEqual(
            self.store.get_event_origin_counts("sim-1")["simulated"], 1
        )
        event = self.store.query_events("sim-1")[0]
        self.assertEqual(event.observation["modalities"], ["text", "video"])

    def test_content_ingestor_reads_text_and_registers_media(self):
        root = Path(self.tempdir.name)
        text_file = root / "lesson.txt"
        text_file.write_text(
            "这是统一内容输入接口的一段教材内容，长度足够用于解析测试。",
            encoding="utf-8",
        )
        media_file = root / "lesson.mp4"
        media_file.write_bytes(b"not-a-real-video")
        text_doc = ContentIngestor().inspect(text_file)
        self.assertEqual(text_doc.kind, "text")
        self.assertIn("统一内容输入接口", text_doc.text)
        media_doc = ContentIngestor().inspect(media_file)
        self.assertEqual(media_doc.pending_modalities, ["video"])

    def test_three_students_produce_different_trajectories(self):
        report = UniformAccelerationExperiment(self.store, seed=7).run()
        students = report["students"]
        self.assertEqual(len(students), 3)
        gains = {profile: item["metrics"]["mastery_gain"] for profile, item in students.items()}
        self.assertEqual(len(set(gains.values())), 3)
        self.assertTrue(report["conclusion"]["different_inferred_blockers"])
        self.assertTrue(report["conclusion"]["different_trajectories"])
        for item in students.values():
            self.assertEqual(item["data_origin"], "simulated")
            self.assertIn("inferred_blockers", item)
            self.assertIn("selected_actions", item)
            self.assertIn("delayed_review", item)
        for item in students.values():
            self.assertEqual(
                self.store.query_snapshots(item["student_id"])[-1].source,
                "state_transition",
            )


if __name__ == "__main__":
    unittest.main()
