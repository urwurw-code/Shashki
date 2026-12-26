"""Текстовые пояснения к ходам: подсказки ИИ и оценка хода «Тренером»."""

from __future__ import annotations

from dataclasses import dataclass

from ..engine import Move, Position, RuleEngine
from .evaluation import evaluate

HINT_LEVEL = 8
TRAINER_GRADES = ("Отлично", "Хорошо", "Неточно", "Ошибка", "Зевок")


@dataclass(frozen=True, slots=True)
class HintExplanation:
    """Рекомендованный ход и текст, объясняющий его идею."""

    move: Move
    notation: str
    text: str
    score: int


@dataclass(frozen=True, slots=True)
class MoveGrade:
    """Оценка хода игрока в режиме «Тренер»."""

    grade: str
    loss: int
    best_move: Move | None
    comment: str
    chosen_score: int
    best_score: int


def classify_loss(loss: int) -> str:
    """Перевести потерю оценки (в условных единицах) в категорию хода."""

    if loss <= 8:
        return "Отлично"
    if loss <= 25:
        return "Хорошо"
    if loss <= 55:
        return "Неточно"
    if loss <= 130:
        return "Ошибка"
    return "Зевок"


def _format_score(score: int) -> str:
    if abs(score) <= 20:
        return "примерно равная"
    side = "в вашу пользу" if score > 0 else "в пользу соперника"
    return f"{score / 100:+.1f} усл. ед., {side}"


def _capture_phrase(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        word = "шашку"
    elif count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        word = "шашки"
    else:
        word = "шашек"
    return f"Ход сразу снимает {count} {word}."


def explain_move(
    rules: RuleEngine,
    position: Position,
    move: Move,
    *,
    search_score: int | None = None,
) -> HintExplanation:
    """Построить короткое стратегическое объяснение рекомендованного хода.

    Учитываются материал, превращение, немедленные угрозы взятия после
    ответов соперника, безопасность собственных шашек и итоговая оценка.
    ``search_score`` — оценка хода из поиска (в усл. ед. с точки зрения
    делающего ход); если её нет, используется статическая оценка.
    """

    canonical = rules.find_legal(position, move)
    if canonical is None:
        raise ValueError(f"Ход {move.notation()} недопустим в данной позиции")
    variant = rules.variant
    sign = 1 if position.turn == "white" else -1
    before_value = evaluate(position, variant) * sign
    after = rules.apply_move(position, canonical)
    after_value = evaluate(after, variant) * sign
    score = after_value if search_score is None else int(search_score)

    piece = position.board.at(canonical.start)
    parts: list[str] = [f"Рекомендую {canonical.notation()}."]
    if canonical.captures and piece is not None:
        parts.append(_capture_phrase(canonical.captured_count))
        if canonical.promoted:
            parts.append("По пути простая шашка превращается в дамку.")
    elif piece is not None and piece.king:
        dest_row, dest_col = canonical.end
        if 2 <= dest_row <= 5 and 2 <= dest_col <= 5:
            parts.append("Дамка переходит в центр и берёт под контроль сразу несколько диагоналей.")
        else:
            parts.append("Дамка меняет диагональ и расширяет свое влияние.")
    else:
        dest_row, dest_col = canonical.end
        if canonical.promoted:
            parts.append("Простая шашка выходит на последнюю линию и становится дамкой.")
        elif 2 <= dest_row <= 5 and 2 <= dest_col <= 5:
            parts.append("Шашка занимает центральное поле и усиливает контроль над диагоналями.")
        else:
            parts.append("Шашка выходит вперёд и освобождает пространство для остальных.")
        if (position.turn == "white" and dest_row == 7) or (
            position.turn == "black" and dest_row == 0
        ):
            parts.append("Ход сохраняет защиту последней горизонтали.")

    replies = rules.legal_moves(after)
    if not replies:
        parts.append("Ход не оставляет сопернику допустимых ходов — это чистая победа.")
    else:
        threat_replies = 0
        max_threat = 0
        opponent_may_capture = any(reply.is_capture for reply in replies)
        for reply in replies:
            after_reply = rules.apply_move(after, reply)
            if rules.outcome(after_reply) is not None:
                continue
            our_moves = rules.legal_moves(after_reply)
            captures = [m.captured_count for m in our_moves if m.is_capture]
            if captures:
                threat_replies += 1
                max_threat = max(max_threat, max(captures))
        if threat_replies:
            threat_word = "шашки" if max_threat == 1 else "шашек"
            parts.append(
                f"После ответа соперника у вас появляется взятие (в {threat_replies} "
                f"из {len(replies)} продолжений, максимум до {max_threat} {threat_word}) — это создаёт угрозу."
            )
        elif opponent_may_capture:
            parts.append(
                "Соперник получает обязательный ответ-взятие, но размен учтён в оценке."
            )
        else:
            parts.append(
                "У соперника нет немедленного взятия, поэтому ход не подставляет ваши шашки."
            )

    if search_score is None:
        change = after_value - before_value
        if change > 8:
            parts.append(f"Статическая оценка улучшается на {change} усл. ед.")
        elif change < -8:
            parts.append(
                "Статическая оценка немного снижается, но ход выбран с учётом продолжения."
            )
    parts.append(f"Оценка позиции после хода: {_format_score(score)}.")
    return HintExplanation(canonical, canonical.notation(), " ".join(parts), score)


def grade_move(rules: RuleEngine, position: Position, move: Move) -> MoveGrade:
    """Быстро оценить ход игрока по одноходовой статической оценке.

    Сравниваются оценки после всех допустимых ходов из исходной позиции.
    «Тренер» — учебный ориентир, а не замена глубокому поиску: он замечает
    потерю материала и явные тактические промахи, но не считает длинные
    форсированные варианты.
    """

    canonical = rules.find_legal(position, move)
    if canonical is None:
        raise ValueError(f"Ход {move.notation()} недопустим в данной позиции")
    legal = rules.legal_moves(position)
    sign = 1 if position.turn == "white" else -1

    scored: list[tuple[int, Move]] = []
    for candidate in legal:
        after = rules.apply_move(position, candidate)
        scored.append((evaluate(after, rules.variant) * sign, candidate))
    best_score, best_move = max(scored, key=lambda item: item[0])
    chosen = next((score for score, m in scored if m == canonical), None)
    if chosen is None:
        chosen = evaluate(rules.apply_move(position, canonical), rules.variant) * sign
    loss = max(0, best_score - chosen)
    grade = classify_loss(loss)

    if len(legal) == 1:
        comment = "Единственный допустимый ход — вы его и сделали."
    elif canonical == best_move:
        comment = "Ход совпадает с лучшим по быстрой оценке и не ухудшает позицию."
    elif grade == "Отлично":
        comment = (
            f"Ход почти не уступает лучшему {best_move.notation()}; "
            "разница в пределах погрешности оценки."
        )
    elif grade == "Хорошо":
        comment = (
            f"Ход неплох, но {best_move.notation()} выглядел точнее "
            f"(разница {_format_loss(loss)})."
        )
    elif grade == "Неточно":
        comment = (
            f"Неточность: по быстрой оценке сильнее было {best_move.notation()} "
            f"(разница {_format_loss(loss)})."
        )
    elif grade == "Ошибка":
        comment = (
            f"Ошибка: соперник может получить заметный перевес. "
            f"Лучше было {best_move.notation()} (разница {_format_loss(loss)})."
        )
    else:
        comment = (
            f"Зевок: ход сильно ухудшает позицию. Стоило играть {best_move.notation()} "
            f"(разница {_format_loss(loss)})."
        )
    return MoveGrade(grade, loss, best_move, comment, chosen, best_score)


def _format_loss(loss: int) -> str:
    if loss >= 100:
        return f"около {loss / 100:.1f} шашки"
    return f"{loss} усл. ед."


__all__ = [
    "HINT_LEVEL",
    "TRAINER_GRADES",
    "HintExplanation",
    "MoveGrade",
    "classify_loss",
    "explain_move",
    "grade_move",
]
