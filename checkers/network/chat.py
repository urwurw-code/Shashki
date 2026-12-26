"""Логика внутриигрового чата: сообщения, модерация, антиспам и непрочитанные."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from .protocol import CHAT_MAX_LEN, CHAT_MIN_INTERVAL, clean_chat_text, sanitize_name

logger = logging.getLogger(__name__)

# Простейший фильтр оскорблений: корни латиницей и кириллицей. Это не
# полноценная модерация, а «гигиенический» фильтр, который можно отключить.
_OFFENSIVE_ROOTS = (
    "бляд", "хуй", "хуя", "пизд", "ебат", "ебал", "ебу", "сука", "мраз",
    "долбоеб", "мудак", "fuck", "shit", "bitch", "cunt", "asshole",
)
_OFFENSIVE_RE = re.compile("|".join(re.escape(root) for root in _OFFENSIVE_ROOTS), re.IGNORECASE)


class ChatError(ValueError):
    """Сообщение нельзя отправить (текст, частота, чат закрыт)."""


def moderate_text(text: str, enabled: bool = True) -> str:
    """Заменить простые оскорбления на ``***`` (если фильтр включён)."""

    if not enabled:
        return text
    return _OFFENSIVE_RE.sub("***", text)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """Одно сообщение чата."""

    sender: str
    text: str
    ts: int
    local: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "from": self.sender, "text": self.text, "ts": self.ts,
            "local": self.local,
        }


class ChatRoom:
    """История чата и правила отправки для одной сетевой партии."""

    def __init__(
        self,
        local_name: str,
        *,
        max_len: int = CHAT_MAX_LEN,
        min_interval: float = CHAT_MIN_INTERVAL,
        profanity_filter: bool = True,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
        on_message: Callable[[ChatMessage], None] | None = None,
    ) -> None:
        self.local_name = sanitize_name(local_name)
        self.max_len = int(max_len)
        self.min_interval = float(min_interval)
        self.profanity_filter = bool(profanity_filter)
        self.enabled = bool(enabled)
        self._clock = clock
        self._on_message = on_message
        self.messages: list[ChatMessage] = []
        self.unread = 0
        self.last_sent_at = float("-inf")
        self.last_received_at = float("-inf")

    def set_enabled(self, enabled: bool) -> None:
        """Открыть или закрыть чат (после окончания партии чат закрывается)."""

        self.enabled = bool(enabled)

    def set_view_active(self, active: bool) -> None:
        """Если панель чата видна, входящие сообщения сразу считаются прочитанными."""

        if active:
            self.unread = 0

    def mark_read(self) -> None:
        """Сбросить счётчик непрочитанных."""

        self.unread = 0

    def clear(self) -> None:
        """Очистить историю и счётчик (при новой партии)."""

        self.messages.clear()
        self.unread = 0
        self.last_sent_at = float("-inf")
        self.last_received_at = float("-inf")

    def _clean_local(self, text: str) -> str:
        cleaned = clean_chat_text(text)
        # Проверяем длину до обрезки, чтобы не отправлять молча усечённый текст.
        raw = re.sub(r"\s+", " ", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or ""))).strip()
        if len(raw) > self.max_len:
            raise ChatError(f"Сообщение длиннее {self.max_len} символов.")
        if not cleaned:
            raise ChatError("Пустое сообщение отправить нельзя.")
        return moderate_text(cleaned, self.profanity_filter)

    def send_local(self, text: str) -> ChatMessage:
        """Отправить своё сообщение с проверкой частоты и модерацией.

        Метод не отправляет данные по сети: UI передаёт ``message.text`` в
        ``NetworkNode.send_message``. Сообщение добавляется в историю только
        после успешной проверки; сетевую ошибку обрабатывает вызывающая сторона.
        """

        if not self.enabled:
            raise ChatError("Чат закрыт: партия ещё не началась или уже окончена.")
        cleaned = self._clean_local(text)
        now = self._clock()
        if now - self.last_sent_at < self.min_interval:
            raise ChatError("Слишком часто: не чаще одного сообщения в секунду.")
        message = ChatMessage(self.local_name, cleaned, int(time.time()), local=True)
        self.last_sent_at = now
        self.messages.append(message)
        logger.info("Чат (я): %s", cleaned)
        if self._on_message is not None:
            self._on_message(message)
        return message

    def receive(self, sender: str, text: str, ts: float | int | None = None) -> ChatMessage:
        """Принять входящее сообщение (оно не подчиняется лимиту частоты)."""

        if not self.enabled:
            raise ChatError("Чат закрыт.")
        cleaned = clean_chat_text(text)[: self.max_len]
        if not cleaned:
            raise ChatError("Пустое сообщение.")
        cleaned = moderate_text(cleaned, self.profanity_filter)
        timestamp = int(ts) if isinstance(ts, (int, float)) and ts > 0 else int(time.time())
        message = ChatMessage(sanitize_name(sender, "Соперник"), cleaned, timestamp, local=False)
        self.last_received_at = self._clock()
        self.messages.append(message)
        self.unread += 1
        logger.info("Чат (%s): %s", message.sender, message.text)
        if self._on_message is not None:
            self._on_message(message)
        return message

    def history(self) -> list[dict[str, object]]:
        """История сообщений для журнала/сохранения."""

        return [message.as_dict() for message in self.messages]


__all__ = ["ChatError", "ChatMessage", "ChatRoom", "moderate_text"]
