"""Repeatable three-student experiment for 匀变速直线运动.

The experiment proves only that different initial states produce different
trajectories inside the simulator.  It does not prove real-world learning
effectiveness.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple
from uuid import uuid4

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, utc_now


SUBJECT = "物理"
CHAPTER = "必修一·匀变速直线运动"

KNOWLEDGE_POINTS = {
    "K-ACC-CONCEPT": {
        "name": "加速度概念",
        "difficulty": 0.35,
        "prerequisites": [],
    },
    "K-FORMULA": {
        "name": "匀变速运动公式",
        "difficulty": 0.55,
        "prerequisites": ["K-ACC-CONCEPT"],
    },
    "K-GRAPH": {
        "name": "v-t图像分析",
        "difficulty": 0.60,
        "prerequisites": ["K-ACC-CONCEPT"],
    },
    "K-TRANSFER": {
        "name": "追及相遇问题",
        "difficulty": 0.75,
        "prerequisites": ["K-FORMULA", "K-GRAPH"],
    },
}

STUDENTS = {
    "A": {
        "display_name": "学生A·数学基础好",
        "initial": {
            "K-ACC-CONCEPT": 0.20,
            "K-FORMULA": 0.45,
            "K-GRAPH": 0.40,
            "K-TRANSFER": 0.15,
        },
        "cognitive": {"attention": 0.82, "fatigue": 0.18, "motivation": 0.70},
        "blocker_hint": "加速度方向理解弱",
    },
    "B": {
        "display_name": "学生B·公式推导弱",
        "initial": {
            "K-ACC-CONCEPT": 0.50,
            "K-FORMULA": 0.15,
            "K-GRAPH": 0.35,
            "K-TRANSFER": 0.10,
        },
        "cognitive": {"attention": 0.75, "fatigue": 0.25, "motivation": 0.65},
        "blocker_hint": "公式推导与计算弱",
    },
    "C": {
        "display_name": "学生C·图像分析弱",
        "initial": {
            "K-ACC-CONCEPT": 0.55,
            "K-FORMULA": 0.45,
            "K-GRAPH": 0.10,
            "K-TRANSFER": 0.20,
        },
        "cognitive": {"attention": 0.70, "fatigue": 0.20, "motivation": 0.72},
        "blocker_hint": "v-t图像读图弱",
    },
}


def _ts(day: int, hour: int = 8) -> str:
    base = datetime(2026, 9, 1, hour, 0, 0, tzinfo=timezone.utc)
    value = base + timedelta(days=day)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _outcome_for(knowledge_id: str, profile: str, step: int) -> str:
    weak = {
        "A": "K-ACC-CONCEPT",
        "B": "K-FORMULA",
        "C": "K-GRAPH",
    }[profile]
    if knowledge_id == weak and step < 3:
        return "incorrect"
    if step == 2 and knowledge_id in ("K-FORMULA", "K-GRAPH", "K-TRANSFER"):
        return "partial"
    return "correct"


class UniformAccelerationExperiment:
    def __init__(self, store: TyploreStore, seed: int = 7) -> None:
        self.store = store
        self.seed = seed
        self.run_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid4().hex[:6]
        self.engine = StateEngine(store)

    def student_id(self, profile: str) -> str:
        return "exp-" + profile + "-" + self.run_id

    def _prepare_student(self, profile: str, day: int = 0) -> None:
        spec = STUDENTS[profile]
        student_id = self.student_id(profile)
        if self.store.get_student(student_id) is None:
            self.store.create_student(
                student_id,
                spec["display_name"],
                metadata={
                    "age": 15.0,
                    "current_goal": "理解并应用匀变速直线运动",
                    "cognitive_state": {
                        **spec["cognitive"],
                        "confusion": 0.35,
                        "source": "simulated",
                        "algorithm_version": "experiment-profile/1",
                    },
                    "memory_state": {
                        "known_blockers": [
                            {
                                "text": spec["blocker_hint"],
                                "source": "simulated",
                            }
                        ]
                    },
                    "data_origin": "simulated",
                },
                timestamp=_ts(day),
            )
        for knowledge_id, point in KNOWLEDGE_POINTS.items():
            self.store.upsert_knowledge_point(
                knowledge_id=knowledge_id,
                subject=SUBJECT,
                chapter=CHAPTER,
                name=point["name"],
                description=point["name"],
                difficulty=point["difficulty"],
                prerequisites=point["prerequisites"],
                data_origin="simulated",
                timestamp=_ts(day),
            )
            self.store.seed_knowledge_state(
                student_id=student_id,
                knowledge_id=knowledge_id,
                mastery=spec["initial"][knowledge_id],
                confidence=0.65,
                data_origin="simulated",
                timestamp=_ts(day),
                understanding=spec["initial"][knowledge_id] * 0.8,
                application=spec["initial"][knowledge_id] * 0.6,
                transfer=spec["initial"][knowledge_id] * 0.4,
            )
        self.engine.ensure_state(student_id, _ts(day))

    def _practice(
        self,
        profile: str,
        knowledge_id: str,
        day: int,
        step: int,
        action: str,
    ) -> Dict[str, Any]:
        student_id = self.student_id(profile)
        point = KNOWLEDGE_POINTS[knowledge_id]
        outcome = _outcome_for(knowledge_id, profile, step)
        score = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}[outcome]
        event = LearningEvent(
            student_id=student_id,
            timestamp=_ts(day),
            day_index=day,
            session_id=self.run_id,
            event_type="practice",
            subject=SUBJECT,
            knowledge_id=knowledge_id,
            action=action,
            input={
                "profile": profile,
                "step": step,
                "seed": self.seed,
                "question": point["name"] + "·模拟题",
            },
            observation={
                "outcome": outcome,
                "profile": profile,
                "blocker": STUDENTS[profile]["blocker_hint"],
            },
            evidence_source="uniform_acceleration_experiment",
            data_origin="simulated",
            duration_seconds=20.0,
            data_source="simulated_experiment",
        )
        assessment = AssessmentRecord(
            student_id=student_id,
            knowledge_id=knowledge_id,
            timestamp=_ts(day),
            outcome=outcome,
            score=score,
            max_score=1.0,
            evidence={
                "profile": profile,
                "step": step,
                "difficulty": point["difficulty"],
                "understanding": 0.25 + 0.75 * score,
                "application": 0.20 + 0.75 * score,
                "transfer": 0.10 + 0.60 * score if step >= 2 else 0.0,
                "blocker": STUDENTS[profile]["blocker_hint"],
            },
            data_origin="simulated",
            model_version="experiment-rules/1",
            correctness=outcome == "correct",
            understanding=0.25 + 0.75 * score,
            application=0.20 + 0.75 * score,
            transfer=0.10 + 0.60 * score if step >= 2 else 0.0,
            difficulty=point["difficulty"],
            hints_used=1 if outcome == "incorrect" else 0,
            attempts=1,
        )
        return self.engine.record_learning(
            student_id,
            event,
            assessment,
            confidence=0.9,
            update_method="experiment-fixed-sequence",
        )

    def run(self) -> Dict[str, Any]:
        for profile in STUDENTS:
            self._prepare_student(profile)
        sequence = [
            ("K-ACC-CONCEPT", 1, "概念学习"),
            ("K-FORMULA", 2, "公式推导"),
            ("K-GRAPH", 3, "图像分析"),
            ("K-FORMULA", 4, "公式应用"),
            ("K-GRAPH", 5, "图像迁移"),
            ("K-TRANSFER", 6, "追及相遇"),
        ]
        per_student: Dict[str, Any] = {}
        for profile in STUDENTS:
            steps = []
            for index, (knowledge_id, day, action) in enumerate(sequence, start=1):
                steps.append(self._practice(profile, knowledge_id, day, index, action))
            # Delayed review / retention probe.
            final_day = 13
            review = self._practice(profile, "K-TRANSFER", final_day, 7, "延迟复测")
            states = self.store.get_knowledge_states(self.student_id(profile))
            mastery = {
                state.knowledge_id: state.mastery for state in states
            }
            initial = STUDENTS[profile]["initial"]
            metrics = {
                "initial_mastery": sum(initial.values()) / len(initial),
                "final_mastery": sum(mastery.values()) / max(1, len(mastery)),
                "transfer_mastery": mastery.get("K-TRANSFER", 0.0),
                "retention_after_delay": review["after_state"]["knowledge_state"][
                    "K-TRANSFER"
                ]["mastery"],
                "correct_rate": sum(
                    1
                    for item in steps + [review]
                    if item["after_state"]["knowledge_state"].get(
                        "K-TRANSFER", {}
                    ).get("mastery", 0)
                    >= 0.5
                )
                / float(len(steps) + 1),
                "blocker": STUDENTS[profile]["blocker_hint"],
            }
            metrics["mastery_gain"] = round(
                metrics["final_mastery"] - metrics["initial_mastery"], 4
            )
            trajectory = [
                item["after_state"]["knowledge_state"][knowledge_id]["mastery"]
                for item, (knowledge_id, _day, _action) in zip(steps, sequence)
            ]
            per_student[profile] = {
                "student_id": self.student_id(profile),
                "display_name": STUDENTS[profile]["display_name"],
                "metrics": metrics,
                "transitions": [item["transition_id"] for item in steps],
                "trajectory": trajectory,
            }
        return {
            "experiment": "匀变速直线运动三学生对照",
            "run_id": self.run_id,
            "seed": self.seed,
            "data_origin": "simulated",
            "students": per_student,
            "conclusion": {
                "different_initial_states": True,
                "different_blockers": list(
                    {item["metrics"]["blocker"] for item in per_student.values()}
                ),
                "different_trajectories": (
                    len(
                        {
                            tuple(
                                round(v, 4)
                                for v in item["metrics"].values()
                                if isinstance(v, (int, float))
                            )
                            for item in per_student.values()
                        }
                    )
                    > 1
                ),
                "limitation": "模拟环境内有效，不等同真实学生学习效果",
            },
        }
