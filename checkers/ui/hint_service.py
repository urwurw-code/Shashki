"""Фоновый расчёт высокоинтеллектуальной подсказки."""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..ai import HintEngine, SearchAborted
from ..ai.hint import HintResult
from ..engine import Position

logger = logging.getLogger(__name__)

HintCallback = Callable[[HintResult], None]
HintErrorCallback = Callable[[BaseException], None]


class HintService:
    """Один фоновый поток; новый запрос или отмена отменяет старый."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shashki-hint")
        self._lock = threading.Lock()
        self._generation = 0
        self._cancel_event = threading.Event()
        self._pending: tuple[int, HintCallback, HintErrorCallback] | None = None
        self._queue: "queue.Queue[tuple[int, HintResult | None, BaseException | None]]" = queue.Queue()
        self._closed = False

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._pending is not None

    def request(
        self,
        position: Position,
        variant_key: str,
        *,
        time_budget: float = 2.0,
        on_result: HintCallback,
        on_error: HintErrorCallback,
        max_depth: int | None = None,
    ) -> int:
        with self._lock:
            if self._closed:
                raise RuntimeError("Служба подсказки уже остановлена")
            self._generation += 1
            if self._cancel_event is not None:
                self._cancel_event.set()
            generation = self._generation
            event = threading.Event()
            self._cancel_event = event
            self._pending = (generation, on_result, on_error)

        def work() -> None:
            try:
                engine = HintEngine(variant_key)
                result = engine.suggest(
                    position, float(time_budget),
                    cancel_event=event, max_depth=max_depth,
                )
            except SearchAborted as exc:
                if not event.is_set():
                    self._queue.put((generation, None, exc))
            except BaseException as exc:  # noqa: BLE001 - ошибка должна вернуться в UI
                logger.exception("Ошибка фоновой подсказки")
                self._queue.put((generation, None, exc))
            else:
                self._queue.put((generation, result, None))

        self._executor.submit(work)
        return generation

    def cancel(self) -> None:
        with self._lock:
            self._generation += 1
            if self._cancel_event is not None:
                self._cancel_event.set()
            self._pending = None

    def poll(self) -> list[int]:
        handled: list[int] = []
        while True:
            try:
                generation, result, error = self._queue.get_nowait()
            except queue.Empty:
                break
            with self._lock:
                pending = self._pending
                if pending is None or pending[0] != generation:
                    continue
                self._pending = None
            _gen, on_result, on_error = pending
            try:
                if result is not None:
                    on_result(result)
                elif error is not None:
                    on_error(error)
            except Exception:  # noqa: BLE001
                logger.exception("Ошибка обработки подсказки")
            handled.append(generation)
        return handled

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)


__all__ = ["HintService"]
