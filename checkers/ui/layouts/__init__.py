"""Шесть вариантов оформления экрана и меню.

Цвета берутся из Palette (темы), а здесь задаются только компоновка и декор
фона. Все экраны вызывают :func:`paint_background`, поэтому переключение
оформления работает без перезапуска и одинаково для меню, партии, обучения,
настроек, выбора стороны, сетевых экранов и чата.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pygame as pg

from ..theme import Palette, alpha, mix

LAYOUT_KEYS: tuple[str, ...] = (
    "classic", "sidebar", "cards", "minimal", "board", "glass"
)


@dataclass(frozen=True, slots=True)
class LayoutInfo:
    key: str
    name: str
    description: str


LAYOUT_INFO: dict[str, LayoutInfo] = {
    "classic": LayoutInfo(
        "classic", "Classic",
        "Классическое вертикальное меню, аккуратные кнопки, мягкий фон без лишнего декора.",
    ),
    "sidebar": LayoutInfo(
        "sidebar", "Sidebar",
        "Боковая панель навигации слева, основной контент правее.",
    ),
    "cards": LayoutInfo(
        "cards", "Cards",
        "Плиточное меню: крупные карточки-плитки с иконками.",
    ),
    "minimal": LayoutInfo(
        "minimal", "Minimal",
        "Минимализм: тонкие разделители, много воздуха и только необходимые элементы.",
    ),
    "board": LayoutInfo(
        "board", "Board-themed",
        "Меню стилизовано под шашечную доску: фон-доска и декоративные шашки.",
    ),
    "glass": LayoutInfo(
        "glass", "Glass / Blur",
        "Полупрозрачные панели с размытием фона (glassmorphism).",
    ),
}
LAYOUT_LIST: tuple[LayoutInfo, ...] = tuple(LAYOUT_INFO[key] for key in LAYOUT_KEYS)


def normalize_layout_key(value: Any) -> str:
    aliases = {"board_themed": "board", "glass_blur": "glass", "glass_blur_": "glass"}
    key = aliases.get(str(value or ""), str(value or ""))
    return key if key in LAYOUT_INFO else "classic"


def _soft_circles(surface: pg.Surface, palette: Palette) -> None:
    width, height = surface.get_size()
    layer = pg.Surface((width, height), pg.SRCALPHA)
    pg.draw.circle(
        layer, alpha(palette.accent, 16),
        (int(width * 0.84), int(height * 0.42)), int(min(width, height) * 0.46),
    )
    pg.draw.circle(
        layer, alpha(palette.teal, 10),
        (int(width * 0.07), int(height * 0.94)), int(min(width, height) * 0.34),
    )
    surface.blit(layer, (0, 0))


class BaseLayout:
    key = "classic"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        surface.fill(palette.bg)
        _soft_circles(surface, palette)


class ClassicLayout(BaseLayout):
    key = "classic"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        surface.fill(palette.bg)
        _soft_circles(surface, palette)
        width, _height = surface.get_size()
        pg.draw.line(
            surface, mix(palette.border_soft, palette.bg, 0.45),
            (int(width * 0.04), 6), (int(width * 0.96), 6), 1,
        )


class SidebarLayout(BaseLayout):
    key = "sidebar"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        width, height = surface.get_size()
        surface.fill(palette.bg_soft)
        rail_w = max(30, min(38, int(width * 0.032)))
        pg.draw.rect(surface, palette.surface_alt, pg.Rect(0, 0, rail_w, height))
        pg.draw.line(surface, palette.border, (rail_w, 0), (rail_w, height), 1)
        # Мини-навигация: значки-плитки, не перекрывающие контент.
        cy = 86
        for index in range(6):
            rect = pg.Rect(rail_w // 2 - 5, cy - 5, 10, 10)
            color = palette.accent if index == 0 else palette.text_faint
            pg.draw.circle(surface, color, rect.center, 3)
            if index == 0:
                pg.draw.circle(surface, palette.accent_soft, rect.center, 9, 1)
            cy += 46
        accent_bar = pg.Rect(0, 70, 3, 56)
        pg.draw.rect(surface, palette.accent, accent_bar)
        layer = pg.Surface((width, height), pg.SRCALPHA)
        pg.draw.circle(
            layer, alpha(palette.accent, 12),
            (int(width * 0.9), int(height * 0.2)), int(min(width, height) * 0.36),
        )
        surface.blit(layer, (0, 0))


class CardsLayout(BaseLayout):
    key = "cards"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        width, height = surface.get_size()
        surface.fill(palette.bg)
        _soft_circles(surface, palette)
        layer = pg.Surface((width, height), pg.SRCALPHA)
        tile_w = max(140, width // 4 - 18)
        tile_h = max(84, height // 3 - 18)
        gap = 18
        for row in range(3):
            for col in range(4):
                rect = pg.Rect(
                    col * (tile_w + gap) + 14,
                    row * (tile_h + gap) + 30,
                    tile_w, tile_h,
                )
                if rect.x > width or rect.y > height:
                    continue
                pg.draw.rect(
                    layer, alpha(palette.surface, 28),
                    rect, width=1, border_radius=18,
                )
                pg.draw.circle(
                    layer, alpha(palette.accent, 18),
                    (rect.x + 26, rect.y + 24), 3,
                )
        surface.blit(layer, (0, 0))


class MinimalLayout(BaseLayout):
    key = "minimal"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        width, height = surface.get_size()
        surface.fill(palette.bg)
        # Никаких цветовых пятен: только тонкая линия и небольшой акцент.
        pg.draw.line(
            surface, palette.border_soft,
            (int(width * 0.04), 46), (int(width * 0.96), 46), 1,
        )
        pg.draw.line(
            surface, palette.border_soft,
            (int(width * 0.04), height - 42), (int(width * 0.96), height - 42), 1,
        )
        pg.draw.rect(surface, palette.accent, pg.Rect(int(width * 0.04), 45, 38, 2))


class BoardThemedLayout(BaseLayout):
    key = "board"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        width, height = surface.get_size()
        surface.fill(palette.bg)
        layer = pg.Surface((width, height), pg.SRCALPHA)
        cell = max(52, min(96, int(max(width, height) / 9)))
        rows = height // cell + 2
        cols = width // cell + 2
        offset = -cell // 2
        for row in range(rows):
            for col in range(cols):
                if (row + col) % 2:
                    color = palette.board_dark
                    opacity = 26 if palette.border and palette.bg[0] < 80 else 22
                else:
                    color = palette.board_light
                    opacity = 10 if palette.bg[0] < 80 else 30
                pg.draw.rect(
                    layer, alpha(color, opacity),
                    pg.Rect(offset + col * cell, offset + row * cell, cell, cell),
                )
        # Пара полупрозрачных шашек-декора в углах.
        radius = int(cell * 0.33)
        for cx, cy, color in (
            (int(width * 0.93), int(height * 0.88), palette.piece_black_base),
            (int(width * 0.88), int(height * 0.72), palette.piece_white_base),
            (int(width * 0.58), int(height * 0.08), palette.piece_black_base),
        ):
            pg.draw.circle(layer, alpha(color, 38), (cx, cy), radius)
            pg.draw.circle(layer, alpha(color, 70), (cx, cy), radius, 2)
        pg.draw.rect(
            layer, alpha(palette.bg, 110),
            pg.Rect(0, 0, width, height),
        )
        surface.blit(layer, (0, 0))
        _soft_circles(surface, palette)


class GlassLayout(BaseLayout):
    key = "glass"

    def draw_background(self, surface: pg.Surface, palette: Palette) -> None:
        width, height = surface.get_size()
        surface.fill(palette.bg)
        blobs = pg.Surface((width // 4, height // 4), pg.SRCALPHA)
        small = (width // 4, height // 4)
        pg.draw.circle(
            blobs, alpha(palette.accent, 120),
            (int(small[0] * 0.82), int(small[1] * 0.25)), int(min(small) * 0.42),
        )
        pg.draw.circle(
            blobs, alpha(palette.teal, 95),
            (int(small[0] * 0.12), int(small[1] * 0.85)), int(min(small) * 0.4),
        )
        pg.draw.circle(
            blobs, alpha(palette.accent, 70),
            (int(small[0] * 0.35), int(small[1] * 0.15)), int(min(small) * 0.24),
        )
        try:
            blurred = pg.transform.gaussian_blur(blobs, max(2, min(14, width // 110)))
        except (AttributeError, pg.error):
            blurred = pg.transform.smoothscale(
                pg.transform.smoothscale(blobs, (width, height)), (width, height)
            )
        try:
            blurred = pg.transform.smoothscale(blurred, (width, height))
        except (ValueError, pg.error):
            pass
        surface.blit(blurred, (0, 0))
        # Стеклянные панели-подложки.
        glass = pg.Surface((width, height), pg.SRCALPHA)
        for rect in (
            pg.Rect(int(width * 0.03), int(height * 0.07), int(width * 0.94), int(height * 0.86)),
            pg.Rect(int(width * 0.46), int(height * 0.11), int(width * 0.49), int(height * 0.3)),
        ):
            if rect.width > 10 and rect.height > 10:
                pg.draw.rect(glass, alpha(palette.surface, 58), rect, border_radius=24)
                pg.draw.rect(glass, alpha(palette.text, 26), rect, width=1, border_radius=24)
        pg.draw.line(
            glass, alpha(palette.text, 34),
            (int(width * 0.06), int(height * 0.09)),
            (int(width * 0.94), int(height * 0.09)), 1,
        )
        surface.blit(glass, (0, 0))


LAYOUT_CLASSES: dict[str, type[BaseLayout]] = {
    "classic": ClassicLayout,
    "sidebar": SidebarLayout,
    "cards": CardsLayout,
    "minimal": MinimalLayout,
    "board": BoardThemedLayout,
    "glass": GlassLayout,
}
_layout_instances: dict[str, BaseLayout] = {key: cls() for key, cls in LAYOUT_CLASSES.items()}


def get_layout(key: str) -> BaseLayout:
    return _layout_instances.get(normalize_layout_key(key), _layout_instances["classic"])


def render_background(surface: pg.Surface, palette: Palette, layout_key: str) -> None:
    """Нарисовать фон для выбранного оформления."""

    get_layout(layout_key).draw_background(surface, palette)


def draw_layout_preview(
    target: pg.Surface, rect: pg.Rect, palette: Palette, layout_key: str
) -> None:
    """Нарисовать миниатюру оформления в прямоугольник (для настроек)."""

    rect = rect.copy()
    if rect.width <= 2 or rect.height <= 2:
        return
    mini = pg.Surface((rect.width, rect.height), pg.SRCALPHA)
    render_background(mini, palette, layout_key)
    target.blit(mini, rect.topleft)
    pg.draw.rect(target, palette.border, rect, 1, border_radius=8)


__all__ = [
    "BaseLayout",
    "BoardThemedLayout",
    "CardsLayout",
    "ClassicLayout",
    "GlassLayout",
    "LAYOUT_CLASSES",
    "LAYOUT_INFO",
    "LAYOUT_KEYS",
    "LAYOUT_LIST",
    "LayoutInfo",
    "MinimalLayout",
    "SidebarLayout",
    "draw_layout_preview",
    "get_layout",
    "normalize_layout_key",
    "render_background",
]
