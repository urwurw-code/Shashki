"""Оркестратор локальной сети: обнаружение, сервер, клиент, сессии и события."""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Sequence

from .. import __version__
from ..names import unique_display_name
from . import protocol
from .client import ConnectionRejected, perform_handshake
from .connection import PeerConnection
from .discovery import DiscoveryService, InviteInfo, PeerInfo
from .server import PendingIncoming, TCPServer

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class NetworkEvent:
    """Событие сетевого слоя для главного потока UI."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class IncomingCandidate:
    """Входящее подключение, ожидающее «Принять»/«Отклонить»."""

    token: str
    hello: dict[str, Any]
    conn: socket.socket
    address: str
    received_at: float
    expires_at: float

    @property
    def name(self) -> str:
        return str(self.hello.get("name", "PC"))

    @property
    def kind(self) -> str:
        return str(self.hello.get("kind", "connect"))


class NetworkNode:
    """Один экземпляр сетевого слоя игры.

    Потоки discovery/server/connection никогда не вызывают UI напрямую: они
    складывают события в очередь, которую забирает ``poll_events()`` в главном
    потоке. Все решения о принятии подключений можно принимать через методы
    ``accept_incoming`` / ``reject_incoming``; таймер авто-принятия работает в
    ``update()``.
    """

    def __init__(
        self,
        *,
        name: str | None = None,
        instance_id: str | None = None,
        rules: Iterable[str] = protocol.SUPPORTED_RULES,
        discovery_port: int = protocol.DEFAULT_DISCOVERY_PORT,
        discovery_targets: Sequence[tuple[str, int]] | None = None,
        tcp_ports: Sequence[int] = protocol.TCP_PORT_RANGE,
        announce_interval: float = protocol.ANNOUNCE_INTERVAL,
        peer_timeout: float = protocol.PEER_TIMEOUT,
        auto_accept_timeout: float = protocol.INCOMING_AUTO_ACCEPT,
        enable_discovery: bool = True,
        version: str = __version__,
    ) -> None:
        self.instance_id = instance_id or protocol.new_id()
        self.name = protocol.sanitize_name(name or f"PC-{socket.gethostname()}", "PC")
        self.rules = tuple(str(rule) for rule in rules)
        self.discovery_port = int(discovery_port)
        self.discovery_targets = (
            list(discovery_targets) if discovery_targets is not None else None
        )
        self.tcp_ports = tuple(int(port) for port in tcp_ports)
        self.announce_interval = float(announce_interval)
        self.peer_timeout = float(peer_timeout)
        self.auto_accept_timeout = float(auto_accept_timeout)
        self.enable_discovery = bool(enable_discovery)
        self.version = str(version)

        self.discovery: DiscoveryService | None = None
        self.server: TCPServer | None = None
        self.discovery_error: str | None = None
        self.server_error: str | None = None
        self.last_connect_error: str | None = None
        self.auto_accept_allowed = True
        self.has_game = False
        self.session: PeerConnection | None = None
        self.session_meta: dict[str, Any] | None = None
        self.is_connecting = False

        self._events: "queue.Queue[NetworkEvent]" = queue.Queue()
        self._raw_incoming: "queue.Queue[PendingIncoming]" = queue.Queue()
        self._lock = threading.RLock()
        self._candidates: dict[str, IncomingCandidate] = {}
        self._open_invites: dict[str, float] = {}
        self._session_id = 0
        self._outgoing_generation = 0
        self._outgoing_active = False
        self._started = False
        self._closed = False

    # ------------------------------------------------------------------ свойства
    @property
    def server_port(self) -> int | None:
        """Фактический TCP-порт (после старта сервера)."""

        return self.server.port if self.server is not None else None

    @property
    def discovery_running(self) -> bool:
        return self.discovery is not None and self.discovery.available

    @property
    def server_ready(self) -> bool:
        return self.server is not None and self.server.port is not None

    @property
    def has_pending_incoming(self) -> bool:
        with self._lock:
            return bool(self._candidates)

    def pending_ids(self) -> list[str]:
        with self._lock:
            return list(self._candidates)

    def candidate(self, token: str) -> IncomingCandidate | None:
        with self._lock:
            return self._candidates.get(token)

    def peers(self) -> list[PeerInfo]:
        """Список компьютеров, найденных через UDP."""

        if self.discovery is None:
            return []
        raw_peers = self.discovery.peers()
        taken: set[str] = {self.name}
        decorated: list[PeerInfo] = []
        for peer in raw_peers:
            shown = unique_display_name(peer.name, taken)
            taken.add(shown)
            decorated.append(peer if shown == peer.name else replace(peer, name=shown))
        return sorted(decorated, key=lambda peer: (peer.name.lower(), peer.ip))

    def poll_events(self) -> list[NetworkEvent]:
        """Забрать все накопленные события (вызывать в главном потоке)."""

        result: list[NetworkEvent] = []
        while True:
            try:
                result.append(self._events.get_nowait())
            except queue.Empty:
                break
        return result

    # ------------------------------------------------------------------ запуск и остановка
    def start(self) -> None:
        """Запустить discovery и TCP-сервер (ошибки не роняют приложение)."""

        with self._lock:
            if self._started:
                return
            self._started = True
            self._closed = False

        self.discovery_error = None
        self.server_error = None
        self.server = TCPServer(
            on_incoming=self._on_raw_incoming, ports=self.tcp_ports,
            version=self.version,
        )
        try:
            self.server.start()
        except OSError as exc:
            self.server_error = str(exc)
            logger.warning("TCP-сервер не запущен: %s", exc)
            self._events.put(NetworkEvent("server_error", {"message": self.server_error}))
        if self.enable_discovery:
            try:
                self.discovery = DiscoveryService(
                    name=self.name, instance_id=self.instance_id,
                    tcp_port=self.server.port or 0, rules=self.rules,
                    port=self.discovery_port, targets=self.discovery_targets,
                    announce_interval=self.announce_interval,
                    peer_timeout=self.peer_timeout, version=self.version,
                )
                self.discovery.start()
            except OSError as exc:
                self.discovery = None
                self.discovery_error = str(exc)
                logger.warning("UDP-обнаружение не запущено: %s", exc)
                self._events.put(NetworkEvent("discovery_error", {
                    "message": (
                        "Возможно, брандмауэр блокирует поиск. "
                        "Используйте ручное подключение по IP."
                    ),
                    "details": self.discovery_error,
                }))

    def stop(self) -> None:
        """Остановить сеть, закрыть сокеты и отклонить ожидающие подключения."""

        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._started = False
            self._outgoing_generation += 1
            self._outgoing_active = False
            self.is_connecting = False
            self._open_invites.clear()
            candidates = list(self._candidates.values())
            self._candidates.clear()
            conn = self.session
        for cand in candidates:
            self._reject_raw(cand.conn, "Игра закрывается")
        if conn is not None:
            conn.close("Игра закрыта", notify_peer=True)
        server, discovery = self.server, self.discovery
        if server is not None:
            server.stop()
        if discovery is not None:
            discovery.stop()
        self.server = None
        self.discovery = None

    # ------------------------------------------------------------------ обновление / таймеры
    def update(self, now: float | None = None) -> None:
        """Обработать входящие сокеты, приглашения и таймеры (главный поток)."""

        now = time.monotonic() if now is None else float(now)
        while True:
            try:
                pending = self._raw_incoming.get_nowait()
            except queue.Empty:
                break
            self._process_raw_incoming(pending, now)
        if self.discovery is not None:
            while True:
                try:
                    invite: InviteInfo = self.discovery.invites.get_nowait()
                except queue.Empty:
                    break
                self._events.put(NetworkEvent("invite", {
                    "instance_id": invite.instance_id, "name": invite.name,
                    "ip": invite.ip, "tcp_port": invite.tcp_port,
                    "discovery_port": invite.discovery_port,
                    "version": invite.version, "rules": invite.rules,
                    "token": invite.token,
                }))
        with self._lock:
            for token, expires in list(self._open_invites.items()):
                if now > expires:
                    self._open_invites.pop(token, None)
            candidates = list(self._candidates.values())
            auto_allowed = self.auto_accept_allowed
        for cand in candidates:
            if now < cand.expires_at:
                continue
            if auto_allowed:
                self._accept_candidate(cand.token, auto=True)
            else:
                self.reject_incoming(cand.token, "Соперник сейчас в партии", auto=True)

    # ------------------------------------------------------------------ входящие подключения
    def _on_raw_incoming(self, pending: PendingIncoming) -> None:
        """Вызывается из потока сервера — только кладём в очередь."""

        self._raw_incoming.put(pending)

    def _process_raw_incoming(self, pending: PendingIncoming, now: float) -> None:
        hello = pending.hello
        peer_rules = hello.get("rules", []) or []
        common_rules = [rule for rule in self.rules if rule in peer_rules]
        kind = str(hello.get("kind", "connect"))
        invite_token = str(hello.get("invite_token", ""))
        with self._lock:
            if self._closed:
                self._reject_raw(pending.conn, "Игра закрывается")
                return
            if self.session is not None or self._outgoing_active:
                self._reject_raw(pending.conn, "Уже есть активное подключение или партия")
                return
            if kind == "invite_response":
                expires = self._open_invites.get(invite_token)
                if expires is None or now > expires:
                    self._reject_raw(pending.conn, "Приглашение устарело или не найдено")
                    return
                if not common_rules:
                    self._reject_raw(pending.conn, "Нет общих вариантов правил")
                    return
                self._open_invites.pop(invite_token, None)
                # Сокет и приглашение уже согласованы вызывающей стороной.
                cand = IncomingCandidate(
                    token=pending.token, hello=hello, conn=pending.conn,
                    address=pending.address, received_at=now, expires_at=now,
                )
                self._accept_pending(
                    cand, common_rules=common_rules, invited=True, initiator=True
                )
                return
            if self._candidates:
                self._reject_raw(pending.conn, "Уже есть входящее подключение")
                return
            if not common_rules:
                self._reject_raw(pending.conn, "Нет общих вариантов правил")
                return
            cand = IncomingCandidate(
                token=pending.token, hello=hello, conn=pending.conn,
                address=pending.address, received_at=now,
                expires_at=now + self.auto_accept_timeout,
            )
            self._candidates[cand.token] = cand
        self._events.put(NetworkEvent("incoming_connection", {
            "candidate_id": cand.token,
            "name": cand.name,
            "address": cand.address,
            "rules": tuple(common_rules),
            "kind": kind,
            "timeout": self.auto_accept_timeout,
        }))

    def accept_incoming(self, candidate_id: str, *, auto: bool = False) -> bool:
        """Принять ожидающее входящее подключение."""

        return self._accept_candidate(candidate_id, auto=auto)

    def _accept_candidate(self, candidate_id: str, *, auto: bool = False) -> bool:
        with self._lock:
            cand = self._candidates.pop(candidate_id, None)
            if cand is None:
                return False
            if self._closed or self.session is not None:
                self._reject_raw(cand.conn, "Уже есть активная партия")
                return False
            peer_rules = cand.hello.get("rules", []) or []
            common_rules = [rule for rule in self.rules if rule in peer_rules]
            if not common_rules:
                self._reject_raw(cand.conn, "Нет общих вариантов правил")
                return False
            if auto:
                self._events.put(NetworkEvent("incoming_auto_accepted", {
                    "candidate_id": candidate_id, "name": cand.name,
                }))
            return self._accept_pending(cand, common_rules=common_rules, auto_accepted=auto)

    def reject_incoming(self, candidate_id: str, reason: str = "Игрок отклонил подключение", *, auto: bool = False) -> bool:
        """Отклонить входящее подключение и сообщить об этом сопернику."""

        with self._lock:
            cand = self._candidates.pop(candidate_id, None)
        if cand is None:
            return False
        self._reject_raw(cand.conn, reason)
        self._events.put(NetworkEvent("incoming_rejected", {
            "candidate_id": candidate_id, "name": cand.name, "reason": reason, "auto": auto,
        }))
        return True

    def _reject_raw(self, conn: socket.socket, reason: str) -> None:
        try:
            conn.sendall(protocol.encode_message(protocol.make_reject(reason)))
        except OSError:
            pass
        try:
            conn.close()
        except OSError:
            pass

    def _accept_pending(
        self,
        cand: IncomingCandidate,
        *,
        common_rules: list[str],
        auto_accepted: bool = False,
        invited: bool = False,
        initiator: bool = False,
    ) -> bool:
        try:
            cand.conn.sendall(protocol.encode_message(protocol.make_hello_ack(name=self.name)))
        except OSError as exc:
            logger.warning("Не удалось отправить hello_ack %s: %s", cand.name, exc)
            try:
                cand.conn.close()
            except OSError:
                pass
            return False
        return self._establish_session(
            cand.conn, peer_name=cand.name, address=cand.address,
            rules=tuple(common_rules), initiator=initiator,
            auto_accepted=auto_accepted, invited=invited,
        )

    # ------------------------------------------------------------------ исходящие подключения
    def connect_to(
        self,
        host: str,
        port: int,
        *,
        kind: str = "connect",
        invite_token: str | None = None,
        timeout: float = protocol.CONNECT_TIMEOUT,
    ) -> bool:
        """Асинхронно подключиться к другому компьютеру.

        Возвращает ``False``, если уже есть сессия/входящее/исходящее
        подключение. Результат придёт событиями ``session_started`` или
        ``connect_failed``.
        """

        host = str(host).strip()
        if not host:
            self._events.put(NetworkEvent("connect_failed", {
                "message": "Введите IP-адрес или имя компьютера.",
            }))
            return False
        with self._lock:
            if self._closed:
                return False
            if self.session is not None or self._outgoing_active or self._candidates:
                self._events.put(NetworkEvent("connect_failed", {
                    "message": "Уже есть активное подключение, входящий запрос или партия.",
                }))
                return False
            self._outgoing_generation += 1
            generation = self._outgoing_generation
            self._outgoing_active = True
            self.is_connecting = True
        thread = threading.Thread(
            target=self._connect_worker,
            args=(generation, host, int(port), kind, invite_token, timeout),
            name="shashki-tcp-client", daemon=True,
        )
        thread.start()
        return True

    def cancel_connect(self) -> None:
        """Отменить ожидание исходящего подключения."""

        with self._lock:
            self._outgoing_generation += 1
            self._outgoing_active = False
            self.is_connecting = False

    def _connect_worker(
        self, generation: int, host: str, port: int, kind: str,
        invite_token: str | None, timeout: float,
    ) -> None:
        error: str | None = None
        sock: socket.socket | None = None
        ack: dict | None = None
        try:
            sock, ack = perform_handshake(
                host, port, name=self.name, kind=kind,
                invite_token=invite_token, rules=self.rules,
                timeout=timeout, version=self.version,
            )
        except ConnectionRejected as exc:
            error = f"Соперник отклонил подключение: {exc.reason}"
        except ConnectionRefusedError:
            error = (
                "Не удалось подключиться: соединение отклонено. "
                "Проверьте IP и что игра запущена на другом компьютере."
            )
        except (TimeoutError, socket.timeout):
            error = "Истекло время ожидания подключения."
        except ConnectionError as exc:
            error = f"Соединение прервано: {exc}"
        except protocol.ProtocolError as exc:
            error = f"Нарушение протокола: {exc}"
        except OSError as exc:
            error = f"Ошибка сети: {exc}"
        with self._lock:
            if generation != self._outgoing_generation or self._closed:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                return
            if error is not None or sock is None or ack is None:
                self._outgoing_active = False
                self.is_connecting = False
                self.last_connect_error = error or "Не удалось подключиться."
                message = error or "Не удалось подключиться."
            else:
                self.last_connect_error = None
                message = ""
        if error is not None or sock is None or ack is None:
            self._events.put(NetworkEvent("connect_failed", {"message": message}))
            return
        if self._candidates:
            # Пока мы подключались, пришло входящее — оно отклоняется.
            with self._lock:
                pending = list(self._candidates.values())
                self._candidates.clear()
            for cand in pending:
                self._reject_raw(cand.conn, "Соперник уже подключается к вам")
        ok = self._establish_session(
            sock, peer_name=str(ack.get("name", "PC")), address=host,
            rules=self.rules, initiator=(kind != "invite_response"),
        )
        with self._lock:
            self._outgoing_active = False
            self.is_connecting = False
        if not ok:
            self._events.put(NetworkEvent("connect_failed", {
                "message": "Не удалось установить сессию: уже есть активное подключение.",
            }))

    # ------------------------------------------------------------------ сессия
    def _establish_session(
        self,
        sock: socket.socket,
        *,
        peer_name: str,
        address: str,
        rules: Sequence[str],
        initiator: bool,
        auto_accepted: bool = False,
        invited: bool = False,
    ) -> bool:
        with self._lock:
            if self._closed or self.session is not None:
                try:
                    sock.close()
                except OSError:
                    pass
                return False
            self._session_id += 1
            sid = self._session_id
            # Другие ожидающие подключения больше не нужны.
            others = list(self._candidates.values())
            self._candidates.clear()
            clean_peer_name = protocol.sanitize_name(peer_name, "PC")
            display_peer_name = unique_display_name(clean_peer_name, {self.name})
            self.session_meta = {
                "peer_name": display_peer_name,
                "address": address, "rules": tuple(rules),
                "initiator": bool(initiator), "invited": bool(invited),
            }
        for cand in others:
            self._reject_raw(cand.conn, "Соперник уже подключился")

        def on_message(message: dict, session_id: int = sid) -> None:
            with self._lock:
                if session_id != self._session_id or self._closed:
                    return
            self._events.put(NetworkEvent("peer_message", {
                "message": message, "session_id": session_id,
            }))

        def on_closed(reason: str, session_id: int = sid) -> None:
            self._session_closed(session_id, reason)

        try:
            conn = PeerConnection(
                sock, on_message=on_message, on_closed=on_closed,
                name=str(self.session_meta["peer_name"]),
            )
        except OSError as exc:
            logger.warning("Не удалось запустить соединение: %s", exc)
            try:
                sock.close()
            except OSError:
                pass
            with self._lock:
                if self._session_id == sid:
                    self._session_id += 1
                    self.session = None
                    self.session_meta = None
            return False
        with self._lock:
            if self._closed or sid != self._session_id or self.session is not None:
                conn.close("Соединение отменено")
                return False
            self.session = conn
            meta = dict(self.session_meta or {})
        self._events.put(NetworkEvent("session_started", {
            "session_id": sid,
            "peer_name": meta.get("peer_name", peer_name),
            "address": address,
            "rules": tuple(rules),
            "initiator": bool(initiator),
            "auto_accepted": bool(auto_accepted),
            "invited": bool(invited),
        }))
        logger.info(
            "Сетевая сессия #%d с %s (%s), инициатор=%s, правила=%s",
            sid, meta.get("peer_name"), address, initiator, tuple(rules),
        )
        return True

    def _session_closed(self, session_id: int, reason: str) -> None:
        with self._lock:
            if session_id != self._session_id:
                return
            self._session_id += 1
            self.session = None
            self.session_meta = None
            self._outgoing_active = False
            self.is_connecting = False
        self._events.put(NetworkEvent("session_closed", {
            "reason": reason, "session_id": session_id,
        }))

    def send_message(self, message: dict) -> None:
        """Отправить сообщение активному сопернику (потокобезопасно)."""

        with self._lock:
            conn = self.session
        if conn is None:
            raise ConnectionError("Нет активного сетевого соединения")
        conn.send(message)

    def close_session(self, reason: str = "Партия завершена", *, notify_peer: bool = True) -> None:
        """Закрыть текущую сетевую сессию."""

        with self._lock:
            conn = self.session
        if conn is not None:
            conn.close(reason, notify_peer=notify_peer)

    # ------------------------------------------------------------------ приглашения и статус
    def send_invite(self, peer: PeerInfo) -> bool:
        """Отправить приглашение выбранному компьютеру; вернуть успех отправки."""

        if self.discovery is None:
            return False
        with self._lock:
            if self.session is not None or self._candidates or self._outgoing_active:
                return False
            token = protocol.new_id()
            self._open_invites[token] = time.monotonic() + protocol.INVITE_TIMEOUT
        if not self.discovery.send_invite(peer, token):
            with self._lock:
                self._open_invites.pop(token, None)
            return False
        logger.info("Отправлено приглашение %s (%s), token=%s", peer.name, peer.ip, token)
        return True

    def refresh_discovery(self) -> None:
        """Принудительно разослать UDP-анонс."""

        if self.discovery is not None:
            self.discovery.refresh()

    def set_has_game(self, has_game: bool) -> None:
        """Обновить статус «в партии» для обнаружения."""

        self.has_game = bool(has_game)
        if self.discovery is not None:
            self.discovery.set_has_game(self.has_game)

    def describe_local(self) -> dict[str, Any]:
        """Краткая информация о локальном узле (для UI)."""

        return {
            "name": self.name,
            "tcp_port": self.server.port,
            "discovery_port": self.discovery.port if self.discovery is not None else None,
            "discovery": self.discovery_running,
            "server": self.server_ready,
            "version": self.version,
        }


__all__ = ["IncomingCandidate", "NetworkEvent", "NetworkNode"]
