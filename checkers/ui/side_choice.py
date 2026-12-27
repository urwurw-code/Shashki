"""Экран выбора стороны перед локальной партией или партией с ИИ."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pygame as pg

from ..engine import WHITE, get_variant
from ..names import validate_player_name
from ..sides import (
    SIDE_OPTIONS,
    SIDE_RANDOM,
    color_word,
    normalize_side_option,
    resolve_side_option,
)
from .base import Scene
from .text_input import clean_typed_text, draw_text_field
from .topbar import draw_top_bar, handle_common_action
from .widgets import draw_pill, draw_spinner, paint_background, rounded

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


class SideChoiceScene(Scene):
    """«Играть белыми» / «Играть чёрными» / «Случайно».

    Для партии с ИИ выбор определяет сторону человека (ИИ — противоположная).
    Для локальной партии — сторону первого игрока; второй играет за другую.
    В локальном режиме здесь же можно необязательно задать имена игроков.
    """

    def __init__(
        self,
        *,
        mode: str,
        variant_key: str,
        level: int | None = None,
        default_side: str = "white",
        position=None,
        first_name: str | None = None,
        second_name: str | None = None,
    ) -> None:
        super().__init__()
        if mode not in ("ai", "pvp"):
            raise ValueError(f"Неизвестный режим выбора стороны: {mode!r}")
        self.mode = mode
        self.variant_key = variant_key
        self.level = level
        self.position = position
        self.default_side = normalize_side_option(default_side)
        self.field_values = (
            [
                first_name if first_name is not None else "Игрок 1",
                second_name if second_name is not None else "Игрок 2",
            ]
            if mode == "pvp" else []
        )
        self.focus: int | None = None
        self.error = ""
        self._field_rects: dict[int, pg.Rect] = {}
        self._active = False

    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self.error = ""
        self.focus = None

    def exit(self, app: "App") -> None:
        self._active = False
        self._blur()

    # ------------------------------------------------------------------ ввод
    def _focus_field(self, index: int | None) -> None:
        if self.mode != "pvp":
            return
        if index is not None and not 0 <= index < len(self.field_values):
            return
        self.focus = index
        try:
            if index is None:
                pg.key.stop_text_input()
            else:
                pg.key.start_text_input()
                rect = self._field_rects.get(index)
                if rect is not None:
                    try:
                        pg.key.set_text_input_rect(rect)
                    except (AttributeError, pg.error):
                        pass
        except (AttributeError, pg.error):
            pass

    def _blur(self) -> None:
        if self.focus is not None:
            self._focus_field(None)

    def _append_text(self, text: str) -> None:
        if self.focus is None:
            return
        cleaned = clean_typed_text(text)
        if not cleaned:
            return
        value = self.field_values[self.focus] + cleaned
        self.field_values[self.focus] = value[:48]
        self.error = ""

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.TEXTINPUT and self.focus is not None:
            self._append_text(event.text)
            return
        if event.type == pg.KEYDOWN and self.focus is not None:
            if event.key == pg.K_BACKSPACE:
                self.field_values[self.focus] = self.field_values[self.focus][:-1]
            elif event.key == pg.K_ESCAPE:
                self._focus_field(None)
            elif event.key == pg.K_TAB:
                self._focus_field((self.focus + 1) % len(self.field_values))
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.on_action("side:default", app)
            elif event.key == pg.K_v and (event.mod & pg.KMOD_CTRL):
                try:
                    self._append_text(pg.key.get_clipboard() or "")
                except (AttributeError, pg.error):
                    pass
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is None and self.focus is not None:
                self._blur()
            if action is not None:
                self.on_action(action, app)
            return
        if event.type != pg.KEYDOWN:
            return
        if event.key == pg.K_ESCAPE:
            self.on_action("back", app)
        elif event.key in (pg.K_1, pg.K_KP1):
            self.on_action("side:white", app)
        elif event.key in (pg.K_2, pg.K_KP2):
            self.on_action("side:black", app)
        elif event.key in (pg.K_3, pg.K_KP3):
            self.on_action("side:random", app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "back":
            if self.mode == "ai":
                app.show_difficulty()
            else:
                app.show_menu()
        elif action.startswith("name."):
            try:
                self._focus_field(int(action.split(".", 1)[1]))
            except ValueError:
                pass
        elif action.startswith("side:"):
            option = action.split(":", 1)[1]
            if option == "default":
                option = self.default_side
            self._choose(option, app)
        elif action == "side:random":
            self._choose(SIDE_RANDOM, app)

    def _choose(self, option: str, app: "App") -> None:
        if option not in {key for key, _label in SIDE_OPTIONS}:
            return
        self._blur()
        if self.mode == "pvp":
            names: list[str] = []
            for index, raw in enumerate(self.field_values):
                try:
                    names.append(validate_player_name(raw))
                except ValueError as exc:
                    self.error = str(exc)
                    self._focus_field(index)
                    return
            player1_name, player2_name = names
        else:
            player1_name, player2_name = "", ""
        self.error = ""
        app.update_setting("default_side", option)
        actual = resolve_side_option(option)
        if self.mode == "ai":
            assert self.level is not None
            app.start_ai_game(
                self.level, self.variant_key, human_color=actual,
                player_name=app.settings.player_name,
                position=self.position,
            )
        else:
            if actual == WHITE:
                white_name, black_name = player1_name, player2_name
            else:
                white_name, black_name = player2_name, player1_name
            app.start_pvp(
                self.variant_key, human_color=actual,
                white_name=white_name, black_name=black_name,
                position=self.position,
            )
        if option == SIDE_RANDOM:
            if self.mode == "ai":
                app.toast(f"Жребий: вы играете {color_word(actual)}.", "info")
            else:
                app.toast(
                    f"Жребий: первый игрок играет {color_word(actual)}.", "info"
                )

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        self._field_rects.clear()
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        compact = height < 720
        now = time.monotonic()
        bar_h = draw_top_bar(surface, app, self, show_back=True, title="Выбор стороны")
        margin_x = _clamp(width * 0.04, 20, 54)
        content_w = width - margin_x * 2
        variant = get_variant(self.variant_key)
        top = bar_h + (16 if compact else 24)
        book.text(
            surface, "Выбор стороны", (margin_x, top),
            family="display", size=32 if compact else 38, color=palette.text, bold=True,
        )
        pill = (
            f"ИИ · ур. {self.level}" if self.mode == "ai" else "Игра вдвоём"
        )
        pill_text = f"{variant.name} · {pill}"
        pill_w = book.measure(pill_text, family="body", size=11, bold=True)[0] + 28
        draw_pill(
            surface, book, palette, width - margin_x - pill_w, top + 6,
            pill_text, bg=palette.accent_soft, fg=palette.accent,
            size=11, pad_x=12, pad_y=7,
        )
        sub_y = top + (40 if compact else 48)
        subtitle = (
            "За кого вы сыграете? ИИ возьмёт противоположный цвет."
            if self.mode == "ai"
            else "За кого сыграет первый игрок? Второй получит противоположный цвет."
        )
        book.text(
            surface, subtitle, (margin_x, sub_y), family="body", size=13 if compact else 14,
            color=palette.text_muted, max_width=content_w,
        )
        card_w = min(980, content_w)
        card_x = margin_x + (content_w - card_w) // 2
        card_y = sub_y + (32 if compact else 40)
        # Рабочая область: при малой высоте не рисуем внешнюю карточку целиком,
        # а укладываем блоки прямо на фон.
        if self.mode == "pvp":
            names_y = card_y
            book.text(
                surface, "ИМЕНА ИГРОКОВ (НЕОБЯЗАТЕЛЬНО)", (card_x, names_y),
                family="body", size=10, color=palette.text_faint, bold=True,
            )
            names_y += 32
            gap = 12
            field_w = (card_w - gap) // 2
            field_h = 38 if compact else 42
            labels = ("Имя первого игрока", "Имя второго игрока")
            for index in range(2):
                rect = pg.Rect(
                    card_x + index * (field_w + gap), names_y, field_w, field_h
                )
                self._field_rects[index] = rect
                book.text(
                    surface, labels[index], (rect.x + 2, rect.y - 15),
                    family="body", size=10, color=palette.text_muted,
                )
                draw_text_field(
                    surface, book, palette, rect,
                    self.field_values[index],
                    "Игрок 1" if index == 0 else "Игрок 2",
                    focused=self.focus == index, now=now, font_size=14,
                )
                self.register_hit(f"name.{index}", rect)
            card_y = names_y + field_h + (22 if compact else 28)
            options_title = "КТО ИГРАЕТ БЕЛЫМИ?"
        else:
            options_title = "ЗА КОГО ВЫ ИГРАЕТЕ?"

        book.text(
            surface, options_title, (card_x, card_y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        card_y += 18
        btn_gap = 12
        btn_w = (card_w - btn_gap * 2) // 3
        btn_h = 64 if compact else 76
        for index, (key, label) in enumerate(SIDE_OPTIONS):
            rect = pg.Rect(card_x + index * (btn_w + btn_gap), card_y, btn_w, btn_h)
            active = key == self.default_side
            hovered = rect.collidepoint(app.mouse_pos)
            fill = palette.accent_soft if active else (palette.surface_high if hovered else palette.surface)
            border = palette.accent if active else (palette.border if hovered else palette.border_soft)
            rounded(surface, rect, fill, radius=15, border=2 if active else 1, border_color=border)
            if key == "random":
                draw_spinner(
                    surface, (rect.x + 30, rect.centery), 10, now * 2.2,
                    palette.accent, palette.border_soft,
                )
            else:
                body = palette.piece_white_base if key == "white" else palette.piece_black_base
                rim = palette.piece_white_rim if key == "white" else palette.piece_black_rim
                pg.draw.circle(surface, rim, (rect.x + 30, rect.centery + 1), 12)
                pg.draw.circle(surface, body, (rect.x + 30, rect.centery), 10)
            book.text(
                surface, label, (rect.x + 50, rect.centery - 1),
                family="body", size=15 if compact else 17, color=palette.text,
                bold=True, anchor="midleft", max_width=rect.width - 58,
            )
            self.register_hit(f"side:{key}", rect)
        card_y += btn_h + (18 if compact else 24)
        if self.mode == "ai":
            text = (
                "Если вы играете чёрными, ИИ ходит первым за белых. "
                "«Случайно» — жребий определит ваш цвет."
            )
        else:
            names_preview = self._preview_names()
            text = (
                f"Сейчас: {names_preview}. «Случайно» — жребий определит цвет первого игрока; "
                "второй получит противоположный."
            )
        book.paragraph(
            surface, text, pg.Rect(card_x, card_y, card_w, 76),
            size=12 if compact else 13, color=palette.text_muted, line_gap=1.3,
        )
        card_y += (52 if compact else 58)
        if self.error:
            book.text(
                surface, self.error, (card_x, card_y),
                family="body", size=12, color=palette.danger, max_width=card_w,
            )
            card_y += 22
        book.text(
            surface, f"Последний выбор сохранён в настройках: {dict((k, l) for k, l in SIDE_OPTIONS).get(self.default_side, '')}",
            (card_x, card_y), family="body", size=10, color=palette.text_faint, max_width=card_w,
        )

    def _preview_names(self) -> str:
        try:
            first = validate_player_name(self.field_values[0])
        except ValueError:
            first = "Игрок 1"
        try:
            second = validate_player_name(self.field_values[1])
        except ValueError:
            second = "Игрок 2"
        return f"{first} и {second}"
