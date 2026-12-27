"""Единое хранилище пользовательских данных и сохранений партий.

Здесь находятся атомарная запись JSON, настройки с резервной копией,
новый формат сохранения партии (format_version 1), автосохранение и список
сохранённых партий. UI и игровые сцены не работают с файлами напрямую.
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TYPE_CHECKING

from . import paths
from .config import AppSettings
from .engine import BLACK, WHITE, Board, Color, Move, Outcome, get_variant, parse_square, position_from_fen, position_to_fen, square_name
from .names import normalize_display_name, normalize_player_name

if TYPE_CHECKING:  # pragma: no cover
    from .game.session import GameSession

logger = logging.getLogger(__name__)

SAVE_FORMAT_VERSION = 1
POSITION_FORMAT = "shashki-position"
POSITION_FORMAT_VERSION = 1
LEGACY_SAVE_FORMAT = "shashki-save"
MAX_SAVED_GAMES = 50
MAX_HISTORY_EVENTS = 5000


class SaveError(Exception):
    """Файл сохранения отсутствует, повреждён или несовместим."""


# ---------------------------------------------------------------------- низкоуровневый ввод-вывод
def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    try:
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def atomic_write_json(path: Path | str, payload: dict[str, Any]) -> None:
    """Публичная обёртка атомарной записи JSON (временный файл + os.replace)."""

    _atomic_write_json(Path(path), payload)


def atomic_write_text(path: Path | str, text: str) -> None:
    """Атомарно записать текст (используется и прогрессом обучения)."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise SaveError(f"Не удалось прочитать JSON-файл {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise SaveError(f"Файл {path.name} должен содержать JSON-объект")
    return data


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


# ---------------------------------------------------------------------- настройки
def _app_log(data_dir: Path, message: str) -> None:
    """Записать диагностическое событие настроек в logs/app.log."""

    try:
        target = paths.app_log_path(data_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with target.open("a", encoding="utf-8") as stream:
            stream.write(f"{stamp} | {message}\n")
    except OSError:
        logger.debug("Не удалось записать logs/app.log", exc_info=True)


def _copy_atomic(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    try:
        temp.write_bytes(source.read_bytes())
        os.replace(temp, target)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def settings_exist(path: Path | str | None = None) -> bool:
    target = Path(path) if path is not None else paths.settings_path()
    return target.exists()


def load_settings(path: Path | str | None = None) -> AppSettings:
    """Прочитать settings.json.

    При повреждённом JSON настройки восстанавливаются из ``settings.json.bak``;
    если и его нет (или он тоже повреждён), возвращаются значения по умолчанию
    с записью в лог. Недостающие поля дополняются значениями по умолчанию.
    """

    target = Path(path) if path is not None else paths.settings_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        _app_log(target.parent, "settings.json не найден — используются значения по умолчанию")
        return AppSettings().normalized()
    except OSError as exc:
        logger.warning("Не удалось прочитать настройки %s: %s", target, exc)
        return AppSettings().normalized()
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("корневой элемент не является объектом")
    except (ValueError, TypeError) as exc:
        backup = target.with_name(target.name + ".bak")
        logger.warning("Файл настроек повреждён: %s; пробуем %s", exc, backup.name)
        _app_log(target.parent, f"settings.json повреждён ({exc}) — попытка восстановления из settings.json.bak")
        try:
            backup_raw = backup.read_text(encoding="utf-8")
            backup_data = json.loads(backup_raw)
            if not isinstance(backup_data, dict):
                raise ValueError("резервная копия не является объектом")
        except (OSError, ValueError, TypeError) as backup_error:
            logger.warning(
                "Резервная копия настроек недоступна (%s); используются значения по умолчанию",
                backup_error,
            )
            _app_log(target.parent, "Резервная копия settings.json.bak недоступна — значения по умолчанию")
            return AppSettings().normalized()
        try:
            atomic_write_text(target, backup_raw)
        except OSError as restore_error:
            logger.warning("Не удалось восстановить settings.json из .bak: %s", restore_error)
            _app_log(target.parent, f"Не удалось восстановить settings.json из .bak: {restore_error}")
        else:
            logger.info("settings.json восстановлен из settings.json.bak")
            _app_log(target.parent, "settings.json восстановлен из settings.json.bak")
        parsed = AppSettings.from_dict(backup_data).normalized()
        _app_log(target.parent, "Настройки загружены из резервной копии")
        return parsed
    settings = AppSettings.from_dict(data).normalized()
    _app_log(target.parent, "Настройки загружены")
    return settings


def save_settings(settings: AppSettings, path: Path | str | None = None) -> None:
    """Атомарно записать настройки, сохранив предыдущую версию в .bak."""

    target = Path(path) if path is not None else paths.settings_path()
    normalized = settings.normalized()
    backup = target.with_name(target.name + ".bak")
    if target.exists():
        try:
            _copy_atomic(target, backup)
        except OSError as exc:
            logger.warning("Не удалось сохранить резервную копию настроек %s: %s", backup, exc)
    _atomic_write_json(target, normalized.to_dict())
    _app_log(target.parent, "Настройки сохранены в settings.json")


def ensure_storage(data_dir: Path | str | None = None) -> Path:
    """Создать структуру данных и файлы по умолчанию при первом запуске."""

    root = paths.ensure_data_layout(data_dir)
    settings_file = paths.settings_path(root)
    if not settings_file.exists():
        save_settings(AppSettings(), settings_file)
    progress_file = paths.tutorial_progress_path(root)
    if not progress_file.exists():
        try:
            from .tutorial import TutorialProgress

            atomic_write_text(
                progress_file,
                json.dumps(TutorialProgress().to_dict(), ensure_ascii=False, indent=2),
            )
        except Exception:  # noqa: BLE001 - прогресс не должен мешать запуску
            logger.debug("Не удалось создать tutorial_progress.json", exc_info=True)
    return root


@dataclass(slots=True)
class AppState:
    """Полное сохраняемое состояние приложения.

    ``settings`` — все настройки (включая тему, оформление, стиль шашек, окно,
    подсказку и сеть); ``autosave_path`` — ссылка на незавершённое
    автосохранение партии, если оно есть.
    """

    settings: AppSettings = field(default_factory=AppSettings)
    autosave_path: Path | None = None

    def __post_init__(self) -> None:
        if self.autosave_path is not None:
            self.autosave_path = Path(self.autosave_path)


def save_all_state(
    app_state: AppState, data_dir: Path | str | None = None
) -> AppState:
    """Атомарно сохранить настройки и вернуть снимок AppState.

    Автосохранение партии к этому моменту уже записано игровым циклом; здесь
    фиксируется ссылка на него. Если ``data_dir`` не передан, используется
    папка данных по умолчанию.
    """

    if not isinstance(app_state, AppState):
        raise TypeError("save_all_state ожидает AppState")
    root = (
        Path(data_dir) if data_dir is not None else paths.resolve_data_dir(None)
    )
    paths.ensure_data_layout(root)
    settings = app_state.settings.normalized()
    save_settings(settings, paths.settings_path(root))
    autosave = paths.autosave_path(root)
    snapshot = AppState(
        settings=settings,
        autosave_path=autosave if autosave.exists() else None,
    )
    _app_log(root, "Полное состояние приложения сохранено")
    return snapshot


def load_all_state(data_dir: Path | str | None = None) -> AppState:
    """Прочитать настройки и обнаружить автосохранение партии."""

    root = paths.resolve_data_dir(data_dir)
    settings = load_settings(paths.settings_path(root))
    autosave = paths.autosave_path(root)
    return AppState(
        settings=settings,
        autosave_path=autosave if autosave.exists() else None,
    )


# ---------------------------------------------------------------------- состояние партии в JSON
def _player_to_dict(player: Any) -> dict[str, Any]:
    kind = str(getattr(player, "kind", "human") or "human")
    raw_name = getattr(player, "name", "Игрок")
    shown_name = normalize_display_name(raw_name) if kind == "ai" else normalize_player_name(raw_name)
    data: dict[str, Any] = {"name": shown_name, "type": kind}
    if kind == "ai":
        data["level"] = getattr(player, "level", None)
    return data


def _player_from_dict(data: Any, *, default_kind: str = "human", default_level: int | None = None) -> Any:
    from .game.session import PlayerInfo

    if not isinstance(data, dict):
        raise SaveError("Повреждено описание игрока")
    raw_kind = data.get("type", data.get("kind", default_kind))
    if raw_kind not in ("human", "ai", "network"):
        raise SaveError("Неизвестный тип игрока в сохранении")
    name = (
        normalize_display_name(data.get("name", "Игрок"))
        if raw_kind == "ai" else normalize_player_name(data.get("name", "Игрок"))
    )
    level = None
    if raw_kind == "ai":
        raw_level = data.get("level", default_level)
        if not isinstance(raw_level, int) or isinstance(raw_level, bool) or not 1 <= raw_level <= 10:
            raise SaveError("Повреждён уровень ИИ у игрока")
        level = raw_level
    return PlayerInfo(name, raw_kind, level)


def _event_from_history(entry: Any, ts: str) -> dict[str, Any]:
    from .game.session import SideSwitchEntry

    if isinstance(entry, SideSwitchEntry):
        return {
            "type": "side_switch",
            "ts": ts,
            "human_color_after": entry.after_human_color,
        }
    move = entry.move
    return {
        "type": "move",
        "from": square_name(move.start),
        "to": square_name(move.end),
        "captures": [square_name(coord) for coord in move.captures],
        "path": [square_name(coord) for coord in move.path],
        "promoted": bool(move.promoted),
        "by_ai": bool(getattr(entry, "by_ai", False)),
        "ts": ts,
    }


def save_game(session: "GameSession", path: Path | str, *, saved_at: datetime | None = None) -> Path:
    """Сохранить партию в новом формате format_version 1.

    ``move_history`` содержит ходы (from/to/captures/path/promoted/by_ai/ts)
    и события ``side_switch``. Дополнительные поля (исходные игроки, снимки
    часов, manual_outcome) нужны для точной отмены и восстановления партии.
    """

    target = Path(path)
    moment = saved_at or _utc_now()
    ts = _iso(moment)
    game: dict[str, Any] = {
        "ruleset": session.variant.key,
        "mode": session.mode,
        "ai_level": session.ai_level,
        "network": bool(getattr(session, "network_game", False)),
        "players": {WHITE: _player_to_dict(session.players[WHITE]), BLACK: _player_to_dict(session.players[BLACK])},
        "initial_players": {
            WHITE: _player_to_dict(session.initial_players[WHITE]),
            BLACK: _player_to_dict(session.initial_players[BLACK]),
        },
        "initial_human_color": session.initial_human_color,
        "current_human_color": session.human_color,
        "initial_position": position_to_fen(session.initial_position),
        "current_position": position_to_fen(session.position),
        "side_to_move": session.turn,
        "move_history": [_event_from_history(entry, ts) for entry in session.timeline],
        "undo_stack_size": len(session.timeline),
        "clock": {
            "white": round(float(session.clocks[WHITE]), 3),
            "black": round(float(session.clocks[BLACK]), 3),
            "enabled": bool(session.clocks[WHITE] or session.clocks[BLACK]),
        },
        "clock_snapshots": [
            [round(entry.before_clocks[0], 3), round(entry.before_clocks[1], 3)]
            for entry in session.history
        ],
    }
    if session.manual_outcome is not None:
        game["manual_outcome"] = {
            "winner": session.manual_outcome.winner,
            "reason": session.manual_outcome.reason,
        }
    payload = {"format_version": SAVE_FORMAT_VERSION, "saved_at": ts, "game": game}
    _atomic_write_json(target, payload)
    return target


def _move_from_event(event: Any) -> "Move":
    if not isinstance(event, dict):
        raise SaveError("Повреждённая запись хода")
    try:
        start = parse_square(str(event["from"]))
        end = parse_square(str(event["to"]))
        captures_raw = event.get("captures", [])
        if not isinstance(captures_raw, list):
            raise TypeError("captures не список")
        captures = tuple(parse_square(str(item)) for item in captures_raw)
        path_raw = event.get("path")
        if path_raw is None:
            path = (end,)
        elif isinstance(path_raw, list):
            path = tuple(parse_square(str(item)) for item in path_raw)
        else:
            raise TypeError("path не список")
        promoted = bool(event.get("promoted", False))
        return Move(start, path, captures, promoted)
    except (KeyError, TypeError, ValueError) as exc:
        raise SaveError(f"Некорректный ход в сохранении: {exc}") from exc


def _raw_move_from_legacy(data: Any) -> Move:
    def coord(value: Any) -> tuple[int, int]:
        if (
            not isinstance(value, (list, tuple)) or len(value) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 8 for v in value)
        ):
            raise SaveError("Повреждённые координаты в файле сохранения")
        return int(value[0]), int(value[1])

    if not isinstance(data, dict):
        raise SaveError("Повреждённая запись хода")
    try:
        return Move(
            start=coord(data["start"]),
            path=tuple(coord(item) for item in data["path"]),
            captures=tuple(coord(item) for item in data.get("captures", [])),
            promoted=bool(data.get("promoted", False)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SaveError(f"Некорректный ход в сохранении: {exc}") from exc


def _position_from_legacy(data: Any):
    from .engine import Position

    if not isinstance(data, dict):
        raise SaveError("Повреждённое описание позиции")
    board_key = data.get("board")
    turn = data.get("turn")
    quiet = data.get("quiet_plies", 0)
    if not isinstance(board_key, str) or len(board_key) != 64:
        raise SaveError("Повреждённая доска в сохранении")
    if turn not in (WHITE, BLACK):
        raise SaveError("Повреждённая сторона хода в сохранении")
    if not isinstance(quiet, int) or isinstance(quiet, bool) or quiet < 0:
        raise SaveError("Повреждённый счётчик тихих ходов")
    try:
        board = Board.from_key(board_key)
    except ValueError as exc:
        raise SaveError(f"Не удалось восстановить доску: {exc}") from exc
    return Position(board, turn, quiet)


def _load_legacy_game(data: dict[str, Any]) -> "GameSession":
    """Загрузить старый формат shashki-save (совместимость с v1/v2)."""

    from .game.session import GameSession

    try:
        variant = get_variant(str(data.get("variant", "")))
    except KeyError as exc:
        raise SaveError("В сохранении указан неизвестный вариант правил") from exc
    mode = data.get("mode")
    if mode not in ("ai", "pvp"):
        raise SaveError("В сохранении указан неизвестный режим игры")
    human_color = data.get("human_color", WHITE)
    if human_color not in (WHITE, BLACK):
        raise SaveError("В сохранении указан неизвестный цвет игрока")
    raw_level = data.get("ai_level", 4)
    if not isinstance(raw_level, int) or isinstance(raw_level, bool):
        raise SaveError("Повреждён уровень ИИ")
    try:
        get_level = __import__("checkers.ai", fromlist=["get_level"]).get_level
        get_level(raw_level)
    except ValueError as exc:
        raise SaveError("Некорректный уровень ИИ в сохранении") from exc
    initial = _position_from_legacy(data.get("initial"))
    raw_moves = data.get("moves", [])
    if not isinstance(raw_moves, list) or len(raw_moves) > MAX_HISTORY_EVENTS:
        raise SaveError("Повреждён или слишком длинен список ходов")
    clocks = {WHITE: 0.0, BLACK: 0.0}
    raw_clocks = data.get("clocks", {})
    if isinstance(raw_clocks, dict):
        for color in (WHITE, BLACK):
            value = raw_clocks.get(color, 0.0)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                clocks[color] = float(value)
    raw_snapshots = data.get("clock_snapshots")
    snapshots = None
    if raw_snapshots is not None:
        if not isinstance(raw_snapshots, list) or len(raw_snapshots) != len(raw_moves):
            raise SaveError("Повреждены снимки часов в сохранении")
        snapshots = []
        for item in raw_snapshots:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise SaveError("Повреждены снимки часов в сохранении")
            snapshots.append((float(item[0]), float(item[1])))
    session = GameSession(variant, initial_position=initial, mode=mode, ai_level=raw_level, human_color=human_color)
    try:
        for index, raw_move in enumerate(raw_moves):
            if snapshots is not None:
                session.clocks[WHITE], session.clocks[BLACK] = snapshots[index]
            session.apply_move(_raw_move_from_legacy(raw_move))
    except (SaveError, ValueError) as exc:
        raise SaveError(f"История партии не соответствует правилам: {exc}") from exc
    session.clocks[WHITE] = clocks[WHITE]
    session.clocks[BLACK] = clocks[BLACK]
    manual = data.get("manual_outcome")
    if manual is not None:
        if not isinstance(manual, dict) or manual.get("reason") != "resign" or manual.get("winner") not in (WHITE, BLACK):
            raise SaveError("Повреждён результат партии")
        session.manual_outcome = Outcome(winner=manual["winner"], reason="resign")
    return session


def _load_new_game(data: dict[str, Any]) -> "GameSession":
    from .game.session import GameSession

    raw_version = data.get("format_version")
    if not isinstance(raw_version, int) or isinstance(raw_version, bool) or raw_version != SAVE_FORMAT_VERSION:
        raise SaveError("Неподдерживаемая версия формата сохранения")
    game = data.get("game")
    if not isinstance(game, dict):
        raise SaveError("В файле сохранения нет раздела game")
    try:
        variant = get_variant(str(game.get("ruleset", "")))
    except KeyError as exc:
        raise SaveError("В сохранении указан неизвестный вариант правил") from exc
    mode = game.get("mode")
    if mode not in ("ai", "pvp"):
        raise SaveError("В сохранении указан неизвестный режим игры")
    raw_level = game.get("ai_level", 4)
    if not isinstance(raw_level, int) or isinstance(raw_level, bool) or not 1 <= raw_level <= 10:
        raise SaveError("Повреждён уровень ИИ в сохранении")
    raw_players = game.get("players")
    if not isinstance(raw_players, dict) or any(color not in raw_players for color in (WHITE, BLACK)):
        raise SaveError("В сохранении не указаны игроки за белых и чёрных")
    players = {
        color: _player_from_dict(raw_players[color], default_kind="ai" if mode == "ai" else "human", default_level=raw_level)
        for color in (WHITE, BLACK)
    }
    raw_initial_players = game.get("initial_players")
    if isinstance(raw_initial_players, dict) and all(color in raw_initial_players for color in (WHITE, BLACK)):
        initial_players = {
            color: _player_from_dict(raw_initial_players[color], default_kind="ai" if mode == "ai" else "human", default_level=raw_level)
            for color in (WHITE, BLACK)
        }
    else:
        initial_players = dict(players)
    initial_human = game.get("initial_human_color")
    if initial_human not in (WHITE, BLACK):
        if mode == "ai":
            initial_human = next((c for c in (WHITE, BLACK) if initial_players[c].kind == "human"), WHITE)
        else:
            initial_human = WHITE
    current_human = game.get("current_human_color")
    if current_human not in (WHITE, BLACK):
        current_human = initial_human
    try:
        initial_position = position_from_fen(str(game.get("initial_position", "")))
    except (ValueError, TypeError) as exc:
        raise SaveError(f"Некорректная начальная позиция: {exc}") from exc
    current_position = None
    if "current_position" in game:
        try:
            current_position = position_from_fen(str(game.get("current_position", "")))
        except (ValueError, TypeError) as exc:
            raise SaveError(f"Некорректная текущая позиция: {exc}") from exc
    raw_events = game.get("move_history")
    if not isinstance(raw_events, list):
        raise SaveError("В сохранении отсутствует история ходов")
    if len(raw_events) > MAX_HISTORY_EVENTS:
        raise SaveError("Слишком длинная история ходов")
    raw_clocks = game.get("clock", {})
    clocks = {WHITE: 0.0, BLACK: 0.0}
    if isinstance(raw_clocks, dict):
        for color, key in ((WHITE, "white"), (BLACK, "black")):
            value = raw_clocks.get(key, 0.0)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                clocks[color] = float(value)
    raw_snapshots = game.get("clock_snapshots")
    snapshots = None
    move_events_count = sum(1 for ev in raw_events if isinstance(ev, dict) and ev.get("type", "move") != "side_switch")
    if raw_snapshots is not None:
        if not isinstance(raw_snapshots, list) or len(raw_snapshots) != move_events_count:
            raise SaveError("Повреждены снимки часов в сохранении")
        snapshots = []
        for item in raw_snapshots:
            if (
                not isinstance(item, (list, tuple)) or len(item) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 for v in item)
            ):
                raise SaveError("Повреждены снимки часов в сохранении")
            snapshots.append((float(item[0]), float(item[1])))
    session = GameSession(
        variant, initial_position=initial_position, mode=mode, ai_level=raw_level,
        human_color=initial_human, players=initial_players,
        network_game=bool(game.get("network", False)),
    )
    snapshot_index = 0
    for event in raw_events:
        if not isinstance(event, dict):
            raise SaveError("Повреждённая запись истории партии")
        etype = event.get("type", "move")
        if etype == "side_switch":
            try:
                session.switch_sides()
            except ValueError as exc:
                raise SaveError(f"История партии не соответствует правилам: {exc}") from exc
            continue
        if etype not in ("move", "forward_move"):
            raise SaveError("Неизвестный тип события в истории партии")
        if snapshots is not None:
            session.clocks[WHITE], session.clocks[BLACK] = snapshots[snapshot_index]
        snapshot_index += 1
        try:
            session.apply_move(_move_from_event(event), by_ai=bool(event.get("by_ai", False)))
        except (ValueError, TypeError) as exc:
            raise SaveError(f"История партии не соответствует правилам: {exc}") from exc
    session.clocks[WHITE] = clocks[WHITE]
    session.clocks[BLACK] = clocks[BLACK]
    manual = game.get("manual_outcome")
    if manual is not None:
        if not isinstance(manual, dict) or manual.get("reason") != "resign" or manual.get("winner") not in (WHITE, BLACK):
            raise SaveError("Повреждён результат партии")
        session.manual_outcome = Outcome(winner=manual["winner"], reason="resign")
    if current_position is not None and session.position != current_position:
        raise SaveError("Текущая позиция не совпадает с историей ходов")
    side_to_move = game.get("side_to_move")
    if side_to_move is not None and side_to_move not in (WHITE, BLACK):
        raise SaveError("Повреждена сторона хода в сохранении")
    if side_to_move is not None and side_to_move != session.turn:
        raise SaveError("Сторона хода не совпадает с историей ходов")
    if session.human_color != current_human:
        raise SaveError("Текущее распределение игроков не совпадает с историей")
    current_players = {color: session.players[color] for color in (WHITE, BLACK)}
    if current_players != players:
        raise SaveError("Текущие игроки не совпадают с историей")
    return session


def load_game(path: Path | str) -> "GameSession":
    """Загрузить партию, проверив формат, историю и каждый ход правилами."""

    target = Path(path)
    try:
        data = _read_json_dict(target)
    except FileNotFoundError as exc:
        raise SaveError("Сохранённая партия не найдена") from exc
    try:
        if "format_version" in data:
            return _load_new_game(data)
        if data.get("format") == LEGACY_SAVE_FORMAT:
            return _load_legacy_game(data)
    except SaveError:
        raise
    except Exception as exc:  # noqa: BLE001 - повреждённый файл не должен ронять приложение
        raise SaveError(f"Не удалось загрузить партию: {exc}") from exc
    raise SaveError("Неизвестный формат файла сохранения")


# ---------------------------------------------------------------------- автосохранение
def autosave_game(session: "GameSession", path: Path | str | None = None) -> Path:
    """Записать текущую партию в saves/autosave.json (формат сохранения)."""

    target = Path(path) if path is not None else paths.autosave_path()
    return save_game(session, target)


def load_autosave(path: Path | str | None = None) -> "GameSession | None":
    """Вернуть сохранённую авто-партию или ``None``, если её нет/она повреждена."""

    target = Path(path) if path is not None else paths.autosave_path()
    if not target.exists():
        return None
    try:
        return load_game(target)
    except SaveError as exc:
        logger.warning("Автосохранение недоступно: %s", exc)
        return None


def clear_autosave(path: Path | str | None = None) -> None:
    """Удалить autosave.json, если он есть."""

    target = Path(path) if path is not None else paths.autosave_path()
    try:
        target.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Не удалось удалить автосохранение %s: %s", target, exc)


def archive_autosave(data_dir: Path | str | None = None) -> Path | None:
    """Переименовать autosave.json в last_finished.json после конца партии."""

    root = paths.resolve_data_dir(data_dir)
    source = paths.autosave_path(root)
    if not source.exists():
        return None
    destination = paths.last_finished_path(root)
    try:
        os.replace(source, destination)
        return destination
    except OSError as exc:
        logger.warning("Не удалось архивировать автосохранение: %s", exc)
        return None


# ---------------------------------------------------------------------- ручные сохранения
def default_save_filename(moment: datetime | None = None) -> str:
    """Имя файла по умолчанию: party_YYYY-MM-DD_HH-MM.json."""

    stamp = (moment or datetime.now()).strftime("%Y-%m-%d_%H-%M")
    return f"party_{stamp}.json"


@dataclass(frozen=True, slots=True)
class SavedGameInfo:
    """Краткое описание сохранённой партии для списка загрузки."""

    path: Path
    saved_at: str
    ruleset: str
    mode: str
    white_name: str
    black_name: str
    network: bool = False

    @property
    def filename(self) -> str:
        return self.path.name

    def display_mode(self) -> str:
        if self.network:
            return "сеть (офлайн-продолжение)"
        return "против ИИ" if self.mode == "ai" else "вдвоём"


def _describe_saved(path: Path, data: dict[str, Any]) -> SavedGameInfo | None:
    try:
        if data.get("format_version") != SAVE_FORMAT_VERSION:
            return None
        game = data.get("game")
        if not isinstance(game, dict):
            return None
        ruleset = str(game.get("ruleset", ""))
        get_variant(ruleset)
        players = game.get("players")
        if not isinstance(players, dict):
            return None
        white = players.get(WHITE, {})
        black = players.get(BLACK, {})
        if not isinstance(white, dict) or not isinstance(black, dict):
            return None
        mode = str(game.get("mode", "pvp"))
        if mode not in ("ai", "pvp"):
            return None
        return SavedGameInfo(
            path=path,
            saved_at=str(data.get("saved_at", "")),
            ruleset=ruleset,
            mode=mode,
            white_name=normalize_player_name(white.get("name", "Игрок")),
            black_name=normalize_player_name(black.get("name", "Игрок")),
            network=bool(game.get("network", False)),
        )
    except (KeyError, TypeError, ValueError):
        return None


def list_saved_games(data_dir: Path | str | None = None) -> list[SavedGameInfo]:
    """Список ручных сохранений saves/*.json (кроме служебных файлов)."""

    directory = paths.saves_dir(data_dir)
    if not directory.is_dir():
        return []
    skip = {paths.AUTOSAVE_FILENAME, paths.LAST_FINISHED_FILENAME, "position.json"}
    result: list[SavedGameInfo] = []
    for path in directory.glob("*.json"):
        if path.name in skip or path.name.startswith("."):
            continue
        try:
            data = _read_json_dict(path)
        except SaveError:
            continue
        info = _describe_saved(path, data)
        if info is not None:
            result.append(info)
    result.sort(key=lambda info: (info.saved_at, info.path.stat().st_mtime), reverse=True)
    return result


def prune_saved_games(
    data_dir: Path | str | None = None,
    *,
    limit: int = MAX_SAVED_GAMES,
    keep: Path | str | None = None,
) -> list[str]:
    """Удалить самые старые ручные сохранения сверх лимита. Вернуть имена."""

    games = list_saved_games(data_dir)
    if len(games) <= limit:
        return []
    keep_path = Path(keep).resolve() if keep is not None else None
    removable = [g for g in games if keep_path is None or g.path.resolve() != keep_path]
    excess = len(games) - limit
    removed: list[str] = []
    for info in reversed(removable):  # от самых старых к новым
        if len(removed) >= excess:
            break
        try:
            info.path.unlink()
            removed.append(info.filename)
        except OSError:
            continue
    if removed:
        logger.info("Удалены старые сохранения (лимит %d): %s", limit, ", ".join(removed))
    return removed


# ---------------------------------------------------------------------- позиция редактора
@dataclass(frozen=True, slots=True)
class EditorPosition:
    """Позиция, сохранённая из редактора поля."""

    board: Board
    turn: Color
    variant_key: str


def save_editor_position(position: EditorPosition, path: Path | str) -> Path:
    target = Path(path)
    payload = {
        "format": POSITION_FORMAT,
        "version": POSITION_FORMAT_VERSION,
        "saved_at": _iso(_utc_now()),
        "variant": position.variant_key,
        "board": position.board.key(),
        "turn": position.turn,
    }
    _atomic_write_json(target, payload)
    return target


def load_editor_position(path: Path | str) -> EditorPosition:
    target = Path(path)
    try:
        data = _read_json_dict(target)
    except FileNotFoundError as exc:
        raise SaveError("Сохранённая позиция не найдена") from exc
    if data.get("format") != POSITION_FORMAT or data.get("version") != POSITION_FORMAT_VERSION:
        raise SaveError("Неизвестный формат позиции")
    turn = data.get("turn")
    if turn not in (WHITE, BLACK):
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


__all__ = [
    "AppState",
    "EditorPosition",
    "MAX_SAVED_GAMES",
    "POSITION_FORMAT",
    "SAVE_FORMAT_VERSION",
    "SaveError",
    "SavedGameInfo",
    "archive_autosave",
    "atomic_write_json",
    "atomic_write_text",
    "autosave_game",
    "clear_autosave",
    "default_save_filename",
    "ensure_storage",
    "list_saved_games",
    "load_autosave",
    "load_all_state",
    "load_editor_position",
    "load_game",
    "load_settings",
    "prune_saved_games",
    "save_editor_position",
    "save_game",
    "save_all_state",
    "save_settings",
    "settings_exist",
]
