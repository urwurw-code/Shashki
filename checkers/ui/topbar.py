"""Общая верхняя панель и обработка общих действий интерфейса."""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

import pygame as pg

from .modals import RulesModal
from .settings_modal import SettingsModal
from .widgets import draw_brand, draw_button

if TYPE_CHECKING:  # pragma: no cover
    from .app import App
    from .base import HitMixin


def top_bar_height(surface: pg.Surface) -> int:
    """Высота верхней панели для текущего размера окна."""

    return 68 if surface.get_height() >= 760 else 58


def draw_top_bar(
    surface: pg.Surface,
    app: "App",
    owner: "HitMixin",
    *,
    show_back: bool = False,
    right: Sequence[tuple[str, str, str]] | None = None,
    title: str | None = None,
    muted_brand: bool = False,
) -> int:
    """Нарисовать логотип, необязательную кнопку «назад» и правые действия.

    ``right`` — последовательность ``(действие, подпись, иконка)``. Если не
    задана, используется стандартный набор: правила, настройки и переключатель
    темы. Возвращает высоту панели.
    """

    palette, book = app.palette, app.fonts
    width, height = surface.get_size()
    margin = max(20, min(54, int(width * 0.04)))
    bar_h = top_bar_height(surface)
    cy = bar_h // 2
    x = margin
    if show_back:
        back_rect = pg.Rect(x, cy - 19, 40, 38)
        draw_button(
            surface, book, palette, back_rect, "", icon="chevron_left",
            style="ghost", hovered=back_rect.collidepoint(app.mouse_pos),
            icon_size=20, radius=11,
        )
        owner.register_hit("back", back_rect)
        x += 49
    brand_size = 22 if height >= 760 else 20
    brand_w = draw_brand(
        surface, book, palette, x, cy - brand_size, size=brand_size, muted=muted_brand
    )
    if title:
        tx = x + brand_w + 8
        pg.draw.line(surface, palette.border, (tx - 12, cy - 10), (tx - 12, cy + 10), 1)
        book.text(
            surface, title.upper(), (tx + 2, cy),
            family="body", size=11, color=palette.text_faint, bold=True,
            anchor="midleft", max_width=width - tx - margin - 220,
        )

    if right is None:
        compact = width < 1030
        right = (
            ("rules", "" if compact else "Правила", "book"),
            ("settings", "" if compact else "Настройки", "gear"),
            ("theme", "", "sun" if app.theme_type == "dark" else "moon"),
            ("exit", "" if compact else "Выход", "exit"),
        )
    cursor_right = width - margin
    btn_h = 38 if height >= 760 else 36
    for action, label, icon in reversed(list(right)):
        text_w = book.measure(label, family="body", size=13, bold=False)[0] if label else 0
        btn_w = (text_w + 44) if label else 42
        rect = pg.Rect(cursor_right - btn_w, cy - btn_h // 2, btn_w, btn_h)
        draw_button(
            surface, book, palette, rect, label, icon=icon, style="ghost",
            hovered=rect.collidepoint(app.mouse_pos), font_size=13, icon_size=18,
            radius=11,
        )
        owner.register_hit(action, rect)
        cursor_right -= btn_w + 5
    pg.draw.line(
        surface, palette.border_soft, (margin, bar_h - 1), (width - margin, bar_h - 1), 1
    )
    return bar_h


def handle_common_action(action: str, app: "App") -> bool:
    """Обработать «rules», «settings», «theme». Вернуть ``True``, если обработано."""

    if action == "rules":
        app.open_modal(RulesModal())
        return True
    if action == "settings":
        app.open_modal(SettingsModal())
        return True
    if action == "theme":
        app.toggle_theme()
        return True
    if action == "exit":
        app.request_exit()
        return True
    return False
