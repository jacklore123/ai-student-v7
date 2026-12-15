"""Typlore V6 data foundation.

This package is intentionally independent from the V5 GUI. It provides a
small, standard-library-only persistence layer that can run alongside V5 while
the existing learning runtime remains unchanged.
"""

from .storage.database import TyploreStore, default_database_path
from .trajectory.events import LearningEvent, StateTransition

__version__ = "6.0.0"

__all__ = [
    "LearningEvent",
    "StateTransition",
    "TyploreStore",
    "__version__",
    "default_database_path",
]
