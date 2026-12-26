"""Неизменяемая доска 8×8 и шашки."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Literal

Color = Literal["white", "black"]
Coord = tuple[int, int]

WHITE: Color = "white"
BLACK: Color = "black"

BOARD_SIZE = 8
FILE_LETTERS = "abcdefgh"
_INDEXES = range(BOARD_SIZE * BOARD_SIZE)


def opponent(color: Color) -> Color:
    """Вернуть противоположный цвет."""

    return BLACK if color == WHITE else WHITE


def promotion_row(color: Color) -> int:
    """Горизонталь превращения в дамку для указанного цвета."""

    return 0 if color == WHITE else BOARD_SIZE - 1


def forward_row(color: Color) -> int:
    """Направление движения простой шашки: -1 для белых, +1 для чёрных."""

    return -1 if color == WHITE else 1


def is_dark(row: int, col: int) -> bool:
    """Игровое (тёмное) ли поле. Нижний левый угол a1 — тёмный."""

    return (row + col) % 2 == 1


@dataclass(frozen=True, slots=True)
class Piece:
    """Шашка: цвет и признак дамки."""

    color: Color
    king: bool = False


@dataclass(frozen=True, slots=True)
class Board:
    """Неизменяемая доска.

    Клетки хранятся в одном кортеже из 64 элементов; индекс клетки —
    ``row * 8 + col``. Строка 0 соответствует 8-й горизонтали, строка 7 —
    первой. Такое представление позволяет безопасно использовать доску как
    ключ кэша ИИ и для истории повторений.
    """

    cells: tuple[Piece | None, ...] = (None,) * 64

    def __post_init__(self) -> None:
        if len(self.cells) != BOARD_SIZE * BOARD_SIZE:
            raise ValueError("Доска должна содержать ровно 64 клетки")

    # ------------------------------------------------------------------ создание
    @classmethod
    def empty(cls) -> "Board":
        """Пустая доска."""

        return cls()

    @classmethod
    def start(cls) -> "Board":
        """Стандартная начальная расстановка: по 12 шашек, белые идут снизу."""

        cells: list[Piece | None] = [None] * 64
        for row in range(3):
            for col in range(BOARD_SIZE):
                if is_dark(row, col):
                    cells[row * BOARD_SIZE + col] = Piece(BLACK)
        for row in range(5, 8):
            for col in range(BOARD_SIZE):
                if is_dark(row, col):
                    cells[row * BOARD_SIZE + col] = Piece(WHITE)
        return cls(tuple(cells))

    @classmethod
    def from_key(cls, key: str) -> "Board":
        """Восстановить доску из компактного ключа (см. :meth:`key`)."""

        if len(key) != 64:
            raise ValueError("Ключ доски должен состоять из 64 символов")
        mapping = {
            ".": None,
            "w": Piece(WHITE),
            "W": Piece(WHITE, True),
            "b": Piece(BLACK),
            "B": Piece(BLACK, True),
        }
        try:
            cells = tuple(mapping[ch] for ch in key)
        except KeyError as exc:  # pragma: no cover - защита от повреждённых данных
            raise ValueError(f"Неизвестный символ в ключе доски: {exc.args[0]!r}") from exc
        return cls(cells)

    @classmethod
    def from_pieces(cls, pieces: dict[Coord, Piece]) -> "Board":
        """Собрать доску из словаря ``{(row, col): Piece}``."""

        cells: list[Piece | None] = [None] * 64
        for (row, col), piece in pieces.items():
            if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
                raise ValueError(f"Координаты вне доски: {(row, col)}")
            if not is_dark(row, col):
                raise ValueError(f"Поле {(row, col)} не является игровым (тёмным)")
            cells[row * BOARD_SIZE + col] = piece
        return cls(tuple(cells))

    # ------------------------------------------------------------------ доступ
    @staticmethod
    def inside(row: int, col: int) -> bool:
        """Лежат ли координаты в пределах доски."""

        return 0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE

    def get(self, row: int, col: int) -> Piece | None:
        """Шашка на поле или ``None`` (для координат вне доски тоже ``None``)."""

        if not self.inside(row, col):
            return None
        return self.cells[row * BOARD_SIZE + col]

    def at(self, coord: Coord) -> Piece | None:
        """Шашка по координатам ``(row, col)``."""

        return self.cells[coord[0] * BOARD_SIZE + coord[1]]

    def put(self, row: int, col: int, piece: Piece | None) -> "Board":
        """Вернуть новую доску с шашкой (или пустым полем) в указанной клетке."""

        if not self.inside(row, col):
            raise IndexError("Координаты вне доски")
        cells = list(self.cells)
        cells[row * BOARD_SIZE + col] = piece
        return Board(tuple(cells))

    def with_piece(self, coord: Coord, piece: Piece | None) -> "Board":
        """То же, что :meth:`put`, но с координатами в виде кортежа."""

        return self.put(coord[0], coord[1], piece)

    def remove(self, row: int, col: int) -> "Board":
        """Убрать шашку с поля."""

        return self.put(row, col, None)

    # ------------------------------------------------------------------ обзоры
    def pieces(self) -> Iterator[tuple[int, int, Piece]]:
        """Итерировать все шашки: ``(row, col, piece)``."""

        for index, piece in enumerate(self.cells):
            if piece is not None:
                yield index // BOARD_SIZE, index % BOARD_SIZE, piece

    def coords_of(self, color: Color) -> list[Coord]:
        """Координаты всех шашек указанного цвета."""

        return [
            (index // BOARD_SIZE, index % BOARD_SIZE)
            for index, piece in enumerate(self.cells)
            if piece is not None and piece.color == color
        ]

    def count(self, color: Color) -> int:
        """Общее количество шашек указанного цвета."""

        return sum(1 for piece in self.cells if piece is not None and piece.color == color)

    def men_count(self, color: Color) -> int:
        """Количество простых шашек указанного цвета."""

        return sum(
            1
            for piece in self.cells
            if piece is not None and piece.color == color and not piece.king
        )

    def kings_count(self, color: Color) -> int:
        """Количество дамок указанного цвета."""

        return sum(
            1
            for piece in self.cells
            if piece is not None and piece.color == color and piece.king
        )

    def men_on_promotion_row(self) -> list[tuple[Coord, Color]]:
        """Простые шашки, стоящие на последней горизонтали (недопустимо)."""

        bad: list[tuple[Coord, Color]] = []
        for row, col, piece in self.pieces():
            if not piece.king and row == promotion_row(piece.color):
                bad.append(((row, col), piece.color))
        return bad

    def key(self) -> str:
        """Компактный ключ позиции: ``w/W`` — белые, ``b/B`` — чёрные."""

        chars: list[str] = []
        for piece in self.cells:
            if piece is None:
                chars.append(".")
            elif piece.color == WHITE:
                chars.append("W" if piece.king else "w")
            else:
                chars.append("B" if piece.king else "b")
        return "".join(chars)

    def describe_square(self, coord: Coord) -> str:
        """Название поля по координатам."""

        return f"{FILE_LETTERS[coord[1]]}{8 - coord[0]}"

    def __str__(self) -> str:  # pragma: no cover - наглядная отладка
        lines: list[str] = []
        for row in range(BOARD_SIZE):
            parts: list[str] = []
            for col in range(BOARD_SIZE):
                piece = self.get(row, col)
                if piece is None:
                    parts.append(".")
                elif piece.color == WHITE:
                    parts.append("W" if piece.king else "w")
                else:
                    parts.append("B" if piece.king else "b")
            lines.append(" ".join(parts))
        return "\n".join(lines)
