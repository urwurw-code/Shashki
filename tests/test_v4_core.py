"""Тесты 4.0: сильная подсказка, 14 тем, оформления, стили шашек, AppState."""

from __future__ import annotations

import dataclasses
import json
import threading

import pygame as pg
import pytest

from checkers import paths, storage
from checkers.ai import SearchCancelled
from checkers.ai.hint import HintEngine, rich_evaluate
from checkers.config import (
    BUILTIN_THEME_KEYS,
    AppSettings,
    UISettings,
)
from checkers.engine import BLACK, PODAVKI, RUSSIAN, WHITE, Piece, RuleEngine
from checkers.game import GameSession
from checkers.ui.board_view import BoardRenderer
from checkers.ui.layouts import LAYOUT_KEYS, LAYOUT_LIST, render_background
from checkers.ui.pieces import PIECE_STYLE_KEYS, PIECE_STYLE_LIST
from checkers.ui.themes import (
    COLOR_FIELDS,
    CORE_COLOR_FIELDS,
    Theme,
    ThemeManager,
    contrast_ratio,
    validate_theme_data,
)
from tests.conftest import pos


# ---------------------------------------------------------------------- темы
def test_builtin_themes_are_fourteen_and_contrasty():
    manager = ThemeManager()
    assert len(manager.builtin) == 14
    assert tuple(manager.builtin) == BUILTIN_THEME_KEYS
    assert len(manager.light_keys) == 7
    assert len(manager.dark_keys) == 7
    names = [theme.name for theme in manager.builtin.values()]
    assert len(set(names)) == 14
    for key, theme in manager.builtin.items():
        assert theme.builtin is True and theme.key == key and theme.type in ("light", "dark")
        colors = theme.colors
        assert set(colors) == set(COLOR_FIELDS)
        assert all(isinstance(value, str) and value.startswith("#") for value in colors.values())
        assert theme.warnings() == [], (key, theme.warnings())
        assert contrast_ratio(theme.text, theme.bg) >= 4.5
        assert contrast_ratio(theme.text, theme.surface) >= 4.5
        assert contrast_ratio(theme.accent_text, theme.accent) >= 4.5
        assert theme.board_light != theme.board_dark
        assert theme.piece_white != theme.piece_black
        for field in CORE_COLOR_FIELDS:
            assert getattr(theme, field)
        palette = theme.palette()
        assert palette.name == key
        assert palette.board_light != palette.board_dark
        assert palette.hint_arrow
    # Просимый пример списка: 7 светлых и 7 тёмных, с узнаваемыми именами.
    assert manager.get("light").name == "Classic Light"
    assert manager.get("dark").name == "Classic Dark"
    assert manager.get("midnight").name == "Midnight"
    assert manager.get("mono_light").name == "Mono Light"


def test_theme_json_validation_import_export_and_user_files(tmp_path):
    manager = ThemeManager(tmp_path / "themes")
    payload = {"name": "My Theme", "type": "dark", "colors": dict(manager.get("dark").colors)}
    assert validate_theme_data(payload) == []
    assert validate_theme_data("bad")
    errors = validate_theme_data({
        "name": "", "type": "neon", "colors": {"bg": "oops", "accent": 12},
    })
    assert len(errors) >= 4
    with pytest.raises(ValueError):
        Theme.from_dict({"name": "x", "type": "dark", "colors": {"bg": "oops"}})
    with pytest.raises(ValueError):
        Theme.from_dict({"name": "", "type": "dark", "colors": {}})

    base = manager.get("paper").clone(name="Моя тема")
    base.accent = "#2255aa"
    key = manager.save_user_theme(base, name="Моя тема")
    assert key == "user_theme_Моя тема"
    file = tmp_path / "themes" / f"{key}.json"
    assert file.is_file()
    data = json.loads(file.read_text(encoding="utf-8"))
    assert data["name"] == "Моя тема" and data["type"] == "light"
    assert data["colors"]["accent"] == "#2255aa"
    assert set(data["colors"]) >= set(COLOR_FIELDS)
    # Пользовательская тема подхватывается новым менеджером.
    reloaded = ThemeManager(tmp_path / "themes")
    assert key in reloaded.user and not reloaded.is_builtin(key)
    assert reloaded.get(key).accent == "#2255aa"
    assert reloaded.get(key).type == "light"
    assert contrast_ratio(reloaded.get(key).text, reloaded.get(key).bg) >= 4.5

    # Экспорт/импорт через JSON-файл.
    export_path = tmp_path / "export.json"
    reloaded.export_theme("midnight", export_path)
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported["name"] == "Midnight" and exported["type"] == "dark"
    assert "colors" in exported
    validate_theme_data(exported)
    imported = reloaded.import_theme(export_path)
    assert imported.name == "Midnight" and imported.key in reloaded.user
    assert imported.colors["bg"] == reloaded.builtin["midnight"].colors["bg"]
    with pytest.raises(ValueError):
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps({"name": "x", "type": "dark", "colors": {"bg": "nope"}}), encoding="utf-8")
        reloaded.import_theme(bad)

    # Встроенные темы удалить нельзя; пользовательскую — можно.
    assert reloaded.delete_user_theme("dark") is False
    assert reloaded.delete_user_theme(key) is True
    assert not file.exists()
    assert key not in reloaded.all_themes


def test_settings_new_schema_migration_and_geometry(tmp_path):
    settings = AppSettings(
        theme="user_theme_Моя тема", ui_layout="cards", pieces_style="wood",
        hint_enabled=False, hint_time_budget=3.5,
        hint_show_explanation=False, hint_show_eval=False,
        hint_only_in_tutorial=True, hint_hotkey="J",
        player_name="Аня",
        ui=UISettings(
            window_width=1280, window_height=720, fullscreen=False,
            window_x=-120, window_y=33,
        ),
    )
    raw = settings.to_dict()
    assert raw["version"] == 1
    assert raw["hint_enabled"] is False
    assert raw["hint_time_budget"] == 3.5
    assert raw["hint_show_explanation"] is False
    assert raw["hint_show_eval"] is False
    assert raw["hint_only_in_tutorial"] is True
    assert raw["hint_hotkey"] == "j"
    assert raw["ui_layout"] == "cards"
    assert raw["pieces_style"] == "wood"
    assert raw["ui"]["window_x"] == -120 and raw["ui"]["window_y"] == 33
    again = AppSettings.from_dict(json.loads(json.dumps(raw))).normalized()
    assert again == settings.normalized()
    assert again.ui.window_x == -120 and again.ui.window_y == 33

    broken = AppSettings.from_dict({
        "ui_layout": "unknown", "pieces_style": "unknown",
        "hint_time_budget": 999, "hint_hotkey": "",
        "ui": {"window_width": 1, "window_height": 1, "window_x": "bad", "window_y": 999999},
    }).normalized()
    assert broken.ui_layout == "classic"
    assert broken.pieces_style == "classic"
    assert broken.hint_time_budget == 30.0
    assert broken.hint_hotkey == "h"
    assert broken.ui.window_width == 1024
    assert broken.ui.window_height == 768
    assert broken.ui.window_x is None and broken.ui.window_y is None
    assert broken.hint_enabled is True
    # Старый settings.json без новых полей: миграция значениями по умолчанию.
    old = AppSettings.from_dict({
        "version": 1, "variant": "english", "theme": "light",
        "ai_level": 8, "sound": False, "default_side": "black",
    }).normalized()
    assert old.variant == "english" and old.theme == "light"
    assert old.hint_enabled is True and old.hint_time_budget == 2.0
    assert old.hint_show_explanation is True and old.hint_show_eval is True
    assert old.hint_only_in_tutorial is False and old.hint_hotkey == "h"
    assert old.ui_layout == "classic" and old.pieces_style == "classic"
    assert old.ui.window_x is None and old.ui.window_y is None


# ---------------------------------------------------------------------- фоны и шашки
def test_each_layout_renders_with_every_theme():
    manager = ThemeManager()
    assert tuple(LAYOUT_KEYS) == tuple(info.key for info in LAYOUT_LIST)
    assert len(LAYOUT_KEYS) == 6 and len({info.name for info in LAYOUT_LIST}) == 6
    for theme_key, theme in manager.builtin.items():
        palette = theme.palette()
        signatures = set()
        for layout_key in LAYOUT_KEYS:
            surface = pg.Surface((320, 200))
            render_background(surface, palette, layout_key)
            raw = pg.image.tostring(surface, "RGB")
            signatures.add(raw)
        assert len(signatures) == 6, theme_key
    # Неизвестное ключ-значение безопасно откатывается к classic.
    surface = pg.Surface((320, 200))
    render_background(surface, manager.get("dark").palette(), "nope")
    assert pg.image.tostring(surface, "RGB")


def test_six_piece_styles_render_distinct_kings_on_all_themes():
    manager = ThemeManager()
    assert tuple(PIECE_STYLE_KEYS) == tuple(info.key for info in PIECE_STYLE_LIST)
    assert len(PIECE_STYLE_LIST) == 6
    for style in PIECE_STYLE_KEYS:
        for theme_key, theme in manager.builtin.items():
            palette = theme.palette()
            renderer = BoardRenderer()
            renders: dict[tuple[str, bool], bytes] = {}
            for color in (WHITE, BLACK):
                for king in (False, True):
                    surf, ax, ay = renderer.piece_surface(
                        Piece(color, king), 18, palette, style
                    )
                    assert surf.get_width() >= 20 and surf.get_height() >= 20
                    assert 0 <= ax <= surf.get_width() and 0 <= ay <= surf.get_height()
                    renders[(color, king)] = pg.image.tostring(surf, "RGBA")
            assert renders[(WHITE, False)] != renders[(BLACK, False)], (style, theme_key)
            assert renders[(WHITE, False)] != renders[(WHITE, True)], (style, theme_key)
            assert renders[(BLACK, False)] != renders[(BLACK, True)], (style, theme_key)


# ---------------------------------------------------------------------- подсказка
def test_hint_finds_mate_in_one_and_two_with_alternatives():
    engine = HintEngine("russian")
    one = engine.suggest(pos("Kc3 g7", "h8", turn=WHITE), 0.3)
    assert one.move.notation() == "c3-f6"
    assert one.is_forced_win and not one.is_forced_loss
    assert one.mate_in == 1 and one.eval > 50
    assert one.explanation.startswith("Рекомендуемый ход: c3-f6.")
    assert "Оценка:" in one.explanation
    assert one.principal_variation and one.principal_variation[0] == one.move
    assert one.depth >= 1 and one.nodes > 0 and one.elapsed > 0
    assert one.move in RuleEngine(RUSSIAN).legal_moves(pos("Kc3 g7", "h8", turn=WHITE))
    assert one.alternatives == []

    two = engine.suggest(pos("Kg1 Kg5", "a5 e3", turn=WHITE), 0.3)
    assert two.is_forced_win and two.mate_in == 2
    assert two.move in {m for m in RuleEngine(RUSSIAN).legal_moves(pos("Kg1 Kg5", "a5 e3", turn=WHITE))}
    assert len(two.alternatives) >= 1
    assert two.move not in two.alternatives
    assert set(two.equal_moves) == {two.move, *two.alternatives}
    assert all(m.is_capture is not None for m in two.equal_moves)
    assert len(two.principal_variation) >= 2
    assert "Главная линия" in two.explanation
    assert len(two.explanation.split(".")) <= 8  # короткий разбор


def test_hint_podavki_gives_away_and_reports_forced_loss():
    pod_position = pos("Ke5", "d4 a1", turn=WHITE)
    pod = HintEngine("podavki").suggest(pod_position, 0.3)
    assert pod.move.notation() == "e5:b2"
    assert pod.is_forced_win and pod.eval > 50
    assert "подставляет под взятие" in pod.explanation
    assert "Главная линия" in pod.explanation
    # Передача GameSession: вариант берётся из состояния.
    session = GameSession(PODAVKI, initial_position=pod_position, mode="pvp")
    from_session = HintEngine().suggest(session, 0.25)
    assert from_session.move.notation() == "e5:b2"
    assert from_session.is_forced_win
    assert rich_evaluate(pod_position, PODAVKI) == -rich_evaluate(pod_position, RUSSIAN)

    lost_position = pos("Kh8", "Ka1 Kb2 Kc3", turn=WHITE)
    lost = HintEngine("russian").suggest(lost_position, 0.3)
    assert lost.is_forced_loss and lost.eval < -50
    assert lost.move.notation() == "h8-e5"
    assert lost.explanation.startswith("Позиция проигрышная, лучший ход — h8-e5, оценка: ")
    assert "Почему:" in lost.explanation

    with pytest.raises(ValueError):
        # В терминальной позиции ходов нет — подсказка не предлагает ход.
        empty = pos("c3", "e5", turn=WHITE)
        session = GameSession("podavki", initial_position=empty, mode="pvp")
        session.apply_move(next(m for m in session.legal_moves() if m.notation() == "c3-d4"))
        session.apply_move(next(m for m in session.legal_moves() if m.notation() == "e5:c3"))
        HintEngine("podavki").suggest(session, 0.1)


def test_hint_calculation_is_cancellable():
    start = RuleEngine(RUSSIAN).initial_position()
    preset = threading.Event()
    preset.set()
    with pytest.raises(SearchCancelled):
        HintEngine("russian").suggest(start, 1.0, cancel_event=preset)

    event = threading.Event()
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            HintEngine("russian").suggest(start, 5.0, cancel_event=event)
            outcome["error"] = None
        except BaseException as exc:  # noqa: BLE001
            outcome["error"] = exc

    worker = threading.Thread(target=run)
    timer = threading.Timer(0.03, event.set)
    worker.start()
    timer.start()
    worker.join(timeout=3.0)
    timer.cancel()
    assert not worker.is_alive()
    assert isinstance(outcome.get("error"), SearchCancelled)


# ---------------------------------------------------------------------- полное состояние
def test_app_state_roundtrip_backup_bak_and_app_log(tmp_path):
    root = tmp_path / "data"
    settings = AppSettings(
        theme="forest", ui_layout="glass", pieces_style="pixel",
        hint_hotkey="j", player_name="Аня",
        ui=UISettings(
            window_width=1100, window_height=700,
            window_x=10, window_y=20,
        ),
    )
    state = storage.AppState(settings=settings, autosave_path=None)
    snapshot = storage.save_all_state(state, root)
    assert snapshot.settings == settings.normalized()
    assert snapshot.autosave_path is None
    loaded = storage.load_all_state(root)
    assert loaded.settings == settings.normalized()
    assert loaded.autosave_path is None
    main_file = paths.settings_path(root)
    assert json.loads(main_file.read_text(encoding="utf-8"))["theme"] == "forest"

    # Перед перезаписью старая версия уходит в settings.json.bak.
    changed = dataclasses.replace(settings, theme="ocean")
    storage.save_all_state(storage.AppState(settings=changed), root)
    backup_file = paths.settings_backup_path(root)
    assert backup_file.exists()
    assert json.loads(backup_file.read_text(encoding="utf-8"))["theme"] == "forest"
    assert json.loads(main_file.read_text(encoding="utf-8"))["theme"] == "ocean"

    # Автосохранение отражается ссылкой AppState.
    session = GameSession("russian", mode="pvp")
    session.apply_move(session.legal_moves()[0])
    storage.autosave_game(session, paths.autosave_path(root))
    linked = storage.load_all_state(root)
    assert linked.autosave_path == paths.autosave_path(root)
    assert storage.load_autosave(paths.autosave_path(root)) is not None

    # Повреждённый settings.json восстанавливается из .bak.
    main_file.write_text("{broken", encoding="utf-8")
    restored = storage.load_all_state(root)
    assert restored.settings.theme == "forest"
    assert json.loads(main_file.read_text(encoding="utf-8"))["theme"] == "forest"
    log_file = paths.app_log_path(root)
    assert log_file.exists()
    log_text = log_file.read_text(encoding="utf-8")
    assert "settings.json" in log_text
    assert "Настройки сохранены" in log_text and "Настройки загружены" in log_text
    assert "восстановлен" in log_text

    # Без .bak при повреждении — значения по умолчанию, без исключения.
    bare = tmp_path / "bare" / "settings.json"
    bare.parent.mkdir()
    bare.write_text("not-json", encoding="utf-8")
    assert storage.load_settings(bare) == AppSettings().normalized()
