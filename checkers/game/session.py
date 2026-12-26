"""Партия: позиция, история для отмены, часы и результат."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import DefaultDict, Literal

from ..ai import get_level
from ..engine import (
    BLACK,
    WHITE,
    Color,
    Move,
    Outcome,
    Position,
    RuleEngine,
    RuleVariant,
    get_variant,
    opponent,
)

logger = logging.getLogger(__name__)

GameMode = Literal["ai", "pvp"]


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """Запись истории, достаточная для точной отмены хода."""

    move: Move
    mover: Color
    notation: str
    before: Position
    after_key: tuple[str, Color]
    before_clocks: tuple[float, float]
    by_ai: bool = False


class GameSession:
    """Состояние одной партии.

    Класс не зависит от Pygame: его можно использовать в тестах, консоли и
    сохранять/загружать через :mod:`checkers.game.storage`.
    """

    def __init__(
        self,
        variant: RuleVariant | str = "russian",
        *,
        initial_position: Position | None = None,
        mode: GameMode = "ai",
        ai_level: int = 4,
        human_color: Color = WHITE,
        clocks: dict[Color, float] | None = None,
        history: list[HistoryEntry] | None = None,
        manual_outcome: Outcome | None = None,
    ) -> None:
        self.variant = get_variant(variant) if isinstance(variant, str) else variant
        self.rules = RuleEngine(self.variant)
        if mode not in ("ai", "pvp"):
            raise ValueError(f"Неизвестный режим партии: {mode!r}")
        if human_color not in (WHITE, BLACK):
            raise ValueError(f"Неизвестный цвет игрока: {human_color!r}")
        get_level(ai_level)

        self.mode: GameMode = mode
        self.ai_level = ai_level
        self.human_color: Color = human_color
        self.initial_position: Position = initial_position or self.rules.initial_position()
        self.position: Position = self.initial_position
        self.history: list[HistoryEntry] = []
        self.clocks: dict[Color, float] = {WHITE: 0.0, BLACK: 0.0}
        if clocks:
            self.clocks[WHITE] = max(0.0, float(clocks.get(WHITE, 0.0)))
            self.clocks[BLACK] = max(0.0, float(clocks.get(BLACK, 0.0)))
        self.manual_outcome: Outcome | None = manual_outcome
        self.repetition_counts: DefaultDict[tuple[str, Color], int] = defaultdict(int)
        self._natural_outcome: Outcome | None = None
        self.repetition_counts[self.rules.position_key(self.position)] = 1
        self._refresh_natural_outcome()

        if history:
            # Используется только хранилищем при загрузке: каждая запись
            # применяется заново, чтобы исключить подделку истории.
            for entry in history:
                self.apply_move(entry.move, by_ai=entry.by_ai)
            if clocks:
                self.clocks[WHITE] = max(0.0, float(clocks.get(WHITE, 0.0)))
                self.clocks[BLACK] = max(0.0, float(clocks.get(BLACK, 0.0)))

    # ------------------------------------------------------------------ свойства
    @property
    def outcome(self) -> Outcome | None:
        """Итоговый результат или ``None``, если партия ещё идёт."""

        return self.manual_outcome or self._natural_outcome

    @property
    def is_over(self) -> bool:
        """Завершена ли партия."""

        return self.outcome is not None

    @property
    def is_resigned(self) -> bool:
        """Завершена ли партия сдачей (такую отмену не разрешаем)."""

        return self.manual_outcome is not None

    @property
    def last_move(self) -> Move | None:
        """Последний сделанный ход."""

        return self.history[-1].move if self.history else None

    @property
    def turn(self) -> Color:
        """Цвет, который ходит сейчас."""

        return self.position.turn

    @property
    def ai_color(self) -> Color:
        """Цвет ИИ (для режима против компьютера)."""

        return opponent(self.human_color)

    @property
    def is_ai_turn(self) -> bool:
        """Должен ли сейчас ходить ИИ."""

        return (
            self.mode == "ai"
            and not self.is_over
            and self.position.turn == self.ai_color
        )

    @property
    def ai_level_name(self) -> str:
        """Название выбранного уровня ИИ."""

        return get_level(self.ai_level).name

    @property
    def move_number(self) -> int:
        """Номер следующего полного хода (начиная с 1)."""

        return len(self.history) // 2 + 1

    # ------------------------------------------------------------------ ходы
    def legal_moves(self) -> list[Move]:
        """Допустимые ходы текущей позиции."""

        if self.is_over:
            return []
        return self.rules.legal_moves(self.position)

    def apply_move(self, move: Move, *, by_ai: bool = False) -> Position:
        """Проверить и применить ход, записав его в историю.

        Возвращает новую позицию. Исключение ``ValueError`` означает, что ход
        недопустим или партия уже завершена.
        """

        if self.outcome is not None:
            raise ValueError("Партия уже завершена")
        legal = self.rules.find_legal(self.position, move)
        if legal is None:
            raise ValueError(f"Недопустимый ход: {move.notation()}")

        before = self.position
        mover = before.turn
        before_clocks = (self.clocks[WHITE], self.clocks[BLACK])
        after = self.rules.apply_move(before, legal)
        after_key = self.rules.position_key(after)
        entry = HistoryEntry(
            move=legal,
            mover=mover,
            notation=legal.notation(),
            before=before,
            after_key=after_key,
            before_clocks=before_clocks,
            by_ai=by_ai,
        )
        self.history.append(entry)
        self.position = after
        self.repetition_counts[after_key] += 1
        self._refresh_natural_outcome()
        logger.info(
            "Ход %d: %s %s%s",
            len(self.history),
            "белые" if mover == WHITE else "чёрные",
            legal.notation(),
            " (ИИ)" if by_ai else "",
        )
        if self._natural_outcome is not None:
            logger.info(
                "Партия завершена: %s (%s)",
                self._natural_outcome.winner or "ничья",
                self._natural_outcome.reason,
            )
        return after

    def _refresh_natural_outcome(self) -> None:
        key = self.rules.position_key(self.position)
        self._natural_outcome = self.rules.outcome(
            self.position, self.repetition_counts[key]
        )

    # ------------------------------------------------------------------ отмена
    def can_undo(self) -> bool:
        """Можно ли сейчас отменить ход."""

        if not self.history or self.manual_outcome is not None:
            return False
        if self.mode == "ai":
            return any(entry.mover == self.human_color for entry in self.history)
        return True

    def undo(self) -> HistoryEntry | None:
        """Отменить последний ход (в игре с ИИ — до хода игрока включительно).

        Возвращает последнюю удалённую запись или ``None``, если отменять
        нечего. Часы и счётчик повторений восстанавливаются вместе с позицией.
        """

        if not self.can_undo():
            return None
        removed: list[HistoryEntry] = []
        while self.history:
            entry = self.history.pop()
            self.repetition_counts[entry.after_key] -= 1
            if self.repetition_counts[entry.after_key] <= 0:
                del self.repetition_counts[entry.after_key]
            self.position = entry.before
            self.clocks[WHITE], self.clocks[BLACK] = entry.before_clocks
            removed.append(entry)
            if self.mode == "pvp" or entry.mover == self.human_color:
                break
        self._refresh_natural_outcome()
        if removed:
            logger.info(
                "Отменено ходов: %d; позиция до %s",
                len(removed),
                removed[-1].notation,
            )
        return removed[-1] if removed else None

    # ------------------------------------------------------------------ часы
    def tick(self, seconds: float) -> None:
        """Добавить время на часах стороны, которая сейчас ходит."""

        if seconds <= 0 or self.is_over:
            return
        self.clocks[self.position.turn] += seconds

    # ------------------------------------------------------------------ сдача и счёт
    def resign(self, by_color: Color | None = None) -> Outcome:
        """Завершить партию сдачей указанной стороны (по умолчанию — ходящей)."""

        if self.outcome is not None:
            raise ValueError("Партия уже завершена")
        resigner = by_color or self.position.turn
        if resigner not in (WHITE, BLACK):
            raise ValueError(f"Неизвестный цвет: {resigner!r}")
        self.manual_outcome = Outcome(winner=opponent(resigner), reason="resign")
        logger.info(
            "Партия завершена: %s сдались; победили %s",
            "белые" if resigner == WHITE else "чёрные",
            "белые" if self.manual_outcome.winner == WHITE else "чёрные",
        )
        return self.manual_outcome

    def captured_by(self, color: Color) -> int:
        """Сколько шашек соперника взяла указанная сторона за партию."""

        return sum(
            entry.move.captured_count
            for entry in self.history
            if entry.mover == color
        )

    def remaining(self, color: Color) -> int:
        """Сколько шашек указанного цвета осталось на доске."""

        return self.position.board.count(color)

    def summary(self) -> str:
        """Короткая строка для логов и отладки."""

        mode = f"ИИ {self.ai_level}" if self.mode == "ai" else "вдвоём"
        return f"{self.variant.name}; {mode}; ходов: {len(self.history)}"
