"""Проверки правил русских, бразильских и английских шашек."""

from __future__ import annotations

import random

import pytest

from checkers.engine import (
    BLACK,
    BRAZILIAN,
    ENGLISH,
    RUSSIAN,
    VARIANT_LIST,
    WHITE,
    Board,
    Move,
    Piece,
    Position,
    RuleEngine,
    get_variant,
    parse_square,
    square_name,
    validate_position,
)
from checkers.engine.board import is_dark
from tests.conftest import notations, pos


@pytest.mark.parametrize("variant", VARIANT_LIST, ids=lambda v: v.key)
def test_initial_position(variant):
    engine = RuleEngine(variant)
    position = engine.initial_position()
    assert position.turn == WHITE
    assert position.board.count(WHITE) == 12
    assert position.board.count(BLACK) == 12
    assert position.board.men_count(WHITE) == 12
    moves = engine.legal_moves(position)
    assert len(moves) == 7
    assert all(not move.is_capture for move in moves)
    assert all(move.end[0] == 4 for move in moves)
    assert all(move.start[0] == 5 for move in moves)
    assert engine.outcome(position) is None


def test_initial_board_has_only_dark_playable_squares():
    for row, col, _piece in Board.start().pieces():
        assert is_dark(row, col)
    assert Board.start().get(3, 0) is None
    assert Board.start().get(4, 7) is None


def test_men_capture_direction_depends_on_variant():
    # Белая простая e5, чёрная d4 стоит позади неё.
    position = pos("e5", "d4")

    russian = RuleEngine(RUSSIAN).legal_moves(position)
    assert notations(russian) == ["e5:c3"]
    assert russian[0].captures == (parse_square("d4"),)

    assert notations(RuleEngine(BRAZILIAN).legal_moves(position)) == ["e5:c3"]

    # В английских шашках белая простая бьёт только вперёд: взятия назад нет,
    # зато есть обычные ходы вперёд.
    english = RuleEngine(ENGLISH).legal_moves(position)
    assert notations(english) == ["e5-d6", "e5-f6"]


@pytest.mark.parametrize("variant", [RUSSIAN, BRAZILIAN, ENGLISH], ids=lambda v: v.key)
def test_mandatory_capture_forbids_simple_moves(variant):
    position = pos("c3", "d4")
    moves = RuleEngine(variant).legal_moves(position)
    assert moves
    assert all(move.is_capture for move in moves)
    assert all(move.start == parse_square("c3") for move in moves)


@pytest.mark.parametrize("variant", [RUSSIAN, BRAZILIAN], ids=lambda v: v.key)
def test_multi_capture_must_be_completed(variant):
    # c3 бьёт d4, приземляется на e5 и обязана продолжить бой через f4 на g3.
    position = pos("c3", "d4 f4")
    moves = RuleEngine(variant).legal_moves(position)
    assert notations(moves) == ["c3:e5:g3"]
    assert len(moves[0].captures) == 2


def test_english_multi_capture_stops_when_no_forward_jump():
    position = pos("c3", "d4 f4")
    moves = RuleEngine(ENGLISH).legal_moves(position)
    assert notations(moves) == ["c3:e5"]


def test_men_can_capture_a_king():
    # Белая простая d4 бьёт чёрную дамку e5 и приземляется на f6.
    position = pos("d4", "Ke5")
    for variant in VARIANT_LIST:
        moves = RuleEngine(variant).legal_moves(position)
        assert notations(moves) == ["d4:f6"], variant.key
        assert moves[0].captures == (parse_square("e5"),)


def test_flying_king_moves_and_captures():
    position = pos("Kb2", "d4")
    for variant in (RUSSIAN, BRAZILIAN):
        moves = RuleEngine(variant).legal_moves(position)
        assert notations(moves) == ["b2:e5", "b2:f6", "b2:g7", "b2:h8"]
        assert all(move.is_capture for move in moves)

    # В английском чекерсе дамка короткая и d4 не является соседней клеткой.
    english = RuleEngine(ENGLISH).legal_moves(position)
    assert notations(english) == ["b2-a1", "b2-a3", "b2-c1", "b2-c3"]
    assert all(not move.is_capture for move in english)


def test_flying_king_ordinary_moves():
    position = pos("Kd4")
    flying = RuleEngine(RUSSIAN).legal_moves(position)
    # 13 полей по четырём диагоналям из центра.
    assert len(flying) == 13
    short = RuleEngine(ENGLISH).legal_moves(position)
    assert notations(short) == ["d4-c3", "d4-c5", "d4-e3", "d4-e5"]


@pytest.mark.parametrize("variant", VARIANT_LIST, ids=lambda v: v.key)
def test_turkish_strike_keeps_captured_pieces_as_blockers(variant):
    # Kc1 бьёт d2, приземляется на e3, затем бьёт f4 на g5.
    # Взятая d2 остаётся на доске, поэтому её нельзя взять второй раз,
    # а h6 не даёт дамке улететь дальше g5.
    position = pos("Kc1", "d2 f4 h6")
    moves = RuleEngine(variant).legal_moves(position)
    assert notations(moves) == ["c1:e3:g5"]
    move = moves[0]
    assert move.captures == (parse_square("d2"), parse_square("f4"))
    assert len(set(move.captures)) == len(move.captures)
    assert move.end == parse_square("g5")
    for coord in move.captures:
        assert position.board.at(coord).color == BLACK


def test_turkish_strike_prevents_return_over_already_captured_piece():
    # После c1:e3:f4? Проверим, что из e3 летучая дамка не может «взять»
    # уже снятую d2, приземлившись на c1 или b0 (вне доски).
    position = pos("Kc1", "d2 f4")
    moves = RuleEngine(RUSSIAN).legal_moves(position)
    for move in moves:
        assert len(set(move.captures)) == len(move.captures)
        assert move.captures[0] == parse_square("d2")
        assert all(coord != parse_square("d2") for coord in move.captures[1:])
    assert "c1:e3:g5" in notations(moves)


def test_maximum_capture_rule():
    # У a3 есть взятие с двумя шашками (b4, затем b6), у c3 — только одно (d4).
    position = pos("a3 c3", "b4 d4 b6")
    russian = RuleEngine(RUSSIAN).legal_moves(position)
    brazilian = RuleEngine(BRAZILIAN).legal_moves(position)
    english = RuleEngine(ENGLISH).legal_moves(position)

    assert "c3:e5" in notations(russian)
    assert max(move.captured_count for move in russian) == 2
    assert len(russian) > len(brazilian)

    assert "c3:e5" not in notations(brazilian)
    assert all(move.captured_count == 2 for move in brazilian)
    assert "a3:c5:a7" in notations(brazilian)
    assert "c3:a5:c7" in notations(brazilian)

    # В английских шашках правило большинства не действует.
    assert "c3:e5" in notations(english)
    assert "a3:c5:a7" in notations(english)


def test_promotion_without_capture():
    position = pos("c7")
    moves = RuleEngine(RUSSIAN).legal_moves(position)
    assert notations(moves) == ["c7-b8", "c7-d8"]
    assert all(move.promoted for move in moves)
    for move in moves:
        after = RuleEngine(RUSSIAN).apply_move(position, move)
        assert after.board.at(move.end) == Piece(WHITE, True)
        # После превращения дамка может ходить назад.
        white_to_move_again = Position(after.board, WHITE)
        assert any(
            m.start == move.end
            for m in RuleEngine(RUSSIAN).legal_moves(white_to_move_again)
        )


def test_russian_immediate_promotion_continues_as_flying_king():
    # b6 берёт c7 и выходит на d8. В русских шашках она сразу дамка и
    # продолжает бой через e7, приземляясь на f6, g5 или h4.
    position = pos("b6", "c7 e7")
    engine = RuleEngine(RUSSIAN)
    moves = engine.legal_moves(position)
    assert notations(moves) == ["b6:d8:f6", "b6:d8:g5", "b6:d8:h4"]
    for move in moves:
        assert move.promoted
        assert move.captured_count == 2
        after = engine.apply_move(position, move)
        assert after.board.at(move.end) == Piece(WHITE, True)
        assert after.board.count(BLACK) == 0


def test_brazilian_man_continues_as_man_on_promotion_row():
    # IDF64 4.16.2: на d8 есть бой простой шашкой через e7 на f6.
    # Значит, она обязана продолжить бой простой и остаться простой,
    # поскольку заканчивает не на последней линии.
    position = pos("b6", "c7 e7")
    engine = RuleEngine(BRAZILIAN)
    moves = engine.legal_moves(position)
    assert notations(moves) == ["b6:d8:f6"]
    move = moves[0]
    assert move.promoted is False
    after = engine.apply_move(position, move)
    assert after.board.at(parse_square("f6")) == Piece(WHITE, False)
    assert after.board.at(parse_square("f6")).king is False


def test_brazilian_stops_on_promotion_row_if_only_king_could_continue():
    # IDF64 4.16.3: после b6:d8 простая не может бить дальше, хотя дамка
    # могла бы достать f6. Ход завершается, шашка становится дамкой.
    position = pos("b6", "c7 f6")
    engine = RuleEngine(BRAZILIAN)
    moves = engine.legal_moves(position)
    assert notations(moves) == ["b6:d8"]
    assert moves[0].promoted is True
    after = engine.apply_move(position, moves[0])
    assert after.board.at(parse_square("d8")) == Piece(WHITE, True)
    assert after.board.at(parse_square("f6")) == Piece(BLACK, False)

    # В русских шашках дамка появляется сразу и продолжает бой.
    russian_moves = RuleEngine(RUSSIAN).legal_moves(position)
    assert notations(russian_moves) == ["b6:d8:g5", "b6:d8:h4"]
    assert all(move.captured_count == 2 for move in russian_moves)


def test_english_capture_promotes_and_ends_turn():
    position = pos("b6", "c7 e7")
    engine = RuleEngine(ENGLISH)
    moves = engine.legal_moves(position)
    # Английская простая после выхода на d8 не бьёт назад через e7.
    assert notations(moves) == ["b6:d8"]
    assert moves[0].promoted
    after = engine.apply_move(position, moves[0])
    assert after.board.at(parse_square("d8")) == Piece(WHITE, True)


def test_apply_move_and_quiet_counter():
    engine = RuleEngine(RUSSIAN)
    start = engine.initial_position()
    first = next(m for m in engine.legal_moves(start) if m.notation() == "c3-d4")
    after = engine.apply_move(start, first)
    assert after.turn == BLACK
    assert after.quiet_plies == 0
    assert after.board.at(parse_square("c3")) is None
    assert after.board.at(parse_square("d4")) == Piece(WHITE)

    # Только ходы дамок без взятий увеличивают счётчик.
    kings = pos("Ka1", "Kh8", turn=WHITE, quiet=5)
    king_move = next(
        m for m in engine.legal_moves(kings) if not m.is_capture
    )
    after_king = engine.apply_move(kings, king_move)
    assert after_king.quiet_plies == 6
    assert after_king.turn == BLACK


def test_quiet_counter_resets_after_capture():
    engine = RuleEngine(RUSSIAN)
    position = pos("Ka1 c3", "b2 d4")
    move = next(m for m in engine.legal_moves(position) if m.is_capture)
    after = engine.apply_move(position, move)
    assert after.quiet_plies == 0


@pytest.mark.parametrize(
    ("variant", "threshold"),
    [(RUSSIAN, 30), (BRAZILIAN, 50), (ENGLISH, 80)],
    ids=lambda value: value.key if hasattr(value, "key") else str(value),
)
def test_king_only_draw_threshold(variant, threshold):
    engine = RuleEngine(variant)
    board = pos("Ka1", "Kh8").board
    below = Position(board, WHITE, threshold - 1)
    at_limit = Position(board, WHITE, threshold)
    assert engine.outcome(below) is None
    outcome = engine.outcome(at_limit)
    assert outcome is not None
    assert outcome.winner is None
    assert outcome.reason == "king_only"

    # Пока на доске есть простые шашки, правило не действует.
    with_man = Position(board.put(5, 2, Piece(WHITE)), WHITE, threshold)
    assert engine.outcome(with_man) is None


def test_repetition_and_no_moves_outcomes():
    engine = RuleEngine(RUSSIAN)
    position = engine.initial_position()
    assert engine.outcome(position, repetitions=2) is None
    draw = engine.outcome(position, repetitions=3)
    assert draw is not None and draw.winner is None and draw.reason == "repetition"

    # У белых нет шашек — победа чёрных.
    empty_for_white = pos("", "c3", turn=WHITE)
    win = engine.outcome(empty_for_white)
    assert win is not None
    assert win.winner == BLACK
    assert win.reason == "no_moves"

    # У активной стороны нет ходов, хотя шашки на доске есть.
    blocked = pos("a1", "b2 c3", turn=WHITE)
    assert engine.legal_moves(blocked) == []
    blocked_outcome = engine.outcome(blocked)
    assert blocked_outcome is not None
    assert blocked_outcome.winner == BLACK
    assert blocked_outcome.reason == "no_moves"


def test_validate_position():
    assert validate_position(Board.empty(), WHITE, RUSSIAN) != []
    assert validate_position(Board.start(), WHITE, RUSSIAN) == []

    # Простая на последней линии должна быть дамкой.
    bad_man = pos("b8 b2", "d6 e5", turn=WHITE)  # b8 — последняя линия белых
    errors = validate_position(bad_man.board, WHITE, RUSSIAN)
    assert any("дамками" in error for error in errors)

    # У активной стороны нет ходов.
    blocked = pos("a1", "b2 c3", turn=WHITE)
    errors = validate_position(blocked.board, WHITE, RUSSIAN)
    assert any("нет допустимых ходов" in error for error in errors)

    # Больше 12 шашек одного цвета.
    too_many = Board.start().put(3, 2, Piece(WHITE))
    errors = validate_position(too_many, WHITE, RUSSIAN)
    assert any("больше 12" in error for error in errors)

    # Шашка на светлом поле (такую доску можно получить только извне).
    cells = list(pos("c3", "d4").board.cells)
    light_idx = 4 * 8 + 4  # e4, светлое поле
    cells[light_idx] = Piece(WHITE)
    light_board = Board(tuple(cells))
    errors = validate_position(light_board, WHITE, RUSSIAN)
    assert any("светлом поле" in error for error in errors)

    # Корректная произвольная позиция.
    good = pos("Ka1 c3 e3", "Kb8 d6 f6", turn=BLACK)
    assert validate_position(good.board, BLACK, RUSSIAN) == []


def test_move_notation_and_square_helpers():
    for col in range(8):
        for rank in range(1, 9):
            name = f"{chr(ord('a') + col)}{rank}"
            assert square_name(parse_square(name)) == name
    for bad in ("", "a9", "i1", "aa", "a10"):
        with pytest.raises(ValueError):
            parse_square(bad)
    with pytest.raises(ValueError):
        Move((0, 0), ())
    with pytest.raises(ValueError):
        Move((0, 0), ((1, 1),), ((2, 2), (3, 3)))

    move = Move(parse_square("c3"), (parse_square("e5"),), (parse_square("d4"),))
    assert move.notation() == "c3:e5"
    assert not move.promoted
    assert Move(parse_square("c3"), (parse_square("d4"),)).notation() == "c3-d4"


def test_board_key_roundtrip():
    board = Board.start()
    assert len(board.key()) == 64
    assert Board.from_key(board.key()) == board
    assert Board.from_key(Board.empty().key()) == Board.empty()
    with pytest.raises(ValueError):
        Board.from_key("short")
    with pytest.raises(ValueError):
        Board.from_key("x" * 64)
    with pytest.raises(ValueError):
        Board(tuple([None] * 63))


def test_get_variant_errors():
    assert get_variant("russian") is RUSSIAN
    with pytest.raises(KeyError):
        get_variant("unknown")


def _check_move_shape(before: Position, move: Move, variant) -> None:
    """Инварианты корректного полного хода для случайных партий."""

    previous = move.start
    assert before.board.at(previous) is not None
    assert len(move.path) >= 1
    if move.is_capture:
        assert len(move.captures) == len(move.path)
    else:
        assert not move.captures
        assert len(move.path) == 1

    for index, landing in enumerate(move.path):
        dr = landing[0] - previous[0]
        dc = landing[1] - previous[1]
        assert abs(dr) == abs(dc) and dr != 0, f"Не диагональный шаг {previous}->{landing}"
        if move.is_capture:
            victim_coord = move.captures[index]
            vdr = victim_coord[0] - previous[0]
            vdc = victim_coord[1] - previous[1]
            assert abs(vdr) == abs(vdc) and vdr != 0
            assert vdr * dr > 0 and vdc * dc > 0
            assert abs(vdr) < abs(dr)
            assert before.board.at(victim_coord).color != before.turn, "Взят свой"
            assert victim_coord not in move.captures[:index]
        else:
            # Обычный ход: одна клетка у простой, любое расстояние у летучей дамки.
            assert abs(dr) == 1 or variant.flying_kings
            assert before.board.at(landing) is None
        previous = landing


@pytest.mark.parametrize("variant", VARIANT_LIST, ids=lambda v: v.key)
@pytest.mark.parametrize("seed", [3, 19, 101])
def test_random_playouts_keep_invariants(variant, seed):
    """Случайные партии не должны приводить к исключениям или нелегальным ходам."""

    engine = RuleEngine(variant)
    rng = random.Random(seed)
    position = engine.initial_position()
    for _ in range(90):
        outcome = engine.outcome(position)
        if outcome is not None:
            break
        moves = engine.legal_moves(position)
        assert moves, "Партия не окончена, но ходов нет"
        if any(move.is_capture for move in moves):
            assert all(move.is_capture for move in moves), "Взятие не обязательно"
        if variant.max_capture and any(move.is_capture for move in moves):
            assert len({move.captured_count for move in moves}) == 1
        move = rng.choice(moves)
        _check_move_shape(position, move, variant)
        before_count = position.board.count(WHITE) + position.board.count(BLACK)
        after = engine.apply_move(position, move)
        after_count = after.board.count(WHITE) + after.board.count(BLACK)
        assert before_count - after_count == move.captured_count
        assert after.turn != position.turn
        # Применение хода не должно менять исходную позицию.
        assert position.board.at(move.start) is not None
        position = after
