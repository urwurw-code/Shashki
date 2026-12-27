"""Настройки приложения (Settings-dataclass) и совместимый реэкспорт путей."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .engine import VARIANTS
from .names import DEFAULT_PLAYER_NAME, MAX_PLAYER_NAME_LENGTH, normalize_player_name
from .paths import default_data_dir

VALID_THEMES = ("dark", "light")
VALID_SIDES = ("white", "black", "random")
VALID_BOARD_THEMES = ("classic", "wood", "green")
VALID_UI_LAYOUTS = ("classic", "sidebar", "cards", "minimal", "board", "glass")
VALID_PIECE_STYLES = ("classic", "flat", "wood", "marble", "neon", "pixel")
BUILTIN_THEME_KEYS = (
    "light", "paper", "mint", "sky", "sand", "rose", "mono_light",
    "dark", "midnight", "forest", "ocean", "slate", "amber_dark", "mono_dark",
)
DEFAULT_WINDOW_WIDTH = 1024
DEFAULT_WINDOW_HEIGHT = 768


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


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _as_float(value: Any, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def is_valid_theme_key(value: Any) -> bool:
    """Принять встроенный ключ темы или ключ пользовательской темы."""

    return isinstance(value, str) and (
        value in BUILTIN_THEME_KEYS or value.startswith("user_theme_")
    )


@dataclass(slots=True)
class NetworkSettings:
    """Секция ``network`` файла settings.json."""

    player_name: str = DEFAULT_PLAYER_NAME
    auto_accept: bool = True
    chat_enabled: bool = True
    discovery_port: int = 54321
    tcp_port_range: list[int] = field(default_factory=lambda: [54322, 54330])

    def normalized(self) -> "NetworkSettings":
        name = normalize_player_name(self.player_name, default=DEFAULT_PLAYER_NAME)
        port = _as_int(self.discovery_port, 54321)
        if not 1 <= port <= 65535:
            port = 54321
        raw_range = self.tcp_port_range
        start, end = 54322, 54330
        if isinstance(raw_range, (list, tuple)) and len(raw_range) == 2:
            a = _as_int(raw_range[0], -1)
            b = _as_int(raw_range[1], -1)
            if 1 <= a <= b <= 65535:
                start, end = a, b
        return NetworkSettings(
            player_name=name,
            auto_accept=_as_bool(self.auto_accept, True),
            chat_enabled=_as_bool(self.chat_enabled, True),
            discovery_port=port,
            tcp_port_range=[start, end],
        )


@dataclass(slots=True)
class UISettings:
    """Секция ``ui`` файла settings.json."""

    window_width: int = DEFAULT_WINDOW_WIDTH
    window_height: int = DEFAULT_WINDOW_HEIGHT
    fullscreen: bool = False
    window_x: int | None = None
    window_y: int | None = None

    def normalized(self) -> "UISettings":
        width = _as_int(self.window_width, DEFAULT_WINDOW_WIDTH)
        height = _as_int(self.window_height, DEFAULT_WINDOW_HEIGHT)
        if not 900 <= width <= 7680:
            width = DEFAULT_WINDOW_WIDTH
        if not 620 <= height <= 4320:
            height = DEFAULT_WINDOW_HEIGHT
        position: list[int | None] = []
        for raw in (self.window_x, self.window_y):
            if raw is None or isinstance(raw, bool):
                position.append(None)
                continue
            try:
                value = int(raw)
            except (TypeError, ValueError):
                position.append(None)
                continue
            # Отрицательные координаты допустимы для мониторов левее/выше
            # основного, но защищаемся от явно бессмысленных значений.
            position.append(value if -32768 <= value <= 32768 else None)
        return UISettings(
            window_width=width,
            window_height=height,
            fullscreen=_as_bool(self.fullscreen, False),
            window_x=position[0],
            window_y=position[1],
        )


@dataclass(slots=True)
class AppSettings:
    """Пользовательские настройки, сохраняемые между запусками.

    Поля с привычными внутренними именами (``variant``, ``ai_level``,
    ``sound``) сохранены для UI и совместимости; в JSON они записываются под
    именами из требований (``default_ruleset``, ``last_ai_level``,
    ``sound_enabled``). Канонические имена доступны и как свойства.
    """

    version: int = 1
    player_name: str = DEFAULT_PLAYER_NAME
    variant: str = "russian"
    theme: str = "dark"
    board_theme: str = "classic"
    ai_level: int = 4
    flip_board: bool = False
    show_hints: bool = True
    animations: bool = True
    sound: bool = True
    sound_volume: float = 0.7
    show_coordinates: bool = True
    timers: bool = True
    trainer: bool = True
    default_side: str = "white"
    auto_save_on_exit: bool = True
    hint_enabled: bool = True
    hint_time_budget: float = 2.0
    hint_show_explanation: bool = True
    hint_show_eval: bool = True
    hint_only_in_tutorial: bool = False
    hint_hotkey: str = "h"
    ui_layout: str = "classic"
    pieces_style: str = "classic"
    network: NetworkSettings = field(default_factory=NetworkSettings)
    ui: UISettings = field(default_factory=UISettings)

    # ------------------------------------------------------------------ канонические псевдонимы
    @property
    def default_ruleset(self) -> str:
        return self.variant

    @default_ruleset.setter
    def default_ruleset(self, value: str) -> None:
        self.variant = value

    @property
    def last_ai_level(self) -> int:
        return self.ai_level

    @last_ai_level.setter
    def last_ai_level(self, value: int) -> None:
        self.ai_level = value

    @property
    def sound_enabled(self) -> bool:
        return self.sound

    @sound_enabled.setter
    def sound_enabled(self, value: bool) -> None:
        self.sound = value

    # Удобные прокси к секции ui (требования п. 20 перечисляют поля окна
    # на верхнем уровне; поддерживаем оба представления).
    @property
    def window_width(self) -> int:
        return self.ui.window_width

    @window_width.setter
    def window_width(self, value: int) -> None:
        self.ui.window_width = value

    @property
    def window_height(self) -> int:
        return self.ui.window_height

    @window_height.setter
    def window_height(self, value: int) -> None:
        self.ui.window_height = value

    @property
    def window_x(self) -> int | None:
        return self.ui.window_x

    @window_x.setter
    def window_x(self, value: int | None) -> None:
        self.ui.window_x = value

    @property
    def window_y(self) -> int | None:
        return self.ui.window_y

    @window_y.setter
    def window_y(self, value: int | None) -> None:
        self.ui.window_y = value

    @property
    def fullscreen(self) -> bool:
        return self.ui.fullscreen

    @fullscreen.setter
    def fullscreen(self, value: bool) -> None:
        self.ui.fullscreen = value

    # ------------------------------------------------------------------ валидация
    def normalized(self) -> "AppSettings":
        """Вернуть копию с допустимыми значениями полей."""

        level = _as_int(self.ai_level, 4)
        if not 1 <= level <= 10:
            level = 4
        volume = _as_float(self.sound_volume, 0.7)
        volume = max(0.0, min(1.0, volume))
        hint_budget = _as_float(self.hint_time_budget, 2.0)
        hint_budget = max(0.1, min(30.0, hint_budget))
        hotkey = str(self.hint_hotkey or "").strip().lower()[:24] or "h"
        layout = self.ui_layout
        if layout == "board_themed":
            layout = "board"
        elif layout == "glass_blur":
            layout = "glass"
        if layout not in VALID_UI_LAYOUTS:
            layout = "classic"
        pieces = self.pieces_style
        if pieces in ("retro", "pixel_retro"):
            pieces = "pixel"
        if pieces not in VALID_PIECE_STYLES:
            pieces = "classic"
        ui = self.ui.normalized() if isinstance(self.ui, UISettings) else UISettings().normalized()
        network = (
            self.network.normalized()
            if isinstance(self.network, NetworkSettings)
            else NetworkSettings().normalized()
        )
        player_name = normalize_player_name(self.player_name)
        # В интерфейсе есть одно поле имени; сетевое имя всегда совпадает с ним.
        network.player_name = player_name
        return AppSettings(
            version=1,
            player_name=player_name,
            variant=self.variant if self.variant in VARIANTS else "russian",
            theme=self.theme if is_valid_theme_key(self.theme) else "dark",
            board_theme=self.board_theme if self.board_theme in VALID_BOARD_THEMES else "classic",
            ai_level=level,
            flip_board=bool(self.flip_board),
            show_hints=bool(self.show_hints),
            animations=bool(self.animations),
            sound=bool(self.sound),
            sound_volume=round(volume, 3),
            show_coordinates=bool(self.show_coordinates),
            timers=bool(self.timers),
            trainer=bool(self.trainer),
            default_side=self.default_side if self.default_side in VALID_SIDES else "white",
            auto_save_on_exit=bool(self.auto_save_on_exit),
            hint_enabled=bool(self.hint_enabled),
            hint_time_budget=round(hint_budget, 3),
            hint_show_explanation=bool(self.hint_show_explanation),
            hint_show_eval=bool(self.hint_show_eval),
            hint_only_in_tutorial=bool(self.hint_only_in_tutorial),
            hint_hotkey=hotkey,
            ui_layout=layout,
            pieces_style=pieces,
            network=network,
            ui=ui,
        )

    @classmethod
    def from_dict(cls, data: Any) -> "AppSettings":
        """Прочитать настройки из JSON-словаря (новый и старый формат)."""

        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        raw_variant = data.get("default_ruleset", data.get("variant", defaults.variant))
        variant = raw_variant if isinstance(raw_variant, str) and raw_variant in VARIANTS else defaults.variant
        raw_theme = data.get("theme", defaults.theme)
        theme = raw_theme if is_valid_theme_key(raw_theme) else defaults.theme
        raw_board = data.get("board_theme", defaults.board_theme)
        board_theme = raw_board if isinstance(raw_board, str) and raw_board in VALID_BOARD_THEMES else defaults.board_theme
        raw_level = data.get("last_ai_level", data.get("ai_level", defaults.ai_level))
        level = _as_int(raw_level, defaults.ai_level)
        if not 1 <= level <= 10:
            level = defaults.ai_level
        raw_volume = data.get("sound_volume", defaults.sound_volume)
        volume = _as_float(raw_volume, defaults.sound_volume)
        volume = max(0.0, min(1.0, volume))
        raw_side = data.get("default_side", defaults.default_side)
        side = raw_side if isinstance(raw_side, str) and raw_side in VALID_SIDES else defaults.default_side
        raw_player = data.get("player_name", defaults.player_name)
        player_name = normalize_player_name(raw_player, default=DEFAULT_PLAYER_NAME)
        if len(player_name) > MAX_PLAYER_NAME_LENGTH:
            player_name = player_name[:MAX_PLAYER_NAME_LENGTH].rstrip()

        raw_network = data.get("network") if isinstance(data.get("network"), dict) else {}
        network_defaults = defaults.network
        raw_range = raw_network.get("tcp_port_range", network_defaults.tcp_port_range)
        if isinstance(raw_range, (list, tuple)) and len(raw_range) == 2:
            tcp_range = [
                _as_int(raw_range[0], 54322),
                _as_int(raw_range[1], 54330),
            ]
        else:
            tcp_range = list(network_defaults.tcp_port_range)
        raw_discovery = raw_network.get("discovery_port", network_defaults.discovery_port)
        # Имя в сети и имя игрока — одно и то же поле.
        network_name = player_name
        network = NetworkSettings(
            player_name=network_name,
            auto_accept=_as_bool(raw_network.get("auto_accept"), network_defaults.auto_accept),
            chat_enabled=_as_bool(raw_network.get("chat_enabled"), network_defaults.chat_enabled),
            discovery_port=_as_int(raw_discovery, network_defaults.discovery_port),
            tcp_port_range=tcp_range,
        ).normalized()

        raw_ui = data.get("ui") if isinstance(data.get("ui"), dict) else {}
        ui_defaults = defaults.ui
        ui = UISettings(
            window_width=_as_int(
                raw_ui.get("window_width", data.get("window_width")),
                ui_defaults.window_width,
            ),
            window_height=_as_int(
                raw_ui.get("window_height", data.get("window_height")),
                ui_defaults.window_height,
            ),
            fullscreen=_as_bool(
                raw_ui.get("fullscreen", data.get("fullscreen")),
                ui_defaults.fullscreen,
            ),
            window_x=raw_ui.get("window_x", data.get("window_x", ui_defaults.window_x)),
            window_y=raw_ui.get("window_y", data.get("window_y", ui_defaults.window_y)),
        ).normalized()

        # Старые ключи (v1/v2): sound, animations, flip_board, timers, trainer.
        sound_value = data["sound_enabled"] if "sound_enabled" in data else data.get("sound", defaults.sound)
        return cls(
            version=1,
            player_name=player_name,
            variant=variant,
            theme=theme,
            board_theme=board_theme,
            ai_level=level,
            flip_board=_as_bool(data.get("flip_board"), defaults.flip_board),
            show_hints=_as_bool(data.get("show_hints"), defaults.show_hints),
            animations=_as_bool(data.get("animations"), defaults.animations),
            sound=_as_bool(sound_value, defaults.sound),
            sound_volume=volume,
            show_coordinates=_as_bool(data.get("show_coordinates"), defaults.show_coordinates),
            timers=_as_bool(data.get("timers"), defaults.timers),
            trainer=_as_bool(data.get("trainer"), defaults.trainer),
            default_side=side,
            auto_save_on_exit=_as_bool(data.get("auto_save_on_exit"), defaults.auto_save_on_exit),
            hint_enabled=_as_bool(data.get("hint_enabled"), defaults.hint_enabled),
            hint_time_budget=_as_float(data.get("hint_time_budget"), defaults.hint_time_budget),
            hint_show_explanation=_as_bool(
                data.get("hint_show_explanation"), defaults.hint_show_explanation
            ),
            hint_show_eval=_as_bool(data.get("hint_show_eval"), defaults.hint_show_eval),
            hint_only_in_tutorial=_as_bool(
                data.get("hint_only_in_tutorial"), defaults.hint_only_in_tutorial
            ),
            hint_hotkey=str(data.get("hint_hotkey", defaults.hint_hotkey) or "h"),
            ui_layout=str(data.get("ui_layout", defaults.ui_layout) or "classic"),
            pieces_style=str(data.get("pieces_style", defaults.pieces_style) or "classic"),
            network=network,
            ui=ui,
        )

    def to_dict(self) -> dict[str, Any]:
        """Словарь для settings.json в формате требований (плюс UI-настройки)."""

        current = self.normalized()
        return {
            "version": 1,
            "player_name": current.player_name,
            "theme": current.theme,
            "board_theme": current.board_theme,
            "sound_enabled": current.sound,
            "sound_volume": current.sound_volume,
            "default_ruleset": current.variant,
            "default_side": current.default_side,
            "last_ai_level": current.ai_level,
            "show_hints": current.show_hints,
            "show_coordinates": current.show_coordinates,
            "auto_save_on_exit": current.auto_save_on_exit,
            "hint_enabled": current.hint_enabled,
            "hint_time_budget": current.hint_time_budget,
            "hint_show_explanation": current.hint_show_explanation,
            "hint_show_eval": current.hint_show_eval,
            "hint_only_in_tutorial": current.hint_only_in_tutorial,
            "hint_hotkey": current.hint_hotkey,
            "ui_layout": current.ui_layout,
            "pieces_style": current.pieces_style,
            "network": {
                "player_name": current.network.player_name,
                "auto_accept": current.network.auto_accept,
                "chat_enabled": current.network.chat_enabled,
                "discovery_port": current.network.discovery_port,
                "tcp_port_range": list(current.network.tcp_port_range),
            },
            "ui": {
                "window_width": current.ui.window_width,
                "window_height": current.ui.window_height,
                "fullscreen": current.ui.fullscreen,
                "window_x": current.ui.window_x,
                "window_y": current.ui.window_y,
            },
            # Дублируем поля окна на верхнем уровне для совместимости с
            # требованиями п. 20.1 (источник истины — секция ui).
            "window_width": current.ui.window_width,
            "window_height": current.ui.window_height,
            "window_x": current.ui.window_x,
            "window_y": current.ui.window_y,
            "fullscreen": current.ui.fullscreen,
            # Дополнительные настройки интерфейса, используемые игрой.
            "animations": current.animations,
            "flip_board": current.flip_board,
            "timers": current.timers,
            "trainer": current.trainer,
        }

    def load(self, path: Path) -> "AppSettings":
        """Загрузить настройки через единый модуль :mod:`checkers.storage`."""

        from . import storage

        return storage.load_settings(path)

    def save(self, path: Path) -> None:
        """Атомарно сохранить настройки через :mod:`checkers.storage`."""

        from . import storage

        storage.save_settings(self, path)


# Псевдоним для кода/тестов, ожидающих имя Settings-dataclass.
Settings = AppSettings


__all__ = [
    "AppSettings",
    "BUILTIN_THEME_KEYS",
    "NetworkSettings",
    "Settings",
    "UISettings",
    "VALID_BOARD_THEMES",
    "VALID_PIECE_STYLES",
    "VALID_SIDES",
    "VALID_THEMES",
    "VALID_UI_LAYOUTS",
    "is_valid_theme_key",
    "default_data_dir",
]
