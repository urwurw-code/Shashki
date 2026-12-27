"""Шесть стилей отрисовки шашек (фигур).

Рендер полностью программный (Pygame draw), без внешних зависимостей.
Стили Classic и Flat следуют цветам темы; Wood, Marble, Neon и Pixel имеют
собственную фиксированную палитру, поэтому остаются читаемыми на любой теме.
Состояния выделения/обязательного взятия рисуются общими оверлеями доски
поверх любого стиля.
"""

from __future__ import annotations

from dataclasses import dataclass

import pygame as pg

from .theme import Palette, mix

PIECE_STYLE_KEYS: tuple[str, ...] = (
    "classic", "flat", "wood", "marble", "neon", "pixel"
)


@dataclass(frozen=True, slots=True)
class PieceStyleInfo:
    key: str
    name: str
    description: str
    follows_theme: bool


PIECE_STYLE_INFO: dict[str, PieceStyleInfo] = {
    "classic": PieceStyleInfo(
        "classic", "Classic",
        "Круглые шашки с ободком, объёмным градиентом и короной у дамки; цвета из темы.",
        True,
    ),
    "flat": PieceStyleInfo(
        "flat", "Flat",
        "Плоские минималистичные шашки без градиентов и объёма; цвета следуют теме.",
        True,
    ),
    "wood": PieceStyleInfo(
        "wood", "Wood",
        "«Деревянные» шашки тёплых тонов с текстурой древесины и фигурной короной.",
        False,
    ),
    "marble": PieceStyleInfo(
        "marble", "Marble",
        "Мраморные шашки с прожилками, лёгким глянцем и золотой короной.",
        False,
    ),
    "neon": PieceStyleInfo(
        "neon", "Neon",
        "Неоновые контуры со свечением на тёмном корпусе; дамка — двойное кольцо.",
        False,
    ),
    "pixel": PieceStyleInfo(
        "pixel", "Pixel / Retro",
        "Пиксельные 8-bit шашки ступенчатой формы с пиксельной короной.",
        False,
    ),
}
PIECE_STYLE_LIST: tuple[PieceStyleInfo, ...] = tuple(
    PIECE_STYLE_INFO[key] for key in PIECE_STYLE_KEYS
)
# Удобный псевдоним в терминах требований п. 19.2.
PieceStyle = PieceStyleInfo


def normalize_piece_style(value: object) -> str:
    key = str(value or "").strip().lower()
    if key in ("retro", "pixel_retro"):
        key = "pixel"
    return key if key in PIECE_STYLE_INFO else "classic"


def _side_for_radius(radius: int) -> tuple[int, int]:
    radius = max(6, int(radius))
    side = max(20, int(round(radius * 2.54)))
    return side, radius


def _anchor(side: int, radius: int) -> tuple[float, float]:
    return side / 2.0, side / 2.0 - radius * 0.035


def _crown_points(cx: float, cy: float, scale: float) -> list[tuple[int, int]]:
    shape = (
        (-0.43, 0.26), (-0.50, -0.24), (-0.19, -0.02), (0.0, -0.45),
        (0.19, -0.02), (0.50, -0.24), (0.43, 0.26),
    )
    return [
        (int(cx + px * scale), int(cy + 0.015 * scale + py * scale))
        for px, py in shape
    ]


def _draw_polygon_crown(
    surf: pg.Surface, cx: float, cy: float, radius: int, color: tuple[int, int, int],
    *, shadow: bool = True,
) -> None:
    scale = radius * 0.86
    points = _crown_points(cx, cy, scale)
    if shadow:
        pg.draw.polygon(
            surf, mix(color, (0, 0, 0), 0.35),
            [(x + int(radius * 0.045), y + int(radius * 0.05)) for x, y in points],
        )
    pg.draw.polygon(surf, color, points)
    base = pg.Rect(
        int(cx - scale * 0.44), int(cy + scale * 0.285),
        int(scale * 0.88), max(2, int(scale * 0.17)),
    )
    pg.draw.rect(surf, color, base, border_radius=max(2, int(scale * 0.05)))
    gem = mix(color, (255, 255, 255), 0.55)
    for px, py in ((-0.49, -0.235), (0.0, -0.43), (0.49, -0.235)):
        pg.draw.circle(
            surf, gem,
            (int(cx + px * scale), int(cy + 0.015 * radius * 0.86 + py * scale)),
            max(2, int(scale * 0.052)),
        )


def _draw_star(
    surf: pg.Surface, cx: float, cy: float, radius: float,
    color: tuple[int, int, int],
) -> None:
    import math

    points: list[tuple[int, int]] = []
    for index in range(10):
        angle = -math.pi / 2 + index * math.pi / 5
        rr = radius if index % 2 == 0 else radius * 0.45
        points.append((int(cx + math.cos(angle) * rr), int(cy + math.sin(angle) * rr)))
    pg.draw.polygon(surf, color, points)


def _render_flat(color: str, king: bool, radius: int, palette: Palette) -> tuple[pg.Surface, float, float]:
    side, radius = _side_for_radius(radius)
    cx, cy = _anchor(side, radius)
    surf = pg.Surface((side, side), pg.SRCALPHA)
    if color == "white":
        rim, base = palette.piece_white_rim, palette.piece_white_base
        mark = palette.crown_white
    else:
        rim, base = palette.piece_black_rim, palette.piece_black_base
        mark = palette.crown_black
    pg.draw.circle(surf, rim, (int(cx), int(cy)), int(radius * 0.96))
    pg.draw.circle(surf, base, (int(cx), int(cy)), int(radius * 0.86))
    if king:
        pg.draw.circle(surf, mark, (int(cx), int(cy)), int(radius * 0.60), max(2, int(radius * 0.09)))
        _draw_star(surf, cx, cy, radius * 0.34, mark)
    else:
        pg.draw.circle(surf, mix(base, rim, 0.35), (int(cx), int(cy)), int(radius * 0.25))
    return surf, *_anchor(side, radius)


def _render_wood(color: str, king: bool, radius: int, palette: Palette) -> tuple[pg.Surface, float, float]:
    side, radius = _side_for_radius(radius)
    cx, cy = _anchor(side, radius)
    surf = pg.Surface((side, side), pg.SRCALPHA)
    if color == "white":
        rim, base = (111, 70, 35), (228, 192, 138)
        light, shade, crown = (249, 224, 178), (176, 130, 78), (255, 213, 124)
    else:
        rim, base = (34, 20, 12), (78, 48, 30)
        light, shade, crown = (136, 94, 62), (48, 30, 20), (230, 177, 102)
    shadow = pg.Surface((side, side), pg.SRCALPHA)
    pg.draw.circle(shadow, (0, 0, 0, 95), (int(cx), int(cy + radius * 0.10)), int(radius * 1.04))
    surf.blit(shadow, (0, 0))
    pg.draw.circle(surf, rim, (int(cx), int(cy)), int(radius * 0.97))
    # Деревянные годовые кольца: несколько концентрических кругов с текстурой.
    bands = 8
    for index in range(bands):
        t = index / (bands - 1)
        rr = radius * (0.92 - 0.72 * t)
        col = mix(base, light, 0.12 + 0.40 * t) if index % 2 == 0 else mix(base, shade, 0.16)
        pg.draw.circle(surf, col, (int(cx), int(cy)), int(rr))
    # Прожилки дерева — короткие дуги, детерминированные по цвету.
    for offset in range(3):
        rr = int(radius * (0.70 - offset * 0.17))
        rect = pg.Rect(int(cx - rr), int(cy - rr), rr * 2, rr * 2)
        pg.draw.arc(surf, shade, rect, 0.3 + offset * 0.7, 1.4 + offset * 0.6, max(1, int(radius * 0.035)))
        pg.draw.arc(surf, light, rect.inflate(-4, -4), 3.4 + offset * 0.3, 4.4 + offset * 0.3, max(1, int(radius * 0.025)))
    pg.draw.circle(surf, rim, (int(cx), int(cy)), int(radius * 0.92), max(2, int(radius * 0.055)))
    if king:
        _draw_polygon_crown(surf, cx, cy, radius, crown)
    else:
        pg.draw.circle(surf, mix(shade, base, 0.30), (int(cx), int(cy)), int(radius * 0.18))
    return surf, *_anchor(side, radius)


def _render_marble(color: str, king: bool, radius: int, palette: Palette) -> tuple[pg.Surface, float, float]:
    side, radius = _side_for_radius(radius)
    cx, cy = _anchor(side, radius)
    surf = pg.Surface((side, side), pg.SRCALPHA)
    if color == "white":
        rim, base = (126, 135, 147), (235, 238, 243)
        vein, crown = (162, 173, 190), (218, 174, 92)
    else:
        rim, base = (19, 22, 28), (58, 62, 73)
        vein, crown = (112, 120, 137), (242, 195, 103)
    pg.draw.circle(surf, rim, (int(cx), int(cy)), int(radius * 0.97))
    pg.draw.circle(surf, base, (int(cx), int(cy)), int(radius * 0.91))
    # Мраморные разводы: детерминированные изогнутые полосы.
    for index in range(3):
        rect = pg.Rect(
            int(cx - radius * (0.72 - index * 0.17)),
            int(cy - radius * (0.62 - index * 0.13)),
            int(radius * (1.32 - index * 0.28)),
            int(radius * (1.16 - index * 0.24)),
        )
        start = 0.5 + index * 0.9
        pg.draw.arc(surf, vein, rect, start, start + 1.6, max(1, int(radius * 0.045)))
        pg.draw.arc(surf, mix(vein, base, 0.45), rect.inflate(-5, -5), start + 2.3, start + 3.3, max(1, int(radius * 0.028)))
    highlight = pg.Surface((side, side), pg.SRCALPHA)
    pg.draw.ellipse(
        highlight, (255, 255, 255, 80 if color == "white" else 58),
        pg.Rect(int(cx - radius * 0.58), int(cy - radius * 0.68), int(radius * 0.9), int(radius * 0.36)),
    )
    surf.blit(highlight, (0, 0))
    pg.draw.circle(surf, mix(rim, (255, 255, 255), 0.22), (int(cx), int(cy)), int(radius * 0.91), max(1, int(radius * 0.03)))
    if king:
        _draw_polygon_crown(surf, cx, cy, radius, crown)
    else:
        pg.draw.circle(surf, mix(vein, base, 0.4), (int(cx), int(cy)), int(radius * 0.17))
    return surf, *_anchor(side, radius)


def _render_neon(color: str, king: bool, radius: int, palette: Palette) -> tuple[pg.Surface, float, float]:
    side, radius = _side_for_radius(radius)
    cx, cy = _anchor(side, radius)
    surf = pg.Surface((side, side), pg.SRCALPHA)
    if color == "white":
        glow, body, inner = (70, 236, 255), (13, 30, 38), (197, 250, 255)
    else:
        glow, body, inner = (255, 92, 201), (29, 14, 35), (255, 196, 235)
    # Свечение: несколько полупрозрачных колец на отдельном слое.
    halo = pg.Surface((side, side), pg.SRCALPHA)
    for width, opacity in ((int(radius * 0.20), 22), (int(radius * 0.12), 45), (int(radius * 0.065), 90)):
        pg.draw.circle(halo, (*glow, opacity), (int(cx), int(cy)), int(radius * 0.9), max(2, width))
    surf.blit(halo, (0, 0))
    pg.draw.circle(surf, body, (int(cx), int(cy)), int(radius * 0.90))
    pg.draw.circle(surf, glow, (int(cx), int(cy)), int(radius * 0.90), max(2, int(radius * 0.075)))
    pg.draw.circle(surf, inner, (int(cx), int(cy)), int(radius * 0.70), max(1, int(radius * 0.03)))
    if king:
        pg.draw.circle(surf, glow, (int(cx), int(cy)), int(radius * 0.53), max(2, int(radius * 0.055)))
        _draw_star(surf, cx, cy, radius * 0.32, glow)
    else:
        pg.draw.circle(surf, glow, (int(cx), int(cy)), int(radius * 0.19))
    return surf, *_anchor(side, radius)


def _render_pixel(color: str, king: bool, radius: int, palette: Palette) -> tuple[pg.Surface, float, float]:
    side, radius = _side_for_radius(radius)
    cx, cy = _anchor(side, radius)
    surf = pg.Surface((side, side), pg.SRCALPHA)
    if color == "white":
        rim, base, light, crown = (78, 65, 50), (244, 235, 207), (255, 251, 232), (244, 189, 66)
    else:
        rim, base, light, crown = (22, 20, 34), (68, 67, 94), (120, 115, 154), (255, 215, 112)
    # Ступенчатая форма: сетка из «пикселей».
    block = max(2, int(round(side / 16)))
    cells = max(5, side // block)
    start = (side - cells * block) // 2
    center_cell = (cells - 1) / 2.0
    pixel_radius = radius / block * 0.94
    for row in range(cells):
        for col in range(cells):
            dx = col - center_cell
            dy = row - center_cell
            # Квадратная «евклидова» метрика даёт 8-bit ступеньки.
            metric = max(abs(dx), abs(dy)) * 0.78 + ((dx * dx + dy * dy) ** 0.5) * 0.28
            if metric > pixel_radius:
                continue
            if metric > pixel_radius - 0.9:
                colr = rim
            elif metric > pixel_radius * 0.77 and (row + col) % 3 == 0:
                colr = light if color == "white" else mix(base, light, 0.35)
            else:
                colr = base
            pg.draw.rect(
                surf, colr,
                pg.Rect(start + col * block, start + row * block, block, block),
            )
    if king:
        # Пиксельная корона из прямоугольных зубцов.
        cw = max(3, block)
        for offset, height_cells in ((-3, 2), (-1, 3), (1, 3), (3, 2)):
            x = int(cx + offset * cw) - cw // 2
            pg.draw.rect(surf, crown, pg.Rect(x, int(cy - radius * 0.05 - height_cells * cw), cw, height_cells * cw + cw))
        pg.draw.rect(
            surf, crown,
            pg.Rect(int(cx - 3.6 * cw), int(cy + radius * 0.16), int(7.2 * cw), cw),
        )
        pg.draw.rect(surf, mix(crown, (255, 255, 255), 0.45), pg.Rect(int(cx - cw // 2), int(cy - cw // 2), cw, cw))
    else:
        pg.draw.rect(
            surf, light,
            pg.Rect(int(cx - block), int(cy - block), block * 2, block * 2),
        )
    return surf, *_anchor(side, radius)


_RENDERERS = {
    "flat": _render_flat,
    "wood": _render_wood,
    "marble": _render_marble,
    "neon": _render_neon,
    "pixel": _render_pixel,
}


def render_styled_piece(
    style: str, color: str, king: bool, radius: int, palette: Palette
) -> tuple[pg.Surface, float, float]:
    """Отрисовать не-Classic стиль. Возвращает (surface, anchor_x, anchor_y)."""

    key = normalize_piece_style(style)
    renderer = _RENDERERS.get(key)
    if renderer is None:
        raise ValueError(f"Стиль {style!r} не поддерживает отдельный рендер")
    return renderer(color, bool(king), int(radius), palette)


__all__ = [
    "PIECE_STYLE_INFO",
    "PIECE_STYLE_KEYS",
    "PIECE_STYLE_LIST",
    "PieceStyleInfo",
    "PieceStyle",
    "normalize_piece_style",
    "render_styled_piece",
]
