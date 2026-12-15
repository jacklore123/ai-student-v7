"""Ports decouple application logic from storage, tutors and retrieval."""

from typing import Iterable, List, Protocol

from .domain import LearningEvent


class LearningEventStore(Protocol):
    def append(self, event: LearningEvent) -> None:
        ...

    def load(self) -> Iterable[LearningEvent]:
        ...


class TutorProvider(Protocol):
    @property
    def name(self) -> str:
        ...

    def complete(self, messages: List[dict], temperature: float = 0.2) -> str:
        ...


class KnowledgeSource(Protocol):
    def search(self, query: str, limit: int = 8) -> List[dict]:
        ...
