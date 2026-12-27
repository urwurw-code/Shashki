"""Партия: позиция, история для отмены, часы и результат."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, DefaultDict, Literal, Mapping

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
from ..names import DEFAULT_PLAYER_NAME, normalize_display_name, normalize_player_name

logger = logging.getLogger(__name__)

GameMode = Literal["ai", "pvp"]
PlayerKind = Literal["human", "ai", "network"]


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

    @property
    def is_side_switch(self) -> bool:
        """Является ли запись ходом (а не сменой стороны)."""

        return False


@dataclass(frozen=True, slots=True)
class PlayerInfo:
    """Игрок за определённым цветом: имя, тип и (для ИИ) уровень."""

    name: str
    kind: PlayerKind = "human"
    level: int | None = None

    def __post_init__(self) -> None:
        # Имена людей нормализуются по общим правилам; у ИИ допускаются
        # скобки в служебной подписи вида «ИИ (Уровень 5)».
        if self.kind == "ai":
            object.__setattr__(self, "name", normalize_display_name(self.name))
        else:
            object.__setattr__(self, "name", normalize_player_name(self.name))


@dataclass(slots=True)
class GameState:
    """Состояние «кто за кого играет» в модели партии.

    ``players`` сопоставляет цвет шашек игроку; ``human_color`` — цвет
    основного (первого/локального) игрока. В режиме ИИ за противоположный
    цвет играет компьютер, в локальной партии — второй человек.
    """

    players: dict[Color, PlayerInfo]
    human_color: Color = WHITE

    def copy(self) -> "GameState":
        return GameState(dict(self.players), self.human_color)


@dataclass(frozen=True, slots=True)
class SideSwitchEntry:
    """Событие истории: смена сторон без изменения позиции на доске."""

    before_human_color: Color
    after_human_color: Color
    before_players: dict[Color, PlayerInfo]
    after_players: dict[Color, PlayerInfo]

    @property
    def notation(self) -> str:
        return "Смена стороны"

    @property
    def is_side_switch(self) -> bool:
        return True


TimelineEntry = HistoryEntry | SideSwitchEntry


def _coerce_player(
    value: Any, *, default_kind: PlayerKind = "human", default_level: int | None = None
) -> PlayerInfo:
    """Принять PlayerInfo, словарь из JSON или просто имя."""

    if isinstance(value, PlayerInfo):
        kind: PlayerKind = value.kind if value.kind in ("human", "ai", "network") else "human"
        level = value.level if kind == "ai" else None
        if kind == "ai" and level is None:
            level = default_level
        player_name = (
            normalize_display_name(value.name)
            if kind == "ai" else normalize_player_name(value.name)
        )
        return PlayerInfo(player_name, kind, level)  # type: ignore[arg-type]
    if isinstance(value, str):
        player_name = (
            normalize_display_name(value)
            if default_kind == "ai" else normalize_player_name(value)
        )
        return PlayerInfo(player_name, default_kind, default_level if default_kind == "ai" else None)
    if isinstance(value, Mapping):
        raw_kind = value.get("type", value.get("kind", default_kind))
        kind = raw_kind if raw_kind in ("human", "ai", "network") else default_kind
        name = (
            normalize_display_name(value.get("name", DEFAULT_PLAYER_NAME))
            if kind == "ai" else normalize_player_name(value.get("name", DEFAULT_PLAYER_NAME))
        )
        raw_level = value.get("level", default_level)
        level: int | None = None
        if kind == "ai":
            try:
                level = int(raw_level) if raw_level is not None else default_level
            except (TypeError, ValueError):
                level = default_level
        return PlayerInfo(name, kind, level)  # type: ignore[arg-type]
    return PlayerInfo(DEFAULT_PLAYER_NAME, default_kind, default_level if default_kind == "ai" else None)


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
        players: Mapping[Color, Any] | None = None,
        network_game: bool = False,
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
        self.network_game: bool = bool(network_game)
        ai_default_name = f"ИИ (Уровень {ai_level})"
        if players is None:
            if mode == "ai":
                raw_players: dict[Color, PlayerInfo] = {
                    human_color: PlayerInfo(DEFAULT_PLAYER_NAME, "human"),
                    opponent(human_color): PlayerInfo(ai_default_name, "ai", ai_level),
                }
            else:
                raw_players = {
                    human_color: PlayerInfo("Игрок 1", "human"),
                    opponent(human_color): PlayerInfo("Игрок 2", "human"),
                }
        else:
            raw_players = {
                color: _coerce_player(
                    players[color], default_kind="ai" if mode == "ai" else "human",
                    default_level=ai_level,
                )
                for color in (WHITE, BLACK)
                if color in players
            }
            for color in (WHITE, BLACK):
                if color not in raw_players:
                    kind: PlayerKind = "ai" if mode == "ai" else "human"
                    raw_players[color] = PlayerInfo(
                        ai_default_name if kind == "ai" else ("Игрок 1" if color == human_color else "Игрок 2"),
                        kind, ai_level if kind == "ai" else None,
                    )
            # Если для игры с ИИ цвета перепутаны, определяем человека по типу.
            if mode == "ai":
                white_human = raw_players[WHITE].kind == "human"
                black_human = raw_players[BLACK].kind == "human"
                if white_human and not black_human:
                    human_color = WHITE
                elif black_human and not white_human:
                    human_color = BLACK
        self.state = GameState(players=raw_players, human_color=human_color)
        self.initial_players: dict[Color, PlayerInfo] = dict(raw_players)
        self.initial_human_color: Color = human_color
        self.initial_position: Position = initial_position or self.rules.initial_position()
        self.position: Position = self.initial_position
        self.history: list[HistoryEntry] = []
        self.timeline: list[TimelineEntry] = []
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
    def human_color(self) -> Color:
        """Цвет основного (локального/первого) игрока из GameState."""

        return self.state.human_color

    @human_color.setter
    def human_color(self, value: Color) -> None:
        if value not in (WHITE, BLACK):
            raise ValueError(f"Неизвестный цвет игрока: {value!r}")
        self.state.human_color = value

    @property
    def players(self) -> dict[Color, PlayerInfo]:
        """Кто играет за белых и чёрных (из GameState)."""

        return self.state.players

    def player(self, color: Color) -> PlayerInfo:
        """Игрок, играющий за указанный цвет."""

        return self.state.players[color]

    @property
    def side_switches(self) -> list[SideSwitchEntry]:
        """Все события смены сторон в истории партии."""

        return [entry for entry in self.timeline if isinstance(entry, SideSwitchEntry)]

    @property
    def can_switch_sides(self) -> bool:
        """Доступна ли смена сторон в этой партии сейчас."""

        return self.mode in ("ai", "pvp") and not self.network_game and not self.is_over

    def switch_sides(self) -> SideSwitchEntry:
        """Поменять стороны, сохранив позицию, очередь хода и часы.

        В локальной партии меняются местами два человека; против ИИ —
        человек и компьютер. Событие записывается в ``timeline`` и может быть
        отменено или сохранено.
        """

        if not self.can_switch_sides:
            raise ValueError("Смена сторон сейчас недоступна")
        before_players = dict(self.state.players)
        before_human = self.state.human_color
        after_players: dict[Color, PlayerInfo] = {
            WHITE: before_players[BLACK],
            BLACK: before_players[WHITE],
        }
        after_human = opponent(before_human)
        self.state.players = after_players
        self.state.human_color = after_human
        entry = SideSwitchEntry(
            before_human_color=before_human,
            after_human_color=after_human,
            before_players=before_players,
            after_players=after_players,
        )
        self.timeline.append(entry)
        logger.info(
            "Смена сторон: теперь %s играет %s, %s — %s",
            after_players[after_human].name,
            "белыми" if after_human == WHITE else "чёрными",
            after_players[opponent(after_human)].name,
            "чёрными" if after_human == WHITE else "белыми",
        )
        return entry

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
        self.timeline.append(entry)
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

        if not self.timeline or self.manual_outcome is not None:
            return False
        if self.mode == "ai":
            return any(
                isinstance(entry, SideSwitchEntry)
                or (
                    isinstance(entry, HistoryEntry)
                    and not entry.by_ai
                    and entry.mover == self.human_color
                )
                for entry in self.timeline
            )
        return True

    def undo(self) -> TimelineEntry | None:
        """Отменить последний ход (в игре с ИИ — до решения игрока включительно).

        Возвращает последнюю удалённую запись или ``None``, если отменять
        нечего. Часы и счётчик повторений восстанавливаются вместе с позицией.
        Смена стороны — такое же отменяемое событие истории, как и ход.
        """

        if not self.can_undo():
            return None
        removed: list[TimelineEntry] = []
        while self.timeline:
            entry = self.timeline.pop()
            if isinstance(entry, SideSwitchEntry):
                self.state.players = dict(entry.before_players)
                self.state.human_color = entry.before_human_color
                removed.append(entry)
                break
            if self.history and self.history[-1] is entry:
                self.history.pop()
            else:
                for index in range(len(self.history) - 1, -1, -1):
                    if self.history[index] is entry:
                        self.history.pop(index)
                        break
            self.repetition_counts[entry.after_key] -= 1
            if self.repetition_counts[entry.after_key] <= 0:
                del self.repetition_counts[entry.after_key]
            self.position = entry.before
            self.clocks[WHITE], self.clocks[BLACK] = entry.before_clocks
            removed.append(entry)
            if self.mode == "pvp":
                break
            if not entry.by_ai and entry.mover == self.human_color:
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
