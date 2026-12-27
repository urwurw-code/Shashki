"""Искусственный интеллект шашек."""

from .coach import (
    HINT_LEVEL,
    TRAINER_GRADES,
    HintExplanation,
    MoveGrade,
    classify_loss,
    explain_move,
    grade_move,
)
from .evaluation import evaluate, evaluate_for_side_to_move
from .hint import HINT_DEFAULT_DEPTH, HintEngine, HintResult, HintTimeout, explain_hint, rich_evaluate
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
    "HINT_LEVEL",
    "HINT_DEFAULT_DEPTH",
    "LEVEL_NAMES",
    "MATE_SCORE",
    "TRAINER_GRADES",
    "AIPlayer",
    "HintExplanation",
    "HintEngine",
    "HintResult",
    "HintTimeout",
    "LevelSpec",
    "MoveGrade",
    "SearchAborted",
    "SearchCancelled",
    "SearchStats",
    "SearchTimeout",
    "choose_move",
    "classify_loss",
    "evaluate",
    "evaluate_for_side_to_move",
    "explain_move",
    "explain_hint",
    "get_level",
    "grade_move",
    "rich_evaluate",
]
