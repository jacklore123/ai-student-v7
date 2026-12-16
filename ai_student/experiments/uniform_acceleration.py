"""Repeatable three-student experiment for 匀变速直线运动.

The experiment proves only that different initial states produce different
trajectories inside the simulator.  Blockers are inferred from observed
assessment evidence, not read from a preset ``blocker_hint``.  All generated
data are explicitly ``simulated``.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple
from uuid import uuid4

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent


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
        "initial_hypothesis": "加速度方向理解弱",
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
        "initial_hypothesis": "公式推导与计算弱",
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
        "initial_hypothesis": "v-t图像读图弱",
    },
}


def _ts(day: int, hour: int = 8) -> str:
    base = datetime(2026, 9, 1, hour, 0, 0, tzinfo=timezone.utc)
    return (
        (base + timedelta(days=day))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


class UniformAccelerationExperiment:
    """Fixed goal, different initial states, evidence-derived routes."""

    def __init__(self, store: TyploreStore, seed: int = 7) -> None:
        self.store = store
        self.seed = int(seed)
        self.run_id = (
            datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            + "-"
            + uuid4().hex[:6]
        )
        self.engine = StateEngine(store)

    def student_id(self, profile: str) -> str:
        return "exp-" + profile + "-" + self.run_id

    def _prepare_student(self, profile: str) -> None:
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
                        "algorithm_version": "experiment-profile/2",
                    },
                    "memory_state": {
                        "initial_hypothesis": spec["initial_hypothesis"],
                    },
                    "data_origin": "simulated",
                },
                timestamp=_ts(0),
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
                timestamp=_ts(0),
            )
            self.store.seed_knowledge_state(
                student_id=student_id,
                knowledge_id=knowledge_id,
                mastery=spec["initial"][knowledge_id],
                confidence=0.65,
                data_origin="simulated",
                timestamp=_ts(0),
                understanding=spec["initial"][knowledge_id] * 0.8,
                application=spec["initial"][knowledge_id] * 0.6,
                transfer=spec["initial"][knowledge_id] * 0.4,
            )
        self.engine.ensure_state(student_id, _ts(0))

    def _outcome(self, rng: random.Random, profile: str, knowledge_id: str, step: int) -> str:
        initial = STUDENTS[profile]["initial"][knowledge_id]
        difficulty = KNOWLEDGE_POINTS[knowledge_id]["difficulty"]
        practice_effect = min(0.20, step * 0.025)
        chance = _clamp(initial + 0.35 - difficulty * 0.35 + practice_effect)
        if rng.random() < chance:
            return "correct"
        if rng.random() < 0.25:
            return "partial"
        return "incorrect"

    def _practice(
        self,
        profile: str,
        knowledge_id: str,
        day: int,
        step: int,
        action: str,
        rng: random.Random,
        delayed: bool = False,
    ) -> Dict[str, Any]:
        student_id = self.student_id(profile)
        point = KNOWLEDGE_POINTS[knowledge_id]
        outcome = self._outcome(rng, profile, knowledge_id, step)
        score = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}[outcome]
        evidence = {
            "profile": profile,
            "step": step,
            "delayed": delayed,
            "difficulty": point["difficulty"],
            "understanding": 0.2 + 0.8 * score,
            "application": 0.1 + 0.8 * score,
            "transfer": 0.0 if step < 2 else 0.1 + 0.6 * score,
            "error_type": "concept" if outcome == "incorrect" else "",
        }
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
                "delayed": delayed,
            },
            observation={"outcome": outcome},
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
            evidence=evidence,
            data_origin="simulated",
            model_version="experiment-rules/2",
            correctness=outcome == "correct",
            understanding=evidence["understanding"],
            application=evidence["application"],
            transfer=evidence["transfer"],
            difficulty=point["difficulty"],
            hints_used=1 if outcome == "incorrect" else 0,
            attempts=1,
        )
        result = self.engine.record_learning(
            student_id,
            event,
            assessment,
            confidence=0.9,
            update_method="experiment-evidence-route/2",
        )
        return {**result, "outcome": outcome, "knowledge_id": knowledge_id}

    def _infer_blockers(
        self,
        student_id: str,
        practices: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        errors: Dict[str, List[str]] = {}
        for item in practices:
            if item["outcome"] in ("incorrect", "partial"):
                errors.setdefault(item["knowledge_id"], []).append(item["outcome"])
        ranked = sorted(
            errors.items(),
            key=lambda pair: (-len(pair[1]), pair[0]),
        )
        blockers = []
        for knowledge_id, outcomes in ranked[:2]:
            point = KNOWLEDGE_POINTS[knowledge_id]
            blockers.append(
                {
                    "knowledge_id": knowledge_id,
                    "name": point["name"],
                    "observed_errors": len(outcomes),
                    "error_outcomes": outcomes,
                    "inference": "由模拟答题证据识别出的薄弱知识点",
                    "data_origin": "simulated",
                }
            )
        return blockers

    def _choose_actions(
        self,
        blockers: List[Dict[str, Any]],
        rng: random.Random,
    ) -> List[Dict[str, Any]]:
        actions: List[Dict[str, Any]] = []
        if not blockers:
            return [{"action": "推进新知", "target": "下一知识点", "reason": "无薄弱点"}]
        for index, blocker in enumerate(blockers):
            kind = ("专项重学", "变式练习", "迁移练习")[index % 3]
            actions.append(
                {
                    "action": kind,
                    "target": blocker["knowledge_id"],
                    "name": blocker["name"],
                    "reason": "薄弱点 " + blocker["name"],
                }
            )
        rng.shuffle(actions)
        return actions

    def run(self) -> Dict[str, Any]:
        for profile in STUDENTS:
            self._prepare_student(profile)

        return self.run_strategy("rule")

    def run_strategy(self, strategy: str = "rule") -> Dict[str, Any]:
        if strategy not in ("fixed", "random", "rule", "search"):
            raise ValueError("unsupported strategy: " + strategy)
        for profile in STUDENTS:
            self._prepare_student(profile)

        fixed_sequence = [
            ("K-ACC-CONCEPT", 1, "概念学习"),
            ("K-FORMULA", 2, "公式推导"),
            ("K-GRAPH", 3, "图像分析"),
            ("K-FORMULA", 4, "公式应用"),
            ("K-GRAPH", 5, "图像迁移"),
            ("K-TRANSFER", 6, "追及相遇"),
        ]
        per_student: Dict[str, Any] = {}
        for profile_index, profile in enumerate(STUDENTS):
            student_id = self.student_id(profile)
            rng = random.Random(self.seed * 1000 + profile_index)
            base_sequence = self._sequence_for(strategy, profile, rng, fixed_sequence)
            practices: List[Dict[str, Any]] = []
            for index, (knowledge_id, day, action) in enumerate(base_sequence, start=1):
                practices.append(
                    self._practice(profile, knowledge_id, day, index, action, rng)
                )

            blockers = self._infer_blockers(student_id, practices)
            selected_actions = self._choose_actions(blockers, random.Random(self.seed + profile_index))

            delayed_day = 13
            before_delay = next(
                item
                for item in practices
                if item["knowledge_id"] == "K-TRANSFER"
            )["after_state"]["knowledge_state"]["K-TRANSFER"]["mastery"]
            delayed = self._practice(
                profile,
                "K-TRANSFER",
                delayed_day,
                7,
                "延迟复测",
                rng,
                delayed=True,
            )
            after_delay = delayed["after_state"]["knowledge_state"]["K-TRANSFER"]["mastery"]
            states = self.store.get_knowledge_states(student_id)
            final_mastery = {
                state.knowledge_id: state.mastery for state in states
            }
            initial = STUDENTS[profile]["initial"]
            observed_errors = [
                {
                    "knowledge_id": item["knowledge_id"],
                    "outcome": item["outcome"],
                    "timestamp": item["after_state"].get("updated_at"),
                }
                for item in practices
                if item["outcome"] in ("incorrect", "partial")
            ]
            correct_count = sum(
                1 for item in practices + [delayed] if item["outcome"] == "correct"
            )
            answered = len(practices) + 1
            per_student[profile] = {
                "student_id": student_id,
                "display_name": STUDENTS[profile]["display_name"],
                "initial_state": {
                    "knowledge": initial,
                    "cognitive": STUDENTS[profile]["cognitive"],
                    "data_origin": "simulated",
                },
                "observed_errors": observed_errors,
                "inferred_blockers": blockers,
                "initial_hypothesis": STUDENTS[profile]["initial_hypothesis"],
                "selected_actions": selected_actions,
                "state_changes": {
                    "initial_mastery": sum(initial.values()) / len(initial),
                    "final_mastery": sum(final_mastery.values()) / len(final_mastery),
                    "transfer_before_delay": before_delay,
                    "transfer_after_delay": after_delay,
                },
                "delayed_review": {
                    "before": before_delay,
                    "after": after_delay,
                    "retention_ratio": after_delay / max(1e-9, before_delay),
                },
                "metrics": {
                    "correct_rate": correct_count / float(answered),
                    "mastery_gain": round(
                        sum(final_mastery.values()) / len(final_mastery)
                        - sum(initial.values()) / len(initial),
                        4,
                    ),
                },
                "trajectory": [
                    item["after_state"]["knowledge_state"][knowledge_id]["mastery"]
                    for item, (knowledge_id, _day, _action) in zip(
                        practices, base_sequence
                    )
                ],
                "data_origin": "simulated",
            }

        return {
            "experiment": "匀变速直线运动三学生证据驱动对照",
            "run_id": self.run_id,
            "seed": self.seed,
            "strategy": strategy,
            "data_origin": "simulated",
            "students": per_student,
            "conclusion": {
                "different_initial_states": True,
                "different_inferred_blockers": (
                    len(
                        {
                            tuple(
                                blocker["knowledge_id"]
                                for blocker in item["inferred_blockers"]
                            )
                            for item in per_student.values()
                        }
                    )
                    > 1
                ),
                "different_trajectories": (
                    len(
                        {
                            tuple(round(value, 4) for value in item["trajectory"])
                            for item in per_student.values()
                        }
                    )
                    > 1
                ),
                "limitation": "模拟环境内有效，不等同真实学生学习效果",
            },
        }

    def _sequence_for(
        self,
        strategy: str,
        profile: str,
        rng: random.Random,
        fixed_sequence: List[Tuple[str, int, str]],
    ) -> List[Tuple[str, int, str]]:
        if strategy == "fixed":
            return list(fixed_sequence)
        if strategy == "random":
            shuffled = list(fixed_sequence)
            rng.shuffle(shuffled)
            return shuffled
        if strategy == "search":
            ordered = sorted(
                fixed_sequence,
                key=lambda item: (
                    KNOWLEDGE_POINTS[item[0]]["difficulty"],
                    item[1],
                ),
            )
            return ordered
        # Rule: start from the weakest initial knowledge and keep fixed days.
        ordered = sorted(
            fixed_sequence,
            key=lambda item: STUDENTS[profile]["initial"][item[0]],
        )
        return ordered

    def compare_strategies(self) -> Dict[str, Any]:
        strategies = ("fixed", "random", "rule", "search")
        rows = []
        for strategy in strategies:
            experiment = UniformAccelerationExperiment(self.store, seed=self.seed)
            report = experiment.run_strategy(strategy)
            for profile, item in report["students"].items():
                rows.append(
                    {
                        "strategy": strategy,
                        "profile": profile,
                        "correct_rate": item["metrics"]["correct_rate"],
                        "mastery_gain": item["metrics"]["mastery_gain"],
                        "retention_ratio": item["delayed_review"]["retention_ratio"],
                    }
                )
        return {
            "run_id": self.run_id,
            "seed": self.seed,
            "strategies": list(strategies),
            "rows": rows,
            "data_origin": "simulated",
        }
