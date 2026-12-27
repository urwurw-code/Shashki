"""Тесты JSON-сохранений, настроек, путей данных, автосохранения и очистки."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from checkers import paths, storage
from checkers.config import AppSettings, default_data_dir
from checkers.engine import BLACK, WHITE
from checkers.game import (
    EditorPosition,
    GameSession,
    SaveError,
    load_editor_position,
    load_game,
    save_editor_position,
    save_game,
)
from tests.conftest import pos


def _prepare_ai_session() -> GameSession:
    session = GameSession(
        "brazilian", mode="ai", ai_level=6, human_color=WHITE
    )
    for _ in range(4):
        session.tick(1.5)
        session.apply_move(session.legal_moves()[0])
    return session


def test_game_save_load_roundtrip(tmp_path):
    session = _prepare_ai_session()
    path = tmp_path / "game.json"
    save_game(session, path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["format_version"] == 1
    assert isinstance(raw["saved_at"], str)
    game = raw["game"]
    assert game["ruleset"] == "brazilian"
    assert game["mode"] == "ai"
    assert game["ai_level"] == 6
    assert game["players"]["white"]["type"] == "human"
    assert game["players"]["black"]["type"] == "ai"
    assert game["players"]["black"]["level"] == 6
    assert "ИИ" in game["players"]["black"]["name"] and "(Уровень 6)" in game["players"]["black"]["name"]
    assert len(game["move_history"]) == 4
    assert game["undo_stack_size"] == 4
    assert len(game["clock_snapshots"]) == 4
    first_move = game["move_history"][0]
    assert set(("from", "to", "captures", "ts")) <= set(first_move)
    assert len(first_move["from"]) == 2 and len(first_move["to"]) == 2
    assert isinstance(first_move["captures"], list)

    loaded = load_game(path)
    assert loaded.variant.key == "brazilian"
    assert loaded.mode == "ai"
    assert loaded.ai_level == 6
    assert loaded.human_color == WHITE
    assert loaded.players[BLACK].kind == "ai"
    assert loaded.players[BLACK].level == 6
    assert loaded.initial_position == session.initial_position
    assert loaded.position == session.position
    assert loaded.clocks == pytest.approx(session.clocks)
    assert [entry.notation for entry in loaded.history] == [
        entry.notation for entry in session.history
    ]
    assert [entry.move for entry in loaded.history] == [
        entry.move for entry in session.history
    ]
    assert loaded.outcome == session.outcome
    assert loaded.repetition_counts == session.repetition_counts

    # Отмена после загрузки должна работать так же, как в исходной партии,
    # включая восстановление часов.
    session.undo()
    loaded.undo()
    assert loaded.position == session.position
    assert loaded.clocks == pytest.approx(session.clocks)
    assert loaded.history == session.history
    assert loaded.turn == WHITE
    loaded.undo()
    assert loaded.history == []
    assert loaded.position == loaded.initial_position


def test_save_load_pvp_and_resigned_state(tmp_path):
    session = GameSession("english", mode="pvp")
    session.apply_move(session.legal_moves()[0])
    session.apply_move(session.legal_moves()[0])
    session.resign()
    path = tmp_path / "resigned.json"
    save_game(session, path)
    loaded = load_game(path)
    assert loaded.mode == "pvp"
    assert loaded.variant.key == "english"
    assert loaded.manual_outcome is not None
    assert loaded.manual_outcome.winner == BLACK
    assert loaded.manual_outcome.reason == "resign"
    assert loaded.is_resigned
    assert not loaded.can_undo()
    assert loaded.position == session.position


def test_save_load_natural_outcome_and_undo(tmp_path):
    initial = pos("Kc3 g7", "h8", turn=WHITE)
    session = GameSession("russian", initial_position=initial, mode="pvp")
    move = next(m for m in session.legal_moves() if m.notation() == "c3-f6")
    session.apply_move(move)
    assert session.outcome is not None
    path = tmp_path / "finished.json"
    save_game(session, path)
    loaded = load_game(path)
    assert loaded.outcome is not None
    assert loaded.outcome.winner == WHITE
    assert loaded.outcome.reason == "no_moves"
    loaded.undo()
    assert loaded.outcome is None
    assert loaded.position == initial


def test_loaded_unfinished_position_with_repetition_counts(tmp_path):
    initial = pos("Ka1", "Kb8", turn=WHITE)
    session = GameSession("russian", initial_position=initial, mode="pvp")
    for notation in ("a1-c3", "b8-d6", "c3-a1", "d6-b8"):
        move = next(m for m in session.legal_moves() if m.notation() == notation)
        session.apply_move(move)
    path = tmp_path / "repeat.json"
    save_game(session, path)
    loaded = load_game(path)
    key = loaded.rules.position_key(loaded.position)
    assert loaded.repetition_counts[key] == 2
    for notation in ("a1-c3", "b8-d6", "c3-a1", "d6-b8"):
        move = next(m for m in loaded.legal_moves() if m.notation() == notation)
        loaded.apply_move(move)
    assert loaded.outcome is not None
    assert loaded.outcome.reason == "repetition"


def test_missing_and_malformed_saves_raise_clear_error(tmp_path):
    with pytest.raises(SaveError):
        load_game(tmp_path / "missing.json")

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(SaveError):
        load_game(broken)

    wrong_format = tmp_path / "wrong.json"
    wrong_format.write_text('{"format": "other"}', encoding="utf-8")
    with pytest.raises(SaveError):
        load_game(wrong_format)

    wrong_version = tmp_path / "future.json"
    wrong_version.write_text('{"format_version": 99, "game": {}}', encoding="utf-8")
    with pytest.raises(SaveError, match="версия"):
        load_game(wrong_version)

    wrong_structure = tmp_path / "list.json"
    wrong_structure.write_text("[]", encoding="utf-8")
    with pytest.raises(SaveError):
        load_game(wrong_structure)


def test_tampered_move_is_rejected(tmp_path):
    session = GameSession("russian", mode="pvp")
    session.apply_move(session.legal_moves()[0])
    path = tmp_path / "game.json"
    save_game(session, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    # Меняем путь первого хода на невозможный.
    data["game"]["move_history"][0]["path"] = ["a1"]
    bad = tmp_path / "tampered.json"
    bad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SaveError, match="не соответствует правилам"):
        load_game(bad)

    # Неизвестный вариант.
    data2 = json.loads(path.read_text(encoding="utf-8"))
    data2["game"]["ruleset"] = "martian"
    bad2 = tmp_path / "bad_variant.json"
    bad2.write_text(json.dumps(data2, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SaveError):
        load_game(bad2)

    # Несовпадение current_position с историей.
    data3 = json.loads(path.read_text(encoding="utf-8"))
    data3["game"]["current_position"] = position_to_other_fen()
    bad3 = tmp_path / "bad_position.json"
    bad3.write_text(json.dumps(data3, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SaveError):
        load_game(bad3)


def position_to_other_fen() -> str:
    from checkers.engine import RuleEngine, RUSSIAN, position_to_fen

    return position_to_fen(RuleEngine(RUSSIAN).initial_position())


def test_load_ignores_extra_metadata(tmp_path):
    session = GameSession("russian", mode="pvp")
    session.apply_move(session.legal_moves()[0])
    path = tmp_path / "game.json"
    save_game(session, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["future_field"] = {"hello": "world"}
    data["game"]["future_field"] = 123
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    loaded = load_game(path)
    assert loaded.position == session.position


def test_editor_position_roundtrip_and_errors(tmp_path):
    board = pos("Kc3 g7", "h8 b6", turn=BLACK).board
    original = EditorPosition(board, BLACK, "brazilian")
    path = tmp_path / "position.json"
    save_editor_position(original, path)
    loaded = load_editor_position(path)
    assert loaded == original

    with pytest.raises(SaveError):
        load_editor_position(tmp_path / "missing.json")
    bad = tmp_path / "bad-position.json"
    bad.write_text('{"format":"shashki-position","version":1,"board":"x"}', encoding="utf-8")
    with pytest.raises(SaveError):
        load_editor_position(bad)
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(SaveError):
        load_editor_position(bad)


def test_new_settings_schema_roundtrip_and_aliases(tmp_path):
    settings = AppSettings(
        variant="english",
        theme="light",
        ai_level=9,
        flip_board=True,
        show_hints=False,
        animations=False,
        sound=False,
        show_coordinates=False,
        timers=False,
        trainer=False,
        player_name="  Алиса   Ивановна  ",
        default_side="black",
        sound_volume=0.35,
        auto_save_on_exit=False,
    )
    path = tmp_path / "settings.json"
    settings.save(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert raw["player_name"] == "Алиса Ивановна"
    assert raw["default_ruleset"] == "english"
    assert raw["last_ai_level"] == 9
    assert raw["sound_enabled"] is False
    assert raw["sound_volume"] == 0.35
    assert raw["default_side"] == "black"
    assert raw["auto_save_on_exit"] is False
    assert raw["network"]["discovery_port"] == 54321
    assert raw["network"]["tcp_port_range"] == [54322, 54330]
    assert raw["network"]["auto_accept"] is True
    assert raw["network"]["chat_enabled"] is True
    assert raw["ui"]["window_width"] == 1024
    assert raw["ui"]["window_height"] == 768
    assert raw["ui"]["fullscreen"] is False
    assert "variant" not in raw

    loaded = AppSettings().load(path)
    assert loaded == settings.normalized()
    assert loaded.default_ruleset == "english"
    assert loaded.last_ai_level == 9
    assert loaded.sound_enabled is False
    assert loaded.player_name == "Алиса Ивановна"


def test_corrupted_settings_backup_and_validation(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    # Первое сохранение создаёт файл, второе — резервную копию предыдущего.
    storage.save_settings(AppSettings(theme="light"), path)
    storage.save_settings(AppSettings(theme="dark"), path)
    backup = tmp_path / "settings.json.bak"
    assert backup.exists()
    assert json.loads(backup.read_text(encoding="utf-8"))["theme"] == "light"

    path.write_text("{broken", encoding="utf-8")
    loaded = storage.load_settings(path)
    assert loaded.theme == "light"
    assert loaded.variant == "russian"
    # Основной файл восстановлен из .bak.
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "light"
    check_path = tmp_path / "broken-no-backup" / "settings.json"
    check_path.parent.mkdir()
    check_path.write_text("{broken", encoding="utf-8")
    assert storage.load_settings(check_path) == AppSettings().normalized()

    path.write_text("[]", encoding="utf-8")
    # После восстановления .bak содержит валидную копию; load не падает.
    assert isinstance(AppSettings().load(path).theme, str)

    partial = AppSettings.from_dict({
        "default_ruleset": "podavki", "theme": "neon", "last_ai_level": 99,
        "sound_enabled": "false", "sound_volume": 5, "default_side": "x",
        "player_name": "<>&\"'", "unknown_field": 1,
        "network": {"discovery_port": -1, "tcp_port_range": [1, 0], "chat_enabled": "no"},
        "ui": {"window_width": 100, "window_height": 5000, "fullscreen": "maybe"},
    })
    assert partial.variant == "podavki"
    assert partial.theme == "dark"
    assert partial.ai_level == 4
    assert partial.sound is False
    assert partial.sound_volume == 1.0
    assert partial.default_side == "white"
    assert partial.player_name == "Игрок"
    assert partial.network.discovery_port == 54321
    assert partial.network.tcp_port_range == [54322, 54330]
    assert partial.network.chat_enabled is False
    assert partial.ui.window_width == 1024
    assert partial.ui.window_height == 768
    assert partial.ui.fullscreen is False

    # Старый формат v1/v2 тоже читается (variant/ai_level/sound).
    old = AppSettings.from_dict({
        "variant": "english", "theme": "light", "ai_level": 8,
        "sound": False, "animations": False, "timers": False,
    })
    assert old.variant == "english" and old.ai_level == 8
    assert old.sound is False and old.animations is False and old.timers is False


def test_settings_atomic_write_and_debounce(tmp_path):
    settings = AppSettings(theme="light")
    path = tmp_path / "settings.json"
    storage.save_settings(settings, path)
    assert path.exists()
    assert not (tmp_path / "settings.json.tmp").exists()
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "light"
    # Отдельный вызов load_settings совместим с путём по умолчанию.
    assert storage.load_settings(path).theme == "light"


def test_autosave_roundtrip_and_clear(tmp_path):
    session = GameSession("russian", mode="pvp")
    session.apply_move(session.legal_moves()[0])
    path = tmp_path / "saves" / "autosave.json"
    assert storage.autosave_game(session, path) == path
    loaded = storage.load_autosave(path)
    assert loaded is not None and loaded.position == session.position
    assert loaded.players == session.players
    storage.clear_autosave(path)
    assert not path.exists()
    assert storage.load_autosave(path) is None
    path.write_text("not-json", encoding="utf-8")
    assert storage.load_autosave(path) is None


def test_manual_save_listing_and_pruning(tmp_path):
    data_dir = tmp_path / "data"
    paths.ensure_data_layout(data_dir)
    for index in range(4):
        session = GameSession("russian", mode="pvp")
        session.apply_move(session.legal_moves()[0])
        storage.save_game(session, paths.saves_dir(data_dir) / f"party_{index}.json")
    games = storage.list_saved_games(data_dir)
    assert len(games) == 4
    assert all(info.filename.startswith("party_") for info in games)
    assert games[0].white_name == "Игрок 1"
    removed = storage.prune_saved_games(data_dir, limit=2)
    assert len(removed) == 2
    assert len(storage.list_saved_games(data_dir)) == 2
    # Служебные файлы не считаются ручными сохранениями.
    (paths.saves_dir(data_dir) / "autosave.json").write_text("{}", encoding="utf-8")
    (paths.saves_dir(data_dir) / "position.json").write_text("{}", encoding="utf-8")
    assert len(storage.list_saved_games(data_dir)) == 2


def test_ensure_storage_creates_layout_and_defaults(tmp_path):
    root = tmp_path / "data"
    assert storage.ensure_storage(root) == root
    for directory in (paths.saves_dir(root), paths.profiles_dir(root), paths.logs_dir(root)):
        assert directory.is_dir()
    assert paths.settings_path(root).is_file()
    assert paths.tutorial_progress_path(root).is_file()
    progress = json.loads(paths.tutorial_progress_path(root).read_text(encoding="utf-8"))
    assert progress["completed"] == []


def test_default_data_dir_resolution(monkeypatch, tmp_path):
    custom = tmp_path / "custom"
    monkeypatch.setenv("SHASHKI_DATA_DIR", str(custom))
    assert default_data_dir() == custom
    monkeypatch.delenv("SHASHKI_DATA_DIR")
    app_dir = tmp_path / "app"
    monkeypatch.setattr(paths, "application_dir", lambda: app_dir)
    assert default_data_dir() == app_dir
    # Если папка приложения недоступна для записи — системный fallback.
    blocked = tmp_path / "blocked-file"
    blocked.write_text("x", encoding="utf-8")
    fallback = tmp_path / "fallback"
    monkeypatch.setattr(paths, "application_dir", lambda: blocked)
    monkeypatch.setattr(paths, "fallback_data_dir", lambda: fallback)
    assert default_data_dir() == fallback
    assert fallback.is_dir()

    monkeypatch.setenv("SHASHKI_DATA_DIR", str(custom))
    assert default_data_dir() == custom


def test_frozen_executable_keeps_data_next_to_exe(monkeypatch, tmp_path):
    monkeypatch.delenv("SHASHKI_DATA_DIR", raising=False)
    fake_exe = tmp_path / "Shashki.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert default_data_dir() == tmp_path
    custom = tmp_path / "portable-data"
    monkeypatch.setenv("SHASHKI_DATA_DIR", str(custom))
    assert default_data_dir() == custom
