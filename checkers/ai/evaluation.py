"""Статическая оценка позиции для ИИ.

Оценка положительна в пользу белых. Она намеренно быстрая: поиск вызывает её
на листьях дерева очень часто, поэтому здесь нет генерации ходов.
"""

from __future__ import annotations

from ..engine import Position, RuleVariant

MAN_VALUE = 100
FLYING_KING_VALUE = 300
SHORT_KING_VALUE = 165

_COL_BONUS = (0, 2, 5, 7, 7, 5, 2, 0)
_ROW_BONUS = (0, 2, 4, 6, 6, 4, 2, 0)
_CENTER_BONUS = tuple(
    _ROW_BONUS[row] + _COL_BONUS[col]
    for row in range(8)
    for col in range(8)
)


def evaluate(position: Position, variant: RuleVariant) -> int:
    """Оценить позицию в сантипешках (положительно — перевес белых).

    Учитываются материал, продвижение простых шашек, централизация,
    защита последней горизонтали и небольшой темп. Оценка не зависит от
    случайности, поэтому удобна для тестов.
    """

    king_value = FLYING_KING_VALUE if variant.flying_kings else SHORT_KING_VALUE
    score = 0
    for index, piece in enumerate(position.board.cells):
        if piece is None:
            continue
        row, col = divmod(index, 8)
        sign = 1 if piece.color == "white" else -1
        center = _CENTER_BONUS[index]
        on_edge = col == 0 or col == 7
        if piece.king:
            value = king_value + center * 2 - (3 if on_edge else 0)
        else:
            # Продвижение: белые идут к строке 0, чёрные — к строке 7.
            advancement = (7 - row) if piece.color == "white" else row
            value = MAN_VALUE + advancement * 3 + center
            if on_edge:
                value += 3
            if (piece.color == "white" and row == 7) or (
                piece.color == "black" and row == 0
            ):
                value += 7
        score += sign * value

    # Темп: право хода — небольшое, но реальное преимущество.
    score += 5 if position.turn == "white" else -5
    # В поддавках выгодно отдавать свои шашки и получать шашки соперника,
    # поэтому оценка полностью инвертируется. Поиск/негамакс при этом не
    # меняется: инверсия инкапсулирована в evaluate().
    return -score if variant.is_podavki else score


def evaluate_for_side_to_move(position: Position, variant: RuleVariant) -> int:
    """Оценка с точки зрения стороны, которая сейчас ходит."""

    value = evaluate(position, variant)
    return value if position.turn == "white" else -value
