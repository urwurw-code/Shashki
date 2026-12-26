"""Общие помощники тестов."""

from __future__ import annotations

from checkers.engine import BLACK, WHITE, Board, Piece, Position, parse_square


def pos(
    white: str = "",
    black: str = "",
    *,
    turn: str = WHITE,
    quiet: int = 0,
) -> Position:
    """Собрать позицию из списков вида ``'b6 c3 Kd4'`` (``K`` — дамка)."""

    pieces: dict[tuple[int, int], Piece] = {}
    for color, text in ((WHITE, white), (BLACK, black)):
        for token in text.split():
            king = token.startswith("K")
            square = token[1:] if king else token
            coord = parse_square(square)
            if coord in pieces:
                raise AssertionError(f"Поле {square} указано дважды")
            pieces[coord] = Piece(color, king)
    return Position(Board.from_pieces(pieces), turn, quiet)  # type: ignore[arg-type]


def notations(moves) -> list[str]:
    """Список нотаций ходов для компактных проверок."""

    return sorted(move.notation() for move in moves)
