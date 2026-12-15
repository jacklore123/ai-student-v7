"""AI Student v5 modular runtime."""

from .domain import LearningEvent, StudentProfile
from .runtime import RuntimeFacade

__all__ = ["LearningEvent", "StudentProfile", "RuntimeFacade"]
__version__ = "5.0.0"
