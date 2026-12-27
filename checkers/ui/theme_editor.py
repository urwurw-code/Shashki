"""Редактор пользовательских цветовых тем с живым превью."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pygame as pg

from ..engine import BLACK, WHITE, Piece
from ..storage import atomic_write_text
from .board_view import BoardRenderer
from .base import Modal
from .modals import _present_modal
from .text_input import clean_typed_text, draw_text_field
from .themes import (
    COLOR_FIELDS,
    Theme,
    parse_hex,
    to_hex,
    validate_theme_data,
)
from .widgets import draw_button, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

_COLOR_LABELS: dict[str, str] = {
    "bg": "Фон окна", "surface": "Панели", "surface_alt": "Панели (альт.)",
    "text": "Основной текст", "text_muted": "Второстепенный текст",
    "accent": "Акцент", "accent_text": "Текст на акценте",
    "success": "Успех", "warning": "Предупреждение", "danger": "Ошибка",
    "board_light": "Доска: светлые клетки", "board_dark": "Доска: тёмные клетки",
    "board_frame": "Рамка доски", "piece_white": "Белые шашки",
    "piece_black": "Чёрные шашки", "legal": "Подсветка хода",
    "last_move": "Подсветка последнего хода", "capture": "Обязательное взятие",
    "hint_arrow": "Стрелка подсказки", "bg_soft": "Фон (мягкий)",
    "surface_high": "Панели (выше)", "border": "Рамки", "border_soft": "Рамки (мягкие)",
    "text_faint": "Текст (слабый)", "accent_soft": "Акцент (мягкий)",
    "success_soft": "Успех (фон)", "danger_soft": "Ошибка (фон)",
    "teal": "Бирюзовый", "teal_soft": "Бирюзовый (фон)",
    "board_frame_border": "Кант рамки", "board_coord": "Координаты",
    "board_line": "Линия поля", "piece_white_rim": "Ободок белых",
    "piece_black_rim": "Ободок чёрных", "crown_white": "Корона белых",
    "crown_black": "Корона чёрных", "selection": "Выделение",
}


def _safe_export_name(name: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "theme"
    return safe[:60]


class ThemeEditorModal(Modal):
    """Выбор базовой темы, правка цветов, превью, сохранение/экспорт/импорт."""

    def __init__(self, app: "App") -> None:
        super().__init__()
        self.manager = app.theme_manager
        current = self.manager.get(app.settings.theme)
        self.base_key = current.key if current.key in self.manager.builtin else "dark"
        self.base_user_key: str | None = None
        if current.key in self.manager.user:
            self.base_user_key = current.key
        self.draft: Theme = current.clone(
            name=current.name if self.base_user_key else f"{current.name} (моя)",
            key="draft",
        )
        self.name_text = self.draft.name
        self.selected_color = "accent"
        self.hex_text = self.draft.accent
        self.focus: str | None = None
        self._name_rect: pg.Rect | None = None
        self._hex_rect: pg.Rect | None = None
        self._color_list_rect: pg.Rect | None = None
        self._max_scroll = 0
        self.scroll = 0
        self._typing_started = False
        self.message = ""
        self.message_kind = "info"
        self._sliders: dict[str, tuple[pg.Rect, pg.Rect]] = {}
        self._dragging: str | None = None

    # ------------------------------------------------------------------ ввод
    def _start_typing(self) -> None:
        try:
            pg.key.start_text_input()
            self._typing_started = True
            rect = self._name_rect if self.focus == "name" else self._hex_rect
            if rect is not None:
                try:
                    pg.key.set_text_input_rect(rect)
                except (AttributeError, pg.error):
                    pass
        except (AttributeError, pg.error):
            pass

    def _stop_typing(self) -> None:
        self.focus = None
        if self._typing_started:
            try:
                pg.key.stop_text_input()
            except (AttributeError, pg.error):
                pass
            self._typing_started = False

    def close(self, app: "App") -> None:
        self._stop_typing()
        super().close(app)

    def _set_color(self, value: str) -> None:
        setattr(self.draft, self.selected_color, value.lower())
        self.hex_text = value.lower()

    def _apply_hex(self) -> bool:
        try:
            rgb = parse_hex(self.hex_text.strip())
        except ValueError as exc:
            self._message(str(exc), "error")
            return False
        self._set_color(to_hex(rgb))
        self.message = ""
        return True

    def _message(self, text: str, kind: str = "info") -> None:
        self.message = text
        self.message_kind = kind

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if self.focus in ("name", "hex"):
            if event.type == pg.TEXTINPUT:
                cleaned = clean_typed_text(event.text)
                if self.focus == "name":
                    self.name_text = (self.name_text + cleaned)[:48]
                else:
                    self.hex_text = (self.hex_text + cleaned)[:10]
                return
            if event.type == pg.KEYDOWN:
                if event.key == pg.K_BACKSPACE:
                    if self.focus == "name":
                        self.name_text = self.name_text[:-1]
                    else:
                        self.hex_text = self.hex_text[:-1]
                elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                    if self.focus == "hex":
                        self._apply_hex()
                    self._stop_typing()
                elif event.key == pg.K_ESCAPE:
                    self._stop_typing()
                elif event.key == pg.K_TAB:
                    self._stop_typing()
                elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                    try:
                        clip = pg.key.get_clipboard() or ""
                    except (AttributeError, pg.error):
                        clip = ""
                    if self.focus == "name":
                        self.name_text = (self.name_text + clean_typed_text(clip))[:48]
                    else:
                        self.hex_text = (self.hex_text + clean_typed_text(clip))[:10]
                return
        if event.type == pg.MOUSEWHEEL:
            if self._color_list_rect is not None and self._color_list_rect.collidepoint(app.mouse_pos):
                self.scroll = max(0, min(self._max_scroll, self.scroll - int(event.y) * 24))
                return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            if self._begin_slider_drag(event.pos, app):
                return
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)
                return
            if self.focus is not None:
                self._stop_typing()
            return
        if event.type == pg.MOUSEBUTTONUP and event.button == 1:
            self._dragging = None
            return
        if event.type == pg.MOUSEMOTION and self._dragging is not None:
            self._update_slider_from_x(self._dragging, event.pos[0])
            return
        if event.type == pg.MOUSEMOTION and self._dragging is None:
            # hover-состояние не требует действий
            return
        if event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE and self.focus is None:
            self.on_action("theme_editor.back", app)

    # ------------------------------------------------------------------ слайдеры
    def _begin_slider_drag(self, pos: tuple[int, int], app: "App") -> bool:
        for channel, (track, _hit) in self._sliders.items():
            hit_rect = track.inflate(8, 18)
            if hit_rect.collidepoint(pos):
                self._dragging = channel
                self._update_slider_from_x(channel, pos[0])
                return True
        return False

    def _update_slider_from_x(self, channel: str, mouse_x: int) -> None:
        track = self._sliders.get(channel, (None, None))[0]
        if track is None:
            return
        value = int(round(max(0.0, min(1.0, (mouse_x - track.x) / max(1, track.width))) * 255))
        rgb = list(parse_hex(self.draft.colors[self.selected_color]))
        rgb["rgb".index(channel)] = value
        self._set_color(to_hex((rgb[0], rgb[1], rgb[2])))

    # ------------------------------------------------------------------ базовые темы
    def _builtin_keys(self) -> list[str]:
        return [key for key in self.manager.builtin]

    def _cycle_base(self, step: int) -> None:
        keys = self._builtin_keys()
        if not keys:
            return
        try:
            index = keys.index(self.base_key)
        except ValueError:
            index = 0
        self.base_key = keys[(index + step) % len(keys)]
        self.base_user_key = None
        base = self.manager.builtin[self.base_key]
        self.draft = base.clone(name=f"{base.name} (моя)", key="draft")
        self.name_text = self.draft.name
        self.selected_color = "accent"
        self.hex_text = self.draft.colors[self.selected_color]
        self.scroll = 0
        self._message(f"Базовая тема: {base.name}")

    def _reset_to_base(self) -> None:
        base = (
            self.manager.user.get(self.base_user_key)
            if self.base_user_key
            else self.manager.builtin.get(self.base_key)
        )
        if base is None:
            return
        name = base.name if self.base_user_key else f"{base.name} (моя)"
        self.draft = base.clone(name=name, key="draft")
        self.name_text = name
        self.hex_text = self.draft.colors[self.selected_color]
        self._message("Цвета сброшены к значениям базовой темы.")

    def _save(self, app: "App") -> None:
        name = self.name_text.strip()
        if not name:
            self._message("Введите имя темы.", "error")
            return
        self.draft.name = name
        try:
            new_key = self.manager.save_user_theme(self.draft, name=name)
        except (OSError, ValueError) as exc:
            self._message(f"Не удалось сохранить тему: {exc}", "error")
            return
        old_user_key = self.base_user_key
        if old_user_key and old_user_key != new_key:
            self.manager.delete_user_theme(old_user_key)
        self.base_user_key = new_key
        app.update_setting("theme", new_key)
        self._message(f"Сохранено: themes/user_theme_{name}.json", "success")

    def _delete(self, app: "App") -> None:
        key = self.base_user_key
        if not key or key not in self.manager.user:
            self._message("Встроенную тему удалить нельзя — сначала сохраните свою.", "error")
            return
        if self.manager.delete_user_theme(key):
            self.base_user_key = None
            self.base_key = "dark"
            base = self.manager.builtin.get("dark") or next(iter(self.manager.builtin.values()))
            self.draft = base.clone(name=f"{base.name} (моя)", key="draft")
            self.name_text = self.draft.name
            app.update_setting("theme", "dark" if "dark" in self.manager.builtin else next(iter(self.manager.builtin), "dark"))
            self._message("Пользовательская тема удалена.")
        else:
            self._message("Не удалось удалить тему.", "error")

    def _export(self) -> None:
        if self.manager.user_dir is None:
            self._message("Папка тем не задана.", "error")
            return
        try:
            target = self.manager.user_dir / f"export_{_safe_export_name(self.name_text)}.json"
            payload = {
                "name": self.name_text.strip() or self.draft.name,
                "type": self.draft.type,
                "colors": {name: getattr(self.draft, name) for name in COLOR_FIELDS},
            }
            atomic_write_text(
                target, json.dumps(payload, ensure_ascii=False, indent=2)
            )
        except OSError as exc:
            self._message(f"Ошибка экспорта: {exc}", "error")
            return
        self._message(f"Экспортировано: themes/{target.name}", "success")

    def _open_import(self, app: "App") -> None:
        self._stop_typing()
        app.open_modal(ThemeImportModal(app, self))

    def apply_imported(self, data: dict) -> None:
        errors = validate_theme_data(data)
        if errors:
            self._message("; ".join(errors), "error")
            return
        theme = Theme.from_dict(data, key="draft", builtin=False)
        self.draft = theme
        self.name_text = theme.name
        self.base_user_key = None
        self.selected_color = "accent"
        self.hex_text = theme.colors["accent"]
        self._message("Тема загружена из JSON. Проверьте цвета и нажмите «Сохранить».", "success")

    # ------------------------------------------------------------------ действия
    def on_action(self, action: str, app: "App") -> None:
        if action == "theme_editor.base:prev":
            self._cycle_base(-1)
        elif action == "theme_editor.base:next":
            self._cycle_base(1)
        elif action.startswith("theme_editor.color:"):
            value = action.split(":", 1)[1]
            if value in COLOR_FIELDS:
                self.selected_color = value
                self.hex_text = self.draft.colors[value]
                self.message = ""
        elif action == "theme_editor.hex.apply":
            self._apply_hex()
        elif action in ("theme_editor.name.focus",):
            self.focus = "name"
            self._start_typing()
        elif action in ("theme_editor.hex.focus",):
            self.focus = "hex"
            self._start_typing()
        elif action == "theme_editor.save":
            self._save(app)
        elif action == "theme_editor.delete":
            self._delete(app)
        elif action == "theme_editor.export":
            self._export()
        elif action == "theme_editor.import":
            self._open_import(app)
        elif action == "theme_editor.reset":
            self._reset_to_base()
        elif action in ("theme_editor.back", "close"):
            from .settings_modal import SettingsModal

            self.close(app)
            modal = SettingsModal()
            modal.tab = "themes"
            app.open_modal(modal)

    def on_enter(self, app: "App") -> None:
        if self.focus is None:
            self._save(app)

    def on_escape(self, app: "App") -> None:
        if self.focus is not None:
            self._stop_typing()
        else:
            self.on_action("theme_editor.back", app)

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 920, 620 if surface.get_height() >= 760 else 584)
        compact = card.height < 600
        x = card.x + 24
        cw = card.width - 48
        y = card.y + 14
        book.text(
            surface, "Редактор тем", (x, y),
            family="display", size=25 if compact else 28,
            color=palette.text, bold=True,
        )
        book.text(
            surface, "Цвета применяются к превью сразу; к игре — после «Сохранить».",
            (x, y + 34), family="body", size=11, color=palette.text_muted,
        )
        # Имя темы.
        name_w = 250
        name_x = card.right - 24 - name_w
        book.text(
            surface, "ИМЯ ТЕМЫ", (name_x, y + 2),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        name_rect = pg.Rect(name_x, y + 18, name_w, 36)
        self._name_rect = name_rect
        draw_text_field(
            surface, book, palette, name_rect, self.name_text,
            "Моя тема", focused=self.focus == "name", now=time.monotonic(),
            font_size=13,
        )
        self.register_hit("theme_editor.name.focus", name_rect)
        y += 64
        # Базовая тема.
        base = self.manager.builtin.get(self.base_key) or self.manager.builtin.get("dark")
        base_label = base.name if base else "—"
        prev_btn = pg.Rect(x, y, 38, 34)
        next_btn = pg.Rect(x + 44, y, 38, 34)
        draw_button(surface, book, palette, prev_btn, "‹", style="secondary", hovered=prev_btn.collidepoint(app.mouse_pos), font_size=18)
        draw_button(surface, book, palette, next_btn, "›", style="secondary", hovered=next_btn.collidepoint(app.mouse_pos), font_size=18)
        self.register_hit("theme_editor.base:prev", prev_btn)
        self.register_hit("theme_editor.base:next", next_btn)
        book.text(
            surface, f"Базовая тема для клонирования: {base_label}",
            (next_btn.right + 12, prev_btn.centery), family="body", size=12,
            color=palette.text, anchor="midleft", max_width=380,
        )
        if self.base_user_key:
            label = "пользовательская тема — можно удалить или изменить"
            label_color = palette.teal
        else:
            label = "встроенную тему нельзя удалить"
            label_color = palette.text_faint
        book.text(
            surface, label, (card.right - 24, prev_btn.centery),
            family="body", size=10, color=label_color, anchor="midright",
            max_width=300,
        )
        y += 46
        # Основные панели.
        footer_h = 42
        msg_y = card.bottom - 20 - footer_h - 22
        panel_bottom = msg_y - 8
        list_w = 224
        list_rect = pg.Rect(x, y, list_w, panel_bottom - y)
        self._color_list_rect = list_rect
        rounded(surface, list_rect, palette.surface_alt, radius=11, border=1, border_color=palette.border_soft)
        book.text(
            surface, "ЦВЕТА", (list_rect.x + 10, list_rect.y + 6),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        row_h = 21
        visible_rows = max(1, (list_rect.height - 24) // row_h)
        self._max_scroll = max(0, len(COLOR_FIELDS) - visible_rows)
        self.scroll = max(0, min(self._max_scroll, self.scroll))
        old_clip = surface.get_clip()
        surface.set_clip(pg.Rect(list_rect.x + 1, list_rect.y + 22, list_rect.width - 2, list_rect.height - 23))
        for index, field in enumerate(COLOR_FIELDS):
            row = index - self.scroll
            if row < 0 or row >= visible_rows:
                continue
            rect = pg.Rect(list_rect.x + 5, list_rect.y + 23 + row * row_h, list_rect.width - 10, row_h - 1)
            active = field == self.selected_color
            if active:
                rounded(surface, rect, palette.accent_soft, radius=5)
            sw = pg.Rect(rect.x + 3, rect.y + 2, 14, row_h - 5)
            pg.draw.rect(surface, self.draft.colors[field], sw, border_radius=3)
            pg.draw.rect(surface, palette.border, sw, 1, border_radius=3)
            book.text(
                surface, _COLOR_LABELS.get(field, field), (sw.right + 6, rect.centery),
                family="body", size=10, color=palette.text if active else palette.text_muted,
                bold=active, anchor="midleft", max_width=rect.right - sw.right - 8,
            )
            self.register_hit(f"theme_editor.color:{field}", rect)
        surface.set_clip(old_clip)
        if self._max_scroll:
            track = pg.Rect(list_rect.right - 5, list_rect.y + 23, 3, list_rect.height - 28)
            pg.draw.rect(surface, palette.border_soft, track, border_radius=2)
            thumb_h = max(18, int(track.height * visible_rows / len(COLOR_FIELDS)))
            thumb_y = track.y + int((track.height - thumb_h) * self.scroll / self._max_scroll)
            pg.draw.rect(surface, palette.accent, pg.Rect(track.x, thumb_y, 3, thumb_h), border_radius=2)

        # Средняя панель: выбранный цвет и color picker.
        pick_x = list_rect.right + 14
        pick_w = 250
        pick_rect = pg.Rect(pick_x, y, pick_w, panel_bottom - y)
        rounded(surface, pick_rect, palette.surface_alt, radius=11, border=1, border_color=palette.border_soft)
        book.text(
            surface, f"ЦВЕТ: {_COLOR_LABELS.get(self.selected_color, self.selected_color)}",
            (pick_rect.x + 12, pick_rect.y + 8), family="body", size=9,
            color=palette.text_faint, bold=True,
        )
        swatch = pg.Rect(pick_rect.x + 12, pick_rect.y + 26, pick_rect.width - 24, 42)
        pg.draw.rect(surface, self.draft.colors[self.selected_color], swatch, border_radius=8)
        pg.draw.rect(surface, palette.border, swatch, 1, border_radius=8)
        # Hex-поле и кнопка.
        self._hex_rect = pg.Rect(pick_rect.x + 12, pick_rect.y + 80, 142, 34)
        draw_text_field(
            surface, book, palette, self._hex_rect, self.hex_text, "#rrggbb",
            focused=self.focus == "hex", now=time.monotonic(), font_size=13,
        )
        self.register_hit("theme_editor.hex.focus", self._hex_rect)
        apply_rect = pg.Rect(self._hex_rect.right + 6, self._hex_rect.y, pick_rect.right - self._hex_rect.right - 18, 34)
        draw_button(
            surface, book, palette, apply_rect, "Применить", style="secondary",
            hovered=apply_rect.collidepoint(app.mouse_pos), font_size=11,
        )
        self.register_hit("theme_editor.hex.apply", apply_rect)
        rgb = parse_hex(self.draft.colors[self.selected_color])
        self._sliders = {}
        slider_y = pick_rect.y + 132
        for index, (channel, label) in enumerate((("r", "R"), ("g", "G"), ("b", "B"))):
            sy = slider_y + index * 38
            book.text(
                surface, label, (pick_rect.x + 12, sy + 4),
                family="mono", size=12, color=palette.text_muted, bold=True,
            )
            track = pg.Rect(pick_rect.x + 36, sy + 12, pick_rect.width - 86, 6)
            self._sliders[channel] = (track, pg.Rect(track.x, track.y - 9, track.width, 24))
            rounded(surface, track, palette.surface_high, radius=3)
            fill = pg.Rect(track.x, track.y, max(6, int(track.width * rgb[index] / 255.0)), track.height)
            rounded(surface, fill, palette.accent, radius=3)
            knob_x = track.x + int(track.width * rgb[index] / 255.0)
            pg.draw.circle(surface, palette.text, (knob_x, track.centery), 7)
            book.text(
                surface, str(rgb[index]), (pick_rect.right - 12, sy + 14),
                family="mono", size=11, color=palette.text, anchor="midright",
            )
        # Контраст и предупреждения.
        warnings = self.draft.warnings() if not any(
            not isinstance(v, str) or not v for v in self.draft.colors.values()
        ) else []
        text_warning = next((w for w in warnings if "text/" in w or "accent_text" in w), "")
        if text_warning:
            book.paragraph(
                surface, "⚠ " + text_warning, pg.Rect(pick_rect.x + 12, slider_y + 124, pick_rect.width - 24, 44),
                size=10, color=palette.danger, line_gap=1.2,
            )
        else:
            book.paragraph(
                surface, "Контраст основных текстовых пар — не ниже WCAG AA (4.5:1).",
                pg.Rect(pick_rect.x + 12, slider_y + 124, pick_rect.width - 24, 44),
                size=10, color=palette.text_faint, line_gap=1.2,
            )

        # Правая панель: живое превью.
        prev_x = pick_rect.right + 14
        prev_rect = pg.Rect(prev_x, y, card.right - 24 - prev_x, panel_bottom - y)
        self._draw_preview(surface, app, prev_rect, self.draft)

        # Сообщение / предупреждения.
        msg_color = palette.success if self.message_kind == "success" else (
            palette.danger if self.message_kind == "error" else palette.accent
        )
        if self.message:
            book.text(
                surface, self.message, (x, msg_y), family="body", size=11,
                color=msg_color, max_width=cw,
            )
        elif warnings:
            book.text(
                surface, "⚠ " + "; ".join(warnings[:2]), (x, msg_y),
                family="body", size=10, color=palette.warning, max_width=cw,
            )
        # Кнопки.
        buttons = (
            ("theme_editor.save", "Сохранить", "save", "primary"),
            ("theme_editor.delete", "Удалить", "trash", "secondary"),
            ("theme_editor.export", "Экспорт", "folder", "secondary"),
            ("theme_editor.import", "Импорт", "edit", "secondary"),
            ("theme_editor.reset", "Сброс", "refresh", "secondary"),
            ("theme_editor.back", "Назад", "chevron_left", "secondary"),
        )
        gap = 6
        btn_w = (cw - gap * (len(buttons) - 1)) // len(buttons)
        btn_y = card.bottom - 20 - footer_h
        for index, (action, label, icon, style) in enumerate(buttons):
            rect = pg.Rect(x + index * (btn_w + gap), btn_y, btn_w, footer_h)
            enabled = not (action == "theme_editor.delete" and not self.base_user_key)
            draw_button(
                surface, book, palette, rect, label, icon=icon, style=style,
                enabled=enabled, hovered=enabled and rect.collidepoint(app.mouse_pos),
                font_size=12 if compact else 13, icon_size=15,
            )
            if enabled:
                self.register_hit(action, rect)

    def _draw_preview(self, surface: pg.Surface, app: "App", rect: pg.Rect, theme: Theme) -> None:
        book = app.fonts
        p = theme.palette()
        local_renderer = BoardRenderer()
        rounded(surface, rect, p.surface_alt, radius=11, border=1, border_color=p.border_soft)
        book.text(
            surface, "ЖИВОЕ ПРЕВЬЮ", (rect.x + 10, rect.y + 8),
            family="body", size=9, color=p.text_faint, bold=True,
        )
        board_size = min(140, rect.width - 20, rect.height - 160)
        board = pg.Rect(rect.x + 10, rect.y + 28, max(80, board_size), max(80, board_size))
        cell = max(1, board.width // 4)
        for row in range(4):
            for col in range(4):
                fill = p.board_dark if (row + col) % 2 else p.board_light
                pg.draw.rect(surface, fill, pg.Rect(board.x + col * cell, board.y + row * cell, cell, cell))
        piece_r = max(8, int(cell * 0.36))
        for color, king, row, col in (
            (WHITE, False, 0, 0), (BLACK, True, 1, 2),
            (WHITE, True, 2, 1), (BLACK, False, 3, 3),
        ):
            surf, ax, ay = local_renderer.piece_surface(
                Piece(color, king), piece_r, p, app.settings.pieces_style
            )
            cx = board.x + col * cell + cell // 2
            cy = board.y + row * cell + cell // 2
            surface.blit(surf, (int(cx - ax), int(cy - ay)))
        if board.width >= cell * 4:
            pg.draw.rect(
                surface, p.hint_arrow,
                pg.Rect(board.x + 2 * cell + 2, board.y + 2 * cell + 2, cell - 4, cell - 4),
                2, border_radius=3,
            )
            pg.draw.rect(
                surface, p.capture,
                pg.Rect(board.x + cell + 2, board.y + 2, cell - 4, cell - 4),
                2, border_radius=3,
            )
        tx = board.right + 10
        tw = rect.right - tx - 8
        if tw > 60:
            book.paragraph(
                surface, "Заголовок", pg.Rect(tx, board.y, tw, 28),
                family="display", size=17, color=p.text, bold=True,
            )
            book.paragraph(
                surface, "Текст на панели", pg.Rect(tx, board.y + 28, tw, 22),
                family="body", size=11, color=p.text_muted,
            )
            book.text(surface, "Успех", (tx, board.y + 54), family="body", size=11, color=p.success, max_width=tw)
            book.text(surface, "Ошибка", (tx, board.y + 72), family="body", size=11, color=p.danger, max_width=tw)
            book.text(surface, "Предупреждение", (tx, board.y + 90), family="body", size=11, color=p.warning, max_width=tw)
            btn = pg.Rect(tx, board.y + 114, max(60, min(120, tw)), 28)
            if btn.bottom <= rect.bottom - 4:
                draw_button(surface, book, p, btn, "Кнопка", style="primary", hovered=False, font_size=11)
        # Образцы цветов.
        chip_y = board.bottom + 10
        if chip_y + 16 < rect.bottom:
            chip_x = rect.x + 10
            for field in ("legal", "last_move", "capture", "selection", "accent"):
                pg.draw.rect(surface, p.color_for(field) if hasattr(p, "color_for") else getattr(p, field), pg.Rect(chip_x, chip_y, 24, 12), border_radius=3)
                chip_x += 28
            book.text(
                surface, "подсветки", (chip_x + 2, chip_y + 6), family="body", size=10,
                color=p.text_faint, anchor="midleft", max_width=rect.right - chip_x - 10,
            )


class ThemeImportModal(Modal):
    """Ввод пути к JSON-файлу темы для импорта."""

    def __init__(self, app: "App", editor: ThemeEditorModal) -> None:
        super().__init__()
        self.editor = editor
        self.text = "themes/import.json"
        self.focused = True
        self.error = ""
        self._started = False

    def _start(self) -> None:
        try:
            pg.key.start_text_input()
            self._started = True
        except (AttributeError, pg.error):
            pass

    def _stop(self) -> None:
        if self._started:
            try:
                pg.key.stop_text_input()
            except (AttributeError, pg.error):
                pass
            self._started = False

    def close(self, app: "App") -> None:
        self._stop()
        super().close(app)

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.focused:
            self.text = (self.text + clean_typed_text(event.text))[:260]
            self.error = ""
            return
        if event.type == pg.KEYDOWN and self.focused:
            if event.key == pg.K_BACKSPACE:
                self.text = self.text[:-1]
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.on_action("import.submit", app)
            elif event.key == pg.K_ESCAPE:
                self.close(app)
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    clip = clean_typed_text(pg.key.get_clipboard() or "")
                except (AttributeError, pg.error):
                    clip = ""
                self.text = (self.text + clip)[:260]
            return
        super().handle_event(event, app)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self._start()
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 680, 320)
        x = card.x + 30
        iw = card.width - 60
        book.text(surface, "Импорт темы из JSON", (x, card.y + 26), family="display", size=25, color=palette.text, bold=True)
        book.paragraph(
            surface,
            "Укажите путь к JSON-файлу (относительно папки данных или абсолютный). "
            "Тема будет проверена и загружена в редактор; затем нажмите «Сохранить».",
            pg.Rect(x, card.y + 68, iw, 48), size=12, color=palette.text_muted, line_gap=1.25,
        )
        field_rect = pg.Rect(x, card.y + 136, iw, 38)
        draw_text_field(
            surface, book, palette, field_rect, self.text, "themes/import.json",
            focused=True, now=time.monotonic(), font_size=13,
        )
        if self.error:
            book.text(surface, self.error, (x, field_rect.bottom + 6), family="body", size=11, color=palette.danger, max_width=iw)
        btn_y = card.bottom - 26 - 42
        cancel = pg.Rect(x, btn_y, (iw - 10) // 2, 42)
        submit = pg.Rect(cancel.right + 10, btn_y, iw - cancel.width - 10, 42)
        draw_button(surface, book, palette, cancel, "Отмена", style="secondary", hovered=cancel.collidepoint(app.mouse_pos), font_size=14)
        draw_button(surface, book, palette, submit, "Импортировать", icon="folder", style="primary", hovered=submit.collidepoint(app.mouse_pos), font_size=14)
        self.register_hit("import.cancel", cancel)
        self.register_hit("import.submit", submit)

    def on_action(self, action: str, app: "App") -> None:
        if action in ("import.cancel", "close"):
            self.close(app)
            app.open_modal(self.editor)
            return
        if action != "import.submit":
            return
        raw = self.text.strip()
        target = Path(raw)
        if not target.is_absolute():
            target = app.data_dir / target
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            errors = validate_theme_data(data)
            if errors:
                self.error = "; ".join(errors)
                return
        except (OSError, ValueError) as exc:
            self.error = f"Не удалось прочитать файл: {exc}"
            return
        self.close(app)
        self.editor.apply_imported(data)
        app.open_modal(self.editor)

    def on_enter(self, app: "App") -> None:
        self.on_action("import.submit", app)

    def on_escape(self, app: "App") -> None:
        self.close(app)
        app.open_modal(self.editor)


__all__ = ["ThemeEditorModal", "ThemeImportModal"]
