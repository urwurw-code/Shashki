"""Приветственный экран первого запуска: ввод имени игрока."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from ..names import DEFAULT_PLAYER_NAME, validate_player_name
from .base import Scene
from .text_input import clean_typed_text, draw_text_field
from .topbar import draw_top_bar
from .widgets import draw_button, draw_shadow, paint_background, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class WelcomeScene(Scene):
    """Первый запуск: предложить имя; «Пропустить» оставляет «Игрок»."""

    def __init__(self) -> None:
        super().__init__()
        self.value = ""
        self.focused = True
        self.error = ""
        self._field: pg.Rect | None = None
        self._active = False
        self._started_text_input = False

    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self.value = ""
        self.focused = True
        self.error = ""
        self._start_text_input()

    def _start_text_input(self) -> None:
        try:
            pg.key.start_text_input()
            self._started_text_input = True
            if self._field is not None:
                try:
                    pg.key.set_text_input_rect(self._field)
                except (AttributeError, pg.error):
                    pass
        except (AttributeError, pg.error):
            pass

    def exit(self, app: "App") -> None:
        self._active = False
        try:
            pg.key.stop_text_input()
        except (AttributeError, pg.error):
            pass

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.focused:
            cleaned = clean_typed_text(event.text)
            if cleaned:
                self.value = (self.value + cleaned)[:48]
                self.error = ""
            return
        if event.type == pg.KEYDOWN and self.focused:
            if event.key == pg.K_BACKSPACE:
                self.value = self.value[:-1]
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self._submit(app)
            elif event.key == pg.K_ESCAPE:
                self.focused = False
                try:
                    pg.key.stop_text_input()
                except (AttributeError, pg.error):
                    pass
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    self.value = (self.value + clean_typed_text(pg.key.get_clipboard() or ""))[:48]
                except (AttributeError, pg.error):
                    pass
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)
            return

    def _submit(self, app: "App") -> None:
        try:
            chosen = validate_player_name(self.value)
        except ValueError as exc:
            self.error = str(exc)
            return
        app.finish_welcome(chosen, skipped=False)

    def on_action(self, action: str, app: "App") -> None:
        if action == "name":
            self.focused = True
            self._start_text_input()
        elif action == "start":
            self._submit(app)
        elif action == "skip":
            app.finish_welcome(None, skipped=True)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        compact = height < 720
        now = time.monotonic()
        bar_h = draw_top_bar(
            surface, app, self, show_back=False, right=(), title=None, muted_brand=True
        )
        card_w = min(660, width - 48)
        card_h = min(height - bar_h - 44, 450 if compact else 480)
        card = pg.Rect(0, 0, card_w, card_h)
        card.centerx = width // 2
        card.top = bar_h + max(16, (height - bar_h - card_h) // 2)
        draw_shadow(
            surface, card, radius=24, offset=8,
            alpha_value=palette.shadow_alpha + 8,
        )
        rounded(
            surface, card, palette.surface, radius=24, border=1,
            border_color=palette.border_soft,
        )
        x = card.x + 38
        iw = card.width - 76
        y = card.y + 34
        book.text(
            surface, "ПЕРВЫЙ ЗАПУСК", (x, y),
            family="body", size=10, color=palette.accent, bold=True,
        )
        y += 24
        book.text(
            surface, "Добро пожаловать в «Шашки»!", (x, y),
            family="display", size=28 if compact else 33,
            color=palette.text, bold=True, max_width=iw,
        )
        y += 48 if compact else 57
        book.paragraph(
            surface,
            "Представьтесь — имя появится в статусной строке партии, в чате и "
            "в сохранённых играх. Можно пропустить: тогда вы будете «Игрок».",
            pg.Rect(x, y, iw, 70),
            size=13 if compact else 14, color=palette.text_muted, line_gap=1.32,
        )
        y += 78 if compact else 88
        book.text(
            surface, "ИМЯ ИГРОКА", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 16
        field_h = 44 if compact else 48
        field = pg.Rect(x, y, iw, field_h)
        self._field = field
        draw_text_field(
            surface, book, palette, field, self.value, DEFAULT_PLAYER_NAME,
            focused=self.focused, now=now, font_size=15 if compact else 16,
        )
        self.register_hit("name", field)
        y += field_h + 8
        book.text(
            surface, "1–32 символа: буквы, цифры, пробел, «_» и «-».",
            (x, y), family="body", size=11, color=palette.text_faint, max_width=iw,
        )
        if self.error:
            y += 20
            book.text(
                surface, self.error, (x, y),
                family="body", size=12, color=palette.danger, max_width=iw,
            )
        btn_h = 46 if compact else 50
        btn_y = card.bottom - 34 - btn_h
        primary_w = min(260, int(iw * 0.56))
        start_rect = pg.Rect(x, btn_y, primary_w, btn_h)
        skip_rect = pg.Rect(start_rect.right + 12, btn_y, iw - primary_w - 12, btn_h)
        draw_button(
            surface, book, palette, start_rect, "Начать", icon="check",
            style="primary", hovered=start_rect.collidepoint(app.mouse_pos),
            font_size=15, icon_size=18,
        )
        draw_button(
            surface, book, palette, skip_rect, "Пропустить", icon="chevron_right",
            style="secondary", hovered=skip_rect.collidepoint(app.mouse_pos),
            font_size=14, icon_size=17,
        )
        self.register_hit("start", start_rect)
        self.register_hit("skip", skip_rect)
        if self.focused:
            try:
                pg.key.set_text_input_rect(field)
            except (AttributeError, pg.error):
                pass
