"""Фоновый расчёт хода ИИ через один рабочий поток."""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..ai import AIPlayer, SearchAborted
from ..engine import Move, Position

logger = logging.getLogger(__name__)

ResultCallback = Callable[[Move], None]
ErrorCallback = Callable[[BaseException], None]


class AIService:
    """Очередь из одного задания: новый запрос отменяет предыдущий.

    Результаты возвращаются в главный поток через :meth:`poll`.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shashki-ai")
        self._lock = threading.Lock()
        self._generation = 0
        self._cancel_event = threading.Event()
        self._pending: dict[int, tuple[ResultCallback, ErrorCallback]] = {}
        self._queue: "queue.Queue[tuple[int, Move | None, BaseException | None]]" = queue.Queue()
        self._closed = False

    def request(
        self,
        position: Position,
        variant_key: str,
        level: int,
        *,
        on_result: ResultCallback,
        on_error: ErrorCallback,
        time_limit: float | None = None,
    ) -> int:
        """Запустить расчёт хода; вернуть номер поколения запроса."""

        with self._lock:
            if self._closed:
                raise RuntimeError("Служба ИИ уже остановлена")
            self._generation += 1
            if self._cancel_event is not None:
                self._cancel_event.set()
            generation = self._generation
            event = threading.Event()
            self._cancel_event = event
            self._pending = {generation: (on_result, on_error)}

        def work() -> None:
            try:
                player = AIPlayer(variant_key)
                move = player.choose_move(
                    position,
                    level,
                    time_limit=time_limit,
                    cancel_event=event,
                )
            except SearchAborted as exc:
                if not event.is_set():
                    self._queue.put((generation, None, exc))
            except BaseException as exc:  # noqa: BLE001 - ошибка должна вернуться в UI
                logger.exception("Ошибка фонового расчёта ИИ")
                self._queue.put((generation, None, exc))
            else:
                self._queue.put((generation, move, None))

        self._executor.submit(work)
        return generation

    def cancel(self) -> None:
        """Отменить текущий запрос; его результат будет проигнорирован."""

        with self._lock:
            self._generation += 1
            if self._cancel_event is not None:
                self._cancel_event.set()
            self._pending.clear()

    def poll(self) -> list[int]:
        """Обработать готовые результаты в главном потоке. Вернуть их поколения."""

        handled: list[int] = []
        while True:
            try:
                generation, move, error = self._queue.get_nowait()
            except queue.Empty:
                break
            with self._lock:
                if generation != self._generation:
                    continue
                callbacks = self._pending.pop(generation, None)
            if callbacks is None:
                continue
            on_result, on_error = callbacks
            try:
                if move is not None:
                    on_result(move)
                elif error is not None:
                    on_error(error)
            except Exception:  # noqa: BLE001 - UI не должен падать из-за callback
                logger.exception("Ошибка обработки результата ИИ")
            handled.append(generation)
        return handled

    def shutdown(self) -> None:
        """Отменить задание и освободить поток."""

        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)
