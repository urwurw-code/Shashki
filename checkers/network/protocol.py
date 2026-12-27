"""Формат сообщений локальной сети: JSON-строки с разделителем перевода строки.

Сетевой слой использует только стандартную библиотеку Python.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from .. import __version__
from ..engine import VARIANT_LIST
from ..names import normalize_player_name

PROTOCOL_VERSION = 1
DEFAULT_DISCOVERY_PORT = 54321
TCP_PORT_RANGE: tuple[int, ...] = tuple(range(54322, 54331))
ANNOUNCE_INTERVAL = 2.5
PEER_TIMEOUT = 10.0
INCOMING_AUTO_ACCEPT = 10.0
INVITE_TIMEOUT = 30.0
CONNECT_TIMEOUT = 6.0
INACTIVITY_TIMEOUT = 30.0
SYNC_EVERY = 5
CHAT_MAX_LEN = 500
CHAT_MIN_INTERVAL = 1.0
MAX_PACKET = 64 * 1024
SUPPORTED_RULES: tuple[str, ...] = tuple(v.key for v in VARIANT_LIST)

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACE_RUN = re.compile(r"\s+")


class ProtocolError(ValueError):
    """Некорректный или слишком большой сетевой пакет."""


def new_id() -> str:
    """Короткий уникальный идентификатор запроса/подключения."""

    return uuid.uuid4().hex[:12]


def sanitize_name(name: Any, fallback: str = "PC") -> str:
    """Нормализовать сетевое имя (буквы/цифры/пробел/_/- , до 32 символов)."""

    return normalize_player_name(name, default=fallback)


def clean_chat_text(text: Any) -> str:
    """Нормализовать текст чата: одна строка, без управляющих символов, ≤500."""

    # Управляющие символы заменяем пробелом, чтобы не склеивать слова.
    value = _CONTROL_CHARS.sub(" ", str(text or ""))
    value = _SPACE_RUN.sub(" ", value).strip()
    return value[:CHAT_MAX_LEN]


def version_major(version: Any) -> int | None:
    """Выделить старшую цифру версии (например, ``"2.0.0" -> 2``)."""

    match = re.match(r"\s*(\d+)", str(version or ""))
    return int(match.group(1)) if match else None


def version_compatible(version: Any) -> bool:
    """Совместима ли версия собеседника с текущим протоколом (та же старшая)."""

    return version_major(version) == version_major(__version__)


def encode_message(message: dict[str, Any]) -> bytes:
    """Сериализовать сообщение в одну UTF-8 JSON-строку с ``\\n``."""

    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("Сообщение должно быть объектом с полем type")
    try:
        data = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"Не удалось сериализовать сообщение: {exc}") from exc
    if len(data) + 1 > MAX_PACKET:
        raise ProtocolError("Сообщение превышает допустимый размер 64 КБ")
    return data + b"\n"


def decode_message(raw: bytes | str) -> dict[str, Any]:
    """Разобрать одно сообщение; пустые строки игнорируются."""

    if isinstance(raw, bytes):
        if len(raw) > MAX_PACKET:
            raise ProtocolError("Входящий пакет больше 64 КБ")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("Пакет не является корректным UTF-8") from exc
    else:
        text = raw
        if len(text.encode("utf-8", "replace")) > MAX_PACKET:
            raise ProtocolError("Входящий пакет больше 64 КБ")
    text = text.strip()
    if not text:
        return {}
    try:
        message = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ProtocolError("Пакет не является корректным JSON") from exc
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("Сообщение должно быть объектом с полем type")
    return message


class MessageReader:
    """Буфер входящего TCP-потока и выделение из него JSON-сообщений."""

    def __init__(self, max_packet: int = MAX_PACKET) -> None:
        self._buffer = bytearray()
        self.max_packet = max_packet

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        """Добавить байты и вернуть все полностью полученные сообщения."""

        if not data:
            return []
        self._buffer.extend(data)
        messages: list[dict[str, Any]] = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                if len(self._buffer) > self.max_packet:
                    raise ProtocolError("Входящий пакет больше 64 КБ")
                break
            line = bytes(self._buffer[:newline])
            del self._buffer[: newline + 1]
            if len(line) > self.max_packet:
                raise ProtocolError("Входящий пакет больше 64 КБ")
            if line.strip():
                messages.append(decode_message(line))
            if len(messages) > 64:
                raise ProtocolError("Слишком много сообщений в одном пакете")
        return messages


# ---------------------------------------------------------------------- конструкторы сообщений
def make_announce(
    *,
    instance_id: str,
    name: str,
    tcp_port: int,
    discovery_port: int = DEFAULT_DISCOVERY_PORT,
    rules: tuple[str, ...] | list[str] = SUPPORTED_RULES,
    has_game: bool = False,
    version: str = __version__,
) -> dict[str, Any]:
    """UDP-анонс присутствия (рассылается каждые 2–3 секунды)."""

    return {
        "type": "checkers_announce",
        "id": instance_id,
        "name": sanitize_name(name),
        "port": int(tcp_port),
        "discovery_port": int(discovery_port),
        "version": str(version),
        "rules": list(rules),
        "has_game": bool(has_game),
    }


def make_bye(*, instance_id: str, name: str) -> dict[str, Any]:
    """Сообщение об уходе из сети."""

    return {"type": "checkers_bye", "id": instance_id, "name": sanitize_name(name)}


def make_invite(
    *,
    instance_id: str,
    name: str,
    tcp_port: int,
    discovery_port: int = DEFAULT_DISCOVERY_PORT,
    rules: tuple[str, ...] | list[str] = SUPPORTED_RULES,
    version: str = __version__,
    token: str | None = None,
) -> dict[str, Any]:
    """UDP-приглашение в партию."""

    return {
        "type": "checkers_invite",
        "id": instance_id,
        "name": sanitize_name(name),
        "port": int(tcp_port),
        "discovery_port": int(discovery_port),
        "version": str(version),
        "rules": list(rules),
        "token": token or new_id(),
        "ts": int(time.time()),
    }


def make_hello(
    *,
    name: str,
    kind: str = "connect",
    invite_token: str | None = None,
    rules: tuple[str, ...] | list[str] = SUPPORTED_RULES,
    version: str = __version__,
) -> dict[str, Any]:
    """TCP-рукопожатие hello → hello_ack."""

    message: dict[str, Any] = {
        "type": "hello",
        "protocol": PROTOCOL_VERSION,
        "name": sanitize_name(name),
        "version": str(version),
        "rules": list(rules),
        "kind": kind,
    }
    if invite_token:
        message["invite_token"] = str(invite_token)
    return message


def make_hello_ack(*, name: str, version: str = __version__) -> dict[str, Any]:
    return {
        "type": "hello_ack",
        "protocol": PROTOCOL_VERSION,
        "name": sanitize_name(name),
        "version": str(version),
    }


def make_reject(reason: str) -> dict[str, Any]:
    return {"type": "reject", "reason": str(reason)[:300]}


def make_move_message(
    move: Any,
    *,
    move_id: str | None = None,
    ply: int | None = None,
) -> dict[str, Any]:
    """Сообщение хода в требуемом формате from/to/captures + path/promoted/ply."""

    from ..engine import square_name

    return {
        "type": "move",
        "from": square_name(move.start),
        "to": square_name(move.end),
        "captures": [square_name(coord) for coord in move.captures],
        "path": [square_name(coord) for coord in move.path],
        "promoted": bool(move.promoted),
        "move_id": move_id or new_id(),
        "ply": ply,
    }


def make_move_ack(move_id: str) -> dict[str, Any]:
    return {"type": "move_ack", "move_id": str(move_id)}


def make_move_reject(move_id: str, reason: str) -> dict[str, Any]:
    return {"type": "move_reject", "move_id": str(move_id), "reason": str(reason)[:300]}


def make_chat_message(*, sender: str, text: str, ts: float | None = None) -> dict[str, Any]:
    return {
        "type": "chat",
        "from": sanitize_name(sender),
        "text": clean_chat_text(text),
        "ts": int(ts if ts is not None else time.time()),
    }


def make_start_request(*, variant: str, initiator_color: str) -> dict[str, Any]:
    if initiator_color not in ("white", "black", "random"):
        initiator_color = "white"
    return {
        "type": "start_request",
        "variant": str(variant),
        "initiator_color": initiator_color,
    }


def make_start_response(
    *,
    accepted: bool,
    reason: str = "",
    initiator_color: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "type": "start_response", "accepted": bool(accepted),
        "reason": str(reason)[:200],
    }
    if initiator_color is not None:
        message["initiator_color"] = (
            initiator_color if initiator_color in ("white", "black", "random") else "white"
        )
    return message


def make_side_draw(*, initiator_color: str) -> dict[str, Any]:
    """Результат жребия: фактический цвет инициатора (белые или чёрные)."""

    return {
        "type": "side_draw",
        "initiator_color": "white" if initiator_color == "white" else "black",
    }


def make_sync(*, ply: int, position_hash: str) -> dict[str, Any]:
    return {"type": "sync", "ply": int(ply), "hash": str(position_hash)}


def make_ping() -> dict[str, Any]:
    return {"type": "ping", "ts": int(time.time() * 1000)}


def make_pong(ts: Any = None) -> dict[str, Any]:
    return {"type": "pong", "ts": ts}


def make_leave(reason: str = "") -> dict[str, Any]:
    return {"type": "leave", "reason": str(reason)[:200]}


def make_resign() -> dict[str, Any]:
    return {"type": "resign"}


__all__ = [
    "ANNOUNCE_INTERVAL",
    "CHAT_MAX_LEN",
    "CHAT_MIN_INTERVAL",
    "CONNECT_TIMEOUT",
    "DEFAULT_DISCOVERY_PORT",
    "INACTIVITY_TIMEOUT",
    "INCOMING_AUTO_ACCEPT",
    "INVITE_TIMEOUT",
    "MAX_PACKET",
    "PEER_TIMEOUT",
    "PROTOCOL_VERSION",
    "SUPPORTED_RULES",
    "SYNC_EVERY",
    "TCP_PORT_RANGE",
    "MessageReader",
    "ProtocolError",
    "clean_chat_text",
    "decode_message",
    "encode_message",
    "make_announce",
    "make_bye",
    "make_chat_message",
    "make_hello",
    "make_hello_ack",
    "make_invite",
    "make_leave",
    "make_move_ack",
    "make_move_message",
    "make_move_reject",
    "make_ping",
    "make_pong",
    "make_reject",
    "make_resign",
    "make_side_draw",
    "make_start_request",
    "make_start_response",
    "make_sync",
    "new_id",
    "sanitize_name",
    "version_compatible",
    "version_major",
]
