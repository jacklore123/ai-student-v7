"""Application services that coordinate domain events and infrastructure."""

from .domain import LearningEvent, StudentProfile
from .ports import LearningEventStore


class LearningApplication:
    def __init__(self, store: LearningEventStore):
        self.store = store

    def start_session(self, profile: StudentProfile, subject=""):
        profile.validate()
        event = LearningEvent(
            kind="session_started",
            student_id=profile.student_id,
            skill="",
            action="",
            outcome="started",
            payload={
                "display_name": profile.display_name,
                "grade": profile.grade,
                "subject": subject or profile.subject,
                "goals": list(profile.goals),
            },
        )
        self.store.append(event)
        return event

    def record_learning(
        self,
        student_id,
        skill,
        action,
        outcome,
        before_mastery=None,
        after_mastery=None,
        **payload
    ):
        if not skill.strip():
            raise ValueError("skill must not be empty")
        if not action.strip():
            raise ValueError("action must not be empty")
        data = dict(payload)
        if before_mastery is not None:
            data["before_mastery"] = float(before_mastery)
        if after_mastery is not None:
            data["after_mastery"] = float(after_mastery)
        event = LearningEvent(
            kind="learning_recorded",
            student_id=student_id,
            skill=skill,
            action=action,
            outcome=outcome,
            payload=data,
        )
        self.store.append(event)
        return event

    def end_session(self, student_id, summary=""):
        event = LearningEvent(
            kind="session_finished",
            student_id=student_id,
            outcome="finished",
            payload={"summary": summary},
        )
        self.store.append(event)
        return event
