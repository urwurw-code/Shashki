"""Чистый движок шашек без зависимости от Pygame."""

from .board import (
    BLACK,
    WHITE,
    Board,
    Color,
    Piece,
    is_dark,
    opponent,
    promotion_row,
)
from .move import Coord, Move, parse_square, square_name
from .rules import (
    Outcome,
    Position,
    RuleEngine,
    initial_position,
    legal_moves,
    repetition_counts,
    validate_position,
)
from .variants import (
    BRAZILIAN,
    DEFAULT_VARIANT,
    ENGLISH,
    RUSSIAN,
    VARIANT_LIST,
    VARIANTS,
    RuleVariant,
    get_variant,
)

__all__ = [
    "BLACK",
    "WHITE",
    "BRAZILIAN",
    "DEFAULT_VARIANT",
    "ENGLISH",
    "RUSSIAN",
    "VARIANT_LIST",
    "VARIANTS",
    "Board",
    "Color",
    "Coord",
    "Move",
    "Outcome",
    "Piece",
    "Position",
    "RuleEngine",
    "RuleVariant",
    "get_variant",
    "initial_position",
    "is_dark",
    "legal_moves",
    "opponent",
    "parse_square",
    "promotion_row",
    "repetition_counts",
    "square_name",
    "validate_position",
]
