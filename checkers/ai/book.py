"""Небольшая курируемая дебютная книга.

Линии проверяются движком при построении индекса, поэтому книга не может
предложить нелегальный ход. Книга используется только на уровнях 8–10 и
только пока партия идёт по одной из записанных линий.
"""

from __future__ import annotations

import random
from functools import lru_cache

from ..engine import Color, Move, Position, RuleEngine, get_variant

# Нотации ходов от начальной позиции. Все линии состоят из тихих ходов и
# проверены для русских, бразильских и английских шашек.
OPENING_LINES: tuple[tuple[str, ...], ...] = (
    ("c3-d4", "b6-a5", "d2-c3", "d6-e5", "e3-f4"),
    ("c3-b4", "b6-a5", "d2-c3", "f6-e5"),
    ("c3-b4", "f6-g5", "b4-a5", "d6-e5", "g3-h4", "e5-f4"),
    ("a3-b4", "b6-c5", "b4-a5", "d6-e5", "e3-f4", "c5-b4"),
    ("c3-b4", "h6-g5", "g3-h4", "b6-a5", "b2-c3", "d6-c5"),
    ("g3-h4", "d6-e5", "a3-b4", "e7-d6", "e3-d4", "e5-f4"),
    ("g3-h4", "d6-e5", "e3-d4", "h6-g5", "d2-e3", "g7-h6"),
    ("e3-d4", "h6-g5", "g3-h4", "g7-h6", "f2-g3", "g5-f4"),
    ("e3-f4", "f6-e5", "a3-b4", "e7-f6", "b4-a5", "e5-d4"),
    ("g3-h4", "h6-g5", "a3-b4", "d6-e5", "b4-a5", "e7-d6"),
)


@lru_cache(maxsize=None)
def _book_index(variant_key: str) -> dict[tuple[str, Color], tuple[str, ...]]:
    """Построить индекс «позиция → допустимые книжные ходы» для варианта."""

    engine = RuleEngine(get_variant(variant_key))
    raw: dict[tuple[str, Color], list[str]] = {}
    for line in OPENING_LINES:
        position = engine.initial_position()
        for notation in line:
            legal = next(
                (
                    move
                    for move in engine.legal_moves(position)
                    if not move.is_capture and move.notation() == notation
                ),
                None,
            )
            if legal is None:
                break
            key = engine.position_key(position)
            bucket = raw.setdefault(key, [])
            if notation not in bucket:
                bucket.append(notation)
            position = engine.apply_move(position, legal)
    return {key: tuple(value) for key, value in raw.items()}


def book_notations(position: Position, engine: RuleEngine) -> tuple[str, ...]:
    """Книжные ходы для позиции (нотации) или пустой кортеж."""

    return _book_index(engine.variant.key).get(engine.position_key(position), ())


def book_reply(
    position: Position,
    engine: RuleEngine,
    rng: random.Random | None = None,
) -> Move | None:
    """Выбрать книжный ход из позиции или вернуть ``None``."""

    notations = book_notations(position, engine)
    if not notations:
        return None
    candidates = [
        move
        for move in engine.legal_moves(position)
        if not move.is_capture and move.notation() in notations
    ]
    if not candidates:
        return None
    chooser = rng or random
    return chooser.choice(candidates)
