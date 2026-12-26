"""Тесты JSON-сохранений, позиций редактора и настроек."""

from __future__ import annotations

import json
import sys

import pytest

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
    assert raw["format"] == "shashki-save"
    assert raw["version"] == 1
    assert raw["variant"] == "brazilian"
    assert len(raw["moves"]) == 4
    assert len(raw["clock_snapshots"]) == 4

    loaded = load_game(path)
    assert loaded.variant.key == "brazilian"
    assert loaded.mode == "ai"
    assert loaded.ai_level == 6
    assert loaded.human_color == WHITE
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
    # После двух ходов ход белых; сдаются белые — побеждают чёрные.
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
    data["moves"][0]["path"] = [[0, 0]]
    data["clock_snapshots"] = [[0.0, 0.0]]
    bad = tmp_path / "tampered.json"
    bad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SaveError, match="не соответствует правилам"):
        load_game(bad)

    # Неизвестный вариант.
    data2 = json.loads(path.read_text(encoding="utf-8"))
    data2["variant"] = "martian"
    bad2 = tmp_path / "bad_variant.json"
    bad2.write_text(json.dumps(data2, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SaveError):
        load_game(bad2)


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


def test_app_settings_roundtrip_and_tolerance(tmp_path):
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
    )
    path = tmp_path / "settings.json"
    settings.save(path)
    loaded = AppSettings().load(path)
    assert loaded == settings

    # Повреждённые и частичные данные не должны ронять приложение.
    path.write_text("{broken", encoding="utf-8")
    assert AppSettings().load(path) == AppSettings()
    path.write_text("[]", encoding="utf-8")
    assert AppSettings().load(path) == AppSettings()

    partial = AppSettings.from_dict(
        {"variant": "unknown", "theme": "neon", "ai_level": 99, "sound": "false"}
    )
    assert partial.variant == "russian"
    assert partial.theme == "dark"
    assert partial.ai_level == 4
    assert partial.sound is False
    assert partial.show_hints is True
    # Неизвестные ключи игнорируются.
    assert AppSettings.from_dict({"unknown": 1}).to_dict()["variant"] == "russian"


def test_default_data_dir_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("SHASHKI_DATA_DIR", str(tmp_path / "custom"))
    assert default_data_dir() == tmp_path / "custom"
    monkeypatch.delenv("SHASHKI_DATA_DIR")
    assert default_data_dir().name == "saved"


def test_frozen_executable_keeps_data_next_to_exe(monkeypatch, tmp_path):
    monkeypatch.delenv("SHASHKI_DATA_DIR", raising=False)
    fake_exe = tmp_path / "Shashki.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert default_data_dir() == tmp_path / "saved"

    # Явное переопределение важнее расположения EXE.
    custom = tmp_path / "portable-data"
    monkeypatch.setenv("SHASHKI_DATA_DIR", str(custom))
    assert default_data_dir() == custom


def test_load_ignores_extra_metadata(tmp_path):
    session = GameSession("russian", mode="pvp")
    session.apply_move(session.legal_moves()[0])
    path = tmp_path / "game.json"
    save_game(session, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["future_field"] = {"hello": "world"}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    loaded = load_game(path)
    assert loaded.position == session.position
