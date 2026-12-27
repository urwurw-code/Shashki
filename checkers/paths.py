"""Единое место, где определяются пути пользовательских данных."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR_ENV = "SHASHKI_DATA_DIR"

SETTINGS_FILENAME = "settings.json"
SETTINGS_BACKUP_FILENAME = "settings.json.bak"
TUTORIAL_PROGRESS_FILENAME = "tutorial_progress.json"
AUTOSAVE_FILENAME = "autosave.json"
LAST_FINISHED_FILENAME = "last_finished.json"
SAVES_DIRNAME = "saves"
PROFILES_DIRNAME = "profiles"
LOGS_DIRNAME = "logs"
NETWORK_CHAT_FILENAME = "network_chat.json"
THEMES_DIRNAME = "themes"
APP_LOG_FILENAME = "app.log"


def application_dir() -> Path:
    """Папка приложения: корень проекта или папка рядом с EXE/бинарником."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return PROJECT_ROOT


def fallback_data_dir() -> Path:
    """Куда складывать данные, если папка приложения недоступна для записи."""

    if os.name == "nt":
        root = os.environ.get("APPDATA")
        base = Path(root) if root else Path.home() / "AppData" / "Roaming"
        return base / "Checkers"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Checkers"
    root = os.environ.get("XDG_CONFIG_HOME")
    base = Path(root) if root else Path.home() / ".config"
    return base / "checkers"


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".shashki-write-test-{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def default_data_dir() -> Path:
    """Определить папку пользовательских данных.

    Приоритет:

    1. переменная окружения ``SHASHKI_DATA_DIR`` (CLI ``--data-dir``);
    2. папка приложения (корень проекта или папка рядом с EXE) — если она
       доступна для записи;
    3. системная пользовательская папка (``%APPDATA%/Checkers``,
       ``~/.config/checkers`` или ``~/Library/Application Support/Checkers``).

    При переходе на fallback в лог пишется предупреждение. Каталог при этом
    реально проверяется пробной записью, а не только по флагу readonly.
    """

    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser()
    primary = application_dir()
    if _is_writable_dir(primary):
        return primary
    fallback = fallback_data_dir()
    try:
        fallback.mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.warning("Не удалось создать fallback-папку данных %s", fallback)
    logger.warning(
        "Папка приложения %s недоступна для записи — данные будут сохраняться в %s",
        primary, fallback,
    )
    return fallback


# ---------------------------------------------------------------------- пути внутри data_dir
def resolve_data_dir(data_dir: Path | str | None = None) -> Path:
    """Явный каталог данных или результат :func:`default_data_dir`."""

    return Path(data_dir) if data_dir is not None else default_data_dir()


def settings_path(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / SETTINGS_FILENAME


def settings_backup_path(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / SETTINGS_BACKUP_FILENAME


def tutorial_progress_path(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / TUTORIAL_PROGRESS_FILENAME


def saves_dir(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / SAVES_DIRNAME


def profiles_dir(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / PROFILES_DIRNAME


def logs_dir(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / LOGS_DIRNAME


def logs_path(data_dir: Path | str | None = None) -> Path:
    return logs_dir(data_dir) / "checkers.log"


def app_log_path(data_dir: Path | str | None = None) -> Path:
    return logs_dir(data_dir) / APP_LOG_FILENAME


def themes_dir(data_dir: Path | str | None = None) -> Path:
    return resolve_data_dir(data_dir) / THEMES_DIRNAME


def autosave_path(data_dir: Path | str | None = None) -> Path:
    return saves_dir(data_dir) / AUTOSAVE_FILENAME


def last_finished_path(data_dir: Path | str | None = None) -> Path:
    return saves_dir(data_dir) / LAST_FINISHED_FILENAME


def editor_position_path(data_dir: Path | str | None = None) -> Path:
    return saves_dir(data_dir) / "position.json"


def ensure_data_layout(data_dir: Path | str | None = None) -> Path:
    """Создать структуру папок (saves/, profiles/, logs/, themes/)."""

    root = resolve_data_dir(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    for directory in (
        saves_dir(root), profiles_dir(root), logs_dir(root), themes_dir(root)
    ):
        directory.mkdir(parents=True, exist_ok=True)
    return root


__all__ = [
    "AUTOSAVE_FILENAME",
    "DATA_DIR_ENV",
    "LAST_FINISHED_FILENAME",
    "LOGS_DIRNAME",
    "PROJECT_ROOT",
    "PROFILES_DIRNAME",
    "SAVES_DIRNAME",
    "SETTINGS_BACKUP_FILENAME",
    "SETTINGS_FILENAME",
    "TUTORIAL_PROGRESS_FILENAME",
    "application_dir",
    "app_log_path",
    "autosave_path",
    "default_data_dir",
    "editor_position_path",
    "ensure_data_layout",
    "fallback_data_dir",
    "last_finished_path",
    "logs_dir",
    "logs_path",
    "profiles_dir",
    "resolve_data_dir",
    "saves_dir",
    "settings_backup_path",
    "settings_path",
    "themes_dir",
    "tutorial_progress_path",
]
