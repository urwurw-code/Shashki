"""Интерактивное обучение шашкам."""

from .lessons import LESSON_BY_ID, LESSONS
from .progress import TutorialProgress
from .session import (
    AttemptResult,
    ReplyResult,
    TurnFinished,
    TutorialSession,
    validate_lessons,
)

__all__ = [
    "AttemptResult",
    "LESSON_BY_ID",
    "LESSONS",
    "ReplyResult",
    "TurnFinished",
    "TutorialProgress",
    "TutorialSession",
    "validate_lessons",
]
