"""Настройки 4.0: вкладки, имена, темы, оформление, стили шашек и подсказка."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from ..engine import BLACK, WHITE, Piece, VARIANT_LIST, get_variant
from ..names import validate_player_name
from .base import Modal
from .modals import _present_modal
from .text_input import clean_typed_text, draw_text_field
from .widgets import draw_button, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class SettingsModal(Modal):
    """Настройки с вкладками «Основные / Темы / Оформление / Шашки / Подсказка»."""

    TABS: tuple[tuple[str, str], ...] = (
        ("general", "Основные"),
        ("themes", "Темы"),
        ("layout", "Оформление"),
        ("pieces", "Шашки"),
        ("hint", "Подсказка"),
    )
    BASIC_TOGGLES: tuple[tuple[str, str], ...] = (
        ("show_hints", "Подсветка ходов"),
        ("animations", "Анимации"),
        ("show_coordinates", "Координаты"),
        ("sound", "Звук"),
        ("flip_board", "Поворот доски"),
        ("timers", "Таймеры"),
        ("trainer", "Тренер"),
        ("auto_save_on_exit", "Автосохранение"),
    )
    HINT_TOGGLES: tuple[tuple[str, str], ...] = (
        ("hint_enabled", "Подсказка (клавиша H)"),
        ("hint_show_explanation", "Текст объяснения"),
        ("hint_show_eval", "Числовая оценка"),
        ("hint_only_in_tutorial", "Только в обучении"),
    )
    # Совместимый псевдоним для старых тестов/вызовов.
    TOGGLES = BASIC_TOGGLES + HINT_TOGGLES

    def __init__(self) -> None:
        super().__init__()
        self.tab = "general"
        self.name_text: str | None = None
        self.name_focus = False
        self.name_error = ""
        self.name_saved = False
        self._name_rect: pg.Rect | None = None
        self._typing_started = False
        self.hotkey_capture = False
        self._theme_list_rect: pg.Rect | None = None
        self._theme_scroll = 0
        self._theme_max_scroll = 0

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
        if self.hotkey_capture:
            if event.type == pg.KEYDOWN:
                if event.key == pg.K_ESCAPE:
                    self.hotkey_capture = False
                    return
                try:
                    name = pg.key.name(event.key).lower()
                except (ValueError, pg.error):
                    name = ""
                if name:
                    app.update_setting("hint_hotkey", name)
                    self.hotkey_capture = False
                    app.toast(f"Клавиша подсказки: {name.upper()}", "info")
            return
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
        if event.type == pg.MOUSEWHEEL and self.tab == "themes":
            if self._theme_list_rect is not None and self._theme_list_rect.collidepoint(app.mouse_pos):
                self._theme_scroll = max(
                    0, min(self._theme_max_scroll, self._theme_scroll - int(event.y) * 30)
                )
                return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1 and self.name_focus:
            action = self.hit_action(event.pos)
            if action not in ("settings.name.save", "settings.name.focus"):
                self._stop_typing()
        super().handle_event(event, app)

    # ------------------------------------------------------------------ действия
    def on_action(self, action: str, app: "App") -> None:
        settings = app.settings
        if action.startswith("settings.tab:"):
            key = action.split(":", 1)[1]
            if any(tab == key for tab, _label in self.TABS):
                self.tab = key
                self._theme_scroll = 0
        elif action.startswith("settings.theme:"):
            app.update_setting("theme", action.split(":", 1)[1])
        elif action.startswith("settings.variant:"):
            app.update_setting("variant", action.split(":", 1)[1])
        elif action.startswith("settings.layout:"):
            app.update_setting("ui_layout", action.split(":", 1)[1])
        elif action.startswith("settings.piece_style:"):
            app.update_setting("pieces_style", action.split(":", 1)[1])
        elif action.startswith("settings.toggle:"):
            field = action.split(":", 1)[1]
            if field in {name for name, _ in self.TOGGLES}:
                app.update_setting(field, not bool(getattr(settings, field)))
        elif action == "settings.hint_time:dec":
            app.update_setting(
                "hint_time_budget", max(0.5, round(settings.hint_time_budget - 0.5, 1))
            )
        elif action == "settings.hint_time:inc":
            app.update_setting(
                "hint_time_budget", min(8.0, round(settings.hint_time_budget + 0.5, 1))
            )
        elif action == "settings.hint_hotkey":
            self._stop_typing()
            self.hotkey_capture = True
        elif action == "settings.theme_editor":
            from .theme_editor import ThemeEditorModal

            app.open_modal(ThemeEditorModal(app))
        elif action == "settings.name.focus":
            self._start_typing()
        elif action == "settings.name.save":
            self._save_name(app)
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        if self.name_focus:
            self._save_name(app)
        elif not self.hotkey_capture:
            self.close(app)

    def on_escape(self, app: "App") -> None:
        if self.hotkey_capture:
            self.hotkey_capture = False
        elif self.name_focus:
            self._stop_typing()
        else:
            self.close(app)

    # ------------------------------------------------------------------ общие элементы
    def _draw_header(self, surface, app):
        palette, book = app.palette, app.fonts
        settings = app.settings
        screen_h = surface.get_height()
        compact = screen_h < 760
        card = _present_modal(self, surface, app, 840, 584 if compact else 620)
        x = card.x + 24
        cw = card.width - 48
        book.text(
            surface, "Настройки", (x, card.y + 12),
            family="display", size=25 if compact else 28,
            color=palette.text, bold=True,
        )
        book.text(
            surface, "Изменения применяются сразу.",
            (x, card.y + 44), family="body", size=11, color=palette.text_muted,
        )
        if self.name_text is None:
            self.name_text = settings.player_name
        field_w = 230 if compact else 255
        save_w = 86 if compact else 92
        name_x = card.right - 24 - save_w - 8 - field_w
        book.text(
            surface, "ИМЯ ИГРОКА", (name_x, card.y + 10),
            family="body", size=9, color=palette.text_faint, bold=True,
        )
        name_rect = pg.Rect(name_x, card.y + 27, field_w, 36 if compact else 38)
        self._name_rect = name_rect
        draw_text_field(
            surface, book, palette, name_rect, self.name_text or "",
            "Игрок", focused=self.name_focus, now=time.monotonic(),
            font_size=13 if compact else 14,
        )
        self.register_hit("settings.name.focus", name_rect)
        save_rect = pg.Rect(name_rect.right + 8, name_rect.y, save_w, name_rect.height)
        draw_button(
            surface, book, palette, save_rect, "Сохранить", style="primary",
            hovered=save_rect.collidepoint(app.mouse_pos),
            font_size=11 if compact else 12,
        )
        self.register_hit("settings.name.save", save_rect)
        if self.name_error:
            book.text(
                surface, self.name_error, (name_x, name_rect.bottom + 2),
                family="body", size=10, color=palette.danger,
                max_width=field_w + save_w + 8,
            )
        elif self.name_saved:
            book.text(
                surface, "Сохранено", (name_x, name_rect.bottom + 2),
                family="body", size=10, color=palette.teal,
            )
        # Вкладки.
        tab_y = card.y + (70 if compact else 76)
        gap = 6
        tab_w = (cw - gap * (len(self.TABS) - 1)) // len(self.TABS)
        tab_h = 34
        for index, (key, label) in enumerate(self.TABS):
            rect = pg.Rect(x + index * (tab_w + gap), tab_y, tab_w, tab_h)
            active = key == self.tab
            draw_button(
                surface, book, palette, rect, label,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=12 if compact else 13, bold=active, radius=10,
            )
            if active:
                bar = pg.Rect(rect.x + 8, rect.bottom - 3, rect.width - 16, 3)
                rounded(surface, bar, palette.accent, radius=2)
            self.register_hit(f"settings.tab:{key}", rect)
        content = pg.Rect(
            x, tab_y + tab_h + 12, cw,
            card.bottom - 20 - 42 - (tab_y + tab_h + 12) - 10,
        )
        done = pg.Rect(card.right - 24 - 170, card.bottom - 20 - 40, 170, 40)
        return card, content, done

    def _draw_footer(self, surface, app, done):
        palette, book = app.palette, app.fonts
        draw_button(
            surface, book, palette, done, "Готово", style="primary",
            hovered=done.collidepoint(app.mouse_pos), font_size=15,
        )
        self.register_hit("close", done)

    def _toggle_row(self, surface, app, rect, field, label, book, palette):
        hovered = rect.collidepoint(app.mouse_pos)
        rounded(
            surface, rect, palette.surface_high if hovered else palette.surface_alt,
            radius=10, border=1, border_color=palette.border_soft,
        )
        book.text(
            surface, label, (rect.x + 10, rect.centery),
            family="body", size=11, color=palette.text,
            anchor="midleft", max_width=rect.width - 56,
        )
        on = bool(getattr(app.settings, field))
        sw = pg.Rect(rect.right - 42, rect.centery - 9, 32, 18)
        rounded(
            surface, sw, palette.success if on else palette.surface_high,
            radius=9, border=0 if on else 1, border_color=palette.border,
        )
        pg.draw.circle(
            surface, palette.accent_text if on else palette.text_muted,
            (sw.right - 9 if on else sw.x + 9, sw.centery), 5,
        )
        self.register_hit(f"settings.toggle:{field}", rect)

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        card, content, done = self._draw_header(surface, app)
        if self.tab == "general":
            self._draw_general(surface, app, content)
        elif self.tab == "themes":
            self._draw_themes(surface, app, content)
        elif self.tab == "layout":
            self._draw_layouts(surface, app, content)
        elif self.tab == "pieces":
            self._draw_pieces(surface, app, content)
        else:
            self._draw_hint(surface, app, content)
        self._draw_footer(surface, app, done)

    def _draw_general(self, surface, app, content):
        palette, book = app.palette, app.fonts
        settings = app.settings
        x, y, cw = content.x, content.y, content.width
        book.text(
            surface, "ВАРИАНТ ПРАВИЛ ДЛЯ НОВЫХ ПАРТИЙ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 16
        gap = 6
        w = (cw - gap * (len(VARIANT_LIST) - 1)) // len(VARIANT_LIST)
        for index, variant in enumerate(VARIANT_LIST):
            rect = pg.Rect(x + index * (w + gap), y, w, 33)
            active = settings.variant == variant.key
            draw_button(
                surface, book, palette, rect, variant.short_name,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=11, bold=active, radius=10,
            )
            self.register_hit(f"settings.variant:{variant.key}", rect)
        y += 39
        selected = get_variant(settings.variant)
        book.text(
            surface, f"{selected.name}: {selected.tagline.lower()}.",
            (x, y), family="body", size=11, color=palette.text_muted, max_width=cw,
        )
        y += 24
        pg.draw.line(surface, palette.border_soft, (x, y), (x + cw, y), 1)
        y += 12
        book.text(
            surface, "ОТОБРАЖЕНИЕ, ЗВУК И АВТОСОХРАНЕНИЕ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 16
        gap = 10
        row_w = (cw - gap) // 2
        row_h = 36
        row_gap = 8
        for index, (field, label) in enumerate(self.BASIC_TOGGLES):
            col = index % 2
            row = index // 2
            rect = pg.Rect(x + col * (row_w + gap), y + row * (row_h + row_gap), row_w, row_h)
            self._toggle_row(surface, app, rect, field, label, book, palette)

    def _draw_themes(self, surface, app, content):
        palette, book = app.palette, app.fonts
        manager = app.theme_manager
        current = app.settings.theme
        all_themes = manager.all_themes
        light = [theme for theme in all_themes.values() if theme.type == "light"]
        dark = [theme for theme in all_themes.values() if theme.type == "dark"]
        preview_w = min(270, int(content.width * 0.36))
        list_w = content.width - preview_w - 18
        col_gap = 8
        col_w = (list_w - col_gap) // 2
        x = content.x
        y = content.y
        rows = max(len(light), len(dark))
        row_h = 27
        row_gap = 2
        avail_rows = max(1, int((content.height - 18) // (row_h + row_gap)))
        self._theme_max_scroll = max(0, rows - avail_rows)
        self._theme_scroll = max(0, min(self._theme_max_scroll, self._theme_scroll))
        list_rect = pg.Rect(x, y, list_w, content.height)
        self._theme_list_rect = list_rect
        book.text(
            surface, "СВЕТЛЫЕ", (x, y), family="body", size=9,
            color=palette.text_faint, bold=True,
        )
        book.text(
            surface, "ТЁМНЫЕ", (x + col_w + col_gap, y), family="body", size=9,
            color=palette.text_faint, bold=True,
        )
        old_clip = surface.get_clip()
        surface.set_clip(pg.Rect(x, y + 15, list_w, content.height - 15))
        for column_index, themes in enumerate((light, dark)):
            cx = x + column_index * (col_w + col_gap)
            for index, theme in enumerate(themes):
                visible_index = index - self._theme_scroll
                if visible_index < 0:
                    continue
                ry = y + 17 + visible_index * (row_h + row_gap)
                if ry + row_h > content.bottom:
                    continue
                rect = pg.Rect(cx, ry, col_w, row_h)
                active = theme.key == current
                rounded(
                    surface, rect,
                    palette.accent_soft if active else (
                        palette.surface_high if rect.collidepoint(app.mouse_pos) else palette.surface_alt
                    ),
                    radius=7, border=2 if active else 1,
                    border_color=palette.accent if active else palette.border_soft,
                )
                # Мини-превью: фон / поверхность / акцент / доска.
                sw = pg.Rect(rect.x + 5, rect.y + 5, row_h - 10, row_h - 10)
                pg.draw.rect(surface, theme.bg, sw, border_radius=3)
                pg.draw.rect(surface, theme.surface, pg.Rect(sw.x + 8, sw.y, sw.width - 8, sw.height), border_radius=2)
                pg.draw.rect(surface, theme.accent, pg.Rect(sw.x + 8, sw.y + sw.height - 5, sw.width - 8, 5))
                pg.draw.rect(surface, theme.border, sw, 1, border_radius=3)
                label = theme.name
                if not theme.builtin:
                    label += " · польз."
                book.text(
                    surface, label, (sw.right + 7, rect.centery),
                    family="body", size=10 if col_w < 200 else 11,
                    color=palette.text if active else palette.text_muted,
                    bold=active, anchor="midleft", max_width=rect.right - sw.right - 10,
                )
                self.register_hit(f"settings.theme:{theme.key}", rect)
        surface.set_clip(old_clip)
        if self._theme_max_scroll:
            # Индикатор прокрутки.
            track_y = y + 17
            track_h = content.bottom - track_y - 4
            pg.draw.line(
                surface, palette.border_soft,
                (list_rect.right + 3, track_y), (list_rect.right + 3, track_y + track_h), 2,
            )
            thumb_h = max(20, int(track_h * avail_rows / max(1, rows)))
            thumb_y = track_y + int((track_h - thumb_h) * self._theme_scroll / self._theme_max_scroll)
            pg.draw.line(
                surface, palette.accent,
                (list_rect.right + 3, thumb_y), (list_rect.right + 3, thumb_y + thumb_h), 3,
            )
        # Правая панель: превью выбранной темы + редактор.
        px = content.right - preview_w
        preview = pg.Rect(px, content.y, preview_w, 236)
        self._draw_theme_preview(surface, app, preview, app.palette)
        book.text(
            surface, "Мини-доска, кнопки, текст и подсветки выбранной темы.",
            (px, preview.bottom + 7), family="body", size=10,
            color=palette.text_faint, max_width=preview_w,
        )
        editor = pg.Rect(px, content.bottom - 42, preview_w, 42)
        draw_button(
            surface, book, palette, editor, "Редактор тем", icon="edit",
            style="primary", hovered=editor.collidepoint(app.mouse_pos),
            font_size=13, icon_size=16,
        )
        self.register_hit("settings.theme_editor", editor)

    def _draw_theme_preview(self, surface, app, rect, palette):
        book = app.fonts
        rounded(surface, rect, palette.surface_alt, radius=12, border=1, border_color=palette.border_soft)
        board = pg.Rect(rect.x + 10, rect.y + 10, 128, 128)
        cell = board.width // 4
        for row in range(4):
            for col in range(4):
                fill = palette.board_dark if (row + col) % 2 else palette.board_light
                pg.draw.rect(surface, fill, pg.Rect(board.x + col * cell, board.y + row * cell, cell, cell))
        piece_r = max(8, int(cell * 0.36))
        sample = (
            (WHITE, False, 0, 0), (BLACK, True, 1, 2), (WHITE, True, 2, 1), (BLACK, False, 3, 3),
        )
        for color, king, row, col in sample:
            surf, ax, ay = app.renderer.piece_surface(
                Piece(color, king), piece_r, palette, app.settings.pieces_style
            )
            cx = board.x + col * cell + cell // 2
            cy = board.y + row * cell + cell // 2
            surface.blit(surf, (int(cx - ax), int(cy - ay)))
        pg.draw.rect(surface, palette.hint_arrow, pg.Rect(board.x + 2 * cell + 2, board.y + 2 * cell + 2, cell - 4, cell - 4), 2, border_radius=4)
        pg.draw.rect(surface, palette.capture, pg.Rect(board.x + cell + 2, board.y + 2, cell - 4, cell - 4), 2, border_radius=4)
        tx = board.right + 10
        tw = rect.right - tx - 8
        book.text(surface, "Пример", (tx, rect.y + 12), family="display", size=17, color=palette.text, bold=True, max_width=tw)
        book.text(surface, "Текст на панели", (tx, rect.y + 38), family="body", size=11, color=palette.text_muted, max_width=tw)
        book.text(surface, "Успех", (tx, rect.y + 60), family="body", size=11, color=palette.success, max_width=tw)
        book.text(surface, "Ошибка", (tx, rect.y + 78), family="body", size=11, color=palette.danger, max_width=tw)
        book.text(surface, "Предупреждение", (tx, rect.y + 96), family="body", size=11, color=palette.warning, max_width=tw)
        btn = pg.Rect(tx, rect.y + 122, max(72, tw), 30)
        draw_button(surface, book, palette, btn, "Кнопка", style="primary", hovered=False, font_size=11)

    def _draw_layouts(self, surface, app, content):
        from .layouts import LAYOUT_LIST, draw_layout_preview

        palette, book = app.palette, app.fonts
        x, y, cw = content.x, content.y, content.width
        book.text(
            surface, "ОФОРМЛЕНИЕ ЭКРАНА И МЕНЮ — РАБОТАЕТ СО ВСЕМИ ТЕМАМИ",
            (x, y), family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 17
        gap = 10
        cw2 = (cw - gap) // 2
        rows = 3
        row_gap = 8
        card_h = (content.bottom - y - row_gap * (rows - 1)) // rows
        current = app.settings.ui_layout
        for index, info in enumerate(LAYOUT_LIST):
            col, row = index % 2, index // 2
            rect = pg.Rect(x + col * (cw2 + gap), y + row * (card_h + row_gap), cw2, card_h)
            active = info.key == current
            rounded(
                surface, rect,
                palette.surface_alt if not active else palette.accent_soft,
                radius=11, border=2 if active else 1,
                border_color=palette.accent if active else palette.border_soft,
            )
            preview = pg.Rect(rect.x + 9, rect.y + 9, 112, max(40, card_h - 18))
            draw_layout_preview(surface, preview, palette, info.key)
            tx = preview.right + 12
            book.text(
                surface, info.name, (tx, rect.y + 10), family="display", size=17,
                color=palette.text, bold=True, max_width=rect.right - tx - 10,
            )
            book.paragraph(
                surface, info.description, pg.Rect(tx, rect.y + 36, rect.right - tx - 10, max(20, card_h - 44)),
                size=11, color=palette.text_muted, line_gap=1.22, max_lines=2,
            )
            if active:
                book.text(
                    surface, "ВЫБРАНО", (rect.right - 10, rect.y + 10),
                    family="body", size=9, color=palette.accent, bold=True, anchor="topright",
                )
            self.register_hit(f"settings.layout:{info.key}", rect)

    def _draw_pieces(self, surface, app, content):
        from .pieces import PIECE_STYLE_LIST

        palette, book = app.palette, app.fonts
        x, y, cw = content.x, content.y, content.width
        book.text(
            surface, "СТИЛЬ ШАШЕК — ПРЕВЬЮ С ПРОСТЫМИ И ДАМКАМИ",
            (x, y), family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 17
        gap = 10
        cw2 = (cw - gap) // 2
        rows = 3
        row_gap = 8
        card_h = (content.bottom - y - row_gap * (rows - 1)) // rows
        current = app.settings.pieces_style
        for index, info in enumerate(PIECE_STYLE_LIST):
            col, row = index % 2, index // 2
            rect = pg.Rect(x + col * (cw2 + gap), y + row * (card_h + row_gap), cw2, card_h)
            active = info.key == current
            rounded(
                surface, rect,
                palette.surface_alt if not active else palette.accent_soft,
                radius=11, border=2 if active else 1,
                border_color=palette.accent if active else palette.border_soft,
            )
            # Мини-превью 4 фигур: белая/чёрная простая и дамка.
            preview = pg.Rect(rect.x + 9, rect.y + 9, 112, max(40, card_h - 18))
            rounded(surface, preview, palette.surface, radius=8, border=1, border_color=palette.border_soft)
            radius = max(10, min(18, preview.height // 3))
            placements = ((WHITE, False, 28, 28), (BLACK, False, 80, 28), (WHITE, True, 28, 70), (BLACK, True, 80, 70))
            for color, king, dx, dy in placements:
                surf, ax, ay = app.renderer.piece_surface(
                    Piece(color, king), radius, palette, info.key
                )
                cx = preview.x + int(preview.width * dx / 112)
                cy = preview.y + int(preview.height * dy / 100)
                surface.blit(surf, (int(cx - ax), int(cy - ay)))
            tx = preview.right + 12
            book.text(
                surface, info.name, (tx, rect.y + 10), family="display", size=17,
                color=palette.text, bold=True, max_width=rect.right - tx - 10,
            )
            book.paragraph(
                surface, info.description, pg.Rect(tx, rect.y + 36, rect.right - tx - 10, max(20, card_h - 44)),
                size=11, color=palette.text_muted, line_gap=1.22, max_lines=2,
            )
            if active:
                book.text(
                    surface, "ВЫБРАНО", (rect.right - 10, rect.y + 10),
                    family="body", size=9, color=palette.accent, bold=True, anchor="topright",
                )
            self.register_hit(f"settings.piece_style:{info.key}", rect)

    def _draw_hint(self, surface, app, content):
        palette, book = app.palette, app.fonts
        settings = app.settings
        x, y, cw = content.x, content.y, content.width
        gap = 10
        row_w = (cw - gap) // 2
        row_h = 38
        for index, (field, label) in enumerate(self.HINT_TOGGLES):
            col, row = index % 2, index // 2
            rect = pg.Rect(x + col * (row_w + gap), y + row * (row_h + 7), row_w, row_h)
            self._toggle_row(surface, app, rect, field, label, book, palette)
        y += 2 * (row_h + 7) + 8
        # Время расчёта.
        book.text(
            surface, "ВРЕМЯ РАСЧЁТА", (x, y), family="body", size=10,
            color=palette.text_faint, bold=True,
        )
        y += 15
        minus = pg.Rect(x, y, 40, 36)
        plus = pg.Rect(x + 48, y, 40, 36)
        draw_button(surface, book, palette, minus, "−", style="secondary", hovered=minus.collidepoint(app.mouse_pos), font_size=18)
        draw_button(surface, book, palette, plus, "+", style="secondary", hovered=plus.collidepoint(app.mouse_pos), font_size=18)
        self.register_hit("settings.hint_time:dec", minus)
        self.register_hit("settings.hint_time:inc", plus)
        book.text(
            surface, f"{settings.hint_time_budget:.1f} с  ·  глубина до 12, итеративное углубление",
            (plus.right + 12, minus.centery), family="body", size=12,
            color=palette.text, anchor="midleft", max_width=cw - plus.right - 12 + x - 4,
        )
        y += 50
        # Горячая клавиша.
        book.text(
            surface, "ГОРЯЧАЯ КЛАВИША ПОДСКАЗКИ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 15
        key_rect = pg.Rect(x, y, cw - 216, 36)
        rounded(surface, key_rect, palette.surface_alt, radius=10, border=1, border_color=palette.border_soft)
        key_label = (
            "Нажмите новую клавишу… (Esc — отмена)"
            if self.hotkey_capture
            else f"Сейчас: {settings.hint_hotkey.upper()}   ·   нажмите, чтобы переназначить"
        )
        book.text(
            surface, key_label, (key_rect.x + 12, key_rect.centery),
            family="body", size=12,
            color=palette.accent if self.hotkey_capture else palette.text,
            anchor="midleft", max_width=key_rect.width - 24,
        )
        assign = pg.Rect(key_rect.right + 10, key_rect.y, 190, 36)
        draw_button(
            surface, book, palette, assign, "Назначить клавишу", icon="edit",
            style="primary", hovered=assign.collidepoint(app.mouse_pos),
            font_size=12, icon_size=15,
        )
        self.register_hit("settings.hint_hotkey", key_rect)
        self.register_hit("settings.hint_hotkey", assign)
        y += 48
        # Возможности и ограничения.
        if settings.hint_only_in_tutorial:
            status = "Подсказка сейчас доступна только в уроках."
        elif not settings.hint_enabled:
            status = "Подсказка выключена — клавиша H не запускает расчёт."
        else:
            status = "Клавиша H работает в партии; в обучении — как «Показать решение»."
        book.text(surface, status, (x, y), family="body", size=12, color=palette.text, max_width=cw)
        y += 20
        info = (
            "Расчёт идёт в отдельном потоке с индикатором «Думаю…»; повторное нажатие H "
            "отменяет и перезапускает поиск. Не чаще одной подсказки в 3 секунды. "
            "В сетевой игре подсказка отключена. Если оценка выключена, текст остаётся без числа."
        )
        book.paragraph(
            surface, info, pg.Rect(x, y, cw, max(40, content.bottom - y)),
            size=11, color=palette.text_muted, line_gap=1.28,
        )
        book.text(
            surface, "Оценка: положительная — в вашу пользу, отрицательная — в пользу соперника. "
                    "Равноценные ходы подсвечиваются все.",
            (x, y + 54), family="body", size=10, color=palette.text_faint, max_width=cw,
        )


__all__ = ["SettingsModal"]
