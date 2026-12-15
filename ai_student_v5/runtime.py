"""Runtime facade used by the v5 desktop entry point."""

from .application import LearningApplication
from .diagnostics import default_runtime_dir, health_report
from .domain import LearningEvent, StudentProfile
from .storage import JsonlLearningEventStore


class RuntimeFacade:
    def __init__(self, runtime_dir=None):
        self.runtime_dir = runtime_dir or default_runtime_dir()
        self.event_store = JsonlLearningEventStore(self.runtime_dir / "learning_events.jsonl")
        self.application = LearningApplication(self.event_store)

    def bootstrap(self):
        event = LearningEvent(
            kind="runtime_started",
            student_id="system",
            outcome="ready",
            payload={
                "health": health_report(),
                "compatibility_engine": "ai_student_legacy",
            },
        )
        self.event_store.append(event)
        return event

    def summary(self):
        return self.event_store.summarize()
