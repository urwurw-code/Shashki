"""Двустороннее TCP-соединение с фоновым чтением JSON-сообщений."""

from __future__ import annotations

import logging
import socket
import threading
from typing import Callable

from . import protocol

logger = logging.getLogger(__name__)

MessageCallback = Callable[[dict], None]
ClosedCallback = Callable[[str], None]


class PeerConnection:
    """Обёртка сокета: отправка из любого потока, чтение — в своём потоке."""

    def __init__(
        self,
        sock: socket.socket,
        *,
        on_message: MessageCallback,
        on_closed: ClosedCallback,
        name: str = "peer",
        recv_timeout: float = 0.25,
    ) -> None:
        self.sock = sock
        try:
            self.sock.settimeout(recv_timeout)
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.name = name
        self._on_message = on_message
        self._on_closed = on_closed
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._closed = False
        self._thread = threading.Thread(
            target=self._reader_loop, name=f"shashki-peer-{name}", daemon=True
        )
        self._thread.start()

    @property
    def alive(self) -> bool:
        """Открыто ли соединение."""

        with self._state_lock:
            return not self._closed

    def send(self, message: dict) -> None:
        """Отправить сообщение (потокобезопасно)."""

        data = protocol.encode_message(message)
        with self._send_lock:
            with self._state_lock:
                if self._closed:
                    raise ConnectionError("Соединение закрыто")
            try:
                self.sock.sendall(data)
            except OSError as exc:
                raise ConnectionError(f"Ошибка отправки: {exc}") from exc

    def _reader_loop(self) -> None:
        reader = protocol.MessageReader()
        reason = "Соединение закрыто"
        while not self._stop.is_set():
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._stop.is_set():
                    reason = f"Ошибка соединения: {exc}"
                break
            if not data:
                if not self._stop.is_set():
                    reason = "Соперник закрыл соединение"
                break
            try:
                messages = reader.feed(data)
            except protocol.ProtocolError as exc:
                reason = f"Некорректный пакет от соперника: {exc}"
                break
            for message in messages:
                if self._stop.is_set():
                    break
                try:
                    self._on_message(message)
                except Exception:  # noqa: BLE001 - ошибка обработчика не должна рвать соединение
                    logger.exception("Ошибка обработчика сетевого сообщения")
        self._finish(reason)

    def close(self, reason: str = "Соединение закрыто", *, notify_peer: bool = False) -> None:
        """Закрыть соединение; при желании отправить сопернику leave."""

        if notify_peer and self.alive:
            try:
                self.send(protocol.make_leave(reason))
            except (ConnectionError, protocol.ProtocolError):
                pass
        self._finish(reason)

    def _finish(self, reason: str) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
        self._stop.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            self._on_closed(reason)
        except Exception:  # noqa: BLE001
            logger.exception("Ошибка обработчика закрытия соединения")


__all__ = ["PeerConnection"]
