"""Тёмная и светлая палитры интерфейса."""

from __future__ import annotations

from dataclasses import dataclass, fields

ColorRGB = tuple[int, int, int]
ColorRGBA = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class Palette:
    """Набор цветов одной темы."""

    name: str
    bg: ColorRGB
    bg_soft: ColorRGB
    surface: ColorRGB
    surface_alt: ColorRGB
    surface_high: ColorRGB
    border: ColorRGB
    border_soft: ColorRGB
    text: ColorRGB
    text_muted: ColorRGB
    text_faint: ColorRGB
    accent: ColorRGB
    accent_hover: ColorRGB
    accent_pressed: ColorRGB
    accent_text: ColorRGB
    accent_soft: ColorRGB
    teal: ColorRGB
    teal_soft: ColorRGB
    danger: ColorRGB
    danger_soft: ColorRGB
    success: ColorRGB
    success_soft: ColorRGB
    warning: ColorRGB
    board_frame: ColorRGB
    board_frame_border: ColorRGB
    board_coord: ColorRGB
    board_light: ColorRGB
    board_dark: ColorRGB
    board_line: ColorRGB
    selection: ColorRGB
    legal: ColorRGB
    capture: ColorRGB
    last_move: ColorRGB
    piece_white_rim: ColorRGB
    piece_white_base: ColorRGB
    piece_white_light: ColorRGB
    piece_white_shade: ColorRGB
    piece_white_inner: ColorRGB
    piece_black_rim: ColorRGB
    piece_black_base: ColorRGB
    piece_black_light: ColorRGB
    piece_black_shade: ColorRGB
    piece_black_inner: ColorRGB
    crown_white: ColorRGB
    crown_black: ColorRGB
    modal_overlay: ColorRGBA
    shadow_alpha: int = 85
    hint_arrow: ColorRGB = (255, 210, 125)


DARK = Palette(
    name="dark",
    bg=(13, 16, 22),
    bg_soft=(18, 22, 30),
    surface=(23, 28, 38),
    surface_alt=(30, 36, 49),
    surface_high=(40, 48, 64),
    border=(53, 64, 84),
    border_soft=(38, 46, 61),
    text=(244, 240, 232),
    text_muted=(166, 175, 190),
    text_faint=(130, 141, 160),
    accent=(238, 190, 118),
    accent_hover=(250, 207, 141),
    accent_pressed=(216, 168, 96),
    accent_text=(29, 23, 15),
    accent_soft=(59, 47, 31),
    teal=(101, 203, 185),
    teal_soft=(28, 61, 60),
    danger=(238, 119, 108),
    danger_soft=(64, 34, 37),
    success=(102, 199, 145),
    success_soft=(29, 61, 46),
    warning=(246, 174, 93),
    board_frame=(38, 33, 31),
    board_frame_border=(82, 69, 58),
    board_coord=(212, 195, 170),
    board_light=(228, 210, 180),
    board_dark=(121, 88, 67),
    board_line=(50, 40, 34),
    selection=(255, 210, 125),
    legal=(108, 219, 198),
    capture=(255, 132, 111),
    last_move=(250, 178, 96),
    piece_white_rim=(118, 93, 68),
    piece_white_base=(242, 232, 214),
    piece_white_light=(255, 251, 242),
    piece_white_shade=(194, 175, 148),
    piece_white_inner=(212, 193, 164),
    piece_black_rim=(7, 9, 13),
    piece_black_base=(45, 51, 63),
    piece_black_light=(111, 122, 140),
    piece_black_shade=(23, 27, 35),
    piece_black_inner=(78, 88, 104),
    crown_white=(150, 96, 34),
    crown_black=(242, 196, 113),
    modal_overlay=(6, 8, 12, 188),
    shadow_alpha=95,
)

LIGHT = Palette(
    name="light",
    bg=(245, 240, 231),
    bg_soft=(237, 230, 218),
    surface=(255, 252, 246),
    surface_alt=(247, 241, 230),
    surface_high=(236, 227, 212),
    border=(212, 200, 180),
    border_soft=(228, 218, 202),
    text=(38, 35, 31),
    text_muted=(93, 85, 75),
    text_faint=(118, 107, 93),
    accent=(152, 84, 29),
    accent_hover=(166, 95, 36),
    accent_pressed=(132, 71, 23),
    accent_text=(255, 250, 241),
    accent_soft=(245, 226, 204),
    teal=(22, 113, 102),
    teal_soft=(216, 237, 232),
    danger=(174, 56, 48),
    danger_soft=(249, 223, 218),
    success=(35, 113, 76),
    success_soft=(218, 238, 226),
    warning=(170, 112, 32),
    board_frame=(102, 72, 50),
    board_frame_border=(72, 50, 33),
    board_coord=(247, 235, 214),
    board_light=(246, 233, 211),
    board_dark=(166, 112, 76),
    board_line=(85, 56, 36),
    selection=(255, 218, 141),
    legal=(40, 159, 143),
    capture=(224, 89, 72),
    last_move=(255, 183, 92),
    piece_white_rim=(112, 87, 61),
    piece_white_base=(248, 240, 225),
    piece_white_light=(255, 253, 247),
    piece_white_shade=(201, 184, 158),
    piece_white_inner=(217, 199, 172),
    piece_black_rim=(10, 12, 16),
    piece_black_base=(51, 56, 66),
    piece_black_light=(112, 122, 137),
    piece_black_shade=(26, 29, 36),
    piece_black_inner=(82, 91, 105),
    crown_white=(154, 96, 34),
    crown_black=(246, 196, 108),
    modal_overlay=(25, 20, 15, 158),
    shadow_alpha=62,
)

THEMES: dict[str, Palette] = {"dark": DARK, "light": LIGHT}


def get_palette(name: str) -> Palette:
    """Вернуть палитру по имени, с запасным тёмным вариантом."""

    try:
        from .themes import get_theme

        return get_theme(name).palette()
    except Exception:  # noqa: BLE001 - темы не должны ронять интерфейс
        return THEMES.get(name, DARK)


def mix(first: ColorRGB, second: ColorRGB, amount: float) -> ColorRGB:
    """Линейно смешать два цвета; ``amount=0`` — первый, ``1`` — второй."""

    t = max(0.0, min(1.0, amount))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(first, second))  # type: ignore[return-value]


def alpha(color: ColorRGB, value: int) -> ColorRGBA:
    """Добавить альфа-канал к RGB-цвету."""

    return color[0], color[1], color[2], max(0, min(255, int(value)))


def palette_field_names() -> list[str]:
    """Перечислить поля палитры (используется в тестах)."""

    return [field.name for field in fields(Palette)]
