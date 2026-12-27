#!/usr/bin/env python3
"""Точка входа игры «Шашки».

Запуск из корня проекта::

    python main.py
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEO_CENTERED", "1")

from checkers import __version__
from checkers.config import default_data_dir
from checkers import paths, storage


def configure_logging(data_dir: Path, *, debug: bool = False) -> None:
    """Настроить логирование приложения в файл и консоль."""

    storage.ensure_storage(data_dir)
    logger = logging.getLogger("checkers")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # pragma: no cover
            pass
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = RotatingFileHandler(
        paths.logs_path(data_dir),
        maxBytes=768 * 1024,
        backupCount=2,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    if sys.stderr is not None:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(formatter)
        console.setLevel(logging.WARNING if not debug else logging.DEBUG)
        logger.addHandler(console)


def build_parser() -> argparse.ArgumentParser:
    """Аргументы командной строки."""

    parser = argparse.ArgumentParser(
        prog="shashki",
        description=(
            "Шашки: русские, строгие, бразильские, английские и поддавки. "
            "Pygame-интерфейс, ИИ 1–10, обучение, сеть и редактор поля."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"Шашки {__version__}"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Папка данных (по умолчанию рядом с игрой или в системной папке).",
    )
    parser.add_argument(
        "--debug", action="store_true", help="Подробное логирование и вывод в консоль."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Запустить приложение; вернуть код выхода."""

    args = build_parser().parse_args(argv)
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
    configure_logging(data_dir, debug=args.debug)
    if (
        args.data_dir is None
        and not os.environ.get("SHASHKI_DATA_DIR")
        and data_dir.resolve() != paths.application_dir().resolve()
    ):
        logging.getLogger("checkers").warning(
            "Папка рядом с игрой недоступна для записи; данные сохраняются в %s",
            data_dir,
        )
    try:
        from checkers.ui.app import App
    except ImportError as exc:
        logging.getLogger("checkers").error(
            "Не удалось импортировать Pygame. Установите зависимости: "
            "python -m pip install -r requirements.txt (%s)",
            exc,
        )
        print(
            "Не удалось запустить игру: не установлен Pygame.\n"
            "Установите зависимости командой: python -m pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    app = None
    try:
        app = App(data_dir=data_dir)

        def _on_signal(signum, _frame):
            logging.getLogger("checkers").warning(
                "Получен сигнал %s — сохраняем состояние перед выходом", signum
            )
            try:
                app.request_exit()
            except Exception:  # noqa: BLE001 - обработчик не должен падать
                logging.getLogger("checkers").exception("Ошибка выхода по сигналу")

        for signal_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, signal_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _on_signal)
                except (ValueError, OSError):
                    pass
        try:
            app.run()
        finally:
            app.shutdown()
    except Exception:
        logging.getLogger("checkers").exception("Критическая ошибка приложения")
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
