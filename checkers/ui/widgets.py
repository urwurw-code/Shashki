"""Типографика, кнопки, иконки и небольшие графические примитивы Pygame."""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import pygame as pg

from .theme import ColorRGB, ColorRGBA, Palette, alpha, mix


# ---------------------------------------------------------------------- шрифты
def _find_font(candidates: Sequence[str]) -> str | None:
    for name in candidates:
        try:
            path = pg.font.match_font(name)
        except Exception:  # pragma: no cover - защита от необычного окружения
            path = None
        if path:
            return path
    return None


class FontBook:
    """Кэш шрифтов и отрендеренных text-сюрфейсов."""

    BODY_CANDIDATES = (
        "segoeui",
        "aptos",
        "dejavusans",
        "liberationsans",
        "notosans",
        "arial",
        "tahoma",
    )
    DISPLAY_CANDIDATES = (
        "cambria",
        "georgia",
        "constantia",
        "dejavuserif",
        "liberationserif",
        "timesnewroman",
        "notoserif",
    )
    MONO_CANDIDATES = (
        "cascadiamono",
        "consolas",
        "dejavusansmono",
        "liberationmono",
        "couriernew",
    )

    def __init__(self) -> None:
        self._paths = {
            "body": _find_font(self.BODY_CANDIDATES),
            "display": _find_font(self.DISPLAY_CANDIDATES),
            "mono": _find_font(self.MONO_CANDIDATES),
        }
        self._fonts: dict[tuple[str, int, bool, bool], pg.font.Font] = {}
        self._text_cache: dict[tuple, pg.Surface] = {}
        self._wrap_cache: dict[tuple, list[str]] = {}

    def font(
        self, family: str = "body", size: int = 16, *, bold: bool = False, italic: bool = False
    ) -> pg.font.Font:
        """Получить шрифт (с кэшированием)."""

        key = (family, max(6, int(round(size))), bool(bold), bool(italic))
        font = self._fonts.get(key)
        if font is None:
            path = self._paths.get(family) or self._paths.get("body")
            font = pg.font.Font(path, key[1])
            font.set_bold(key[2])
            font.set_italic(key[3])
            self._fonts[key] = font
        return font

    def _surface(
        self,
        text: str,
        family: str,
        size: int,
        color: ColorRGB,
        bold: bool,
        italic: bool,
    ) -> pg.Surface:
        key = (text, family, int(round(size)), tuple(color), bool(bold), bool(italic))
        cached = self._text_cache.get(key)
        if cached is not None:
            return cached
        rendered = self.font(family, size, bold=bold, italic=italic).render(
            text, True, color
        )
        if len(self._text_cache) > 5000:
            self._text_cache.clear()
        self._text_cache[key] = rendered
        return rendered

    def measure(
        self,
        text: str,
        *,
        family: str = "body",
        size: int = 16,
        bold: bool = False,
        italic: bool = False,
    ) -> tuple[int, int]:
        """Ширина и высота одной строки."""

        font = self.font(family, size, bold=bold, italic=italic)
        return font.size(text)

    def ellipsize(
        self,
        text: str,
        max_width: int,
        *,
        family: str = "body",
        size: int = 16,
        bold: bool = False,
    ) -> str:
        """Обрезать строку с многоточием по ширине."""

        font = self.font(family, size, bold=bold)
        if font.size(text)[0] <= max_width:
            return text
        ellipsis = "…"
        ellipsis_width = font.size(ellipsis)[0]
        if ellipsis_width > max_width:
            return ""
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if font.size(text[:mid] + ellipsis)[0] <= max_width:
                low = mid
            else:
                high = mid - 1
        return text[:low].rstrip() + ellipsis

    def text(
        self,
        target: pg.Surface,
        text: str,
        pos: tuple[int, int] | tuple[float, float],
        *,
        family: str = "body",
        size: int = 16,
        color: ColorRGB,
        bold: bool = False,
        italic: bool = False,
        anchor: str = "topleft",
        max_width: int | None = None,
    ) -> pg.Rect:
        """Нарисовать текст с выравниванием; вернуть занятый прямоугольник."""

        if max_width is not None and max_width > 0:
            text = self.ellipsize(
                text, int(max_width), family=family, size=size, bold=bold
            )
        rendered = self._surface(text, family, size, color, bold, italic)
        rect = rendered.get_rect()
        setattr(rect, anchor, (int(round(pos[0])), int(round(pos[1]))))
        target.blit(rendered, rect)
        return rect

    def wrapped(
        self,
        text: str,
        max_width: int,
        *,
        family: str = "body",
        size: int = 16,
        bold: bool = False,
        italic: bool = False,
    ) -> list[str]:
        """Разбить текст на строки по ширине."""

        key = (text, int(max_width), family, int(round(size)), bool(bold), bool(italic))
        cached = self._wrap_cache.get(key)
        if cached is not None:
            return cached
        font = self.font(family, size, bold=bold, italic=italic)
        lines: list[str] = []
        for paragraph in text.split("\n"):
            if not paragraph.strip():
                lines.append("")
                continue
            current = ""
            for word in paragraph.split():
                candidate = word if not current else current + " " + word
                if font.size(candidate)[0] <= max_width or not current:
                    if font.size(candidate)[0] > max_width and not current:
                        # Очень длинное слово режем посимвольно.
                        chunk = ""
                        for char in word:
                            if font.size(chunk + char)[0] <= max_width or not chunk:
                                chunk += char
                            else:
                                lines.append(chunk)
                                chunk = char
                        current = chunk
                    else:
                        current = candidate
                else:
                    lines.append(current)
                    current = word
            if current:
                lines.append(current)
        if len(self._wrap_cache) > 800:
            self._wrap_cache.clear()
        self._wrap_cache[key] = lines
        return lines

    def paragraph(
        self,
        target: pg.Surface,
        text: str,
        rect: pg.Rect,
        *,
        family: str = "body",
        size: int = 16,
        color: ColorRGB,
        bold: bool = False,
        italic: bool = False,
        line_gap: float = 1.28,
        align: str = "left",
        max_lines: int | None = None,
        ellipsis_last: bool = True,
    ) -> int:
        """Нарисовать многострочный текст в прямоугольнике; вернуть новый Y."""

        lines = self.wrapped(text, rect.width, family=family, size=size, bold=bold, italic=italic)
        if max_lines is not None and len(lines) > max_lines:
            lines = lines[:max_lines]
            if ellipsis_last and lines:
                lines[-1] = self.ellipsize(
                    lines[-1] + "…", rect.width, family=family, size=size, bold=bold
                )
        line_height = max(1, int(round(self.font(family, size, bold=bold).get_linesize() * line_gap)))
        y = rect.y
        for line in lines:
            if y + line_height > rect.bottom + 2 and max_lines is None:
                break
            if line:
                if align == "center":
                    self.text(
                        target, line, (rect.centerx, y), family=family, size=size,
                        color=color, bold=bold, italic=italic, anchor="midtop",
                        max_width=rect.width,
                    )
                elif align == "right":
                    self.text(
                        target, line, (rect.right, y), family=family, size=size,
                        color=color, bold=bold, italic=italic, anchor="topright",
                        max_width=rect.width,
                    )
                else:
                    self.text(
                        target, line, (rect.x, y), family=family, size=size,
                        color=color, bold=bold, italic=italic, anchor="topleft",
                        max_width=rect.width,
                    )
            y += line_height
        return y


def format_time(seconds: float) -> str:
    """Формат таймера ``мм:сс`` (или ``ч:мм:сс`` для долгих партий)."""

    total = max(0, int(seconds))
    if total >= 3600:
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours}:{minutes:02d}:{secs:02d}"
    minutes, secs = divmod(total, 60)
    return f"{minutes:02d}:{secs:02d}"


# ---------------------------------------------------------------------- примитивы
def draw_shadow(
    target: pg.Surface,
    rect: pg.Rect,
    *,
    radius: int = 18,
    offset: int = 6,
    alpha_value: int = 85,
    spread: int = 0,
) -> None:
    """Мягкая (двухслойная) тень под карточкой или доской."""

    if alpha_value <= 0:
        return
    total_w = rect.width + spread * 2
    total_h = rect.height + spread * 2 + offset
    layer = pg.Surface((max(1, total_w), max(1, total_h)), pg.SRCALPHA)
    far = pg.Rect(spread - 2, spread + offset - 2, rect.width + 4, rect.height + 4)
    near = pg.Rect(spread, spread + offset, rect.width, rect.height)
    pg.draw.rect(layer, (0, 0, 0, max(0, alpha_value // 3)), far, border_radius=radius + 4)
    pg.draw.rect(layer, (0, 0, 0, max(0, alpha_value // 2)), near, border_radius=radius)
    target.blit(layer, (rect.x - spread, rect.y - spread))


def rounded(
    target: pg.Surface,
    rect: pg.Rect,
    fill: ColorRGB | ColorRGBA | None,
    *,
    radius: int = 14,
    border: int = 0,
    border_color: ColorRGB | ColorRGBA | None = None,
) -> None:
    """Прямоугольник со скруглёнными углами."""

    if fill is not None:
        if len(fill) == 4:
            layer = pg.Surface((max(1, rect.width), max(1, rect.height)), pg.SRCALPHA)
            pg.draw.rect(layer, fill, layer.get_rect(), border_radius=max(0, radius))
            target.blit(layer, rect.topleft)
        else:
            pg.draw.rect(target, fill, rect, border_radius=max(0, radius))
    if border > 0 and border_color is not None:
        pg.draw.rect(
            target, border_color, rect, width=border, border_radius=max(0, radius)
        )


def hline(target: pg.Surface, color: ColorRGB, y: int, x1: int, x2: int) -> None:
    """Тонкая горизонтальная линия."""

    pg.draw.line(target, color, (x1, y), (x2, y), 1)


def paint_background(
    target: pg.Surface, palette: Palette, app: object | None = None
) -> None:
    """Нарисовать фон выбранного оформления (по умолчанию — Classic)."""

    layout_key = "classic"
    if app is not None:
        try:
            layout_key = app.settings.ui_layout
        except Exception:  # noqa: BLE001
            layout_key = "classic"
    try:
        from .layouts import render_background

        render_background(target, palette, layout_key)
    except Exception:  # noqa: BLE001 - оформление не должно ронять отрисовку
        width, height = target.get_size()
        target.fill(palette.bg)
        layer = pg.Surface((width, height), pg.SRCALPHA)
        pg.draw.circle(
            layer, alpha(palette.accent, 16),
            (int(width * 0.84), int(height * 0.42)), int(min(width, height) * 0.46),
        )
        pg.draw.circle(
            layer, alpha(palette.teal, 10),
            (int(width * 0.07), int(height * 0.94)), int(min(width, height) * 0.34),
        )
        target.blit(layer, (0, 0))


def draw_brand(
    target: pg.Surface,
    book: FontBook,
    palette: Palette,
    x: int,
    y: int,
    *,
    size: int = 22,
    muted: bool = False,
) -> int:
    """Нарисовать логотип-надпись «Шашки» и вернуть его ширину."""

    mark = int(size * 1.35)
    cy = y + mark // 2
    # Декоративная эмблема: два «шашечных» круга и корона.
    pg.draw.circle(target, palette.accent_soft, (x + mark * 0.42, cy + 1), int(mark * 0.34))
    pg.draw.circle(target, palette.accent, (x + mark * 0.42, cy), int(mark * 0.34))
    pg.draw.circle(target, palette.accent_hover, (x + mark * 0.34, cy - int(mark * 0.09)), int(mark * 0.22))
    pg.draw.circle(target, palette.surface, (x + mark * 0.42, cy), int(mark * 0.12), max(1, mark // 20))
    pg.draw.circle(target, palette.text, (x + mark * 0.76, cy + int(mark * 0.14)), int(mark * 0.24))
    pg.draw.circle(target, palette.text_muted, (x + mark * 0.76, cy + int(mark * 0.14)), int(mark * 0.24), max(1, mark // 24))
    pg.draw.circle(target, palette.surface, (x + mark * 0.76, cy + int(mark * 0.14)), int(mark * 0.08))
    text_color = palette.text_muted if muted else palette.text
    rect = book.text(
        target,
        "ШАШКИ",
        (x + mark + int(size * 0.28), cy),
        family="display",
        size=size,
        color=text_color,
        bold=True,
        anchor="midleft",
    )
    # Небольшая золотая точка после названия.
    pg.draw.circle(
        target, palette.accent, (rect.right + int(size * 0.22), cy + int(size * 0.25)), max(2, int(size * 0.09))
    )
    return rect.right + int(size * 0.42) - x


# ---------------------------------------------------------------------- иконки
def draw_icon(
    target: pg.Surface,
    name: str,
    center: tuple[float, float],
    size: float,
    color: ColorRGB,
    *,
    width: int | None = None,
) -> None:
    """Векторные иконки без внешних ассетов."""

    cx, cy = center
    s = float(size)
    w = width or max(2, int(round(s / 9)))

    def pt(x: float, y: float) -> tuple[int, int]:
        return int(round(cx + x * s)), int(round(cy + y * s))

    def line(points: Iterable[tuple[float, float]], closed: bool = False) -> None:
        pg.draw.lines(target, color, closed, [pt(px, py) for px, py in points], w)

    if name == "chevron_left":
        line([(0.18, -0.32), (-0.16, 0.0), (0.18, 0.32)])
    elif name == "chevron_right":
        line([(-0.18, -0.32), (0.16, 0.0), (-0.18, 0.32)])
    elif name == "close":
        line([(-0.28, -0.28), (0.28, 0.28)])
        line([(0.28, -0.28), (-0.28, 0.28)])
    elif name == "plus":
        line([(-0.3, 0), (0.3, 0)])
        line([(0, -0.3), (0, 0.3)])
    elif name == "check":
        line([(-0.32, 0.02), (-0.08, 0.25), (0.34, -0.25)])
    elif name == "undo":
        line([(0.32, 0.22), (0.3, 0.0), (0.16, -0.2), (-0.06, -0.29), (-0.28, -0.2), (-0.38, 0.06)])
        line([(-0.38, 0.06), (-0.45, -0.14)])
        line([(-0.38, 0.06), (-0.18, -0.04)])
    elif name in ("refresh", "flip"):
        r = s * 0.31
        rect = pg.Rect(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
        pg.draw.arc(target, color, rect, 0.55, 5.45, w)
        # Наконечник стрелки у правого верхнего края дуги.
        tip = (cx + r * 0.97, cy - r * 0.2)
        pg.draw.polygon(
            target, color,
            [
                (int(tip[0] + s * 0.06), int(tip[1] - s * 0.18)),
                (int(tip[0] + s * 0.13), int(tip[1] + s * 0.10)),
                (int(tip[0] - s * 0.15), int(tip[1] + s * 0.02)),
            ],
        )
        if name == "flip":
            pg.draw.circle(target, color, pt(0, 0), max(2, int(s * 0.055)))
    elif name == "flag":
        line([(-0.25, -0.38), (-0.25, 0.38)])
        pg.draw.polygon(target, color, [pt(-0.25, -0.34), pt(0.34, -0.15), pt(-0.25, 0.05)])
    elif name == "save":
        pg.draw.rect(target, color, pg.Rect(*pt(-0.34, -0.34), int(s * 0.68), int(s * 0.68)), w, border_radius=int(s * 0.08))
        line([(-0.2, -0.34), (-0.2, -0.12), (0.16, -0.12), (0.16, -0.34)])
        pg.draw.rect(target, color, pg.Rect(*pt(-0.22, 0.08), int(s * 0.44), int(s * 0.26)), w, border_radius=int(s * 0.04))
    elif name == "folder":
        pg.draw.polygon(
            target, color,
            [pt(-0.36, -0.25), pt(-0.1, -0.25), pt(-0.02, -0.14), pt(0.36, -0.14), pt(0.36, 0.27), pt(-0.36, 0.27)],
            w,
        )
    elif name == "board":
        cell = s * 0.29
        gap = s * 0.06
        for row in range(2):
            for col in range(2):
                rect = pg.Rect(
                    int(cx - cell - gap / 2 + col * (cell + gap)),
                    int(cy - cell - gap / 2 + row * (cell + gap)),
                    int(cell), int(cell),
                )
                pg.draw.rect(target, color, rect, w, border_radius=int(s * 0.05))
                if (row + col) % 2 == 0:
                    pg.draw.rect(target, color, rect.inflate(-int(w * 2.5), -int(w * 2.5)), border_radius=int(s * 0.03))
    elif name == "play":
        pg.draw.polygon(target, color, [pt(-0.22, -0.32), pt(0.3, 0), pt(-0.22, 0.32)])
    elif name == "crown":
        crown = [(-0.42, 0.26), (-0.5, -0.26), (-0.2, -0.02), (0, -0.45), (0.2, -0.02), (0.5, -0.26), (0.42, 0.26)]
        pg.draw.polygon(target, color, [pt(x, y) for x, y in crown])
        pg.draw.rect(target, color, pg.Rect(*pt(-0.43, 0.28), int(s * 0.86), int(s * 0.15)), border_radius=max(2, int(s * 0.05)))
    elif name == "users":
        pg.draw.circle(target, color, pt(-0.12, -0.2), int(s * 0.16), w)
        pg.draw.arc(target, color, pg.Rect(*pt(-0.4, -0.02), int(s * 0.56), int(s * 0.5)), 0.12, 2.95, w)
        pg.draw.circle(target, color, pt(0.22, -0.08), int(s * 0.13), w)
        pg.draw.arc(target, color, pg.Rect(*pt(0.05, 0.09), int(s * 0.44), int(s * 0.38)), 0.05, 2.8, w)
    elif name == "robot":
        pg.draw.rect(target, color, pg.Rect(*pt(-0.32, -0.2), int(s * 0.64), int(s * 0.46)), w, border_radius=int(s * 0.12))
        line([(0, -0.2), (0, -0.36)])
        pg.draw.circle(target, color, pt(0, -0.39), max(2, int(s * 0.06)))
        pg.draw.circle(target, color, pt(-0.13, -0.02), max(2, int(s * 0.055)))
        pg.draw.circle(target, color, pt(0.13, -0.02), max(2, int(s * 0.055)))
        line([(-0.12, 0.12), (0.12, 0.12)])
    elif name == "gear":
        # Восьмизубый контур шестерёнки: читается лучше, чем лучи.
        teeth = 8
        gear_points: list[tuple[float, float]] = []
        for tooth in range(teeth):
            base_angle = tooth * 2.0 * math.pi / teeth
            for offset, radius in (
                (-0.19, 0.27),
                (-0.13, 0.38),
                (0.13, 0.38),
                (0.19, 0.27),
            ):
                angle = base_angle + offset
                gear_points.append((math.cos(angle) * radius, math.sin(angle) * radius))
        line(gear_points, closed=True)
        pg.draw.circle(target, color, pt(0, 0), int(s * 0.15), w)
        pg.draw.circle(target, color, pt(0, 0), max(2, int(s * 0.045)))
    elif name == "book":
        line([(-0.36, -0.27), (-0.04, -0.2), (-0.04, 0.3), (-0.36, 0.23)], closed=True)
        line([(0.36, -0.27), (0.04, -0.2), (0.04, 0.3), (0.36, 0.23)], closed=True)
        line([(0, -0.2), (0, 0.3)])
    elif name == "network":
        line([(-0.28, 0.0), (0.28, 0.0)])
        line([(-0.28, 0.0), (0.0, -0.28)])
        line([(0.28, 0.0), (0.0, -0.28)])
        for nx, ny in ((-0.28, 0.0), (0.28, 0.0), (0.0, -0.28)):
            pg.draw.circle(target, color, pt(nx, ny), int(s * 0.115), w)
        pg.draw.circle(target, color, pt(0, 0.28), int(s * 0.10))
        line([(0, 0.0), (0, 0.18)])
    elif name == "chat":
        pg.draw.rect(
            target, color, pg.Rect(*pt(-0.36, -0.3), int(s * 0.72), int(s * 0.48)), w,
            border_radius=int(s * 0.12),
        )
        line([(-0.14, 0.18), (-0.24, 0.36), (0.02, 0.18)])
        for dx in (-0.16, 0.0, 0.16):
            pg.draw.circle(target, color, pt(dx, -0.06), max(2, int(s * 0.045)))
    elif name == "send":
        pg.draw.polygon(
            target, color,
            [pt(-0.36, -0.02), pt(0.38, -0.34), pt(0.08, 0.36), pt(-0.04, 0.08)],
            w,
        )
        line([(-0.04, 0.08), (0.38, -0.34)])
    elif name == "pause":
        for dx in (-0.2, 0.2):
            pg.draw.rect(
                target, color,
                pg.Rect(pt(dx - 0.09, -0.34)[0], pt(dx - 0.09, -0.34)[1], int(s * 0.18), int(s * 0.68)),
                w, border_radius=max(1, int(s * 0.05)),
            )
    elif name == "sun":
        pg.draw.circle(target, color, pt(0, 0), int(s * 0.15))
        for i in range(8):
            a = i * math.pi / 4
            line([(math.cos(a) * 0.25, math.sin(a) * 0.25), (math.cos(a) * 0.38, math.sin(a) * 0.38)])
    elif name == "moon":
        pg.draw.arc(target, color, pg.Rect(*pt(-0.32, -0.32), int(s * 0.64), int(s * 0.64)), 0.65, 5.55, max(w, int(s * 0.11)))
    elif name in ("sound_on", "sound_off"):
        pg.draw.polygon(target, color, [pt(-0.36, -0.1), pt(-0.18, -0.1), pt(0.0, -0.28), pt(0.0, 0.28), pt(-0.18, 0.1), pt(-0.36, 0.1)])
        if name == "sound_on":
            pg.draw.arc(target, color, pg.Rect(*pt(0.03, -0.16), int(s * 0.26), int(s * 0.32)), -0.9, 0.9, w)
            pg.draw.arc(target, color, pg.Rect(*pt(-0.02, -0.28), int(s * 0.44), int(s * 0.56)), -0.9, 0.9, w)
        else:
            line([(0.14, -0.12), (0.36, 0.12)])
            line([(0.36, -0.12), (0.14, 0.12)])
    elif name == "trash":
        line([(-0.3, -0.24), (0.3, -0.24)])
        line([(-0.1, -0.33), (0.1, -0.33)])
        pg.draw.rect(target, color, pg.Rect(*pt(-0.24, -0.17), int(s * 0.48), int(s * 0.54)), w, border_radius=int(s * 0.06))
        line([(-0.08, -0.04), (-0.08, 0.25)])
        line([(0.08, -0.04), (0.08, 0.25)])
    elif name == "edit":
        line([(-0.34, 0.34), (-0.26, 0.08), (0.22, -0.36), (0.38, -0.2), (-0.08, 0.26)], closed=True)
        line([(0.12, -0.26), (0.28, -0.1)])
    elif name == "home":
        line([(-0.36, -0.02), (0, -0.36), (0.36, -0.02)])
        pg.draw.rect(target, color, pg.Rect(*pt(-0.26, -0.02), int(s * 0.52), int(s * 0.36)), w)
        pg.draw.rect(target, color, pg.Rect(*pt(-0.07, 0.12), int(s * 0.14), int(s * 0.22)))
    elif name == "exit":
        line([(0.08, -0.34), (-0.32, -0.34), (-0.32, 0.34), (0.08, 0.34)])
        line([(-0.06, 0), (0.36, 0)])
        line([(0.36, 0), (0.2, -0.14)])
        line([(0.36, 0), (0.2, 0.14)])
    elif name == "info":
        pg.draw.circle(target, color, pt(0, 0), int(s * 0.36), w)
        pg.draw.circle(target, color, pt(0, -0.18), max(2, int(s * 0.05)))
        line([(0, -0.05), (0, 0.2)])
    else:  # запасной вариант — нейтральная точка
        pg.draw.circle(target, color, pt(0, 0), max(2, int(s * 0.12)))


# ---------------------------------------------------------------------- кнопки
def button_colors(
    palette: Palette, style: str, *, enabled: bool = True, hovered: bool = False
) -> tuple[ColorRGB | None, ColorRGB | None, ColorRGB, ColorRGB | None]:
    """Вернуть ``(fill, border, text, icon)`` для стиля кнопки."""

    if not enabled:
        return palette.surface_alt, palette.border_soft, palette.text_faint, palette.text_faint
    if style == "primary":
        fill = palette.accent_hover if hovered else palette.accent
        return fill, fill, palette.accent_text, palette.accent_text
    if style == "secondary":
        fill = palette.surface_high if hovered else palette.surface_alt
        return fill, palette.border, palette.text, palette.text
    if style == "ghost":
        fill = palette.surface_alt if hovered else None
        return fill, None, palette.text if hovered else palette.text_muted, palette.text if hovered else palette.text_muted
    if style == "soft":
        fill = mix(palette.accent_soft, palette.accent, 0.14 if hovered else 0.0)
        return fill, mix(palette.accent_soft, palette.accent, 0.28), palette.accent, palette.accent
    if style == "teal":
        fill = mix(palette.teal_soft, palette.teal, 0.13 if hovered else 0.0)
        return fill, mix(palette.teal_soft, palette.teal, 0.32), palette.teal, palette.teal
    if style == "danger":
        fill = mix(palette.danger_soft, palette.danger, 0.12 if hovered else 0.0)
        return fill, mix(palette.danger_soft, palette.danger, 0.36), palette.danger, palette.danger
    if style == "dark":
        fill = palette.surface_high if hovered else palette.surface_alt
        return fill, fill, palette.text, palette.text
    # Неизвестный стиль ведём себя как secondary.
    fill = palette.surface_high if hovered else palette.surface_alt
    return fill, palette.border, palette.text, palette.text


def draw_button(
    target: pg.Surface,
    book: FontBook,
    palette: Palette,
    rect: pg.Rect,
    label: str,
    *,
    icon: str | None = None,
    style: str = "primary",
    enabled: bool = True,
    hovered: bool = False,
    font_size: int | None = None,
    icon_size: int | None = None,
    bold: bool | None = None,
    radius: int | None = None,
) -> None:
    """Нарисовать кнопку с иконкой и подписью."""

    rect = pg.Rect(rect)
    fill, border, fg, icon_fg = button_colors(palette, style, enabled=enabled, hovered=hovered)
    corner = min(rect.height // 2 + 2, radius if radius is not None else max(8, rect.height // 3))
    rounded(target, rect, fill, radius=corner, border=1 if border else 0, border_color=border)
    if enabled and style == "primary":
        top = pg.Rect(rect.x + 7, rect.y + 2, max(1, rect.width - 14), 1)
        pg.draw.rect(target, mix(fill, (255, 255, 255), 0.22), top, border_radius=1)
    if font_size is None:
        font_size = max(11, min(17, int(rect.height * 0.36)))
    use_bold = (style in ("primary", "soft", "teal")) if bold is None else bold
    if icon_size is None:
        icon_size = max(14, min(24, int(rect.height * 0.46)))
    has_label = bool(label)
    text_w = 0
    if has_label:
        text_w = book.measure(label, family="body", size=font_size, bold=use_bold)[0]
    gap = 8 if (icon and has_label) else 0
    total_w = icon_size * (1 if icon else 0) + gap + text_w
    max_available = rect.width - 16
    if total_w > max_available and has_label:
        # Слишком длинная подпись: уменьшаем кегль в разумных пределах.
        for candidate in range(font_size - 1, 9, -1):
            font_size = candidate
            text_w = book.measure(label, family="body", size=font_size, bold=use_bold)[0]
            total_w = icon_size * (1 if icon else 0) + gap + text_w
            if total_w <= max_available:
                break
    start_x = rect.centerx - total_w // 2
    cursor_x = start_x
    if icon:
        draw_icon(target, icon, (cursor_x + icon_size / 2, rect.centery), icon_size, icon_fg or fg)
        cursor_x += icon_size + gap
    if has_label:
        book.text(
            target, label, (cursor_x, rect.centery),
            family="body", size=font_size, color=fg, bold=use_bold, anchor="midleft",
            max_width=max(1, rect.right - 8 - cursor_x),
        )


def draw_pill(
    target: pg.Surface,
    book: FontBook,
    palette: Palette,
    x: int,
    y: int,
    text: str,
    *,
    bg: ColorRGB | ColorRGBA,
    fg: ColorRGB,
    size: int = 11,
    pad_x: int = 10,
    pad_y: int = 5,
    icon: str | None = None,
    bold: bool = True,
    border: ColorRGB | None = None,
) -> int:
    """Нарисовать компактную плашку; вернуть её ширину."""

    text_w = book.measure(text, family="body", size=size, bold=bold)[0]
    icon_w = (size + 5) if icon else 0
    width = text_w + icon_w + pad_x * 2
    height = size + pad_y * 2 + 2
    rect = pg.Rect(x, y, width, height)
    rounded(target, rect, bg, radius=height // 2, border=1 if border else 0, border_color=border)
    if icon:
        draw_icon(target, icon, (x + pad_x + size / 2, rect.centery), size, fg)
    book.text(
        target, text, (x + pad_x + icon_w, rect.centery),
        family="body", size=size, color=fg, bold=bold, anchor="midleft",
    )
    return width


def draw_spinner(
    target: pg.Surface,
    center: tuple[int, int],
    radius: int,
    angle: float,
    color: ColorRGB,
    track: ColorRGB,
) -> None:
    """Дуговой индикатор ожидания ИИ."""

    rect = pg.Rect(center[0] - radius, center[1] - radius, radius * 2, radius * 2)
    pg.draw.circle(target, track, center, radius, max(2, radius // 5))
    pg.draw.arc(target, color, rect, angle, angle + 1.9, max(3, radius // 4))
