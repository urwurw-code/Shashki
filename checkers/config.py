"""Настройки приложения и пути к пользовательским данным."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .engine import VARIANTS

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VALID_THEMES = ("dark", "light")


def default_data_dir() -> Path:
    """Папка для сохранений, логов и настроек.

    В исходном проекте это ``saved/`` рядом с ``main.py``; в собранном
    однофайловом EXE — ``saved/`` рядом с исполняемым файлом (а не во
    временной папке распаковки PyInstaller). Переменная окружения
    ``SHASHKI_DATA_DIR`` позволяет явно вынести пользовательские данные.
    """

    override = os.environ.get("SHASHKI_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "saved"
    return PROJECT_ROOT / "saved"


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on", "да"):
            return True
        if lowered in ("0", "false", "no", "off", "нет"):
            return False
    return default


@dataclass(slots=True)
class AppSettings:
    """Пользовательские настройки, сохраняемые между запусками."""

    variant: str = "russian"
    theme: str = "dark"
    ai_level: int = 4
    flip_board: bool = False
    show_hints: bool = True
    animations: bool = True
    sound: bool = True
    show_coordinates: bool = True
    timers: bool = True
    trainer: bool = True

    def normalized(self) -> "AppSettings":
        """Вернуть копию с допустимыми значениями полей."""

        return AppSettings(
            variant=self.variant if self.variant in VARIANTS else "russian",
            theme=self.theme if self.theme in VALID_THEMES else "dark",
            ai_level=self.ai_level if isinstance(self.ai_level, int) and 1 <= self.ai_level <= 10 else 4,
            flip_board=bool(self.flip_board),
            show_hints=bool(self.show_hints),
            animations=bool(self.animations),
            sound=bool(self.sound),
            show_coordinates=bool(self.show_coordinates),
            timers=bool(self.timers),
            trainer=bool(self.trainer),
        )

    @classmethod
    def from_dict(cls, data: Any) -> "AppSettings":
        """Аккуратно прочитать настройки из JSON-словаря."""

        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        raw_variant = data.get("variant", defaults.variant)
        variant = raw_variant if isinstance(raw_variant, str) and raw_variant in VARIANTS else defaults.variant
        raw_theme = data.get("theme", defaults.theme)
        theme = raw_theme if isinstance(raw_theme, str) and raw_theme in VALID_THEMES else defaults.theme
        raw_level = data.get("ai_level", defaults.ai_level)
        try:
            level = int(raw_level)
        except (TypeError, ValueError):
            level = defaults.ai_level
        if not 1 <= level <= 10:
            level = defaults.ai_level
        return cls(
            variant=variant,
            theme=theme,
            ai_level=level,
            flip_board=_as_bool(data.get("flip_board"), defaults.flip_board),
            show_hints=_as_bool(data.get("show_hints"), defaults.show_hints),
            animations=_as_bool(data.get("animations"), defaults.animations),
            sound=_as_bool(data.get("sound"), defaults.sound),
            show_coordinates=_as_bool(data.get("show_coordinates"), defaults.show_coordinates),
            timers=_as_bool(data.get("timers"), defaults.timers),
            trainer=_as_bool(data.get("trainer"), defaults.trainer),
        )

    def to_dict(self) -> dict[str, Any]:
        """Словарь для JSON."""

        return asdict(self)

    def load(self, path: Path) -> "AppSettings":
        """Загрузить настройки из файла; при ошибке вернуть значения по умолчанию."""

        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return AppSettings()
        return AppSettings.from_dict(data).normalized()

    def save(self, path: Path) -> None:
        """Атомарно сохранить настройки в JSON."""

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(
            json.dumps(self.normalized().to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp.replace(path)
