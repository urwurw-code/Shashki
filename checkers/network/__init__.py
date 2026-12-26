"""Локальная сеть для «Шашек»: обнаружение, TCP, приглашения, чат."""

from .chat import ChatError, ChatMessage, ChatRoom, moderate_text
from .client import ConnectionRejected, perform_handshake
from .connection import PeerConnection
from .discovery import DiscoveryService, InviteInfo, PeerInfo
from .node import IncomingCandidate, NetworkEvent, NetworkNode
from .protocol import ProtocolError
from .server import PendingIncoming, TCPServer

__all__ = [
    "ChatError",
    "ChatMessage",
    "ChatRoom",
    "ConnectionRejected",
    "DiscoveryService",
    "IncomingCandidate",
    "InviteInfo",
    "NetworkEvent",
    "NetworkNode",
    "PeerConnection",
    "PeerInfo",
    "PendingIncoming",
    "ProtocolError",
    "TCPServer",
    "moderate_text",
    "perform_handshake",
]
