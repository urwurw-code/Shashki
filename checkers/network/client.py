"""Исходящее TCP-подключение и рукопожатие hello → hello_ack."""

from __future__ import annotations

import socket
import time
from typing import Iterable

from .. import __version__
from . import protocol


class ConnectionRejected(ConnectionError):
    """Соперник отклонил подключение (или несовместимая версия)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def perform_handshake(
    host: str,
    port: int,
    *,
    name: str,
    kind: str = "connect",
    invite_token: str | None = None,
    rules: Iterable[str] = protocol.SUPPORTED_RULES,
    timeout: float = protocol.CONNECT_TIMEOUT,
    version: str = __version__,
) -> tuple[socket.socket, dict]:
    """Подключиться по TCP, отправить hello и дождаться hello_ack/reject.

    В случае ошибки сокет закрывается. При успехе возвращаются открытый сокет
    и сообщение ``hello_ack``; дальнейшее чтение выполняет ``PeerConnection``.
    """

    timeout = max(0.2, float(timeout))
    sock: socket.socket | None = None
    try:
        sock = socket.create_connection((str(host), int(port)), timeout=timeout)
        sock.settimeout(timeout)
        hello = protocol.make_hello(
            name=name, kind=kind, invite_token=invite_token,
            rules=tuple(rules), version=version,
        )
        sock.sendall(protocol.encode_message(hello))
        reader = protocol.MessageReader()
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Соперник не ответил на рукопожатие")
            sock.settimeout(min(0.5, remaining))
            try:
                data = sock.recv(4096)
            except socket.timeout:
                continue
            if not data:
                raise ConnectionError("Соперник закрыл соединение во время рукопожатия")
            for message in reader.feed(data):
                mtype = message.get("type")
                if mtype == "reject":
                    raise ConnectionRejected(str(message.get("reason") or "Подключение отклонено"))
                if mtype == "hello_ack":
                    if message.get("protocol") != protocol.PROTOCOL_VERSION:
                        raise ConnectionRejected("Несовместимая версия протокола")
                    if not protocol.version_compatible(message.get("version")):
                        raise ConnectionRejected("Несовместимая версия игры")
                    ack = dict(message)
                    ack["name"] = protocol.sanitize_name(ack.get("name"), "PC")
                    return sock, ack
                # Прочие сообщения до завершения рукопожатия игнорируем.
    except Exception:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        raise


__all__ = ["ConnectionRejected", "perform_handshake"]
