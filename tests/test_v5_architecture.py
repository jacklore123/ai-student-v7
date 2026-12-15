import tempfile
import unittest
from pathlib import Path

from ai_student_v5.application import LearningApplication
from ai_student_v5.domain import LearningEvent, StudentProfile
from ai_student_v5.providers import ProviderConfig
from ai_student_v5.runtime import RuntimeFacade
from ai_student_v5.storage import JsonlLearningEventStore


class ArchitectureTests(unittest.TestCase):
    def test_profile_validation(self):
        with self.assertRaises(ValueError):
            StudentProfile("", "name").validate()

    def test_event_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlLearningEventStore(Path(tmp) / "events.jsonl")
            app = LearningApplication(store)
            profile = StudentProfile("s1", "测试学生", "高中一年级", "物理")
            app.start_session(profile)
            app.record_learning(
                "s1", "匀变速直线运动", "例题演练", "correct",
                before_mastery=0.2, after_mastery=0.35,
            )
            app.end_session("s1", "完成一次学习闭环")
            events = list(store.load())
            self.assertEqual([e.kind for e in events], [
                "session_started", "learning_recorded", "session_finished"
            ])
            self.assertEqual(events[1].payload["after_mastery"], 0.35)

    def test_invalid_jsonl_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text("{bad json}\n", encoding="utf-8")
            store = JsonlLearningEventStore(path)
            with self.assertRaises(ValueError):
                list(store.load())

    def test_provider_key_redaction(self):
        config = ProviderConfig("demo", "https://example.test/v1", "model", "secret")
        self.assertEqual(config.redacted()["api_key"], "***")

    def test_runtime_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = RuntimeFacade(Path(tmp))
            runtime.bootstrap()
            self.assertEqual(runtime.summary()["events"], 1)


if __name__ == "__main__":
    unittest.main()
