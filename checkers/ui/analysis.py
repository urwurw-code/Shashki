"""Режим анализа: просмотр сохранённой партии с отмоткой ходов."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame as pg

from ..engine import BLACK, WHITE
from ..game import GameSession, HistoryEntry, SideSwitchEntry
from ..sides import color_word
from .base import Scene
from .board_view import BoardGeometry, make_geometry
from .topbar import draw_top_bar, handle_common_action
from .widgets import draw_button, draw_pill, paint_background, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


class AnalysisScene(Scene):
    """Просмотр партии без возможности продолжать ходы."""

    def __init__(self, session: GameSession) -> None:
        super().__init__()
        self.source = session
        self.total = len(session.timeline)
        self.index = self.total
        self._view_session: GameSession | None = None
        self._view_key: tuple[int, int] | None = None
        self._geometry: BoardGeometry | None = None
        self._active = False

    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self._view_key = None
        self._build_view()

    def exit(self, app: "App") -> None:
        self._active = False

    @property
    def view(self) -> GameSession:
        if self._view_session is None or self._view_key != (self.index, id(self.source)):
            self._build_view()
        assert self._view_session is not None
        return self._view_session

    def _build_view(self) -> None:
        source = self.source
        view = GameSession(
            source.variant,
            initial_position=source.initial_position,
            mode=source.mode,
            ai_level=source.ai_level,
            human_color=source.initial_human_color,
            players=source.initial_players,
        )
        move_entries = [entry for entry in source.timeline if isinstance(entry, HistoryEntry)]
        move_snapshots = [entry.before_clocks for entry in move_entries]
        move_index = 0
        for position_index, event in enumerate(source.timeline[: self.index]):
            if isinstance(event, SideSwitchEntry):
                view.switch_sides()
            else:
                view.clocks[WHITE], view.clocks[BLACK] = event.before_clocks
                view.apply_move(event.move, by_ai=event.by_ai)
                move_index += 1
        # Часы в режиме анализа показываем как в исходной партии перед
        # следующим ходом (или финальные, если мы в конце).
        if move_index < len(move_snapshots):
            next_entry = next(
                entry for entry in source.timeline[self.index:]
                if isinstance(entry, HistoryEntry)
            )
            view.clocks[WHITE], view.clocks[BLACK] = next_entry.before_clocks
        else:
            view.clocks[WHITE] = source.clocks[WHITE]
            view.clocks[BLACK] = source.clocks[BLACK]
        self._view_session = view
        self._view_key = (self.index, id(source))

    def _set_index(self, value: int) -> None:
        new_index = max(0, min(self.total, int(value)))
        if new_index != self.index:
            self.index = new_index
            self._view_key = None

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.KEYDOWN:
            if event.key == pg.K_ESCAPE:
                app.show_menu()
            elif event.key in (pg.K_LEFT, pg.K_UP, pg.K_PAGEUP):
                self._set_index(self.index - 1)
            elif event.key in (pg.K_RIGHT, pg.K_DOWN, pg.K_PAGEDOWN):
                self._set_index(self.index + 1)
            elif event.key == pg.K_HOME:
                self._set_index(0)
            elif event.key == pg.K_END:
                self._set_index(self.total)
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                app.show_menu()
        elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action in ("back", "analysis.menu"):
            app.show_menu()
        elif action == "analysis.start":
            self._set_index(0)
        elif action == "analysis.prev":
            self._set_index(self.index - 1)
        elif action == "analysis.next":
            self._set_index(self.index + 1)
        elif action == "analysis.end":
            self._set_index(self.total)

    # ------------------------------------------------------------------ отрисовка
    def _last_move(self):
        last = None
        for event in self.source.timeline[: self.index]:
            if isinstance(event, HistoryEntry):
                last = event.move
        return last

    def _event_caption(self) -> str:
        if self.index == 0:
            return "Начальная позиция"
        event = self.source.timeline[self.index - 1]
        if isinstance(event, SideSwitchEntry):
            return f"Смена стороны: ходят {color_word(self.view.turn)}"
        mover = "белые" if event.mover == WHITE else "чёрные"
        return f"{event.notation} ({mover})"

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        compact = height < 720
        view = self.view
        bar_h = draw_top_bar(surface, app, self, show_back=True, title="Анализ партии")
        margin_x = _clamp(width * 0.025, 16, 32)
        top = bar_h + _clamp(height * 0.022, 13, 22)
        bottom = height - _clamp(height * 0.025, 14, 22)
        sidebar_w = _clamp(width * 0.32, 310, 400)
        gutter = _clamp(width * 0.022, 16, 24)
        board_area = pg.Rect(
            margin_x, top, width - margin_x * 2 - sidebar_w - gutter, bottom - top
        )
        geom = make_geometry(
            board_area, flipped=app.settings.flip_board,
            show_coords=app.settings.show_coordinates,
        )
        app.renderer.draw(
            surface, book, palette, geom, view.position,
            selected=None, destinations=(), capture_origins=(),
            last_move=self._last_move(), show_hints=False,
            piece_style=app.settings.pieces_style,
        )
        sidebar_x = width - margin_x - sidebar_w
        pad = 14 if compact else 18
        # ----- верхняя карточка -----
        info_h = 250 if compact else 280
        info = pg.Rect(sidebar_x, top, sidebar_w, info_h)
        rounded(surface, info, palette.surface, radius=18, border=1, border_color=palette.border_soft)
        x = info.x + pad
        iw = info.width - pad * 2
        y = info.y + pad - 1
        book.text(
            surface, "РЕЖИМ АНАЛИЗА", (x, y),
            family="body", size=10, color=palette.accent, bold=True,
        )
        y += 20
        book.text(
            surface, self.source.variant.name, (x, y),
            family="display", size=20 if compact else 23, color=palette.text, bold=True,
            max_width=iw - 88,
        )
        pill = "ПРОСМОТР"
        pill_w = book.measure(pill, family="body", size=9, bold=True)[0] + 20
        draw_pill(
            surface, book, palette, info.right - pad - pill_w, y + 2,
            pill, bg=palette.teal_soft, fg=palette.teal, size=9, pad_x=9, pad_y=5,
        )
        y += 31 if compact else 36
        players = view.players
        book.text(
            surface, f"Белые: {players[WHITE].name}", (x, y),
            family="body", size=12, color=palette.text_muted, max_width=iw, bold=True,
        )
        y += 18
        book.text(
            surface, f"Чёрные: {players[BLACK].name}", (x, y),
            family="body", size=12, color=palette.text_muted, max_width=iw, bold=True,
        )
        y += 22
        step_text = f"Событие {self.index} из {self.total}"
        book.text(
            surface, step_text, (x, y), family="body", size=11, color=palette.accent, bold=True,
        )
        y += 19
        book.text(
            surface, self._event_caption(), (x, y),
            family="body", size=12 if compact else 13, color=palette.text, max_width=iw,
        )
        y += 21
        if self.view.turn is not None:
            book.text(
                surface, f"Ход: {color_word(self.view.turn)}", (x, y),
                family="body", size=11, color=palette.text_muted, max_width=iw,
            )
        y += 22
        if self.source.outcome is not None and self.index == self.total:
            winner = self.source.outcome.winner
            result = "Ничья" if winner is None else (
                "Победа белых" if winner == WHITE else "Победа чёрных"
            )
            book.text(
                surface, result, (x, y), family="body", size=12,
                color=palette.teal, bold=True, max_width=iw,
            )
        else:
            book.text(
                surface, "Просмотр без продолжения партии.", (x, y),
                family="body", size=11, color=palette.text_faint, max_width=iw,
            )
        # ----- кнопки навигации -----
        gap = 8
        btn_h = 38 if compact else 42
        btn_w = (iw - gap) // 2
        rows = (
            (("analysis.start", "В начало", "chevron_left", self.index > 0),
             ("analysis.prev", "Назад", "chevron_left", self.index > 0)),
            (("analysis.next", "Вперёд", "chevron_right", self.index < self.total),
             ("analysis.end", "В конец", "chevron_right", self.index < self.total)),
        )
        btn_top = top + info_h + 10
        for row_index, pair in enumerate(rows):
            for col_index, (action, label, icon, enabled) in enumerate(pair):
                rect = pg.Rect(
                    sidebar_x + col_index * (btn_w + gap),
                    btn_top + row_index * (btn_h + gap),
                    btn_w, btn_h,
                )
                draw_button(
                    surface, book, palette, rect, label, icon=icon,
                    style="secondary", enabled=enabled,
                    hovered=enabled and rect.collidepoint(app.mouse_pos),
                    font_size=12 if compact else 13, icon_size=16,
                )
                if enabled:
                    self.register_hit(action, rect)
        menu_y = btn_top + 2 * (btn_h + gap) + 4
        menu_rect = pg.Rect(sidebar_x, menu_y, sidebar_w, btn_h)
        draw_button(
            surface, book, palette, menu_rect, "В главное меню", icon="home",
            style="secondary", hovered=menu_rect.collidepoint(app.mouse_pos),
            font_size=12 if compact else 13, icon_size=16,
        )
        self.register_hit("analysis.menu", menu_rect)
        # ----- список событий (прокручиваемый) -----
        list_top = menu_y + btn_h + 10
        list_rect = pg.Rect(sidebar_x, list_top, sidebar_w, bottom - list_top)
        if list_rect.height >= 60:
            rounded(surface, list_rect, palette.surface, radius=16, border=1, border_color=palette.border_soft)
            book.text(
                surface, "ИСТОРИЯ", (list_rect.x + pad, list_rect.y + 10),
                family="body", size=9, color=palette.text_faint, bold=True,
            )
            row_h = 24
            visible = max(1, (list_rect.height - 34) // row_h)
            first = max(0, min(self.index - visible // 2, max(0, self.total - visible + 1)))
            clip = pg.Rect(list_rect.x + 6, list_rect.y + 30, list_rect.width - 12, list_rect.height - 36)
            old_clip = surface.get_clip()
            surface.set_clip(clip)
            for row_index, event in enumerate(self.source.timeline[first: first + visible]):
                number = first + row_index + 1
                yy = clip.y + row_index * row_h
                active = number == self.index
                if active:
                    rounded(
                        surface, pg.Rect(clip.x, yy - 1, clip.width, row_h - 2),
                        palette.accent_soft, radius=6,
                    )
                if isinstance(event, SideSwitchEntry):
                    caption = f"{number}. Смена стороны"
                else:
                    caption = f"{number}. {event.notation}"
                book.text(
                    surface, caption, (clip.x + 6, yy + 3),
                    family="body", size=11, color=palette.accent if active else palette.text_muted,
                    bold=active, max_width=clip.width - 12,
                )
            surface.set_clip(old_clip)
