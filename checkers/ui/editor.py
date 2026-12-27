"""Редактор игрового поля: расстановка шашек, валидация и запуск партии."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame as pg

from ..engine import (
    BLACK,
    WHITE,
    Board,
    Color,
    Piece,
    Position,
    RuleVariant,
    VARIANTS,
    VARIANT_LIST,
    get_variant,
    is_dark,
    opponent,
    promotion_row,
    validate_position,
)
from ..game import (
    EditorPosition,
    SaveError,
    load_editor_position,
    save_editor_position,
)
from .base import Scene
from .board_view import BoardGeometry, make_geometry
from .theme import mix
from .topbar import draw_top_bar, handle_common_action
from .widgets import (
    draw_button,
    draw_icon,
    draw_shadow,
    paint_background,
    rounded,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


TOOLS: tuple[tuple[str, str, str, Color | None, bool], ...] = (
    ("w", "Шашка", "Белая шашка", WHITE, False),
    ("W", "Дамка", "Белая дамка", WHITE, True),
    ("b", "Шашка", "Чёрная шашка", BLACK, False),
    ("B", "Дамка", "Чёрная дамка", BLACK, True),
    ("erase", "Ластик", "Ластик", None, False),
)
TOOL_INFO = {key: (label, color, king) for key, _short, label, color, king in TOOLS}


class EditorScene(Scene):
    """Экран редактирования позиции и запуска партии из неё."""

    def __init__(
        self,
        board: Board | None = None,
        turn: Color = WHITE,
        variant_key: str | None = None,
    ) -> None:
        super().__init__()
        self.board: Board = board if board is not None else Board.start()
        self.turn: Color = turn if turn in (WHITE, BLACK) else WHITE
        self.variant_key: str = variant_key if variant_key in VARIANTS else "russian"
        self.tool = "w"
        self.errors: list[str] = []
        self.variant: RuleVariant = get_variant(self.variant_key)
        self.cursor: tuple[int, int] | None = None
        self.keyboard_mode = False
        self._geometry: BoardGeometry | None = None
        self._active = False
        self._revalidate()

    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self._revalidate()

    def exit(self, app: "App") -> None:
        self._active = False

    def _revalidate(self) -> None:
        self.variant = get_variant(self.variant_key)
        self.errors = validate_position(self.board, self.turn, self.variant)

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.MOUSEMOTION:
            if self.keyboard_mode:
                self.keyboard_mode = False
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button in (1, 3):
            if event.button == 1:
                action = self.hit_action(event.pos)
                if action is not None:
                    self.on_action(action, app)
                    return
            if self._geometry is not None:
                coord = self._geometry.coord_at(event.pos)
                if coord is not None:
                    self.keyboard_mode = False
                    self._apply_tool(coord, app, force_erase=(event.button == 3))
            return
        if event.type != pg.KEYDOWN:
            return
        key = event.key
        if key == pg.K_ESCAPE:
            if self.cursor is not None:
                self.cursor = None
                self.keyboard_mode = False
            else:
                app.show_menu()
        elif key in (pg.K_1, pg.K_2, pg.K_3, pg.K_4, pg.K_5):
            self.tool = TOOLS[key - pg.K_1][0]
            app.sound.play("click")
        elif key == pg.K_t:
            self._set_turn(opponent(self.turn))
            app.sound.play("click")
        elif key in (pg.K_LEFT, pg.K_a):
            self._move_cursor(0, -1, app)
        elif key in (pg.K_RIGHT, pg.K_d):
            self._move_cursor(0, 1, app)
        elif key in (pg.K_UP, pg.K_w):
            self._move_cursor(-1, 0, app)
        elif key in (pg.K_DOWN, pg.K_s):
            self._move_cursor(1, 0, app)
        elif key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
            self._activate_cursor(app)
        elif key == pg.K_DELETE or key == pg.K_BACKSPACE:
            if self.cursor is not None:
                self._erase_at(self.cursor, app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "back":
            app.show_menu()
        elif action.startswith("tool:"):
            key = action.split(":", 1)[1]
            if key in TOOL_INFO:
                self.tool = key
        elif action.startswith("turn:"):
            color = action.split(":", 1)[1]
            if color in (WHITE, BLACK):
                self._set_turn(color)
        elif action.startswith("variant:"):
            key = action.split(":", 1)[1]
            if key in VARIANTS:
                self.variant_key = key
                app.update_setting("variant", key)
                self._revalidate()
        elif action == "editor.clear":
            if self.board != Board.empty():
                self.board = Board.empty()
                self._revalidate()
                app.sound.play("undo")
        elif action == "editor.reset":
            if self.board != Board.start():
                self.board = Board.start()
                self.turn = WHITE
                self._revalidate()
                app.sound.play("move")
        elif action == "editor.save":
            self._save_position(app)
        elif action == "editor.load":
            self._load_position(app)
        elif action == "editor.start_ai":
            self._start(app, ai=True)
        elif action == "editor.start_pvp":
            self._start(app, ai=False)

    # ------------------------------------------------------------------ редактирование
    def _set_turn(self, color: Color) -> None:
        self.turn = color
        self._revalidate()

    def _erase_at(self, coord: tuple[int, int], app: "App") -> None:
        if self.board.at(coord) is None:
            return
        self.board = self.board.with_piece(coord, None)
        self._revalidate()
        app.sound.play("undo")

    def _apply_tool(
        self, coord: tuple[int, int], app: "App", *, force_erase: bool = False
    ) -> None:
        row, col = coord
        if not is_dark(row, col):
            app.toast("Шашки ставятся только на тёмные поля.", "info")
            return
        if force_erase or self.tool == "erase":
            self._erase_at(coord, app)
            return
        _short, color, king = TOOL_INFO[self.tool]
        assert color is not None
        existing = self.board.at(coord)
        replacing_same_color = existing is not None and existing.color == color
        if not replacing_same_color and self.board.count(color) >= 12:
            color_label = "белых" if color == WHITE else "чёрных"
            app.toast(f"В наборе уже 12 {color_label} шашек. Сначала удалите лишнюю.", "info")
            return
        promoted = False
        piece = Piece(color, king)
        if not piece.king and row == promotion_row(color):
            piece = Piece(color, True)
            promoted = True
        new_board = self.board.with_piece(coord, piece)
        if new_board == self.board:
            return
        self.board = new_board
        self._revalidate()
        app.sound.play("move")
        if promoted:
            app.toast("На последней линии простая шашка становится дамкой.", "info")

    def _start(self, app: "App", *, ai: bool) -> None:
        self._revalidate()
        if self.errors:
            first = self.errors[0]
            app.toast(f"Позиция пока не готова: {first}", "error")
            return
        position = Position(self.board, self.turn, 0)
        if ai:
            app.prepare_ai_game(
                app.settings.ai_level, self.variant_key, position=position
            )
        else:
            app.prepare_pvp(self.variant_key, position=position)

    def _save_position(self, app: "App") -> None:
        try:
            save_editor_position(
                EditorPosition(self.board, self.turn, self.variant_key),
                app.position_path,
            )
        except OSError as exc:
            app.toast(f"Не удалось сохранить позицию: {exc}", "error")
        else:
            app.toast("Позиция сохранена. Её можно загрузить в редакторе.", "success")

    def _load_position(self, app: "App") -> None:
        try:
            saved = load_editor_position(app.position_path)
        except SaveError as exc:
            app.toast(str(exc), "error")
            return
        self.board = saved.board
        self.turn = saved.turn
        self.variant_key = saved.variant_key
        app.update_setting("variant", self.variant_key)
        self._revalidate()
        app.sound.play("move")
        app.toast("Сохранённая позиция загружена в редактор.", "success")

    # ------------------------------------------------------------------ клавиатурный курсор
    def _move_cursor(self, d_view_row: int, d_view_col: int, app: "App") -> None:
        self.keyboard_mode = True
        if self.cursor is None:
            self.cursor = (4, 3) if is_dark(4, 3) else (4, 2)
            app.sound.play("click")
            return
        if self._geometry is not None:
            vr, vc = self._geometry.coord_to_view(self.cursor)
            vr = (vr + d_view_row) % 8
            vc = (vc + d_view_col) % 8
            self.cursor = self._geometry.view_to_coord(vr, vc)
        else:
            self.cursor = (
                (self.cursor[0] + d_view_row) % 8,
                (self.cursor[1] + d_view_col) % 8,
            )
        app.sound.play("click")

    def _activate_cursor(self, app: "App") -> None:
        if self.cursor is None:
            self.keyboard_mode = True
            self.cursor = (4, 3) if is_dark(4, 3) else (4, 2)
            return
        self._apply_tool(self.cursor, app)

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        bar_h = draw_top_bar(surface, app, self, show_back=True)

        margin_x = _clamp(width * 0.025, 16, 32)
        top = bar_h + _clamp(height * 0.022, 13, 22)
        bottom = height - _clamp(height * 0.025, 14, 22)
        content_h = bottom - top
        sidebar_w = _clamp(width * 0.28, 300, 374)
        gutter = _clamp(width * 0.022, 16, 28)
        board_area_w = width - margin_x * 2 - sidebar_w - gutter
        board_area = pg.Rect(margin_x, top, board_area_w, content_h)
        geom = make_geometry(
            board_area,
            flipped=app.settings.flip_board,
            show_coords=app.settings.show_coordinates,
        )
        self._geometry = geom
        sidebar_x = width - margin_x - sidebar_w
        small = content_h < 600

        hover_coord = geom.coord_at(app.mouse_pos)
        preview = None
        if self.keyboard_mode and self.cursor is not None:
            preview_coord = self.cursor
        elif hover_coord is not None and not self.keyboard_mode:
            preview_coord = hover_coord
        else:
            preview_coord = None
        if preview_coord is not None and is_dark(*preview_coord):
            if self.tool == "erase":
                preview = (preview_coord, None)
            else:
                _short, color, king = TOOL_INFO[self.tool]
                assert color is not None
                preview = (preview_coord, Piece(color, king))

        app.renderer.draw(
            surface, book, palette, geom,
            Position(self.board, self.turn, 0),
            show_hints=False,
            cursor=self.cursor if self.keyboard_mode else None,
            hover=hover_coord if not self.keyboard_mode else None,
            preview=preview,
            piece_style=app.settings.pieces_style,
        )

        # ----- панель редактора -----
        panel = pg.Rect(sidebar_x, top, sidebar_w, content_h)
        draw_shadow(
            surface, panel, radius=20, offset=5,
            alpha_value=max(28, palette.shadow_alpha // 2),
        )
        rounded(
            surface, panel, palette.surface, radius=20, border=1,
            border_color=palette.border_soft,
        )
        pad = 14 if small else 18
        px, py = panel.x + pad, panel.y + pad
        iw = panel.width - pad * 2
        gap = 9 if small else 13

        book.text(
            surface, "РЕДАКТОР ПОЛЯ", (px, py),
            family="body", size=10, color=palette.accent, bold=True,
        )
        py += 15
        book.text(
            surface, "Своя позиция", (px, py),
            family="display", size=25 if small else 28, color=palette.text, bold=True,
        )
        py += 32 if small else 37
        book.text(
            surface, "Расставьте шашки и начните партию с любого поля.",
            (px, py), family="body", size=11, color=palette.text_muted, max_width=iw,
        )
        py += 19 + gap

        # --- инструменты ---
        book.text(
            surface, "ИНСТРУМЕНТ", (px, py),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        py += 16
        tool_gap = 5
        tile_w = (iw - tool_gap * 4) // 5
        tile_h = 46 if small else 52
        for index, (key, short, _label, color, king) in enumerate(TOOLS):
            rect = pg.Rect(px + index * (tile_w + tool_gap), py, tile_w, tile_h)
            active = self.tool == key
            hovered = rect.collidepoint(app.mouse_pos)
            fill = palette.accent_soft if active else (palette.surface_high if hovered else palette.surface_alt)
            rounded(
                surface, rect, fill, radius=11, border=2 if active else 1,
                border_color=palette.accent if active else palette.border_soft,
            )
            cx, cy = rect.centerx, rect.y + (15 if small else 17)
            if key == "erase":
                draw_icon(surface, "trash", (cx, cy), 18, palette.danger)
            else:
                assert color is not None
                rim = palette.piece_white_rim if color == WHITE else palette.piece_black_rim
                body = palette.piece_white_base if color == WHITE else palette.piece_black_base
                r = 10 if small else 11
                pg.draw.circle(surface, rim, (cx, cy + 1), r)
                pg.draw.circle(surface, body, (cx, cy), r - 2)
                if king:
                    crown_color = palette.crown_white if color == WHITE else palette.crown_black
                    draw_icon(surface, "crown", (cx, cy), 14, crown_color)
            book.text(
                surface, short, (cx, rect.bottom - (9 if small else 10)),
                family="body", size=9, color=palette.accent if active else palette.text_muted,
                bold=active, anchor="center",
            )
            self.register_hit(f"tool:{key}", rect)
        py += tile_h + 5
        tool_desc = TOOL_INFO[self.tool][0]
        book.text(
            surface, f"Выбран инструмент: {tool_desc}", (px, py),
            family="body", size=11, color=palette.text_muted, max_width=iw,
        )
        py += 16 + gap

        # --- активная сторона ---
        book.text(
            surface, "АКТИВНАЯ СТОРОНА", (px, py),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        py += 16
        half = (iw - 8) // 2
        side_h = 36 if small else 38
        for index, (color, label) in enumerate(((WHITE, "Белые"), (BLACK, "Чёрные"))):
            rect = pg.Rect(px + index * (half + 8), py, half, side_h)
            active = self.turn == color
            draw_button(
                surface, book, palette, rect, label,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=13, bold=active, radius=10,
            )
            self.register_hit(f"turn:{color}", rect)
        py += side_h + gap

        # --- вариант правил ---
        book.text(
            surface, "ВАРИАНТ ПРАВИЛ", (px, py),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        py += 16
        var_gap = 5
        var_cols = 3
        var_w = (iw - var_gap * (var_cols - 1)) // var_cols
        var_h = 31 if small else 34
        for index, variant in enumerate(VARIANT_LIST):
            row, col = divmod(index, var_cols)
            rect = pg.Rect(
                px + col * (var_w + var_gap),
                py + row * (var_h + var_gap),
                var_w,
                var_h,
            )
            active = self.variant_key == variant.key
            draw_button(
                surface, book, palette, rect, variant.short_name,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=11, bold=active, radius=10,
            )
            self.register_hit(f"variant:{variant.key}", rect)
        rows = (len(VARIANT_LIST) + var_cols - 1) // var_cols
        py += rows * var_h + (rows - 1) * var_gap + gap

        # --- нижние кнопки прижаты к низу панели ---
        start_h = 40 if small else 44
        util_h = 34 if small else 38
        bottom_pad = 12 if small else 16
        start_y = panel.bottom - bottom_pad - start_h
        util2_y = start_y - 8 - util_h
        util1_y = util2_y - 6 - util_h
        val_bottom = util1_y - gap
        val_rect = pg.Rect(px, py, iw, max(38, val_bottom - py))
        self._draw_validation(surface, app, val_rect, small)

        # Утилиты: 2×2.
        u_gap = 8
        u_w = (iw - u_gap) // 2
        util_buttons = (
            (px, util1_y, "Очистить", "trash", "editor.clear", True),
            (px + u_w + u_gap, util1_y, "Начальная", "refresh", "editor.reset", True),
            (px, util2_y, "Сохранить", "save", "editor.save", True),
            (
                px + u_w + u_gap, util2_y, "Загрузить", "folder", "editor.load",
                app.position_path.exists(),
            ),
        )
        for bx, by, label, icon, action, enabled in util_buttons:
            rect = pg.Rect(bx, by, u_w, util_h)
            draw_button(
                surface, book, palette, rect, label, icon=icon,
                style="secondary", enabled=enabled,
                hovered=enabled and rect.collidepoint(app.mouse_pos),
                font_size=11 if small else 13, icon_size=15,
            )
            if enabled:
                self.register_hit(action, rect)

        # Запуск партии.
        can_start = not self.errors
        ai_w = int((iw - 8) * 0.58)
        pvp_w = iw - 8 - ai_w
        ai_rect = pg.Rect(px, start_y, ai_w, start_h)
        pvp_rect = pg.Rect(ai_rect.right + 8, start_y, pvp_w, start_h)
        ai_label = "Играть с ИИ"
        draw_button(
            surface, book, palette, ai_rect, ai_label, icon="robot",
            style="primary", enabled=can_start,
            hovered=can_start and ai_rect.collidepoint(app.mouse_pos),
            font_size=13 if small else 14, icon_size=18,
        )
        draw_button(
            surface, book, palette, pvp_rect, "Вдвоём", icon="users",
            style="secondary", enabled=can_start,
            hovered=can_start and pvp_rect.collidepoint(app.mouse_pos),
            font_size=13 if small else 14, icon_size=18,
        )
        if can_start:
            self.register_hit("editor.start_ai", ai_rect)
            self.register_hit("editor.start_pvp", pvp_rect)

    def _draw_validation(
        self, surface: pg.Surface, app: "App", rect: pg.Rect, small: bool
    ) -> None:
        palette, book = app.palette, app.fonts
        valid = not self.errors
        if valid:
            fill = mix(palette.surface_alt, palette.success_soft, 0.55)
            border_color = mix(palette.surface_alt, palette.success, 0.35)
            fg = palette.success
            title = "Позиция корректна"
            side_text = "белые" if self.turn == WHITE else "чёрные"
            details = [
                "Можно начинать партию.",
                f"На доске: белых — {self.board.count(WHITE)}, чёрных — {self.board.count(BLACK)}. Ходят {side_text}.",
                "Клик по тёмному полю ставит выбранную шашку, правая кнопка мыши удаляет её.",
                "В игре с ИИ вы играете белыми; если ходят чёрные, ИИ начнёт партию.",
            ]
        else:
            fill = mix(palette.surface_alt, palette.danger_soft, 0.60)
            border_color = mix(palette.surface_alt, palette.danger, 0.34)
            fg = palette.danger
            title = "Позиция пока не готова"
            details = self.errors
        rounded(surface, rect, fill, radius=12, border=1, border_color=border_color)
        pad = 10
        ix = rect.x + pad
        line_h = 14
        size = 11
        lines: list[str] = []
        for detail in details:
            wrapped = book.wrapped(
                ("• " if not valid else "") + detail,
                rect.width - pad * 2, family="body", size=size,
            )
            lines.extend(wrapped)
        header_h = 19
        max_lines = max(1, (rect.height - 15 - header_h) // line_h)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            if lines:
                lines[-1] = book.ellipsize(
                    lines[-1] + "…", rect.width - pad * 2, family="body", size=size
                )
        content_h = header_h + len(lines) * line_h
        top = rect.y + max(8, (rect.height - content_h) // 2)
        draw_icon(surface, "check" if valid else "info", (ix + 7, top + 8), 15, fg)
        book.text(
            surface, title, (ix + 20, top),
            family="body", size=11, color=fg, bold=True,
            max_width=rect.width - 36,
        )
        for index, line in enumerate(lines):
            book.text(
                surface, line, (ix, top + header_h + index * line_h),
                family="body", size=size,
                color=palette.text_muted if not valid else mix(palette.text_muted, palette.success, 0.2),
                max_width=rect.width - pad * 2,
            )
