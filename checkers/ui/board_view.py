"""Отрисовка доски, шашек, подсветок и анимации ходов."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

import pygame as pg

from ..engine import (
    Coord,
    Move,
    Piece,
    Position,
    promotion_row,
)
from .theme import Palette, alpha, mix
from .pieces import normalize_piece_style, render_styled_piece
from .widgets import FontBook, draw_shadow, rounded


@dataclass(frozen=True, slots=True)
class BoardGeometry:
    """Геометрия доски на экране и преобразование координат."""

    frame: pg.Rect
    board: pg.Rect
    square: int
    flipped: bool
    show_coords: bool

    @property
    def pad(self) -> int:
        """Ширина рамки вокруг игрового поля."""

        return self.board.x - self.frame.x

    def coord_to_view(self, coord: Coord) -> tuple[int, int]:
        """Координаты партии → координаты на экране (вид сверху/после поворота)."""

        row, col = coord
        if self.flipped:
            return 7 - row, 7 - col
        return row, col

    def view_to_coord(self, view_row: int, view_col: int) -> Coord:
        """Координаты на экране → координаты партии."""

        if self.flipped:
            return 7 - view_row, 7 - view_col
        return view_row, view_col

    def square_rect(self, coord: Coord) -> pg.Rect:
        """Прямоугольник поля партии на экране."""

        vr, vc = self.coord_to_view(coord)
        return pg.Rect(
            self.board.x + vc * self.square,
            self.board.y + vr * self.square,
            self.square,
            self.square,
        )

    def center(self, coord: Coord) -> tuple[int, int]:
        """Центр поля партии на экране."""

        rect = self.square_rect(coord)
        return rect.centerx, rect.centery

    def coord_at(self, pos: tuple[int, int]) -> Coord | None:
        """Поле партии под точкой экрана или ``None``."""

        if not self.board.collidepoint(pos):
            return None
        view_col = (pos[0] - self.board.x) // self.square
        view_row = (pos[1] - self.board.y) // self.square
        if not (0 <= view_row < 8 and 0 <= view_col < 8):
            return None
        return self.view_to_coord(view_row, view_col)


def make_geometry(
    area: pg.Rect, *, flipped: bool = False, show_coords: bool = True
) -> BoardGeometry:
    """Вписать квадратную доску с рамкой в прямоугольник ``area``."""

    side = max(160, min(area.width, area.height))
    pad = max(16, int(round(side * 0.045))) if show_coords else max(7, int(round(side * 0.024)))
    square = max(8, (side - pad * 2) // 8)
    board_side = square * 8
    frame_side = board_side + pad * 2
    frame = pg.Rect(0, 0, frame_side, frame_side)
    frame.center = area.center
    board = pg.Rect(frame.x + pad, frame.y + pad, board_side, board_side)
    return BoardGeometry(frame, board, square, flipped, show_coords)


@dataclass(slots=True)
class MoveAnimation:
    """Анимация одного полного хода (включая серию прыжков)."""

    before: Position
    move: Move
    started: float
    segment_time: float

    @property
    def total_duration(self) -> float:
        """Полная длительность анимации."""

        return self.segment_time * len(self.move.path)

    def progress(self, now: float) -> float:
        """Прогресс в сегментах: от ``0`` до ``len(path)``."""

        if self.segment_time <= 0:
            return float(len(self.move.path))
        return max(0.0, min(float(len(self.move.path)), (now - self.started) / self.segment_time))

    def finished(self, now: float) -> bool:
        """Завершена ли анимация."""

        return self.progress(now) >= len(self.move.path) - 1e-9


_CROWN = (
    (-0.43, 0.26),
    (-0.50, -0.24),
    (-0.19, -0.02),
    (0.0, -0.45),
    (0.19, -0.02),
    (0.50, -0.24),
    (0.43, 0.26),
)


class BoardRenderer:
    """Рисует доску и кэширует спрайты шашек."""

    def __init__(self) -> None:
        self._pieces: dict[tuple, tuple[pg.Surface, float, float]] = {}

    # ------------------------------------------------------------------ шашки
    def _piece_surface(
        self, piece: Piece, radius: int, palette: Palette, style: str = "classic"
    ) -> tuple[pg.Surface, float, float]:
        style = normalize_piece_style(style)
        key = (palette.name, piece.color, piece.king, radius, style)
        cached = self._pieces.get(key)
        if cached is not None:
            return cached
        if len(self._pieces) > 260:
            self._pieces.clear()

        if style != "classic":
            try:
                result = render_styled_piece(style, piece.color, piece.king, radius, palette)
            except Exception:  # noqa: BLE001 - неизвестный стиль откатывается к классике
                style = "classic"
                key = (palette.name, piece.color, piece.king, radius, style)
            else:
                self._pieces[key] = result
                return result

        radius = max(6, int(radius))
        ss = 3
        final_side = max(20, int(round(radius * 2.54)))
        r = radius * ss
        side = final_side * ss
        cx = side / 2.0
        cy = side / 2.0 - r * 0.035
        surf = pg.Surface((side, side), pg.SRCALPHA)

        if piece.color == "white":
            rim, base = palette.piece_white_rim, palette.piece_white_base
            light, shade = palette.piece_white_light, palette.piece_white_shade
            inner, crown = palette.piece_white_inner, palette.crown_white
        else:
            rim, base = palette.piece_black_rim, palette.piece_black_base
            light, shade = palette.piece_black_light, palette.piece_black_shade
            inner, crown = palette.piece_black_inner, palette.crown_black

        # Тень под шашкой (отдельный слой, чтобы она была полупрозрачной).
        shadow = pg.Surface((side, side), pg.SRCALPHA)
        pg.draw.circle(
            shadow,
            (0, 0, 0, 86 if piece.color == "white" else 118),
            (int(cx), int(cy + r * 0.10)),
            int(r * 1.065),
        )
        pg.draw.ellipse(
            shadow,
            (0, 0, 0, 56),
            pg.Rect(int(cx - r * 0.96), int(cy + r * 0.46), int(r * 1.92), int(r * 0.56)),
        )
        surf.blit(shadow, (0, 0))

        # Внешний ободок и тело.
        pg.draw.circle(surf, rim, (int(cx), int(cy)), int(r * 0.97))
        pg.draw.circle(surf, mix(rim, light, 0.36), (int(cx), int(cy - r * 0.015)), int(r * 0.932))
        pg.draw.circle(surf, base, (int(cx), int(cy)), int(r * 0.89))

        # Куполообразный градиент: от базы к блику, со смещением к свету.
        steps = 15
        for i in range(steps):
            t = i / (steps - 1)
            rr = r * (0.875 - 0.645 * t)
            col = mix(base, light, 0.10 + 0.82 * t)
            ccx = cx - r * 0.075 * t
            ccy = cy - r * 0.105 * t
            pg.draw.circle(surf, col, (int(ccx), int(ccy)), int(rr))

        # Тонкое внутреннее кольцо и углубление в центре.
        pg.draw.circle(surf, inner, (int(cx), int(cy)), int(r * 0.64), max(2, int(r * 0.054)))
        pg.draw.circle(
            surf,
            mix(shade, base, 0.35),
            (int(cx), int(cy)),
            int(r * 0.49),
            max(1, int(r * 0.025)),
        )
        if not piece.king:
            pg.draw.circle(surf, mix(inner, base, 0.25), (int(cx), int(cy)), int(r * 0.17))
            pg.draw.circle(surf, mix(light, base, 0.22), (int(cx - r * 0.04), int(cy - r * 0.05)), int(r * 0.085))
        else:
            crown_scale = r * 0.86
            points = [
                (int(cx + px * crown_scale), int(cy + 0.015 * r + py * crown_scale))
                for px, py in _CROWN
            ]
            # Тёмная подложка под короной для контраста на светлой шашке.
            if piece.color == "white":
                shadow_pts = [(px + int(r * 0.035), py + int(r * 0.04)) for px, py in points]
                pg.draw.polygon(surf, mix(shade, rim, 0.35), shadow_pts)
            pg.draw.polygon(surf, crown, points)
            base_rect = pg.Rect(
                int(cx - crown_scale * 0.44),
                int(cy + crown_scale * 0.285),
                int(crown_scale * 0.88),
                max(2, int(crown_scale * 0.17)),
            )
            pg.draw.rect(surf, crown, base_rect, border_radius=max(2, int(crown_scale * 0.05)))
            gem_color = mix(crown, (255, 255, 255), 0.48)
            for px, py in ((-0.49, -0.235), (0.0, -0.43), (0.49, -0.235)):
                pg.draw.circle(
                    surf,
                    gem_color,
                    (int(cx + px * crown_scale), int(cy + 0.015 * r + py * crown_scale)),
                    max(2, int(crown_scale * 0.052)),
                )

        # Блик сверху-слева.
        highlight = pg.Surface((side, side), pg.SRCALPHA)
        pg.draw.ellipse(
            highlight,
            (255, 255, 255, 48 if piece.color == "white" else 38),
            pg.Rect(int(cx - r * 0.55), int(cy - r * 0.69), int(r * 0.72), int(r * 0.30)),
        )
        surf.blit(highlight, (0, 0))

        final = pg.transform.smoothscale(surf, (final_side, final_side))
        anchor_x = final_side / 2.0
        anchor_y = final_side / 2.0 - radius * 0.035
        self._pieces[key] = (final, anchor_x, anchor_y)
        return final, anchor_x, anchor_y

    def piece_surface(
        self, piece: Piece, radius: int, palette: Palette, style: str = "classic"
    ) -> tuple[pg.Surface, float, float]:
        """Публичный доступ к спрайту шашки (для превью в настройках)."""

        return self._piece_surface(piece, radius, palette, style)

    def _blit_piece(
        self,
        target: pg.Surface,
        piece: Piece,
        center: tuple[float, float],
        radius: int,
        palette: Palette,
        *,
        layer_alpha: int | None = None,
        style: str = "classic",
    ) -> None:
        surf, ax, ay = self._piece_surface(piece, radius, palette, style)
        if layer_alpha is not None:
            surf = surf.copy()
            surf.set_alpha(layer_alpha)
        target.blit(surf, (int(round(center[0] - ax)), int(round(center[1] - ay))))

    # ------------------------------------------------------------------ основная отрисовка
    def draw(
        self,
        surface: pg.Surface,
        fonts: FontBook,
        palette: Palette,
        geom: BoardGeometry,
        position: Position,
        *,
        animation: MoveAnimation | None = None,
        now: float = 0.0,
        selected: Coord | None = None,
        destinations: Sequence[tuple[Coord, bool]] = (),
        capture_origins: Iterable[Coord] = (),
        last_move: Move | None = None,
        show_hints: bool = True,
        cursor: Coord | None = None,
        hover: Coord | None = None,
        promo_flash: tuple[Coord, float] | None = None,
        preview: tuple[Coord, Piece | None] | None = None,
        hint_path: tuple[Coord, ...] | None = None,
        hint_paths: Sequence[tuple[Coord, ...]] | None = None,
        piece_style: str = "classic",
    ) -> None:
        """Нарисовать доску, шашки, подсветки и активную анимацию."""

        if animation is not None and animation.finished(now):
            animation = None
        base_board = animation.before.board if animation is not None else position.board
        base_radius = max(7, int(round(geom.square * 0.39)))

        # Тень и деревянная рамка.
        draw_shadow(
            surface, geom.frame, radius=max(14, int(geom.square * 0.27)),
            offset=max(5, int(geom.square * 0.10)), alpha_value=palette.shadow_alpha + 20,
        )
        rounded(
            surface, geom.frame, palette.board_frame,
            radius=max(14, int(geom.square * 0.27)), border=1,
            border_color=palette.board_frame_border,
        )
        # Тонкая внутренняя линия рамки для глубины.
        inner_frame = geom.frame.inflate(-6, -6)
        rounded(
            surface, inner_frame, None, radius=max(12, int(geom.square * 0.24)),
            border=1, border_color=mix(palette.board_frame, palette.board_frame_border, 0.42),
        )
        # Тёмный кант вокруг игрового поля.
        rounded(
            surface, geom.board.inflate(6, 6), palette.board_line,
            radius=max(3, int(geom.square * 0.055)),
        )

        # Клетки.
        for vr in range(8):
            for vc in range(8):
                rect = pg.Rect(
                    geom.board.x + vc * geom.square,
                    geom.board.y + vr * geom.square,
                    geom.square,
                    geom.square,
                )
                fill = palette.board_dark if (vr + vc) % 2 == 1 else palette.board_light
                pg.draw.rect(surface, fill, rect)
                # Очень мягкий блик сверху у светлых клеток.
                if (vr + vc) % 2 == 0:
                    pg.draw.line(
                        surface, mix(fill, (255, 255, 255), 0.13),
                        (rect.x + 1, rect.y + 1), (rect.right - 2, rect.y + 1), 1,
                    )

        # ----- полупрозрачные подсветки (под шашками) -----
        overlay = pg.Surface(geom.board.size, pg.SRCALPHA)
        bx, by = geom.board.topleft
        sq = geom.square

        def local_rect(coord: Coord, inset: int = 0) -> pg.Rect:
            r = geom.square_rect(coord)
            r.x -= bx
            r.y -= by
            return r.inflate(-inset * 2, -inset * 2)

        def local_center(coord: Coord) -> tuple[int, int]:
            cx, cy = geom.center(coord)
            return cx - bx, cy - by

        if last_move is not None:
            for coord, shade in ((last_move.start, 42), (last_move.end, 66)):
                rect = local_rect(coord, 1)
                rounded(
                    overlay, rect, alpha(palette.last_move, shade),
                    radius=max(3, int(sq * 0.10)),
                )
                rounded(
                    overlay, rect, None, radius=max(3, int(sq * 0.10)),
                    border=max(1, int(sq * 0.028)),
                    border_color=alpha(palette.last_move, 95),
                )

        if show_hints:
            for coord in capture_origins:
                c = local_center(coord)
                pg.draw.circle(
                    overlay, alpha(palette.capture, 38), c,
                    int(base_radius * 1.22), max(2, int(sq * 0.045)),
                )
                pg.draw.circle(
                    overlay, alpha(palette.capture, 235), c,
                    int(base_radius * 1.10), max(2, int(sq * 0.05)),
                )

        if selected is not None:
            rect = local_rect(selected, 2)
            rounded(
                overlay, rect, alpha(palette.selection, 75),
                radius=max(4, int(sq * 0.12)),
            )
            rounded(
                overlay, rect, None, radius=max(4, int(sq * 0.12)),
                border=max(2, int(sq * 0.048)), border_color=alpha(palette.selection, 250),
            )

        if show_hints and destinations:
            dedup: dict[Coord, bool] = {}
            for coord, is_capture in destinations:
                dedup[coord] = dedup.get(coord, False) or is_capture
            for coord, is_capture in dedup.items():
                c = local_center(coord)
                if is_capture:
                    outer = int(sq * 0.34)
                    pg.draw.circle(overlay, alpha((0, 0, 0), 74), c, outer + max(2, int(sq * 0.035)))
                    pg.draw.circle(
                        overlay, alpha(palette.capture, 248), c,
                        outer, max(3, int(sq * 0.078)),
                    )
                    pg.draw.circle(
                        overlay, alpha(palette.capture, 190), c,
                        max(2, int(sq * 0.065)),
                    )
                else:
                    outer = int(sq * 0.165)
                    pg.draw.circle(overlay, alpha((0, 0, 0), 90), c, outer + max(2, int(sq * 0.035)))
                    pg.draw.circle(overlay, alpha(palette.legal, 250), c, outer)
                    pg.draw.circle(
                        overlay, alpha(mix(palette.legal, (255, 255, 255), 0.55), 210), c,
                        max(1, int(sq * 0.062)),
                    )

        if hover is not None and hover != selected:
            rect = local_rect(hover, 3)
            rounded(
                overlay, rect, None, radius=max(3, int(sq * 0.09)),
                border=max(1, int(sq * 0.028)), border_color=alpha(palette.text, 56),
            )

        if cursor is not None:
            rect = local_rect(cursor, 3)
            rounded(
                overlay, rect, alpha(palette.teal, 24),
                radius=max(4, int(sq * 0.11)),
            )
            rounded(
                overlay, rect, None, radius=max(4, int(sq * 0.11)),
                border=max(2, int(sq * 0.032)), border_color=alpha(palette.teal, 210),
            )
        surface.blit(overlay, (bx, by))

        # ----- шашки (и активная анимация) -----
        progress = 0.0
        moving_piece: Piece | None = None
        if animation is not None:
            move = animation.move
            progress = animation.progress(now)
            moving_piece = animation.before.board.at(move.start)
            cells = list(animation.before.board.cells)
            cells[move.start[0] * 8 + move.start[1]] = None
            completed = min(len(move.path), int(progress + 1e-9))
            for i in range(completed):
                ccoord = move.captures[i]
                cells[ccoord[0] * 8 + ccoord[1]] = None
            for idx, piece in enumerate(cells):
                if piece is None:
                    continue
                row, col = divmod(idx, 8)
                cx, cy = geom.center((row, col))
                self._blit_piece(surface, piece, (cx, cy), base_radius, palette, style=piece_style)
        else:
            for row, col, piece in base_board.pieces():
                cx, cy = geom.center((row, col))
                self._blit_piece(surface, piece, (cx, cy), base_radius, palette, style=piece_style)

        if animation is not None and moving_piece is not None:
            move = animation.move
            path_len = len(move.path)
            if progress < path_len - 1e-9:
                seg = min(path_len - 1, int(progress))
                frac = max(0.0, min(1.0, progress - seg))
                prev = move.start if seg == 0 else move.path[seg - 1]
                dest = move.path[seg]
                c1, c2 = geom.center(prev), geom.center(dest)
                eased = frac * frac * (3.0 - 2.0 * frac)
                x = c1[0] + (c2[0] - c1[0]) * eased
                y = c1[1] + (c2[1] - c1[1]) * eased
                lift = -math.sin(math.pi * frac) * sq * (0.11 if move.is_capture else 0.035)
                arc_dx = math.sin(math.pi * frac) * sq * 0.025 * (-1 if (c2[0] - c1[0]) * (c2[1] - c1[1]) < 0 else 1)
                x += arc_dx
                y += lift
                radius_scale = 1.0 + 0.065 * math.sin(math.pi * frac)
                moving_radius = max(7, int(round(base_radius * radius_scale)))

                # В какой момент шашка становится дамкой.
                is_king = moving_piece.king
                if not is_king and move.promoted:
                    promo_step = next(
                        (
                            i
                            for i, c in enumerate(move.path)
                            if c[0] == promotion_row(moving_piece.color)
                        ),
                        None,
                    )
                    if promo_step is not None and progress >= promo_step + 1 - 1e-9:
                        is_king = True
                draw_piece = Piece(moving_piece.color, is_king)
                # Небольшая золотая аура вокруг летящей шашки при взятии.
                if move.is_capture:
                    glow = pg.Surface((int(base_radius * 3.2), int(base_radius * 3.2)), pg.SRCALPHA)
                    pg.draw.circle(
                        glow, alpha(palette.capture, int(40 + 40 * math.sin(math.pi * frac))),
                        (glow.get_width() // 2, glow.get_height() // 2), int(base_radius * 1.22),
                    )
                    surface.blit(glow, (int(x - glow.get_width() / 2), int(y - glow.get_height() / 2)))
                self._blit_piece(surface, draw_piece, (x, y), moving_radius, palette, style=piece_style)

        # ----- вспышка превращения -----
        if promo_flash is not None:
            coord, elapsed = promo_flash
            life = 0.72
            if 0.0 <= elapsed <= life:
                t = elapsed / life
                cx, cy = geom.center(coord)
                size = int(base_radius * 5.6)
                layer = pg.Surface((size, size), pg.SRCALPHA)
                lc = (size // 2, size // 2)
                fade = int(235 * (1.0 - t))
                ring_r = int(base_radius * (1.0 + 1.35 * t))
                pg.draw.circle(layer, alpha(palette.selection, fade), lc, ring_r, max(2, int(base_radius * 0.16 * (1 - t) + 1)))
                if t < 0.72:
                    fade2 = int(140 * (1.0 - t / 0.72))
                    pg.draw.circle(layer, alpha(palette.accent, fade2), lc, int(ring_r * 1.28), max(2, int(base_radius * 0.08)))
                for i in range(8):
                    ang = i * math.pi / 4 + 0.35
                    dist = base_radius * (1.15 + 1.15 * t)
                    px = int(lc[0] + math.cos(ang) * dist)
                    py = int(lc[1] + math.sin(ang) * dist)
                    spark = max(1, int(base_radius * 0.11 * (1.0 - t * 0.65)))
                    pg.draw.circle(layer, alpha(palette.selection, int(230 * (1 - t))), (px, py), spark)
                surface.blit(layer, (cx - size // 2, cy - size // 2))

        # ----- подсказка/решение: стрелки по маршрутам (включая равноценные) -----
        chosen_paths: list[tuple[Coord, ...]] = []
        if hint_paths:
            chosen_paths = [tuple(path) for path in hint_paths if path]
        elif hint_path:
            chosen_paths = [tuple(hint_path)]
        if chosen_paths:
            layer = pg.Surface(geom.board.size, pg.SRCALPHA)
            pulse = 0.5 + 0.5 * math.sin(now * 5.0)
            for path_index, path in enumerate(chosen_paths):
                points = [
                    (geom.center(coord)[0] - bx, geom.center(coord)[1] - by)
                    for coord in path
                ]
                color = (
                    palette.hint_arrow if path_index == 0
                    else mix(palette.hint_arrow, palette.text, 0.35)
                )
                stronger = path_index == 0
                for first, second in zip(points, points[1:]):
                    dx, dy = second[0] - first[0], second[1] - first[1]
                    length = math.hypot(dx, dy) or 1.0
                    ux, uy = dx / length, dy / length
                    px, py = -uy, ux
                    head = sq * (0.17 if stronger else 0.13)
                    tip = second
                    left = (tip[0] - ux * head + px * head * 0.55, tip[1] - uy * head + py * head * 0.55)
                    right = (tip[0] - ux * head - px * head * 0.55, tip[1] - uy * head - py * head * 0.55)
                    pg.draw.line(
                        layer, alpha(color, 60 if stronger else 38), first, second,
                        max(5, int(sq * (0.14 if stronger else 0.09))),
                    )
                    pg.draw.line(
                        layer, alpha(color, 210 if stronger else 150), first, second,
                        max(2, int(sq * (0.055 if stronger else 0.038))),
                    )
                    pg.draw.polygon(layer, alpha(color, 235 if stronger else 190), [tip, left, right])
                glow_alpha = int(28 + 22 * pulse) if stronger else 18
                for index, point in enumerate(points):
                    if index == 0:
                        pg.draw.circle(layer, alpha(color, glow_alpha), point, int(base_radius * 1.25))
                        pg.draw.circle(
                            layer, alpha(color, 240 if stronger else 170), point,
                            int(base_radius * (1.13 if stronger else 1.06)),
                            max(2, int(sq * (0.06 if stronger else 0.04))),
                        )
                    elif index == len(points) - 1:
                        pg.draw.circle(layer, alpha(color, 248 if stronger else 190), point,
                                       int(sq * (0.34 if stronger else 0.28)),
                                       max(2, int(sq * (0.07 if stronger else 0.045))))
                        pg.draw.circle(layer, alpha(color, 220 if stronger else 170), point,
                                       max(2, int(sq * (0.07 if stronger else 0.055))))
                    else:
                        pg.draw.circle(layer, alpha(color, 215), point, max(2, int(sq * 0.08)))
            surface.blit(layer, (bx, by))

        # ----- призрак шашки в редакторе -----
        if preview is not None:
            coord, preview_piece = preview
            cx, cy = geom.center(coord)
            if preview_piece is not None:
                self._blit_piece(
                    surface, preview_piece, (cx, cy), base_radius, palette,
                    layer_alpha=155, style=piece_style,
                )
                pg.draw.circle(
                    surface, palette.selection, (cx, cy), int(base_radius * 1.09),
                    max(2, int(sq * 0.035)),
                )
            else:
                half = int(base_radius * 0.52)
                pg.draw.line(
                    surface, palette.danger,
                    (cx - half, cy - half), (cx + half, cy + half),
                    max(3, int(sq * 0.055)),
                )
                pg.draw.line(
                    surface, palette.danger,
                    (cx + half, cy - half), (cx - half, cy + half),
                    max(3, int(sq * 0.055)),
                )

        # ----- координаты -----
        if geom.show_coords:
            self._draw_coordinates(surface, fonts, palette, geom)

    def _draw_coordinates(
        self,
        surface: pg.Surface,
        fonts: FontBook,
        palette: Palette,
        geom: BoardGeometry,
    ) -> None:
        pad = geom.pad
        font_size = max(10, min(15, int(pad * 0.43)))
        files = "abcdefgh" if not geom.flipped else "hgfedcba"
        ranks = "87654321" if not geom.flipped else "12345678"
        letter_y = geom.board.bottom + (geom.frame.bottom - geom.board.bottom) // 2
        rank_x = geom.frame.x + (geom.board.x - geom.frame.x) // 2
        for col in range(8):
            fonts.text(
                surface, files[col],
                (geom.board.x + col * geom.square + geom.square // 2, letter_y),
                family="body", size=font_size, color=palette.board_coord, bold=True,
                anchor="center",
            )
        for row in range(8):
            fonts.text(
                surface, ranks[row],
                (rank_x, geom.board.y + row * geom.square + geom.square // 2),
                family="body", size=font_size, color=palette.board_coord, bold=True,
                anchor="center",
            )
