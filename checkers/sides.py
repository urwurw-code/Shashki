"""Выбор стороны: варианты «белыми / чёрными / случайно» и жребий."""

from __future__ import annotations

import random
from typing import Any

from .engine import BLACK, WHITE, Color

SIDE_WHITE = WHITE
SIDE_BLACK = BLACK
SIDE_RANDOM = "random"
SIDE_OPTIONS: tuple[tuple[str, str], ...] = (
    (SIDE_WHITE, "Играть белыми"),
    (SIDE_BLACK, "Играть чёрными"),
    (SIDE_RANDOM, "Случайно"),
)
COLOR_WORDS = {WHITE: "белые", BLACK: "чёрные"}
COLOR_WORDS_INSTRUMENTAL = {WHITE: "белыми", BLACK: "чёрными"}
COLOR_WORDS_GENITIVE = {WHITE: "белых", BLACK: "чёрных"}


def normalize_side_option(value: Any) -> str:
    """Привести значение стороны к ``white`` / ``black`` / ``random``."""

    return value if value in (SIDE_WHITE, SIDE_BLACK, SIDE_RANDOM) else SIDE_WHITE


def resolve_side_option(
    option: str, *, rng: random.Random | None = None
) -> Color:
    """Определить фактический цвет. Для ``random`` бросается жребий."""

    if option == SIDE_WHITE:
        return WHITE
    if option == SIDE_BLACK:
        return BLACK
    if option == SIDE_RANDOM:
        return (rng or random).choice((WHITE, BLACK))
    raise ValueError(f"Неизвестный выбор стороны: {option!r}")


def color_word(color: Color) -> str:
    """«белые» / «чёрные»."""

    return COLOR_WORDS.get(color, "белые")


def instrumental_color(color: Color) -> str:
    """«белыми» / «чёрными»."""

    return COLOR_WORDS_INSTRUMENTAL.get(color, "белыми")


__all__ = [
    "COLOR_WORDS",
    "COLOR_WORDS_GENITIVE",
    "COLOR_WORDS_INSTRUMENTAL",
    "SIDE_BLACK",
    "SIDE_OPTIONS",
    "SIDE_RANDOM",
    "SIDE_WHITE",
    "color_word",
    "instrumental_color",
    "normalize_side_option",
    "resolve_side_option",
]
