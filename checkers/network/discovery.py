"""UDP-обнаружение других экземпляров игры в локальной сети."""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Sequence

from .. import __version__
from . import protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PeerInfo:
    """Найденный в локальной сети партнёр."""

    instance_id: str
    name: str
    ip: str
    tcp_port: int
    discovery_port: int
    version: str
    rules: tuple[str, ...]
    has_game: bool
    last_seen: float
    source: str = "udp"

    @property
    def compatible(self) -> bool:
        """Совместима ли версия собеседника."""

        return protocol.version_compatible(self.version)

    @property
    def status_text(self) -> str:
        """Статус для списка компьютеров."""

        return "в партии" if self.has_game else "свободен"


@dataclass(frozen=True, slots=True)
class InviteInfo:
    """Входящее UDP-приглашение в партию."""

    instance_id: str
    name: str
    ip: str
    tcp_port: int
    discovery_port: int
    version: str
    rules: tuple[str, ...]
    token: str

    @property
    def compatible(self) -> bool:
        return protocol.version_compatible(self.version)


class DiscoveryService:
    """Рассылает UDP-анонсы и собирает список компьютеров.

    Порт по умолчанию — 54321. Для тестов и нестандартных сетей можно задать
    свои порты и список целей (например, ``[("127.0.0.1", 55001)]``).
    """

    def __init__(
        self,
        *,
        name: str,
        instance_id: str,
        tcp_port: int,
        rules: Iterable[str] = protocol.SUPPORTED_RULES,
        port: int = protocol.DEFAULT_DISCOVERY_PORT,
        targets: Sequence[tuple[str, int]] | None = None,
        announce_interval: float = protocol.ANNOUNCE_INTERVAL,
        peer_timeout: float = protocol.PEER_TIMEOUT,
        version: str = __version__,
    ) -> None:
        self.name = protocol.sanitize_name(name)
        self.instance_id = str(instance_id)
        self.tcp_port = int(tcp_port)
        self.rules = tuple(str(rule) for rule in rules)
        self.port = int(port)
        self._explicit_targets = list(targets) if targets is not None else None
        self.targets: list[tuple[str, int]] = list(targets) if targets is not None else []
        self.announce_interval = float(announce_interval)
        self.peer_timeout = float(peer_timeout)
        self.version = str(version)
        self.last_error: str | None = None
        self.invites: "queue.Queue[InviteInfo]" = queue.Queue()
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._send_lock = threading.Lock()
        self._peers: dict[str, PeerInfo] = {}
        self._has_game = False
        self._last_reply: dict[str, float] = {}
        self._available = False

    # ------------------------------------------------------------------ свойства
    @property
    def available(self) -> bool:
        """Удалось ли открыть UDP-сокет."""

        with self._lock:
            return self._available

    def set_has_game(self, has_game: bool) -> None:
        """Обновить признак «в партии» для следующих анонсов."""

        with self._lock:
            self._has_game = bool(has_game)

    # ------------------------------------------------------------------ запуск и остановка
    def start(self) -> None:
        """Открыть UDP-сокет и запустить фоновый поток обнаружения."""

        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self.last_error = None
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_BROADCAST"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", self.port))
            actual_port = int(sock.getsockname()[1])
            sock.settimeout(0.25)
        except OSError:
            sock.close()
            raise
        with self._lock:
            self._socket = sock
            self.port = actual_port
            if self._explicit_targets is None:
                self.targets = [("255.255.255.255", self.port)]
            else:
                self.targets = list(self._explicit_targets)
            self._available = True
            self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="shashki-discovery", daemon=True
        )
        self._thread.start()
        logger.info(
            "UDP-обнаружение запущено: порт %d, tcp-порт %d, имя %s",
            self.port, self.tcp_port, self.name,
        )
        # Первый анонс не ждём 2–3 секунды.
        self.refresh()

    def stop(self) -> None:
        """Остановить поток, при возможности сообщить об уходе и закрыть сокет."""

        self._stop.set()
        with self._lock:
            sock = self._socket
            targets = list(self.targets)
        if sock is not None and targets:
            try:
                self._send_to(sock, targets, protocol.make_bye(instance_id=self.instance_id, name=self.name))
            except OSError:
                pass
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        with self._lock:
            self._socket = None
            self._thread = None
            self._available = False
            self._peers.clear()

    # ------------------------------------------------------------------ отправка
    def _payload(self) -> dict:
        with self._lock:
            return protocol.make_announce(
                instance_id=self.instance_id,
                name=self.name,
                tcp_port=self.tcp_port,
                discovery_port=self.port,
                rules=self.rules,
                has_game=self._has_game,
                version=self.version,
            )

    @staticmethod
    def _send_to(
        sock: socket.socket, targets: Sequence[tuple[str, int]], message: dict
    ) -> None:
        data = protocol.encode_message(message)
        for host, port in targets:
            try:
                sock.sendto(data, (str(host), int(port)))
            except OSError:
                # Один недоступный интерфейс не должен ломать остальные.
                continue

    def refresh(self) -> None:
        """Разослать анонс немедленно (кнопка «Обновить»/старт)."""

        with self._lock:
            sock = self._socket
            targets = list(self.targets)
        if sock is None:
            return
        with self._send_lock:
            try:
                self._send_to(sock, targets, self._payload())
            except OSError as exc:
                self.last_error = str(exc)
                logger.warning("Не удалось разослать UDP-анонс: %s", exc)

    def send_invite(self, peer: PeerInfo, token: str) -> bool:
        """Отправить UDP-приглашение выбранному компьютеру."""

        with self._lock:
            sock = self._socket
        if sock is None:
            return False
        message = protocol.make_invite(
            instance_id=self.instance_id,
            name=self.name,
            tcp_port=self.tcp_port,
            discovery_port=self.port,
            rules=self.rules,
            version=self.version,
            token=token,
        )
        with self._send_lock:
            try:
                sock.sendto(protocol.encode_message(message), (peer.ip, peer.discovery_port))
                return True
            except OSError as exc:
                self.last_error = str(exc)
                logger.warning("Не удалось отправить приглашение %s: %s", peer.name, exc)
                return False

    # ------------------------------------------------------------------ список компьютеров
    def peers(self) -> list[PeerInfo]:
        """Актуальный список компьютеров (без устаревших за 10 секунд)."""

        now = time.monotonic()
        with self._lock:
            for peer_id, peer in list(self._peers.items()):
                if now - peer.last_seen > self.peer_timeout:
                    del self._peers[peer_id]
            values = list(self._peers.values())
        return sorted(values, key=lambda peer: (peer.name.lower(), peer.ip))

    # ------------------------------------------------------------------ фоновый цикл
    def _loop(self) -> None:
        next_announce = time.monotonic()
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_announce:
                self.refresh()
                next_announce = now + self.announce_interval
            with self._lock:
                sock = self._socket
            if sock is None:
                break
            try:
                data, address = sock.recvfrom(protocol.MAX_PACKET + 1)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                time.sleep(0.05)
                continue
            try:
                if len(data) > protocol.MAX_PACKET:
                    continue
                message = protocol.decode_message(data)
                self._handle_message(message, address)
            except protocol.ProtocolError:
                continue
            except Exception:  # noqa: BLE001 - фоновый поток не должен падать от пакета
                logger.exception("Ошибка обработки UDP-пакета")
            self._cleanup_peers()

    def _cleanup_peers(self) -> None:
        now = time.monotonic()
        with self._lock:
            for peer_id, peer in list(self._peers.items()):
                if now - peer.last_seen > self.peer_timeout:
                    del self._peers[peer_id]

    def _valid_port(self, value: object) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            port = int(value)
        except (TypeError, ValueError):
            return None
        return port if 1 <= port <= 65535 else None

    def _handle_message(self, message: dict, address: tuple[str, int]) -> None:
        mtype = message.get("type")
        ip = str(address[0])
        if mtype == "checkers_bye":
            peer_id = str(message.get("id", ""))
            with self._lock:
                self._peers.pop(peer_id, None)
            return
        if mtype == "checkers_invite":
            peer_id = str(message.get("id", ""))
            if not peer_id or peer_id == self.instance_id:
                return
            tcp_port = self._valid_port(message.get("port"))
            discovery_port = self._valid_port(message.get("discovery_port")) or self.port
            if tcp_port is None or not protocol.version_compatible(message.get("version")):
                return
            raw_rules = message.get("rules", [])
            rules = tuple(str(rule) for rule in raw_rules) if isinstance(raw_rules, list) else ()
            invite = InviteInfo(
                instance_id=peer_id,
                name=protocol.sanitize_name(message.get("name"), "PC"),
                ip=ip, tcp_port=tcp_port, discovery_port=discovery_port,
                version=str(message.get("version", "")),
                rules=rules,
                token=str(message.get("token", protocol.new_id())),
            )
            self.invites.put(invite)
            return
        if mtype != "checkers_announce":
            return
        peer_id = str(message.get("id", "")).strip()
        if not peer_id or peer_id == self.instance_id:
            return
        tcp_port = self._valid_port(message.get("port"))
        if tcp_port is None:
            return
        discovery_port = self._valid_port(message.get("discovery_port")) or self.port
        raw_rules = message.get("rules", [])
        rules = tuple(str(rule) for rule in raw_rules) if isinstance(raw_rules, list) else ()
        now = time.monotonic()
        peer = PeerInfo(
            instance_id=peer_id,
            name=protocol.sanitize_name(message.get("name"), "PC"),
            ip=ip,
            tcp_port=tcp_port,
            discovery_port=discovery_port,
            version=str(message.get("version", "")),
            rules=rules,
            has_game=bool(message.get("has_game", False)),
            last_seen=now,
        )
        with self._lock:
            previous = self._peers.get(peer_id)
            self._peers[peer_id] = peer
            last_reply = self._last_reply.get(peer_id, 0.0)
            should_reply = previous is None or now - last_reply > max(0.8, self.announce_interval * 0.5)
            if should_reply:
                self._last_reply[peer_id] = now
        # Отвечаем unicast-анонсом: это ускоряет обнаружение и помогает, когда
        # широковещательные пакеты доходят только в одну сторону.
        if should_reply:
            sock = self._socket
            if sock is not None:
                with self._send_lock:
                    try:
                        self._send_to(sock, [(ip, discovery_port)], self._payload())
                    except OSError:
                        pass

    def events_pending(self) -> bool:
        """Есть ли входящие приглашения (для индикатора/опроса)."""

        return not self.invites.empty()


__all__ = ["DiscoveryService", "InviteInfo", "PeerInfo"]
