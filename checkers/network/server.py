"""TCP-сервер для приёма входящих подключений (порты 54322–54330)."""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from .. import __version__
from . import protocol

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PendingIncoming:
    """Принятый TCP-сокет с уже прочитанным hello, ожидающий решения игрока."""

    token: str
    hello: dict
    conn: socket.socket
    address: str
    received_at: float


class TCPServer:
    """Слушает первый свободный порт из диапазона и принимает подключения.

    Сервер не решает, принимать ли игрока: после чтения ``hello`` он передаёт
    сокет через ``on_incoming`` (потокобезопасная очередь Node), а решение
    принимает игрок или таймер авто-принятия.
    """

    def __init__(
        self,
        *,
        on_incoming: Callable[[PendingIncoming], None],
        host: str = "0.0.0.0",
        ports: Sequence[int] = protocol.TCP_PORT_RANGE,
        handshake_timeout: float = protocol.CONNECT_TIMEOUT,
        version: str = __version__,
    ) -> None:
        self.on_incoming = on_incoming
        self.host = host
        self.ports = tuple(int(p) for p in ports)
        self.handshake_timeout = float(handshake_timeout)
        self.version = str(version)
        self.port: int | None = None
        self.last_error: str | None = None
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._workers: set[threading.Thread] = set()
        self._lock = threading.Lock()
        self._incoming: "queue.Queue[PendingIncoming]" = queue.Queue()
        self._closed_sockets: list[socket.socket] = []

    # ------------------------------------------------------------------ запуск и остановка
    def start(self) -> int:
        """Занять первый свободный порт; вернуть его номер. Бросает ``OSError``."""

        if self._sock is not None:
            return int(self.port or 0)
        self._stop.clear()
        last_error: OSError | None = None
        for port in self.ports:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((self.host, port))
                sock.listen(8)
                sock.settimeout(0.25)
            except OSError as exc:
                last_error = exc
                sock.close()
                continue
            self._sock = sock
            self.port = int(sock.getsockname()[1])
            self._thread = threading.Thread(
                target=self._accept_loop, name="shashki-tcp-server", daemon=True
            )
            self._thread.start()
            logger.info("TCP-сервер слушает %s:%d", self.host, self.port)
            return self.port
        self.last_error = f"Не удалось занять TCP-порт: {last_error}"
        raise OSError(self.last_error)

    def stop(self) -> None:
        """Закрыть слушающий сокет и дождаться потока accept."""

        self._stop.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        with self._lock:
            workers = list(self._workers)
        for worker in workers:
            if worker is not threading.current_thread():
                worker.join(timeout=1.0)

    # ------------------------------------------------------------------ приём
    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            sock = self._sock
            if sock is None:
                break
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                time.sleep(0.05)
                continue
            worker = threading.Thread(
                target=self._read_hello, args=(conn, addr),
                name="shashki-tcp-hello", daemon=True,
            )
            with self._lock:
                self._workers.add(worker)
            worker.start()

    def _finish_worker(self) -> None:
        with self._lock:
            self._workers = {t for t in self._workers if t.is_alive()}

    def _safe_close(self, conn: socket.socket) -> None:
        try:
            conn.close()
        except OSError:
            pass

    def _read_hello(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        """Прочитать hello с таймаутом и передать сокет оркестратору."""

        try:
            conn.settimeout(self.handshake_timeout)
            reader = protocol.MessageReader()
            deadline = time.monotonic() + self.handshake_timeout
            while not self._stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Истекло время ожидания hello")
                conn.settimeout(min(0.5, remaining))
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                if not data:
                    raise ConnectionError("Соединение закрыто до hello")
                messages = reader.feed(data)
                for message in messages:
                    if message.get("type") != "hello":
                        continue
                    reason = self._validate_hello(message)
                    if reason:
                        self._send_reject(conn, reason)
                        self._safe_close(conn)
                        return
                    hello = dict(message)
                    hello["name"] = protocol.sanitize_name(hello.get("name"), "PC")
                    raw_rules = hello.get("rules", [])
                    hello["rules"] = (
                        [str(rule) for rule in raw_rules] if isinstance(raw_rules, list) else []
                    )
                    pending = PendingIncoming(
                        token=protocol.new_id(), hello=hello, conn=conn,
                        address=str(addr[0]), received_at=time.monotonic(),
                    )
                    try:
                        self.on_incoming(pending)
                    except Exception:  # noqa: BLE001 - не роняем поток из-за очереди
                        logger.exception("Не удалось передать входящее подключение")
                        self._send_reject(conn, "Внутренняя ошибка сервера")
                        self._safe_close(conn)
                    return
        except (OSError, ConnectionError, TimeoutError, protocol.ProtocolError) as exc:
            logger.debug("Входящее подключение от %s не прошло hello: %s", addr[0], exc)
            self._safe_close(conn)
        finally:
            self._finish_worker()

    def _validate_hello(self, hello: dict) -> str | None:
        if hello.get("protocol") != protocol.PROTOCOL_VERSION:
            return "Несовместимая версия протокола"
        if not protocol.version_compatible(hello.get("version")):
            return "Несовместимая версия игры"
        if not str(hello.get("name", "")).strip():
            return "Не указано имя игрока"
        if hello.get("kind", "connect") not in ("connect", "invite_response"):
            return "Неизвестный тип подключения"
        return None

    @staticmethod
    def _send_reject(conn: socket.socket, reason: str) -> None:
        try:
            conn.sendall(protocol.encode_message(protocol.make_reject(reason)))
        except OSError:
            pass


__all__ = ["PendingIncoming", "TCPServer"]
