"""Тесты данных курса, интерактивного урока и сохранения прогресса."""

from __future__ import annotations

import json

import pytest

from checkers.engine import get_variant, position_from_fen
from checkers.tutorial import (
    LESSON_BY_ID,
    LESSONS,
    TutorialProgress,
    TutorialSession,
    validate_lessons,
)


def test_course_contains_ten_valid_lessons():
    assert len(LESSONS) == 13
    assert validate_lessons() == []
    expected_ids = [
        "board_notation", "simple_checkers", "capture_mandatory",
        "multi_capture_max", "turkish_strike", "promotion_king",
        "opening_traps", "tactics", "endgame", "real_game_analysis",
        "podavki_goal", "podavki_capture", "podavki_traps",
    ]
    assert [lesson["id"] for lesson in LESSONS] == expected_ids
    assert set(LESSON_BY_ID) == set(expected_ids)
    assert len(set(LESSON_BY_ID)) == 13

    titles = " ".join(lesson["title"].lower() for lesson in LESSONS)
    for keyword in ("нотация", "простые", "взятие", "множественное", "турецкого",
                    "дамку", "ловушки", "тактические", "эндшпиль", "партии",
                    "поддавки"):
        assert keyword in titles

    assert LESSON_BY_ID["multi_capture_max"]["variant"] == "russian_strict"
    assert LESSON_BY_ID["real_game_analysis"]["steps"][-1]["expected_move"] == "b2-a3"
    assert len(LESSON_BY_ID["real_game_analysis"]["steps"]) == 18
    assert "Виндерман" in LESSON_BY_ID["real_game_analysis"]["subtitle"]
    for lesson_id in ("podavki_goal", "podavki_capture", "podavki_traps"):
        assert LESSON_BY_ID[lesson_id]["variant"] == "podavki"

    for lesson in LESSONS:
        get_variant(lesson["variant"])
        assert lesson["intro"]
        assert len(lesson["steps"]) >= 1
        for step in lesson["steps"]:
            # Обязательный формат шага из задания.
            for key in ("fen", "expected_move", "comment", "hint"):
                assert isinstance(step[key], str) and step[key]
            position = position_from_fen(step["fen"])
            assert position.board.count("white") + position.board.count("black") > 0
            assert "Ты походил {move}" in step["comment"] or lesson["id"] in (
                "turkish_strike", "promotion_king", "tactics", "endgame", "opening_traps"
            ) or "{move}" in step["comment"]
            assert step["comment"].count("{") == step["comment"].count("}")


def test_solving_every_lesson_with_expected_moves():
    solved = 0
    total_steps = 0
    for index, lesson in enumerate(LESSONS):
        session = TutorialSession(index)
        assert session.lesson_id == lesson["id"]
        guard = 0
        while not session.lesson_complete:
            guard += 1
            assert guard < 100
            assert session.awaiting_player
            assert not session.awaiting_reply
            expected = session.expected_move()
            assert expected is not None
            hint_path = session.hint_path()
            assert hint_path is not None and hint_path[0] == expected.start
            assert hint_path[-1] == expected.end
            assert session.request_hint()
            attempt = session.submit(expected)
            assert attempt.correct, (lesson["id"], session.step_number, attempt.comment)
            assert attempt.move == expected
            assert "{" not in attempt.comment and "}" not in attempt.comment
            assert expected.notation() in attempt.comment
            if attempt.awaiting_reply:
                with pytest.raises(RuntimeError):
                    session.finish_turn()
                reply = session.play_reply()
                assert reply is not None
                assert reply.move.notation() in reply.comment
                assert "{" not in reply.comment and "}" not in reply.comment
            else:
                assert session.play_reply() is None
            finished = session.finish_turn()
            total_steps += 1
            if finished.lesson_completed:
                assert session.lesson_complete
                assert not finished.next_step_started
            else:
                assert finished.next_step_started
                assert session.step_number == finished.step_index + 1
        solved += 1
        with pytest.raises(RuntimeError):
            session.finish_turn()
        assert session.legal_moves() == []
        assert session.expected_move() is None
    assert solved == 13
    assert total_steps == sum(len(lesson["steps"]) for lesson in LESSONS)


def test_wrong_legal_move_is_explained_and_rolled_back():
    session = TutorialSession(1)  # Простые шашки
    start_position = session.position
    wrong = next(m for m in session.legal_moves() if m.notation() == "e5:g7")
    attempt = session.submit(wrong)
    assert attempt.correct is False
    assert attempt.legal is True
    assert attempt.error is True
    assert "e5:g7" in attempt.comment
    assert "e5:c3" in attempt.comment
    assert session.position == start_position
    assert session.awaiting_player is True
    assert session.errors == 1
    # После разбора ошибки можно сразу попробовать снова.
    correct = next(m for m in session.legal_moves() if m.notation() == "e5:c3")
    attempt2 = session.submit(correct)
    assert attempt2.correct is True
    assert attempt2.awaiting_reply is True
    assert session.position != start_position


def test_illegal_move_is_rejected_without_comment_side_effects():
    from checkers.engine import Move, parse_square

    session = TutorialSession(0)
    before = session.position
    illegal = Move(parse_square("a3"), (parse_square("a4"),))
    attempt = session.submit(illegal)
    assert attempt.correct is False
    assert attempt.legal is False
    assert attempt.error is True
    assert "a3-a4" in attempt.comment
    assert session.position == before
    assert session.errors == 0  # нелегальный ввод не считается попыткой хода


def test_accepted_alternatives_and_accept_max_capture():
    # Урок 4: принимается любой максимальный вариант.
    session = TutorialSession(LESSONS.index(LESSON_BY_ID["multi_capture_max"]))
    alt = next(m for m in session.legal_moves() if m.notation() == "c3:a5:c7")
    attempt = session.submit(alt)
    assert attempt.correct is True
    assert "c3:a5:c7" in attempt.comment

    # Урок 9: принимается любое взятие одинокой дамки, снимающее максимум.
    endgame_index = LESSONS.index(LESSON_BY_ID["endgame"])
    session = TutorialSession(endgame_index)
    for _ in range(session.step_count - 1):
        # Пройти первый шаг: c3-d4, ответ d8-h4.
        first = session.expected_move()
        assert first is not None
        assert session.submit(first).correct
        if session.awaiting_reply:
            session.play_reply()
        session.finish_turn()
    capture = next(m for m in session.legal_moves() if m.notation() == "d6:f4")
    attempt = session.submit(capture)
    assert attempt.correct is True
    assert "d6:f4" in attempt.comment


def test_hint_and_error_text_formatting():
    session = TutorialSession(0)
    hint = session.request_hint()
    assert "d4" in hint
    # a3-b4 легален, но не ожидается в этом шаге.
    failed = session.submit(next(m for m in session.legal_moves() if m.notation() == "a3-b4"))
    assert failed.correct is False and "a3-b4" in failed.comment
    assert "{" not in failed.comment and "}" not in failed.comment
    # Неверный клик по шашке без хода тоже получает понятный текст.
    text = session.error_comment()
    assert "{" not in text and "}" not in text


def test_tutorial_progress_json_roundtrip(tmp_path):
    progress = TutorialProgress()
    assert progress.completed_count == 0 and progress.total == 13
    assert progress.mark_completed("board_notation") is True
    assert progress.mark_completed("board_notation") is False
    assert progress.mark_completed("unknown_lesson") is False
    progress.mark_completed("turkish_strike")
    assert progress.completed_count == 2
    path = tmp_path / "tutorial_progress.json"
    progress.save(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["format"] == "shashki-tutorial-progress"
    assert raw["completed"] == ["board_notation", "turkish_strike"]

    loaded = TutorialProgress.load(path)
    assert loaded.completed == progress.completed
    assert loaded.is_completed("board_notation")
    assert TutorialProgress.from_dict({"completed": ["board_notation", "nope", 3]}).completed == {"board_notation"}
    assert TutorialProgress.from_dict("garbage").completed == set()
    loaded.reset()
    assert loaded.completed_count == 0

    path.write_text("{broken", encoding="utf-8")
    assert TutorialProgress.load(path).completed == set()
    assert TutorialProgress.load(tmp_path / "missing.json").completed == set()


def test_lesson_index_validation_and_restart():
    with pytest.raises(ValueError):
        TutorialSession(-1)
    with pytest.raises(ValueError):
        TutorialSession(len(LESSONS))
    a = TutorialSession(2)
    b = TutorialSession(2)
    assert a.position == b.position
    a.submit(a.expected_move())
    assert a.position != b.position


def test_real_game_comment_uses_actual_move_and_reply():
    session = TutorialSession(LESSONS.index(LESSON_BY_ID["real_game_analysis"]))
    attempt = session.submit(session.expected_move())
    assert attempt.correct
    assert "c3-d4" in attempt.comment
    reply = session.play_reply()
    assert reply is not None
    assert "f6-g5" in reply.comment
    assert "1." not in reply.comment  # комментарий не подменяется технической нотацией
