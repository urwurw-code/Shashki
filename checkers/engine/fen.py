"""Компактная FEN-запись позиции в шашках.

Формат: ``<8 горизонталей через /> <w|b> [<тихие полуходы>]``.
Горизонтали перечисляются от 8-й к 1-й; пустые поля сжимаются цифрами,
шашки обозначаются ``w/W`` (белые простая/дамка) и ``b/B`` (чёрные).
Пример: ``"8/3b4/8/8/8/8/4W3/8 w 0"``.
"""

from __future__ import annotations

from .board import BLACK, BOARD_SIZE, WHITE, Board, Color
from .rules import Position

_PIECES = {"w": "w", "W": "W", "b": "b", "B": "B"}


def position_to_fen(position: Position) -> str:
    """Преобразовать позицию в FEN-строку."""

    ranks: list[str] = []
    for row in range(BOARD_SIZE):
        rank: list[str] = []
        empty = 0
        for col in range(BOARD_SIZE):
            piece = position.board.get(row, col)
            if piece is None:
                empty += 1
                continue
            if empty:
                rank.append(str(empty))
                empty = 0
            if piece.color == WHITE:
                rank.append("W" if piece.king else "w")
            else:
                rank.append("B" if piece.king else "b")
        if empty:
            rank.append(str(empty))
        ranks.append("".join(rank))
    side = "w" if position.turn == WHITE else "b"
    return f"{'/'.join(ranks)} {side} {position.quiet_plies}"


def board_to_fen(
    board: Board, turn: Color = WHITE, quiet_plies: int = 0
) -> str:
    """Короткая форма :func:`position_to_fen` для доски."""

    return position_to_fen(Position(board, turn, quiet_plies))


def position_from_fen(fen: str) -> Position:
    """Разобрать FEN и вернуть позицию. Бросает ``ValueError`` при ошибке."""

    if not isinstance(fen, str):
        raise ValueError("FEN должен быть строкой")
    parts = fen.strip().split()
    if len(parts) not in (2, 3):
        raise ValueError("FEN должен содержать расстановку, сторону хода и при желании счётчик")
    rows = parts[0].split("/")
    if len(rows) != BOARD_SIZE:
        raise ValueError("В FEN должно быть 8 горизонталей")
    turn_token = parts[1].lower()
    if turn_token not in ("w", "b", "r"):
        raise ValueError("Сторона хода в FEN должна быть w или b")
    quiet = 0
    if len(parts) == 3:
        try:
            quiet = int(parts[2])
        except ValueError as exc:
            raise ValueError("Счётчик тихих полуходов в FEN должен быть целым") from exc
        if quiet < 0:
            raise ValueError("Счётчик тихих полуходов не может быть отрицательным")

    chars: list[str] = []
    for rank in rows:
        expanded = 0
        row_chars: list[str] = []
        for token in rank:
            if token.isdigit():
                amount = int(token)
                if amount <= 0 or amount > BOARD_SIZE:
                    raise ValueError("Некорректное число пустых полей в FEN")
                row_chars.extend("." for _ in range(amount))
                expanded += amount
            elif token in _PIECES:
                row_chars.append(_PIECES[token])
                expanded += 1
            else:
                raise ValueError(f"Неизвестный символ FEN: {token!r}")
        if expanded != BOARD_SIZE:
            raise ValueError(f"Горизонталь FEN должна описывать 8 полей: {rank!r}")
        chars.extend(row_chars)
    board = Board.from_key("".join(chars))
    return Position(board, WHITE if turn_token == "w" else BLACK, quiet)
