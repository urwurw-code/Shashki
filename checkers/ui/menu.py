"""Главное меню и экран выбора уровня ИИ."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from .. import storage
from ..ai import AI_LEVELS, get_level
from ..engine import RUSSIAN, RuleEngine, VARIANTS, VARIANT_LIST, get_variant, parse_square
from .base import Scene
from .board_view import make_geometry
from .theme import mix
from .topbar import draw_top_bar, handle_common_action
from .widgets import (
    draw_button,
    draw_pill,
    draw_shadow,
    paint_background,
    rounded,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


class MenuScene(Scene):
    """Главный экран: выбор режима, редактор, загрузка и справка."""

    def __init__(self) -> None:
        super().__init__()
        # Небольшая красивая позиция из дебютной линии для оформления.
        engine = RuleEngine(RUSSIAN)
        position = engine.initial_position()
        last_move = None
        for notation in ("c3-d4", "b6-a5", "d2-c3"):
            move = next(
                (m for m in engine.legal_moves(position) if m.notation() == notation),
                None,
            )
            if move is None:
                break
            position = engine.apply_move(position, move)
            last_move = move
        self.demo_position = position
        self.demo_last_move = last_move
        self.demo_selected = parse_square("d6")
        destinations: dict[tuple[int, int], bool] = {}
        for move in engine.legal_moves(position):
            if move.start == self.demo_selected:
                destinations[move.end] = destinations.get(move.end, False) or move.is_capture
        self.demo_destinations = list(destinations.items())

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.KEYDOWN:
            if event.key in (pg.K_1, pg.K_KP1):
                self.on_action("ai", app)
            elif event.key in (pg.K_2, pg.K_KP2):
                self.on_action("pvp", app)
            elif event.key in (pg.K_3, pg.K_KP3):
                self.on_action("editor", app)
            elif event.key in (pg.K_4, pg.K_KP4):
                self.on_action("tutorial", app)
            elif event.key in (pg.K_5, pg.K_KP5):
                self.on_action("network", app)
            elif event.key == pg.K_r:
                self.on_action("rules", app)
            elif event.key == pg.K_s:
                self.on_action("settings", app)
        elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "ai":
            app.show_difficulty()
        elif action == "pvp":
            app.prepare_pvp()
        elif action == "editor":
            app.open_editor()
        elif action == "tutorial":
            app.show_tutorial()
        elif action == "network":
            app.show_network()
        elif action == "load":
            app.open_load_dialog()

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        bar_h = draw_top_bar(surface, app, self)

        margin_x = _clamp(width * 0.047, 26, 70)
        gap = _clamp(width * 0.035, 20, 54)
        right_col_w = _clamp(width * 0.36, 322, 500)
        left_w = width - margin_x * 2 - gap - right_col_w
        left_x = margin_x
        compact = height < 720
        normal = not compact

        # ----- декоративная доска справа -----
        side = min(right_col_w, height - bar_h - (72 if normal else 54))
        col_x = width - margin_x - right_col_w
        area = pg.Rect(
            col_x + (right_col_w - side) // 2,
            bar_h + (height - bar_h - side) // 2,
            side,
            side,
        )
        geom = make_geometry(area, show_coords=True)
        # Цветные подложки, выглядывающие из-под рамки.
        rounded(
            surface, geom.frame.move(15, -15), mix(palette.bg, palette.accent, 0.20),
            radius=28, border=1, border_color=mix(palette.bg, palette.accent, 0.40),
        )
        rounded(
            surface, geom.frame.move(-14, 15), mix(palette.bg, palette.teal, 0.12),
            radius=28, border=1, border_color=mix(palette.bg, palette.teal, 0.28),
        )
        app.renderer.draw(
            surface, book, palette, geom, self.demo_position,
            selected=self.demo_selected, destinations=self.demo_destinations,
            last_move=self.demo_last_move, show_hints=True,
            piece_style=app.settings.pieces_style,
        )
        # Небольшая плашка «Ход чёрных» на рамке.
        turn_text = "Ход белых" if self.demo_position.turn == "white" else "Ход чёрных"
        badge_w = 34 + book.measure(turn_text, family="body", size=13, bold=True)[0] + 26
        badge = pg.Rect(geom.frame.x + 18, geom.frame.y - 15, badge_w, 38)
        draw_shadow(surface, badge, radius=12, offset=4, alpha_value=palette.shadow_alpha)
        rounded(
            surface, badge, palette.surface_alt, radius=12, border=1,
            border_color=palette.border,
        )
        dot_color = palette.piece_white_base if self.demo_position.turn == "white" else palette.piece_black_base
        pg.draw.circle(surface, palette.border, (badge.x + 21, badge.centery), 7)
        pg.draw.circle(surface, dot_color, (badge.x + 21, badge.centery), 5)
        book.text(
            surface, turn_text, (badge.x + 35, badge.centery),
            family="body", size=13, color=palette.text, bold=True, anchor="midleft",
        )

        # ----- текстовый блок слева -----
        estimated = 466 if compact else 526
        y = bar_h + max(12, (height - bar_h - estimated) // 2 - 8)
        draw_pill(
            surface, book, palette, left_x, y,
            "НАСТОЛЬНАЯ КЛАССИКА · 64 КЛЕТКИ",
            bg=palette.accent_soft, fg=palette.accent, size=10, pad_x=12, pad_y=7,
        )
        y += 25 + (14 if normal else 10)

        title_size = _clamp(height * 0.115, 66, 98)
        book.text(
            surface, "Шашки", (left_x - 4, y),
            family="display", size=title_size, color=palette.text, bold=True,
        )
        y += int(title_size * 1.06)
        subtitle_size = _clamp(title_size * 0.34, 23, 33)
        book.text(
            surface, "Искусство точного хода", (left_x, y),
            family="display", size=subtitle_size, color=palette.accent, italic=True,
        )
        y += int(subtitle_size * 1.25) + (14 if normal else 8)

        description = (
            f"Классическая игра в современном исполнении: {len(VARIANT_LIST)} вариантов "
            f"правил, десять уровней ИИ, интерактивное обучение из "
            f"{app.tutorial_progress.total} уроков и сетевая игра по локальной сети."
        )
        desc_size = 16 if normal else 14
        desc_lines = book.wrapped(description, min(left_w, 540), family="body", size=desc_size)
        line_h = int(book.font("body", desc_size).get_linesize() * 1.34)
        book.paragraph(
            surface, description, pg.Rect(left_x, y, min(left_w, 540), line_h * 4 + 4),
            size=desc_size, color=palette.text_muted, line_gap=1.34,
        )
        y += len(desc_lines) * line_h + (18 if normal else 12)

        # Короткие особенности.
        feature_y = y
        feature_x = left_x
        features = (
            (f"{len(VARIANT_LIST)} вариантов правил", palette.accent_soft, palette.accent, "book", None),
            ("10 уровней ИИ", palette.teal_soft, palette.teal, "robot", None),
            ("Обучение", palette.surface_alt, palette.text_muted, "book", palette.border_soft),
        )
        for text, bg, fg, icon, border in features:
            if feature_x > left_x and feature_x > left_x + left_w - 80:
                break
            w = draw_pill(
                surface, book, palette, feature_x, feature_y, text,
                bg=bg, fg=fg, size=11, pad_x=10, pad_y=7, icon=icon, border=border,
            )
            feature_x += w + 8
        y += 33 + (20 if normal else 13)

        # Главные действия.
        primary_h = 56 if normal else 50
        gap_small = 12
        ai_w = min(282, int((left_w - gap_small) * 0.55))
        pvp_w = min(252, left_w - gap_small - ai_w)
        ai_rect = pg.Rect(left_x, y, ai_w, primary_h)
        pvp_rect = pg.Rect(ai_rect.right + gap_small, y, pvp_w, primary_h)
        draw_button(
            surface, book, palette, ai_rect, "Играть с ИИ", icon="robot",
            style="primary", hovered=ai_rect.collidepoint(app.mouse_pos),
            font_size=16 if normal else 15, icon_size=22,
        )
        draw_button(
            surface, book, palette, pvp_rect, "Игра вдвоём", icon="users",
            style="secondary", hovered=pvp_rect.collidepoint(app.mouse_pos),
            font_size=16 if normal else 15, icon_size=21,
        )
        self.register_hit("ai", ai_rect)
        self.register_hit("pvp", pvp_rect)
        y += primary_h + 12

        secondary_h = 44 if normal else 40
        row_gap = 10 if normal else 8
        tutorial_w = min(220, int((left_w - gap_small) * 0.50))
        editor_w = min(220, left_w - gap_small - tutorial_w)
        tutorial_rect = pg.Rect(left_x, y, tutorial_w, secondary_h)
        editor_rect = pg.Rect(tutorial_rect.right + gap_small, y, editor_w, secondary_h)
        draw_button(
            surface, book, palette, tutorial_rect, "Обучение", icon="book",
            style="secondary", hovered=tutorial_rect.collidepoint(app.mouse_pos),
            font_size=14, icon_size=18,
        )
        draw_button(
            surface, book, palette, editor_rect, "Редактор поля", icon="edit",
            style="secondary", hovered=editor_rect.collidepoint(app.mouse_pos),
            font_size=14, icon_size=18,
        )
        self.register_hit("tutorial", tutorial_rect)
        self.register_hit("editor", editor_rect)
        y += secondary_h + row_gap

        network_w = min(220, int((left_w - gap_small) * 0.50))
        load_w = min(228, left_w - gap_small - network_w)
        network_rect = pg.Rect(left_x, y, network_w, secondary_h)
        load_rect = pg.Rect(network_rect.right + gap_small, y, load_w, secondary_h)
        save_exists = bool(storage.list_saved_games(app.data_dir))
        draw_button(
            surface, book, palette, network_rect, "Сетевая игра", icon="network",
            style="secondary", hovered=network_rect.collidepoint(app.mouse_pos),
            font_size=14, icon_size=19,
        )
        draw_button(
            surface, book, palette, load_rect, "Загрузить партию", icon="folder",
            style="secondary", enabled=save_exists,
            hovered=save_exists and load_rect.collidepoint(app.mouse_pos),
            font_size=14, icon_size=18,
        )
        self.register_hit("network", network_rect)
        if save_exists:
            self.register_hit("load", load_rect)
        y += secondary_h + (14 if normal else 9)

        current_variant = get_variant(app.settings.variant)
        hint = f"Текущие правила: {current_variant.name}"
        if not save_exists:
            hint += "  ·  сохранённых партий пока нет"
        book.text(
            surface, hint, (left_x, y),
            family="body", size=12, color=palette.text_faint,
            max_width=left_w,
        )


class DifficultyScene(Scene):
    """Экран выбора варианта правил и уровня ИИ (1–10)."""

    def __init__(
        self, selected_level: int | None = None, variant_key: str | None = None
    ) -> None:
        super().__init__()
        self.selected_level = selected_level
        self.variant_key = variant_key
        self._last_click: tuple[int | None, float] = (None, 0.0)

    def enter(self, app: "App") -> None:
        super().enter(app)
        if self.selected_level is None:
            self.selected_level = app.settings.ai_level
        if self.variant_key is None:
            self.variant_key = app.settings.variant
        self.selected_level = max(1, min(10, int(self.selected_level)))
        if self.variant_key not in VARIANTS:
            self.variant_key = app.settings.variant

    def _select(self, level: int, app: "App") -> None:
        self.selected_level = max(1, min(10, int(level)))
        app.update_setting("ai_level", self.selected_level)

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.KEYDOWN:
            if event.key == pg.K_ESCAPE:
                app.show_menu()
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.on_action("start", app)
            elif event.key in (pg.K_LEFT, pg.K_a):
                self._select_move(-1, app)
            elif event.key in (pg.K_RIGHT, pg.K_d):
                self._select_move(1, app)
            elif event.key in (pg.K_UP, pg.K_w):
                self._select_move(-2, app)
            elif event.key in (pg.K_DOWN, pg.K_s):
                self._select_move(2, app)
            elif event.key in (pg.K_1, pg.K_2, pg.K_3, pg.K_4, pg.K_5, pg.K_6, pg.K_7, pg.K_8, pg.K_9):
                self._select(event.key - pg.K_0, app)
                app.sound.play("click")
            elif event.key in (pg.K_0, pg.K_KP0):
                self._select(10, app)
                app.sound.play("click")
        elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)

    def _select_move(self, delta: int, app: "App") -> None:
        assert self.selected_level is not None
        self._select(self.selected_level + delta, app)
        app.sound.play("click")

    def update(self, dt: float, app: "App") -> None:
        # Настройки могли измениться в модальном окне — синхронизируем выбор.
        if app.modal is None:
            self.selected_level = app.settings.ai_level
            self.variant_key = app.settings.variant

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "back":
            app.show_menu()
        elif action == "start":
            assert self.selected_level is not None and self.variant_key is not None
            app.prepare_ai_game(self.selected_level, self.variant_key)
        elif action.startswith("variant:"):
            key = action.split(":", 1)[1]
            if key in VARIANTS:
                self.variant_key = key
                app.update_setting("variant", key)
        elif action.startswith("level:"):
            try:
                level = int(action.split(":", 1)[1])
            except ValueError:
                return
            now = time.monotonic()
            if self._last_click[0] == level and now - self._last_click[1] <= 0.36:
                self._last_click = (None, 0.0)
                self._select(level, app)
                self.on_action("start", app)
                return
            self._select(level, app)
            self._last_click = (level, now)

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        bar_h = draw_top_bar(surface, app, self, show_back=True)
        normal = height >= 740
        margin_x = _clamp(width * 0.043, 24, 58)
        content_w = width - margin_x * 2
        content_top = bar_h + (24 if normal else 13)
        title_size = 34 if normal else 28
        assert self.selected_level is not None and self.variant_key is not None

        book.text(
            surface, "Игра против ИИ", (margin_x, content_top),
            family="display", size=title_size, color=palette.text, bold=True,
        )
        book.text(
            surface, "Выберите характер соперника — от случайных ходов до глубокого расчёта.",
            (margin_x, content_top + title_size + 6),
            family="body", size=13, color=palette.text_muted,
            max_width=content_w - 160,
        )
        # Счётчик уровней справа от заголовка.
        count_text = "10 уровней"
        count_w = book.measure(count_text, family="body", size=11, bold=True)[0] + 26
        draw_pill(
            surface, book, palette, width - margin_x - count_w,
            content_top + 8, count_text, bg=palette.accent_soft, fg=palette.accent,
            size=11, pad_x=12, pad_y=7,
        )

        y = content_top + title_size + (40 if normal else 33)
        chip_gap = 10
        chip_h = 42 if normal else 38
        chip_w = (content_w - chip_gap * (len(VARIANT_LIST) - 1)) // len(VARIANT_LIST)
        for index, variant in enumerate(VARIANT_LIST):
            rect = pg.Rect(margin_x + index * (chip_w + chip_gap), y, chip_w, chip_h)
            active = variant.key == self.variant_key
            draw_button(
                surface, book, palette, rect, variant.short_name,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=14 if normal else 13, bold=active, radius=12,
            )
            self.register_hit(f"variant:{variant.key}", rect)
        y += chip_h + 8
        variant = get_variant(self.variant_key)
        book.text(
            surface, f"{variant.name}  ·  {variant.tagline}",
            (margin_x + 2, y), family="body", size=12, color=palette.text_muted,
            max_width=content_w,
        )
        y += (24 if normal else 18)

        footer_h = 54 if normal else 48
        footer_y = height - (22 if normal else 14) - footer_h
        grid_top = y
        grid_bottom = footer_y - 12
        grid_h = grid_bottom - grid_top
        row_gap = max(6, min(10, grid_h // 42))
        row_h = max(54, (grid_h - row_gap * 4) // 5)
        col_gap = 16 if normal else 12
        card_w = (content_w - col_gap) // 2

        for spec in AI_LEVELS:
            index = spec.level - 1
            row, col = divmod(index, 2)
            rect = pg.Rect(
                margin_x + col * (card_w + col_gap),
                grid_top + row * (row_h + row_gap),
                card_w,
                row_h,
            )
            active = spec.level == self.selected_level
            hovered = rect.collidepoint(app.mouse_pos)
            if active:
                fill = mix(palette.surface, palette.accent_soft, 0.48)
                border_color = palette.accent
            else:
                fill = palette.surface_high if hovered else palette.surface
                border_color = palette.border if hovered else palette.border_soft
            rounded(
                surface, rect, fill, radius=14,
                border=2 if active else 1, border_color=border_color,
            )
            if active:
                bar = pg.Rect(rect.x + 1, rect.y + 13, 3, rect.height - 26)
                rounded(surface, bar, palette.accent, radius=2)

            badge = max(30, min(42, row_h - 18))
            badge_center = (rect.x + 12 + badge // 2, rect.centery)
            pg.draw.circle(
                surface, palette.accent if active else palette.accent_soft,
                badge_center, badge // 2,
            )
            book.text(
                surface, str(spec.level), badge_center,
                family="display", size=max(15, int(badge * 0.52)),
                color=palette.accent_text if active else palette.accent,
                bold=True, anchor="center",
            )
            text_x = rect.x + 12 + badge + 12
            name_size = max(14, min(18, int(row_h * 0.22)))
            desc_size = max(11, min(13, int(row_h * 0.16)))
            text_total = int(name_size * 1.2) + int(desc_size * 1.3) + 3
            text_y = rect.centery - text_total // 2 - 1
            # Место под индикатор уровня справа вверху.
            text_w = rect.right - text_x - 82
            book.text(
                surface, spec.name, (text_x, text_y),
                family="body", size=name_size, color=palette.text, bold=True,
                max_width=text_w,
            )
            book.text(
                surface, spec.description, (text_x, text_y + int(name_size * 1.22)),
                family="body", size=desc_size, color=palette.text_muted,
                max_width=max(80, rect.right - text_x - 16),
            )
            # 10 маленьких сегментов сложности.
            dot_w, dot_h, dot_gap = 4, 4, 3
            total_dots = 10 * dot_w + 9 * dot_gap
            dots_x = rect.right - 14 - total_dots
            dots_y = rect.y + (14 if row_h >= 76 else 9)
            for i in range(10):
                dot_color = palette.accent if i < spec.level else palette.border
                rounded(
                    surface, pg.Rect(dots_x + i * (dot_w + dot_gap), dots_y, dot_w, dot_h),
                    dot_color, radius=2,
                )
            self.register_hit(f"level:{spec.level}", rect)

        # ----- нижняя панель выбора -----
        start_w = min(244, int(content_w * 0.31))
        start_rect = pg.Rect(width - margin_x - start_w, footer_y, start_w, footer_h)
        summary_w = content_w - start_w - 18
        spec = get_level(self.selected_level)
        book.text(
            surface, f"УРОВЕНЬ {spec.level} ИЗ 10", (margin_x, footer_y + 2),
            family="body", size=10, color=palette.accent, bold=True,
        )
        summary_y = footer_y + (17 if normal else 15)
        name_w = book.measure(spec.name, family="display", size=23 if normal else 20, bold=True)[0]
        book.text(
            surface, spec.name, (margin_x, summary_y),
            family="display", size=23 if normal else 20, color=palette.text, bold=True,
            max_width=summary_w,
        )
        if normal and summary_w - name_w > 130:
            book.text(
                surface, f"· {spec.description}", (margin_x + name_w + 12, summary_y + 9),
                family="body", size=12, color=palette.text_muted,
                max_width=summary_w - name_w - 18,
            )
        draw_button(
            surface, book, palette, start_rect, "Начать партию", icon="play",
            style="primary", hovered=start_rect.collidepoint(app.mouse_pos),
            font_size=16, icon_size=20,
        )
        self.register_hit("start", start_rect)
