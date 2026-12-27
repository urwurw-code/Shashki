"""Модальные окна: правила, настройки, подтверждения, выбор маршрута и итог."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Sequence

import pygame as pg

from ..engine import VARIANT_LIST, Move, get_variant
from .base import Modal
from .theme import ColorRGB, Palette, mix
from .widgets import (
    FontBook,
    draw_button,
    draw_icon,
    draw_shadow,
    format_time,
    rounded,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


# ---------------------------------------------------------------------- общие помощники
def _present_modal(
    owner: Modal, surface: pg.Surface, app: "App", width: int, height: int
) -> pg.Rect:
    """Нарисовать затемнение, карточку и крестик; вернуть прямоугольник карточки."""

    owner.reset_hits()
    screen_w, screen_h = surface.get_size()
    width = min(width, screen_w - 36)
    height = min(height, screen_h - 36)
    card = pg.Rect(0, 0, width, height)
    card.center = (screen_w // 2, screen_h // 2)
    overlay = pg.Surface((screen_w, screen_h), pg.SRCALPHA)
    overlay.fill(app.palette.modal_overlay)
    surface.blit(overlay, (0, 0))
    draw_shadow(
        surface, card, radius=24, offset=10,
        alpha_value=app.palette.shadow_alpha + 12, spread=4,
    )
    rounded(
        surface, card, app.palette.surface, radius=24, border=1,
        border_color=app.palette.border,
    )
    owner.card = card

    close_rect = pg.Rect(card.right - 50, card.y + 15, 34, 34)
    draw_button(
        surface, app.fonts, app.palette, close_rect, "",
        icon="close", style="ghost", icon_size=18,
        hovered=close_rect.collidepoint(app.mouse_pos),
    )
    owner.register_hit("close", close_rect)
    return card


def _bullet_list_height(
    book: FontBook,
    items: Sequence[str],
    width: int,
    *,
    size: int,
    line_gap: float,
    gap: int,
) -> int:
    line_height = int(round(book.font("body", size).get_linesize() * line_gap))
    total = 0
    for item in items:
        lines = book.wrapped(item, width - 20, family="body", size=size)
        total += len(lines) * line_height + gap
    return total - gap if items else 0


def _draw_bullets(
    surface: pg.Surface,
    book: FontBook,
    palette: Palette,
    items: Sequence[str],
    rect: pg.Rect,
    *,
    size: int = 14,
    line_gap: float = 1.24,
    gap: int = 7,
) -> int:
    """Нарисовать маркированный список; вернуть нижнюю границу."""

    line_height = int(round(book.font("body", size).get_linesize() * line_gap))
    y = rect.y
    for item in items:
        lines = book.wrapped(item, rect.width - 20, family="body", size=size)
        # Маркер выравниваем по первой строке.
        pg.draw.circle(surface, palette.accent, (rect.x + 4, y + line_height // 2 - 1), max(2, size // 6))
        for line in lines:
            book.text(
                surface, line, (rect.x + 18, y),
                family="body", size=size, color=palette.text_muted,
            )
            y += line_height
        y += gap
    return y - gap if items else y


def _fit_bullet_size(
    book: FontBook,
    items: Sequence[str],
    width: int,
    height: int,
    *,
    preferred: int = 14,
    gap: int = 7,
) -> tuple[int, float]:
    """Подобрать кегль списка, чтобы он поместился в высоту."""

    for size in range(preferred, 10, -1):
        line_gap = 1.23
        if _bullet_list_height(book, items, width, size=size, line_gap=line_gap, gap=gap) <= height:
            return size, line_gap
    return 11, 1.16


# ---------------------------------------------------------------------- правила
class RulesModal(Modal):
    """Справка по вариантам правил и управлению."""

    TABS: tuple[tuple[str, str], ...] = (
        ("overview", "Как играть"),
        ("russian", "Русские"),
        ("russian_strict", "Строгие"),
        ("brazilian", "Бразильские"),
        ("english", "Английские"),
        ("podavki", "Поддавки"),
    )
    OVERVIEW_INTRO = (
        "Цель — лишить соперника возможности ходить. Шашки перемещаются по "
        "диагонали на тёмных клетках, а взятие обязательно, если оно возможно."
    )
    OVERVIEW_BULLETS: tuple[str, ...] = (
        "Выберите свою шашку, затем подсвеченное поле. Точка — обычный ход, кольцо — взятие.",
        "Шашки, которые обязаны бить, отмечены красным контуром. Если у взятия несколько маршрутов, появится окно выбора.",
        "«Отменить ход» возвращает предыдущую позицию; в игре с ИИ откат снимает ваш ход вместе с ответом ИИ.",
        "Горячие клавиши: U — отменить ход, H — подсказка ИИ, F — повернуть доску, N — новая партия, Esc — закрыть окно или вернуться назад.",
        "Доска управляется с клавиатуры: стрелки перемещают курсор, Enter или пробел выбирают шашку и поле.",
        "Ничья засчитывается при троекратном повторении позиции или после лимита тихих ходов дамками (30, 50 и 80 полуходов для русских, бразильских и английских шашек).",
        "В «Поддавках» цель обратная: побеждает тот, кто первым останется без шашек или без ходов. Взятие тоже обязательно и по правилу большинства; после 15 ходов каждой стороны без взятий — ничья.",
        "Партия автоматически сохраняется для продолжения; сохранить её вручную или загрузить можно из меню партии и главного меню.",
        "«Тренер» после вашего хода показывает оценку: «Отлично», «Хорошо», «Неточно», «Ошибка» или «Зевок». Его можно отключить в настройках.",
    )

    def __init__(self, initial_tab: str = "overview") -> None:
        super().__init__()
        valid = {key for key, _ in self.TABS}
        self.tab = initial_tab if initial_tab in valid else "overview"
        self.close_on_outside = True

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette = app.palette
        book = app.fonts
        card = _present_modal(self, surface, app, 900, 668)
        x = card.x + 30
        y = card.y + 24
        book.text(
            surface, "Правила и управление", (x, y),
            family="display", size=29, color=palette.text, bold=True,
        )
        book.text(
            surface, "Пять вариантов: русские, строгие, бразильские, английские и поддавки.",
            (x, y + 39), family="body", size=13, color=palette.text_muted,
        )

        top = card.y + 96
        tab_w = min(214, max(160, int(card.width * 0.25)))
        tab_h = 44
        for index, (key, label) in enumerate(self.TABS):
            rect = pg.Rect(x, top + index * (tab_h + 8), tab_w, tab_h)
            active = key == self.tab
            draw_button(
                surface, book, palette, rect, label,
                icon=None, style="soft" if active else "ghost",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=15, bold=active, radius=12,
            )
            if active:
                bar = pg.Rect(rect.x + 1, rect.y + 11, 3, rect.height - 22)
                rounded(surface, bar, palette.accent, radius=2)
            self.register_hit(f"tab:{key}", rect)

        divider_x = x + tab_w + 22
        pg.draw.line(
            surface, palette.border_soft, (divider_x, top), (divider_x, card.bottom - 26), 1
        )
        content_x = divider_x + 24
        content_w = card.right - 28 - content_x
        content_h = card.bottom - 26 - top

        if self.tab == "overview":
            self._draw_overview(surface, app, pg.Rect(content_x, top, content_w, content_h))
        else:
            self._draw_variant(surface, app, self.tab, pg.Rect(content_x, top, content_w, content_h))

    def _draw_overview(self, surface: pg.Surface, app: "App", rect: pg.Rect) -> None:
        palette, book = app.palette, app.fonts
        y = rect.y
        book.text(
            surface, "Как играть", (rect.x, y),
            family="display", size=26, color=palette.text, bold=True,
        )
        y += 41
        intro_rect = pg.Rect(rect.x, y, rect.width, 66)
        y = book.paragraph(
            surface, self.OVERVIEW_INTRO, intro_rect,
            size=14, color=palette.text_muted, line_gap=1.28,
        )
        y += 12
        available = rect.bottom - y
        size, line_gap = _fit_bullet_size(
            book, self.OVERVIEW_BULLETS, rect.width, available, preferred=14, gap=8
        )
        _draw_bullets(
            surface, book, palette, self.OVERVIEW_BULLETS,
            pg.Rect(rect.x, y, rect.width, available), size=size, gap=8, line_gap=line_gap,
        )

    def _draw_variant(
        self, surface: pg.Surface, app: "App", key: str, rect: pg.Rect
    ) -> None:
        palette, book = app.palette, app.fonts
        variant = get_variant(key)
        x, y = rect.x, rect.y
        # Плашка с подзаголовком.
        tag_w = book.measure(variant.tagline, family="body", size=11, bold=True)[0] + 22
        rounded(
            surface, pg.Rect(x, y, tag_w, 25), palette.accent_soft,
            radius=12, border=1, border_color=mix(palette.accent_soft, palette.accent, 0.22),
        )
        book.text(
            surface, variant.tagline, (x + 11, y + 12),
            family="body", size=11, color=palette.accent, bold=True, anchor="midleft",
        )
        y += 36
        book.text(
            surface, variant.name, (x, y),
            family="display", size=25, color=palette.text, bold=True,
        )
        y += 38
        desc_rect = pg.Rect(x, y, rect.width, 74)
        y = book.paragraph(
            surface, variant.description, desc_rect,
            size=13, color=palette.text_muted, line_gap=1.26,
        )
        y += 12
        book.text(
            surface, "ОСОБЕННОСТИ ПРАВИЛ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 22
        available = rect.bottom - y
        notes = variant.rules_notes
        size, line_gap = _fit_bullet_size(
            book, notes, rect.width, available, preferred=14, gap=7
        )
        _draw_bullets(
            surface, book, palette, notes,
            pg.Rect(x, y, rect.width, available), size=size, gap=7, line_gap=line_gap,
        )

    def on_action(self, action: str, app: "App") -> None:
        if action.startswith("tab:"):
            key = action.split(":", 1)[1]
            if any(k == key for k, _ in self.TABS):
                self.tab = key
            return
        if action == "close":
            self.close(app)


# ---------------------------------------------------------------------- настройки
class _LegacySettingsModal(Modal):
    """Настройки темы, правил, отображения и звука."""

    TOGGLES: tuple[tuple[str, str], ...] = (
        ("show_hints", "Подсказки ходов"),
        ("animations", "Анимации"),
        ("show_coordinates", "Координаты"),
        ("sound", "Звук"),
        ("flip_board", "Поворот доски"),
        ("timers", "Таймеры"),
        ("trainer", "Тренер"),
    )

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        settings = app.settings
        card = _present_modal(self, surface, app, 668, 590)
        x = card.x + 28
        y = card.y + 23
        cw = card.width - 56
        book.text(
            surface, "Настройки", (x, y),
            family="display", size=28, color=palette.text, bold=True,
        )
        book.text(
            surface, "Изменения применяются сразу. Вариант правил — для новых партий.",
            (x, y + 38), family="body", size=12, color=palette.text_muted,
        )
        y += 76

        # --- тема ---
        book.text(
            surface, "ТЕМА ОФОРМЛЕНИЯ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 18
        theme_w = (cw - 10) // 2
        for index, (key, label, icon) in enumerate(
            (("dark", "Тёмная", "moon"), ("light", "Светлая", "sun"))
        ):
            rect = pg.Rect(x + index * (theme_w + 10), y, theme_w, 40)
            active = settings.theme == key
            draw_button(
                surface, book, palette, rect, label, icon=icon,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=14, bold=active, radius=11,
            )
            self.register_hit(f"settings.theme:{key}", rect)
        y += 52
        pg.draw.line(surface, palette.border_soft, (x, y), (x + cw, y), 1)
        y += 13

        # --- вариант правил ---
        book.text(
            surface, "ВАРИАНТ ПРАВИЛ ДЛЯ НОВЫХ ПАРТИЙ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 18
        var_gap = 6
        var_w = (cw - var_gap * (len(VARIANT_LIST) - 1)) // len(VARIANT_LIST)
        for index, variant in enumerate(VARIANT_LIST):
            rect = pg.Rect(x + index * (var_w + var_gap), y, var_w, 40)
            active = settings.variant == variant.key
            draw_button(
                surface, book, palette, rect, variant.short_name,
                style="soft" if active else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=12, bold=active, radius=11,
            )
            self.register_hit(f"settings.variant:{variant.key}", rect)
        y += 47
        selected = get_variant(settings.variant)
        hint = f"{selected.name}: {selected.tagline.lower()}."
        book.text(
            surface, hint, (x, y), family="body", size=12, color=palette.text_muted,
            max_width=cw,
        )
        y += 26
        pg.draw.line(surface, palette.border_soft, (x, y), (x + cw, y), 1)
        y += 13

        # --- переключатели ---
        book.text(
            surface, "ОТОБРАЖЕНИЕ И ЗВУК", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        y += 18
        gap = 10
        row_w = (cw - gap) // 2
        row_h = 40
        for index, (field, label) in enumerate(self.TOGGLES):
            col = index % 2
            row = index // 2
            rect = pg.Rect(x + col * (row_w + gap), y + row * (row_h + 8), row_w, row_h)
            hovered = rect.collidepoint(app.mouse_pos)
            rounded(
                surface, rect, palette.surface_high if hovered else palette.surface_alt,
                radius=11, border=1, border_color=palette.border_soft,
            )
            book.text(
                surface, label, (rect.x + 13, rect.centery),
                family="body", size=13, color=palette.text, anchor="midleft",
                max_width=rect.width - 68,
            )
            on = bool(getattr(settings, field))
            sw = pg.Rect(rect.right - 50, rect.centery - 11, 38, 22)
            rounded(
                surface, sw, palette.accent if on else palette.surface_high,
                radius=11, border=0 if on else 1, border_color=palette.border,
            )
            knob_x = sw.right - 11 if on else sw.x + 11
            pg.draw.circle(
                surface, palette.accent_text if on else palette.text_muted,
                (knob_x, sw.centery), 7,
            )
            self.register_hit(f"settings.toggle:{field}", rect)

        # --- готово ---
        done = pg.Rect(card.right - 28 - 188, card.bottom - 24 - 42, 188, 42)
        draw_button(
            surface, book, palette, done, "Готово",
            style="primary", hovered=done.collidepoint(app.mouse_pos), font_size=15,
        )
        self.register_hit("close", done)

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
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self.close(app)


# ---------------------------------------------------------------------- подтверждение
class ConfirmModal(Modal):
    """Компактное окно подтверждения действия."""

    def __init__(
        self,
        title: str,
        message: str,
        on_confirm: Callable[["App"], None],
        *,
        confirm_label: str = "Подтвердить",
        cancel_label: str = "Отмена",
        icon: str = "flag",
        style: str = "primary",
        on_cancel: Callable[["App"], None] | None = None,
    ) -> None:
        super().__init__()
        self.title = title
        self.message = message
        self.on_confirm = on_confirm
        self.confirm_label = confirm_label
        self.cancel_label = cancel_label
        self.icon = icon
        self.style = style
        self.on_cancel = on_cancel

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 548, 326)
        cx = card.centerx
        icon_bg = palette.danger_soft if self.style == "danger" else palette.accent_soft
        icon_fg = palette.danger if self.style == "danger" else palette.accent
        pg.draw.circle(surface, icon_bg, (cx, card.y + 58), 28)
        pg.draw.circle(surface, mix(icon_bg, icon_fg, 0.25), (cx, card.y + 58), 28, 1)
        draw_icon(surface, self.icon, (cx, card.y + 58), 28, icon_fg)
        book.text(
            surface, self.title, (cx, card.y + 104),
            family="display", size=25, color=palette.text, bold=True, anchor="midtop",
            max_width=card.width - 56,
        )
        msg_rect = pg.Rect(card.x + 40, card.y + 148, card.width - 80, 78)
        book.paragraph(
            surface, self.message, msg_rect,
            size=14, color=palette.text_muted, align="center", line_gap=1.28,
        )
        gap = 12
        btn_w = (card.width - 64 - gap) // 2
        btn_y = card.bottom - 66
        cancel = pg.Rect(card.x + 32, btn_y, btn_w, 42)
        confirm = pg.Rect(cancel.right + gap, btn_y, btn_w, 42)
        draw_button(
            surface, book, palette, cancel, self.cancel_label,
            style="secondary", hovered=cancel.collidepoint(app.mouse_pos), font_size=15,
        )
        draw_button(
            surface, book, palette, confirm, self.confirm_label,
            style=self.style, hovered=confirm.collidepoint(app.mouse_pos), font_size=15,
        )
        self.register_hit("cancel", cancel)
        self.register_hit("confirm", confirm)

    def on_action(self, action: str, app: "App") -> None:
        if action == "confirm":
            self.close(app)
            self.on_confirm(app)
        elif action in ("cancel", "close"):
            self.close(app)
            if self.on_cancel is not None:
                self.on_cancel(app)

    def on_enter(self, app: "App") -> None:
        self.close(app)
        self.on_confirm(app)

    def on_escape(self, app: "App") -> None:
        self.on_action("cancel", app)


# ---------------------------------------------------------------------- выбор маршрута
class RouteChoiceModal(Modal):
    """Выбор одного из нескольких взятий, заканчивающихся на одном поле."""

    def __init__(self, moves: Sequence[Move], on_choose: Callable[[Move], None]) -> None:
        super().__init__()
        self.moves = list(moves)
        self.on_choose = on_choose

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        count = max(1, len(self.moves))
        natural_h = 214 + count * 54 + 16
        card = _present_modal(self, surface, app, 574, min(620, natural_h))
        x = card.x + 30
        cw = card.width - 60
        book.text(
            surface, "Несколько маршрутов взятия", (x, card.y + 23),
            family="display", size=25, color=palette.text, bold=True,
            max_width=cw - 40,
        )
        book.text(
            surface, "Шашка может завершить бой на одном поле по-разному. Выберите маршрут:",
            (x, card.y + 61), family="body", size=13, color=palette.text_muted,
            max_width=cw,
        )
        list_top = card.y + 92
        footer_h = 42
        list_bottom = card.bottom - 24 - footer_h - 14
        available = max(80, list_bottom - list_top)
        gap = 8
        row_h = min(46, max(30, (available - gap * (count - 1)) // count))
        for index, move in enumerate(self.moves):
            rect = pg.Rect(x, list_top + index * (row_h + gap), cw, row_h)
            label = f"{move.notation()}    ·    снимает {move.captured_count}"
            draw_button(
                surface, book, palette, rect, label,
                icon="flag" if move.captured_count == max(m.captured_count for m in self.moves) else None,
                style="soft" if index == 0 else "secondary",
                hovered=rect.collidepoint(app.mouse_pos),
                font_size=max(12, min(15, int(row_h * 0.34))), radius=11,
            )
            self.register_hit(f"route:{index}", rect)
        cancel = pg.Rect(card.centerx - 92, card.bottom - 24 - footer_h, 184, footer_h)
        draw_button(
            surface, book, palette, cancel, "Отмена",
            style="secondary", hovered=cancel.collidepoint(app.mouse_pos), font_size=14,
        )
        self.register_hit("cancel", cancel)

    def on_action(self, action: str, app: "App") -> None:
        if action.startswith("route:"):
            try:
                index = int(action.split(":", 1)[1])
                move = self.moves[index]
            except (ValueError, IndexError):
                return
            self.close(app)
            self.on_choose(move)
        elif action in ("cancel", "close"):
            self.close(app)


# ---------------------------------------------------------------------- итог партии
class ResultModal(Modal):
    """Итоговое окно после победы, поражения или ничьей."""

    def __init__(
        self,
        title: str,
        reason: str,
        *,
        icon: str = "crown",
        accent: ColorRGB | None = None,
        on_rematch: Callable[[], None] | None = None,
        on_menu: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.title = title
        self.reason = reason
        self.icon = icon
        self.accent = accent
        self.on_rematch = on_rematch
        self.on_menu = on_menu

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        accent = self.accent or palette.accent
        card = _present_modal(self, surface, app, 552, 406)
        cx = card.centerx
        badge_bg = mix(palette.surface_alt, accent, 0.22)
        pg.draw.circle(surface, badge_bg, (cx, card.y + 64), 39)
        pg.draw.circle(surface, mix(badge_bg, accent, 0.5), (cx, card.y + 64), 39, 2)
        draw_icon(surface, self.icon, (cx, card.y + 64), 38, accent)
        book.text(
            surface, self.title, (cx, card.y + 118),
            family="display", size=31, color=palette.text, bold=True, anchor="midtop",
            max_width=card.width - 60,
        )
        reason_rect = pg.Rect(card.x + 44, card.y + 168, card.width - 88, 64)
        book.paragraph(
            surface, self.reason, reason_rect,
            size=14, color=palette.text_muted, align="center", line_gap=1.28,
        )
        # Небольшая декоративная линия.
        pg.draw.line(
            surface, palette.border_soft,
            (cx - 34, card.bottom - 156), (cx + 34, card.bottom - 156), 2,
        )
        gap = 12
        btn_w = (card.width - 64 - gap) // 2
        row_y = card.bottom - 134
        rematch = pg.Rect(card.x + 32, row_y, btn_w, 44)
        menu = pg.Rect(rematch.right + gap, row_y, btn_w, 44)
        draw_button(
            surface, book, palette, rematch, "Реванш",
            icon="refresh", style="primary", hovered=rematch.collidepoint(app.mouse_pos),
            font_size=15, icon_size=19,
        )
        draw_button(
            surface, book, palette, menu, "В меню",
            icon="home", style="secondary", hovered=menu.collidepoint(app.mouse_pos),
            font_size=15, icon_size=19,
        )
        board_btn = pg.Rect(cx - 115, card.bottom - 74, 230, 38)
        draw_button(
            surface, book, palette, board_btn, "Посмотреть доску",
            style="ghost", hovered=board_btn.collidepoint(app.mouse_pos), font_size=13,
        )
        self.register_hit("rematch", rematch)
        self.register_hit("menu", menu)
        self.register_hit("close", board_btn)

    def on_action(self, action: str, app: "App") -> None:
        if action == "rematch":
            self.close(app)
            if self.on_rematch is not None:
                self.on_rematch()
        elif action == "menu":
            self.close(app)
            if self.on_menu is not None:
                self.on_menu()
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self.close(app)


# ---------------------------------------------------------------------- подсказка ИИ
class GameMenuModal(Modal):
    """Меню партии на паузе: продолжить, сменить сторону, сохранить, настройки."""

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 580, 500)
        x = card.x + 30
        iw = card.width - 60
        y = card.y + 26
        book.text(
            surface, "ПАРТИЯ НА ПАУЗЕ", (x, y),
            family="body", size=10, color=palette.accent, bold=True,
        )
        y += 22
        book.text(
            surface, "Меню партии", (x, y),
            family="display", size=29, color=palette.text, bold=True,
        )
        scene = app.scene
        session = getattr(scene, "session", None)
        if session is not None:
            y += 40
            players = getattr(session, "players", None)
            if players:
                info = (
                    f"{session.variant.name} · белые: {players['white'].name}"
                    f" · чёрные: {players['black'].name}"
                )
            else:
                info = session.variant.name
            book.text(
                surface, info, (x, y), family="body", size=12,
                color=palette.text_muted, max_width=iw,
            )
        y += 34
        can_switch = bool(getattr(scene, "can_switch_sides", False))
        hint = str(getattr(scene, "side_switch_hint", "") or "")
        button_h = 42
        gap = 8
        items = [
            ("pause.resume", "Продолжить", "play", "primary", True),
            ("pause.side", "Сменить сторону", "users", "secondary", can_switch),
            ("pause.save", "Сохранить партию", "save", "secondary", True),
            ("pause.settings", "Настройки", "gear", "secondary", True),
            ("pause.menu", "В главное меню", "home", "secondary", True),
        ]
        for action, label, icon, style, enabled in items:
            rect = pg.Rect(x, y, iw, button_h)
            draw_button(
                surface, book, palette, rect, label, icon=icon, style=style,
                enabled=enabled, hovered=enabled and rect.collidepoint(app.mouse_pos),
                font_size=14, icon_size=17,
            )
            if enabled:
                self.register_hit(action, rect)
            if action == "pause.side" and not enabled and hint:
                book.text(
                    surface, hint, (x + 4, rect.bottom + 2),
                    family="body", size=10, color=palette.text_faint, max_width=iw - 8,
                )
                y += 14
            y += button_h + gap

    def on_action(self, action: str, app: "App") -> None:
        scene = app.scene
        if action == "pause.resume":
            self.close(app)
        elif action == "pause.side":
            if bool(getattr(scene, "can_switch_sides", False)) and hasattr(scene, "switch_sides"):
                self.close(app)
                scene.switch_sides(app)
        elif action == "pause.save":
            self.close(app)
            app.open_save_dialog()
        elif action == "pause.settings":
            self.close(app)
            from .settings_modal import SettingsModal

            app.open_modal(SettingsModal())
        elif action == "pause.menu":
            self.close(app)
            if scene is not None:
                if hasattr(scene, "_request_menu"):
                    scene._request_menu(app)
                elif hasattr(scene, "on_action"):
                    scene.on_action("back", app)
        elif action == "close":
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self.close(app)


class HintModal(Modal):
    """Окно с рекомендованным ходом и программным объяснением."""

    def __init__(self, notation: str, explanation: str, *, result=None) -> None:
        super().__init__()
        self.notation = notation
        self.explanation = explanation
        self.result = result
        self.close_on_outside = True

    def draw(self, surface: pg.Surface, app: "App") -> None:
        palette, book = app.palette, app.fonts
        card = _present_modal(self, surface, app, 640, 460)
        cx = card.centerx
        x = card.x + 38
        badge = palette.accent_soft
        pg.draw.circle(surface, badge, (x + 26, card.y + 58), 27)
        draw_icon(surface, "book", (x + 26, card.y + 58), 26, palette.accent)
        book.text(
            surface, "Умная подсказка", (x + 66, card.y + 43),
            family="display", size=27, color=palette.text, bold=True,
        )
        book.text(
            surface, "Лучший ход по глубокому расчёту и его разбор", (x + 67, card.y + 78),
            family="body", size=12, color=palette.text_muted,
        )
        # Плашка с рекомендованным ходом.
        move_w = max(170, book.measure(self.notation, family="mono", size=21, bold=True)[0] + 40)
        move_rect = pg.Rect(x, card.y + 112, move_w, 48)
        rounded(
            surface, move_rect, palette.teal_soft, radius=13,
            border=1, border_color=mix(palette.teal_soft, palette.teal, 0.35),
        )
        book.text(
            surface, self.notation, (move_rect.centerx, move_rect.centery),
            family="mono", size=21, color=palette.teal, bold=True, anchor="center",
        )
        book.text(
            surface, "Рекомендованный ход", (move_rect.right + 16, move_rect.centery),
            family="body", size=12, color=palette.text_muted, anchor="midleft",
            max_width=card.right - 38 - move_rect.right - 16,
        )
        text_rect = pg.Rect(x, card.y + 180, card.width - 76, 186)
        book.paragraph(
            surface, self.explanation, text_rect,
            size=14, color=palette.text_muted, line_gap=1.3,
        )
        if self.result is not None:
            meta = (
                f"Глубина: {self.result.depth}  ·  узлов: {self.result.nodes}  ·  "
                f"{self.result.elapsed:.2f} с"
            )
            if self.result.alternatives:
                meta += f"  ·  равноценных ходов: {len(self.result.equal_moves)}"
            book.text(
                surface, meta, (x, card.y + 374),
                family="body", size=11, color=palette.text_faint, max_width=card.width - 76,
            )
        ok = pg.Rect(cx - 100, card.bottom - 66, 200, 42)
        draw_button(
            surface, book, palette, ok, "Понятно", style="primary",
            hovered=ok.collidepoint(app.mouse_pos), font_size=15,
        )
        self.register_hit("close", ok)

    def on_action(self, action: str, app: "App") -> None:
        if action in ("close",):
            self.close(app)

    def on_enter(self, app: "App") -> None:
        self.close(app)


# ---------------------------------------------------------------------- маленькая справка о сохранении
def format_duration_short(seconds: float) -> str:
    """Короткая длительность для подсказок интерфейса."""

    return format_time(seconds)


def __getattr__(name: str):
    """Ленивый реэкспорт обновлённого SettingsModal (см. settings_modal.py)."""

    if name == "SettingsModal":
        from .settings_modal import SettingsModal

        return SettingsModal
    raise AttributeError(name)
