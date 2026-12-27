"""Небольшие помощники для текстовых полей ввода (без IME-зависимостей)."""

from __future__ import annotations

import pygame as pg


def clean_typed_text(value: str) -> str:
    """Убрать управляющие символы из вставленного/введённого текста."""

    return "".join(ch for ch in str(value or "") if ch >= " " and ch != "\x7f")


def tail_text(book, text: str, max_width: int, size: int = 14) -> str:
    """Показать конец длинной строки, чтобы курсор оставался видимым."""

    if book.measure(text, family="body", size=size)[0] <= max_width:
        return text
    low, high = 1, len(text)
    while low < high:
        mid = (low + high) // 2
        if book.measure("…" + text[mid:], family="body", size=size)[0] <= max_width:
            high = mid
        else:
            low = mid + 1
    return "…" + text[low:]


def draw_text_field(
    surface: pg.Surface,
    book,
    palette,
    rect: pg.Rect,
    text: str,
    placeholder: str,
    *,
    focused: bool,
    now: float,
    font_size: int = 14,
    show_cursor: bool = True,
) -> None:
    """Нарисовать поле с текстом/заполнителем и мигающим курсором."""

    from .widgets import rounded

    rounded(
        surface, rect,
        palette.surface_high if focused else palette.surface_alt,
        radius=11, border=2 if focused else 1,
        border_color=palette.accent if focused else palette.border,
    )
    if text:
        shown = tail_text(book, text, rect.width - 24, font_size)
        color = palette.text
    else:
        shown = placeholder
        color = palette.text_faint
    book.text(
        surface, shown, (rect.x + 12, rect.centery),
        family="body", size=font_size, color=color, anchor="midleft",
    )
    if focused and show_cursor and (now % 1.0) < 0.55:
        cursor_x = rect.x + 12 + book.measure(shown, family="body", size=font_size)[0] + 2
        if cursor_x < rect.right - 10:
            pg.draw.line(
                surface, palette.accent,
                (cursor_x, rect.centery - 11), (cursor_x, rect.centery + 11), 2,
            )


def wrap_paste(text: str, limit: int) -> str:
    """Обрезать вставляемый текст до лимита поля."""

    return clean_typed_text(text)[: max(0, int(limit))]


__all__ = ["clean_typed_text", "draw_text_field", "tail_text", "wrap_paste"]
