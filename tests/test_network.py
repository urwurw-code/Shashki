"""Тесты сетевого слоя: протокол, чат, discovery, handshake и сессии на loopback."""

from __future__ import annotations

import socket
import time

import pytest

from checkers.engine import VARIANT_LIST, Move, parse_square
from checkers.network import (
    ChatError,
    ChatRoom,
    NetworkNode,
    PeerInfo,
    ProtocolError,
    moderate_text,
)
from checkers.network import protocol


# ---------------------------------------------------------------------- helpers
def _free_udp_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _free_tcp_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


class NetPair:
    """Два NetworkNode на loopback с уникальными портами."""

    def __init__(
        self, *, auto_accept: float = 10.0, b_auto_accept_allowed: bool = True,
        announce_interval: float = 0.08,
    ) -> None:
        self.udp_a, self.udp_b = _free_udp_port(), _free_udp_port()
        self.tcp_a, self.tcp_b = _free_tcp_port(), _free_tcp_port()
        self.a = NetworkNode(
            name="PC-Alice", discovery_port=self.udp_a,
            discovery_targets=[("127.0.0.1", self.udp_b)],
            tcp_ports=(self.tcp_a,), announce_interval=announce_interval,
            peer_timeout=2.0, auto_accept_timeout=auto_accept,
        )
        self.b = NetworkNode(
            name="PC-Bob", discovery_port=self.udp_b,
            discovery_targets=[("127.0.0.1", self.udp_a)],
            tcp_ports=(self.tcp_b,), announce_interval=announce_interval,
            peer_timeout=2.0, auto_accept_timeout=auto_accept,
        )
        self.b.auto_accept_allowed = b_auto_accept_allowed
        self.events: dict[str, list] = {"a": [], "b": []}
        self.a.start()
        self.b.start()

    def pump(self) -> None:
        self.a.update()
        self.b.update()
        self.events["a"].extend(self.a.poll_events())
        self.events["b"].extend(self.b.poll_events())

    def wait(self, predicate, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump()
            if predicate():
                return
            time.sleep(0.01)
        self.pump()
        raise AssertionError("Сетевое условие не выполнилось за отведённое время")

    def of_type(self, side: str, event_type: str) -> list:
        return [event for event in self.events[side] if event.type == event_type]

    def wait_sessions(self) -> tuple[dict, dict]:
        self.wait(
            lambda: bool(self.of_type("a", "session_started"))
            and bool(self.of_type("b", "session_started"))
        )
        return (
            self.of_type("a", "session_started")[-1].data,
            self.of_type("b", "session_started")[-1].data,
        )

    def connect(self) -> tuple[dict, dict]:
        self.wait(lambda: bool(self.a.peers()) and bool(self.b.peers()))
        assert self.a.connect_to("127.0.0.1", self.b.server_port)
        self.wait(lambda: bool(self.of_type("b", "incoming_connection")))
        if not self.of_type("b", "session_started"):
            candidate = self.of_type("b", "incoming_connection")[-1].data
            assert self.b.accept_incoming(candidate["candidate_id"])
        return self.wait_sessions()

    def close(self) -> None:
        try:
            self.a.stop()
        finally:
            self.b.stop()


@pytest.fixture
def pair_factory():
    pairs: list[NetPair] = []

    def make(**kwargs) -> NetPair:
        pair = NetPair(**kwargs)
        pairs.append(pair)
        return pair

    yield make
    for pair in pairs:
        pair.close()


# ---------------------------------------------------------------------- protocol
def test_protocol_framing_and_limits():
    data = protocol.encode_message({"type": "chat", "text": "Привет"}) + protocol.encode_message(
        {"type": "pong"}
    )
    reader = protocol.MessageReader()
    first = reader.feed(data[:9])
    assert first == []
    messages = first + reader.feed(data[9:])
    assert [message["type"] for message in messages] == ["chat", "pong"]
    assert messages[0]["text"] == "Привет"
    assert protocol.decode_message(b"  \n") == {}
    with pytest.raises(ProtocolError):
        protocol.encode_message({"no_type": 1})
    with pytest.raises(ProtocolError):
        protocol.encode_message({"type": "chat", "text": "x" * (protocol.MAX_PACKET + 1)})
    with pytest.raises(ProtocolError):
        protocol.decode_message(b"not-json")
    with pytest.raises(ProtocolError):
        protocol.decode_message(b'{"type": 5}')
    with pytest.raises(ProtocolError):
        protocol.MessageReader().feed(b"x" * (protocol.MAX_PACKET + 10))
    not_utf8 = b'{"type":"chat","text":"\xff"}\n'
    with pytest.raises(ProtocolError):
        protocol.MessageReader().feed(not_utf8)


def test_protocol_constructors_and_validation_helpers():
    announce = protocol.make_announce(
        instance_id="abc", name="  PC-\x00Alice  ", tcp_port=54322, has_game=True,
    )
    assert announce["type"] == "checkers_announce"
    assert announce["name"] == "PC-Alice"
    assert announce["port"] == 54322
    assert announce["has_game"] is True
    assert set(protocol.SUPPORTED_RULES) == {variant.key for variant in VARIANT_LIST}
    assert protocol.version_compatible("4.0.0")
    assert protocol.version_compatible("4.9.1")
    assert not protocol.version_compatible("1.0.0")
    assert not protocol.version_compatible("garbage")
    assert protocol.sanitize_name("   ") == "PC"
    assert len(protocol.sanitize_name("x" * 100)) == 32
    assert protocol.clean_chat_text("  a\n\nb\x00c  " ) == "a b c"
    assert len(protocol.clean_chat_text("я" * 600)) == 500


def test_move_and_other_message_shapes():
    move = Move(
        parse_square("c1"),
        (parse_square("e3"), parse_square("g5")),
        (parse_square("d2"), parse_square("f4")),
        promoted=False,
    )
    message = protocol.make_move_message(move, move_id="m1", ply=7)
    assert message["type"] == "move"
    assert message["from"] == "c1" and message["to"] == "g5"
    assert message["captures"] == ["d2", "f4"]
    assert message["path"] == ["e3", "g5"]
    assert message["move_id"] == "m1" and message["ply"] == 7
    assert protocol.make_move_ack("m1") == {"type": "move_ack", "move_id": "m1"}
    assert protocol.make_move_reject("m1", "нет") ["type"] == "move_reject"
    chat = protocol.make_chat_message(sender=" PC-Bob ", text="Привет", ts=123)
    assert chat == {"type": "chat", "from": "PC-Bob", "text": "Привет", "ts": 123}
    request = protocol.make_start_request(variant="russian_strict", initiator_color="black")
    assert request["type"] == "start_request" and request["initiator_color"] == "black"
    assert protocol.make_start_response(accepted=True)["accepted"] is True
    assert protocol.make_sync(ply=5, position_hash="abc")["ply"] == 5
    assert protocol.make_hello(name="PC", kind="invite_response", invite_token="tok")["invite_token"] == "tok"
    assert protocol.make_hello_ack(name="PC")["type"] == "hello_ack"
    assert protocol.make_reject("нет")["type"] == "reject"
    assert protocol.make_leave("пока")["type"] == "leave"
    assert protocol.make_ping()["type"] == "ping" and protocol.make_pong()["type"] == "pong"
    assert protocol.make_resign()["type"] == "resign"


# ---------------------------------------------------------------------- chat
def test_chat_send_receive_unread_and_moderation():
    now = [100.0]
    room = ChatRoom("PC-Alice", clock=lambda: now[0], profanity_filter=True)
    assert room.enabled
    message = room.send_local("  Привет,  Боб!  ")
    assert message.local is True
    assert message.text == "Привет, Боб!"
    assert message.sender == "PC-Alice"
    assert room.unread == 0
    incoming = room.receive("PC-Bob", "Хороший ход!", ts=123456)
    assert incoming.local is False and incoming.ts == 123456
    assert room.unread == 1
    room.mark_read()
    assert room.unread == 0
    muted = room.receive("PC-Bob", "Ты fUck и хуйня", ts=123)
    assert "fUck" not in muted.text
    assert "хуй" not in muted.text.lower()
    assert "***" in muted.text
    assert moderate_text("нормально") == "нормально"
    assert moderate_text("fuck", enabled=False) == "fuck"
    assert room.history()[0]["from"] == "PC-Alice"
    assert len(room.history()) == 3


def test_chat_rate_limit_length_empty_and_closed():
    now = [10.0]
    room = ChatRoom("PC-Alice", clock=lambda: now[0], min_interval=1.0, max_len=20)
    room.send_local("Первое")
    with pytest.raises(ChatError, match="Слишком часто"):
        room.send_local("Второе")
    now[0] += 1.01
    room.send_local("Второе")
    now[0] += 2.0
    with pytest.raises(ChatError, match="длиннее"):
        room.send_local("x" * 21)
    with pytest.raises(ChatError, match="Пустое"):
        room.send_local("   \n ")
    room.set_enabled(False)
    with pytest.raises(ChatError, match="закрыт"):
        room.send_local("Ещё")
    with pytest.raises(ChatError):
        room.receive("PC-Bob", "Ещё")
    # Входящее не подчиняется лимиту частоты отправителя.
    room.set_enabled(True)
    room.receive("PC-Bob", "a" * 100)
    assert len(room.messages[-1].text) == 20
    room.clear()
    assert room.messages == [] and room.unread == 0


def test_chat_message_callback_and_view_active():
    received = []
    now = [1.0]
    room = ChatRoom("PC-Alice", clock=lambda: now[0], on_message=received.append)
    room.send_local("Раз")
    now[0] += 2
    room.receive("PC-Bob", "Два")
    assert [m.text for m in received] == ["Раз", "Два"]
    assert room.unread == 1
    room.set_view_active(True)
    assert room.unread == 0


# ---------------------------------------------------------------------- discovery
def test_discovery_pair_invites_and_expiry():
    ua, ub = _free_udp_port(), _free_udp_port()
    from checkers.network import DiscoveryService

    a = DiscoveryService(
        name="PC-Alice", instance_id="alice", tcp_port=55001, port=ua,
        targets=[("127.0.0.1", ub)], announce_interval=0.05, peer_timeout=0.35,
    )
    b = DiscoveryService(
        name="PC-Bob", instance_id="bob", tcp_port=55002, port=ub,
        targets=[("127.0.0.1", ua)], announce_interval=0.05, peer_timeout=0.35,
    )
    a.start()
    b.start()
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not (a.peers() and b.peers()):
            time.sleep(0.01)
        peers_a = a.peers()
        peers_b = b.peers()
        assert [peer.name for peer in peers_a] == ["PC-Bob"]
        assert [peer.name for peer in peers_b] == ["PC-Alice"]
        peer = peers_a[0]
        assert isinstance(peer, PeerInfo)
        assert peer.ip == "127.0.0.1"
        assert peer.tcp_port == 55002
        assert peer.discovery_port == ub
        assert peer.status_text == "свободен"
        assert peer.compatible and peer.source == "udp"

        a.set_has_game(True)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and not (b.peers() and b.peers()[0].has_game):
            time.sleep(0.01)
        peer_b = b.peers()[0]
        assert peer_b.has_game is True and peer_b.status_text == "в партии"

        assert a.send_invite(peer, "token-1")
        invite = b.invites.get(timeout=2.0)
        assert invite.name == "PC-Alice" and invite.token == "token-1"
        assert invite.ip == "127.0.0.1" and invite.tcp_port == 55001
        assert invite.discovery_port == ua and invite.compatible

        # Останавливаем один узел: его анонсы прекращаются, запись исчезает.
        b.stop()
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and a.peers():
            time.sleep(0.02)
        assert a.peers() == []
    finally:
        a.stop()
        b.stop()


# ---------------------------------------------------------------------- node / handshake
def test_loopback_discovery_handshake_and_messages(pair_factory):
    pair = pair_factory()
    started_a, started_b = pair.connect()
    assert started_a["peer_name"] == "PC-Bob" and started_a["initiator"] is True
    assert started_b["peer_name"] == "PC-Alice" and started_b["initiator"] is False
    assert started_a["rules"] == started_b["rules"] == protocol.SUPPORTED_RULES
    assert pair.a.session is not None and pair.b.session is not None
    assert pair.a.session_meta["peer_name"] == "PC-Bob"
    assert pair.b.session_meta["address"] == "127.0.0.1"

    # Список компьютеров содержит имена, IP и статус.
    peer_b = pair.a.peers()[0]
    assert peer_b.name == "PC-Bob"
    assert peer_b.tcp_port == pair.b.server_port
    pair.a.set_has_game(True)
    pair.wait(lambda: any(p.has_game for p in pair.b.peers()))

    pair.a.send_message({"type": "chat", "from": "PC-Alice", "text": "Привет!", "ts": 1})
    pair.wait(lambda: bool(pair.of_type("b", "peer_message")))
    incoming = pair.of_type("b", "peer_message")[0].data["message"]
    assert incoming["type"] == "chat" and incoming["text"] == "Привет!"
    pair.b.send_message({"type": "pong", "ts": 1})
    pair.wait(lambda: bool(pair.of_type("a", "peer_message")))
    assert pair.of_type("a", "peer_message")[0].data["message"]["type"] == "pong"

    pair.b.close_session("Конец партии")
    pair.wait(
        lambda: bool(pair.of_type("a", "session_closed"))
        and bool(pair.of_type("b", "session_closed"))
    )
    assert pair.a.session is None and pair.b.session is None
    assert pair.of_type("b", "session_closed")[-1].data["reason"] == "Конец партии"
    assert any(
        e.data.get("message", {}).get("type") == "leave"
        for e in pair.of_type("a", "peer_message")
    )
    with pytest.raises(ConnectionError):
        pair.a.send_message({"type": "pong"})


def test_manual_reject_then_accept_again(pair_factory):
    pair = pair_factory()
    pair.wait(lambda: bool(pair.a.peers()) and bool(pair.b.peers()))
    assert pair.a.connect_to("127.0.0.1", pair.b.server_port)
    pair.wait(lambda: bool(pair.of_type("b", "incoming_connection")))
    candidate = pair.of_type("b", "incoming_connection")[0].data
    assert candidate["name"] == "PC-Alice" and candidate["address"] == "127.0.0.1"
    assert candidate["rules"] == protocol.SUPPORTED_RULES
    assert pair.b.reject_incoming(candidate["candidate_id"], "Не сейчас")
    pair.wait(lambda: bool(pair.of_type("a", "connect_failed")))
    message = pair.of_type("a", "connect_failed")[0].data["message"]
    assert "отклонил" in message and "Не сейчас" in message
    assert pair.a.session is None and pair.b.session is None
    # После отказа можно снова подключиться и принять.
    assert pair.a.connect_to("127.0.0.1", pair.b.server_port)
    pair.wait(lambda: len(pair.of_type("b", "incoming_connection")) == 2)
    cand2 = pair.of_type("b", "incoming_connection")[-1].data
    assert pair.b.accept_incoming(cand2["candidate_id"])
    started_a, started_b = pair.wait_sessions()
    assert started_a["initiator"] is True and started_b["initiator"] is False


def test_incoming_auto_accept_and_busy_reject(pair_factory):
    pair = pair_factory(auto_accept=0.15)
    pair.wait(lambda: bool(pair.a.peers()) and bool(pair.b.peers()))
    assert pair.a.connect_to("127.0.0.1", pair.b.server_port)
    pair.wait(lambda: bool(pair.of_type("b", "incoming_connection")))
    # Не отвечаем: через 0.15 с сервер должен принять сам.
    started_a, started_b = pair.wait_sessions()
    auto_events = pair.of_type("b", "incoming_auto_accepted")
    assert auto_events and auto_events[0].data["name"] == "PC-Alice"
    assert started_b["auto_accepted"] is True
    assert started_a["auto_accepted"] is False
    assert pair.a.session is not None and pair.b.session is not None

    # Узел с активной сессией не начинает второе подключение.
    assert pair.a.connect_to("127.0.0.1", pair.b.server_port) is False
    pair.wait(lambda: bool(pair.of_type("a", "connect_failed")))
    assert "активное" in pair.of_type("a", "connect_failed")[-1].data["message"].lower()


def test_busy_auto_accept_disabled_rejects(pair_factory):
    pair = pair_factory(auto_accept=0.12, b_auto_accept_allowed=False)
    pair.wait(lambda: bool(pair.a.peers()) and bool(pair.b.peers()))
    assert pair.a.connect_to("127.0.0.1", pair.b.server_port)
    pair.wait(lambda: bool(pair.of_type("b", "incoming_connection")))
    pair.wait(lambda: bool(pair.of_type("b", "incoming_rejected")))
    rejected = pair.of_type("b", "incoming_rejected")[0].data
    assert rejected["auto"] is True and "партии" in rejected["reason"]
    pair.wait(lambda: bool(pair.of_type("a", "connect_failed")))
    assert pair.a.session is None and pair.b.session is None
    assert pair.of_type("b", "session_started") == []


def test_invitation_flow_connects_both_sides(pair_factory):
    pair = pair_factory()
    pair.wait(lambda: bool(pair.a.peers()) and bool(pair.b.peers()))
    peer = pair.a.peers()[0]
    assert pair.a.send_invite(peer) is True
    pair.wait(lambda: bool(pair.of_type("b", "invite")))
    invite = pair.of_type("b", "invite")[0].data
    assert invite["name"] == "PC-Alice" and invite["ip"] == "127.0.0.1"
    assert invite["tcp_port"] == pair.a.server_port
    assert invite["rules"] == protocol.SUPPORTED_RULES and invite["token"]
    # Приглашённый принимает: он становится TCP-клиентом и инициатором партии.
    assert pair.b.connect_to(
        invite["ip"], invite["tcp_port"], kind="invite_response", invite_token=invite["token"]
    )
    started_a, started_b = pair.wait_sessions()
    # Приглашение инициировала сторона A: она и выбирает правила/цвет.
    assert started_a["initiator"] is True
    assert started_b["initiator"] is False
    assert started_a["invited"] is True
    # Приглашающая сторона не показывает лишний диалог входящего подключения.
    assert pair.of_type("a", "incoming_connection") == []


def test_connect_errors_for_invalid_host_and_double_connect(pair_factory):
    pair = pair_factory()
    pair.wait(lambda: bool(pair.a.peers()) and bool(pair.b.peers()))
    assert pair.a.connect_to("", pair.b.server_port) is False
    pair.wait(lambda: bool(pair.of_type("a", "connect_failed")))
    assert "IP" in pair.of_type("a", "connect_failed")[-1].data["message"]
    # Занятый порт/недоступный адрес не должен ронять приложение.
    bad_port = _free_tcp_port()  # после освобождения никто не слушает
    assert pair.a.connect_to("127.0.0.1", bad_port)
    pair.wait(lambda: len(pair.of_type("a", "connect_failed")) >= 2, timeout=8.0)
    assert pair.a.session is None and pair.a.is_connecting is False
