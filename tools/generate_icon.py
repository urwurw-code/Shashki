"""Сгенерировать иконку приложения (PNG и многоразмерный ICO) через Pillow.

Запуск: ``python tools/generate_icon.py``. Результат используется PyInstaller
для иконки EXE и приложением для иконки окна.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "checkers" / "assets" / "images"
DESIGN = 1024
SUPERSAMPLE = 3
SCALE = DESIGN * SUPERSAMPLE


def _px(value: float) -> int:
    return int(round(value * SUPERSAMPLE))


def _mix(first: tuple[int, int, int], second: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(first, second))  # type: ignore[return-value]


def _rounded_mask(size: int, box: tuple[int, int, int, int], radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    return mask


def _draw_disc(
    canvas: Image.Image,
    center: tuple[float, float],
    radius: float,
    *,
    rim: tuple[int, int, int],
    base: tuple[int, int, int],
    highlight: tuple[int, int, int],
    inner: tuple[int, int, int],
    crown: tuple[int, int, int] | None = None,
    center_mark: tuple[int, int, int] | None = None,
) -> None:
    """Нарисовать объёмную шашку в дизайн-координатах 1024×1024."""

    cx, cy = center
    r = radius
    # Тень.
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.ellipse(
        (_px(cx - r * 1.04 + r * 0.03), _px(cy - r * 1.02 + r * 0.15),
         _px(cx + r * 1.04 + r * 0.03), _px(cy + r * 1.02 + r * 0.15)),
        fill=(0, 0, 0, 125),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(_px(r * 0.075)))
    canvas.alpha_composite(shadow)

    d = ImageDraw.Draw(canvas)
    # Внешний ободок и тело.
    d.ellipse((_px(cx - r), _px(cy - r), _px(cx + r), _px(cy + r)), fill=rim + (255,))
    d.ellipse((_px(cx - r * 0.955), _px(cy - r * 0.955), _px(cx + r * 0.955), _px(cy + r * 0.955)), fill=_mix(rim, highlight, 0.36) + (255,))
    d.ellipse((_px(cx - r * 0.905), _px(cy - r * 0.905), _px(cx + r * 0.905), _px(cy + r * 0.905)), fill=base + (255,))

    # Куполообразный градиент со смещением к источнику света.
    steps = 34
    for index in range(steps):
        t = index / (steps - 1)
        rr = r * (0.885 - 0.64 * t)
        color = _mix(base, highlight, 0.10 + 0.83 * t)
        ccx = cx - r * 0.075 * t
        ccy = cy - r * 0.105 * t
        d.ellipse((_px(ccx - rr), _px(ccy - rr), _px(ccx + rr), _px(ccy + rr)), fill=color + (255,))

    # Тонкое внутреннее кольцо и углубление.
    d.ellipse(
        (_px(cx - r * 0.64), _px(cy - r * 0.64), _px(cx + r * 0.64), _px(cy + r * 0.64)),
        outline=inner + (255,), width=_px(r * 0.055),
    )
    d.ellipse(
        (_px(cx - r * 0.49), _px(cy - r * 0.49), _px(cx + r * 0.49), _px(cy + r * 0.49)),
        outline=_mix(inner, base, 0.55) + (255,), width=_px(r * 0.024),
    )
    if crown is not None:
        cs = r * 0.80
        points = [
            (cx - 0.43 * cs, cy + 0.015 * r + 0.26 * cs),
            (cx - 0.50 * cs, cy + 0.015 * r - 0.24 * cs),
            (cx - 0.19 * cs, cy + 0.015 * r - 0.02 * cs),
            (cx, cy + 0.015 * r - 0.45 * cs),
            (cx + 0.19 * cs, cy + 0.015 * r - 0.02 * cs),
            (cx + 0.50 * cs, cy + 0.015 * r - 0.24 * cs),
            (cx + 0.43 * cs, cy + 0.015 * r + 0.26 * cs),
        ]
        shadow_points = [(x + r * 0.035, y + r * 0.04) for x, y in points]
        d.polygon([(_px(x), _px(y)) for x, y in shadow_points], fill=_mix(inner, rim, 0.35) + (255,))
        d.polygon([(_px(x), _px(y)) for x, y in points], fill=crown + (255,))
        bar = (
            _px(cx - 0.44 * cs), _px(cy + 0.015 * r + 0.285 * cs),
            _px(cx + 0.44 * cs), _px(cy + 0.015 * r + 0.455 * cs),
        )
        d.rounded_rectangle(bar, radius=_px(cs * 0.05), fill=crown + (255,))
        gem = _mix(crown, (255, 255, 255), 0.48)
        for gx, gy in ((-0.49, -0.235), (0.0, -0.43), (0.49, -0.235)):
            px, py = cx + gx * cs, cy + 0.015 * r + gy * cs
            d.ellipse((_px(px - cs * 0.055), _px(py - cs * 0.055), _px(px + cs * 0.055), _px(py + cs * 0.055)), fill=gem + (255,))
    elif center_mark is not None:
        d.ellipse(
            (_px(cx - r * 0.19), _px(cy - r * 0.19), _px(cx + r * 0.19), _px(cy + r * 0.19)),
            fill=center_mark + (255,),
        )
        d.ellipse(
            (_px(cx - r * 0.075), _px(cy - r * 0.075), _px(cx + r * 0.075), _px(cy + r * 0.075)),
            fill=base + (255,),
        )

    # Мягкий блик сверху-слева.
    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (_px(cx - r * 0.55), _px(cy - r * 0.70), _px(cx + r * 0.23), _px(cy - r * 0.39)),
        fill=(255, 255, 255, 64),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(_px(r * 0.035)))
    canvas.alpha_composite(glow)


def build_icon() -> Image.Image:
    """Нарисовать иконку в высоком разрешении и уменьшить до 256×256."""

    canvas = Image.new("RGBA", (SCALE, SCALE), (0, 0, 0, 0))
    # Фон: тёмный квадрат со скруглёнными углами и тёплым свечением.
    box = (_px(42), _px(42), _px(982), _px(982))
    mask = _rounded_mask(SCALE, box, _px(225))
    background = Image.new("RGBA", (SCALE, SCALE), (18, 24, 36, 255))
    glow = Image.new("RGBA", (SCALE, SCALE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((_px(380), _px(80), _px(1220), _px(920)), fill=(238, 190, 118, 48))
    gd.ellipse((_px(-180), _px(520), _px(520), _px(1220)), fill=(101, 203, 185, 34))
    glow = glow.filter(ImageFilter.GaussianBlur(_px(85)))
    background.alpha_composite(glow)
    # Лёгкая вертикальная градация.
    grad = Image.new("RGBA", (SCALE, SCALE), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    for y in range(0, DESIGN, 16):
        alpha_value = int(28 * (y / DESIGN))
        gdr.rectangle((0, _px(y), SCALE, _px(y + 16)), fill=(0, 0, 0, alpha_value))
    background.alpha_composite(grad)
    canvas.paste(background, (0, 0), mask)

    # Рамка.
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle(
        (_px(58), _px(58), _px(966), _px(966)), radius=_px(212),
        outline=(72, 88, 112, 255), width=_px(13),
    )
    d.rounded_rectangle(
        (_px(84), _px(84), _px(940), _px(940)), radius=_px(190),
        outline=(74, 57, 38, 255), width=_px(7),
    )

    # Две фирменные шашки: золотая сзади справа, ivory с короной спереди слева.
    _draw_disc(
        canvas, (620, 376), 226,
        rim=(92, 55, 22), base=(198, 137, 65), highlight=(249, 214, 155),
        inner=(128, 82, 33), center_mark=(72, 46, 22),
    )
    _draw_disc(
        canvas, (402, 598), 296,
        rim=(86, 67, 48), base=(224, 207, 177), highlight=(255, 251, 241),
        inner=(178, 155, 124), crown=(145, 89, 30),
    )

    # Небольшая золотая искра в свободном верхнем левом углу.
    star_x, star_y, star_r = 236, 244, 34
    sparkle = Image.new("RGBA", (SCALE, SCALE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sparkle)
    sd.polygon(
        [
            (_px(star_x), _px(star_y - star_r * 2.0)),
            (_px(star_x + star_r * 0.42), _px(star_y - star_r * 0.42)),
            (_px(star_x + star_r * 2.0), _px(star_y)),
            (_px(star_x + star_r * 0.42), _px(star_y + star_r * 0.42)),
            (_px(star_x), _px(star_y + star_r * 2.0)),
            (_px(star_x - star_r * 0.42), _px(star_y + star_r * 0.42)),
            (_px(star_x - star_r * 2.0), _px(star_y)),
            (_px(star_x - star_r * 0.42), _px(star_y - star_r * 0.42)),
        ],
        fill=(247, 205, 140, 215),
    )
    sparkle = sparkle.filter(ImageFilter.GaussianBlur(_px(2.2)))
    canvas.alpha_composite(sparkle)
    return canvas.resize((256, 256), Image.Resampling.LANCZOS)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    icon = build_icon()
    ico_path = OUT_DIR / "shashki.ico"
    png_path = OUT_DIR / "shashki_icon.png"
    icon.save(ico_path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    icon.save(png_path, format="PNG")
    print("Сохранено:", ico_path.relative_to(ROOT), "и", png_path.relative_to(ROOT))


if __name__ == "__main__":
    main()
