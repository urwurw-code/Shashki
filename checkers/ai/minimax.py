"""Игровой ИИ: десять уровней сложности, альфа-бета поиск и книга дебютов.

Модуль не зависит от Pygame. Поиск можно отменить через ``threading.Event``
и ограничить по времени; интерфейс запускает его в отдельном потоке.
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from typing import Literal

from ..engine import (
    Move,
    Position,
    RuleEngine,
    RuleVariant,
    get_variant,
)
from .book import book_reply
from .evaluation import evaluate

MATE_SCORE = 1_000_000
INF = 2_000_000_000
_EXACT = 0
_LOWER = 1
_UPPER = 2
_MAX_TT_ENTRIES = 350_000

AIRank = Literal["random", "noisy_greedy", "greedy", "search"]


class SearchAborted(Exception):
    """Базовое исключение прерванного поиска."""


class SearchCancelled(SearchAborted):
    """Поиск отменён вызывающей стороной."""


class SearchTimeout(SearchAborted):
    """Истекло время, отведённое на ход."""


@dataclass(frozen=True, slots=True)
class LevelSpec:
    """Параметры уровня сложности."""

    level: int
    name: str
    description: str
    kind: AIRank
    depth: int = 0
    time_limit: float = 0.0
    use_book: bool = False
    noise: int = 0
    mistake_probability: float = 0.0


AI_LEVELS: tuple[LevelSpec, ...] = (
    LevelSpec(1, "Новичок", "Случайные допустимые ходы", "random", time_limit=0.01),
    LevelSpec(
        2,
        "Любитель",
        "Видит выгоду, но часто ошибается",
        "noisy_greedy",
        time_limit=0.05,
        noise=42,
        mistake_probability=0.18,
    ),
    LevelSpec(
        3,
        "Уверенный игрок",
        "Выбирает лучший ход на один шаг вперёд",
        "greedy",
        depth=1,
        time_limit=0.2,
    ),
    LevelSpec(4, "Ученик", "Минимакс с альфа-бета, глубина 2", "search", depth=2, time_limit=0.30),
    LevelSpec(5, "Тактик", "Считает короткие размены, глубина 3", "search", depth=3, time_limit=0.55),
    LevelSpec(6, "Стратег", "Видит форсированные продолжения, глубина 4", "search", depth=4, time_limit=0.90),
    LevelSpec(7, "Эксперт", "Глубокий тактический расчёт, глубина 5", "search", depth=5, time_limit=1.40),
    LevelSpec(
        8,
        "Мастер",
        "Глубина 6, дебютная книга и точная оценка",
        "search",
        depth=6,
        time_limit=2.10,
        use_book=True,
    ),
    LevelSpec(
        9,
        "Международный мастер",
        "Глубина 8, дебютная книга и тонкая позиционная игра",
        "search",
        depth=8,
        time_limit=3.00,
        use_book=True,
    ),
    LevelSpec(
        10,
        "Гроссмейстер",
        "Максимальная глубина 10, книга дебютов и лучшая оценка",
        "search",
        depth=10,
        time_limit=4.20,
        use_book=True,
    ),
)

LEVEL_NAMES: tuple[str, ...] = tuple(spec.name for spec in AI_LEVELS)


def get_level(level: int) -> LevelSpec:
    """Получить описание уровня 1–10."""

    if not isinstance(level, int) or not 1 <= level <= 10:
        raise ValueError(f"Уровень ИИ должен быть целым числом от 1 до 10, получено {level!r}")
    return AI_LEVELS[level - 1]


@dataclass(slots=True)
class SearchStats:
    """Статистика последнего выбора хода (для отладки и интерфейса)."""

    level: int = 0
    depth: int = 0
    score: int = 0
    nodes: int = 0
    elapsed: float = 0.0
    book_used: bool = False


@dataclass(slots=True)
class _TTEntry:
    depth: int
    score: int
    flag: int
    best: Move | None


class AIPlayer:
    """Выбор хода для заданного варианта правил.

    Один экземпляр можно использовать многократно. Он не потокобезопасен:
    для каждого фонового расчёта интерфейс создаёт отдельный экземпляр.
    """

    def __init__(self, variant: RuleVariant | str, rng: random.Random | None = None) -> None:
        self.variant = get_variant(variant) if isinstance(variant, str) else variant
        self.engine = RuleEngine(self.variant)
        self.rng = rng or random.Random()
        self.last_stats = SearchStats()

    # ------------------------------------------------------------------ API
    def choose_move(
        self,
        position: Position,
        level: int,
        *,
        time_limit: float | None = None,
        cancel_event: threading.Event | None = None,
        use_book: bool = True,
    ) -> Move:
        """Выбрать ход. Бросает ``SearchAborted`` при отмене или нехватке времени."""

        spec = get_level(level)
        moves = self.engine.legal_moves(position)
        if not moves:
            raise ValueError("В позиции нет допустимых ходов")
        if cancel_event is not None and cancel_event.is_set():
            raise SearchCancelled("Расчёт хода отменён")

        self.last_stats = SearchStats(level=level)
        started = time.monotonic()

        if spec.use_book and use_book and not self.variant.is_podavki:
            reply = book_reply(position, self.engine, self.rng)
            if reply is not None:
                self.last_stats = SearchStats(
                    level=level, book_used=True, elapsed=time.monotonic() - started
                )
                return reply

        if spec.kind == "random":
            self.last_stats.elapsed = time.monotonic() - started
            return self.rng.choice(moves)

        if spec.kind in ("noisy_greedy", "greedy"):
            move = self._heuristic_move(position, moves, spec)
            after_move = self.engine.apply_move(position, move)
            mover_sign = 1 if position.turn == "white" else -1
            self.last_stats = SearchStats(
                level=level,
                depth=1,
                score=evaluate(after_move, self.variant) * mover_sign,
                elapsed=time.monotonic() - started,
            )
            return move

        budget = spec.time_limit if time_limit is None else max(0.0, time_limit)
        searcher = _Searcher(
            engine=self.engine,
            variant=self.variant,
            spec=spec,
            deadline=started + budget,
            cancel_event=cancel_event,
            rng=self.rng,
        )
        # SearchTimeout обрабатывается внутри search(); SearchCancelled
        # (отмена вызывающей стороной) пробрасывается наружу.
        move, stats = searcher.search(position, moves)
        self.last_stats = stats
        return move

    # ------------------------------------------------------------------ эвристики
    def _heuristic_move(self, position: Position, moves: list[Move], spec: LevelSpec) -> Move:
        rng = self.rng
        candidates = list(moves)
        rng.shuffle(candidates)
        if spec.kind == "noisy_greedy" and spec.mistake_probability > 0:
            if rng.random() < spec.mistake_probability:
                return candidates[0]

        best_move = candidates[0]
        best_value = float("-inf")
        mover_sign = 1 if position.turn == "white" else -1
        for move in candidates:
            after = self.engine.apply_move(position, move)
            # После хода очередь переходит сопернику, поэтому оцениваем
            # позицию с точки зрения сделавшего ход, а не новой стороны.
            outcome = self.engine.outcome(after)
            if outcome is not None and outcome.winner is not None:
                mover = "white" if mover_sign == 1 else "black"
                value = float(MATE_SCORE if outcome.winner == mover else -MATE_SCORE)
            else:
                value = float(evaluate(after, self.variant) * mover_sign)
            if spec.kind == "noisy_greedy" and spec.noise:
                value += rng.uniform(-spec.noise, spec.noise)
            if value > best_value:
                best_value = value
                best_move = move
        return best_move


class _Searcher:
    """Один экземпляр поиска с альфа-бета отсечением и таблицей транспозиций."""

    def __init__(
        self,
        *,
        engine: RuleEngine,
        variant: RuleVariant,
        spec: LevelSpec,
        deadline: float,
        cancel_event: threading.Event | None,
        rng: random.Random,
    ) -> None:
        self.engine = engine
        self.variant = variant
        self.spec = spec
        self.deadline = deadline
        self.cancel_event = cancel_event
        self.rng = rng
        self.tt: dict[tuple[str, str], _TTEntry] = {}
        self.nodes = 0
        self._checks = 0
        self.last_completed_depth = 0
        self.last_score = 0

    # ------------------------------------------------------------------ служебное
    def _tick(self) -> None:
        self.nodes += 1
        self._checks += 1
        if self._checks >= 64:
            self._checks = 0
            self._check_limits()

    def _check_limits(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise SearchCancelled("Расчёт хода отменён")
        if time.monotonic() >= self.deadline:
            raise SearchTimeout("Время на ход истекло")

    def _eval_stm(self, position: Position) -> int:
        return evaluate(position, self.variant) if position.turn == "white" else -evaluate(
            position, self.variant
        )

    def _terminal_value(self, ply: int) -> int:
        """Оценка позиции, где у стороны хода нет ходов.

        В обычных шашках это поражение, в поддавках — победа (инверсия).
        """

        if self.variant.win_without_moves:
            return MATE_SCORE - ply
        return -MATE_SCORE + ply

    def _order(
        self,
        moves: list[Move],
        *,
        tt_move: Move | None = None,
        root: bool = False,
        preferred: Move | None = None,
    ) -> list[Move]:
        def priority(move: Move) -> float:
            score = 0.0
            if tt_move is not None and move == tt_move:
                score += 10_000_000
            if preferred is not None and move == preferred:
                score += 9_000_000
            if move.captures:
                score += 1_000_000 + move.captured_count * 10_000
            if move.promoted:
                score += 20_000
            # Небольшое предпочтение центральным полям и продвижению.
            row, col = move.end
            score += (3.5 - abs(col - 3.5)) * 12 + (3.5 - abs(row - 3.5)) * 8
            if root:
                score += self.rng.random() * 5.0
            return score

        return sorted(moves, key=priority, reverse=True)

    # ------------------------------------------------------------------ корень
    def search(self, position: Position, moves: list[Move]) -> tuple[Move, SearchStats]:
        started = time.monotonic()
        fallback = self._order(moves, root=True)[0]
        best_move = fallback
        best_score = -INF
        completed_depth = 0
        previous_best: Move | None = None

        for depth in range(1, self.spec.depth + 1):
            try:
                self._check_limits()
                root_moves = self._order(
                    moves, root=True, preferred=previous_best
                )
                alpha = -INF
                beta = INF
                iteration_best = root_moves[0]
                iteration_score = -INF
                for move in root_moves:
                    self._tick()
                    child = self.engine.apply_move(position, move)
                    score = -self._negamax(
                        child, depth - 1, -beta, -alpha, 1
                    )
                    if score > iteration_score:
                        iteration_score = score
                        iteration_best = move
                    if score > alpha:
                        alpha = score
                best_move = iteration_best
                best_score = iteration_score
                previous_best = iteration_best
                completed_depth = depth
                # Мат найден — более глубокий поиск ничего не улучшит.
                if abs(best_score) >= MATE_SCORE - 1000:
                    break
            except SearchTimeout:
                break

        self.last_completed_depth = completed_depth
        self.last_score = best_score if completed_depth else 0
        stats = SearchStats(
            level=self.spec.level,
            depth=completed_depth,
            score=self.last_score,
            nodes=self.nodes,
            elapsed=time.monotonic() - started,
        )
        return best_move, stats

    # ------------------------------------------------------------------ негамакс
    def _negamax(
        self,
        position: Position,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
    ) -> int:
        self._tick()
        moves = self.engine.legal_moves(position)
        if not moves:
            return self._terminal_value(ply)
        if depth <= 0:
            return self._quiescence(position, alpha, beta, ply, 2, moves)

        alpha_orig = alpha
        beta_orig = beta
        key = (position.board.key(), position.turn[0])
        entry = self.tt.get(key)
        tt_move: Move | None = None
        if entry is not None:
            tt_move = entry.best
            if entry.depth >= depth:
                if entry.flag == _EXACT:
                    return entry.score
                if entry.flag == _LOWER:
                    if entry.score > alpha:
                        alpha = entry.score
                elif entry.flag == _UPPER:
                    if entry.score < beta:
                        beta = entry.score
                if alpha >= beta:
                    return entry.score

        ordered = self._order(moves, tt_move=tt_move)
        best_score = -INF
        best_move: Move | None = None
        for move in ordered:
            child = self.engine.apply_move(position, move)
            score = -self._negamax(child, depth - 1, -beta, -alpha, ply + 1)
            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break

        if len(self.tt) < _MAX_TT_ENTRIES:
            if best_score <= alpha_orig:
                flag = _UPPER
            elif best_score >= beta_orig:
                flag = _LOWER
            else:
                flag = _EXACT
            self.tt[key] = _TTEntry(depth, best_score, flag, best_move)
        return best_score

    def _quiescence(
        self,
        position: Position,
        alpha: int,
        beta: int,
        ply: int,
        remaining: int,
        moves: list[Move] | None = None,
    ) -> int:
        """Доигрывание форсированных взятий в листьях дерева.

        В шашках взятие обязательно, поэтому в «спокойной» позиции взятий нет
        и статическая оценка корректна. Если взятия есть, продолжаем цепочку
        до двух полуходов, чтобы не оценивать позицию посреди размена.
        """

        self._tick()
        if moves is None:
            moves = self.engine.legal_moves(position)
            if not moves:
                return self._terminal_value(ply)
        if remaining <= 0 or not moves[0].is_capture:
            return self._eval_stm(position)

        best = -INF
        for move in self._order(moves):
            child = self.engine.apply_move(position, move)
            score = -self._quiescence(
                child, -beta, -alpha, ply + 1, remaining - 1
            )
            if score > best:
                best = score
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break
        return best


def choose_move(
    position: Position,
    variant: RuleVariant | str,
    level: int,
    *,
    time_limit: float | None = None,
    cancel_event: threading.Event | None = None,
    use_book: bool = True,
    rng: random.Random | None = None,
) -> Move:
    """Удобная функция для одиночного выбора хода."""

    player = AIPlayer(variant, rng=rng)
    return player.choose_move(
        position,
        level,
        time_limit=time_limit,
        cancel_event=cancel_event,
        use_book=use_book,
    )
