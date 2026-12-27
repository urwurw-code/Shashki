"""Высокоинтеллектуальная подсказка хода.

Модуль не зависит от Pygame и может работать в фоновом потоке. В отличие от
обычного ИИ здесь используется собственная, более развитая оценка позиции:
материал, продвижение, контроль больших диагоналей, мобильность, защита
последней горизонтали и эвристика «треугольника Петрова» для дамок.
Поиск — негамакс с альфа-бета отсечением, таблицей транспозиций, итеративным
углублением и квиесценцией на форсированных взятиях.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..engine import (
    BLACK,
    WHITE,
    Move,
    Position,
    RuleEngine,
    RuleVariant,
    get_variant,
    opponent,
    square_name,
)
from .minimax import MATE_SCORE, INF, SearchCancelled

HINT_DEFAULT_DEPTH = 12
_TT_MAX = 240_000
_DRAW_LIMIT_SCORE = 0


class HintTimeout(Exception):
    """Внутреннее исключение: истекло время итерации."""


@dataclass(slots=True)
class HintResult:
    """Результат высокоинтеллектуальной подсказки."""

    move: Move
    eval: float
    alternatives: list[Move] = field(default_factory=list)
    explanation: str = ""
    principal_variation: list[Move] = field(default_factory=list)
    reasoning: str = ""
    score_cp: int = 0
    depth: int = 0
    nodes: int = 0
    elapsed: float = 0.0
    is_forced_win: bool = False
    is_forced_loss: bool = False
    mate_in: int | None = None

    @property
    def equal_moves(self) -> list[Move]:
        """Все равноценные лучшие ходы, включая основной."""

        return [self.move, *self.alternatives]

    @property
    def notation(self) -> str:
        return self.move.notation()


@dataclass(slots=True)
class _TTEntry:
    depth: int
    score: int
    flag: int
    best: Move | None


_EXACT = 0
_LOWER = 1
_UPPER = 2

_CENTER_COL = (0, 2, 5, 8, 8, 5, 2, 0)
_CENTER_ROW = (0, 2, 4, 7, 7, 4, 2, 0)
_CENTER = tuple(
    _CENTER_ROW[row] + _CENTER_COL[col] for row in range(8) for col in range(8)
)
_DIAGONALS = ((0, 0), (0, 1))


def _piece_advancement(color: str, row: int) -> int:
    return (7 - row) if color == WHITE else row


def _is_back_rank(color: str, row: int) -> bool:
    return (color == WHITE and row == 7) or (color == BLACK and row == 0)


def _petrov_triangle_bonus(position: Position, color: str, variant: RuleVariant) -> int:
    """Эвристика «треугольника Петрова» для ловли одинокой дамки.

    Полный алгоритм Петрова требует таблиц эндшпиля; здесь оценивается
    компактное расположение трёх и более своих дамок против одиночной дамки
    или одной простой соперника: такие дамки контролируют больше диагоналей и
    стесняют короля/дамку. Это осознанно приближённая, но полезная эвристика.
    """

    if not variant.flying_kings:
        return 0
    cells = position.board.cells
    own: list[tuple[int, int]] = []
    own_men = 0
    opp_count = 0
    for index, piece in enumerate(cells):
        if piece is None:
            continue
        row, col = divmod(index, 8)
        if piece.color == color:
            if piece.king:
                own.append((row, col))
            else:
                own_men += 1
        else:
            opp_count += 1
    if len(own) < 3 or own_men > 0 or opp_count > 1:
        return 0
    # Три дамки в разных строках и столбцах образуют треугольный «заслон».
    rows = len({row for row, _ in own})
    cols = len({col for _, col in own})
    if rows >= 3 and cols >= 3:
        return 46
    if rows >= 2 and cols >= 2:
        return 24
    return 8


def _pseudo_mobility(position: Position, variant: RuleVariant) -> int:
    """Быстрая псевдомобильность (без полной генерации ходов)."""

    cells = position.board.cells
    total = 0
    for index, piece in enumerate(cells):
        if piece is None:
            continue
        row, col = divmod(index, 8)
        directions = (
            (-1, -1), (-1, 1), (1, -1), (1, 1)
        )
        if piece.king:
            for dr, dc in directions:
                r, c = row + dr, col + dc
                while 0 <= r < 8 and 0 <= c < 8 and cells[r * 8 + c] is None:
                    total += 1
                    r += dr
                    c += dc
        else:
            # Простые ходят только вперёд; при подборе ходов направление
            # конкретного цвета задаёт правило варианта.
            forward = -1 if piece.color == WHITE else 1
            for dc in (-1, 1):
                r, c = row + forward, col + dc
                if 0 <= r < 8 and 0 <= c < 8 and cells[r * 8 + c] is None:
                    total += 1
    return total


def rich_evaluate(position: Position, variant: RuleVariant) -> int:
    """Развитая оценка (сантипешки), положительная в пользу белых.

    В поддавках, как и в обычной оценке ИИ, знак инвертируется: выгодно
    отдавать свои шашки и лишать ходов себя.
    """

    king_value = 315 if variant.flying_kings else 165
    cells = position.board.cells
    score = 0
    diagonal_white = 0
    diagonal_black = 0
    mobility_white = 0
    mobility_black = 0
    for index, piece in enumerate(cells):
        if piece is None:
            continue
        row, col = divmod(index, 8)
        sign = 1 if piece.color == WHITE else -1
        color = WHITE if sign > 0 else BLACK
        center = _CENTER[index]
        on_edge = col in (0, 7)
        if piece.king:
            value = king_value + center * 2 - (3 if on_edge else 0)
            diag_weight = 2
        else:
            advance = _piece_advancement(color, row)
            value = 100 + advance * 4 + center
            if on_edge:
                value += 2
            # Безопасность последней горизонтали: шашка на своей первой
            # линии не пропускает дамку соперника в дамки.
            if _is_back_rank(color, row):
                value += 10
            diag_weight = 1
        score += sign * value
        if row == col:
            if sign > 0:
                diagonal_white += diag_weight
            else:
                diagonal_black += diag_weight
        if row + col == 7:
            if sign > 0:
                diagonal_white += diag_weight
            else:
                diagonal_black += diag_weight
        # Простейшая мобильность одной фигуры.
        directions = ((-1, -1), (-1, 1), (1, -1), (1, 1))
        if piece.king:
            count = 0
            for dr, dc in directions:
                r, c = row + dr, col + dc
                while 0 <= r < 8 and 0 <= c < 8 and cells[r * 8 + c] is None:
                    count += 1
                    r += dr
                    c += dc
        else:
            forward = -1 if color == WHITE else 1
            count = 0
            for dc in (-1, 1):
                r, c = row + forward, col + dc
                if 0 <= r < 8 and 0 <= c < 8 and cells[r * 8 + c] is None:
                    count += 1
        if sign > 0:
            mobility_white += count
        else:
            mobility_black += count

    score += (diagonal_white - diagonal_black) * 7
    score += (mobility_white - mobility_black) * 2
    score -= mobility_white + mobility_black  # владение темпом важнее суммы
    # Небольшой бонус за сохранённую последнюю линию.
    for color, sign in ((WHITE, 1), (BLACK, -1)):
        back_rank = 7 if color == WHITE else 0
        defenders = sum(
            1 for col in range(8)
            if (piece := cells[back_rank * 8 + col]) is not None
            and piece.color == color
        )
        score += sign * (defenders * 3 + (8 if defenders else -8))
    score += 5 if position.turn == WHITE else -5
    score += _petrov_triangle_bonus(position, WHITE, variant)
    score -= _petrov_triangle_bonus(position, BLACK, variant)
    return -score if variant.is_podavki else score


class _HintSearcher:
    """Негамакс с альфа-бета, TT и квиесценцией для подсказки."""

    def __init__(
        self,
        engine: RuleEngine,
        variant: RuleVariant,
        deadline: float,
        cancel_event: Any,
    ) -> None:
        self.engine = engine
        self.variant = variant
        self.deadline = deadline
        self.cancel_event = cancel_event
        self.tt: dict[tuple[str, str, int], _TTEntry] = {}
        self._best_at: dict[tuple[str, str, int], Move] = {}
        self.nodes = 0
        self._checks = 0

    def key(self, position: Position) -> tuple[str, str, int]:
        return (position.board.key(), position.turn[0], position.quiet_plies)

    def check_limits(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise SearchCancelled("Расчёт подсказки отменён")
        if time.monotonic() >= self.deadline:
            raise HintTimeout("Время подсказки истекло")

    def tick(self) -> None:
        self.nodes += 1
        self._checks += 1
        if self._checks >= 32:
            self._checks = 0
            self.check_limits()

    def terminal_value(self, ply: int) -> int:
        if self.variant.win_without_moves:
            return MATE_SCORE - ply
        return -MATE_SCORE + ply

    def eval_stm(self, position: Position) -> int:
        value = rich_evaluate(position, self.variant)
        return value if position.turn == WHITE else -value

    def order(self, moves: list[Move], preferred: Move | None = None) -> list[Move]:
        def priority(move: Move) -> int:
            score = 0
            if preferred is not None and move == preferred:
                score += 20_000_000
            if move.captures:
                score += 2_000_000 + move.captured_count * 20_000
            if move.promoted:
                score += 30_000
            row, col = move.end
            score += _CENTER[row * 8 + col] * 12
            return score

        return sorted(moves, key=priority, reverse=True)

    def quiescence(
        self,
        position: Position,
        alpha: int,
        beta: int,
        ply: int,
        remaining: int = 4,
        moves: list[Move] | None = None,
    ) -> int:
        self.tick()
        if moves is None:
            moves = self.engine.legal_moves(position)
            if not moves:
                return self.terminal_value(ply)
        if remaining <= 0 or not moves[0].is_capture:
            return self.eval_stm(position)
        ordered = self.order(moves)
        best = -INF
        best_move = None
        for move in ordered:
            child = self.engine.apply_move(position, move)
            score = -self.quiescence(child, -beta, -alpha, ply + 1, remaining - 1)
            if score > best:
                best = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break
        if best_move is not None:
            self._best_at[self.key(position)] = best_move
        return best

    def negamax(
        self, position: Position, depth: int, alpha: int, beta: int, ply: int
    ) -> int:
        self.tick()
        moves = self.engine.legal_moves(position)
        if not moves:
            return self.terminal_value(ply)
        if depth <= 0:
            return self.quiescence(position, alpha, beta, ply, 4, moves)
        key = self.key(position)
        entry = self.tt.get(key)
        tt_move = entry.best if entry is not None else None
        if entry is not None and entry.depth >= depth:
            if entry.flag == _EXACT:
                return entry.score
            if entry.flag == _LOWER and entry.score > alpha:
                alpha = entry.score
            elif entry.flag == _UPPER and entry.score < beta:
                beta = entry.score
            if alpha >= beta:
                return entry.score
        alpha_orig, beta_orig = alpha, beta
        best_score = -INF
        best_move: Move | None = None
        for move in self.order(moves, tt_move):
            child = self.engine.apply_move(position, move)
            score = -self.negamax(child, depth - 1, -beta, -alpha, ply + 1)
            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break
        if best_move is not None:
            self._best_at[key] = best_move
        if len(self.tt) < _TT_MAX:
            if best_score <= alpha_orig:
                flag = _UPPER
            elif best_score >= beta_orig:
                flag = _LOWER
            else:
                flag = _EXACT
            self.tt[key] = _TTEntry(depth, best_score, flag, best_move)
        return best_score

    def root_search(
        self, position: Position, moves: list[Move], max_depth: int
    ) -> tuple[Move, int, dict[Move, int], int]:
        """Итеративное углубление. Возвращает (ход, оценка, все оценки, глубина)."""

        ordered = self.order(moves)
        best_move = ordered[0]
        best_score = -INF
        best_scores: dict[Move, int] = {move: -INF for move in ordered}
        completed = 0
        previous: Move | None = None
        for depth in range(1, max_depth + 1):
            try:
                self.check_limits()
                iteration_ordered = self.order(moves, previous)
                scores: dict[Move, int] = {}
                iteration_best = iteration_ordered[0]
                iteration_score = -INF
                # Полное окно для каждого корневого хода: так мы получаем
                # точные оценки и можем найти все равноценные лучшие ходы.
                for move in iteration_ordered:
                    self.tick()
                    child = self.engine.apply_move(position, move)
                    score = -self.negamax(child, depth - 1, -INF, INF, 1)
                    scores[move] = score
                    if score > iteration_score:
                        iteration_score = score
                        iteration_best = move
                best_move = iteration_best
                best_score = iteration_score
                best_scores = scores
                completed = depth
                previous = iteration_best
                if abs(best_score) >= MATE_SCORE - 1000:
                    break
                # После каждой итерации проверяем время, чтобы не начать
                # заведомо не завершаемый следующий проход.
                self.check_limits()
            except HintTimeout:
                break
        return best_move, best_score, best_scores, completed

    def principal_line(
        self, position: Position, best_move: Move, limit: int = 8
    ) -> list[Move]:
        line = [best_move]
        try:
            current = self.engine.apply_move(position, best_move)
        except Exception:  # noqa: BLE001
            return line
        for _ in range(limit - 1):
            move = self._best_at.get(self.key(current))
            if move is None:
                break
            try:
                current = self.engine.apply_move(current, move)
            except Exception:  # noqa: BLE001
                break
            line.append(move)
        return line


def _capture_map(engine: RuleEngine, position: Position) -> dict[str, list[Move]]:
    """Для позиции (как есть) вернуть захватываемые цели соперника."""

    result: dict[str, list[Move]] = {}
    opposite_turn = Position(position.board, opponent(position.turn), position.quiet_plies)
    try:
        replies = engine.legal_moves(opposite_turn)
    except Exception:  # noqa: BLE001
        return result
    for move in replies:
        if not move.captures:
            continue
        for square in move.captures:
            result.setdefault(square_name(square), []).append(move)
    return result


def _short_square_list(squares: list[str], limit: int = 3) -> str:
    if len(squares) <= limit:
        return ", ".join(squares)
    return ", ".join(squares[:limit]) + "…"


def explain_hint(
    engine: RuleEngine,
    position: Position,
    result: HintResult,
    *,
    show_eval: bool = True,
) -> str:
    """Составить краткое (2–4 предложения) объяснение программно."""

    variant = engine.variant
    move = result.move
    after = engine.apply_move(position, move)
    mover = position.turn
    is_loss = result.is_forced_loss
    if is_loss:
        first = (
            f"Позиция проигрышная, лучший ход — {move.notation()}, "
            f"оценка: {result.eval:.2f}."
        )
    else:
        eval_text = f"{result.eval:+.2f}"
        if result.eval > 0.05:
            who = "в вашу пользу"
        elif result.eval < -0.05:
            who = "в пользу соперника"
        else:
            who = "равные шансы"
        first = f"Рекомендуемый ход: {move.notation()}."
        if show_eval:
            first += f" Оценка: {eval_text} ({who})."

    features: list[str] = []
    was_attacked = _capture_map(engine, position)
    try:
        replies = engine.legal_moves(after)
    except Exception:  # noqa: BLE001
        replies = []
    # Что изменилось в угрозах и защите.
    hanging: set[str] = set()
    for reply in replies:
        hanging.update(square_name(square) for square in reply.captures)
    protected = sorted(set(was_attacked) - hanging)
    if move.captures:
        n = move.captured_count
        if variant.is_podavki:
            features.append(
                f"взятие обязательно даже в поддавках: снято {n} "
                f"{'шашка' if n == 1 else 'шашек'} соперника"
            )
        else:
            features.append(
                f"выигрывает материал — снимает {n} "
                f"{'шашку' if n == 1 else 'шашки'} соперника"
            )
    else:
        features.append("тихий ход без взятия")
    if move.promoted:
        features.append("превращает простую в дамку")
    if not replies:
        if variant.win_without_moves:
            features.append("у соперника не остаётся ходов — по правилам поддавок это ваша победа")
        else:
            features.append("у соперника не остаётся ходов — это победа")
    else:
        captures = [m for m in replies if m.is_capture]
        if captures and len(captures) == len(replies):
            features.append(
                f"вынуждает соперника к взятию ({captures[0].notation()})"
            )
        elif captures:
            features.append("создаёт угрозу взятия на следующем ходу")
        elif result.eval > 0.05:
            features.append("укрепляет позицию без немедленного взятия")
    if protected and not variant.is_podavki:
        features.append(f"защищает шашку на {_short_square_list(protected)}")
    if hanging:
        if variant.is_podavki:
            features.append(
                f"подставляет под взятие шашку на {_short_square_list(sorted(hanging))}"
            )
        else:
            features.append(
                f"оставляет под ударом {_short_square_list(sorted(hanging))}"
            )
    # Контроль больших диагоналей.
    def _long_diag_control(pos: Position, color: str) -> int:
        total = 0
        for index, piece in enumerate(pos.board.cells):
            if piece is None or piece.color != color:
                continue
            row, col = divmod(index, 8)
            if row == col or row + col == 7:
                total += 2 if piece.king else 1
        return total

    before_diag = _long_diag_control(position, mover)
    after_diag = _long_diag_control(after, mover)
    if after_diag > before_diag:
        features.append("усиливает контроль большой диагонали")
    elif move.start[0] == move.start[1] or sum(move.start) == 7:
        features.append("освобождает большую диагональ для манёвра")
    if result.is_forced_win:
        if result.mate_in is not None:
            features.append(f"ведёт к форсированной победе (мат в {result.mate_in} хода)")
        else:
            features.append("ведёт к форсированной победе")
    # Петров triangle: просто упомянуть, если эвристика сработала и ход её
    # не ухудшает.
    if variant.flying_kings:
        before_tri = _petrov_triangle_bonus(position, mover, variant)
        after_tri = _petrov_triangle_bonus(after, mover, variant)
        if after_tri > before_tri:
            features.append("укрепляет «треугольник Петрова» для ловли дамки")
    # Мобильность соперника после хода.
    if replies:
        features.append(f"у соперника остаётся {len(replies)} допустимых ходов")
    second = "Почему: " + ", ".join(features[:4]) + "."
    result.reasoning = second
    sentences = [first, second]
    if result.principal_variation and len(result.principal_variation) > 1:
        line = " ".join(m.notation() for m in result.principal_variation[:6])
        sentences.append(f"Главная линия: {line}.")
    return " ".join(sentences[:4])


class HintEngine:
    """Высокоинтеллектуальная подсказка для текущей позиции."""

    def __init__(
        self,
        variant: RuleVariant | str = "russian",
        *,
        max_depth: int = HINT_DEFAULT_DEPTH,
    ) -> None:
        self.variant = get_variant(variant) if isinstance(variant, str) else variant
        self.max_depth = max(8, int(max_depth))

    @staticmethod
    def _extract(state: Any) -> tuple[Position, RuleVariant | None]:
        if isinstance(state, Position):
            return state, None
        position = getattr(state, "position", None)
        if isinstance(position, Position):
            variant = getattr(state, "variant", None)
            if isinstance(variant, str):
                variant = get_variant(variant)
            return position, variant if isinstance(variant, RuleVariant) else None
        raise TypeError(
            "HintEngine.suggest ожидает Position или объект с .position (GameSession)"
        )

    def suggest(
        self,
        state: Any,
        time_budget: float = 2.0,
        *,
        cancel_event: Any = None,
        max_depth: int | None = None,
        pv_length: int = 8,
    ) -> HintResult:
        """Найти лучший ход. Бросает ``ValueError``, если ходов нет.

        ``state`` — Position или GameSession (у неё берутся позиция и вариант).
        Расчёт можно прервать через ``cancel_event`` (threading.Event);
        при отмене пробрасывается ``SearchCancelled``.
        """

        position, state_variant = self._extract(state)
        variant = state_variant or self.variant
        engine = RuleEngine(variant)
        moves = engine.legal_moves(position)
        if not moves:
            raise ValueError("В позиции нет допустимых ходов — подсказка недоступна")
        if cancel_event is not None and cancel_event.is_set():
            raise SearchCancelled("Расчёт подсказки отменён")
        started = time.monotonic()
        budget = max(0.01, float(time_budget))
        target_depth = self.max_depth if max_depth is None else max(1, int(max_depth))
        searcher = _HintSearcher(engine, variant, started + budget, cancel_event)
        move, score, scores, completed = searcher.root_search(
            position, moves, target_depth
        )
        # Точные равноценные альтернативы (без основного хода).
        if completed > 0:
            alternatives = [
                other for other, value in scores.items()
                if other != move and value == score
            ]
        else:
            alternatives = []
        pv = searcher.principal_line(position, move, pv_length) if completed else [move]

        loss = score <= -(MATE_SCORE - 10_000)
        win = score >= MATE_SCORE - 10_000
        mate_in = None
        if abs(score) >= MATE_SCORE - 10_000:
            plies = max(1, MATE_SCORE - abs(score))
            mate_in = max(1, (plies + 1) // 2)
            eval_value = (99.0 - min(90.0, plies * 0.01)) * (1.0 if score > 0 else -1.0)
        else:
            eval_value = score / 100.0

        result = HintResult(
            move=move,
            eval=round(float(eval_value), 2),
            alternatives=alternatives,
            principal_variation=pv,
            score_cp=score,
            depth=completed,
            nodes=searcher.nodes,
            elapsed=time.monotonic() - started,
            is_forced_win=win,
            is_forced_loss=loss,
            mate_in=mate_in,
        )
        result.explanation = explain_hint(engine, position, result)
        return result


__all__ = [
    "HINT_DEFAULT_DEPTH",
    "HintEngine",
    "HintResult",
    "HintTimeout",
    "explain_hint",
    "rich_evaluate",
]
