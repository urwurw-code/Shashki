"""Цветовые темы: 14 встроенных, пользовательские, валидация и редактор.

Модуль не импортирует Pygame на уровне модуля (кроме типов), поэтому темы
можно проверять и тестировать без окна. Встроенные темы загружаются из
``checkers/assets/themes/builtin.json``, пользовательские — из ``themes/``
рядом с исполняемым файлом.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .theme import (
    ColorRGB,
    Palette,
    mix,
)

logger = logging.getLogger(__name__)

HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

CORE_COLOR_FIELDS: tuple[str, ...] = (
    "bg",
    "surface",
    "surface_alt",
    "text",
    "text_muted",
    "accent",
    "accent_text",
    "success",
    "warning",
    "danger",
    "board_light",
    "board_dark",
    "board_frame",
    "piece_white",
    "piece_black",
    "legal",
    "last_move",
    "capture",
    "hint_arrow",
)

OPTIONAL_COLOR_FIELDS: tuple[str, ...] = (
    "bg_soft",
    "surface_high",
    "border",
    "border_soft",
    "text_faint",
    "accent_soft",
    "success_soft",
    "danger_soft",
    "teal",
    "teal_soft",
    "board_frame_border",
    "board_coord",
    "board_line",
    "piece_white_rim",
    "piece_black_rim",
    "crown_white",
    "crown_black",
    "selection",
)

COLOR_FIELDS: tuple[str, ...] = CORE_COLOR_FIELDS + OPTIONAL_COLOR_FIELDS
BUILTIN_THEME_KEYS: tuple[str, ...] = (
    "light", "paper", "mint", "sky", "sand", "rose", "mono_light",
    "dark", "midnight", "forest", "ocean", "slate", "amber_dark", "mono_dark",
)


def parse_hex(value: Any) -> ColorRGB:
    if not isinstance(value, str) or not HEX_RE.match(value.strip()):
        raise ValueError(f"Некорректный hex-цвет: {value!r}")
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def to_hex(color: ColorRGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(v))) for v in color[:3]))


def is_hex_color(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX_RE.match(value.strip()))


def _mix_hex(first: str, second: str, amount: float) -> str:
    return to_hex(mix(parse_hex(first), parse_hex(second), amount))


def _luminance(color: ColorRGB) -> float:
    values: list[float] = []
    for component in color[:3]:
        channel = component / 255.0
        values.append(
            channel / 12.92
            if channel <= 0.04045
            else ((channel + 0.055) / 1.055) ** 2.4
        )
    return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]


def contrast_ratio(first: str | ColorRGB, second: str | ColorRGB) -> float:
    a = parse_hex(first) if isinstance(first, str) else first
    b = parse_hex(second) if isinstance(second, str) else second
    high, low = max(_luminance(a), _luminance(b)), min(_luminance(a), _luminance(b))
    return (high + 0.05) / (low + 0.05)


def _clamp_hex(value: Any, fallback: str) -> str:
    return value.strip().lower() if is_hex_color(value) else fallback


_FALLBACKS: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0d1016", "surface": "#171c26", "surface_alt": "#1e2431",
        "text": "#f4f0e8", "text_muted": "#a6afbe", "accent": "#eebe76",
        "accent_text": "#1d170f", "success": "#66c791", "warning": "#f6ae5d",
        "danger": "#ee776c", "board_light": "#e4d2b4", "board_dark": "#795843",
        "board_frame": "#26211f", "piece_white": "#f2e8d6", "piece_black": "#2d333f",
        "legal": "#6cdbc6", "last_move": "#fab260", "capture": "#ff846f",
        "hint_arrow": "#ffd27a",
    },
    "light": {
        "bg": "#f5f0e7", "surface": "#fffcf6", "surface_alt": "#f7f1e6",
        "text": "#26231f", "text_muted": "#5d554b", "accent": "#98541d",
        "accent_text": "#fffaf1", "success": "#23714c", "warning": "#aa7020",
        "danger": "#ae3830", "board_light": "#f6e9d3", "board_dark": "#a6704c",
        "board_frame": "#664832", "piece_white": "#f8f0e1", "piece_black": "#333842",
        "legal": "#289f8f", "last_move": "#ffb75c", "capture": "#e05948",
        "hint_arrow": "#7048b8",
    },
}


@dataclass(slots=True)
class Theme:
    """Цветовая тема со всеми полями цветов."""

    name: str = "Classic Dark"
    type: str = "dark"
    key: str = "dark"
    builtin: bool = False

    bg: str = "#0d1016"
    surface: str = "#171c26"
    surface_alt: str = "#1e2431"
    text: str = "#f4f0e8"
    text_muted: str = "#a6afbe"
    accent: str = "#eebe76"
    accent_text: str = "#1d170f"
    success: str = "#66c791"
    warning: str = "#f6ae5d"
    danger: str = "#ee776c"
    board_light: str = "#e4d2b4"
    board_dark: str = "#795843"
    board_frame: str = "#26211f"
    piece_white: str = "#f2e8d6"
    piece_black: str = "#2d333f"
    legal: str = "#6cdbc6"
    last_move: str = "#fab260"
    capture: str = "#ff846f"
    hint_arrow: str = "#ffd27a"
    bg_soft: str = ""
    surface_high: str = ""
    border: str = ""
    border_soft: str = ""
    text_faint: str = ""
    accent_soft: str = ""
    success_soft: str = ""
    danger_soft: str = ""
    teal: str = ""
    teal_soft: str = ""
    board_frame_border: str = ""
    board_coord: str = ""
    board_line: str = ""
    piece_white_rim: str = ""
    piece_black_rim: str = ""
    crown_white: str = ""
    crown_black: str = ""
    selection: str = ""

    # ------------------------------------------------------------------ преобразования
    @property
    def colors(self) -> dict[str, str]:
        """Словарь всех цветов (включая вычисленные по умолчанию)."""

        return {name: getattr(self, name) for name in COLOR_FIELDS}

    def palette(self) -> Palette:
        """Преобразовать тему в Palette, используемый виджетами."""

        c = self
        bg, surface, text = c.bg, c.surface, c.text
        accent, accent_text = c.accent, c.accent_text
        piece_white, piece_black = c.piece_white, c.piece_black
        rim_white, rim_black = c.piece_white_rim, c.piece_black_rim
        accent_hover = _mix_hex(accent, text, 0.16)
        accent_pressed = _mix_hex(accent, bg, 0.16)
        white_light = _mix_hex(piece_white, "#ffffff", 0.52)
        white_shade = _mix_hex(piece_white, rim_white, 0.38)
        white_inner = _mix_hex(piece_white, rim_white, 0.16)
        black_light = _mix_hex(piece_black, "#ffffff", 0.34)
        black_shade = _mix_hex(piece_black, rim_black, 0.56)
        black_inner = _mix_hex(piece_black, "#ffffff", 0.16)
        overlay = mix(parse_hex(bg), (0, 0, 0), 0.22)
        return Palette(
            name=self.key,
            bg=parse_hex(bg),
            bg_soft=parse_hex(c.bg_soft),
            surface=parse_hex(surface),
            surface_alt=parse_hex(c.surface_alt),
            surface_high=parse_hex(c.surface_high),
            border=parse_hex(c.border),
            border_soft=parse_hex(c.border_soft),
            text=parse_hex(text),
            text_muted=parse_hex(c.text_muted),
            text_faint=parse_hex(c.text_faint),
            accent=parse_hex(accent),
            accent_hover=parse_hex(accent_hover),
            accent_pressed=parse_hex(accent_pressed),
            accent_text=parse_hex(accent_text),
            accent_soft=parse_hex(c.accent_soft),
            teal=parse_hex(c.teal),
            teal_soft=parse_hex(c.teal_soft),
            danger=parse_hex(c.danger),
            danger_soft=parse_hex(c.danger_soft),
            success=parse_hex(c.success),
            success_soft=parse_hex(c.success_soft),
            warning=parse_hex(c.warning),
            board_frame=parse_hex(c.board_frame),
            board_frame_border=parse_hex(c.board_frame_border),
            board_coord=parse_hex(c.board_coord),
            board_light=parse_hex(c.board_light),
            board_dark=parse_hex(c.board_dark),
            board_line=parse_hex(c.board_line),
            selection=parse_hex(c.selection),
            legal=parse_hex(c.legal),
            capture=parse_hex(c.capture),
            last_move=parse_hex(c.last_move),
            piece_white_rim=parse_hex(rim_white),
            piece_white_base=parse_hex(piece_white),
            piece_white_light=parse_hex(white_light),
            piece_white_shade=parse_hex(white_shade),
            piece_white_inner=parse_hex(white_inner),
            piece_black_rim=parse_hex(rim_black),
            piece_black_base=parse_hex(piece_black),
            piece_black_light=parse_hex(black_light),
            piece_black_shade=parse_hex(black_shade),
            piece_black_inner=parse_hex(black_inner),
            crown_white=parse_hex(c.crown_white),
            crown_black=parse_hex(c.crown_black),
            modal_overlay=(*overlay, 186 if self.type == "dark" else 154),
            shadow_alpha=95 if self.type == "dark" else 62,
            hint_arrow=parse_hex(c.hint_arrow),
        )

    def derive(self) -> "Theme":
        """Вернуть копию, заполнив отсутствующие производные цвета."""

        defaults = _FALLBACKS.get(self.type, _FALLBACKS["dark"])
        d = {name: getattr(self, name) for name in COLOR_FIELDS}
        for name in CORE_COLOR_FIELDS:
            if not is_hex_color(d[name]) and name in defaults:
                d[name] = defaults[name]
        for name in COLOR_FIELDS:
            if not is_hex_color(d[name]) and name in defaults:
                d[name] = defaults[name]
        bg, surface, text = d["bg"], d["surface"], d["text"]
        dark = self.type == "dark"
        derived = {
            "bg_soft": _mix_hex(bg, surface, 0.38),
            "surface_high": _mix_hex(surface, text, 0.12 if dark else 0.08),
            "border": _mix_hex(surface, text, 0.26 if dark else 0.20),
            "border_soft": _mix_hex(surface, text, 0.12 if dark else 0.09),
            "text_faint": _mix_hex(text, bg, 0.42 if dark else 0.48),
            "accent_soft": _mix_hex(d["accent"], bg, 0.78 if dark else 0.80),
            "success_soft": _mix_hex(d["success"], bg, 0.80),
            "danger_soft": _mix_hex(d["danger"], bg, 0.80),
            "teal": d["success"],
            "teal_soft": _mix_hex(d["success"], bg, 0.80),
            "board_frame_border": _mix_hex(d["board_frame"], bg, 0.35),
            "board_coord": _mix_hex(d["board_frame"], text, 0.72),
            "board_line": _mix_hex(d["board_frame"], d["board_dark"], 0.55),
            "piece_white_rim": _mix_hex(d["piece_white"], "#000000", 0.36),
            "piece_black_rim": _mix_hex(d["piece_black"], "#000000", 0.46),
            "crown_white": d["accent"],
            "crown_black": _mix_hex(d["accent"], "#ffffff", 0.25),
            "selection": _mix_hex(d["accent"], "#ffffff", 0.22),
        }
        for name, value in derived.items():
            if name not in _OPTIONAL_SET:
                continue
            if not is_hex_color(d[name]):
                d[name] = value
        return Theme(name=self.name, type=self.type, key=self.key, builtin=self.builtin, **d)

    def validated(self) -> "Theme":
        """Проверить hex-цвета и вернуть производную копию."""

        for name in COLOR_FIELDS:
            value = getattr(self, name)
            if value and not is_hex_color(value):
                raise ValueError(f"{name}: некорректный цвет {value!r}")
        if self.type not in ("light", "dark"):
            raise ValueError("type должен быть 'light' или 'dark'")
        return self.derive()

    def warnings(self) -> list[str]:
        """Предупреждения контраста (WCAG AA для текста — 4.5:1)."""

        result: list[str] = []
        checks = (
            ("text", "bg"), ("text", "surface"), ("text", "surface_alt"),
            ("text_muted", "surface"), ("accent_text", "accent"),
            ("accent", "surface"),
        )
        for fg, bg in checks:
            ratio = contrast_ratio(getattr(self, fg), getattr(self, bg))
            if ratio < 4.5:
                result.append(f"Низкий контраст {fg}/{bg}: {ratio:.2f} (< 4.5)")
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "key": self.key,
            "colors": {name: getattr(self, name) for name in COLOR_FIELDS},
        }

    @classmethod
    def from_dict(
        cls, data: Any, *, key: str | None = None, builtin: bool = False
    ) -> "Theme":
        if not isinstance(data, dict):
            raise ValueError("Тема должна быть JSON-объектом")
        raw_colors = data.get("colors")
        if not isinstance(raw_colors, dict):
            raise ValueError("У темы отсутствует объект colors")
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("У темы нет имени")
        theme_type = data.get("type")
        if theme_type not in ("light", "dark"):
            raise ValueError("type должен быть 'light' или 'dark'")
        merged: dict[str, Any] = dict(data)
        merged.update(raw_colors)
        kwargs: dict[str, Any] = {
            "name": name,
            "type": theme_type,
            "key": str(data.get("key") or key or theme_key_from_name(name)),
            "builtin": bool(builtin or data.get("builtin")),
        }
        for field_name in COLOR_FIELDS:
            value = merged.get(field_name)
            if value is None:
                continue
            if not is_hex_color(value):
                raise ValueError(f"{field_name}: некорректный цвет {value!r}")
            kwargs[field_name] = str(value).strip().lower()
        theme = cls(**kwargs)
        if theme.type not in ("light", "dark"):
            raise ValueError("type должен быть 'light' или 'dark'")
        return theme.derive()

    @classmethod
    def from_json(cls, path: Path | str, *, key: str | None = None, builtin: bool = False) -> "Theme":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data, key=key, builtin=builtin)

    def clone(self, *, name: str | None = None, key: str | None = None) -> "Theme":
        return replace(
            self, name=name or self.name, key=key or self.key, builtin=False
        )


_OPTIONAL_SET = frozenset(OPTIONAL_COLOR_FIELDS)


def theme_key_from_name(name: str) -> str:
    slug = re.sub(r"\s+", "_", name.strip().lower())
    slug = re.sub(r"[^0-9a-zA-Zа-яёА-ЯЁ_-]", "", slug)
    return slug or "theme"


def validate_theme_data(data: Any) -> list[str]:
    """Проверить JSON темы; вернуть список ошибок (пустой — всё хорошо)."""

    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Корневой элемент должен быть JSON-объектом"]
    if not isinstance(data.get("name"), str) or not data.get("name", "").strip():
        errors.append("Поле name обязательно")
    if data.get("type") not in ("light", "dark"):
        errors.append("Поле type должно быть 'light' или 'dark'")
    colors = data.get("colors")
    if not isinstance(colors, dict):
        errors.append("Поле colors должно быть объектом")
        return errors
    if not colors:
        errors.append("В colors нет ни одного цвета")
    for key, value in colors.items():
        if not is_hex_color(value):
            errors.append(f"{key}: некорректный hex-цвет {value!r}")
    return errors


def themes_from_payload(payload: Any) -> list[Theme]:
    """Разобрать builtin.json (dict со списком themes или просто список)."""

    rows = payload.get("themes") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("Ожидался список тем")
    result: list[Theme] = []
    for row in rows:
        theme = Theme.from_dict(row, key=row.get("key") if isinstance(row, dict) else None, builtin=True)
        result.append(theme)
    return result


def _builtin_themes_path() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "themes" / "builtin.json"


class ThemeManager:
    """Загрузка встроенных/пользовательских тем и их применение."""

    def __init__(
        self,
        user_dir: Path | str | None = None,
        *,
        builtin_path: Path | str | None = None,
    ) -> None:
        self.builtin_path = Path(builtin_path) if builtin_path is not None else _builtin_themes_path()
        self.user_dir = Path(user_dir) if user_dir is not None else None
        self.builtin: dict[str, Theme] = {}
        self.user: dict[str, Theme] = {}
        self._current = "dark"
        self.reload()

    # ------------------------------------------------------------------ загрузка
    def reload(self) -> None:
        self.builtin = {}
        try:
            payload = json.loads(self.builtin_path.read_text(encoding="utf-8"))
            for theme in themes_from_payload(payload):
                self.builtin[theme.key] = theme
        except (OSError, ValueError) as exc:
            logger.warning("Не удалось загрузить встроенные темы %s: %s", self.builtin_path, exc)
        self.refresh_user()
        if self._current not in self.all_themes:
            self._current = next(iter(self.builtin), "dark")

    def refresh_user(self) -> None:
        self.user = {}
        if self.user_dir is None:
            return
        try:
            self.user_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("Не удалось создать папку тем %s: %s", self.user_dir, exc)
            return
        for path in sorted(self.user_dir.glob("*.json")):
            # Экспортированные копии не считаем установленными темами.
            if path.name.startswith("export_"):
                continue
            try:
                theme = Theme.from_json(path, key=path.stem)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Пропущена пользовательская тема %s: %s", path.name, exc)
                continue
            theme.builtin = False
            theme.key = path.stem
            self.user[theme.key] = theme

    @property
    def all_themes(self) -> dict[str, Theme]:
        result = dict(self.builtin)
        result.update(self.user)
        return result

    @property
    def light_keys(self) -> list[str]:
        return [key for key, theme in self.all_themes.items() if theme.type == "light"]

    @property
    def dark_keys(self) -> list[str]:
        return [key for key, theme in self.all_themes.items() if theme.type == "dark"]

    def get(self, key: str) -> Theme:
        themes = self.all_themes
        if key in themes:
            return themes[key]
        return self.builtin.get("dark") or next(iter(themes.values()))

    def palette_for(self, key: str) -> Palette:
        return self.get(key).palette()

    def current(self) -> Theme:
        return self.get(self._current)

    def select(self, key: str) -> Theme:
        theme = self.get(key)
        self._current = theme.key
        return theme

    def is_builtin(self, key: str) -> bool:
        return key in self.builtin

    # ------------------------------------------------------------------ пользовательские темы
    def _safe_filename(self, name: str) -> str:
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
        safe = safe[:60] or "theme"
        return f"user_theme_{safe}.json"

    def save_user_theme(self, theme: Theme, *, name: str | None = None) -> str:
        if self.user_dir is None:
            raise ValueError("Папка пользовательских тем не задана")
        theme = theme.derive()
        chosen_name = (name or theme.name).strip()
        if not chosen_name:
            raise ValueError("Введите имя темы")
        filename = self._safe_filename(chosen_name)
        key = filename[:-5]
        clone = replace(
            theme, name=chosen_name, key=key, builtin=False
        ).validated()
        self.user_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "name": clone.name,
            "type": clone.type,
            "key": key,
            "colors": clone.colors,
        }
        from ..storage import atomic_write_text

        atomic_write_text(
            self.user_dir / filename,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
        self.refresh_user()
        self._current = key
        return key

    def delete_user_theme(self, key: str) -> bool:
        if key in self.builtin or key not in self.user:
            return False
        if self.user_dir is None:
            return False
        target = self.user_dir / f"{key}.json"
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Не удалось удалить тему %s: %s", target, exc)
            return False
        self.refresh_user()
        if self._current == key:
            self._current = "dark" if "dark" in self.all_themes else next(iter(self.all_themes), "dark")
        return True

    def export_theme(self, key: str, path: Path | str) -> Path:
        target = Path(path)
        theme = self.get(key)
        payload = {"name": theme.name, "type": theme.type, "colors": theme.colors}
        from ..storage import atomic_write_text

        atomic_write_text(
            target, json.dumps(payload, ensure_ascii=False, indent=2)
        )
        return target

    def import_theme(self, path: Path | str) -> Theme:
        """Прочитать тему из JSON, проверить и сохранить как пользовательскую."""

        data = json.loads(Path(path).read_text(encoding="utf-8"))
        errors = validate_theme_data(data)
        if errors:
            raise ValueError("; ".join(errors))
        theme = Theme.from_dict(data)
        key = self.save_user_theme(theme)
        return self.get(key)


_default_manager: ThemeManager | None = None


def get_theme_manager() -> ThemeManager:
    """Ленивый менеджер только со встроенными темами (для get_palette)."""

    global _default_manager
    if _default_manager is None:
        _default_manager = ThemeManager()
    return _default_manager


def get_theme(key: str) -> Theme:
    return get_theme_manager().get(key)


__all__ = [
    "BUILTIN_THEME_KEYS",
    "COLOR_FIELDS",
    "CORE_COLOR_FIELDS",
    "HEX_RE",
    "OPTIONAL_COLOR_FIELDS",
    "Theme",
    "ThemeManager",
    "contrast_ratio",
    "get_theme",
    "get_theme_manager",
    "is_hex_color",
    "parse_hex",
    "theme_key_from_name",
    "themes_from_payload",
    "to_hex",
    "validate_theme_data",
]
