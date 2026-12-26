"""Сгенерировать иллюстрации для README в headless-режиме Pygame.

Запуск: ``python tools/screenshots.py``. Изображения сохраняются в
``docs/screenshots``; пользовательские данные проекта не затрагиваются.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame as pg

from checkers.config import AppSettings
from checkers.engine import (
    BLACK,
    RUSSIAN,
    WHITE,
    Board,
    Piece,
    RuleEngine,
    parse_square,
)
from checkers.game import GameSession
from checkers.ui.app import App
from checkers.ui.game_screen import GameScene

OUT = ROOT / "docs" / "screenshots"


def _save(app: App, name: str) -> None:
    app.update(0.0)
    app.render_frame(flip=False)
    path = OUT / name
    pg.image.save(app.screen, str(path))
    print("Сохранено:", path.relative_to(ROOT))


def _demo_game_session() -> GameSession:
    engine = RuleEngine(RUSSIAN)
    position = engine.initial_position()
    for notation in ("c3-d4", "b6-a5", "d2-c3", "f6-e5"):
        move = next(m for m in engine.legal_moves(position) if m.notation() == notation)
        position = engine.apply_move(position, move)
    session = GameSession(
        RUSSIAN, initial_position=engine.initial_position(),
        mode="ai", ai_level=6, human_color=WHITE,
    )
    for notation in ("c3-d4", "b6-a5", "d2-c3", "f6-e5"):
        move = next(m for m in session.legal_moves() if m.notation() == notation)
        session.apply_move(move)
    session.clocks[WHITE] = 74.0
    session.clocks[BLACK] = 68.0
    return session


def _editor_board() -> Board:
    pieces = {
        parse_square("c3"): Piece(WHITE, True),
        parse_square("a3"): Piece(WHITE),
        parse_square("e3"): Piece(WHITE),
        parse_square("f6"): Piece(BLACK, True),
        parse_square("b6"): Piece(BLACK),
        parse_square("d6"): Piece(BLACK),
    }
    return Board.from_pieces(pieces)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="shashki-shots-") as temp_dir:
        app = App(
            data_dir=Path(temp_dir),
            settings=AppSettings(theme="dark", animations=False, ai_level=6),
            size=(1280, 840),
        )
        app.mouse_pos = (-1, -1)
        _save(app, "menu_dark.png")

        app.show_difficulty()
        app.mouse_pos = (-1, -1)
        _save(app, "difficulty_dark.png")

        session = _demo_game_session()
        app._set_scene(GameScene(session))
        scene = app.scene
        assert isinstance(scene, GameScene)
        scene.selected = parse_square("d4")
        scene._selection_moves = [
            m for m in scene._legal_all if m.start == scene.selected
        ]
        app.mouse_pos = (-1, -1)
        _save(app, "game_dark.png")

        app.open_editor(board=_editor_board(), turn=BLACK, variant_key="russian")
        app.mouse_pos = (-1, -1)
        _save(app, "editor_dark.png")

        app.show_menu()
        app.update_setting("theme", "light")
        app.mouse_pos = (-1, -1)
        _save(app, "menu_light.png")
        app.shutdown()


if __name__ == "__main__":
    main()
