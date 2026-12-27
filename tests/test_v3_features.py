"""Тесты новых возможностей 3.0: имена, смена сторон, поддавки, сохранения."""

from __future__ import annotations

import dataclasses
import json
import random

import pytest

from checkers.ai import AIPlayer, evaluate
from checkers.engine import (
    BLACK,
    PODAVKI,
    RUSSIAN,
    WHITE,
    Outcome,
    RuleEngine,
)
from checkers.game import (
    GameSession,
    GameState,
    PlayerInfo,
    SideSwitchEntry,
)
from checkers.names import (
    normalize_display_name,
    normalize_player_name,
    unique_display_name,
    validate_player_name,
)
from checkers.storage import load_game, save_game
from tests.conftest import pos


# ---------------------------------------------------------------------- имена
def test_player_name_validation_and_normalization():
    assert validate_player_name("  Анна   Мария  ") == "Анна Мария"
    assert validate_player_name("Player_1-test 42") == "Player_1-test 42"
    assert validate_player_name("Ёжик") == "Ёжик"
    assert validate_player_name("   ") == "Игрок"
    assert validate_player_name(None) == "Игрок"

    for forbidden in ('<Аня>', 'A&B', 'say "hi"', "O'Neil", "a/b", "a\\b", "имя;"):
        with pytest.raises(ValueError):
            validate_player_name(forbidden)
    with pytest.raises(ValueError):
        validate_player_name("я" * 33)
    assert len(validate_player_name("я" * 32)) == 32

    # Мягкая нормализация для настроек/сети: запрещённое отбрасывается.
    assert normalize_player_name("  <Аня>&  ") == "Аня"
    assert normalize_player_name("<>&\"'", default="Игрок") == "Игрок"
    assert normalize_player_name("x" * 100, default="Игрок") == "x" * 32
    # Служебное имя ИИ может содержать скобки.
    assert normalize_display_name("  ИИ (Уровень 5) ") == "ИИ (Уровень 5)"


def test_duplicate_network_display_names_get_suffix():
    taken = {"PC-Alice"}
    shown = unique_display_name("PC-Alice", taken)
    assert shown == "PC-Alice (2)"
    taken.add(shown)
    assert unique_display_name("PC-Alice", taken) == "PC-Alice (3)"
    assert unique_display_name("PC-Bob", taken) == "PC-Bob"


# ---------------------------------------------------------------------- поддавки
def test_podavki_terminal_conditions_and_inverted_rules():
    engine = RuleEngine(PODAVKI)
    # В поддавках выигрывает сторона, у которой нет ходов — даже если шашки остались.
    blocked = pos("a1", "b2 c3", turn=WHITE)
    normal = RuleEngine(RUSSIAN).outcome(blocked)
    assert normal is not None and normal.winner == BLACK
    outcome = engine.outcome(blocked)
    assert outcome == Outcome(winner=WHITE, reason="no_moves")

    # Если белые отдали последнюю шашку, они первыми остались без шашек — победа.
    session = GameSession(PODAVKI, initial_position=pos("c3", "e5", turn=WHITE), mode="pvp")
    move = next(m for m in session.legal_moves() if m.notation() == "c3-d4")
    session.apply_move(move)
    assert session.outcome is None
    reply = next(m for m in session.legal_moves() if m.notation() == "e5:c3")
    session.apply_move(reply)
    assert session.outcome == Outcome(winner=WHITE, reason="no_moves")
    assert session.legal_moves() == []
    assert session.remaining(WHITE) == 0

    # Ничья по 30 полуходам без взятия и по троекратному повторению.
    quiet_position = pos("Ka1", "Kh8", turn=WHITE, quiet=30)
    outcome = engine.outcome(quiet_position)
    assert outcome == Outcome(winner=None, reason="quiet_limit")
    repeat_position = pos("Ka1", "Kh8", turn=WHITE)
    assert engine.outcome(repeat_position, repetitions=3) == Outcome(
        winner=None, reason="repetition"
    )
    assert engine.outcome(repeat_position, repetitions=1) is None


def test_podavki_requires_maximum_capture():
    engine = RuleEngine(PODAVKI)
    position = pos("a3 c3", "b4 d4 b6", turn=WHITE)
    notations = sorted(m.notation() for m in engine.legal_moves(position))
    assert notations == ["a3:c5:a7", "a3:c5:e3", "c3:a5:c7"]
    assert "c3:e5" not in notations
    # Простая при бое может стать дамкой и продолжить бой (как в русских).
    promo = pos("b6", "c7 e7", turn=WHITE)
    promo_moves = sorted(m.notation() for m in engine.legal_moves(promo))
    assert promo_moves == ["b6:d8:f6", "b6:d8:g5", "b6:d8:h4"]
    assert all(m.promoted for m in engine.legal_moves(promo))


def test_podavki_ai_plays_sensibly_and_evaluation_is_inverted():
    position = pos("c3 g3", "d4 h6", turn=WHITE)
    assert evaluate(position, PODAVKI) == -evaluate(position, RUSSIAN)

    # Ловушка: e5:c3 оставляет чёрных без ходов (они выигрывают),
    # а e5:b2 подставляет дамку под обязательное взятие a1:c3 (белые выигрывают).
    trap = pos("Ke5", "d4 a1", turn=WHITE)
    for level in (3, 4):
        ai = AIPlayer(PODAVKI, rng=random.Random(1))
        move = ai.choose_move(trap, level, time_limit=0.4)
        assert move.notation() == "e5:b2"
        assert ai.last_stats.book_used is False


# ---------------------------------------------------------------------- GameState и смена сторон
def test_game_state_side_switch_ai_undo_and_network_restriction():
    session = GameSession("russian", mode="ai", ai_level=4, human_color=WHITE)
    assert isinstance(session.state, GameState)
    assert session.players[WHITE].kind == "human"
    assert session.players[BLACK].kind == "ai"
    legal_before = [m.notation() for m in session.legal_moves()]
    position_before = session.position
    turn_before = session.turn
    assert session.is_ai_turn is False

    entry = session.switch_sides()
    assert isinstance(entry, SideSwitchEntry)
    assert session.human_color == BLACK and session.ai_color == WHITE
    assert session.is_ai_turn is True
    assert session.players[BLACK].kind == "human"
    assert session.players[WHITE].kind == "ai"
    assert session.players[BLACK].name == "Игрок"
    assert session.players[WHITE].name == "ИИ (Уровень 4)"
    # Позиция, очередь хода и легальные ходы не изменились.
    assert session.position == position_before
    assert session.turn == turn_before
    assert [m.notation() for m in session.legal_moves()] == legal_before
    assert session.history == []
    assert session.timeline == [entry]
    assert session.can_undo() is True

    removed = session.undo()
    assert removed is entry
    assert session.human_color == WHITE
    assert session.players[WHITE].kind == "human"
    assert session.timeline == []
    assert not session.can_undo()

    # В сетевой партии смена сторон после старта запрещена.
    network_session = GameSession("russian", mode="pvp", network_game=True)
    assert network_session.can_switch_sides is False
    with pytest.raises(ValueError):
        network_session.switch_sides()


def test_pvp_side_switch_keeps_turn_and_swaps_players():
    session = GameSession(
        "russian", mode="pvp",
        players={WHITE: PlayerInfo("Аня", "human"), BLACK: PlayerInfo("Боря", "human")},
        human_color=WHITE,
    )
    first = session.legal_moves()[0]
    session.apply_move(first)
    turn_before = session.turn  # чёрные
    position_before = session.position
    legal_before = [m.notation() for m in session.legal_moves()]
    entry = session.switch_sides()
    assert isinstance(entry, SideSwitchEntry)
    assert session.turn == turn_before
    assert session.position == position_before
    assert [m.notation() for m in session.legal_moves()] == legal_before
    assert session.players[WHITE].name == "Боря"
    assert session.players[BLACK].name == "Аня"
    assert session.human_color == BLACK  # цвет первого игрока после обмена
    assert session.players[session.human_color].name == "Аня"
    assert session.timeline[-1] is entry and session.history[-1] is not entry
    session.undo()
    assert session.players[WHITE].name == "Аня"
    assert session.players[BLACK].name == "Боря"
    assert session.turn == turn_before  # отменилась только смена стороны


def test_save_load_keeps_side_switch_history(tmp_path):
    session = GameSession("russian", mode="ai", ai_level=3, human_color=WHITE)
    human_move = session.legal_moves()[0]
    session.apply_move(human_move)
    ai_move = session.legal_moves()[0]
    session.apply_move(ai_move, by_ai=True)
    session.switch_sides()
    assert session.human_color == BLACK
    ai_white_move = session.legal_moves()[0]
    session.apply_move(ai_white_move, by_ai=True)
    human_black_move = session.legal_moves()[0]
    session.apply_move(human_black_move)

    path = tmp_path / "with_switch.json"
    save_game(session, path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    events = raw["game"]["move_history"]
    assert [event["type"] for event in events] == [
        "move", "move", "side_switch", "move", "move"
    ]
    assert raw["game"]["players"]["black"]["name"] == "Игрок"
    assert raw["game"]["initial_players"]["white"]["name"] == "Игрок"
    assert raw["game"]["current_human_color"] == "black"

    loaded = load_game(path)
    assert loaded.human_color == BLACK
    assert loaded.players == session.players
    assert loaded.initial_players == session.initial_players
    assert loaded.position == session.position
    assert [type(e) for e in loaded.timeline] == [type(e) for e in session.timeline]
    assert [e.notation for e in loaded.history] == [e.notation for e in session.history]
    assert loaded.players[BLACK].name == "Игрок"
    assert loaded.players[BLACK].kind == "human"
    assert loaded.players[WHITE].kind == "ai"
    removed = loaded.undo()
    assert removed is not None and removed.notation == human_black_move.notation()
    assert loaded.human_color == BLACK
    # Следующая отмена снимает ход ИИ и смену стороны (решение игрока).
    second = loaded.undo()
    assert isinstance(second, SideSwitchEntry)
    assert loaded.human_color == WHITE
    assert len(loaded.timeline) == 2
    assert [entry.notation for entry in loaded.history] == [
        human_move.notation(), ai_move.notation()
    ]


def test_player_info_and_game_state_are_model_data():
    player = PlayerInfo("  Анна  ", "human")
    assert player.name == "Анна"
    state = GameState(
        players={
            WHITE: PlayerInfo("Аня", "human"),
            BLACK: PlayerInfo("Боря", "human"),
        },
        human_color=WHITE,
    )
    copy = state.copy()
    copy.human_color = BLACK
    assert state.human_color == WHITE
    assert dataclasses.is_dataclass(state)
