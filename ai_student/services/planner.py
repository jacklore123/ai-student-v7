"""Rule-based learning planner for Typlore V7.1.

The planner is deliberately transparent.  It turns current state, knowledge
graph, prerequisites, goals, errors, retention due dates and time budget into
a ranked list of candidate actions.  MCTS and reinforcement learning can be
added behind the same interface later.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ai_student.services.state_engine import StateEngine
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import utc_now


@dataclass(frozen=True)
class LearningAction:
    action: str
    knowledge_id: str
    target: str
    reason: str
    expected_effect: str
    evaluation: str
    update_basis: str
    priority: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "knowledge_id": self.knowledge_id,
            "target": self.target,
            "reason": self.reason,
            "expected_effect": self.expected_effect,
            "evaluation": self.evaluation,
            "update_basis": self.update_basis,
            "priority": self.priority,
        }


class LearningPlanner:
    """Deterministic baseline planner for one student."""

    def __init__(self, store: TyploreStore) -> None:
        self.store = store
        self.engine = StateEngine(store)

    def plan(
        self,
        student_id: str,
        time_budget_minutes: float = 60.0,
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        states = self.store.get_knowledge_states(student_id)
        by_id = {state.knowledge_id: state for state in states}
        points = {
            point["knowledge_id"]: point
            for point in self.store.list_knowledge_points()
        }
        assessments = self.store.query_assessments(student_id)
        errors = Counter(
            assessment.knowledge_id
            for assessment in assessments
            if assessment.knowledge_id
            and assessment.outcome in ("incorrect", "partial")
        )
        now = utc_now()
        candidates: List[LearningAction] = []

        for state in states:
            point = points.get(state.knowledge_id, {})
            if state.next_review_at and state.is_due(now):
                candidates.append(
                    LearningAction(
                        action="间隔复习",
                        knowledge_id=state.knowledge_id,
                        target=state.display_name,
                        reason="复习已到期",
                        expected_effect="恢复记忆保持并降低遗忘水平",
                        evaluation="延迟复测或快速测验",
                        update_basis="正确率、复习时间、保持率",
                        priority=100.0 + errors[state.knowledge_id] * 8.0,
                    )
                )
            if state.mastery < 0.50:
                candidates.append(
                    LearningAction(
                        action="补弱精练",
                        knowledge_id=state.knowledge_id,
                        target=state.display_name,
                        reason="掌握度低于 50%",
                        expected_effect="提升基础知识掌握",
                        evaluation="同知识点变式题",
                        update_basis="评估正确率与理解/应用分",
                        priority=80.0 + errors[state.knowledge_id] * 10.0,
                    )
                )

        learned = set(by_id)
        for knowledge_id, point in points.items():
            if knowledge_id in learned:
                continue
            prerequisites = point.get("prerequisites") or []
            unmet = [kid for kid in prerequisites if by_id.get(kid, None) is None or by_id[kid].mastery < 0.55]
            if unmet:
                continue
            candidates.append(
                LearningAction(
                    action="新知识学习",
                    knowledge_id=knowledge_id,
                    target=point.get("name") or knowledge_id,
                    reason="前置知识满足，可推进新知",
                    expected_effect="建立新概念并扩大知识覆盖",
                    evaluation="概念讲解后独立练习",
                    update_basis="掌握、理解、应用、迁移",
                    priority=45.0 + float(point.get("difficulty", 0.5)) * 20.0,
                )
            )

        unified = self.engine.get_state(student_id)
        if unified.cognitive_state.fatigue > 0.70:
            candidates.append(
                LearningAction(
                    action="休息",
                    knowledge_id="",
                    target="恢复注意力和疲劳",
                    reason="疲劳超过 70%",
                    expected_effect="降低疲劳，恢复学习效率",
                    evaluation="无评估，记录休息",
                    update_basis="疲劳、注意力",
                    priority=120.0,
                )
            )

        budget_left = max(1.0, float(time_budget_minutes))
        selected: List[LearningAction] = []
        for action in sorted(candidates, key=lambda item: (-item.priority, item.knowledge_id)):
            if len(selected) >= limit or budget_left < 5.0:
                break
            cost = {"休息": 10.0, "间隔复习": 15.0, "新知识学习": 25.0}.get(
                action.action, 20.0
            )
            if cost > budget_left and selected:
                continue
            budget_left -= cost
            selected.append(action)
        return [action.to_dict() for action in selected]
