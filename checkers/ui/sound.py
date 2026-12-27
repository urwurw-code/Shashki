"""Звуковые эффекты Pygame с безопасным отключением."""

from __future__ import annotations

import logging
from pathlib import Path

import pygame as pg

logger = logging.getLogger(__name__)

SOUND_NAMES = ("click", "move", "capture", "king", "win", "lose", "undo", "chat")


class SoundManager:
    """Загружает WAV-эффекты и не падает, если звук недоступен."""

    def __init__(
        self, sound_dir: Path, enabled: bool = True, volume: float = 1.0
    ) -> None:
        self.enabled = enabled
        self.volume = max(0.0, min(1.0, float(volume)))
        self.available = False
        self.sounds: dict[str, pg.mixer.Sound] = {}
        try:
            if not pg.mixer.get_init():
                pg.mixer.init()
            for name in SOUND_NAMES:
                path = Path(sound_dir) / f"{name}.wav"
                if path.exists():
                    self.sounds[name] = pg.mixer.Sound(str(path))
            self._apply_volume()
            self.available = bool(self.sounds)
        except (pg.error, OSError, TypeError) as exc:  # pragma: no cover - зависит от звуковой карты
            logger.warning("Звук недоступен: %s", exc)
            self.available = False
            self.sounds = {}

    def play(self, name: str) -> None:
        """Проиграть эффект, если звук включён и файл загружен."""

        if not self.enabled or not self.available:
            return
        sound = self.sounds.get(name)
        if sound is None:
            return
        try:
            sound.play()
        except pg.error:  # pragma: no cover
            logger.debug("Не удалось воспроизвести звук %s", name)

    def set_enabled(self, enabled: bool) -> None:
        """Включить или выключить звук."""

        self.enabled = bool(enabled)

    def set_volume(self, volume: float) -> None:
        """Установить общую громкость эффектов (0.0–1.0)."""

        self.volume = max(0.0, min(1.0, float(volume)))
        self._apply_volume()

    def _apply_volume(self) -> None:
        for sound in self.sounds.values():
            try:
                sound.set_volume(self.volume)
            except pg.error:
                pass
