"""Evidence-grounded diagnostic intelligence for V6.

The Mentor service lives in :mod:`ai_student.intelligence.mentor` and is
imported explicitly to avoid an analytics <-> contracts import cycle.
"""

from .contracts import DiagnosticReport

__all__ = ["DiagnosticReport"]
