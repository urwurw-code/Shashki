"""Ходы и шахматная нотация для шашек.

Модуль не зависит от Pygame и может использоваться в тестах и ИИ отдельно.
"""

from __future__ import annotations

from dataclasses import dataclass

Coord = tuple[int, int]


def square_name(coord: Coord) -> str:
    """Вернуть название поля в нотации шашек, например ``(5, 2) -> 'c3'``."""

    row, col = coord
    return f"{chr(ord('a') + col)}{8 - row}"


def parse_square(text: str) -> Coord:
    """Преобразовать поле вида ``c3`` в координаты ``(row, col)``."""

    value = text.strip().lower()
    if len(value) != 2 or value[0] not in "abcdefgh" or value[1] not in "12345678":
        raise ValueError(f"Некорректное название поля: {text!r}")
    return 8 - int(value[1]), ord(value[0]) - ord("a")


@dataclass(frozen=True, slots=True)
class Move:
    """Полный ход, включая всю цепочку взятий.

    ``path`` содержит поля приземления после каждого прыжка (без стартового
    поля). ``captures`` — координаты снятых шашек в порядке взятия. Шашки,
    которые уже взяты в рамках хода, остаются на доске до его завершения,
    что и реализует правило «турецкого удара».
    """

    start: Coord
    path: tuple[Coord, ...]
    captures: tuple[Coord, ...] = ()
    promoted: bool = False

    def __post_init__(self) -> None:
        if not self.path:
            raise ValueError("У хода должна быть хотя бы одна точка приземления")
        if self.captures and len(self.captures) != len(self.path):
            raise ValueError("Каждый прыжок при взятии снимает ровно одну шашку")

    @property
    def end(self) -> Coord:
        """Конечное поле хода."""

        return self.path[-1]

    @property
    def is_capture(self) -> bool:
        """Является ли ход взятием."""

        return bool(self.captures)

    @property
    def captured_count(self) -> int:
        """Количество взятых шашек."""

        return len(self.captures)

    def notation(self) -> str:
        """Записать ход в традиционной нотации: ``c3-d4`` или ``c3:e5:g7``."""

        separator = ":" if self.is_capture else "-"
        return square_name(self.start) + separator + separator.join(
            square_name(square) for square in self.path
        )

    def squares(self) -> tuple[Coord, ...]:
        """Все поля, которые посещает ход, включая стартовое."""

        return (self.start, *self.path)

    def __str__(self) -> str:  # pragma: no cover - удобство отладки
        return self.notation()
