"""Диалоги сохранения, загрузки, продолжения автосохранения и сетевых партий."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from .. import storage
from ..engine import get_variant
from ..game import GameSession
from ..storage import SavedGameInfo
from .base import Modal
from .modals import _present_modal
from .text_input import clean_typed_text, draw_text_field
from .widgets import draw_button, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def _date_label(value: str) -> str:
    text = str(value or "").strip()
    if len(text) >= 16:
        return text[:16].replace("T", " ")
    return text or "—"


class ResumeGameModal(Modal):
    """При запуске: «Продолжить последнюю партию?» — три действия."""

    def __init__(self, app: "App", session: GameSession) -> None:
        super().__init__()
        self.session = session

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 660, 440)
        x = card.x + 32
        iw = card.width - 64
        book.text(
            surface, "ПРОДОЛЖЕНИЕ ПАРТИИ", (x, card.y + 26),
            family="body", size=10, color=palette.accent, bold=True,
        )
        book.text(
            surface, "Продолжить последнюю партию?", (x, card.y + 48),
            family="display", size=27, color=palette.text, bold=True, max_width=iw,
        )
        session = self.session
        players = session.players
        mode = "Против ИИ" if session.mode == "ai" else (
            "Сетевая (офлайн)" if session.network_game else "Вдвоём"
        )
        info = (
            f"{session.variant.name} · {mode}\n"
            f"Белые: {players['white'].name}   •   Чёрные: {players['black'].name}\n"
            f"Ходов в партии: {len(session.history)}   •   Ход: "
            f"{'белые' if session.turn == 'white' else 'чёрные'}"
        )
        book.paragraph(
            surface, info, pg.Rect(x, card.y + 98, iw, 110),
            size=14, color=palette.text_muted, line_gap=1.42,
        )
        book.text(
            surface, "Партия была автоматически сохранена при предыдущем выходе.",
            (x, card.y + 224), family="body", size=12, color=palette.text_faint, max_width=iw,
        )
        btn_h = 46
        btn_y = card.bottom - 32 - btn_h
        gap = 10
        w = (iw - gap * 2) // 3
        buttons = (
            ("resume.delete", "Удалить", "trash", "secondary"),
            ("resume.new", "Начать новую", "refresh", "secondary"),
            ("resume.continue", "Продолжить", "play", "primary"),
        )
        for index, (action, label, icon, style) in enumerate(buttons):
            rect = pg.Rect(x + index * (w + gap), btn_y, w, btn_h)
            draw_button(
                surface, book, palette, rect, label, icon=icon, style=style,
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=14, icon_size=17,
            )
            self.register_hit(action, rect)

    def on_action(self, action: str, app: "App") -> None:
        if action == "resume.continue":
            self.close(app)
            app.resume_autosave(self.session)
        elif action == "resume.new":
            self.close(app)
            app.start_new_after_resume()
        elif action == "resume.delete":
            self.close(app)
            app.delete_autosave()
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self.on_action("resume.continue", app)

    def on_escape(self, app: "App") -> None:
        self.close(app)


class SavedNetworkModal(Modal):
    """Что делать с сохранённой сетевой партией: офлайн, новая сессия, анализ."""

    def __init__(self, app: "App", session: GameSession) -> None:
        super().__init__()
        self.session = session

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 700, 470)
        x = card.x + 32
        iw = card.width - 64
        book.text(
            surface, "СЕТЕВАЯ ПАРТИЯ", (x, card.y + 26),
            family="body", size=10, color=palette.accent, bold=True,
        )
        book.text(
            surface, "Сохранённая сетевая партия", (x, card.y + 48),
            family="display", size=27, color=palette.text, bold=True, max_width=iw,
        )
        players = self.session.players
        text = (
            f"{self.session.variant.name} · ходов: {len(self.session.history)}\n"
            f"Белые: {players['white'].name}   •   Чёрные: {players['black'].name}\n\n"
            "Продолжить в сети с прежним соперником нельзя без нового подключения. "
            "Можно продолжить эту партию офлайн за обе стороны, создать новую "
            "сетевую сессию (соперник должен подключиться заново) или открыть партию "
            "для анализа."
        )
        book.paragraph(
            surface, text, pg.Rect(x, card.y + 98, iw, 190),
            size=14, color=palette.text_muted, line_gap=1.38,
        )
        btn_h = 46
        btn_y = card.bottom - 32 - btn_h
        gap = 10
        buttons = (
            ("offline", "Продолжить офлайн", "play", "primary"),
            ("network", "Новая сетевая сессия", "network", "secondary"),
            ("analysis", "Анализ", "book", "secondary"),
        )
        w = (iw - gap * 2) // 3
        for index, (key, label, icon, style) in enumerate(buttons):
            rect = pg.Rect(x + index * (w + gap), btn_y, w, btn_h)
            draw_button(
                surface, book, palette, rect, label, icon=icon, style=style,
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=12 if index < 2 else 14, icon_size=16,
            )
            self.register_hit(f"savedn.{key}", rect)

    def on_action(self, action: str, app: "App") -> None:
        if action == "savedn.offline":
            self.close(app)
            app.continue_saved_offline(self.session)
        elif action == "savedn.network":
            self.close(app)
            app.show_network()
            app.toast("Подключитесь к сопернику заново, чтобы начать новую сессию.", "info")
        elif action == "savedn.analysis":
            self.close(app)
            app.open_analysis_after_network(self.session)
        elif action == "close":
            self.close(app)

    def on_escape(self, app: "App") -> None:
        self.close(app)


class SaveGameDialog(Modal):
    """Ручное сохранение: имя файла и папка (по умолчанию ``saves``)."""

    def __init__(self, app: "App") -> None:
        super().__init__()
        self.filename = storage.default_save_filename()
        self.folder = "saves"
        self.focus = 0
        self.error = ""
        self._field_rects: dict[int, pg.Rect] = {}
        self._typing_started = False

    def _begin_typing(self) -> None:
        try:
            pg.key.start_text_input()
            self._typing_started = True
        except (AttributeError, pg.error):
            pass

    def _stop_typing(self) -> None:
        if self._typing_started:
            try:
                pg.key.stop_text_input()
            except (AttributeError, pg.error):
                pass
            self._typing_started = False

    def close(self, app: "App") -> None:
        self._stop_typing()
        super().close(app)

    def _values(self) -> tuple[str, str]:
        return self.filename, self.folder

    def _append(self, text: str) -> None:
        cleaned = clean_typed_text(text)
        if not cleaned or self.focus is None:
            return
        if self.focus == 0:
            self.filename = (self.filename + cleaned)[:90]
        else:
            self.folder = (self.folder + cleaned)[:160]
        self.error = ""

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.focus is not None:
            self._append(event.text)
            return
        if event.type == pg.KEYDOWN and self.focus is not None:
            if event.key == pg.K_BACKSPACE:
                if self.focus == 0:
                    self.filename = self.filename[:-1]
                else:
                    self.folder = self.folder[:-1]
            elif event.key == pg.K_TAB:
                self.focus = 1 - self.focus
                if self.focus == 0:
                    self.filename = self.filename
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self._submit(app)
            elif event.key == pg.K_ESCAPE:
                self.close(app)
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    self._append(pg.key.get_clipboard() or "")
                except (AttributeError, pg.error):
                    pass
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action == "save.filename":
                self.focus = 0
            elif action == "save.folder":
                self.focus = 1
            elif action is not None:
                self.on_action(action, app)
            else:
                self.focus = None
            return
        super().handle_event(event, app)

    def _submit(self, app: "App") -> None:
        error = app.save_current_game(self.filename, self.folder)
        if error:
            self.error = error
            return
        self._stop_typing()
        self.close(app)

    def on_action(self, action: str, app: "App") -> None:
        if action in ("save.filename", "save.folder"):
            self.focus = 0 if action == "save.filename" else 1
            self._begin_typing()
        elif action == "save.submit":
            self._submit(app)
        elif action in ("save.cancel", "close"):
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self._submit(app)

    def on_escape(self, app: "App") -> None:
        self.close(app)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        if not self._typing_started:
            self._begin_typing()
        palette, book = app.palette, app.fonts
        now = time.monotonic()
        card = _present_modal(self, surface, app, 660, 470)
        x = card.x + 32
        iw = card.width - 64
        book.text(
            surface, "СОХРАНЕНИЕ ПАРТИИ", (x, card.y + 26),
            family="body", size=10, color=palette.accent, bold=True,
        )
        book.text(
            surface, "Сохранить партию", (x, card.y + 48),
            family="display", size=28, color=palette.text, bold=True,
        )
        book.text(
            surface, "Файл можно затем открыть из главного меню («Загрузить партию»).",
            (x, card.y + 88), family="body", size=12, color=palette.text_muted,
            max_width=iw,
        )
        y = card.y + 124
        labels = (
            ("ИМЯ ФАЙЛА", 0, self.filename, "party_YYYY-MM-DD_HH-MM.json"),
            ("ПАПКА (ОТНОСИТЕЛЬНО ПАПКИ ДАННЫХ)", 1, self.folder, "saves"),
        )
        for label, index, value, placeholder in labels:
            book.text(
                surface, label, (x, y),
                family="body", size=10, color=palette.text_faint, bold=True,
            )
            y += 16
            rect = pg.Rect(x, y, iw, 42)
            self._field_rects[index] = rect
            draw_text_field(
                surface, book, palette, rect, value, placeholder,
                focused=self.focus == index, now=now, font_size=14,
            )
            self.register_hit("save.filename" if index == 0 else "save.folder", rect)
            y += 56
        book.text(
            surface, "По умолчанию файл сохраняется в папку saves/ рядом с данными игры.",
            (x, y), family="body", size=11, color=palette.text_faint, max_width=iw,
        )
        if self.error:
            book.text(
                surface, self.error, (x, y + 22),
                family="body", size=12, color=palette.danger, max_width=iw,
            )
        btn_h = 46
        btn_y = card.bottom - 32 - btn_h
        cancel = pg.Rect(x, btn_y, (iw - 10) // 2, btn_h)
        save = pg.Rect(cancel.right + 10, btn_y, iw - (iw - 10) // 2 - 10, btn_h)
        draw_button(
            surface, book, palette, cancel, "Отмена", style="secondary",
            hovered=cancel.collidepoint(app.mouse_pos), font_size=14,
        )
        draw_button(
            surface, book, palette, save, "Сохранить", icon="save", style="primary",
            hovered=save.collidepoint(app.mouse_pos), font_size=15, icon_size=18,
        )
        self.register_hit("save.cancel", cancel)
        self.register_hit("save.submit", save)
        if self.focus is not None:
            try:
                pg.key.set_text_input_rect(self._field_rects[self.focus])
            except (KeyError, AttributeError, pg.error):
                pass


class LoadGameModal(Modal):
    """Список сохранённых партий: продолжить как есть или открыть для анализа."""

    ROW_H = 66
    ROW_GAP = 6

    def __init__(self, app: "App", games: list[SavedGameInfo]) -> None:
        super().__init__()
        self.games = list(games)
        self.selected = 0
        self.scroll = 0
        self._list_rect: pg.Rect | None = None
        self._row_rects: list[pg.Rect] = []

    def _rows_visible(self) -> int:
        if self._list_rect is None:
            return 5
        return max(1, (self._list_rect.height + self.ROW_GAP) // (self.ROW_H + self.ROW_GAP))

    def _clamp_scroll(self) -> None:
        visible = self._rows_visible()
        maximum = max(0, len(self.games) - visible)
        self.scroll = max(0, min(maximum, self.scroll))
        if self.scroll <= self.selected < self.scroll + visible:
            return
        if self.selected < self.scroll:
            self.scroll = self.selected
        else:
            self.scroll = self.selected - visible + 1

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.MOUSEWHEEL and self._list_rect is not None:
            if self._list_rect.collidepoint(app.mouse_pos):
                self.scroll -= int(event.y)
                self._clamp_scroll()
                return
        if event.type == pg.KEYDOWN and event.key in (pg.K_UP, pg.K_DOWN):
            self.selected += -1 if event.key == pg.K_UP else 1
            self.selected = max(0, min(len(self.games) - 1, self.selected))
            self._clamp_scroll()
            return
        super().handle_event(event, app)

    def on_action(self, action: str, app: "App") -> None:
        if action.startswith("load.select:"):
            try:
                index = int(action.split(":", 1)[1])
            except ValueError:
                return
            if 0 <= index < len(self.games):
                self.selected = index
            return
        if action == "load.continue":
            info = self.games[self.selected]
            self.close(app)
            app.load_saved_game(path=info.path)
        elif action == "load.analysis":
            info = self.games[self.selected]
            self.close(app)
            app.load_saved_game(path=info.path, analysis=True)
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self.on_action("load.continue", app)

    def on_escape(self, app: "App") -> None:
        self.close(app)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 880, 650)
        x = card.x + 28
        iw = card.width - 56
        book.text(
            surface, "СОХРАНЁННЫЕ ПАРТИИ", (x, card.y + 24),
            family="body", size=10, color=palette.accent, bold=True,
        )
        book.text(
            surface, "Загрузить партию", (x, card.y + 44),
            family="display", size=28, color=palette.text, bold=True,
        )
        book.text(
            surface, "Выберите партию, затем «Продолжить» или «Анализ» (просмотр с отмоткой ходов).",
            (x, card.y + 84), family="body", size=12, color=palette.text_muted, max_width=iw,
        )
        list_top = card.y + 114
        btn_h = 44
        btn_y = card.bottom - 28 - btn_h
        list_rect = pg.Rect(x, list_top, iw, max(80, btn_y - 14 - list_top))
        self._list_rect = list_rect
        self._row_rects = []
        self._clamp_scroll()
        visible = self._rows_visible()
        old_clip = surface.get_clip()
        surface.set_clip(list_rect)
        for visible_index in range(visible):
            index = self.scroll + visible_index
            if index >= len(self.games):
                break
            info = self.games[index]
            row = pg.Rect(
                list_rect.x, list_rect.y + visible_index * (self.ROW_H + self.ROW_GAP),
                list_rect.width - 4, self.ROW_H,
            )
            self._row_rects.append(row)
            active = index == self.selected
            hovered = row.collidepoint(app.mouse_pos)
            rounded(
                surface, row,
                palette.accent_soft if active else (palette.surface_high if hovered else palette.surface_alt),
                radius=12, border=2 if active else 1,
                border_color=palette.accent if active else palette.border_soft,
            )
            book.text(
                surface, _date_label(info.saved_at), (row.x + 14, row.y + 10),
                family="body", size=12, color=palette.accent if active else palette.text_muted,
                bold=True,
            )
            title = f"{info.white_name} — {info.black_name}"
            book.text(
                surface, title, (row.x + 14, row.y + 28),
                family="body", size=15, color=palette.text, bold=True,
                max_width=row.width - 230,
            )
            variant = get_variant(info.ruleset)
            details = f"{variant.name} · {info.display_mode()}"
            book.text(
                surface, details, (row.x + 14, row.y + 46),
                family="body", size=11, color=palette.text_muted, max_width=row.width - 28,
            )
            book.text(
                surface, info.filename, (row.right - 12, row.y + 12),
                family="mono", size=10, color=palette.text_faint,
                anchor="topright", max_width=200,
            )
            self.register_hit(f"load.select:{index}", row)
        surface.set_clip(old_clip)
        if len(self.games) > visible:
            track = pg.Rect(list_rect.right - 7, list_rect.y, 3, list_rect.height)
            rounded(surface, track, palette.border, radius=2)
            maximum = len(self.games) - visible
            ratio = self.scroll / maximum if maximum else 0
            thumb_h = max(24, int(list_rect.height * visible / len(self.games)))
            rounded(
                surface, pg.Rect(track.x, list_rect.y + int((list_rect.height - thumb_h) * ratio), 3, thumb_h),
                palette.accent, radius=2,
            )
        gap = 10
        half = (iw - gap) // 2
        continue_btn = pg.Rect(x, btn_y, half, btn_h)
        analysis_btn = pg.Rect(continue_btn.right + gap, btn_y, iw - half - gap, btn_h)
        draw_button(
            surface, book, palette, continue_btn, "Продолжить", icon="play",
            style="primary", hovered=continue_btn.collidepoint(app.mouse_pos),
            font_size=15, icon_size=18,
        )
        draw_button(
            surface, book, palette, analysis_btn, "Анализ", icon="book",
            style="secondary", hovered=analysis_btn.collidepoint(app.mouse_pos),
            font_size=15, icon_size=17,
        )
        self.register_hit("load.continue", continue_btn)
        self.register_hit("load.analysis", analysis_btn)


class SaveErrorModal(Modal):
    """Ошибка сохранения при выходе: повторить, сменить папку или выйти."""

    def __init__(self, error: str) -> None:
        super().__init__()
        self.error = str(error)

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 720, 430)
        x = card.x + 32
        iw = card.width - 64
        book.text(
            surface, "ОШИБКА СОХРАНЕНИЯ", (x, card.y + 28),
            family="body", size=10, color=palette.danger, bold=True,
        )
        book.text(
            surface, "Не удалось сохранить данные", (x, card.y + 50),
            family="display", size=27, color=palette.text, bold=True, max_width=iw,
        )
        book.paragraph(
            surface,
            "Настройки и незавершённая партия не записаны. "
            "Проверьте права на папку данных или выберите другое место. "
            "Игра не закроется, пока вы не решите, что делать.",
            pg.Rect(x, card.y + 98, iw, 54), size=13,
            color=palette.text_muted, line_gap=1.3,
        )
        error_rect = pg.Rect(x, card.y + 162, iw, 78)
        rounded(
            surface, error_rect, palette.danger_soft, radius=12,
            border=1, border_color=palette.danger,
        )
        book.paragraph(
            surface, self.error, error_rect.inflate(-24, -16),
            size=12, color=palette.text, line_gap=1.25,
        )
        book.text(
            surface, f"Текущая папка: {app.data_dir}", (x, card.y + 252),
            family="body", size=11, color=palette.text_faint, max_width=iw,
        )
        btn_y = card.bottom - 30 - 46
        gap = 8
        w = (iw - gap * 2) // 3
        specs = (
            ("save_error.retry", "Повторить", "primary"),
            ("save_error.fallback", "Другая папка", "secondary"),
            ("save_error.force", "Выйти без сохранения", "danger"),
        )
        for index, (action, label, style) in enumerate(specs):
            rect = pg.Rect(x + index * (w + gap), btn_y, w, 46)
            draw_button(
                surface, book, palette, rect, label, style=style,
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=13 if index < 2 else 12,
            )
            self.register_hit(action, rect)

    def on_action(self, action: str, app: "App") -> None:
        if action == "save_error.retry":
            app.retry_exit_save()
        elif action == "save_error.fallback":
            app.retry_exit_with_fallback()
        elif action == "save_error.force":
            app.force_exit_without_saving()
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        app.retry_exit_save()

    def on_escape(self, app: "App") -> None:
        self.close(app)
