"""Экраны обучения: каталог уроков и интерактивный урок."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from ..engine import Coord, Move, get_variant
from ..tutorial import LESSONS, TutorialSession
from .base import Scene
from .board_view import BoardGeometry, MoveAnimation, make_geometry
from .modals import RouteChoiceModal
from .theme import mix
from .topbar import draw_top_bar, handle_common_action
from .widgets import (
    draw_button,
    draw_icon,
    draw_pill,
    draw_shadow,
    paint_background,
    rounded,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


class TutorialScene(Scene):
    """Каталог уроков с прогрессом и прокруткой (13 уроков, включая поддавки)."""

    def __init__(self) -> None:
        super().__init__()
        self.scroll = 0
        self._max_scroll = 0
        self._grid_rect: pg.Rect | None = None

    def enter(self, app: "App") -> None:
        super().enter(app)
        self.scroll = 0

    def exit(self, app: "App") -> None:
        pass

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.KEYDOWN:
            if event.key == pg.K_ESCAPE:
                app.show_menu()
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.on_action("continue", app)
            elif event.key in (pg.K_DOWN, pg.K_PAGEDOWN):
                self.scroll = min(self._max_scroll, self.scroll + 80)
            elif event.key in (pg.K_UP, pg.K_PAGEUP):
                self.scroll = max(0, self.scroll - 80)
        elif event.type == pg.MOUSEWHEEL:
            if self._grid_rect is not None and self._grid_rect.collidepoint(app.mouse_pos):
                self.scroll = max(
                    0, min(self._max_scroll, self.scroll - int(event.y) * 52)
                )
        elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "back":
            app.show_menu()
        elif action == "continue":
            app.start_tutorial_lesson(app.tutorial_next_index())
        elif action.startswith("lesson:"):
            try:
                index = int(action.split(":", 1)[1])
            except ValueError:
                return
            if 0 <= index < len(LESSONS):
                app.start_tutorial_lesson(index)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        bar_h = draw_top_bar(surface, app, self, show_back=True, title="Обучение")
        compact = height < 720
        margin_x = _clamp(width * 0.04, 20, 54)
        content_w = width - margin_x * 2
        top = bar_h + (16 if compact else 22)
        heading_size = 30 if compact else 36
        book.text(
            surface, "Обучение", (margin_x, top),
            family="display", size=heading_size, color=palette.text, bold=True,
        )
        progress = app.tutorial_progress
        progress_text = f"Пройдено {progress.completed_count} из {progress.total}"
        pill_w = book.measure(progress_text, family="body", size=11, bold=True)[0] + 28
        draw_pill(
            surface, book, palette, width - margin_x - pill_w, top + 5,
            progress_text, bg=palette.teal_soft, fg=palette.teal,
            size=11, pad_x=12, pad_y=7,
        )
        sub_y = top + heading_size + 5
        book.text(
            surface,
            "Короткие интерактивные уроки: теория, ходы на доске и разбор ошибок.",
            (margin_x, sub_y), family="body", size=13 if compact else 14,
            color=palette.text_muted, max_width=content_w - 220,
        )
        grid_top = sub_y + (23 if compact else 29)
        btn_h = 44 if compact else 48
        footer_y = height - (18 if compact else 24) - btn_h
        grid_bottom = footer_y - (10 if compact else 14)
        grid_h = grid_bottom - grid_top
        rows = (len(LESSONS) + 1) // 2
        row_gap = 8 if compact else 10
        col_gap = 12 if compact else 16
        card_h = 64 if compact else 86
        card_w = (content_w - col_gap) // 2
        total_h = rows * card_h + (rows - 1) * row_gap
        self._max_scroll = max(0, total_h - grid_h)
        self.scroll = max(0, min(self._max_scroll, self.scroll))
        grid_rect = pg.Rect(margin_x, grid_top, content_w, max(1, grid_h))
        self._grid_rect = grid_rect
        next_index = app.tutorial_next_index()
        next_index = next_index if 0 <= next_index < len(LESSONS) else None
        old_clip = surface.get_clip()
        surface.set_clip(grid_rect)
        for index, lesson in enumerate(LESSONS):
            row, col = divmod(index, 2)
            rect = pg.Rect(
                margin_x + col * (card_w + col_gap),
                grid_top + row * (card_h + row_gap) - self.scroll,
                card_w, card_h,
            )
            if rect.bottom < grid_rect.y or rect.y > grid_rect.bottom:
                continue
            completed = progress.is_completed(lesson["id"])
            is_next = (index == next_index and not completed)
            hovered = rect.collidepoint(app.mouse_pos)
            if completed:
                fill = mix(palette.surface, palette.teal_soft, 0.32)
            elif hovered or is_next:
                fill = palette.surface_high
            else:
                fill = palette.surface
            border_color = palette.accent if is_next else (palette.teal if completed else palette.border_soft)
            rounded(
                surface, rect, fill, radius=15,
                border=2 if is_next else 1, border_color=border_color,
            )
            badge_d = 36 if compact else 42
            badge_c = (rect.x + 14 + badge_d // 2, rect.centery)
            if completed:
                badge_fill, badge_fg = palette.teal, palette.accent_text
            elif is_next:
                badge_fill, badge_fg = palette.accent, palette.accent_text
            else:
                badge_fill, badge_fg = palette.accent_soft, palette.accent
            pg.draw.circle(surface, badge_fill, badge_c, badge_d // 2)
            if completed:
                draw_icon(surface, "check", badge_c, 17 if compact else 20, badge_fg)
            else:
                book.text(
                    surface, f"{index + 1:02d}", badge_c,
                    family="display", size=14 if compact else 16,
                    color=badge_fg, bold=True, anchor="center",
                )
            text_x = rect.x + 14 + badge_d + 12
            title_size = 15 if compact else 17
            status_w = 72 if compact else 86
            book.text(
                surface, lesson["title"], (text_x, rect.y + (13 if compact else 16)),
                family="body", size=title_size, color=palette.text, bold=True,
                max_width=rect.right - text_x - status_w - 10,
            )
            variant = get_variant(lesson["variant"])
            subtitle_size = 10 if compact else 12
            book.text(
                surface, f"{lesson['subtitle']} · {variant.short_name}",
                (text_x, rect.y + (13 if compact else 16) + title_size + 9),
                family="body", size=subtitle_size, color=palette.text_muted,
                max_width=rect.right - text_x - 12,
            )
            status = "ПРОЙДЕН" if completed else ("ДАЛЕЕ" if is_next else "НАЧАТЬ")
            status_color = palette.teal if completed else (palette.accent if is_next else palette.text_faint)
            book.text(
                surface, status, (rect.right - 14, rect.centery),
                family="body", size=9 if compact else 10, color=status_color,
                bold=True, anchor="midright",
            )
            visible_rect = rect.clip(grid_rect)
            if visible_rect.height > 4:
                self.register_hit(f"lesson:{index}", visible_rect)
        surface.set_clip(old_clip)
        if self._max_scroll > 0:
            track = pg.Rect(grid_rect.right - 5, grid_rect.y, 4, grid_rect.height)
            rounded(surface, track, palette.border_soft, radius=2)
            thumb_h = max(26, int(grid_rect.height * grid_rect.height / total_h))
            thumb_y = grid_rect.y + int(
                (grid_rect.height - thumb_h) * self.scroll / self._max_scroll
            )
            rounded(
                surface, pg.Rect(track.x, thumb_y, 4, thumb_h),
                palette.accent, radius=2,
            )

        if next_index is not None:
            label = f"Продолжить обучение · {LESSONS[next_index]['title']}"
        else:
            label = "Все уроки пройдены · Повторить с первого"
        button = pg.Rect(margin_x, footer_y, content_w, btn_h)
        draw_button(
            surface, book, palette, button, label, icon="play", style="primary",
            hovered=button.collidepoint(app.mouse_pos),
            font_size=15 if compact else 16, icon_size=19,
        )
        self.register_hit("continue", button)


class TutorialLessonScene(Scene):
    """Интерактивный урок: доска, задание, комментарии и подсказки."""

    AUTO_HINT_DELAY = 8.0

    def __init__(self, lesson_index: int) -> None:
        super().__init__()
        self.lesson_index = int(lesson_index)
        self.session = TutorialSession(self.lesson_index)
        self._geometry: BoardGeometry | None = None
        self.selected: Coord | None = None
        self._selection_moves: list[Move] = []
        self._legal_all: list[Move] = []
        self._capture_origins: set[Coord] = set()
        self.anim: MoveAnimation | None = None
        self.anim_kind: str | None = None
        self.last_move: Move | None = None
        self.feed: list[tuple[str, str]] = [("system", self.session.intro)]
        self.feed_scroll = 0
        self._feed_needs_scroll = True
        self._feed_max_scroll = 0
        self._feed_inner: pg.Rect | None = None
        self.hint_path: tuple[Coord, ...] | None = None
        self._hint_shown_for_step = False
        self.idle_started = time.monotonic()
        self.solution_mode = False
        self._solution_next_at = 0.0
        self.lesson_complete = False
        self._active = False
        self._refresh_legal()

    # ------------------------------------------------------------------ жизненный цикл
    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self.idle_started = time.monotonic()
        self._refresh_legal()

    def exit(self, app: "App") -> None:
        self._active = False

    def _refresh_legal(self) -> None:
        if self.lesson_complete:
            self._legal_all = []
        else:
            self._legal_all = self.session.legal_moves()
        self._capture_origins = {
            move.start for move in self._legal_all if move.is_capture
        }

    def _clear_selection(self) -> None:
        self.selected = None
        self._selection_moves = []

    @property
    def _player_can_interact(self) -> bool:
        return (
            self._active
            and not self.lesson_complete
            and self.anim is None
            and not self.solution_mode
            and self.session.awaiting_player
            and not self.session.awaiting_reply
        )

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.MOUSEWHEEL:
            self.feed_scroll = max(
                0, min(self._feed_max_scroll, self.feed_scroll - int(event.y) * 42)
            )
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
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
        key = event.key
        if key == pg.K_ESCAPE:
            if self.selected is not None:
                self._clear_selection()
            else:
                self.on_action("back", app)
        elif app.is_hint_key(event):
            self._handle_hint_hotkey(app)
        elif key == pg.K_PAGEUP:
            self.feed_scroll = max(0, self.feed_scroll - 160)
        elif key == pg.K_PAGEDOWN:
            self.feed_scroll = min(
                self._feed_max_scroll, self.feed_scroll + 160
            )
        elif key in (pg.K_RETURN, pg.K_KP_ENTER) and self.lesson_complete:
            self.on_action("next", app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "back":
            app.show_tutorial()
        elif action == "hint":
            self._show_hint(app)
        elif action == "show_solution":
            self._start_solution(app)
        elif action == "restart":
            app.start_tutorial_lesson(self.lesson_index)
        elif action == "next":
            if self.lesson_index + 1 < len(LESSONS):
                app.start_tutorial_lesson(self.lesson_index + 1)
            else:
                app.show_tutorial()

    # ------------------------------------------------------------------ клики и ходы
    def _handle_board_click(self, coord: Coord, app: "App") -> None:
        if not self._player_can_interact:
            return
        board = self.session.position.board
        piece = board.at(coord)
        turn = self.session.position.turn
        if piece is not None and piece.color == turn:
            if self.selected == coord:
                self._clear_selection()
                return
            self.selected = coord
            self.hint_path = None
            self._selection_moves = [m for m in self._legal_all if m.start == coord]
            self.idle_started = time.monotonic()
            if not self._selection_moves:
                if self._capture_origins:
                    text = (
                        "Сейчас обязательно взятие. Выберите шашку с красным контуром."
                    )
                else:
                    text = (
                        "У этой шашки сейчас нет допустимого хода. "
                        "Прочитайте задание и попробуйте другую шашку."
                    )
                self._append_feed("error", text)
            return
        if self.selected is not None:
            candidates = [m for m in self._selection_moves if m.end == coord]
            if candidates:
                self._request_move_choice(candidates, app)
                return
            self._clear_selection()

    def _request_move_choice(self, candidates: list[Move], app: "App") -> None:
        unique: list[Move] = []
        seen: set[tuple[tuple[Coord, ...], frozenset[Coord], Coord]] = set()
        for move in candidates:
            key = (tuple(move.path), frozenset(move.captures), move.end)
            if key not in seen:
                seen.add(key)
                unique.append(move)
        if len(unique) == 1:
            self._submit_move(unique[0], app)
        else:
            app.open_modal(
                RouteChoiceModal(unique, lambda chosen: self._submit_move(chosen, app))
            )

    def _append_feed(self, kind: str, text: str) -> None:
        self.feed.append((kind, text))
        self._feed_needs_scroll = True

    @staticmethod
    def _animation_started(app: "App") -> float:
        # Если анимации выключены в настройках, шаг всё равно проходит через
        # тот же автомат состояний, но завершается сразу на следующем кадре.
        return time.monotonic() - (0.0 if app.settings.animations else 10.0)

    def _submit_move(
        self, move: Move, app: "App", *, from_solution: bool = False
    ) -> None:
        if not from_solution and not self._player_can_interact:
            return
        attempt = self.session.submit(move)
        if not attempt.correct or attempt.before is None or attempt.move is None:
            self._clear_selection()
            self._append_feed("error", attempt.comment)
            self.idle_started = time.monotonic()
            app.sound.play("undo")
            return
        self._clear_selection()
        self.hint_path = None
        self._hint_shown_for_step = True
        self._append_feed("player", attempt.comment)
        self.last_move = attempt.move
        self.anim_kind = "player"
        self.anim = MoveAnimation(
            before=attempt.before, move=attempt.move, started=self._animation_started(app),
            segment_time=0.24 if attempt.move.is_capture else 0.20,
        )
        app.sound.play("capture" if attempt.move.is_capture else "move")
        self.idle_started = time.monotonic()
        self._refresh_legal()

    # ------------------------------------------------------------------ анимация и переходы
    def _finish_animation(self, app: "App") -> None:
        anim = self.anim
        if anim is None:
            return
        kind = self.anim_kind
        self.anim = None
        self.anim_kind = None
        self.last_move = anim.move
        if anim.move.promoted:
            app.sound.play("king")
        if kind == "player" and self.session.awaiting_reply:
            reply = self.session.play_reply()
            if reply is not None:
                self._append_feed("reply", reply.comment)
                self.last_move = reply.move
                self.anim_kind = "reply"
                self.anim = MoveAnimation(
                    before=reply.before, move=reply.move,
                    started=self._animation_started(app),
                    segment_time=0.24 if reply.move.is_capture else 0.20,
                )
                app.sound.play("capture" if reply.move.is_capture else "move")
                return
        self._finish_turn(app)

    def _finish_turn(self, app: "App") -> None:
        finished = self.session.finish_turn()
        self._clear_selection()
        self.hint_path = None
        self._hint_shown_for_step = False
        self._refresh_legal()
        if finished.lesson_completed:
            self.lesson_complete = True
            self.solution_mode = False
            self._append_feed(
                "system",
                f"Урок пройден! «{self.session.title}». Прогресс сохранён.",
            )
            app.complete_tutorial_lesson(self.session.lesson_id)
            app.sound.play("win")
        else:
            self.idle_started = time.monotonic()
            if self.solution_mode:
                self._solution_next_at = time.monotonic() + (
                    0.35 if app.settings.animations else 0.0
                )

    def update(self, dt: float, app: "App") -> None:
        if not self._active:
            return
        now = time.monotonic()
        if self.anim is not None and self.anim.finished(now):
            self._finish_animation(app)
        if self.anim is not None or self.lesson_complete:
            return
        if self.solution_mode:
            if (
                self.session.awaiting_player
                and not self.session.awaiting_reply
                and now >= self._solution_next_at
            ):
                self._play_solution_move(app)
            return
        if (
            self.session.awaiting_player
            and not self._hint_shown_for_step
            and self.hint_path is None
            and now - self.idle_started >= self.AUTO_HINT_DELAY
        ):
            self._show_hint(app, auto=True)

    # ------------------------------------------------------------------ подсказки и решение
    def _handle_hint_hotkey(self, app: "App") -> None:
        """H в обучении работает как кнопка «Показать решение» (п. 16.1)."""

        if self.lesson_complete or self.solution_mode:
            return
        if not app.settings.hint_enabled:
            app.toast("Подсказка отключена в настройках.", "info")
            return
        remaining = app.hint_cooldown_left() if hasattr(app, "hint_cooldown_left") else 0.0
        if remaining > 0.0:
            app.toast(f"Подсказка будет доступна через {remaining:.1f} с.", "info")
            return
        if hasattr(app, "mark_hint_request"):
            app.mark_hint_request()
        self.on_action("show_solution", app)

    def _show_hint(self, app: "App", *, auto: bool = False) -> None:
        if (
            self.lesson_complete
            or self.anim is not None
            or self.solution_mode
            or not self.session.awaiting_player
            or self.session.awaiting_reply
        ):
            return
        path = self.session.hint_path()
        if path is None:
            return
        self.hint_path = path
        self.idle_started = time.monotonic()
        if not self._hint_shown_for_step:
            self._hint_shown_for_step = True
            self._append_feed("hint", self.session.request_hint())
            app.sound.play("click")

    def _start_solution(self, app: "App") -> None:
        if (
            self.lesson_complete
            or self.anim is not None
            or self.solution_mode
            or not self.session.awaiting_player
        ):
            return
        self.solution_mode = True
        self._clear_selection()
        self.hint_path = None
        self._hint_shown_for_step = True
        self._append_feed(
            "system",
            "Показано решение: урок будет пройден автоматически. "
            "Чтобы закрепить материал, нажмите «Повторить урок».",
        )
        self._solution_next_at = time.monotonic() + (
            0.15 if app.settings.animations else 0.0
        )

    def _play_solution_move(self, app: "App") -> None:
        if (
            self.lesson_complete
            or self.anim is not None
            or not self.session.awaiting_player
        ):
            return
        move = self.session.expected_move()
        if move is None:
            return
        self._submit_move(move, app, from_solution=True)

    # ------------------------------------------------------------------ отрисовка
    def _draw_task_card(
        self, surface: pg.Surface, app: "App", rect: pg.Rect, compact: bool
    ) -> None:
        palette, book = app.palette, app.fonts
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
        text_w = rect.width - pad * 2
        book.text(
            surface, f"УРОК {self.lesson_index + 1} ИЗ {len(LESSONS)}", (x, rect.y + pad - 1),
            family="body", size=10, color=palette.accent, bold=True,
        )
        step_text = f"Шаг {self.session.step_number} из {self.session.step_count}"
        pill_w = book.measure(step_text, family="body", size=10, bold=True)[0] + 24
        draw_pill(
            surface, book, palette, rect.right - pad - pill_w, rect.y + pad - 7,
            step_text, bg=palette.accent_soft, fg=palette.accent,
            size=10, pad_x=10, pad_y=5,
        )
        title_size = 17 if compact else 19
        title_y = rect.y + pad + 13
        book.text(
            surface, self.session.title, (x, title_y),
            family="display", size=title_size, color=palette.text, bold=True,
            max_width=text_w,
        )
        task_y = title_y + title_size + 8
        task_rect = pg.Rect(
            x, task_y, text_w, max(20, rect.bottom - pad - task_y)
        )
        book.paragraph(
            surface, self.session.task, task_rect,
            size=13 if compact else 14, color=palette.text, line_gap=1.3,
        )

    def _feed_colors(self, kind: str, palette):
        if kind == "player":
            return "ВЫ", palette.accent, palette.text
        if kind == "reply":
            return "СОПЕРНИК", palette.teal, palette.text
        if kind == "hint":
            return "ПОДСКАЗКА", palette.accent, palette.text
        if kind == "error":
            return "РАЗБОР", palette.danger, palette.text
        return "ТРЕНЕР", palette.text_muted, palette.text_muted

    def _draw_feed_card(
        self, surface: pg.Surface, app: "App", rect: pg.Rect, compact: bool
    ) -> None:
        palette, book = app.palette, app.fonts
        pad = 14 if compact else 18
        draw_shadow(
            surface, rect, radius=18, offset=5,
            alpha_value=max(28, palette.shadow_alpha // 2),
        )
        rounded(
            surface, rect, palette.surface, radius=18, border=1,
            border_color=palette.border_soft,
        )
        book.text(
            surface, "КОММЕНТАРИИ", (rect.x + pad, rect.y + pad - 1),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        inner = pg.Rect(
            rect.x + pad, rect.y + pad + 17,
            rect.width - pad * 2 - 6, rect.height - pad * 2 - 17,
        )
        self._feed_inner = inner
        line_size = 12 if compact else 13
        line_h = max(16, int(book.font("body", line_size).get_linesize() * 1.32))
        blocks = []
        total = 0
        for kind, text in self.feed:
            label, label_color, body_color = self._feed_colors(kind, palette)
            lines = book.wrapped(text, inner.width, family="body", size=line_size)
            if not lines:
                lines = [""]
            blocks.append((total, label, label_color, body_color, lines))
            total += 14 + len(lines) * line_h + 10
        self._feed_max_scroll = max(0, total - inner.height)
        if self._feed_needs_scroll:
            self.feed_scroll = self._feed_max_scroll
            self._feed_needs_scroll = False
        if self._feed_max_scroll == 0:
            self.feed_scroll = 0
        self.feed_scroll = max(0, min(self._feed_max_scroll, self.feed_scroll))
        old_clip = surface.get_clip()
        surface.set_clip(inner)
        for block_y, label, label_color, body_color, lines in blocks:
            sy = inner.y + block_y - self.feed_scroll
            block_h = 14 + len(lines) * line_h
            if sy > inner.bottom or sy + block_h < inner.y:
                continue
            book.text(
                surface, label, (inner.x, sy),
                family="body", size=9, color=label_color, bold=True,
            )
            yy = sy + 14
            for line in lines:
                book.text(
                    surface, line, (inner.x, yy),
                    family="body", size=line_size, color=body_color,
                )
                yy += line_h
        surface.set_clip(old_clip)
        if self._feed_max_scroll > 0:
            track = pg.Rect(rect.right - 9, inner.y, 3, inner.height)
            rounded(surface, track, palette.border, radius=2)
            thumb_h = max(22, int(inner.height * inner.height / max(inner.height, total)))
            ratio = self.feed_scroll / self._feed_max_scroll if self._feed_max_scroll else 0
            thumb_y = inner.y + int((inner.height - thumb_h) * ratio)
            rounded(
                surface, pg.Rect(track.x, thumb_y, 3, thumb_h),
                palette.accent, radius=2,
            )

    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        compact = height < 720
        now = time.monotonic()
        bar_h = draw_top_bar(surface, app, self, show_back=True, title="Обучение")
        margin_x = _clamp(width * 0.025, 16, 32)
        top = bar_h + _clamp(height * 0.022, 13, 22)
        bottom = height - _clamp(height * 0.025, 14, 22)
        sidebar_w = _clamp(width * 0.35, 330, 470)
        gutter = _clamp(width * 0.022, 16, 28)
        board_area = pg.Rect(
            margin_x, top, width - margin_x * 2 - sidebar_w - gutter, bottom - top
        )
        geom = make_geometry(
            board_area, flipped=app.settings.flip_board,
            show_coords=app.settings.show_coordinates,
        )
        self._geometry = geom
        sidebar_x = width - margin_x - sidebar_w

        # ----- доска -----
        destinations: list[tuple[Coord, bool]] = []
        if self.selected is not None and self._player_can_interact:
            dest_map: dict[Coord, bool] = {}
            for move in self._selection_moves:
                dest_map[move.end] = dest_map.get(move.end, False) or move.is_capture
            destinations = list(dest_map.items())
        show_overlay = self.anim is None and self._player_can_interact
        hint_path = None
        if (
            self.hint_path is not None
            and self.anim is None
            and self.selected is None
            and not self.solution_mode
            and self.session.awaiting_player
            and not self.lesson_complete
        ):
            hint_path = self.hint_path
        app.renderer.draw(
            surface, book, palette, geom, self.session.position,
            animation=self.anim, now=now,
            selected=self.selected if show_overlay else None,
            destinations=destinations if show_overlay else [],
            capture_origins=self._capture_origins if show_overlay else (),
            last_move=self.last_move,
            show_hints=app.settings.show_hints and show_overlay,
            hint_path=hint_path,
            piece_style=app.settings.pieces_style,
        )

        # ----- правая колонка -----
        gap = 8 if compact else 10
        task_h = 178 if compact else 200
        task_rect = pg.Rect(sidebar_x, top, sidebar_w, task_h)
        self._draw_task_card(surface, app, task_rect, compact)
        btn_h = 36 if compact else 42
        btn_gap = 8
        controls_h = btn_h * 2 + btn_gap
        controls_y = bottom - controls_h
        feed_h = controls_y - gap - task_rect.bottom - gap
        feed_rect = pg.Rect(sidebar_x, task_rect.bottom + gap, sidebar_w, feed_h)
        self._draw_feed_card(surface, app, feed_rect, compact)

        can_use_theory = (
            not self.lesson_complete
            and self.anim is None
            and not self.solution_mode
            and self.session.awaiting_player
            and not self.session.awaiting_reply
        )
        col_w = (sidebar_w - btn_gap) // 2
        hint_rect = pg.Rect(sidebar_x, controls_y, col_w, btn_h)
        solution_rect = pg.Rect(
            hint_rect.right + btn_gap, controls_y,
            sidebar_w - col_w - btn_gap, btn_h,
        )
        draw_button(
            surface, book, palette, hint_rect, "Подсказка", icon="book",
            style="soft", enabled=can_use_theory,
            hovered=can_use_theory and hint_rect.collidepoint(app.mouse_pos),
            font_size=13, icon_size=17,
        )
        draw_button(
            surface, book, palette, solution_rect, "Показать решение", icon="play",
            style="secondary", enabled=can_use_theory,
            hovered=can_use_theory and solution_rect.collidepoint(app.mouse_pos),
            font_size=13, icon_size=16,
        )
        if can_use_theory:
            self.register_hit("hint", hint_rect)
            self.register_hit("show_solution", solution_rect)

        row2_y = controls_y + btn_h + btn_gap
        restart_rect = pg.Rect(sidebar_x, row2_y, col_w, btn_h)
        next_rect = pg.Rect(
            restart_rect.right + btn_gap, row2_y,
            sidebar_w - col_w - btn_gap, btn_h,
        )
        draw_button(
            surface, book, palette, restart_rect, "Повторить урок", icon="refresh",
            style="secondary", hovered=restart_rect.collidepoint(app.mouse_pos),
            font_size=12, icon_size=16,
        )
        has_next = self.lesson_index + 1 < len(LESSONS)
        next_label = "Следующий урок" if has_next else "К списку уроков"
        next_enabled = self.anim is None
        draw_button(
            surface, book, palette, next_rect, next_label,
            icon="chevron_right" if has_next else "book",
            style="primary" if self.lesson_complete else "secondary",
            enabled=next_enabled,
            hovered=next_enabled and next_rect.collidepoint(app.mouse_pos),
            font_size=12, icon_size=16,
        )
        self.register_hit("restart", restart_rect)
        if next_enabled:
            self.register_hit("next", next_rect)
