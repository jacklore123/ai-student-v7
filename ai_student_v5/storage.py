"""Local-first event storage with a versioned JSONL format."""

import json
import os
import threading
from pathlib import Path
from typing import Iterable, List

from .domain import LearningEvent


class JsonlLearningEventStore:
    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, event: LearningEvent) -> None:
        event.validate()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def load(self) -> Iterable[LearningEvent]:
        if not self.path.exists():
            return []
        events = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                    event = LearningEvent(**raw)
                    event.validate()
                    events.append(event)
                except Exception as exc:
                    raise ValueError(
                        "invalid event at {}:{}: {}".format(self.path, line_number, exc)
                    )
        return events

    def summarize(self) -> dict:
        events = list(self.load())
        by_kind = {}
        students = set()
        for event in events:
            by_kind[event.kind] = by_kind.get(event.kind, 0) + 1
            students.add(event.student_id)
        return {
            "path": str(self.path),
            "events": len(events),
            "students": len(students),
            "by_kind": by_kind,
        }
