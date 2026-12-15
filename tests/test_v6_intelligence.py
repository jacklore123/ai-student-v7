import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ai_student.analytics.engine import LearningAnalytics
from ai_student.cli import main as cli_main
from ai_student.importers.legacy_vault import V5VaultImporter
from ai_student.intelligence.mentor import (
    MentorConfig,
    MentorService,
    MentorUnavailable,
    default_transport,
)
from ai_student.integration.legacy_bridge import LegacyV6Bridge
from ai_student.services.learning_service import LearningService
from ai_student.storage.database import DATABASE_SCHEMA_VERSION, TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent

NOW = "2026-12-14T08:00:00Z"


def legacy_utc(value):
    parsed = datetime.fromisoformat(value)
    return (
        parsed.astimezone()
        .astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def make_vault(root: Path):
    dataset = root / "数据集"
    dataset.mkdir(parents=True)
    episodes = [
        {
            "episode_id": "ep-001",
            "day": 2,
            "subject": "物理",
            "chapter": "第一章",
            "skill": "匀变速直线运动",
            "before_mastery": 0.2,
            "after_mastery": 0.3,
            "learning_action": "liti",
            "learning_material": "例题演练",
            "question": "一物体做匀加速直线运动……",
            "correct": True,
            "retry": False,
            "retry_correct": False,
            "error_type": "",
            "misconception": "",
            "correction": "",
            "attention": 0.8,
            "fatigue": 0.2,
            "motivation": 0.7,
            "retention": 0.9,
            "timestamp": "2026-12-01 08:00:00",
        },
        {
            "episode_id": "ep-002",
            "day": 3,
            "subject": "物理",
            "chapter": "第一章",
            "skill": "匀变速直线运动",
            "before_mastery": 0.3,
            "after_mastery": 0.34,
            "learning_action": "fansi",
            "learning_material": "反思总结",
            "question": "再练一题",
            "correct": False,
            "retry": True,
            "retry_correct": False,
            "error_type": "calc",
            "misconception": "漏写单位",
            "correction": "逐行验算",
            "attention": 0.6,
            "fatigue": 0.4,
            "motivation": 0.6,
            "retention": 0.8,
            "timestamp": "2026-12-02 08:00:00",
        },
    ]
    with (dataset / "learning_episodes.jsonl").open("w", encoding="utf-8") as handle:
        handle.write("{bad json}\n")
        for episode in episodes:
            handle.write(json.dumps(episode, ensure_ascii=False) + "\n")
    (dataset / "skill_states.json").write_text(
        json.dumps(
            {
                "物理::匀变速直线运动": {
                    "skill_id": "物理::匀变速直线运动",
                    "skill_name": "匀变速直线运动",
                    "subject": "物理",
                    "chapter": "第一章",
                    "mastery": 0.28,
                    "confidence": 0.6,
                    "attempts": 5,
                    "correct_count": 2,
                    "error_count": 3,
                    "last_seen": 3,
                    "forgetting_rate": 0.02,
                    "misconception_count": 3,
                    "successful_retry_count": 1,
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (dataset / "errors.jsonl").write_text(
        json.dumps({"skill": "物理::匀变速直线运动", "error_type": "calc", "count": 3},
                   ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (dataset / "level_rating.json").write_text(
        json.dumps({"rank": 10, "realm_name": "立榜境"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return root


class V6IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.db_path = self.root / "typlore.db"
        self.store = TyploreStore(self.db_path)
        self.store.create_student("s1", "测试学生")
        self.store.upsert_knowledge_point(
            "k1",
            "物理",
            "第一章",
            "匀变速直线运动",
            data_origin="self_reported",
        )
        self.service = LearningService(self.store, now_factory=lambda: NOW)
        self.mentor = MentorService(self.store, now_factory=lambda: NOW)

    def tearDown(self):
        self.store.close()
        self.tempdir.cleanup()

    def _event(self, event_id="e1", origin="self_reported", timestamp="2026-12-10T08:00:00Z"):
        return LearningEvent(
            event_id=event_id,
            student_id="s1",
            timestamp=timestamp,
            day_index=1,
            session_id="test-session",
            event_type="practice",
            subject="物理",
            knowledge_id="k1",
            action="练习",
            input={"question": "q"},
            observation={"correct": True},
            evidence_source="unit-test",
            data_origin=origin,
        )

    def _assessment(self, event_id="e1", outcome="incorrect", timestamp="2026-12-10T08:00:00Z",
                    score=0.0, origin="self_reported", evidence=None):
        return AssessmentRecord(
            student_id="s1",
            knowledge_id="k1",
            event_id=event_id,
            timestamp=timestamp,
            score=score,
            max_score=1.0,
            outcome=outcome,
            evidence=evidence or {"error_type": "calc", "misconception": "漏单位"},
            data_origin=origin,
            model_version="unit-test-model",
        )

    # ------------------------------------------------------------ schema --
    def test_schema_extensions_and_append_only_assessments(self):
        info = self.store.validate_schema()
        self.assertEqual(info["schema_version"], DATABASE_SCHEMA_VERSION)
        self.assertEqual(len(info["tables"]), 8)
        self.assertEqual(len(info["additional_tables"]), 4)
        self.assertEqual(info["total_tables"], 12)
        self._event()
        self.store.write_learning_event(self._event())
        self.store.record_assessment(self._assessment())
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.connection.execute("UPDATE assessments SET outcome = 'correct'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.connection.execute("DELETE FROM assessments")

    def test_v1_database_is_upgraded_to_current_schema(self):
        self.store.close()
        connection = sqlite3.connect(str(self.db_path))
        for table in (
            "knowledge_states",
            "analysis_reports",
            "import_ledger",
            "app_settings",
        ):
            connection.execute("DROP TABLE " + table)
        connection.execute("PRAGMA user_version = 1")
        connection.commit()
        connection.close()
        reopened = TyploreStore(self.db_path)
        try:
            info = reopened.validate_schema()
            self.assertEqual(info["schema_version"], 3)
            self.assertEqual(info["total_tables"], 12)
        finally:
            reopened.close()
        self.store = TyploreStore(self.db_path)

    def test_atomic_rolls_back_nested_writes(self):
        with self.assertRaises(RuntimeError):
            with self.store.atomic():
                self.store.write_learning_event(self._event("rollback"))
                raise RuntimeError("boom")
        self.assertEqual(self.store.query_events("s1"), [])

    # ------------------------------------------------------- projections --
    def test_assessment_updates_knowledge_projection_and_review(self):
        self.store.write_learning_event(self._event())
        self.store.record_assessment(self._assessment())
        state = self.store.get_knowledge_states("s1")[0]
        self.assertEqual(state.attempts, 1)
        self.assertEqual(state.correct_count, 0)
        self.assertEqual(state.mastery, 0.0)
        self.assertEqual(state.next_review_at, "2026-12-11T08:00:00.000Z")

        self.store.record_assessment(
            self._assessment(
                "e1", outcome="correct", timestamp="2026-12-11T08:00:00Z",
                score=1.0, origin="self_reported",
            )
        )
        state = self.store.get_knowledge_states("s1")[0]
        self.assertEqual(state.attempts, 2)
        self.assertEqual(state.correct_count, 1)
        self.assertAlmostEqual(state.mastery, 0.45, places=6)
        self.assertEqual(state.streak, 1)
        snapshot = LearningAnalytics(self.store, now_factory=lambda: "2026-12-14T08:00:00Z").snapshot("s1")
        self.assertEqual(snapshot["metrics"]["due_reviews"], 1)
        self.assertEqual(snapshot["metrics"]["weak_points"], 1)
        self.assertEqual(snapshot["error_patterns"][0]["error_type"], "calc")
        self.assertEqual(snapshot["origin_counts"]["self_reported"], 1)

    def test_manual_record_does_not_blend_into_simulated_knowledge(self):
        self.store.upsert_knowledge_point(
            "sim-kp",
            "数学",
            "第一章",
            "函数",
            data_origin="simulated",
        )
        self.store.seed_knowledge_state(
            "s1", "sim-kp", mastery=0.40, attempts=3, correct_count=1,
            error_count=2, data_origin="simulated",
        )
        result = self.service.record_manual_session(
            "s1", "数学", "函数", outcome="correct",
            data_origin="self_reported", minutes=20, notes="自己做完",
            error_type="", timestamp="2026-12-13T08:00:00Z",
        )
        self.assertNotEqual(result["knowledge_id"], "sim-kp")
        self.assertEqual(result["data_origin"], "self_reported")
        states = {state.knowledge_id: state for state in self.store.get_knowledge_states("s1")}
        self.assertAlmostEqual(states["sim-kp"].mastery, 0.40, places=6)
        self.assertEqual(states["sim-kp"].data_origin, "simulated")
        self.assertEqual(states[result["knowledge_id"]].data_origin, "self_reported")
        events = self.store.query_events("s1")
        self.assertEqual(events[0].data_origin, "self_reported")
        self.assertEqual(events[0].input["minutes"], 20.0)
        with self.assertRaises(ValueError):
            self.service.record_manual_session(
                "s1", "数学", "函数", data_origin="inferred"
            )

    # ---------------------------------------------------------- importer --
    def test_legacy_vault_import_is_loss_aware_and_idempotent(self):
        vault = make_vault(self.root / "vault")
        importer = V5VaultImporter(self.store, now=NOW)
        report = importer.import_vault(vault, "legacy", display_name="旧学生")
        self.assertEqual(report["episodes"]["read"], 3)
        self.assertEqual(report["episodes"]["invalid_lines"], 1)
        self.assertEqual(report["episodes"]["imported_events"], 2)
        self.assertEqual(report["episodes"]["imported_assessments"], 2)
        self.assertEqual(report["skills"]["imported_skills"], 1)
        self.assertTrue(any("无法解析" in item for item in report["warnings"]))

        events = self.store.query_events("legacy")
        self.assertEqual([event.event_id for event in events], ["v5ep-ep-001", "v5ep-ep-002"])
        self.assertTrue(all(event.data_origin == "simulated" for event in events))
        self.assertEqual(events[0].timestamp, legacy_utc("2026-12-01 08:00:00"))
        self.assertEqual(events[1].observation["error_type"], "calc")
        assessments = self.store.query_assessments("legacy")
        self.assertEqual(len(assessments), 2)
        self.assertTrue(all(item.data_origin == "simulated" for item in assessments))
        self.assertEqual(assessments[1].outcome, "incorrect")

        state = self.store.get_knowledge_states("legacy")[0]
        self.assertAlmostEqual(state.mastery, 0.28, places=6)
        self.assertEqual(state.attempts, 5)
        self.assertEqual(state.last_practiced_at, legacy_utc("2026-12-02 08:00:00"))
        expected_last = legacy_utc("2026-12-02 08:00:00")
        expected_next = (
            datetime.fromisoformat(expected_last.replace("Z", "+00:00"))
            + timedelta(days=1)
        ).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        self.assertEqual(state.next_review_at, expected_next)
        snapshots = self.store.query_snapshots("legacy")
        self.assertEqual(snapshots[-1].source, "v5_vault_import")
        self.assertEqual(snapshots[-1].state["legacy_v5"]["level_rating"]["rank"], 10)
        self.assertEqual(len(self.store.list_imports("legacy")), 4)

        second = V5VaultImporter(self.store, now=NOW).import_vault(vault, "legacy")
        self.assertTrue(second["episodes"]["skipped_unchanged"])
        self.assertTrue(second["skills"]["skipped_unchanged"])
        self.assertEqual(len(self.store.query_events("legacy")), 2)

    # ---------------------------------------------------------- analytics --
    def test_offline_report_is_grounded_and_persisted(self):
        self.store.write_learning_event(self._event())
        self.store.record_assessment(self._assessment())
        result = self.mentor.offline_diagnose("s1")
        self.assertTrue(result.persisted)
        self.assertEqual(result.report.kind, "offline_diagnosis")
        self.assertEqual(result.report.data_origin, "inferred")
        self.assertIn("数据边界", result.markdown)
        self.assertIn("离线规则引擎", result.markdown)
        reports = self.store.list_analysis_reports("s1")
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["evidence_hash"], result.evidence_hash)

        self.store.create_student("empty", "空学生")
        empty = self.mentor.offline_diagnose("empty")
        self.assertIn("还没有学习事件", empty.report.summary)
        self.assertEqual(empty.report.confidence, 0.20)

    def test_ai_report_is_structured_validated_and_hides_key(self):
        self.store.write_learning_event(self._event())
        self.store.record_assessment(self._assessment())
        captured = {}

        def transport(config, messages):
            captured["messages"] = json.dumps(messages, ensure_ascii=False)
            captured["config"] = config
            return json.dumps(
                {
                    "summary": "基于自述证据，计算错误需要专项纠正。",
                    "strengths": ["已经建立记录"],
                    "risks": ["计算错误"],
                    "next_actions": [
                        {"title": "复习匀变速直线运动", "reason": "复习到期", "target": "匀变速直线运动"}
                    ],
                    "socratic_questions": ["你如何检查单位？"],
                    "parent_advice": ["先让孩子复述步骤"],
                    "limitations": [],
                    "confidence": 0.99,
                },
                ensure_ascii=False,
            )

        config = MentorConfig(
            provider="deepseek",
            base_url="https://api.example.invalid/v1",
            model="test-model",
            api_key="super-secret-key",
        )
        service = MentorService(
            self.store, transport=transport, now_factory=lambda: NOW
        )
        result = service.diagnose("s1", config)
        self.assertEqual(result.report.kind, "ai_diagnosis")
        self.assertEqual(result.report.data_origin, "inferred")
        self.assertEqual(result.report.confidence, 0.90)
        self.assertEqual(result.report.model_version, "deepseek:test-model")
        self.assertNotIn("super-secret-key", captured["messages"])
        serialized = json.dumps(self.store.list_analysis_reports("s1"), ensure_ascii=False)
        self.assertNotIn("super-secret-key", serialized)
        self.assertTrue(result.persisted)
        reports = self.store.list_analysis_reports("s1")
        self.assertEqual(reports[0]["model_version"], "deepseek:test-model")
        self.assertEqual(reports[0]["evidence_hash"], result.evidence_hash)

    def test_ai_invalid_response_or_transport_failure_raises_and_saves_nothing(self):
        config = MentorConfig(
            provider="remote", base_url="https://api.example.invalid/v1", model="m"
        )
        bad_json = MentorService(
            self.store, transport=lambda c, m: "不是 JSON", now_factory=lambda: NOW
        )
        with self.assertRaises(MentorUnavailable):
            bad_json.diagnose("s1", config)
        self.assertEqual(self.store.list_analysis_reports("s1"), [])

        def failing(config, messages):
            raise MentorUnavailable("网络不可用")

        failing_service = MentorService(
            self.store, transport=failing, now_factory=lambda: NOW
        )
        with self.assertRaises(MentorUnavailable):
            failing_service.diagnose("s1", config)
        self.assertEqual(self.store.list_analysis_reports("s1"), [])

    def test_default_transport_builds_openai_and_ollama_requests(self):
        captured = {}

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self.payload).encode("utf-8")

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.headers)
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return Response({"choices": [{"message": {"content": "{}"}}]})

        config = MentorConfig(
            provider="remote",
            base_url="https://api.example.invalid/v1",
            model="demo",
            api_key="secret",
        )
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertEqual(default_transport(config, [{"role": "user", "content": "hi"}]), "{}")
        self.assertEqual(captured["url"], "https://api.example.invalid/v1/chat/completions")
        self.assertEqual(captured["headers"].get("Authorization"), "Bearer secret")
        self.assertNotIn("secret", json.dumps(captured["body"]))

        local = MentorConfig(
            provider="ollama", base_url="http://127.0.0.1:11434", model="local-model"
        )
        captured.clear()
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            default_transport(local, [{"role": "user", "content": "hi"}])
        self.assertEqual(captured["url"], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(captured["body"]["model"], "local-model")
        self.assertNotIn("Authorization", captured["headers"])

    # ------------------------------------------------------------ bridge --
    def test_bridge_shadow_sync_is_idempotent_and_never_real(self):
        class FakeEpisode:
            def __init__(self, data):
                self.data = data
                self.episode_id = data["episode_id"]

            def to_dict(self):
                return dict(self.data)

        class FakeSkill:
            def __init__(self, data):
                self.data = data

            def to_dict(self):
                return dict(self.data)

        class Student:
            dims = {"PER": 0.2}
            attention = 0.8
            fatigue = 0.1
            retention = 0.9

        class Engine:
            student_name = "影子学生"
            student = Student()
            episodes = [
                FakeEpisode(
                    {
                        "episode_id": "shadow-1",
                        "day": 7,
                        "subject": "物理",
                        "chapter": "力学",
                        "skill": "受力分析",
                        "before_mastery": 0.1,
                        "after_mastery": 0.2,
                        "learning_action": "liti",
                        "learning_material": "例题",
                        "question": "q",
                        "correct": True,
                        "retry": False,
                        "retry_correct": False,
                        "error_type": "",
                        "misconception": "",
                        "correction": "",
                        "attention": 0.8,
                        "fatigue": 0.1,
                        "motivation": 0.7,
                        "retention": 0.9,
                        "timestamp": "2026-12-05 08:00:00",
                    }
                )
            ]
            skills = {
                "物理::受力分析": FakeSkill(
                    {
                        "skill_id": "物理::受力分析",
                        "skill_name": "受力分析",
                        "subject": "物理",
                        "chapter": "力学",
                        "mastery": 0.2,
                        "confidence": 0.6,
                        "attempts": 2,
                        "correct_count": 1,
                        "error_count": 1,
                        "last_seen": 7,
                        "forgetting_rate": 0.02,
                    }
                )
            }
            sim_day = 7
            real_day = 2000

            def level_rating(self):
                return {"rank": 33}

            def current_topic(self):
                return "物理", "受力分析", 0.1

            def grade_label(self):
                return "小学一年级"

        store = TyploreStore(self.root / "bridge.db")
        try:
            bridge = LegacyV6Bridge(
                store, student_id="shadow", now_factory=lambda: NOW
            )
            report = bridge.initialize(import_vault=False)
            self.assertIsNone(report)
            stats = bridge.sync_engine(Engine(), take_snapshot=True)
            self.assertEqual(stats["new_events"], 1)
            self.assertEqual(stats["new_assessments"], 1)
            self.assertEqual(stats["updated_skills"], 1)
            self.assertTrue(stats["snapshot_id"])
            events = store.query_events("shadow")
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].data_origin, "simulated")
            self.assertEqual(events[0].event_id, "v5ep-shadow-1")
            self.assertEqual(store.get_student("shadow").display_name, "影子学生")
            state = store.get_knowledge_states("shadow")[0]
            self.assertAlmostEqual(state.mastery, 0.2, places=6)
            again = bridge.sync_engine(Engine())
            self.assertEqual(again["new_events"], 0)
            self.assertEqual(len(store.query_events("shadow")), 1)
            snap = store.query_snapshots("shadow")[-1]
            self.assertEqual(snap.source, "v5_engine_shadow")
            self.assertEqual(snap.state["data_origin"], "simulated")
        finally:
            store.close()

    # --------------------------------------------------------------- CLI --
    def test_cli_import_report_and_manual_record(self):
        vault = make_vault(self.root / "cli-vault")
        cli_db = self.root / "cli.db"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli_main(
                [
                    "--db", str(cli_db), "import-vault", str(vault),
                    "--student-id", "cli-stu", "--name", "命令行学生",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["episodes"]["imported_events"], 2)

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli_main(
                [
                    "--db", str(cli_db), "record", "--student-id", "cli-stu",
                    "--subject", "物理", "--topic", "匀变速直线运动",
                    "--outcome", "correct", "--minutes", "15", "--notes", "CLI记录",
                ]
            )
        self.assertEqual(code, 0)
        record = json.loads(output.getvalue())
        self.assertEqual(record["data_origin"], "self_reported")

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli_main(
                [
                    "--db", str(cli_db), "report", "--student-id", "cli-stu",
                    "--at", NOW, "--json",
                ]
            )
        self.assertEqual(code, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["kind"], "offline_diagnosis")
        self.assertTrue(report["report_id"])
        check = TyploreStore(cli_db)
        try:
            self.assertEqual(len(check.list_analysis_reports("cli-stu")), 1)
            self.assertEqual(len(check.query_events("cli-stu")), 3)
        finally:
            check.close()


if __name__ == "__main__":
    unittest.main()
