"""Интерактивный урок: позиция, шаги, комментарии и разбор ошибок."""

from __future__ import annotations

import string
from dataclasses import dataclass
from typing import Any

from ..engine import (
    Coord,
    Move,
    Position,
    RuleEngine,
    get_variant,
    position_from_fen,
)
from .lessons import LESSONS


@dataclass(frozen=True, slots=True)
class AttemptResult:
    """Результат попытки игрока сделать ход в уроке."""

    correct: bool
    comment: str
    legal: bool = True
    error: bool = False
    move: Move | None = None
    before: Position | None = None
    awaiting_reply: bool = False


@dataclass(frozen=True, slots=True)
class ReplyResult:
    """Ответ соперника, запрограммированный в уроке."""

    move: Move
    before: Position
    comment: str


@dataclass(frozen=True, slots=True)
class TurnFinished:
    """Итог завершения хода: следующий шаг или конец урока."""

    lesson_completed: bool
    next_step_started: bool
    step_index: int
    step_count: int


class TutorialSession:
    """Состояние одного урока. Не зависит от Pygame."""

    def __init__(self, lesson_index: int = 0) -> None:
        if not 0 <= lesson_index < len(LESSONS):
            raise ValueError(f"Нет урока с номером {lesson_index}")
        self.lesson_index = int(lesson_index)
        self.lesson: dict[str, Any] = LESSONS[self.lesson_index]
        self.step_count: int = len(self.lesson["steps"])
        self.variant = get_variant(self.lesson["variant"])
        self.engine = RuleEngine(self.variant)
        self.step_index = 0
        self.step: dict[str, Any] = self.lesson["steps"][0]
        self.position: Position = position_from_fen(self.step["fen"])
        self.awaiting_player = True
        self.awaiting_reply = False
        self.pending_reply: Move | None = None
        self.lesson_complete = False
        self.last_player_notation = ""
        self.errors = 0
        self.attempts = 0

    # ------------------------------------------------------------------ данные урока
    @property
    def lesson_id(self) -> str:
        return str(self.lesson["id"])

    @property
    def title(self) -> str:
        return str(self.lesson["title"])

    @property
    def subtitle(self) -> str:
        return str(self.lesson["subtitle"])

    @property
    def intro(self) -> str:
        return str(self.lesson["intro"])

    @property
    def step_number(self) -> int:
        """Номер текущего шага, начиная с 1."""

        return self.step_index + 1

    @property
    def task(self) -> str:
        """Постановка задачи текущего шага."""

        return str(self.step.get("task") or self.step["hint"])

    def _load_step(self, index: int) -> None:
        self.step_index = index
        self.step = self.lesson["steps"][index]
        self.position = position_from_fen(self.step["fen"])
        self.awaiting_player = True
        self.awaiting_reply = False
        self.pending_reply = None
        self.last_player_notation = ""

    # ------------------------------------------------------------------ ходы
    def legal_moves(self) -> list[Move]:
        """Легальные ходы в текущей позиции урока."""

        if self.lesson_complete or not self.awaiting_player:
            return []
        return self.engine.get_legal_moves(self.position)

    def legal_moves_from(self, coord: Coord) -> list[Move]:
        """Легальные ходы конкретной шашки."""

        return [move for move in self.legal_moves() if move.start == coord]

    def _accepted_moves(self) -> list[Move]:
        legal = self.engine.get_legal_moves(self.position)
        accepted: list[Move] = []

        def add(notation: str) -> None:
            move = next((m for m in legal if m.notation() == notation), None)
            if move is not None and move not in accepted:
                accepted.append(move)

        add(str(self.step["expected_move"]))
        for notation in self.step.get("accepted_moves", []):
            add(str(notation))
        if self.step.get("accept_max_capture"):
            captures = [m for m in legal if m.is_capture]
            if captures:
                maximum = max(m.captured_count for m in captures)
                for move in captures:
                    if move.captured_count == maximum and move not in accepted:
                        accepted.append(move)
        return accepted

    def expected_move(self) -> Move | None:
        """Канонический ожидаемый ход текущего шага (если он сейчас доступен)."""

        if not self.awaiting_player or self.lesson_complete:
            return None
        expected = str(self.step["expected_move"])
        return next(
            (m for m in self.legal_moves() if m.notation() == expected), None
        )

    def expected_notation(self) -> str:
        """Нотация основного ожидаемого хода."""

        return str(self.step["expected_move"])

    def hint_path(self) -> tuple[Coord, ...] | None:
        """Путь ожидаемого хода для подсветки на доске."""

        move = self.expected_move()
        if move is None:
            return None
        return (move.start, *move.path)

    def request_hint(self) -> str:
        """Текст подсказки к текущему шагу."""

        return str(self.step["hint"])

    def error_comment(self, attempted: str | None = None) -> str:
        """Разбор ошибки с подстановкой фактически сделанного хода."""

        template = str(
            self.step.get("error_comment")
            or "Ход {move} не подходит. Вернитесь к условию задачи и попробуйте снова."
        )
        label = attempted or "с этой шашки"
        return template.replace("{move}", label)

    def _format(self, template: str, **fields: str) -> str:
        text = template
        for key, value in fields.items():
            text = text.replace("{" + key + "}", value)
        return text

    def submit(self, move: Move) -> AttemptResult:
        """Проверить ход игрока.

        Неверный легальный ход не меняет позицию (она и так в начале шага) и
        возвращает разбор ошибки. Правильный ход применяется; если в шаге
        запрограммирован ответ соперника, его нужно забрать через
        :meth:`play_reply`, а затем завершить ход через :meth:`finish_turn`.
        """

        if self.lesson_complete or not self.awaiting_player:
            return AttemptResult(
                False, "Сейчас ход игрока недоступен — завершите текущий ход.",
                legal=False,
            )
        canonical = self.engine.find_legal(self.position, move)
        if canonical is None:
            return AttemptResult(
                False, self.error_comment(move.notation()), legal=False, error=True
            )
        accepted = self._accepted_moves()
        if canonical not in accepted:
            self.errors += 1
            return AttemptResult(
                False, self.error_comment(canonical.notation()), legal=True,
                error=True, move=canonical,
            )

        before = self.position
        after = self.engine.apply_move(before, canonical)
        self.position = after
        self.last_player_notation = canonical.notation()
        self.attempts += 1
        self.awaiting_player = False
        comment = self._format(str(self.step["comment"]), move=canonical.notation())
        reply_notation = self.step.get("reply")
        self.pending_reply = None
        self.awaiting_reply = False
        if reply_notation:
            reply = next(
                (
                    m
                    for m in self.engine.get_legal_moves(after)
                    if m.notation() == str(reply_notation)
                ),
                None,
            )
            if reply is None:
                raise ValueError(
                    f"В уроке {self.lesson_id} запрограммирован недопустимый ответ: {reply_notation}"
                )
            self.pending_reply = reply
            self.awaiting_reply = True
        return AttemptResult(
            True, comment, move=canonical, before=before,
            awaiting_reply=self.awaiting_reply,
        )

    def play_reply(self) -> ReplyResult | None:
        """Применить запрограммированный ответ соперника (если он есть)."""

        if self.pending_reply is None:
            return None
        before = self.position
        reply = self.pending_reply
        after = self.engine.apply_move(before, reply)
        self.position = after
        self.pending_reply = None
        self.awaiting_reply = False
        template = str(
            self.step.get("reply_comment") or "Соперник отвечает {reply}."
        )
        comment = self._format(
            template, move=self.last_player_notation, reply=reply.notation()
        )
        return ReplyResult(reply, before, comment)

    def finish_turn(self) -> TurnFinished:
        """Перейти к следующему шагу или завершить урок."""

        if self.lesson_complete:
            raise RuntimeError("Урок уже завершён")
        if self.awaiting_reply:
            raise RuntimeError("Сначала нужно выполнить запрограммированный ответ")
        if self.awaiting_player:
            raise RuntimeError("Ход игрока ещё не сделан")
        if self.step_index + 1 >= self.step_count:
            self.lesson_complete = True
            return TurnFinished(
                lesson_completed=True,
                next_step_started=False,
                step_index=self.step_index,
                step_count=self.step_count,
            )
        self._load_step(self.step_index + 1)
        return TurnFinished(
            lesson_completed=False,
            next_step_started=True,
            step_index=self.step_index,
            step_count=self.step_count,
        )


def validate_lessons(lessons: list[dict[str, Any]] | None = None) -> list[str]:
    """Проверить целостность данных курса. Вернуть список найденных ошибок."""

    errors: list[str] = []
    items = LESSONS if lessons is None else lessons
    seen_ids: set[str] = set()
    allowed_placeholders = {"move", "reply"}
    for lesson in items:
        lesson_id = str(lesson.get("id", "<без id>"))
        if lesson_id in seen_ids:
            errors.append(f"{lesson_id}: повторяющийся id урока")
        seen_ids.add(lesson_id)
        for key in ("title", "subtitle", "variant", "intro", "steps"):
            if not lesson.get(key):
                errors.append(f"{lesson_id}: нет обязательного поля {key}")
        try:
            variant = get_variant(str(lesson.get("variant")))
        except KeyError:
            errors.append(f"{lesson_id}: неизвестный вариант правил")
            continue
        engine = RuleEngine(variant)
        for number, step in enumerate(lesson.get("steps", []), 1):
            where = f"{lesson_id}, шаг {number}"
            for key in ("fen", "expected_move", "hint", "comment", "task"):
                if not step.get(key):
                    errors.append(f"{where}: нет поля {key}")
            try:
                position = position_from_fen(str(step.get("fen", "")))
            except ValueError as exc:
                errors.append(f"{where}: некорректный FEN ({exc})")
                continue
            legal = engine.get_legal_moves(position)
            names = {move.notation() for move in legal}
            expected = str(step.get("expected_move", ""))
            if expected not in names:
                errors.append(f"{where}: ожидаемый ход {expected} недопустим; есть {sorted(names)}")
                continue
            for extra in step.get("accepted_moves", []):
                if str(extra) not in names:
                    errors.append(f"{where}: дополнительный ход {extra} недопустим")
            accepted = [expected, *[str(x) for x in step.get("accepted_moves", [])]]
            if step.get("accept_max_capture"):
                accepted.append("<все максимальные взятия>")
            reply = step.get("reply")
            if reply:
                if len(set(accepted)) != 1 or step.get("accept_max_capture"):
                    errors.append(f"{where}: reply нельзя сочетать с несколькими допустимыми ходами")
                else:
                    after = engine.apply_move(position, engine.find_legal(position, next(m for m in legal if m.notation() == expected)))  # type: ignore[arg-type]
                    if not any(m.notation() == str(reply) for m in engine.get_legal_moves(after)):
                        errors.append(f"{where}: ответ {reply} недопустим после {expected}")
                    if not step.get("reply_comment"):
                        errors.append(f"{where}: есть reply, но нет reply_comment")
            for key in ("comment", "reply_comment", "hint", "task", "error_comment"):
                text = str(step.get(key, ""))
                try:
                    for _literal, field_name, _format_spec, _conversion in string.Formatter().parse(text):
                        if field_name and field_name not in allowed_placeholders:
                            errors.append(f"{where}: неизвестный заполнитель {{{field_name}}} в {key}")
                except ValueError as exc:
                    errors.append(f"{where}: ошибка форматирования {key} ({exc})")
    return errors


__all__ = [
    "AttemptResult",
    "ReplyResult",
    "TurnFinished",
    "TutorialSession",
    "validate_lessons",
]
