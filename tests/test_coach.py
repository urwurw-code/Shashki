"""Тесты подсказок ИИ и оценки ходов «Тренером»."""

from __future__ import annotations

import pytest

from checkers.ai import (
    HINT_LEVEL,
    TRAINER_GRADES,
    classify_loss,
    explain_move,
    grade_move,
)
from checkers.engine import RUSSIAN, RuleEngine
from tests.conftest import pos


def test_trainer_loss_classification_boundaries():
    assert classify_loss(0) == "Отлично"
    assert classify_loss(8) == "Отлично"
    assert classify_loss(9) == "Хорошо"
    assert classify_loss(25) == "Хорошо"
    assert classify_loss(26) == "Неточно"
    assert classify_loss(55) == "Неточно"
    assert classify_loss(56) == "Ошибка"
    assert classify_loss(130) == "Ошибка"
    assert classify_loss(131) == "Зевок"
    assert tuple(TRAINER_GRADES) == ("Отлично", "Хорошо", "Неточно", "Ошибка", "Зевок")
    assert 1 <= HINT_LEVEL <= 10


def test_grade_best_and_blunder_moves():
    engine = RuleEngine(RUSSIAN)
    position = pos("a3 c3", "b4 d4 b6")
    best_move = next(m for m in engine.legal_moves(position) if m.notation() == "a3:c5:e3")
    best = grade_move(engine, position, best_move)
    assert best.grade == "Отлично"
    assert best.loss == 0
    assert best.best_move == best_move
    assert "лучшим" in best.comment.lower() or "совпадает" in best.comment.lower()

    # Взятие одной шашки вместо двух — грубая ошибка по быстрой оценке.
    bad_move = next(m for m in engine.legal_moves(position) if m.notation() == "c3:e5")
    bad = grade_move(engine, position, bad_move)
    assert bad.grade in ("Ошибка", "Зевок")
    assert bad.loss > 55
    assert "a3:c5:e3" in bad.comment
    assert bad.chosen_score < bad.best_score


def test_grade_accepts_any_move_and_handles_only_move():
    engine = RuleEngine(RUSSIAN)
    position = pos("c3 g3", "d4 h6")
    only = engine.legal_moves(position)
    assert len(only) == 1
    result = grade_move(engine, position, only[0])
    assert result.grade == "Отлично"
    assert "Единственный" in result.comment
    assert result.best_move == only[0]

    initial = engine.initial_position()
    move = next(m for m in engine.legal_moves(initial) if m.notation() == "c3-d4")
    grade = grade_move(engine, initial, move)
    assert grade.grade in TRAINER_GRADES
    assert grade.best_move is not None

    from checkers.engine import Move, parse_square

    with pytest.raises(ValueError):
        grade_move(engine, initial, Move(parse_square("a3"), (parse_square("a4"),)))


def test_explain_move_for_tactical_win():
    engine = RuleEngine(RUSSIAN)
    position = pos("Kb2", "d4 f6")
    move = next(m for m in engine.legal_moves(position) if m.notation() == "b2:e5:g7")
    explanation = explain_move(engine, position, move)
    assert explanation.notation == "b2:e5:g7"
    assert explanation.move == move
    assert "b2:e5:g7" in explanation.text
    assert "снимает 2 шашки" in explanation.text
    assert "не оставляет сопернику" in explanation.text
    assert "Оценка позиции" in explanation.text
    assert explanation.score > 0


def test_explain_move_mentions_threat_and_evaluation():
    engine = RuleEngine(RUSSIAN)
    position = engine.initial_position()
    move = next(m for m in engine.legal_moves(position) if m.notation() == "c3-d4")
    explanation = explain_move(engine, position, move, search_score=30)
    assert "Рекомендую c3-d4." in explanation.text
    assert "угроз" in explanation.text
    assert "+0.3" in explanation.text
    assert explanation.score == 30


def test_explain_move_capture_and_search_score():
    engine = RuleEngine(RUSSIAN)
    position = pos("a3 c3", "b4 d4 b6")
    move = next(m for m in engine.legal_moves(position) if m.notation() == "a3:c5:a7")
    explanation = explain_move(engine, position, move, search_score=-40)
    assert "снимает 2 шашки" in explanation.text
    assert "ответ-взятие" in explanation.text
    assert "-0.4" in explanation.text and "в пользу соперника" in explanation.text

    with pytest.raises(ValueError):
        explain_move(engine, position, move.__class__(move.start, ((0, 0),)))


def test_explain_move_quiet_defensive_choice():
    engine = RuleEngine(RUSSIAN)
    position = pos("c3", "Kh8")
    move = next(m for m in engine.legal_moves(position) if m.notation() == "c3-b4")
    explanation = explain_move(engine, position, move)
    assert "c3-b4" in explanation.text
    assert "Оценка позиции" in explanation.text
    assert "{" not in explanation.text and "}" not in explanation.text
