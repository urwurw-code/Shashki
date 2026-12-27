"""Движок правил шашек: генерация ходов, их применение и результат партии.

Модуль полностью независим от Pygame. Все функции работают с неизменяемыми
объектами :class:`Board`, :class:`Position` и :class:`Move`.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import DefaultDict, Iterable

from .board import (
    BLACK,
    BOARD_SIZE,
    WHITE,
    Board,
    Color,
    Piece,
    forward_row,
    is_dark,
    opponent,
    promotion_row,
)
from .move import Coord, Move
from .variants import RuleVariant

logger = logging.getLogger(__name__)

_DIRECTIONS: tuple[tuple[int, int], ...] = ((-1, -1), (-1, 1), (1, -1), (1, 1))


@dataclass(frozen=True, slots=True)
class Position:
    """Позиция партии: доска, сторона хода и счётчик тихих ходов дамками."""

    board: Board
    turn: Color = WHITE
    quiet_plies: int = 0

    def __post_init__(self) -> None:
        if self.turn not in (WHITE, BLACK):
            raise ValueError(f"Неизвестная сторона хода: {self.turn!r}")
        if self.quiet_plies < 0:
            raise ValueError("quiet_plies не может быть отрицательным")


@dataclass(frozen=True, slots=True)
class Outcome:
    """Результат партии. ``winner is None`` означает ничью."""

    winner: Color | None
    reason: str


class RuleEngine:
    """Движок правил для одного варианта шашек."""

    def __init__(self, variant: RuleVariant) -> None:
        self.variant = variant

    # ------------------------------------------------------------------ позиции
    def initial_position(self) -> Position:
        """Стандартная начальная позиция."""

        return Position(Board.start(), WHITE, 0)

    @staticmethod
    def position_key(position: Position) -> tuple[str, Color]:
        """Ключ повторения позиции: расположение шашек и сторона хода."""

        return position.board.key(), position.turn

    # ------------------------------------------------------------------ ходы
    def legal_moves(
        self, position: Position, *, enforce_capture_limit: bool = True
    ) -> list[Move]:
        """Все допустимые полные ходы для стороны, которая сейчас ходит.

        Если возможны взятия, возвращаются только они. Для бразильских шашек
        среди взятий остаются только последовательности с максимальным числом
        снятых шашек.
        """

        cells = list(position.board.cells)
        captures: list[Move] = []
        for index, piece in enumerate(cells):
            if piece is None or piece.color != position.turn:
                continue
            row, col = divmod(index, BOARD_SIZE)
            captures.extend(self._capture_moves(cells, row, col, piece))

        if captures:
            if enforce_capture_limit and self.variant.max_capture:
                longest = max(move.captured_count for move in captures)
                captures = [move for move in captures if move.captured_count == longest]
            return captures

        moves: list[Move] = []
        for index, piece in enumerate(cells):
            if piece is None or piece.color != position.turn:
                continue
            row, col = divmod(index, BOARD_SIZE)
            moves.extend(self._simple_moves(cells, row, col, piece))
        return moves

    def get_legal_moves(self, position: Position) -> list[Move]:
        """Псевдоним :meth:`legal_moves` с учётом максимального взятия.

        Добавлен как часть публичного API движка для обучения и сетевого
        слоя; всегда применяет правило большинства выбранного варианта.
        """

        return self.legal_moves(position)

    def is_strict_russian(self) -> bool:
        """Включён ли строгий вариант русских шашек."""

        return self.variant.key == "russian_strict"

    def moves_from(self, position: Position, origin: Coord) -> list[Move]:
        """Допустимые полные ходы конкретной шашки."""

        return [move for move in self.legal_moves(position) if move.start == origin]

    def capture_origins(self, position: Position) -> set[Coord]:
        """Поля шашек, которые обязаны (или вправе) бить по правилам."""

        return {move.start for move in self.legal_moves(position) if move.is_capture}

    def has_captures(self, position: Position) -> bool:
        """Есть ли у стороны хода допустимое взятие."""

        return any(move.is_capture for move in self.legal_moves(position))

    # ------------------------------------------------------------------ простая генерация
    def _simple_moves(
        self, cells: list[Piece | None], row: int, col: int, piece: Piece
    ) -> list[Move]:
        moves: list[Move] = []
        if piece.king:
            for dr, dc in _DIRECTIONS:
                nr, nc = row + dr, col + dc
                while self._is_empty(cells, nr, nc):
                    moves.append(Move((row, col), ((nr, nc),)))
                    if not self.variant.flying_kings:
                        break
                    nr += dr
                    nc += dc
            return moves

        nr = row + forward_row(piece.color)
        for dc in (-1, 1):
            if self._is_empty(cells, nr, col + dc):
                moves.append(Move((row, col), ((nr, col + dc),)))
        return self._mark_promotions(moves, piece)

    @staticmethod
    def _mark_promotions(moves: list[Move], piece: Piece) -> list[Move]:
        if piece.king:
            return moves
        target_row = promotion_row(piece.color)
        return [
            replace(move, promoted=True) if move.end[0] == target_row else move
            for move in moves
        ]

    # ------------------------------------------------------------------ взятия
    def _capture_moves(
        self, cells: list[Piece | None], row: int, col: int, piece: Piece
    ) -> list[Move]:
        """Все полные цепочки взятий из указанного поля."""

        moves: list[Move] = []
        start = (row, col)
        start_idx = row * BOARD_SIZE + col
        piece_at_start = cells[start_idx]
        cells[start_idx] = None
        try:
            self._extend_capture(
                cells=cells,
                row=row,
                col=col,
                piece=piece,
                captured=frozenset(),
                captured_order=[],
                path=[],
                promoted=False,
                start=start,
                moves=moves,
                just_landed=False,
            )
        finally:
            cells[start_idx] = piece_at_start
        return moves

    def _extend_capture(
        self,
        *,
        cells: list[Piece | None],
        row: int,
        col: int,
        piece: Piece,
        captured: frozenset[int],
        captured_order: list[int],
        path: list[Coord],
        promoted: bool,
        start: Coord,
        moves: list[Move],
        just_landed: bool,
    ) -> None:
        """Рекурсивно продолжить бой из поля ``(row, col)``.

        ``cells`` изменяется на месте: снятая шашка остаётся в массиве, но
        её индекс добавляется в ``captured``. Поэтому она продолжает быть
        препятствием и не может быть взята повторно («турецкий удар»).
        """

        if just_landed and not piece.king and row == promotion_row(piece.color):
            mode = self.variant.promotion_mode
            if mode == "russian":
                # Русские шашки: дамка сразу, бой продолжается уже как дамкой.
                piece = Piece(piece.color, True)
                promoted = True
                self._continue_or_finish(
                    cells=cells,
                    row=row,
                    col=col,
                    piece=piece,
                    captured=captured,
                    captured_order=captured_order,
                    path=path,
                    promoted=promoted,
                    start=start,
                    moves=moves,
                )
                return
            if mode == "strict_russian":
                # Строгие русские шашки: выход на последнюю линию во время
                # боя превращает шашку в дамку и немедленно прекращает бой.
                self._add_capture_move(
                    moves, start, path, captured_order, promoted=True
                )
                return
            if mode == "brazilian":
                # IDF64, п. 4.16.2–4.16.3: пока возможен бой простой шашкой,
                # она продолжает бой и остаётся простой. Если бой простой
                # невозможен, ход завершается здесь: шашка становится дамкой
                # и сможет бить уже следующим ходом.
                man_options = self._jump_options(cells, row, col, piece, captured)
                if man_options:
                    for (nr, nc), victim_idx in man_options:
                        self._descend(
                            cells=cells,
                            nr=nr,
                            nc=nc,
                            piece=piece,
                            victim_idx=victim_idx,
                            captured=captured,
                            captured_order=captured_order,
                            path=path,
                            promoted=False,
                            start=start,
                            moves=moves,
                        )
                    return
                self._add_capture_move(
                    moves, start, path, captured_order, promoted=True
                )
                return
            # Английские шашки: превращение только после завершения хода.

        self._continue_or_finish(
            cells=cells,
            row=row,
            col=col,
            piece=piece,
            captured=captured,
            captured_order=captured_order,
            path=path,
            promoted=promoted,
            start=start,
            moves=moves,
        )

    def _continue_or_finish(
        self,
        *,
        cells: list[Piece | None],
        row: int,
        col: int,
        piece: Piece,
        captured: frozenset[int],
        captured_order: list[int],
        path: list[Coord],
        promoted: bool,
        start: Coord,
        moves: list[Move],
    ) -> None:
        """Продолжить бой всеми доступными прыжками или завершить его."""

        options = self._jump_options(cells, row, col, piece, captured)
        if not options:
            final_promoted = promoted
            if not piece.king and row == promotion_row(piece.color):
                final_promoted = True
            self._add_capture_move(moves, start, path, captured_order, final_promoted)
            return
        for (nr, nc), victim_idx in options:
            self._descend(
                cells=cells,
                nr=nr,
                nc=nc,
                piece=piece,
                victim_idx=victim_idx,
                captured=captured,
                captured_order=captured_order,
                path=path,
                promoted=promoted,
                start=start,
                moves=moves,
            )

    def _descend(
        self,
        *,
        cells: list[Piece | None],
        nr: int,
        nc: int,
        piece: Piece,
        victim_idx: int,
        captured: frozenset[int],
        captured_order: list[int],
        path: list[Coord],
        promoted: bool,
        start: Coord,
        moves: list[Move],
    ) -> None:
        """Сделать один прыжок в глубину и восстановить массив клеток."""

        landing_idx = nr * BOARD_SIZE + nc
        old_landing = cells[landing_idx]
        cells[landing_idx] = piece
        captured_order.append(victim_idx)
        path.append((nr, nc))
        try:
            self._extend_capture(
                cells=cells,
                row=nr,
                col=nc,
                piece=piece,
                captured=captured | {victim_idx},
                captured_order=captured_order,
                path=path,
                promoted=promoted,
                start=start,
                moves=moves,
                just_landed=True,
            )
        finally:
            path.pop()
            captured_order.pop()
            cells[landing_idx] = old_landing

    @staticmethod
    def _add_capture_move(
        moves: list[Move],
        start: Coord,
        path: list[Coord],
        captured_order: list[int],
        promoted: bool,
    ) -> None:
        if not path:
            return
        capture_coords = tuple(
            (index // BOARD_SIZE, index % BOARD_SIZE) for index in captured_order
        )
        moves.append(
            Move(
                start=start,
                path=tuple(path),
                captures=capture_coords,
                promoted=promoted,
            )
        )

    def _jump_options(
        self,
        cells: list[Piece | None],
        row: int,
        col: int,
        piece: Piece,
        captured: frozenset[int],
    ) -> list[tuple[tuple[int, int], int]]:
        """Все одиночные прыжки из текущего поля.

        Возвращает пары ``((новая строка, новый столбец), индекс взятой
        шашки)``. Для летучей дамки перебираются все поля приземления за
        первой встреченной вражеской шашкой до следующего препятствия.
        """

        options: list[tuple[tuple[int, int], int]] = []
        if piece.king and self.variant.flying_kings:
            for dr, dc in _DIRECTIONS:
                r, c = row + dr, col + dc
                while Board.inside(r, c) and cells[r * BOARD_SIZE + c] is None:
                    r += dr
                    c += dc
                if not Board.inside(r, c):
                    continue
                victim_idx = r * BOARD_SIZE + c
                victim = cells[victim_idx]
                if (
                    victim is None
                    or victim.color == piece.color
                    or victim_idx in captured
                ):
                    continue
                r += dr
                c += dc
                while self._is_empty(cells, r, c):
                    options.append(((r, c), victim_idx))
                    r += dr
                    c += dc
            return options

        if piece.king or self.variant.men_capture_backwards:
            directions = _DIRECTIONS
        else:
            forward = forward_row(piece.color)
            directions = ((forward, -1), (forward, 1))

        for dr, dc in directions:
            mr, mc = row + dr, col + dc
            nr, nc = mr + dr, mc + dc
            if not Board.inside(mr, mc) or not Board.inside(nr, nc):
                continue
            victim_idx = mr * BOARD_SIZE + mc
            victim = cells[victim_idx]
            if (
                victim is None
                or victim.color == piece.color
                or victim_idx in captured
            ):
                continue
            if self._is_empty(cells, nr, nc):
                options.append(((nr, nc), victim_idx))
        return options

    @staticmethod
    def _is_empty(cells: list[Piece | None], row: int, col: int) -> bool:
        return (
            0 <= row < BOARD_SIZE
            and 0 <= col < BOARD_SIZE
            and cells[row * BOARD_SIZE + col] is None
        )

    # ------------------------------------------------------------------ применение
    def apply_move(self, position: Position, move: Move) -> Position:
        """Применить допустимый ход и вернуть новую позицию.

        Метод не проверяет, что ход входит в список легальных (это делает
        вызывающая сторона), но проверяет базовую целостность данных.
        """

        board = position.board
        moving = board.at(move.start)
        if moving is None:
            raise ValueError(f"На стартовом поле {move.start} нет шашки")
        if moving.color != position.turn:
            raise ValueError("Ходить должна шашка активной стороны")

        cells = list(board.cells)
        cells[move.start[0] * BOARD_SIZE + move.start[1]] = None
        for coord in move.captures:
            index = coord[0] * BOARD_SIZE + coord[1]
            victim = cells[index]
            if victim is None or victim.color == moving.color:
                raise ValueError(f"Нельзя взять шашку на поле {coord}")
            cells[index] = None

        landing = move.end
        landing_idx = landing[0] * BOARD_SIZE + landing[1]
        if cells[landing_idx] is not None:
            raise ValueError(f"Поле приземления {landing} занято")

        promoted_piece = moving
        if not moving.king:
            if (
                self.variant.promotion_mode == "russian"
                and move.is_capture
                and move.promoted
            ):
                promoted_piece = Piece(moving.color, True)
            elif landing[0] == promotion_row(moving.color):
                promoted_piece = Piece(moving.color, True)
        cells[landing_idx] = promoted_piece

        new_board = Board(tuple(cells))
        if move.is_capture:
            quiet = 0
        elif self.variant.quiet_draw_plies:
            # В поддавках лимит считается по любым тихим полуходам без взятия.
            quiet = position.quiet_plies + 1
        else:
            quiet = 0 if not moving.king else position.quiet_plies + 1
        return Position(new_board, opponent(position.turn), quiet)

    def find_legal(self, position: Position, move: Move) -> Move | None:
        """Найти канонический легальный ход, совпадающий с переданным."""

        for legal in self.legal_moves(position):
            if (
                legal.start == move.start
                and legal.path == move.path
                and legal.captures == move.captures
            ):
                return legal
        return None

    # ------------------------------------------------------------------ результат
    def outcome(self, position: Position, repetitions: int = 1) -> Outcome | None:
        """Определить результат позиции или вернуть ``None``, если партия идёт.

        ``repetitions`` — сколько раз данная позиция (доска + сторона хода)
        встречалась в партии, включая текущее вхождение.
        """

        if not self.legal_moves(position):
            winner = position.turn if self.variant.win_without_moves else opponent(position.turn)
            return Outcome(winner=winner, reason="no_moves")
        if repetitions >= 3:
            return Outcome(winner=None, reason="repetition")
        if (
            self.variant.quiet_draw_plies
            and position.quiet_plies >= self.variant.quiet_draw_plies
        ):
            return Outcome(winner=None, reason="quiet_limit")
        if (
            self.variant.king_only_draw_plies
            and
            position.quiet_plies >= self.variant.king_only_draw_plies
            and position.board.men_count(WHITE) == 0
            and position.board.men_count(BLACK) == 0
        ):
            return Outcome(winner=None, reason="king_only")
        return None


# ---------------------------------------------------------------------- утилиты
def initial_position() -> Position:
    """Начальная позиция русских шашек."""

    from .variants import RUSSIAN

    return RuleEngine(RUSSIAN).initial_position()


def legal_moves(position: Position, variant: RuleVariant) -> list[Move]:
    """Функциональная обёртка над :meth:`RuleEngine.legal_moves`."""

    return RuleEngine(variant).legal_moves(position)


def validate_position(board: Board, turn: Color, variant: RuleVariant) -> list[str]:
    """Проверить позицию перед началом партии из редактора.

    Возвращает список понятных пользователю ошибок; пустой список означает,
    что позиция корректна.
    """

    errors: list[str] = []
    white_count = board.count(WHITE)
    black_count = board.count(BLACK)
    if white_count == 0 and black_count == 0:
        errors.append("На доске нет шашек — расставьте позицию.")
        return errors
    if white_count > 12 or black_count > 12:
        errors.append("В наборе не может быть больше 12 шашек одного цвета.")
    if white_count == 0:
        errors.append("У белых не осталось ни одной шашки.")
    if black_count == 0:
        errors.append("У чёрных не осталось ни одной шашки.")

    bad_men = board.men_on_promotion_row()
    if bad_men:
        names = ", ".join(board.describe_square(coord) for coord, _ in bad_men)
        errors.append(
            f"Простые шашки на последней линии должны быть дамками: {names}."
        )

    for row, col, _piece in board.pieces():
        if not is_dark(row, col):
            errors.append(
                f"Шашка стоит на светлом поле {board.describe_square((row, col))}."
            )

    if white_count and black_count and not errors:
        position = Position(board, turn, 0)
        if not RuleEngine(variant).legal_moves(position):
            side = "белых" if turn == WHITE else "чёрных"
            errors.append(f"У активной стороны ({side}) нет допустимых ходов.")
    return errors


def repetition_counts(
    initial: Position, moves: Iterable[Move], engine: RuleEngine
) -> DefaultDict[tuple[str, Color], int]:
    """Пересчитать число вхождений каждой позиции в партию."""

    counts: DefaultDict[tuple[str, Color], int] = defaultdict(int)
    position = initial
    counts[engine.position_key(position)] += 1
    for move in moves:
        position = engine.apply_move(position, move)
        counts[engine.position_key(position)] += 1
    return counts
