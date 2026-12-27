"""Обновлённое окно настроек: имя игрока, тема, 5 вариантов, переключатели."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from ..engine import VARIANT_LIST, get_variant
from ..names import validate_player_name
from .base import Modal
from .modals import _present_modal
from .text_input import clean_typed_text, draw_text_field
from .widgets import draw_button, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class SettingsModal(Modal):
    """Настройки с полем «Имя игрока» и кнопкой «Сохранить»."""

    TOGGLES: tuple[tuple[str, str], ...] = (
        ("show_hints", "Подсказки ходов"),
        ("animations", "Анимации"),
        ("show_coordinates", "Координаты"),
        ("sound", "Звук"),
        ("flip_board", "Поворот доски"),
        ("timers", "Таймеры"),
        ("trainer", "Тренер"),
        ("auto_save_on_exit", "Автосохранение"),
    )

    def __init__(self) -> None:
        super().__init__()
        self.name_text: str | None = None
        self.name_focus = False
        self.name_error = ""
        self.name_saved = False
        self._name_rect: pg.Rect | None = None
        self._typing_started = False

    # ------------------------------------------------------------------ ввод имени
    def _start_typing(self) -> None:
        self.name_focus = True
        try:
            pg.key.start_text_input()
            self._typing_started = True
            if self._name_rect is not None:
                try:
                    pg.key.set_text_input_rect(self._name_rect)
                except (AttributeError, pg.error):
                    pass
        except (AttributeError, pg.error):
            pass

    def _stop_typing(self) -> None:
        self.name_focus = False
        if self._typing_started:
            try:
                pg.key.stop_text_input()
            except (AttributeError, pg.error):
                pass
            self._typing_started = False

    def close(self, app: "App") -> None:
        self._stop_typing()
        super().close(app)

    def _append(self, text: str) -> None:
        if self.name_text is None:
            return
        cleaned = clean_typed_text(text)
        if cleaned:
            self.name_text = (self.name_text + cleaned)[:48]
            self.name_error = ""
            self.name_saved = False

    def _save_name(self, app: "App") -> bool:
        try:
            value = validate_player_name(self.name_text or "")
        except ValueError as exc:
            self.name_error = str(exc)
            self.name_saved = False
            return False
        self.name_text = value
        self.name_error = ""
        app.update_setting("player_name", value)
        self.name_saved = True
        self._stop_typing()
        app.toast("Имя игрока сохранено.", "success")
        return True

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.name_focus:
            self._append(event.text)
            return
        if event.type == pg.KEYDOWN and self.name_focus:
            if event.key == pg.K_BACKSPACE and self.name_text is not None:
                self.name_text = self.name_text[:-1]
                self.name_error = ""
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self._save_name(app)
            elif event.key == pg.K_ESCAPE:
                self._stop_typing()
            elif event.key == pg.K_TAB:
                self._stop_typing()
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    self._append(pg.key.get_clipboard() or "")
                except (AttributeError, pg.error):
                    pass
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1 and self.name_focus:
            action = self.hit_action(event.pos)
            if action not in ("settings.name.save", "settings.name.focus"):
                self._stop_typing()
        super().handle_event(event, app)

    def on_action(self, action: str, app: "App") -> None:
        settings = app.settings
        if action.startswith("settings.theme:"):
            app.update_setting("theme", action.split(":", 1)[1])
        elif action.startswith("settings.variant:"):
            app.update_setting("variant", action.split(":", 1)[1])
        elif action.startswith("settings.toggle:"):
            field = action.split(":", 1)[1]
            if field in {name for name, _ in self.TOGGLES}:
                app.update_setting(field, not bool(getattr(settings, field)))
        elif action == "settings.name.focus":
            self._start_typing()
        elif action == "settings.name.save":
            self._save_name(app)
        elif action in ("close",):
            self.close(app)

    def on_enter(self, app: "App") -> None:
        if self.name_focus:
            self._save_name(app)
        else:
            self.close(app)

    def on_escape(self, app: "App") -> None:
        if self.name_focus:
            self._stop_typing()
        else:
            self.close(app)

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        settings = app.settings
        screen_h = surface.get_height()
        compact = screen_h < 760
        card = _present_modal(self, surface, app, 700, 584 if compact else 650)
        now = time.monotonic()
        if self.name_text is None:
            self.name_text = settings.player_name
        x = card.x + 24
        cw = card.width - 48
        # Заголовок слева и поле имени справа — экономим высоту на малых окнах.
        book.text(
            surface, "Настройки", (x, card.y + 13),
            family="display", size=25 if compact else 28,
            color=palette.text, bold=True,
        )
        book.text(
            surface, "Изменения применяются сразу.",
            (x, card.y + 43 if compact else card.y + 48),
            family="body", size=11 if compact else 12, color=palette.text_muted,
        )
        field_w = 240 if compact else 265
        save_w = 86 if compact else 92
        name_x = card.right - 24 - save_w - 8 - field_w
        book.text(
            surface, "ИМЯ ИГРОКА", (name_x, card.y + 12),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        name_rect = pg.Rect(name_x, card.y + 28, field_w, 36 if compact else 38)
        self._name_rect = name_rect
        draw_text_field(
            surface, book, palette, name_rect, self.name_text or "",
            "Игрок", focused=self.name_focus, now=now,
            font_size=13 if compact else 14,
        )
        self.register_hit("settings.name.focus", name_rect)
        save_rect = pg.Rect(name_rect.right + 8, name_rect.y, save_w, name_rect.height)
        draw_button(
            surface, book, palette, save_rect, "Сохранить",
            style="primary", hovered=save_rect.collidepoint(app.mouse_pos),
            font_size=11 if compact else 12,
        )
        self.register_hit("settings.name.save", save_rect)
        if self.name_error:
            book.text(
                surface, self.name_error, (name_x, name_rect.bottom + 3),
                family="body", size=10, color=palette.danger, max_width=field_w + save_w + 8,
            )
        elif self.name_saved:
            book.text(
                surface, "Сохранено", (name_x, name_rect.bottom + 3),
                family="body", size=10, color=palette.teal,
            )
        y = card.y + (74 if compact else 82)

        # --- тема ---
        book.text(
            surface, "ТЕМА ОФОРМЛЕНИЯ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 15
        theme_w = (cw - 10) // 2
        theme_h = 32 if compact else 38
        for index, (key, label, icon) in enumerate(
            (("dark", "Тёмная", "moon"), ("light", "Светлая", "sun"))
        ):
            rect = pg.Rect(x + index * (theme_w + 10), y, theme_w, theme_h)
            active = settings.theme == key
            draw_button(
                surface, book, palette, rect, label, icon=icon,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=13 if compact else 14, bold=active, radius=11,
            )
            self.register_hit(f"settings.theme:{key}", rect)
        y += theme_h + (5 if compact else 8)
        pg.draw.line(surface, palette.border_soft, (x, y), (x + cw, y), 1)
        y += 7 if compact else 10

        # --- вариант правил ---
        book.text(
            surface, "ВАРИАНТ ПРАВИЛ ДЛЯ НОВЫХ ПАРТИЙ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 15
        var_gap = 5
        var_w = (cw - var_gap * (len(VARIANT_LIST) - 1)) // len(VARIANT_LIST)
        var_h = 32 if compact else 38
        for index, variant in enumerate(VARIANT_LIST):
            rect = pg.Rect(x + index * (var_w + var_gap), y, var_w, var_h)
            active = settings.variant == variant.key
            draw_button(
                surface, book, palette, rect, variant.short_name,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=11 if compact else 12, bold=active, radius=10,
            )
            self.register_hit(f"settings.variant:{variant.key}", rect)
        y += var_h + (4 if compact else 7)
        selected = get_variant(settings.variant)
        book.text(
            surface, f"{selected.name}: {selected.tagline.lower()}.",
            (x, y), family="body", size=11 if compact else 12,
            color=palette.text_muted, max_width=cw,
        )
        y += 19 if compact else 24
        pg.draw.line(surface, palette.border_soft, (x, y), (x + cw, y), 1)
        y += 7 if compact else 10

        # --- переключатели ---
        book.text(
            surface, "ОТОБРАЖЕНИЕ, ЗВУК И АВТОСОХРАНЕНИЕ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 15
        gap = 10
        row_w = (cw - gap) // 2
        row_h = 33 if compact else 38
        row_gap = 6 if compact else 8
        for index, (field, label) in enumerate(self.TOGGLES):
            col = index % 2
            row = index // 2
            rect = pg.Rect(x + col * (row_w + gap), y + row * (row_h + row_gap), row_w, row_h)
            hovered = rect.collidepoint(app.mouse_pos)
            rounded(
                surface, rect, palette.surface_high if hovered else palette.surface_alt,
                radius=10, border=1, border_color=palette.border_soft,
            )
            book.text(
                surface, label, (rect.x + 12, rect.centery),
                family="body", size=12 if compact else 13, color=palette.text,
                anchor="midleft", max_width=rect.width - 64,
            )
            on = bool(getattr(settings, field))
            sw = pg.Rect(rect.right - 48, rect.centery - 10, 36, 20)
            rounded(
                surface, sw, palette.accent if on else palette.surface_high,
                radius=10, border=0 if on else 1, border_color=palette.border,
            )
            knob_x = sw.right - 10 if on else sw.x + 10
            pg.draw.circle(
                surface, palette.accent_text if on else palette.text_muted,
                (knob_x, sw.centery), 6,
            )
            self.register_hit(f"settings.toggle:{field}", rect)
        rows = (len(self.TOGGLES) + 1) // 2
        y += rows * row_h + (rows - 1) * row_gap

        done = pg.Rect(card.right - 24 - 180, card.bottom - 20 - 40, 180, 40)
        draw_button(
            surface, book, palette, done, "Готово", style="primary",
            hovered=done.collidepoint(app.mouse_pos), font_size=15,
        )
        self.register_hit("close", done)
        if self.name_focus:
            try:
                pg.key.set_text_input_rect(name_rect)
            except (AttributeError, pg.error):
                pass


__all__ = ["SettingsModal"]
