"""Искусственный интеллект шашек."""

from .evaluation import evaluate, evaluate_for_side_to_move
from .minimax import (
    AI_LEVELS,
    LEVEL_NAMES,
    MATE_SCORE,
    AIPlayer,
    LevelSpec,
    SearchAborted,
    SearchCancelled,
    SearchStats,
    SearchTimeout,
    choose_move,
    get_level,
)

__all__ = [
    "AI_LEVELS",
    "LEVEL_NAMES",
    "MATE_SCORE",
    "AIPlayer",
    "LevelSpec",
    "SearchAborted",
    "SearchCancelled",
    "SearchStats",
    "SearchTimeout",
    "choose_move",
    "evaluate",
    "evaluate_for_side_to_move",
    "get_level",
]
