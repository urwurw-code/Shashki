"""Строгие русские шашки: большинство, турецкий удар и превращение."""

from __future__ import annotations

import pytest

from checkers.engine import (
    BRAZILIAN,
    ENGLISH,
    RUSSIAN,
    STRICT_RUSSIAN,
    WHITE,
    Piece,
    Position,
    RuleEngine,
    board_to_fen,
    get_variant,
    parse_square,
    position_from_fen,
    position_to_fen,
)
from tests.conftest import notations, pos


def test_strict_variant_metadata_and_engine_api():
    assert STRICT_RUSSIAN.key == "russian_strict"
    assert get_variant("russian_strict") is STRICT_RUSSIAN
    assert STRICT_RUSSIAN.max_capture is True
    assert STRICT_RUSSIAN.is_strict_russian is True
    assert RUSSIAN.is_strict_russian is False
    assert STRICT_RUSSIAN.promotion_mode == "strict_russian"
    assert STRICT_RUSSIAN.name == "Строгие русские шашки"

    engine = RuleEngine(STRICT_RUSSIAN)
    assert engine.is_strict_russian() is True
    assert RuleEngine(RUSSIAN).is_strict_russian() is False
    assert RuleEngine(BRAZILIAN).is_strict_russian() is False
    position = engine.initial_position()
    assert engine.get_legal_moves(position) == engine.legal_moves(position)
    assert len(engine.get_legal_moves(position)) == 7


def test_strict_requires_maximum_capture_for_men():
    # a3 может взять две шашки, c3 — только одну.
    position = pos("a3 c3", "b4 d4 b6")
    strict = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert notations(strict) == ["a3:c5:a7", "a3:c5:e3", "c3:a5:c7"]
    assert all(move.captured_count == 2 for move in strict)
    # В обычных русских шашках доступно и взятие одной шашки.
    assert "c3:e5" in notations(RuleEngine(RUSSIAN).legal_moves(position))


def test_equal_maximum_variants_are_all_allowed():
    position = pos("a3 c3", "b4 d4 b6")
    moves = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    longest = max(move.captured_count for move in moves)
    best = [move for move in moves if move.captured_count == longest]
    assert len(best) >= 2
    # Несколько равных максимумов — разрешено выбрать любой.
    assert {move.notation() for move in best} == {
        "a3:c5:a7", "a3:c5:e3", "c3:a5:c7"
    }


def test_maximum_capture_applies_to_flying_king():
    # У дамки есть выбор: короткое взятие c1:a3 и цепочка из двух шашек.
    position = pos("Kc1", "b2 d2 f2")
    strict = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert notations(strict) == ["c1:e3:g1"]
    assert strict[0].captured_count == 2
    assert strict[0].captures == (parse_square("d2"), parse_square("f2"))
    raw = RuleEngine(STRICT_RUSSIAN).legal_moves(
        position, enforce_capture_limit=False
    )
    assert "c1:a3" in notations(raw) and "c1:e3:g1" in notations(raw)


def test_strict_turkish_strike_and_no_repeated_capture():
    # Kc1 бьёт d2, затем f4; h6 не даёт улететь дальше g5. Взятые шашки
    # остаются препятствиями, повторно брать d2 нельзя.
    position = pos("Kc1", "d2 f4 h6")
    moves = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert notations(moves) == ["c1:e3:g5"]
    move = moves[0]
    assert move.captures == (parse_square("d2"), parse_square("f4"))
    assert len(set(move.captures)) == 2
    assert move.end == parse_square("g5")
    assert all(
        position.board.at(coord).color != WHITE for coord in move.captures
    )
    # В исходной позиции после применения хода обе взятые шашки сняты.
    after = RuleEngine(STRICT_RUSSIAN).apply_move(position, move)
    assert after.board.at(parse_square("d2")) is None
    assert after.board.at(parse_square("f4")) is None


def test_strict_king_may_change_direction_during_chain():
    position = pos("Kc1", "d2 d4")
    moves = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert "c1:e3:c5" in notations(moves)
    move = next(m for m in moves if m.notation() == "c1:e3:c5")
    assert move.captures == (parse_square("d2"), parse_square("d4"))
    # Направление первого прыжка — вверх-вправо, второго — вверх-влево.
    first_dc = move.path[0][1] - move.start[1]
    second_dc = move.path[1][1] - move.path[0][1]
    assert first_dc > 0 > second_dc
    assert all(m.captured_count == 2 for m in moves)


def test_strict_promotion_interrupts_capture_chain():
    # b6 берёт c7 и выходит на d8. По строгим правилам бой прекращается,
    # хотя дамка могла бы продолжить через e7. В русских — продолжает,
    # в бразильских — продолжает простой.
    position = pos("b6", "c7 e7")
    strict = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert notations(strict) == ["b6:d8"]
    move = strict[0]
    assert move.promoted is True
    assert move.captured_count == 1
    after = RuleEngine(STRICT_RUSSIAN).apply_move(position, move)
    assert after.board.at(parse_square("d8")) == Piece(WHITE, True)
    assert after.board.at(parse_square("e7")) == Piece("black", False)

    russian = RuleEngine(RUSSIAN).legal_moves(position)
    assert notations(russian) == ["b6:d8:f6", "b6:d8:g5", "b6:d8:h4"]
    brazilian = RuleEngine(BRAZILIAN).legal_moves(position)
    assert notations(brazilian) == ["b6:d8:f6"]
    english = RuleEngine(ENGLISH).legal_moves(position)
    assert notations(english) == ["b6:d8"]


def test_strict_maximum_rule_applies_to_promotion_chain():
    # b6:d8 (1 взятие, превращение прерывает бой) проигрывает по большинству
    # цепочке a3:c5:e7 (2 взятия).
    position = pos("a3 b6", "b4 c7 d6")
    strict = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert notations(strict) == ["a3:c5:e7"]
    assert strict[0].captured_count == 2
    raw = RuleEngine(STRICT_RUSSIAN).legal_moves(
        position, enforce_capture_limit=False
    )
    assert "b6:d8" in notations(raw)
    assert "b6:d8" not in notations(strict)


def test_strict_king_cannot_jump_two_pieces_in_one_jump():
    # На диагонали a1-b2-c3 стоят две чёрные шашки подряд. Перепрыгнуть
    # обе разом нельзя, а приземлиться после b2 мешает c3. Ходит только h2.
    position = pos("Ka1 h2", "b2 c3")
    engine = RuleEngine(STRICT_RUSSIAN)
    moves = engine.legal_moves(position)
    assert notations(moves) == ["h2-g3"]
    assert all(not move.is_capture for move in moves)
    assert all(move.start != parse_square("a1") for move in moves)


def test_strict_ordinary_move_forbidden_when_capture_exists():
    position = pos("c3 e3", "d4")
    moves = RuleEngine(STRICT_RUSSIAN).legal_moves(position)
    assert moves
    assert all(move.is_capture for move in moves)
    assert "c3:e5" in notations(moves)
    # Свои шашки не снимаются и не перепрыгиваются: e3 не может «давить» c3.
    assert all(
        position.board.at(coord) is None or position.board.at(coord).color != WHITE
        for move in moves
        for coord in move.captures
    )


def test_strict_outcome_and_draw_thresholds():
    engine = RuleEngine(STRICT_RUSSIAN)
    assert engine.legal_moves(engine.initial_position())
    assert engine.outcome(engine.initial_position()) is None

    kings = pos("Ka1", "Kh8")
    assert engine.outcome(Position(kings.board, WHITE, 29)) is None
    draw = engine.outcome(Position(kings.board, WHITE, 30))
    assert draw is not None and draw.winner is None and draw.reason == "king_only"
    assert engine.outcome(kings, repetitions=3).winner is None


def test_fen_roundtrip_and_errors():
    positions = [
        RuleEngine(STRICT_RUSSIAN).initial_position(),
        pos("Kc1 a3 h2", "b2 d2 Kf6", turn="black", quiet=7),
        pos("", "c3", turn=WHITE),
        pos("b6", "c7 e7"),
    ]
    for position in positions:
        fen = position_to_fen(position)
        restored = position_from_fen(fen)
        assert restored == position
        assert position_to_fen(restored) == fen
    # Компактная запись пустых полей.
    assert position_to_fen(pos("b6", "c7")).startswith("8/2b5/1w6/")
    assert board_to_fen(pos("a3").board, WHITE) == "8/8/8/8/8/w7/8/8 w 0"
    for bad in ("", "8/8/8/8/8/8/8 w", "9/8/8/8/8/8/8/8 w", "8/8/8/8/8/8/8/8 x", "8/8/8/8/8/8/8/8 w -1", "8/8/8/8/8/8/8/7x w"):
        with pytest.raises(ValueError):
            position_from_fen(bad)
