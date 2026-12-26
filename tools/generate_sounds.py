"""Сгенерировать WAV-эффекты для игры без внешних зависимостей.

Запуск: ``python tools/generate_sounds.py``. Файлы кладутся в
``checkers/assets/sounds``. Скрипт использует только стандартную библиотеку,
поэтому звуки легко пересоздать или заменить собственными.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 44100
OUT_DIR = Path(__file__).resolve().parent.parent / "checkers" / "assets" / "sounds"


def _event_samples(
    *,
    start: float,
    duration: float,
    freq: float,
    end_freq: float | None = None,
    amplitude: float = 0.25,
    bell: float = 0.0,
) -> list[tuple[float, float]]:
    """Список пар (смещение, значение) для одного тона."""

    count = max(1, int(duration * SAMPLE_RATE))
    end_freq = end_freq if end_freq is not None else freq
    attack = max(1, int(0.006 * SAMPLE_RATE))
    release = max(1, int(0.025 * SAMPLE_RATE))
    result: list[tuple[float, float]] = []
    phase = 0.0
    for i in range(count):
        t = i / count
        f = freq + (end_freq - freq) * t
        phase += 2.0 * math.pi * f / SAMPLE_RATE
        env = min(1.0, i / attack, (count - i) / release)
        env *= math.exp(-2.8 * t)
        value = math.sin(phase)
        if bell:
            value += bell * math.sin(phase * 2.0) * math.exp(-5.0 * t)
        result.append((start + i / SAMPLE_RATE, amplitude * env * value))
    return result


def _render(events: list[dict], duration: float) -> list[int]:
    total = int(duration * SAMPLE_RATE)
    buffer = [0.0] * total
    for event in events:
        for offset, value in _event_samples(**event):
            idx = int(offset * SAMPLE_RATE)
            if 0 <= idx < total:
                buffer[idx] += value
    # Мягкое ограничение и короткие fade-in/fade-out.
    peak = max(1.0, max(abs(v) for v in buffer))
    fade = int(0.004 * SAMPLE_RATE)
    samples: list[int] = []
    for i, value in enumerate(buffer):
        if i < fade:
            value *= i / fade
        if i >= total - fade:
            value *= (total - i) / fade
        samples.append(max(-1.0, min(1.0, value / peak * 0.72)))
    return [int(v * 32767) for v in samples]


def _write(name: str, events: list[dict], duration: float) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{name}.wav"
    samples = _render(events, duration)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    print(f"{path.name}: {path.stat().st_size} байт")


def main() -> None:
    _write(
        "click",
        [dict(start=0.0, duration=0.045, freq=980.0, end_freq=760.0, amplitude=0.20)],
        0.06,
    )
    _write(
        "move",
        [
            dict(start=0.0, duration=0.095, freq=430.0, end_freq=235.0, amplitude=0.32),
            dict(start=0.012, duration=0.040, freq=920.0, end_freq=640.0, amplitude=0.09),
        ],
        0.11,
    )
    _write(
        "capture",
        [
            dict(start=0.0, duration=0.10, freq=680.0, end_freq=300.0, amplitude=0.34),
            dict(start=0.055, duration=0.13, freq=800.0, end_freq=360.0, amplitude=0.23),
        ],
        0.20,
    )
    _write(
        "undo",
        [dict(start=0.0, duration=0.13, freq=560.0, end_freq=270.0, amplitude=0.25)],
        0.15,
    )
    _write(
        "chat",
        [
            dict(start=0.0, duration=0.085, freq=880.0, end_freq=1174.66, amplitude=0.18),
            dict(start=0.075, duration=0.13, freq=1318.51, amplitude=0.14, bell=0.20),
        ],
        0.23,
    )
    _write(
        "king",
        [
            dict(start=0.00, duration=0.20, freq=1046.5, amplitude=0.24, bell=0.30),
            dict(start=0.07, duration=0.20, freq=1318.5, amplitude=0.22, bell=0.30),
            dict(start=0.14, duration=0.22, freq=1568.0, amplitude=0.20, bell=0.28),
            dict(start=0.22, duration=0.34, freq=2093.0, amplitude=0.17, bell=0.24),
        ],
        0.60,
    )
    _write(
        "win",
        [
            dict(start=0.00, duration=0.40, freq=659.25, amplitude=0.22, bell=0.25),
            dict(start=0.09, duration=0.42, freq=783.99, amplitude=0.21, bell=0.25),
            dict(start=0.18, duration=0.48, freq=987.77, amplitude=0.20, bell=0.24),
            dict(start=0.29, duration=0.62, freq=1318.51, amplitude=0.20, bell=0.22),
            dict(start=0.29, duration=0.62, freq=659.25, amplitude=0.10, bell=0.15),
        ],
        0.95,
    )
    _write(
        "lose",
        [
            dict(start=0.00, duration=0.36, freq=392.0, amplitude=0.23, bell=0.18),
            dict(start=0.14, duration=0.40, freq=329.63, amplitude=0.23, bell=0.18),
            dict(start=0.29, duration=0.55, freq=261.63, amplitude=0.25, bell=0.15),
        ],
        0.88,
    )
    OUT_DIR.parent.joinpath("images").mkdir(parents=True, exist_ok=True)
    OUT_DIR.parent.joinpath("images", ".gitkeep").write_text("", encoding="utf-8")


if __name__ == "__main__":
    main()
