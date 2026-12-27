"""Тесты ИИ: уровни, поиск, книга дебютов и отмена."""

from __future__ import annotations

import random
import threading
import time

import pytest

from checkers.ai import (
    AI_LEVELS,
    LEVEL_NAMES,
    AIPlayer,
    SearchCancelled,
    get_level,
)
from checkers.ai.book import OPENING_LINES, book_notations, book_reply
from checkers.ai.evaluation import evaluate
from checkers.engine import (
    BLACK,
    BRAZILIAN,
    ENGLISH,
    RUSSIAN,
    VARIANT_LIST,
    WHITE,
    Board,
    Piece,
    Position,
    RuleEngine,
)
from tests.conftest import pos


def test_ten_levels_are_named_and_configured():
    assert len(AI_LEVELS) == 10
    assert len(LEVEL_NAMES) == 10
    assert LEVEL_NAMES[0] == "Новичок"
    assert LEVEL_NAMES[-1] == "Гроссмейстер"
    assert len(set(LEVEL_NAMES)) == 10

    for spec in AI_LEVELS[:3]:
        assert spec.kind in ("random", "noisy_greedy", "greedy")
    assert [spec.depth for spec in AI_LEVELS[3:7]] == [2, 3, 4, 5]
    assert [spec.depth for spec in AI_LEVELS[7:]] == [6, 8, 10]
    assert all(spec.kind == "search" for spec in AI_LEVELS[3:])
    assert all(spec.use_book for spec in AI_LEVELS[7:])
    assert not any(spec.use_book for spec in AI_LEVELS[:7])
    # Время и глубина не убывают с ростом уровня.
    assert all(
        AI_LEVELS[i].time_limit <= AI_LEVELS[i + 1].time_limit for i in range(9)
    )
    assert all(get_level(i).level == i for i in range(1, 11))
    with pytest.raises(ValueError):
        get_level(0)
    with pytest.raises(ValueError):
        get_level(11)


@pytest.mark.parametrize("variant", VARIANT_LIST, ids=lambda v: v.key)
@pytest.mark.parametrize("level", range(1, 11))
def test_every_level_returns_a_legal_move(variant, level):
    engine = RuleEngine(variant)
    position = engine.initial_position()
    # После пары разменов позиция не в книге, поэтому проверяется и поиск.
    for notation in ("c3-d4", "b6-a5", "d2-c3", "d6-e5"):
        move = next(m for m in engine.legal_moves(position) if m.notation() == notation)
        position = engine.apply_move(position, move)

    ai = AIPlayer(variant, rng=random.Random(level))
    started = time.monotonic()
    move = ai.choose_move(position, level, time_limit=0.15, use_book=False)
    elapsed = time.monotonic() - started
    assert move in engine.legal_moves(position)
    assert ai.last_stats.level == level
    assert elapsed < 1.5, f"Уровень {level} слишком долго считал ход: {elapsed:.2f} с"


@pytest.mark.parametrize("level", range(4, 11))
def test_search_respects_time_limit(level):
    engine = RuleEngine(RUSSIAN)
    position = engine.initial_position()
    ai = AIPlayer(RUSSIAN, rng=random.Random(5))
    started = time.monotonic()
    move = ai.choose_move(position, level, time_limit=0.05, use_book=False)
    elapsed = time.monotonic() - started
    assert move in engine.legal_moves(position)
    # Небольшой допуск на проверку отмены/времени и генерацию ходов.
    assert elapsed < 0.8, f"Уровень {level} превысил лимит: {elapsed:.2f} с"


def test_greedy_level_prefers_bigger_capture():
    # a3 может взять две шашки, c3 — только одну.
    position = pos("a3 c3", "b4 d4 b6")
    ai = AIPlayer(RUSSIAN, rng=random.Random(11))
    move = ai.choose_move(position, 3)
    assert move.captured_count == 2
    assert move.notation() in ("a3:c5:a7", "a3:c5:e3", "c3:a5:c7")

    # На уровне 1 ход тоже легален, но не обязан быть лучшим.
    random_move = AIPlayer(RUSSIAN, rng=random.Random(11)).choose_move(position, 1)
    assert random_move in RuleEngine(RUSSIAN).legal_moves(position)


@pytest.mark.parametrize("level", [4, 6, 8, 10])
def test_iterative_deepening_reaches_configured_depth_on_small_tree(level):
    # Две дамки на разных диагоналях дают небольшое дерево без немедленного мата.
    position = pos("Ka1", "Kh6", turn=WHITE)
    ai = AIPlayer(RUSSIAN, rng=random.Random(3))
    move = ai.choose_move(
        position, level, time_limit=2.0, use_book=False
    )
    assert move in RuleEngine(RUSSIAN).legal_moves(position)
    assert ai.last_stats.depth == get_level(level).depth
    assert ai.last_stats.nodes > 0


@pytest.mark.parametrize("variant", VARIANT_LIST, ids=lambda v: v.key)
def test_opening_book_returns_legal_moves(variant):
    engine = RuleEngine(variant)
    position = engine.initial_position()
    notations = book_notations(position, engine)
    assert "c3-d4" in notations
    assert len(notations) >= 2
    for notation in notations:
        assert any(
            move.notation() == notation and not move.is_capture
            for move in engine.legal_moves(position)
        )
    reply = book_reply(position, engine, random.Random(1))
    assert reply is not None and not reply.is_capture
    assert reply.notation() in notations

    ai = AIPlayer(variant, rng=random.Random(2))
    if variant.is_podavki:
        # В поддавках дебютная книга отключена: обычные дебютные планы там
        # не соответствуют обратной цели, ИИ должен считать с инвертированной оценкой.
        move = ai.choose_move(position, 10, time_limit=0.05)
        assert ai.last_stats.book_used is False
        assert move in engine.legal_moves(position)
    else:
        book_move = ai.choose_move(position, 10)
        assert ai.last_stats.book_used is True
        assert book_move.notation() in notations


def test_opening_lines_are_legal_in_all_variants():
    for variant in VARIANT_LIST:
        engine = RuleEngine(variant)
        for line in OPENING_LINES:
            position = engine.initial_position()
            for notation in line:
                candidate = next(
                    (
                        move
                        for move in engine.legal_moves(position)
                        if not move.is_capture and move.notation() == notation
                    ),
                    None,
                )
                assert candidate is not None, (variant.key, line, notation)
                position = engine.apply_move(position, candidate)


def test_book_is_not_used_when_disabled_or_absent():
    engine = RuleEngine(RUSSIAN)
    start = engine.initial_position()
    ai = AIPlayer(RUSSIAN, rng=random.Random(1))
    move = ai.choose_move(start, 10, time_limit=0.05, use_book=False)
    assert move in engine.legal_moves(start)
    assert ai.last_stats.book_used is False
    # 1. c3-d4 b6-a5 2. d2-c3 — книжная позиция, но вместо книжного
    # 2...d6-e5 чёрные играют 2...f6-e5, и позиция уходит из книги.
    position = start
    for notation in ("c3-d4", "b6-a5", "d2-c3"):
        chosen = next(m for m in engine.legal_moves(position) if m.notation() == notation)
        position = engine.apply_move(position, chosen)
    assert book_notations(position, engine) != ()
    chosen = next(m for m in engine.legal_moves(position) if m.notation() == "f6-e5")
    position = engine.apply_move(position, chosen)
    after_book = position
    assert book_notations(after_book, engine) == ()
    reply = AIPlayer(RUSSIAN, rng=random.Random(3)).choose_move(
        after_book, 10, time_limit=0.05
    )
    assert reply in engine.legal_moves(after_book)


def test_cancellation_before_and_during_search():
    engine = RuleEngine(RUSSIAN)
    position = engine.initial_position()
    event = threading.Event()
    event.set()
    ai = AIPlayer(RUSSIAN, rng=random.Random(1))
    with pytest.raises(SearchCancelled):
        ai.choose_move(position, 6, cancel_event=event, use_book=False)

    # Отменяем из другого потока во время расчёта.
    event2 = threading.Event()
    errors: list[BaseException] = []
    result: list[object] = []

    def run() -> None:
        try:
            result.append(ai.choose_move(position, 10, time_limit=2.0, cancel_event=event2, use_book=False))
        except BaseException as exc:  # noqa: BLE001 - тест должен увидеть любое исключение
            errors.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    event2.set()
    worker.join(timeout=3.0)
    assert not worker.is_alive()
    assert isinstance(errors[0], SearchCancelled) if errors else True
    if not errors:
        # Если поиск успел завершиться до отмены, ход всё равно должен быть легальным.
        assert result
        assert result[0] in engine.legal_moves(position)


def test_no_legal_moves_raises():
    position = pos("", "c3", turn=WHITE)
    with pytest.raises(ValueError):
        AIPlayer(RUSSIAN).choose_move(position, 4)


def test_evaluation_is_color_symmetric_and_material_sensitive():
    # Позиция и её зеркальная копия с переменой цветов и очереди хода.
    white_heavy = pos("Ka1 c3 e5", "Kb8 d6", turn=WHITE)
    cells = list(white_heavy.board.cells)
    mirrored = [None] * 64
    for row in range(8):
        for col in range(8):
            piece = cells[row * 8 + col]
            if piece is None:
                continue
            swapped = Piece(
                BLACK if piece.color == WHITE else WHITE, piece.king
            )
            mirrored[(7 - row) * 8 + (7 - col)] = swapped
    symmetric = Position(Board(tuple(mirrored)), BLACK, white_heavy.quiet_plies)
    assert evaluate(white_heavy, RUSSIAN) == -evaluate(symmetric, RUSSIAN)

    # Лишняя дамка должна увеличивать оценку белых.
    with_extra_king = white_heavy.board.put(0, 1, Piece(WHITE, True))
    richer = Position(with_extra_king, WHITE, white_heavy.quiet_plies)
    assert evaluate(richer, RUSSIAN) > evaluate(white_heavy, RUSSIAN)

    # В английских шашках короткая дамка стоит дешевле летучей.
    simple = pos("Kd4", turn=WHITE)
    assert evaluate(simple, RUSSIAN) > evaluate(simple, ENGLISH)


def test_deep_search_handles_complex_midgame_within_budget():
    engine = RuleEngine(BRAZILIAN)
    position = engine.initial_position()
    # Разыграем несколько случайных ходов, чтобы получить нетривиальную позицию.
    rng = random.Random(42)
    for _ in range(12):
        moves = engine.legal_moves(position)
        if not moves:
            break
        position = engine.apply_move(position, rng.choice(moves))
    assert len(engine.legal_moves(position)) >= 2
    ai = AIPlayer(BRAZILIAN, rng=random.Random(9))
    started = time.monotonic()
    move = ai.choose_move(position, 10, time_limit=0.25, use_book=False)
    elapsed = time.monotonic() - started
    assert move in engine.legal_moves(position)
    assert elapsed < 1.2
    assert ai.last_stats.depth >= 1
