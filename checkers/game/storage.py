"""Сохранение и загрузка партий, позиций и настроек в JSON."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..ai import get_level
from ..engine import (
    BLACK,
    WHITE,
    Board,
    Color,
    Move,
    Outcome,
    Position,
    get_variant,
)
from .session import GameSession

SAVE_FORMAT = "shashki-save"
POSITION_FORMAT = "shashki-position"
FORMAT_VERSION = 1


class SaveError(Exception):
    """Файл сохранения отсутствует, повреждён или несовместим."""


def _is_color(value: Any) -> bool:
    return value in (WHITE, BLACK)


def _coord(value: Any) -> tuple[int, int]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 2
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)
        or not all(0 <= v < 8 for v in value)
    ):
        raise SaveError("Повреждённые координаты в файле сохранения")
    return int(value[0]), int(value[1])


def _coords(value: Any) -> tuple[tuple[int, int], ...]:
    if not isinstance(value, (list, tuple)):
        raise SaveError("Повреждённый список координат")
    return tuple(_coord(item) for item in value)


def _move_to_dict(move: Move) -> dict[str, Any]:
    return {
        "start": list(move.start),
        "path": [list(coord) for coord in move.path],
        "captures": [list(coord) for coord in move.captures],
        "promoted": bool(move.promoted),
    }


def _move_from_dict(data: Any) -> Move:
    if not isinstance(data, dict):
        raise SaveError("Повреждённая запись хода")
    try:
        return Move(
            start=_coord(data["start"]),
            path=_coords(data["path"]),
            captures=_coords(data.get("captures", [])),
            promoted=bool(data.get("promoted", False)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SaveError(f"Некорректный ход в сохранении: {exc}") from exc


def _position_to_dict(position: Position) -> dict[str, Any]:
    return {
        "board": position.board.key(),
        "turn": position.turn,
        "quiet_plies": position.quiet_plies,
    }


def _position_from_dict(data: Any) -> Position:
    if not isinstance(data, dict):
        raise SaveError("Повреждённое описание позиции")
    board_key = data.get("board")
    turn = data.get("turn")
    quiet = data.get("quiet_plies", 0)
    if not isinstance(board_key, str) or len(board_key) != 64:
        raise SaveError("Повреждённая доска в сохранении")
    if not _is_color(turn):
        raise SaveError("Повреждённая сторона хода в сохранении")
    if not isinstance(quiet, int) or isinstance(quiet, bool) or quiet < 0:
        raise SaveError("Повреждённый счётчик тихих ходов")
    try:
        board = Board.from_key(board_key)
    except ValueError as exc:
        raise SaveError(f"Не удалось восстановить доску: {exc}") from exc
    return Position(board, turn, quiet)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp.replace(path)


def save_game(session: GameSession, path: Path) -> None:
    """Сохранить текущую партию целиком, включая историю и часы."""

    manual = session.manual_outcome
    payload: dict[str, Any] = {
        "format": SAVE_FORMAT,
        "version": FORMAT_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "variant": session.variant.key,
        "mode": session.mode,
        "ai_level": session.ai_level,
        "human_color": session.human_color,
        "initial": _position_to_dict(session.initial_position),
        "moves": [_move_to_dict(entry.move) for entry in session.history],
        "clock_snapshots": [
            [round(entry.before_clocks[0], 3), round(entry.before_clocks[1], 3)]
            for entry in session.history
        ],
        "clocks": {
            WHITE: round(session.clocks[WHITE], 3),
            BLACK: round(session.clocks[BLACK], 3),
        },
        "manual_outcome": (
            {"winner": manual.winner, "reason": manual.reason} if manual else None
        ),
    }
    _atomic_write_json(Path(path), payload)


def load_game(path: Path) -> GameSession:
    """Загрузить партию, проверив формат и каждый ход правилами.

    Любая ошибка приводит к :class:`SaveError` с понятным сообщением.
    """

    try:
        raw = Path(path).read_text(encoding="utf-8")
        data = json.loads(raw)
    except FileNotFoundError as exc:
        raise SaveError("Сохранённая партия не найдена") from exc
    except (OSError, ValueError) as exc:
        raise SaveError("Не удалось прочитать файл сохранения") from exc
    if not isinstance(data, dict):
        raise SaveError("Файл сохранения повреждён")
    if data.get("format") != SAVE_FORMAT or data.get("version") != FORMAT_VERSION:
        raise SaveError("Неизвестный формат файла сохранения")

    try:
        variant = get_variant(str(data.get("variant", "")))
    except KeyError as exc:
        raise SaveError("В сохранении указан неизвестный вариант правил") from exc

    mode = data.get("mode")
    if mode not in ("ai", "pvp"):
        raise SaveError("В сохранении указан неизвестный режим игры")
    human_color = data.get("human_color", WHITE)
    if not _is_color(human_color):
        raise SaveError("В сохранении указан неизвестный цвет игрока")

    raw_level = data.get("ai_level", 4)
    if not isinstance(raw_level, int) or isinstance(raw_level, bool):
        raise SaveError("Повреждён уровень ИИ")
    try:
        get_level(raw_level)
    except ValueError as exc:
        raise SaveError("Некорректный уровень ИИ в сохранении") from exc

    initial = _position_from_dict(data.get("initial"))
    raw_moves = data.get("moves", [])
    if not isinstance(raw_moves, list):
        raise SaveError("Повреждён список ходов")
    if len(raw_moves) > 2000:
        raise SaveError("Слишком длинная история ходов")

    raw_clocks = data.get("clocks", {})
    clocks = {WHITE: 0.0, BLACK: 0.0}
    if isinstance(raw_clocks, dict):
        for color in (WHITE, BLACK):
            value = raw_clocks.get(color, 0.0)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and value >= 0
            ):
                clocks[color] = float(value)

    raw_snapshots = data.get("clock_snapshots")
    snapshots: list[tuple[float, float]] | None = None
    if raw_snapshots is not None:
        if not isinstance(raw_snapshots, list) or len(raw_snapshots) != len(raw_moves):
            raise SaveError("Повреждены снимки часов в сохранении")
        snapshots = []
        for item in raw_snapshots:
            if (
                not isinstance(item, (list, tuple))
                or len(item) != 2
                or not all(
                    isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and math.isfinite(v)
                    and v >= 0
                    for v in item
                )
            ):
                raise SaveError("Повреждены снимки часов в сохранении")
            snapshots.append((float(item[0]), float(item[1])))

    session = GameSession(
        variant,
        initial_position=initial,
        mode=mode,
        ai_level=raw_level,
        human_color=human_color,
    )
    try:
        for index, raw_move in enumerate(raw_moves):
            if snapshots is not None:
                session.clocks[WHITE], session.clocks[BLACK] = snapshots[index]
            session.apply_move(_move_from_dict(raw_move))
    except (SaveError, ValueError) as exc:
        raise SaveError(f"История партии не соответствует правилам: {exc}") from exc
    session.clocks[WHITE] = clocks[WHITE]
    session.clocks[BLACK] = clocks[BLACK]

    manual = data.get("manual_outcome")
    if manual is not None:
        if (
            not isinstance(manual, dict)
            or manual.get("reason") != "resign"
            or not _is_color(manual.get("winner"))
        ):
            raise SaveError("Повреждён результат партии")
        session.manual_outcome = Outcome(
            winner=manual["winner"], reason="resign"
        )
    return session


# ---------------------------------------------------------------------- редактор
@dataclass(frozen=True, slots=True)
class EditorPosition:
    """Позиция, сохранённая из редактора поля."""

    board: Board
    turn: Color
    variant_key: str


def save_editor_position(position: EditorPosition, path: Path) -> None:
    """Сохранить позицию редактора в JSON."""

    payload = {
        "format": POSITION_FORMAT,
        "version": FORMAT_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "variant": position.variant_key,
        "board": position.board.key(),
        "turn": position.turn,
    }
    _atomic_write_json(Path(path), payload)


def load_editor_position(path: Path) -> EditorPosition:
    """Загрузить позицию редактора."""

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SaveError("Сохранённая позиция не найдена") from exc
    except (OSError, ValueError) as exc:
        raise SaveError("Не удалось прочитать сохранённую позицию") from exc
    if (
        not isinstance(data, dict)
        or data.get("format") != POSITION_FORMAT
        or data.get("version") != FORMAT_VERSION
    ):
        raise SaveError("Неизвестный формат позиции")
    turn = data.get("turn")
    if not _is_color(turn):
        raise SaveError("Повреждена активная сторона позиции")
    variant_key = data.get("variant", "russian")
    try:
        get_variant(str(variant_key))
    except KeyError as exc:
        raise SaveError("Неизвестный вариант правил в позиции") from exc
    try:
        board = Board.from_key(str(data.get("board", "")))
    except ValueError as exc:
        raise SaveError("Повреждена доска позиции") from exc
    return EditorPosition(board, turn, str(variant_key))
