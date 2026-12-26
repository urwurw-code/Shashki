"""Тесты партии: история, многошаговая отмена, часы, сдача и повторения."""

from __future__ import annotations

import pytest

from checkers.engine import BLACK, WHITE, Move, Outcome, parse_square
from checkers.game import GameSession
from tests.conftest import pos


def _play_first(session: GameSession, count: int = 1):
    for _ in range(count):
        moves = session.legal_moves()
        assert moves
        session.apply_move(moves[0])


def test_new_session_properties():
    session = GameSession("russian", mode="pvp")
    assert session.turn == WHITE
    assert not session.is_over
    assert session.outcome is None
    assert session.history == []
    assert not session.can_undo()
    assert session.last_move is None
    assert session.move_number == 1
    assert session.clocks == {WHITE: 0.0, BLACK: 0.0}
    assert not session.is_ai_turn


def test_apply_invalid_move_does_not_change_state():
    session = GameSession("russian", mode="pvp")
    before = session.position
    # Заведомо недопустимый ход: c3-c4 (не по диагонали).
    invalid = Move(parse_square("c3"), (parse_square("c4"),))
    with pytest.raises(ValueError):
        session.apply_move(invalid)
    assert session.position == before
    assert session.history == []


def test_pvp_undo_restores_everything_step_by_step():
    session = GameSession("russian", mode="pvp")
    first = session.legal_moves()[0]
    session.tick(1.25)
    session.apply_move(first)
    after_first = session.position
    session.tick(0.5)
    second = session.legal_moves()[0]
    session.apply_move(second)
    assert len(session.history) == 2
    assert session.clocks == {WHITE: 1.25, BLACK: 0.5}

    removed = session.undo()
    assert removed is not None and removed.notation == second.notation()
    assert session.position == after_first
    assert session.turn == BLACK
    assert len(session.history) == 1
    # Время, уже потраченное на обдумывание отменённого хода, сохраняется:
    # откат возвращает состояние на момент перед ходом.
    assert session.clocks == {WHITE: 1.25, BLACK: 0.5}

    removed = session.undo()
    assert removed is not None and removed.notation == first.notation()
    assert session.position == session.initial_position
    assert session.turn == WHITE
    assert session.history == []
    assert session.clocks == {WHITE: 1.25, BLACK: 0.0}
    assert not session.can_undo()
    assert session.undo() is None


def test_ai_undo_rolls_back_ai_reply_and_player_move():
    session = GameSession("russian", mode="ai", ai_level=3, human_color=WHITE)
    for _ in range(2):
        session.tick(1.0)
        session.apply_move(session.legal_moves()[0])
        assert session.is_ai_turn
        session.tick(2.0)
        session.apply_move(session.legal_moves()[0], by_ai=True)
        assert session.turn == WHITE
    assert len(session.history) == 4
    # После пары «игрок — ИИ» откат должен вернуть ход игроку,
    # сняв оба последних полухода.
    session.undo()
    assert len(session.history) == 2
    assert session.turn == WHITE
    assert session.can_undo()
    session.undo()
    assert session.history == []
    assert session.turn == WHITE
    assert not session.can_undo()


def test_ai_undo_immediately_after_player_move_while_ai_thinks():
    session = GameSession("russian", mode="ai", ai_level=5, human_color=WHITE)
    session.apply_move(session.legal_moves()[0])
    assert session.is_ai_turn
    assert session.can_undo()
    session.undo()
    assert session.history == []
    assert session.turn == WHITE


def test_ai_plays_white_and_undo_keeps_ai_opening():
    session = GameSession("russian", mode="ai", ai_level=2, human_color=BLACK)
    session.apply_move(session.legal_moves()[0], by_ai=True)
    assert session.turn == BLACK
    assert session.can_undo() is False
    session.apply_move(session.legal_moves()[0])
    assert len(session.history) == 2
    assert session.can_undo() is True
    session.undo()
    assert len(session.history) == 1
    assert session.turn == BLACK
    assert session.history[0].by_ai is True


def test_natural_outcome_can_be_undone():
    # Белая дамка c3 приходит на f6 и запирает чёрную шашку h8:
    # у чёрных нет ни простого хода, ни взятия. Ход белых — c3-f6.
    initial = pos("Kc3 g7", "h8", turn=WHITE)
    session = GameSession(
        "russian", initial_position=initial, mode="pvp"
    )
    move = next(m for m in session.legal_moves() if m.notation() == "c3-f6")
    session.apply_move(move)
    outcome = session.outcome
    assert outcome is not None
    assert outcome.winner == WHITE
    assert outcome.reason == "no_moves"
    assert session.legal_moves() == []
    assert session.is_over
    with pytest.raises(ValueError):
        session.apply_move(session.rules.legal_moves(initial)[0])

    assert session.can_undo()
    session.undo()
    assert session.outcome is None
    assert session.position == initial
    assert session.legal_moves()


def test_resign_ends_game_and_blocks_undo():
    session = GameSession("russian", mode="pvp")
    _play_first(session, 1)
    outcome = session.resign()
    assert outcome == Outcome(winner=WHITE, reason="resign")
    assert session.outcome == outcome
    assert session.is_resigned
    assert not session.can_undo()
    assert session.undo() is None
    assert session.legal_moves() == []
    with pytest.raises(ValueError):
        session.resign(BLACK)
    with pytest.raises(ValueError):
        session.apply_move(Move(parse_square("c3"), (parse_square("c4"),)))


def test_resign_in_ai_mode_by_human_color():
    session = GameSession("russian", mode="ai", ai_level=4, human_color=WHITE)
    session.resign(WHITE)
    assert session.outcome == Outcome(winner=BLACK, reason="resign")
    assert session.is_over


def test_clocks_and_captured_score():
    session = GameSession("russian", mode="pvp")
    session.tick(0.4)
    session.tick(0.6)
    session.apply_move(session.legal_moves()[0])
    session.tick(1.0)
    assert session.clocks[WHITE] == pytest.approx(1.0)
    assert session.clocks[BLACK] == pytest.approx(1.0)
    session.resign()
    session.tick(5.0)
    # После окончания партии часы стоят.
    assert session.clocks[WHITE] == pytest.approx(1.0)
    assert session.clocks[BLACK] == pytest.approx(1.0)
    assert session.captured_by(WHITE) == 0
    assert session.captured_by(BLACK) == 0
    assert session.remaining(WHITE) == 12
    assert session.remaining(BLACK) == 12


def test_captured_score_counts_captured_pieces():
    # Белые c3 и g3 бьют d4 и f4. Возьмём последовательность c3:e5:g3? g3 занята,
    # поэтому используем c3:e5 и e5:g3 нельзя. Возьмём a3:c5:a7.
    initial = pos("a3 c3", "b4 d4 b6", turn=WHITE)
    session = GameSession("russian", initial_position=initial, mode="pvp")
    move = next(m for m in session.legal_moves() if m.notation() == "a3:c5:a7")
    session.apply_move(move)
    assert session.captured_by(WHITE) == 2
    assert session.captured_by(BLACK) == 0
    assert session.remaining(BLACK) == 1
    session.undo()
    assert session.captured_by(WHITE) == 0
    assert session.remaining(BLACK) == 3


def test_threefold_repetition_in_session():
    initial = pos("Ka1", "Kb8", turn=WHITE)
    session = GameSession("russian", initial_position=initial, mode="pvp")
    cycle = ("a1-c3", "b8-d6", "c3-a1", "d6-b8")
    for _ in range(2):
        for notation in cycle:
            move = next(m for m in session.legal_moves() if m.notation() == notation)
            session.apply_move(move)
    outcome = session.outcome
    assert outcome is not None
    assert outcome.winner is None
    assert outcome.reason == "repetition"
    assert len(session.history) == 8

    # Отмена последнего хода снимает ничью и восстанавливает позицию.
    session.undo()
    assert session.outcome is None
    assert len(session.history) == 7
    assert session.repetition_counts[session.rules.position_key(session.position)] == 2


def test_mode_and_level_validation():
    with pytest.raises(ValueError):
        GameSession("russian", mode="online")
    with pytest.raises(ValueError):
        GameSession("russian", ai_level=0)
    with pytest.raises(ValueError):
        GameSession("russian", human_color="green")
    with pytest.raises(KeyError):
        GameSession("unknown")


def test_initial_outcome_is_detected():
    # В начальной позиции из редактора у белых нет ходов — партия уже окончена.
    initial = pos("a1", "b2 c3", turn=WHITE)
    session = GameSession("russian", initial_position=initial, mode="pvp")
    assert session.outcome is not None
    assert session.outcome.winner == BLACK
    assert session.legal_moves() == []
    assert not session.can_undo()
