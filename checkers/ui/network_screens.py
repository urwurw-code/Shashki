"""Экраны локальной сети: лобби, сетевая партия, чат и приглашения."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

import pygame as pg

from .. import paths, storage
from ..engine import (
    BLACK,
    WHITE,
    VARIANTS,
    VARIANT_LIST,
    Coord,
    Move,
    get_variant,
    opponent,
    parse_square,
    position_to_fen,
)
from ..game import GameSession, PlayerInfo
from ..network import (
    ChatError,
    ChatRoom,
    NetworkEvent,
    ProtocolError,
)
from ..network import protocol
from ..sides import color_word
from .base import Scene
from .board_view import BoardGeometry, MoveAnimation, make_geometry
from .modals import ConfirmModal, GameMenuModal, RouteChoiceModal
from .theme import mix
from .topbar import draw_top_bar, handle_common_action
from .widgets import (
    draw_button,
    draw_icon,
    draw_pill,
    draw_shadow,
    draw_spinner,
    paint_background,
    rounded,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

logger = logging.getLogger(__name__)


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _rules_short(rules: tuple[str, ...] | list[str]) -> str:
    names = []
    for key in rules:
        variant = VARIANTS.get(key)
        if variant is not None:
            names.append(variant.short_name)
    return " · ".join(names) if names else "нет общих правил"


def _parse_host_port(text: str, default_port: int = 54322) -> tuple[str, int] | None:
    value = str(text or "").strip()
    if not value:
        return None
    # Поддерживаем IPv4 / имя хоста с необязательным портом «IP:порт».
    if value.startswith("["):
        return None
    if value.count(":") == 1:
        host, port_text = value.rsplit(":", 1)
        try:
            port = int(port_text)
        except ValueError:
            return None
        if not (1 <= port <= 65535):
            return None
        host = host.strip()
        if not host or any(ch.isspace() for ch in host):
            return None
        return host, port
    if any(ch.isspace() for ch in value):
        return None
    return value, int(default_port)


def _copy_tail(book, text: str, max_width: int, size: int) -> str:
    """Показать конец длинного текста (чтобы курсор не уезжал за поле)."""

    if book.measure(text, family="body", size=size)[0] <= max_width:
        return text
    low, high = 1, len(text)
    while low < high:
        mid = (low + high) // 2
        candidate = "…" + text[mid:]
        if book.measure(candidate, family="body", size=size)[0] <= max_width:
            high = mid
        else:
            low = mid + 1
    return "…" + text[low:]


# ---------------------------------------------------------------------- сетевые модальные окна
class IncomingConnectionModal(ConfirmModal):
    """«К вам подключается NAME. Принять?» с обратным отсчётом."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.candidate_id = str(data.get("candidate_id", ""))
        self.peer_name = str(data.get("name", "PC"))
        self.address = str(data.get("address", ""))
        self._deadline = time.monotonic() + float(data.get("timeout", 10.0))
        self._rules = tuple(data.get("rules", ()))
        super().__init__(
            "Входящее подключение",
            "",
            lambda app: app.accept_incoming(self.candidate_id),
            confirm_label="Принять", cancel_label="Отклонить",
            icon="network", style="primary",
            on_cancel=lambda app: app.reject_incoming(self.candidate_id),
        )

    def draw(self, surface: pg.Surface, app: "App") -> None:
        remaining = max(0, int(math.ceil(self._deadline - time.monotonic())))
        self.message = (
            f"К вам подключается {self.peer_name} ({self.address}).\n\n"
            f"Автопринятие через {remaining} с. Отклонить можно кнопкой ниже."
        )
        super().draw(surface, app)


class InviteModal(ConfirmModal):
    """«Вас приглашают в партию. Принять?»"""

    def __init__(self, data: dict[str, Any]) -> None:
        self.invite = dict(data)
        name = str(data.get("name", "PC"))
        rules = _rules_short(tuple(data.get("rules", ())))
        super().__init__(
            "Приглашение в партию",
            f"{name} приглашает вас сыграть в шашки.\n\n"
            f"Доступные правила: {rules}.\n\n"
            "Принять приглашение?",
            lambda app: app.accept_invite_data(self.invite),
            confirm_label="Принять", cancel_label="Отклонить",
            icon="network", style="primary",
        )


# ---------------------------------------------------------------------- лобби
class NetworkScene(Scene):
    """Экран «Сетевая игра»: список компьютеров и подключение по IP."""

    def __init__(self) -> None:
        super().__init__()
        self.manual_text = ""
        self.input_focused = False
        self.selected_peer_id: str | None = None
        self._manual_rect: pg.Rect | None = None
        self._peers_area: pg.Rect | None = None
        self._peer_scroll = 0
        self._peer_max_scroll = 0
        self._last_click_focus = 0.0
        self._invite_target: str = ""
        self._invite_until = 0.0
        self._waiting_label = ""
        self._awaiting_connect = False
        self._active = False
        self._last_refresh = 0.0
        self._name_conflict_checked = False

    # ------------------------------------------------------------------ жизненный цикл
    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self._awaiting_connect = bool(
            app.network_node is not None and app.network_node.is_connecting
        )
        self._name_conflict_checked = False
        self._waiting_label = ""
        self._last_refresh = time.monotonic()
        if app.network_node is not None:
            app.network_node.refresh_discovery()
        self._ensure_selection(app)

    def exit(self, app: "App") -> None:
        self._active = False
        self._blur_input()
        node = app.network_node
        if node is not None and node.is_connecting and node.session is None:
            node.cancel_connect()
        self._awaiting_connect = False

    def _ensure_selection(self, app: "App") -> None:
        node = app.network_node
        if node is None:
            self.selected_peer_id = None
            return
        peers = node.peers()
        if not peers:
            self.selected_peer_id = None
            self._peer_scroll = 0
            return
        ids = [peer.instance_id for peer in peers]
        if self.selected_peer_id not in ids:
            self.selected_peer_id = peers[0].instance_id
            self._peer_scroll = 0

    def _selected_peer(self, app: "App"):
        node = app.network_node
        if node is None or self.selected_peer_id is None:
            return None
        for peer in node.peers():
            if peer.instance_id == self.selected_peer_id:
                return peer
        return None

    def _focus_input(self) -> None:
        self.input_focused = True
        try:
            pg.key.start_text_input()
            if self._manual_rect is not None:
                try:
                    pg.key.set_text_input_rect(self._manual_rect)
                except (AttributeError, pg.error):
                    pass
        except (AttributeError, pg.error):
            pass

    def _blur_input(self) -> None:
        if not self.input_focused:
            return
        self.input_focused = False
        try:
            pg.key.stop_text_input()
        except (AttributeError, pg.error):
            pass

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.input_focused:
            text = "".join(ch for ch in str(event.text) if ch >= " " and ch != "\x7f")
            if text:
                self.manual_text = (self.manual_text + text)[:80]
            return
        if event.type == pg.KEYDOWN and self.input_focused:
            if event.key == pg.K_BACKSPACE:
                self.manual_text = self.manual_text[:-1]
            elif event.key == pg.K_ESCAPE:
                self._blur_input()
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.on_action("connect_manual", app)
            elif event.key == pg.K_TAB:
                self._blur_input()
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    pasted = pg.key.get_clipboard() or ""
                except (AttributeError, pg.error):
                    pasted = ""
                pasted = "".join(ch for ch in str(pasted) if ch >= " " and ch != "\x7f")
                self.manual_text = (self.manual_text + pasted)[:80]
            return
        if event.type == pg.MOUSEWHEEL:
            if self._peers_area is not None and self._peers_area.collidepoint(app.mouse_pos):
                self._peer_scroll = max(
                    0, min(self._peer_max_scroll, self._peer_scroll - int(event.y) * 44)
                )
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if self.input_focused and action != "manual.focus":
                self._blur_input()
            if action is not None:
                self.on_action(action, app)
            return
        if event.type != pg.KEYDOWN:
            return
        if event.key == pg.K_ESCAPE:
            app.show_menu()
        elif app.is_hint_key(event):
            app.toast("Подсказка отключена в сетевой игре", "info")
        elif event.key == pg.K_r:
            self.on_action("refresh", app)
        elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
            self.on_action("connect", app)
        elif event.key in (pg.K_DOWN, pg.K_UP):
            self._move_selection(1 if event.key == pg.K_DOWN else -1, app)
        elif event.key == pg.K_TAB:
            self._focus_input()

    def _move_selection(self, delta: int, app: "App") -> None:
        node = app.network_node
        if node is None:
            return
        peers = node.peers()
        if not peers:
            return
        ids = [peer.instance_id for peer in peers]
        try:
            index = ids.index(self.selected_peer_id)
        except ValueError:
            index = 0
        index = max(0, min(len(peers) - 1, index + delta))
        self.selected_peer_id = ids[index]
        app.sound.play("click")

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        node = app.network_node
        if action == "back":
            app.show_menu()
        elif action == "refresh":
            if node is not None:
                node.refresh_discovery()
                self._last_refresh = time.monotonic()
                app.toast("Поиск компьютеров обновлён.", "info")
        elif action.startswith("peer:"):
            self.selected_peer_id = action.split(":", 1)[1]
        elif action == "manual.focus":
            self._focus_input()
        elif action == "connect":
            self._connect_selected(app)
        elif action == "invite":
            self._invite_selected(app)
        elif action == "connect_manual":
            self._connect_manual(app)
        elif action == "cancel_connect":
            if node is not None:
                node.cancel_connect()
            self._awaiting_connect = False
            self._waiting_label = ""

    # ------------------------------------------------------------------ подключение
    def _start_connect(
        self, app: "App", host: str, port: int, label: str, *,
        kind: str = "connect", invite_token: str | None = None,
    ) -> bool:
        node = app.network_node
        if node is None:
            app.toast("Сетевая игра недоступна.", "error")
            return False
        if node.connect_to(host, port, kind=kind, invite_token=invite_token):
            self._waiting_label = label
            self._awaiting_connect = True
            self._blur_input()
            return True
        return False

    def connect_invite(self, data: dict[str, Any]) -> None:
        """Начать подключение по принятому приглашению (вызывается из App)."""

        self._waiting_label = str(data.get("name", "PC"))
        self._awaiting_connect = True

    def _connect_selected(self, app: "App") -> None:
        peer = self._selected_peer(app)
        if peer is None:
            app.toast(
                "Выберите компьютер в списке или введите IP-адрес вручную.",
                "info",
            )
            return
        if peer.has_game:
            app.toast(f"{peer.name} сейчас уже играет.", "info")
            return
        if not peer.compatible:
            app.toast(f"Версия игры у {peer.name} несовместима.", "info")
            return
        self._start_connect(app, peer.ip, peer.tcp_port, peer.name)

    def _invite_selected(self, app: "App") -> None:
        node = app.network_node
        peer = self._selected_peer(app)
        if node is None or peer is None:
            app.toast("Выберите компьютер в списке.", "info")
            return
        if peer.has_game:
            app.toast(f"{peer.name} сейчас уже играет.", "info")
            return
        if not peer.compatible:
            app.toast(f"Версия игры у {peer.name} несовместима.", "info")
            return
        if node.send_invite(peer):
            self._invite_target = peer.name
            self._invite_until = time.monotonic() + protocol.INVITE_TIMEOUT
            app.toast(f"Приглашение отправлено: {peer.name}.", "success")
        else:
            app.toast("Не удалось отправить приглашение. Проверьте сеть.", "error")

    def _connect_manual(self, app: "App") -> None:
        parsed = _parse_host_port(self.manual_text)
        if parsed is None:
            app.toast(
                "Введите IP-адрес, например 192.168.1.20 (можно добавить :порт).",
                "info",
            )
            return
        host, port = parsed
        self._start_connect(app, host, port, host)

    def handle_network_event(self, event: NetworkEvent, app: "App") -> None:
        """События сети, относящиеся к ожиданию подключения в лобби."""

        if event.type == "connect_failed":
            self._awaiting_connect = False
            self._waiting_label = ""
            app.toast(str(event.data.get("message", "Не удалось подключиться.")), "error")
        elif event.type == "session_started":
            self._awaiting_connect = False

    def update(self, dt: float, app: "App") -> None:
        node = app.network_node
        if (
            not self._name_conflict_checked
            and self._active
            and node is not None
            and node.discovery is not None
        ):
            raw_peers = node.discovery.peers()
            if any(peer.name == node.name for peer in raw_peers):
                self._name_conflict_checked = True

                def change_name(a: "App") -> None:
                    from .settings_modal import SettingsModal

                    a.open_modal(SettingsModal())

                app.open_modal(ConfirmModal(
                    "Имя уже используется",
                    f"В сети уже есть игрок с именем «{node.name}». "
                    "Чтобы вас различали в списке и чате, измените имя в настройках.",
                    change_name, confirm_label="Изменить имя", cancel_label="Оставить",
                    icon="users",
                ))
                return
        if self._awaiting_connect and node is not None and not node.is_connecting:
            self._awaiting_connect = False
            self._waiting_label = ""
        if self._invite_target and time.monotonic() >= self._invite_until:
            name = self._invite_target
            self._invite_target = ""
            app.toast(f"{name} не ответил на приглашение.", "info")
        self._ensure_selection(app)

    # ------------------------------------------------------------------ отрисовка
    def _draw_peers_panel(
        self, surface: pg.Surface, app: "App", rect: pg.Rect,
        compact: bool, now: float,
    ) -> None:
        palette, book = app.palette, app.fonts
        node = app.network_node
        pad = 14 if compact else 18
        draw_shadow(
            surface, rect, radius=18, offset=5,
            alpha_value=max(28, palette.shadow_alpha // 2),
        )
        rounded(
            surface, rect, palette.surface, radius=18, border=1,
            border_color=palette.border_soft,
        )
        x = rect.x + pad
        book.text(
            surface, "Компьютеры в сети", (x, rect.y + pad - 1),
            family="display", size=18 if compact else 21, color=palette.text, bold=True,
        )
        refresh_w = 122 if compact else 138
        refresh_rect = pg.Rect(
            rect.right - pad - refresh_w, rect.y + pad - 4, refresh_w,
            34 if compact else 38,
        )
        refresh_enabled = node is not None and not (node.is_connecting)
        draw_button(
            surface, book, palette, refresh_rect, "Обновить", icon="refresh",
            style="secondary", enabled=refresh_enabled,
            hovered=refresh_enabled and refresh_rect.collidepoint(app.mouse_pos),
            font_size=12 if compact else 13, icon_size=16,
        )
        if refresh_enabled:
            self.register_hit("refresh", refresh_rect)

        btn_h = 38 if compact else 44
        buttons_y = rect.bottom - pad - btn_h
        list_top = rect.y + pad + (32 if compact else 38)
        list_bottom = buttons_y - (10 if compact else 12)
        list_rect = pg.Rect(x, list_top, rect.width - pad * 2, list_bottom - list_top)
        self._peers_area = list_rect
        peers = node.peers() if node is not None else []
        selected = self._selected_peer(app) if node is not None else None
        selected_id = selected.instance_id if selected is not None else None

        # Прокрутка списка.
        row_h = 60 if compact else 68
        row_gap = 6 if compact else 8
        total = max(0, len(peers) * row_h + max(0, len(peers) - 1) * row_gap)
        self._peer_max_scroll = max(0, total - list_rect.height)
        self._peer_scroll = max(0, min(self._peer_max_scroll, self._peer_scroll))
        old_clip = surface.get_clip()
        surface.set_clip(list_rect)
        if not peers:
            if node is None:
                message = "Сетевой модуль недоступен."
            elif node.discovery_error:
                message = (
                    "Автопоиск не запустился. Возможно, брандмауэр блокирует UDP-порт 54321. "
                    "Разрешите игре доступ в брандмауэре или подключитесь по IP вручную."
                )
            else:
                message = (
                    "Компьютеры не найдены.\n"
                    "Запустите игру на другом компьютере в этой же сети и нажмите «Обновить».\n"
                    "Если автопоиск не работает — введите IP-адрес справа."
                )
            box = pg.Rect(
                list_rect.x + 4, list_rect.y + max(4, list_rect.height // 2 - 70),
                list_rect.width - 8, 150,
            )
            rounded(
                surface, box, palette.surface_alt, radius=14,
                border=1, border_color=palette.border_soft,
            )
            book.paragraph(
                surface, message, box.inflate(-24, -22),
                size=13 if compact else 14, color=palette.text_muted,
                align="center", line_gap=1.3,
            )
        for index, peer in enumerate(peers):
            row_y = list_rect.y + index * (row_h + row_gap) - self._peer_scroll
            if row_y + row_h < list_rect.y or row_y > list_rect.bottom:
                continue
            row = pg.Rect(list_rect.x, row_y, list_rect.width - 4, row_h)
            active = peer.instance_id == selected_id
            hovered = row.collidepoint(app.mouse_pos)
            if active:
                fill = mix(palette.surface, palette.accent_soft, 0.45)
                border_color = palette.accent
            else:
                fill = palette.surface_high if hovered else palette.surface_alt
                border_color = palette.border_soft
            rounded(
                surface, row, fill, radius=12, border=2 if active else 1,
                border_color=border_color,
            )
            book.text(
                surface, peer.name, (row.x + 12, row.y + (8 if compact else 10)),
                family="body", size=14 if compact else 15,
                color=palette.text, bold=True,
                max_width=row.width - 130,
            )
            details = f"{peer.ip}:{peer.tcp_port} · {_rules_short(peer.rules)}"
            book.text(
                surface, details, (row.x + 12, row.y + (30 if compact else 35)),
                family="body", size=11, color=palette.text_muted,
                max_width=row.width - 24,
            )
            if not peer.compatible:
                status, fg, bg = "НЕСОВМЕСТИМ", palette.danger, palette.danger_soft
            elif peer.has_game:
                status, fg, bg = "В ПАРТИИ", palette.text_muted, palette.surface
            else:
                status, fg, bg = "СВОБОДЕН", palette.teal, palette.teal_soft
            status_w = book.measure(status, family="body", size=10, bold=True)[0] + 22
            draw_pill(
                surface, book, palette, row.right - status_w - 8,
                row.y + (7 if compact else 9), status,
                bg=bg, fg=fg, size=10, pad_x=9, pad_y=5,
            )
            self.register_hit(f"peer:{peer.instance_id}", row)
        surface.set_clip(old_clip)
        if self._peer_max_scroll > 0:
            track = pg.Rect(rect.right - 8, list_rect.y, 3, list_rect.height)
            rounded(surface, track, palette.border, radius=2)
            thumb_h = max(22, int(list_rect.height * list_rect.height / max(list_rect.height, total)))
            thumb_y = list_rect.y + int(
                (list_rect.height - thumb_h) * (self._peer_scroll / self._peer_max_scroll)
            )
            rounded(
                surface, pg.Rect(track.x, thumb_y, 3, thumb_h),
                palette.accent, radius=2,
            )

        # Кнопки внизу панели.
        gap = 8
        half = (rect.width - pad * 2 - gap) // 2
        connect_rect = pg.Rect(x, buttons_y, half, btn_h)
        invite_rect = pg.Rect(connect_rect.right + gap, buttons_y, rect.width - pad * 2 - half - gap, btn_h)
        base_enabled = (
            node is not None
            and not node.is_connecting
            and selected is not None
            and not selected.has_game
            and selected.compatible
        )
        invite_enabled = base_enabled and not self._invite_target
        draw_button(
            surface, book, palette, connect_rect, "Подключиться", icon="play",
            style="primary", enabled=bool(base_enabled),
            hovered=base_enabled and connect_rect.collidepoint(app.mouse_pos),
            font_size=13 if compact else 14, icon_size=17,
        )
        draw_button(
            surface, book, palette, invite_rect, "Пригласить", icon="send",
            style="soft", enabled=bool(invite_enabled),
            hovered=invite_enabled and invite_rect.collidepoint(app.mouse_pos),
            font_size=13 if compact else 14, icon_size=17,
        )
        if base_enabled:
            self.register_hit("connect", connect_rect)
        if invite_enabled:
            self.register_hit("invite", invite_rect)

    def _draw_manual_panel(
        self, surface: pg.Surface, app: "App", rect: pg.Rect,
        compact: bool, now: float,
    ) -> None:
        palette, book = app.palette, app.fonts
        node = app.network_node
        pad = 14 if compact else 18
        draw_shadow(
            surface, rect, radius=18, offset=5,
            alpha_value=max(28, palette.shadow_alpha // 2),
        )
        rounded(
            surface, rect, palette.surface, radius=18, border=1,
            border_color=palette.border_soft,
        )
        x = rect.x + pad
        inner_w = rect.width - pad * 2
        y = rect.y + pad
        book.text(
            surface, "Подключение по IP", (x, y),
            family="display", size=18 if compact else 21, color=palette.text, bold=True,
        )
        y += 28 if compact else 33
        book.text(
            surface, "Введите IP-адрес компьютера с запущенной игрой.",
            (x, y), family="body", size=11 if compact else 12,
            color=palette.text_muted, max_width=inner_w,
        )
        y += 23 if compact else 27
        book.text(
            surface, "IP-АДРЕС ИГРЫ", (x, y),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        y += 14
        field_h = 40 if compact else 44
        field = pg.Rect(x, y, inner_w, field_h)
        self._manual_rect = field
        rounded(
            surface, field,
            palette.surface_high if self.input_focused else palette.surface_alt,
            radius=11, border=2 if self.input_focused else 1,
            border_color=palette.accent if self.input_focused else palette.border,
        )
        placeholder = "192.168.1.20"
        if self.manual_text:
            shown = _copy_tail(book, self.manual_text, inner_w - 24, 14 if compact else 15)
            text_color = palette.text
        else:
            shown = placeholder
            text_color = palette.text_faint
        book.text(
            surface, shown, (field.x + 12, field.centery),
            family="body", size=14 if compact else 15, color=text_color,
            anchor="midleft", bold=False,
        )
        if self.input_focused and (now % 1.0) < 0.55:
            cursor_x = field.x + 12 + book.measure(shown, family="body", size=14 if compact else 15)[0] + 2
            if cursor_x < field.right - 10:
                pg.draw.line(
                    surface, palette.accent,
                    (cursor_x, field.centery - 11), (cursor_x, field.centery + 11), 2,
                )
        self.register_hit("manual.focus", field)
        y += field_h + 9
        button_h = 40 if compact else 44
        connect_rect = pg.Rect(x, y, inner_w, button_h)
        connecting = bool(node is not None and node.is_connecting)
        if connecting:
            draw_button(
                surface, book, palette, connect_rect, "Отмена", icon="close",
                style="secondary", hovered=connect_rect.collidepoint(app.mouse_pos),
                font_size=14, icon_size=17,
            )
            self.register_hit("cancel_connect", connect_rect)
        else:
            draw_button(
                surface, book, palette, connect_rect, "Подключиться", icon="play",
                style="primary", hovered=connect_rect.collidepoint(app.mouse_pos),
                font_size=14 if compact else 15, icon_size=18,
            )
            self.register_hit("connect_manual", connect_rect)
        y += button_h + 9

        # Строка состояния / подсказка.
        if connecting:
            draw_spinner(
                surface, (x + 10, y + 8), 8, now * 3.2,
                palette.accent, palette.border_soft,
            )
            status = f"Ожидание подтверждения: {self._waiting_label or 'соперник'}…"
            book.text(
                surface, status, (x + 26, y),
                family="body", size=11, color=palette.text_muted, max_width=inner_w - 26,
            )
        elif self._invite_target:
            status = f"Приглашение отправлено: {self._invite_target}…"
            book.text(
                surface, status, (x, y),
                family="body", size=11, color=palette.accent, max_width=inner_w,
            )
        else:
            book.text(
                surface, "Порт по умолчанию — 54322. Можно указать IP:порт.",
                (x, y), family="body", size=10 if compact else 11,
                color=palette.text_faint, max_width=inner_w,
            )
        y += 26 if compact else 30
        pg.draw.line(surface, palette.border_soft, (x, y), (x + inner_w, y), 1)
        y += 12
        book.text(
            surface, "ВЫ В СЕТИ", (x, y),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        y += 15
        name = node.name if node is not None else "—"
        book.text(
            surface, name, (x, y), family="body", size=13, color=palette.text,
            bold=True, max_width=inner_w,
        )
        y += 20
        port_text = (
            f"TCP-порт: {node.server_port}" if node is not None and node.server_port else "TCP-порт: —"
        )
        discovery_text = (
            "автопоиск активен" if node is not None and node.discovery_running else "автопоиск недоступен"
        )
        book.text(
            surface, f"{port_text} · {discovery_text}", (x, y),
            family="body", size=11, color=palette.text_muted, max_width=inner_w,
        )
        y += 22

        warnings: list[str] = []
        if node is not None and node.discovery_error:
            warnings.append(
                "Автопоиск недоступен: брандмауэр может блокировать UDP 54321. "
                "Разрешите игру или подключайтесь по IP вручную."
            )
        if node is not None and node.server_error:
            warnings.append(
                "Входящие подключения недоступны: не удалось открыть TCP-порты 54322–54330."
            )
        if warnings:
            remain = rect.bottom - pad - y
            warn_rect = pg.Rect(x, y, inner_w, max(30, remain))
            old_clip = surface.get_clip()
            surface.set_clip(warn_rect)
            rounded(
                surface, warn_rect, palette.danger_soft, radius=11,
                border=1, border_color=mix(palette.danger_soft, palette.danger, 0.35),
            )
            book.paragraph(
                surface, " ".join(warnings), warn_rect.inflate(-18, -12),
                size=11, color=palette.text_muted, line_gap=1.25,
            )
            surface.set_clip(old_clip)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        compact = height < 720
        now = time.monotonic()
        compact_top = width < 1130
        right_actions = (
            ("pause", "" if compact_top else "Пауза", "pause"),
            ("rules", "" if compact_top else "Правила", "book"),
            ("settings", "" if compact_top else "Настройки", "gear"),
            ("theme", "", "sun" if app.theme_type == "dark" else "moon"),
        )
        bar_h = draw_top_bar(
            surface, app, self, show_back=True, title="Сетевая игра",
            right=right_actions,
        )
        margin_x = _clamp(width * 0.04, 20, 54)
        content_w = width - margin_x * 2
        top = bar_h + (14 if compact else 20)
        heading_size = 30 if compact else 36
        book.text(
            surface, "Сетевая игра", (margin_x, top),
            family="display", size=heading_size, color=palette.text, bold=True,
        )
        node = app.network_node
        you_name = node.name if node is not None else "—"
        pill_text = f"Вы: {you_name}"
        pill_w = book.measure(pill_text, family="body", size=11, bold=True)[0] + 28
        draw_pill(
            surface, book, palette, width - margin_x - pill_w, top + 5,
            pill_text, bg=palette.accent_soft, fg=palette.accent,
            size=11, pad_x=12, pad_y=7,
        )
        sub_y = top + heading_size + 5
        book.text(
            surface, "Играйте по локальной сети: найдите компьютер или введите IP вручную.",
            (margin_x, sub_y), family="body", size=13 if compact else 14,
            color=palette.text_muted, max_width=content_w - 220,
        )
        main_top = sub_y + (34 if compact else 40)
        bottom = height - (18 if compact else 24)
        col_gap = 14 if compact else 18
        left_w = int((content_w - col_gap) * 0.61)
        right_w = content_w - col_gap - left_w
        left_rect = pg.Rect(margin_x, main_top, left_w, bottom - main_top)
        right_rect = pg.Rect(left_rect.right + col_gap, main_top, right_w, bottom - main_top)
        self._draw_peers_panel(surface, app, left_rect, compact, now)
        self._draw_manual_panel(surface, app, right_rect, compact, now)
        if node is None:
            book.text(
                surface, "Сетевой модуль не запущен в этом режиме.",
                (margin_x, bottom - 22), family="body", size=11,
                color=palette.danger,
            )


# ---------------------------------------------------------------------- сетевая партия
class NetworkGameScene(Scene):
    """Сетевая партия: настройка, ходы с подтверждением, чат и обрыв связи."""

    CHAT_MAX_LEN = protocol.CHAT_MAX_LEN

    def __init__(
        self,
        *,
        session_id: int,
        peer_name: str,
        address: str,
        rules: tuple[str, ...] | list[str],
        initiator: bool,
        invited: bool = False,
    ) -> None:
        super().__init__()
        self.session_id = int(session_id)
        self.peer_name = str(peer_name or "PC")
        self.address = str(address or "")
        common = tuple(rule for rule in rules if rule in VARIANTS)
        self.common_rules: tuple[str, ...] = common or (VARIANT_LIST[0].key,)
        self.initiator = bool(initiator)
        self.invited = bool(invited)
        self.phase = "setup" if self.initiator else "waiting_start"
        self.awaiting_start_response = False
        self.pending_request: tuple[str, str] | None = None
        self.chosen_variant = self.common_rules[0]
        self.chosen_color = WHITE
        self.session: GameSession | None = None
        self.local_color = WHITE
        self._geometry: BoardGeometry | None = None
        self.selected: Coord | None = None
        self._selection_moves: list[Move] = []
        self._legal_all: list[Move] = []
        self._capture_origins: set[Coord] = set()
        self.anim: MoveAnimation | None = None
        self.last_move: Move | None = None
        self.pending_move: Move | None = None
        self.pending_move_id: str | None = None
        self.pending_sent_at = 0.0
        self.online = True
        self.offline_mode = False
        self.chat: ChatRoom | None = None
        self.chat_open = False
        self.chat_input = ""
        self.chat_focused = False
        self.chat_scroll = 0
        self._chat_max_scroll = 0
        self._chat_needs_scroll = True
        self._chat_rect: pg.Rect | None = None
        self._chat_inner: pg.Rect | None = None
        self._chat_input_rect: pg.Rect | None = None
        self._active = False
        self._last_peer_activity = 0.0
        self._last_ping_sent = 0.0
        self._disconnect_prompted = False
        self._desync_handled = False
        self._start_error = ""
        self._pending_syncs: dict[int, str] = {}
        self._chat_blink_start = 0.0
        self._disconnect_reason = ""
        self._desync_reason = ""

    # ------------------------------------------------------------------ свойства/жизненный цикл
    @property
    def network_active(self) -> bool:
        """Открыто ли ещё сетевое соединение (для статуса «в партии»)."""

        return bool(self.online)

    @property
    def can_switch_sides(self) -> bool:
        """В сетевой партии менять стороны после начала нельзя."""

        return False

    @property
    def side_switch_hint(self) -> str:
        return "В сетевой партии смена стороны недоступна"

    @property
    def _interactive(self) -> bool:
        if (
            not self._active
            or self.phase != "playing"
            or self.session is None
            or self.session.is_over
            or self.anim is not None
        ):
            return False
        if self.offline_mode:
            return True
        if not self.online or self.pending_move is not None:
            return False
        return self.session.turn == self.local_color

    @property
    def _my_turn(self) -> bool:
        return self.session is not None and self.session.turn == self.local_color

    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        now = time.monotonic()
        self._last_peer_activity = now
        self._last_ping_sent = now
        self._disconnect_prompted = False
        self._desync_handled = False
        if self.initiator and self.phase == "setup":
            preferred = app.settings.variant
            if preferred in self.common_rules:
                self.chosen_variant = preferred
            if app.settings.default_side in (WHITE, BLACK, "random"):
                self.chosen_color = app.settings.default_side
        self._ensure_chat(app)
        self._refresh_legal()

    def exit(self, app: "App") -> None:
        self._active = False
        self._blur_chat()
        self._save_network_chat_log(app)
        if self.online:
            self.online = False
            node = app.network_node
            if node is not None and node.session is not None:
                try:
                    node.close_session("Игрок покинул партию", notify_peer=True)
                except Exception:  # noqa: BLE001
                    logger.debug("Не удалось отправить leave", exc_info=True)
        if self.chat is not None:
            self.chat.set_enabled(False)

    def _ensure_chat(self, app: "App") -> None:
        name = app.network_node.name if app.network_node is not None else "Вы"
        if self.chat is None or self.chat.local_name != protocol.sanitize_name(name):
            self.chat = ChatRoom(name, enabled=False)
        self.chat.set_enabled(
            self.phase == "playing"
            and self.online
            and not self.offline_mode
            and bool(app.settings.network.chat_enabled)
        )

    def _refresh_legal(self) -> None:
        if (
            self.session is None
            or self.phase != "playing"
            or self.session.is_over
            or (not self.offline_mode and (not self.online or self.pending_move is not None))
        ):
            self._legal_all = []
            self._capture_origins = set()
            return
        self._legal_all = self.session.legal_moves()
        self._capture_origins = {
            move.start for move in self._legal_all if move.is_capture
        }

    def _clear_selection(self) -> None:
        self.selected = None
        self._selection_moves = []

    # ------------------------------------------------------------------ чат: ввод
    def _focus_chat(self) -> None:
        if self.chat is None or not self.chat.enabled or self.phase != "playing":
            return
        self.chat_open = True
        self.chat.mark_read()
        self.chat_focused = True
        try:
            pg.key.start_text_input()
            if self._chat_input_rect is not None:
                try:
                    pg.key.set_text_input_rect(self._chat_input_rect)
                except (AttributeError, pg.error):
                    pass
        except (AttributeError, pg.error):
            pass

    def _blur_chat(self) -> None:
        if not self.chat_focused:
            return
        self.chat_focused = False
        try:
            pg.key.stop_text_input()
        except (AttributeError, pg.error):
            pass

    def _chat_add_text(self, text: str) -> None:
        cleaned = "".join(ch for ch in str(text) if ch >= " " and ch != "\x7f")
        if not cleaned:
            return
        remaining = self.CHAT_MAX_LEN - len(self.chat_input)
        if remaining > 0:
            self.chat_input += cleaned[:remaining]

    def _send_chat(self, app: "App") -> None:
        if self.chat is None or not self.chat.enabled:
            return
        try:
            message = self.chat.send_local(self.chat_input)
        except ChatError as exc:
            app.toast(str(exc), "info")
            return
        if not self._send(app, protocol.make_chat_message(
            sender=message.sender, text=message.text, ts=message.ts
        )):
            return
        self.chat_input = ""
        self.chat_scroll = 0
        self._chat_needs_scroll = True
        self.chat.mark_read()

    # ------------------------------------------------------------------ исходящие сообщения
    def _send(self, app: "App", message: dict[str, Any]) -> bool:
        node = app.network_node
        if node is None or node.session is None:
            self._handle_connection_lost(app, "Соединение с соперником закрыто.")
            return False
        try:
            node.send_message(message)
            return True
        except (ConnectionError, ProtocolError, OSError) as exc:
            logger.warning("Ошибка отправки сетевого сообщения: %s", exc)
            self._handle_connection_lost(app, f"Ошибка соединения: {exc}")
            return False

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.chat_focused:
            self._chat_add_text(event.text)
            return
        if event.type == pg.KEYDOWN and self.chat_focused:
            if event.key == pg.K_BACKSPACE:
                self.chat_input = self.chat_input[:-1]
            elif event.key == pg.K_RETURN or event.key == pg.K_KP_ENTER:
                if self.chat_input.strip():
                    self._send_chat(app)
            elif event.key == pg.K_ESCAPE:
                self._blur_chat()
            elif event.key == pg.K_TAB:
                self._blur_chat()
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    pasted = pg.key.get_clipboard() or ""
                except (AttributeError, pg.error):
                    pasted = ""
                self._chat_add_text(pasted)
            return
        if event.type == pg.MOUSEWHEEL:
            if (
                self.chat_open
                and self._chat_rect is not None
                and self._chat_rect.collidepoint(app.mouse_pos)
            ):
                self.chat_scroll = max(
                    0, min(self._chat_max_scroll,
                           self.chat_scroll - int(event.y) * 40)
                )
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if self.chat_focused and action not in ("chat.send", "chat.focus"):
                self._blur_chat()
            if action is not None:
                self.on_action(action, app)
                return
            if self._geometry is not None:
                coord = self._geometry.coord_at(event.pos)
                if coord is not None:
                    self._handle_board_click(coord, app)
            return
        if event.type != pg.KEYDOWN:
            return
        if event.key == pg.K_ESCAPE:
            if self.selected is not None:
                self._clear_selection()
            else:
                self._request_leave(app)
        elif event.key == pg.K_PAGEUP and self.chat_open:
            self.chat_scroll = max(0, self.chat_scroll - 160)
        elif event.key == pg.K_PAGEDOWN and self.chat_open:
            self.chat_scroll = min(self._chat_max_scroll, self.chat_scroll + 160)
        elif app.is_hint_key(event):
            app.toast("Подсказка отключена в сетевой игре", "info")

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "back":
            self._request_leave(app)
        elif action.startswith("setup.variant:"):
            key = action.split(":", 1)[1]
            if (
                self.phase == "setup"
                and self.initiator
                and key in self.common_rules
            ):
                self.chosen_variant = key
                self._start_error = ""
        elif action.startswith("setup.color:"):
            value = action.split(":", 1)[1]
            if self.phase == "setup" and self.initiator and value in (WHITE, BLACK, "random"):
                self.chosen_color = value
        elif action == "setup.propose":
            if self.phase == "setup" and self.initiator:
                self._propose_game(app)
        elif action == "confirm.accept":
            self._accept_pending_start(app)
        elif action == "confirm.swap":
            self._accept_pending_start(app, swap=True)
        elif action == "confirm.decline":
            self._decline_pending_start(app)
        elif action == "pause":
            app.open_modal(GameMenuModal())
        elif action == "leave":
            self._request_leave(app)
        elif action == "resign":
            self._confirm_resign(app)
        elif action == "chat.toggle":
            if self.chat is not None and self.chat.enabled:
                self.chat_open = not self.chat_open
                if self.chat_open:
                    self.chat.mark_read()
                    self._chat_needs_scroll = True
                else:
                    self._blur_chat()
        elif action == "chat.focus":
            self._focus_chat()
        elif action == "chat.send":
            if not self.chat_input.strip():
                self._focus_chat()
            else:
                self._send_chat(app)
        elif action == "finished.network":
            app.show_network()
        elif action == "finished.menu":
            app.show_menu()

    # ------------------------------------------------------------------ настройка партии
    def _propose_game(self, app: "App") -> None:
        if self.chosen_variant not in self.common_rules or self.chosen_color not in (
            WHITE, BLACK, "random"
        ):
            return
        self._start_error = ""
        app.update_setting("default_side", self.chosen_color)
        if not self._send(app, protocol.make_start_request(
            variant=self.chosen_variant, initiator_color=self.chosen_color
        )):
            return
        self.phase = "waiting_start"
        self.awaiting_start_response = True

    def _handle_start_request(self, message: dict[str, Any], app: "App") -> None:
        if self.initiator:
            self._send(app, protocol.make_start_response(
                accepted=False, reason="Инициатор уже ожидает подтверждения" 
            ))
            return
        if self.phase != "waiting_start":
            self._send(app, protocol.make_start_response(
                accepted=False, reason="Сейчас нельзя начать партию" 
            ))
            return
        variant_key = str(message.get("variant", ""))
        initiator_color = message.get("initiator_color")
        if variant_key not in self.common_rules or initiator_color not in (
            WHITE, BLACK, "random"
        ):
            self._send(app, protocol.make_start_response(
                accepted=False, reason="Выбраны недоступные правила"
            ))
            app.toast("Соперник предложил недоступные настройки — отклонено.", "error")
            return
        self.pending_request = (variant_key, str(initiator_color))
        self.phase = "confirm_start"
        app.sound.play("click")

    def _accept_pending_start(self, app: "App", *, swap: bool = False) -> None:
        if self.phase != "confirm_start" or self.pending_request is None:
            return
        variant_key, requested = self.pending_request
        if requested == "random":
            if swap:
                return
            if not self._send(app, protocol.make_start_response(
                accepted=True, initiator_color="random"
            )):
                return
            self.chosen_variant = variant_key
            self.pending_request = None
            self.phase = "waiting_draw"
            app.update_setting("default_side", "random")
            app.toast("Жребий определяет цвет — ожидаем результат соперника.", "info")
            return
        final_initiator = requested if not swap else opponent(requested)
        if not self._send(app, protocol.make_start_response(
            accepted=True, initiator_color=final_initiator
        )):
            return
        self.pending_request = None
        own_color = opponent(final_initiator)
        app.update_setting("default_side", own_color)
        self._begin_game(app, variant_key, own_color)

    def _decline_pending_start(self, app: "App") -> None:
        if self.phase != "confirm_start" or self.pending_request is None:
            return
        if not self._send(app, protocol.make_start_response(
            accepted=False, reason="Игрок отклонил выбранные правила"
        )):
            return
        self.pending_request = None
        self.phase = "waiting_start"
        app.toast("Вы отклонили настройки. Ожидаем новое предложение.", "info")

    def _handle_start_response(self, message: dict[str, Any], app: "App") -> None:
        if (
            not self.initiator
            or self.phase != "waiting_start"
            or not self.awaiting_start_response
        ):
            return
        self.awaiting_start_response = False
        if message.get("accepted") is True:
            if self.chosen_color == "random":
                drawn = random.choice((WHITE, BLACK))
                if not self._send(app, protocol.make_side_draw(initiator_color=drawn)):
                    return
                self._begin_game(app, self.chosen_variant, drawn)
                app.toast(f"Жребий: вы играете {color_word(drawn)}.", "info")
            else:
                final = message.get("initiator_color", self.chosen_color)
                if final not in (WHITE, BLACK):
                    final = self.chosen_color
                self._begin_game(app, self.chosen_variant, final)
                if final != self.chosen_color:
                    app.toast(
                        "Соперник выбрал противоположную сторону — вы поменялись цветами.",
                        "info",
                    )
        else:
            reason = str(message.get("reason") or "Соперник отклонил настройки.")
            self.phase = "setup"
            self._start_error = reason
            app.toast(
                "Соперник отклонил настройки. Попробуйте предложить другой вариант.",
                "info",
            )

    def _handle_side_draw(self, message: dict[str, Any], app: "App") -> None:
        if self.initiator or self.phase != "waiting_draw":
            return
        initiator_color = message.get("initiator_color")
        if initiator_color not in (WHITE, BLACK):
            return
        local_color = opponent(initiator_color)
        self._begin_game(app, self.chosen_variant, local_color)
        app.toast(f"Жребий: вы играете {color_word(local_color)}.", "info")

    def _begin_game(self, app: "App", variant_key: str, local_color: str) -> None:
        if variant_key not in VARIANTS or local_color not in (WHITE, BLACK):
            app.toast("Не удалось начать партию: недоступные настройки.", "error")
            return
        self.chosen_variant = variant_key
        self.local_color = local_color
        try:
            local_name = (
                app.network_node.name if app.network_node is not None else "Вы"
            )
            players = {
                local_color: PlayerInfo(protocol.sanitize_name(local_name, "Вы"), "human"),
                opponent(local_color): PlayerInfo(
                    protocol.sanitize_name(self.peer_name, "PC"), "human"
                ),
            }
            self.session = GameSession(
                variant_key, mode="pvp", human_color=local_color,
                players=players, network_game=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Не удалось создать сетевую партию")
            app.toast(f"Не удалось начать партию: {exc}", "error")
            return
        now = time.monotonic()
        self.phase = "playing"
        self.offline_mode = False
        self.anim = None
        self.last_move = None
        self.pending_move = None
        self.pending_move_id = None
        self._pending_syncs.clear()
        self.selected = None
        self._selection_moves = []
        self._disconnect_prompted = False
        self._desync_handled = False
        self._last_peer_activity = now
        self._last_ping_sent = now
        self.chat_open = False
        self.chat_input = ""
        self.chat_scroll = 0
        self._chat_needs_scroll = True
        self._ensure_chat(app)
        self._refresh_legal()
        color_name = "белые" if local_color == WHITE else "чёрные"
        app.toast(f"Партия началась. Ваш цвет — {color_name}.", "success")
        app.sound.play("win")

    # ------------------------------------------------------------------ входящие сообщения
    def handle_network_event(self, event: NetworkEvent, app: "App") -> None:
        sid = event.data.get("session_id")
        if sid is not None and int(sid) != self.session_id:
            return
        if event.type == "peer_message":
            if not self.online:
                return
            self._last_peer_activity = time.monotonic()
            message = event.data.get("message") or {}
            if isinstance(message, dict):
                self._dispatch_message(message, app)
        elif event.type == "session_closed":
            self._handle_connection_lost(
                app, str(event.data.get("reason") or "Соединение закрыто")
            )

    def _dispatch_message(self, message: dict[str, Any], app: "App") -> None:
        mtype = message.get("type")
        if mtype == "move":
            self._handle_remote_move(message, app)
        elif mtype == "move_ack":
            self._handle_move_ack(message, app)
        elif mtype == "move_reject":
            if self.pending_move is not None and message.get("move_id") == self.pending_move_id:
                self.pending_move = None
                self.pending_move_id = None
                self._handle_desync(
                    app, str(message.get("reason") or "Соперник отклонил ход.")
                )
        elif mtype == "chat":
            self._handle_remote_chat(message, app)
        elif mtype == "ping":
            self._send(app, protocol.make_pong(message.get("ts")))
        elif mtype == "pong":
            pass
        elif mtype == "start_request":
            self._handle_start_request(message, app)
        elif mtype == "start_response":
            self._handle_start_response(message, app)
        elif mtype == "side_draw":
            self._handle_side_draw(message, app)
        elif mtype == "resign":
            if self.session is not None and not self.session.is_over:
                self.session.resign(opponent(self.local_color))
                self._finish_game(app)
        elif mtype == "leave":
            self._handle_connection_lost(app, "Соперник вышел из партии.")
        elif mtype == "sync":
            self._handle_sync(message, app)
        else:
            logger.debug("Неизвестное сетевое сообщение: %s", mtype)

    # ------------------------------------------------------------------ ходы
    def _handle_board_click(self, coord: Coord, app: "App") -> None:
        if not self._interactive or self.session is None:
            return
        piece = self.session.position.board.at(coord)
        turn = self.session.turn
        if piece is not None and piece.color == turn:
            if self.selected == coord:
                self._clear_selection()
                return
            self.selected = coord
            self._selection_moves = [m for m in self._legal_all if m.start == coord]
            if not self._selection_moves:
                if self._capture_origins:
                    app.toast(
                        "Сейчас обязательно взятие — выберите шашку с красным контуром.",
                        "info",
                    )
                else:
                    app.toast("У этой шашки нет допустимых ходов.", "info")
            return
        if self.selected is not None:
            candidates = [m for m in self._selection_moves if m.end == coord]
            if candidates:
                unique: list[Move] = []
                seen: set[tuple[tuple[Coord, ...], frozenset[Coord]]] = set()
                for move in candidates:
                    key = (tuple(move.path), frozenset(move.captures))
                    if key not in seen:
                        seen.add(key)
                        unique.append(move)
                if len(unique) == 1:
                    self._choose_local_move(unique[0], app)
                else:
                    app.open_modal(RouteChoiceModal(
                        unique, lambda chosen: self._choose_local_move(chosen, app)
                    ))
                return
            self._clear_selection()

    def _choose_local_move(self, move: Move, app: "App") -> None:
        if not self._interactive or self.session is None:
            return
        canonical = self.session.rules.find_legal(self.session.position, move)
        if canonical is None:
            return
        if self.offline_mode:
            before = self.session.position
            try:
                self.session.apply_move(canonical, by_ai=False)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Не удалось применить офлайн-ход")
                app.toast(f"Не удалось применить ход: {exc}", "error")
                return
            self._clear_selection()
            self._start_animation(app, before, canonical)
            self._after_move_applied(app)
            return
        move_id = protocol.new_id()
        message = protocol.make_move_message(
            canonical, move_id=move_id, ply=len(self.session.history) + 1
        )
        if not self._send(app, message):
            return
        self.pending_move = canonical
        self.pending_move_id = move_id
        self.pending_sent_at = time.monotonic()
        self._clear_selection()
        self._refresh_legal()

    def _start_animation(self, app: "App", before, move: Move) -> None:
        self.last_move = move
        app.sound.play("capture" if move.is_capture else "move")
        if app.settings.animations:
            self.anim = MoveAnimation(
                before=before, move=move, started=time.monotonic(),
                segment_time=0.24 if move.is_capture else 0.20,
            )
        else:
            self.anim = None
            if move.promoted:
                app.sound.play("king")

    def _handle_move_ack(self, message: dict[str, Any], app: "App") -> None:
        if (
            self.pending_move is None
            or message.get("move_id") != self.pending_move_id
            or self.session is None
            or self.phase != "playing"
        ):
            return
        move = self.pending_move
        before = self.session.position
        self.pending_move = None
        self.pending_move_id = None
        try:
            self.session.apply_move(move, by_ai=False)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Подтверждённый ход не применился")
            self._handle_desync(app, f"Не удалось применить подтверждённый ход: {exc}")
            return
        self._clear_selection()
        self._start_animation(app, before, move)
        self._after_move_applied(app)

    def _handle_remote_move(self, message: dict[str, Any], app: "App") -> None:
        if self.session is None or self.phase != "playing" or self.session.is_over:
            return
        move = self._match_remote_move(message)
        move_id = str(message.get("move_id", ""))
        if move is None:
            self._send(app, protocol.make_move_reject(move_id, "Ход недопустим в текущей позиции"))
            self._handle_desync(app, "Присланный соперником ход недопустим.")
            return
        if self.session.turn == self.local_color:
            self._send(app, protocol.make_move_reject(move_id, "Сейчас ваш ход, а не соперника"))
            self._handle_desync(app, "Соперник походил вне очереди.")
            return
        before = self.session.position
        try:
            self.session.apply_move(move, by_ai=False)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Не удалось применить ход соперника")
            self._send(app, protocol.make_move_reject(move_id, "Ошибка применения хода"))
            self._handle_desync(app, f"Ошибка применения хода: {exc}")
            return
        # Сначала подтверждаем ход, затем обновляем отображение.
        if not self._send(app, protocol.make_move_ack(move_id)):
            return
        self._clear_selection()
        self._start_animation(app, before, move)
        self._after_move_applied(app)

    def _match_remote_move(self, message: dict[str, Any]) -> Move | None:
        if self.session is None:
            return None
        try:
            start = parse_square(str(message["from"]))
            end = parse_square(str(message["to"]))
            capture_names = message.get("captures", [])
            if not isinstance(capture_names, list):
                return None
            captures = frozenset(parse_square(str(item)) for item in capture_names)
            path_value = message.get("path")
            path = (
                tuple(parse_square(str(item)) for item in path_value)
                if isinstance(path_value, list) else None
            )
        except (KeyError, ValueError, TypeError):
            return None
        for move in self.session.legal_moves():
            if move.start != start or move.end != end:
                continue
            if frozenset(move.captures) != captures:
                continue
            if path is not None and tuple(move.path) != path:
                continue
            if "promoted" in message and bool(move.promoted) != bool(message.get("promoted")):
                continue
            return move
        return None

    def _position_hash(self) -> str:
        if self.session is None:
            return ""
        return hashlib.sha256(
            position_to_fen(self.session.position).encode("utf-8")
        ).hexdigest()[:16]

    def _send_sync(self, app: "App") -> None:
        if self.session is None or not self.online:
            return
        self._send(app, protocol.make_sync(
            ply=len(self.session.history), position_hash=self._position_hash()
        ))

    def _after_move_applied(self, app: "App") -> None:
        if self.session is None:
            return
        if self.session.is_over:
            self._finish_game(app)
            return
        if self.offline_mode and app.settings.auto_save_on_exit:
            try:
                storage.autosave_game(self.session, app.autosave_path)
            except OSError:
                logger.debug("Не удалось автосохранить офлайн-партию", exc_info=True)
        self._refresh_legal()
        if not self.online:
            return
        ply = len(self.session.history)
        pending = self._pending_syncs.pop(ply, None)
        if pending is not None and pending != self._position_hash():
            self._handle_desync(app, "Хэш позиции не совпал при сверке.")
            return
        if ply % protocol.SYNC_EVERY == 0:
            self._send_sync(app)

    def _handle_sync(self, message: dict[str, Any], app: "App") -> None:
        if self.session is None or self.phase != "playing" or not self.online:
            return
        try:
            ply = int(message.get("ply"))
        except (TypeError, ValueError):
            return
        remote_hash = str(message.get("hash", ""))
        current = len(self.session.history)
        if ply == current:
            if remote_hash != self._position_hash():
                self._handle_desync(app, "Хэш позиции не совпал при сверке.")
        elif ply > current:
            self._pending_syncs[ply] = remote_hash

    # ------------------------------------------------------------------ обрыв, рассинхрон, итог
    def _handle_connection_lost(
        self, app: "App", reason: str, *, from_node: bool = False
    ) -> None:
        if self.offline_mode:
            # Партия уже продолжается локально: запоздавшие события закрытия
            # сокета больше не должны открывать диалог обрыва повторно.
            self.online = False
            return
        if self.phase == "finished":
            self.online = False
            if self.chat is not None:
                self.chat.set_enabled(False)
            self._blur_chat()
            return
        if self._disconnect_prompted:
            return
        if self.online:
            self.online = False
            node = app.network_node
            if not from_node and node is not None and node.session is not None:
                try:
                    node.close_session(reason, notify_peer=True)
                except Exception:  # noqa: BLE001
                    logger.debug("Не удалось закрыть соединение", exc_info=True)
        if self.phase == "playing" and self.session is not None and not self.session.is_over:
            self._disconnect_prompted = True
            self._disconnect_reason = reason
            self.pending_move = None
            self.pending_move_id = None
            self.anim = None
            self._clear_selection()
            if self.chat is not None:
                self.chat.set_enabled(False)
            self._blur_chat()
            self.chat_open = False
            saved_snapshot = False
            if app.settings.auto_save_on_exit:
                try:
                    self.session.network_game = True
                    storage.autosave_game(self.session, app.autosave_path)
                    saved_snapshot = True
                except OSError:
                    logger.debug("Не удалось сохранить партию при обрыве", exc_info=True)
            snapshot_note = (
                "\n\nПартия сохранена в автосохранение — её можно будет продолжить "
                "при следующем запуске."
                if saved_snapshot else ""
            )
            app.open_modal(ConfirmModal(
                "Связь потеряна",
                f"{reason}\n\nСоединение с соперником прервано. Можно продолжить эту "
                "партию локально за обе стороны или завершить её." + snapshot_note,
                lambda a: self._continue_offline(a),
                confirm_label="Продолжить офлайн",
                cancel_label="Завершить партию",
                icon="network", style="primary",
                on_cancel=lambda a: self._end_after_disconnect(a),
            ))
        else:
            app.toast(f"Соединение закрыто: {reason}", "info")
            app.show_network()

    def _continue_offline(self, app: "App") -> None:
        self._disconnect_prompted = False
        self.offline_mode = True
        self.online = False
        self.phase = "playing"
        self.pending_move = None
        self.pending_move_id = None
        self._clear_selection()
        if self.chat is not None:
            self.chat.set_enabled(False)
        self._refresh_legal()
        app.toast("Партия продолжается в локальном режиме.", "info")

    def _end_after_disconnect(self, app: "App") -> None:
        self._disconnect_prompted = False
        if app.settings.auto_save_on_exit:
            storage.clear_autosave(app.autosave_path)
        app.show_network()

    def _handle_desync(self, app: "App", reason: str) -> None:
        if self._desync_handled:
            return
        self._desync_handled = True
        self._desync_reason = reason
        self.online = False
        node = app.network_node
        if node is not None and node.session is not None:
            try:
                node.close_session("Рассинхрон позиций", notify_peer=True)
            except Exception:  # noqa: BLE001
                logger.debug("Не удалось закрыть соединение при рассинхроне", exc_info=True)
        self.pending_move = None
        self.pending_move_id = None
        self.anim = None
        self._clear_selection()
        if self.chat is not None:
            self.chat.set_enabled(False)
        self._blur_chat()
        self.chat_open = False
        self._pending_syncs.clear()
        app.open_modal(ConfirmModal(
            "Рассинхрон, партия прервана",
            "Позиции на вашем компьютере и у соперника разошлись. "
            "Партия остановлена.\n\nСохранить лог для разбора?",
            lambda a: self._save_desync_log(a),
            confirm_label="Сохранить лог", cancel_label="В меню",
            icon="flag", style="primary",
            on_cancel=lambda a: a.show_network(),
        ))

    def _save_desync_log(self, app: "App") -> None:
        session = self.session
        data = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "reason": self._desync_reason,
            "peer": self.peer_name,
            "address": self.address,
            "variant": session.variant.key if session is not None else self.chosen_variant,
            "ply": len(session.history) if session is not None else 0,
            "fen": position_to_fen(session.position) if session is not None else None,
            "position_hash": self._position_hash(),
            "chat": self.chat.history() if self.chat is not None else [],
        }
        filename = f"network_desync_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        logs_dir = paths.logs_dir(app.data_dir)
        logs_dir.mkdir(parents=True, exist_ok=True)
        path = logs_dir / filename
        try:
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            logger.warning("Не удалось сохранить лог рассинхрона: %s", exc)
            app.toast("Не удалось сохранить лог рассинхрона.", "error")
        else:
            app.toast(f"Лог сохранён: {filename}", "success")
        app.show_network()

    def _finish_game(self, app: "App") -> None:
        if self.phase == "finished" or self.session is None:
            return
        self.phase = "finished"
        self._clear_selection()
        self.anim = None
        self.pending_move = None
        self.pending_move_id = None
        self._blur_chat()
        self.chat_open = False
        if self.chat is not None:
            self.chat.set_enabled(False)
        self._save_network_chat_log(app)
        if self.offline_mode and app.settings.auto_save_on_exit:
            try:
                storage.save_game(self.session, app.last_finished_path)
                storage.clear_autosave(app.autosave_path)
            except OSError:
                logger.debug("Не удалось сохранить итог офлайн-партии", exc_info=True)
        outcome = self.session.outcome
        if outcome is not None:
            if outcome.winner is None:
                app.sound.play("move")
            elif outcome.winner == self.local_color:
                app.sound.play("win")
            else:
                app.sound.play("lose")
        self._refresh_legal()

    def _save_network_chat_log(self, app: "App") -> None:
        """Сохранить историю чата последней сетевой партии в JSON."""

        if self.chat is None or not self.chat.messages:
            return
        data = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "peer": self.peer_name,
            "variant": self.chosen_variant,
            "messages": self.chat.history(),
        }
        try:
            logs_dir = paths.logs_dir(app.data_dir)
            logs_dir.mkdir(parents=True, exist_ok=True)
            (logs_dir / "network_chat.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            logger.warning("Не удалось сохранить историю чата: %s", exc)

    def _request_leave(self, app: "App") -> None:
        if self.phase == "finished":
            app.show_network()
            return
        if self.offline_mode:
            app.show_network()
            return
        if self._disconnect_prompted:
            return
        app.open_modal(ConfirmModal(
            "Покинуть сетевую партию?",
            f"Соединение с {self.peer_name} будет закрыто. "
            "Если партия идёт, сопернику будет предложено завершить её или продолжить локально.",
            lambda a: a.show_network(),
            confirm_label="Покинуть", cancel_label="Остаться",
            icon="network", style="danger",
        ))

    def _confirm_resign(self, app: "App") -> None:
        if self.session is None or self.session.is_over or self.phase != "playing":
            return
        app.open_modal(ConfirmModal(
            "Сдаться?",
            f"Партия с {self.peer_name} завершится вашим поражением.",
            lambda a: self._resign(a),
            confirm_label="Сдаться", cancel_label="Продолжить игру",
            icon="flag", style="danger",
        ))

    def _resign(self, app: "App") -> None:
        if self.session is None or self.session.is_over or self.phase != "playing":
            return
        if self.online and not self.offline_mode:
            if not self._send(app, protocol.make_resign()):
                return
            self.session.resign(self.local_color)
        else:
            self.session.resign(self.session.turn)
        self._finish_game(app)

    def _handle_remote_chat(self, message: dict[str, Any], app: "App") -> None:
        if self.chat is None or not self.chat.enabled or self.phase != "playing":
            return
        sender = str(message.get("from") or self.peer_name)
        text = str(message.get("text", ""))
        try:
            chat_message = self.chat.receive(sender, text, message.get("ts"))
        except ChatError:
            return
        if self.chat_open:
            self.chat.mark_read()
            self._chat_needs_scroll = True
        self._chat_blink_start = time.monotonic()
        app.sound.play("chat")
        logger.debug("Получено сообщение чата от %s", chat_message.sender)

    # ------------------------------------------------------------------ цикл
    def update(self, dt: float, app: "App") -> None:
        if not self._active:
            return
        now = time.monotonic()
        if self.anim is not None and self.anim.finished(now):
            if self.anim.move.promoted:
                app.sound.play("king")
            self.anim = None
            self._refresh_legal()
        if self.online and not self._desync_handled:
            if self.phase != "finished" and now - self._last_ping_sent >= 5.0:
                self._last_ping_sent = now
                if not self._send(app, protocol.make_ping()):
                    return
            if (
                not self._disconnect_prompted
                and self.phase in (
                    "playing", "setup", "waiting_start", "confirm_start", "waiting_draw"
                )
                and now - self._last_peer_activity > protocol.INACTIVITY_TIMEOUT
            ):
                self._handle_connection_lost(
                    app, "Соперник не отвечает более 30 секунд."
                )

    # ------------------------------------------------------------------ отрисовка: вспомогательное
    def _outcome_presentation(self, outcome, palette):
        winner = outcome.winner
        if winner is None:
            title, icon, accent = "Ничья", "users", palette.teal
        elif winner == self.local_color:
            title, icon, accent = "Вы победили!", "crown", palette.accent
        else:
            title, icon, accent = f"Победил {self.peer_name}", "flag", palette.danger
        reason = outcome.reason
        if reason == "resign":
            resigner = opponent(winner) if winner is not None else self.session.turn
            text = "Вы сдались." if resigner == self.local_color else f"{self.peer_name} сдался."
        elif reason == "no_moves":
            if self.session.variant.is_podavki:
                winner_color = winner if winner is not None else self.session.turn
                if winner_color == self.local_color:
                    text = (
                        f"У {self.peer_name} не осталось допустимых ходов — "
                        "в поддавках побеждаете вы."
                    )
                else:
                    text = (
                        "У вас не осталось допустимых ходов — "
                        "в поддавках побеждает соперник."
                    )
            else:
                loser = self.session.turn
                text = (
                    "У вас не осталось допустимых ходов."
                    if loser == self.local_color
                    else f"У {self.peer_name} не осталось допустимых ходов."
                )
        elif reason == "repetition":
            text = "Позиция повторилась трижды — зафиксирована ничья."
        elif reason == "king_only":
            plies = self.session.variant.king_only_draw_plies // 2
            text = (
                f"{plies} ходов только дамками без взятий — зафиксирована ничья."
            )
        elif reason == "quiet_limit":
            text = "15 ходов каждой стороны без взятия — в поддавках зафиксирована ничья."
        else:
            text = "Партия завершена."
        return title, text, icon, accent

    def _card(self, surface, app, rect: pg.Rect) -> None:
        palette = app.palette
        draw_shadow(
            surface, rect, radius=22, offset=6,
            alpha_value=max(36, palette.shadow_alpha // 2),
        )
        rounded(
            surface, rect, palette.surface, radius=22, border=1,
            border_color=palette.border_soft,
        )

    # ------------------------------------------------------------------ отрисовка: настройка
    def _draw_setup_card(self, surface, app: "App", area: pg.Rect, now: float) -> None:
        palette, book = app.palette, app.fonts
        compact = area.height < 600
        width = min(680, area.width)
        height = min(area.height, 520 if compact else 560)
        card = pg.Rect(0, 0, width, height)
        card.midtop = (area.centerx, area.y + max(0, (area.height - height) // 3))
        self._card(surface, app, card)
        pad = 24 if compact else 30
        x = card.x + pad
        iw = card.width - pad * 2
        y = card.y + pad - 2
        book.text(
            surface, "СЕТЕВАЯ ПАРТИЯ", (x, y),
            family="body", size=10, color=palette.accent, bold=True,
        )
        peer_pill = f"Соперник: {self.peer_name}"
        pw = book.measure(peer_pill, family="body", size=10, bold=True)[0] + 24
        draw_pill(
            surface, book, palette, card.right - pad - pw, y - 6, peer_pill,
            bg=palette.teal_soft, fg=palette.teal, size=10, pad_x=10, pad_y=5,
        )
        y += 20
        book.text(
            surface, "Настройка партии", (x, y),
            family="display", size=28 if compact else 32,
            color=palette.text, bold=True,
        )
        y += 38 if compact else 43
        book.text(
            surface, f"Соединение с {self.peer_name} установлено · {self.address}",
            (x, y), family="body", size=12, color=palette.text_muted, max_width=iw,
        )
        y += 26 if compact else 32
        book.text(
            surface, "ВАРИАНТ ПРАВИЛ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 17
        gap = 8
        cols = 3
        chip_w = (iw - gap * (cols - 1)) // cols
        chip_h = 40 if compact else 44
        for index, key in enumerate(self.common_rules):
            variant = get_variant(key)
            row, col = divmod(index, cols)
            rect = pg.Rect(
                x + col * (chip_w + gap), y + row * (chip_h + gap),
                chip_w, chip_h,
            )
            active = key == self.chosen_variant
            draw_button(
                surface, book, palette, rect, variant.name,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=12 if compact else 13, bold=active, radius=11,
            )
            self.register_hit(f"setup.variant:{key}", rect)
        rows = (len(self.common_rules) + cols - 1) // cols
        y += rows * chip_h + max(0, rows - 1) * gap + (14 if compact else 18)
        book.text(
            surface, "ВАШ ЦВЕТ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 17
        color_gap = 8
        color_w = (iw - color_gap * 2) // 3
        for index, (color, label) in enumerate((
            (WHITE, "Белые"),
            (BLACK, "Чёрные"),
            ("random", "Случайно"),
        )):
            rect = pg.Rect(x + index * (color_w + color_gap), y, color_w, chip_h + 4)
            active = self.chosen_color == color
            draw_button(
                surface, book, palette, rect, label,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=12 if compact else 13, bold=active, radius=11,
            )
            self.register_hit(f"setup.color:{color}", rect)
        y += chip_h + 10
        if self._start_error:
            book.text(
                surface, self._start_error, (x, y),
                family="body", size=11, color=palette.danger, max_width=iw,
            )
        # Кнопки прижаты к низу.
        btn_h = 44 if compact else 48
        btn_y = card.bottom - pad - btn_h
        gap_two = 10
        primary_w = int((iw - gap_two) * 0.57)
        propose = pg.Rect(x, btn_y, primary_w, btn_h)
        leave = pg.Rect(propose.right + gap_two, btn_y, iw - primary_w - gap_two, btn_h)
        draw_button(
            surface, book, palette, propose, "Предложить партию", icon="play",
            style="primary", hovered=propose.collidepoint(app.mouse_pos),
            font_size=15, icon_size=19,
        )
        draw_button(
            surface, book, palette, leave, "Отключиться", icon="close",
            style="secondary", hovered=leave.collidepoint(app.mouse_pos),
            font_size=13, icon_size=16,
        )
        self.register_hit("setup.propose", propose)
        self.register_hit("leave", leave)

    def _draw_waiting_card(self, surface, app: "App", area: pg.Rect, now: float) -> None:
        palette, book = app.palette, app.fonts
        width = min(580, area.width)
        height = min(area.height, 340)
        card = pg.Rect(0, 0, width, height)
        card.midtop = (area.centerx, area.y + max(0, (area.height - height) // 3))
        self._card(surface, app, card)
        cx = card.centerx
        draw_spinner(
            surface, (cx, card.y + 72), 24, now * 3.0,
            palette.accent, palette.border_soft,
        )
        book.text(
            surface, "Ожидание соперника", (cx, card.y + 112),
            family="display", size=27, color=palette.text, bold=True, anchor="midtop",
        )
        if self.phase == "waiting_draw":
            text = (
                f"{self.peer_name} бросает жребий.\n\n"
                "Результат — ваш цвет в партии — появится автоматически."
            )
        elif self.initiator and self.awaiting_start_response:
            variant = get_variant(self.chosen_variant)
            if self.chosen_color == "random":
                choice_text = "случайный выбор стороны (жребий)"
            else:
                color_name = "белыми" if self.chosen_color == WHITE else "чёрными"
                choice_text = f"игру {color_name}"
            text = (
                f"Вы предложили вариант «{variant.name}» и {choice_text}.\n\n"
                f"Ожидаем подтверждения от {self.peer_name}…"
            )
        else:
            text = (
                f"{self.peer_name} выбирает вариант правил и цвет.\n\n"
                "Как только настройки будут предложены, вы сможете их подтвердить."
            )
        book.paragraph(
            surface, text, pg.Rect(card.x + 44, card.y + 160, card.width - 88, 110),
            size=13, color=palette.text_muted, align="center", line_gap=1.3,
        )
        leave = pg.Rect(cx - 120, card.bottom - 62, 240, 40)
        draw_button(
            surface, book, palette, leave, "Отключиться", icon="close",
            style="secondary", hovered=leave.collidepoint(app.mouse_pos),
            font_size=13, icon_size=16,
        )
        self.register_hit("leave", leave)

    def _draw_confirm_card(self, surface, app: "App", area: pg.Rect, now: float) -> None:
        palette, book = app.palette, app.fonts
        assert self.pending_request is not None
        variant_key, initiator_color = self.pending_request
        variant = get_variant(variant_key)
        width = min(640, area.width)
        height = min(area.height, 430)
        card = pg.Rect(0, 0, width, height)
        card.midtop = (area.centerx, area.y + max(0, (area.height - height) // 3))
        self._card(surface, app, card)
        x = card.x + 34
        iw = card.width - 68
        cx = card.centerx
        pg.draw.circle(surface, palette.accent_soft, (cx, card.y + 52), 26)
        draw_icon(surface, "network", (cx, card.y + 52), 28, palette.accent)
        book.text(
            surface, f"{self.peer_name} предлагает партию", (cx, card.y + 90),
            family="display", size=25 if card.height < 500 else 28,
            color=palette.text, bold=True, anchor="midtop", max_width=iw,
        )
        # Карточка выбранного варианта.
        variant_rect = pg.Rect(x, card.y + 138, iw, 86)
        rounded(
            surface, variant_rect, palette.surface_alt, radius=14,
            border=1, border_color=palette.border_soft,
        )
        book.text(
            surface, "ВАРИАНТ ПРАВИЛ", (x + 16, variant_rect.y + 12),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        book.text(
            surface, variant.name, (x + 16, variant_rect.y + 28),
            family="display", size=20, color=palette.text, bold=True, max_width=iw - 32,
        )
        book.text(
            surface, variant.tagline, (x + 16, variant_rect.y + 56),
            family="body", size=11, color=palette.text_muted, max_width=iw - 32,
        )
        if initiator_color == "random":
            color_line = (
                f"{self.peer_name} выбрал «Случайно»: жребий определит, "
                "кто играет белыми."
            )
            note = "Подтвердите — после этого жребий определит цвет, и партия начнётся."
        else:
            color_line = (
                f"{self.peer_name} играет белыми, вы — чёрными."
                if initiator_color == WHITE
                else f"{self.peer_name} играет чёрными, вы — белыми."
            )
            note = (
                "Подтвердите распределение или выберите игру за противоположную сторону "
                "(тогда стороны поменяются)."
            )
        book.text(
            surface, color_line, (x, variant_rect.bottom + 16),
            family="body", size=14, color=palette.text, bold=True, max_width=iw,
        )
        book.text(
            surface, note, (x, variant_rect.bottom + 42), family="body", size=12,
            color=palette.text_muted, max_width=iw,
        )
        btn_h = 44
        btn_y = card.bottom - 28 - btn_h
        gap = 8
        btn_w = (iw - gap * 2) // 3
        decline = pg.Rect(x, btn_y, btn_w, btn_h)
        swap = pg.Rect(decline.right + gap, btn_y, btn_w, btn_h)
        accept = pg.Rect(swap.right + gap, btn_y, iw - btn_w * 2 - gap * 2, btn_h)
        can_swap = initiator_color != "random"
        draw_button(
            surface, book, palette, decline, "Отклонить",
            style="secondary", hovered=decline.collidepoint(app.mouse_pos),
            font_size=13,
        )
        draw_button(
            surface, book, palette, swap, "За противоположную",
            style="secondary", enabled=can_swap,
            hovered=can_swap and swap.collidepoint(app.mouse_pos),
            font_size=11 if can_swap else 11,
        )
        draw_button(
            surface, book, palette, accept, "Подтвердить", icon="check",
            style="primary", hovered=accept.collidepoint(app.mouse_pos),
            font_size=13, icon_size=16,
        )
        self.register_hit("confirm.decline", decline)
        if can_swap:
            self.register_hit("confirm.swap", swap)
        self.register_hit("confirm.accept", accept)

    # ------------------------------------------------------------------ отрисовка: партия
    def _draw_status_card(
        self, surface, app: "App", rect: pg.Rect, compact: bool
    ) -> None:
        palette, book = app.palette, app.fonts
        pad = 14
        draw_shadow(
            surface, rect, radius=18, offset=5,
            alpha_value=max(28, palette.shadow_alpha // 2),
        )
        rounded(
            surface, rect, palette.surface, radius=18, border=1,
            border_color=palette.border_soft,
        )
        x = rect.x + pad
        iw = rect.width - pad * 2
        y = rect.y + pad - 1
        label = "ЛОКАЛЬНОЕ ПРОДОЛЖЕНИЕ" if self.offline_mode else "СЕТЕВАЯ ПАРТИЯ"
        label_color = palette.text_faint if self.offline_mode else palette.accent
        book.text(
            surface, label, (x, y), family="body", size=9, color=label_color, bold=True,
        )
        y += 15
        book.text(
            surface, self.peer_name, (x, y), family="display", size=18 if compact else 20,
            color=palette.text, bold=True, max_width=iw - 80,
        )
        dot_color = palette.teal if self.online else palette.text_faint
        pg.draw.circle(surface, dot_color, (rect.right - pad - 6, y + 12), 5)
        y += 25
        book.text(
            surface, self.address if self.online else "соперник отключён",
            (x, y), family="body", size=11, color=palette.text_muted, max_width=iw,
        )
        y += 18
        local_name = (
            self.session.players[self.local_color].name
            if self.session is not None
            else (app.network_node.name if app.network_node is not None else "Вы")
        )
        book.text(
            surface, f"Вы играете: {color_word(self.local_color)} · {local_name}",
            (x, y), family="body", size=11, color=palette.accent, bold=True,
            max_width=iw,
        )
        y += 18
        if self.phase == "finished":
            status = "Партия завершена."
            status_color = palette.text
        elif self.offline_mode:
            turn_name = "белые" if self.session.turn == WHITE else "чёрные"
            status = f"Офлайн-режим. Ходят {turn_name}."
            status_color = palette.accent
        elif self.pending_move is not None:
            status = f"Ход {self.pending_move.notation()} отправлен. Ждём подтверждения…"
            status_color = palette.accent
        elif self._my_turn:
            status = "Ваш ход."
            status_color = palette.accent
        else:
            status = "Ход соперника."
            status_color = palette.text_muted
        book.text(
            surface, status, (x, y), family="body", size=12, color=status_color,
            bold=True, max_width=iw,
        )
        if self.phase == "playing" and not self.offline_mode and self.pending_move is not None:
            book.text(
                surface, self.pending_move.notation(), (x, y + 17),
                family="mono", size=11, color=palette.text_muted, max_width=iw,
            )

    def _draw_result_card(self, surface, app: "App", rect: pg.Rect) -> None:
        palette, book = app.palette, app.fonts
        outcome = self.session.outcome if self.session is not None else None
        self._card(surface, app, rect)
        if outcome is None:
            return
        title, text, icon, accent = self._outcome_presentation(outcome, palette)
        x = rect.x + 18
        iw = rect.width - 36
        cx = rect.centerx
        pg.draw.circle(surface, mix(palette.surface, accent, 0.14), (cx, rect.y + 50), 27)
        draw_icon(surface, icon, (cx, rect.y + 50), 28, accent)
        book.text(
            surface, title, (cx, rect.y + 86),
            family="display", size=22 if rect.height < 320 else 26,
            color=palette.text, bold=True, anchor="midtop", max_width=iw,
        )
        book.paragraph(
            surface, text, pg.Rect(x, rect.y + 126, iw, 92),
            size=12 if rect.height < 320 else 13, color=palette.text_muted,
            align="center", line_gap=1.3,
        )
        # Мини-итог по материалу.
        book.text(
            surface, f"Ходов в партии: {len(self.session.history)}",
            (cx, rect.bottom - 106), family="body", size=10,
            color=palette.text_faint, anchor="midtop",
        )
        btn_h = 38 if rect.height < 350 else 42
        btn_y = rect.bottom - 18 - btn_h
        gap = 8
        half = (iw - gap) // 2
        network_btn = pg.Rect(x, btn_y, half, btn_h)
        menu_btn = pg.Rect(network_btn.right + gap, btn_y, iw - half - gap, btn_h)
        draw_button(
            surface, book, palette, network_btn, "В сетевую игру", icon="network",
            style="primary", hovered=network_btn.collidepoint(app.mouse_pos),
            font_size=12, icon_size=16,
        )
        draw_button(
            surface, book, palette, menu_btn, "В меню", icon="home",
            style="secondary", hovered=menu_btn.collidepoint(app.mouse_pos),
            font_size=12, icon_size=16,
        )
        self.register_hit("finished.network", network_btn)
        self.register_hit("finished.menu", menu_btn)

    def _draw_offline_note(self, surface, app: "App", rect: pg.Rect) -> None:
        palette, book = app.palette, app.fonts
        rounded(
            surface, rect, palette.surface, radius=16, border=1,
            border_color=palette.border_soft,
        )
        book.text(
            surface, "ЛОКАЛЬНОЕ ПРОДОЛЖЕНИЕ", (rect.x + 14, rect.y + 13),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        book.paragraph(
            surface,
            "Соперник отключился. Партия продолжается без сети: ходы доступны за обе "
            "стороны. Чат недоступен.",
            pg.Rect(rect.x + 14, rect.y + 32, rect.width - 28, rect.height - 44),
            size=12, color=palette.text_muted, line_gap=1.28,
        )

    def _draw_chat_collapsed(self, surface, app: "App", rect: pg.Rect, now: float) -> None:
        palette, book = app.palette, app.fonts
        assert self.chat is not None
        unread = self.chat.unread
        fill = palette.surface_high if unread else palette.surface
        border = mix(palette.surface_high, palette.accent, 0.45) if unread else palette.border_soft
        rounded(surface, rect, fill, radius=16, border=2 if unread else 1, border_color=border)
        cy = rect.centery
        draw_icon(surface, "chat", (rect.x + 26, cy), 21, palette.accent if unread else palette.text_muted)
        book.text(
            surface, f"Чат с {self.peer_name}", (rect.x + 46, cy),
            family="body", size=13, color=palette.text, bold=True, anchor="midleft",
            max_width=rect.width - 190,
        )
        if unread:
            pulse = 0.5 + 0.5 * math.sin(now * 5.0)
            badge_bg = mix(palette.accent, palette.accent_soft, pulse)
            badge = pg.Rect(rect.right - 92, cy - 11, 28, 22)
            rounded(surface, badge, badge_bg, radius=11)
            book.text(
                surface, f"{unread}", badge.center,
                family="body", size=11, color=palette.accent_text, bold=True,
                anchor="center",
            )
            book.text(
                surface, "новое", (rect.right - 12, cy),
                family="body", size=10, color=palette.accent, anchor="midright",
            )
        else:
            book.text(
                surface, "Открыть", (rect.right - 14, cy),
                family="body", size=11, color=palette.text_muted, anchor="midright",
            )
        self.register_hit("chat.toggle", rect)

    def _handle_chat_click(self, action: str, app: "App") -> None:
        self.on_action(action, app)

    def _draw_chat_expanded(
        self, surface, app: "App", rect: pg.Rect, compact: bool, now: float
    ) -> None:
        palette, book = app.palette, app.fonts
        assert self.chat is not None
        self._chat_rect = rect
        rounded(surface, rect, palette.surface, radius=16, border=1, border_color=palette.border_soft)
        pad = 12
        x = rect.x + pad
        iw = rect.width - pad * 2
        header_h = 22
        book.text(
            surface, "ЧАТ", (x, rect.y + pad),
            family="body", size=10, color=palette.accent, bold=True,
        )
        book.text(
            surface, f"с {self.peer_name}", (x + 34, rect.y + pad),
            family="body", size=10, color=palette.text_faint, bold=True,
            max_width=iw - 120,
        )
        collapse = pg.Rect(rect.right - pad - 80, rect.y + pad - 5, 80, 25)
        draw_button(
            surface, book, palette, collapse, "Свернуть",
            style="ghost", hovered=collapse.collidepoint(app.mouse_pos),
            font_size=10, icon_size=12, radius=8,
        )
        self.register_hit("chat.toggle", collapse)
        input_h = 38 if compact else 42
        input_y = rect.bottom - pad - input_h
        messages_rect = pg.Rect(
            x, rect.y + pad + header_h, iw, max(30, input_y - 8 - rect.y - pad - header_h)
        )
        self._chat_inner = messages_rect
        line_size = 12 if compact else 13
        line_h = max(16, int(book.font("body", line_size).get_linesize() * 1.3))
        blocks = []
        total = 0
        for message in self.chat.messages:
            lines = book.wrapped(message.text, iw - 4, family="body", size=line_size) or [""]
            blocks.append((total, message, lines))
            total += 14 + len(lines) * line_h + 8
        self._chat_max_scroll = max(0, total - messages_rect.height)
        if self._chat_needs_scroll:
            self.chat_scroll = self._chat_max_scroll
            self._chat_needs_scroll = False
        if self._chat_max_scroll == 0:
            self.chat_scroll = 0
        self.chat_scroll = max(0, min(self._chat_max_scroll, self.chat_scroll))
        old_clip = surface.get_clip()
        surface.set_clip(messages_rect)
        for block_y, message, lines in blocks:
            sy = messages_rect.y + block_y - self.chat_scroll
            block_h = 14 + len(lines) * line_h
            if sy > messages_rect.bottom or sy + block_h < messages_rect.y:
                continue
            label_color = palette.accent if message.local else palette.teal
            label = "Вы" if message.local else message.sender
            try:
                stamp = datetime.fromtimestamp(message.ts).strftime("%H:%M")
            except (OverflowError, OSError, ValueError):
                stamp = ""
            book.text(
                surface, label, (messages_rect.x, sy),
                family="body", size=9, color=label_color, bold=True,
            )
            if stamp:
                book.text(
                    surface, stamp, (messages_rect.right - 2, sy),
                    family="body", size=9, color=palette.text_faint, anchor="topright",
                )
            yy = sy + 14
            body_color = palette.text if message.local else palette.text_muted
            for line in lines:
                book.text(
                    surface, line, (messages_rect.x, yy),
                    family="body", size=line_size, color=body_color,
                )
                yy += line_h
        surface.set_clip(old_clip)
        if self._chat_max_scroll > 0:
            track = pg.Rect(messages_rect.right - 1, messages_rect.y, 3, messages_rect.height)
            rounded(surface, track, palette.border, radius=2)
            thumb_h = max(20, int(messages_rect.height * messages_rect.height / max(messages_rect.height, total)))
            thumb_y = messages_rect.y + int(
                (messages_rect.height - thumb_h) * (self.chat_scroll / self._chat_max_scroll)
            )
            rounded(surface, pg.Rect(track.x, thumb_y, 3, thumb_h), palette.accent, radius=2)
        if not self.chat.messages:
            book.text(
                surface, "Сообщений пока нет. Напишите первым!", (messages_rect.centerx, messages_rect.centery),
                family="body", size=11, color=palette.text_faint, anchor="center",
                max_width=messages_rect.width - 20,
            )
        # Поле ввода и кнопка отправки.
        send_w = 40 if compact else 44
        field = pg.Rect(x, input_y, iw - send_w - 8, input_h)
        self._chat_input_rect = field
        rounded(
            surface, field,
            palette.surface_high if self.chat_focused else palette.surface_alt,
            radius=10, border=2 if self.chat_focused else 1,
            border_color=palette.accent if self.chat_focused else palette.border,
        )
        placeholder = "Сообщение…"
        if self.chat_input:
            shown = _copy_tail(book, self.chat_input, field.width - 20, 13 if compact else 14)
            color = palette.text
        else:
            shown = placeholder
            color = palette.text_faint
        book.text(
            surface, shown, (field.x + 10, field.centery),
            family="body", size=13 if compact else 14, color=color, anchor="midleft",
        )
        if self.chat_focused and (now % 1.0) < 0.55:
            cursor_x = field.x + 10 + book.measure(shown, family="body", size=13 if compact else 14)[0] + 2
            if cursor_x < field.right - 8:
                pg.draw.line(
                    surface, palette.accent, (cursor_x, field.centery - 10),
                    (cursor_x, field.centery + 10), 2,
                )
        self.register_hit("chat.focus", field)
        send = pg.Rect(field.right + 8, input_y, send_w, input_h)
        has_text = bool(self.chat_input.strip())
        draw_button(
            surface, book, palette, send, "", icon="send",
            style="primary" if has_text else "secondary", enabled=has_text,
            hovered=has_text and send.collidepoint(app.mouse_pos),
            icon_size=18, radius=10,
        )
        self.register_hit("chat.send", send)
        if self.chat_focused:
            try:
                pg.key.set_text_input_rect(field)
            except (AttributeError, pg.error):
                pass

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        compact = height < 720
        now = time.monotonic()
        bar_h = draw_top_bar(surface, app, self, show_back=True, title="Сетевая игра")
        margin_x = _clamp(width * 0.025, 16, 32)
        top = bar_h + _clamp(height * 0.022, 13, 22)
        bottom = height - _clamp(height * 0.025, 14, 22)
        area = pg.Rect(margin_x, top, width - margin_x * 2, bottom - top)
        if self.phase in ("setup", "waiting_start", "confirm_start", "waiting_draw"):
            self._geometry = None
            self._chat_rect = None
            if self.phase == "setup":
                self._draw_setup_card(surface, app, area, now)
            elif self.phase in ("waiting_start", "waiting_draw"):
                self._draw_waiting_card(surface, app, area, now)
            else:
                self._draw_confirm_card(surface, app, area, now)
            return
        if self.session is None:
            self._draw_waiting_card(surface, app, area, now)
            return
        # ----- доска -----
        sidebar_w = _clamp(width * 0.32, 300, 390)
        gutter = _clamp(width * 0.022, 16, 24)
        board_area = pg.Rect(
            margin_x, top, width - margin_x * 2 - sidebar_w - gutter, area.height
        )
        flipped = (self.local_color == BLACK) != bool(app.settings.flip_board)
        geom = make_geometry(
            board_area, flipped=flipped,
            show_coords=app.settings.show_coordinates,
        )
        self._geometry = geom
        sidebar_x = width - margin_x - sidebar_w
        destinations: list[tuple[Coord, bool]] = []
        if self.selected is not None and self._interactive:
            dest_map: dict[Coord, bool] = {}
            for move in self._selection_moves:
                dest_map[move.end] = dest_map.get(move.end, False) or move.is_capture
            destinations = list(dest_map.items())
        app.renderer.draw(
            surface, book, palette, geom, self.session.position,
            animation=self.anim, now=now,
            selected=self.selected if self._interactive else None,
            destinations=destinations if self._interactive else [],
            capture_origins=self._capture_origins if self._interactive else (),
            last_move=self.last_move,
            show_hints=app.settings.show_hints and self._interactive,
            piece_style=app.settings.pieces_style,
        )
        # ----- боковая панель -----
        status_h = 122 if compact else 140
        status_rect = pg.Rect(sidebar_x, top, sidebar_w, status_h)
        self._draw_status_card(surface, app, status_rect, compact)
        action_y = status_rect.bottom + (8 if compact else 10)
        if self.phase == "finished":
            result_rect = pg.Rect(sidebar_x, action_y, sidebar_w, bottom - action_y)
            self._draw_result_card(surface, app, result_rect)
            self._chat_rect = None
            return
        action_h = 36 if compact else 40
        gap = 8
        half = (sidebar_w - gap) // 2
        resign_rect = pg.Rect(sidebar_x, action_y, half, action_h)
        leave_rect = pg.Rect(resign_rect.right + gap, action_y, sidebar_w - half - gap, action_h)
        session_over = self.session.is_over
        draw_button(
            surface, book, palette, resign_rect, "Сдаться", icon="flag",
            style="danger", enabled=not session_over,
            hovered=not session_over and resign_rect.collidepoint(app.mouse_pos),
            font_size=12, icon_size=15,
        )
        draw_button(
            surface, book, palette, leave_rect, "Покинуть", icon="close",
            style="secondary", hovered=leave_rect.collidepoint(app.mouse_pos),
            font_size=12, icon_size=15,
        )
        if not session_over:
            self.register_hit("resign", resign_rect)
        self.register_hit("leave", leave_rect)
        remaining_top = action_y + action_h + (8 if compact else 10)
        remaining = pg.Rect(sidebar_x, remaining_top, sidebar_w, bottom - remaining_top)
        if self.offline_mode:
            self._chat_rect = None
            if remaining.height >= 50:
                self._draw_offline_note(surface, app, remaining)
            return
        if self.chat_open:
            self._draw_chat_expanded(surface, app, remaining, compact, now)
        else:
            collapsed_h = 44 if compact else 48
            bar_rect = pg.Rect(sidebar_x, remaining_top, sidebar_w, collapsed_h)
            self._chat_rect = bar_rect
            self._draw_chat_collapsed(surface, app, bar_rect, now)
            if remaining.height > collapsed_h + 34:
                book.paragraph(
                    surface,
                    "Чат с соперником доступен во время партии. "
                    "Новые сообщения подсвечиваются и сопровождаются звуком.",
                    pg.Rect(sidebar_x + 6, bar_rect.bottom + 10, sidebar_w - 12, 44),
                    size=11, color=palette.text_faint, line_gap=1.25,
                )
