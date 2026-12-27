"""Совместимый фасад: всё хранение находится в :mod:`checkers.storage`."""

from __future__ import annotations

from ..storage import (
    EditorPosition,
    SaveError,
    load_editor_position,
    load_game,
    save_editor_position,
    save_game,
)

__all__ = [
    "EditorPosition",
    "SaveError",
    "load_editor_position",
    "load_game",
    "save_editor_position",
    "save_game",
]
