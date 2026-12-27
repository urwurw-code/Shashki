"""Сгенерировать иллюстрации для README в headless-режиме Pygame.

Запуск: ``python tools/screenshots.py``. Изображения сохраняются в
``docs/screenshots``; пользовательские данные проекта не затрагиваются.
"""

from __future__ import annotations

import os
import socket
import sys
import tempfile
import time
from pathlib import Path

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame as pg

from checkers.ai import explain_move
from checkers.config import AppSettings
from checkers.engine import (
    BLACK,
    PODAVKI,
    RUSSIAN,
    WHITE,
    Board,
    Piece,
    RuleEngine,
    parse_square,
)
from checkers.game import GameSession, PlayerInfo
from checkers.network import NetworkNode
from checkers.ui.app import App
from checkers.ui.game_screen import GameScene
from checkers.ui.modals import HintModal
from checkers.ui.settings_modal import SettingsModal
from checkers.ui.theme_editor import ThemeEditorModal
from checkers.ai.hint import HintEngine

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


def _demo_podavki_session() -> GameSession:
    """Партия в поддавки с именами игроков для иллюстрации."""

    session = GameSession(
        PODAVKI, mode="pvp",
        players={
            WHITE: PlayerInfo("Аня", "human"),
            BLACK: PlayerInfo("Боря", "human"),
        },
        human_color=WHITE,
    )
    session.apply_move(session.legal_moves()[0])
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


def _free_port(kind: int) -> int:
    sock = socket.socket(socket.AF_INET, kind)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _network_screenshots(data_dir: Path) -> None:
    """Снимки лобби и сетевой партии с чатом (loopback, без внешней сети)."""

    udp_a, udp_b = _free_port(socket.SOCK_DGRAM), _free_port(socket.SOCK_DGRAM)
    tcp_a, tcp_b = _free_port(socket.SOCK_STREAM), _free_port(socket.SOCK_STREAM)
    node_a = NetworkNode(
        name="PC-Alice", discovery_port=udp_a,
        discovery_targets=[("127.0.0.1", udp_b)], tcp_ports=(tcp_a,),
        announce_interval=0.08, peer_timeout=2.0,
    )
    node_b = NetworkNode(
        name="PC-Bob", discovery_port=udp_b,
        discovery_targets=[("127.0.0.1", udp_a)], tcp_ports=(tcp_b,),
        announce_interval=0.08, peer_timeout=2.0,
    )
    app = App(
        data_dir=data_dir,
        settings=AppSettings(theme="dark", animations=False, ai_level=6, sound=False),
        size=(1280, 840), network_node=node_a,
    )
    node_b.start()
    try:
        app.show_network()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not node_a.peers():
            app.update(0.016)
            time.sleep(0.01)
        app.mouse_pos = (-1, -1)
        _save(app, "network_dark.png")

        setup_scene = app._make_network_game_scene({
            "session_id": 0, "peer_name": "PC-Bob",
            "address": "192.168.1.42",
            "rules": ("russian", "russian_strict", "brazilian", "english", "podavki"),
            "initiator": True,
        })
        setup_scene.phase = "setup"
        setup_scene.chosen_variant = "podavki"
        setup_scene.chosen_color = "random"
        app._set_scene(setup_scene)
        app.mouse_pos = (-1, -1)
        _save(app, "network_setup_dark.png")

        scene = app._make_network_game_scene({
            "session_id": 1, "peer_name": "PC-Bob",
            "address": "192.168.1.42",
            "rules": ("russian", "russian_strict", "brazilian", "english", "podavki"),
            "initiator": True,
        })
        app._set_scene(scene)
        scene._begin_game(app, "russian", "white")
        # Наполняем чат для иллюстрации; по сети ничего не отправляется.
        scene.chat.send_local("Привет! Красивая партия получается.")
        scene.chat.receive("PC-Bob", "Согласен! Продолжаем игру.", ts=time.time())
        scene.chat.mark_read()
        scene.chat_open = True
        scene._chat_needs_scroll = True
        scene._last_ping_sent = time.monotonic() + 100.0
        scene._last_peer_activity = time.monotonic()
        app.mouse_pos = (-1, -1)
        _save(app, "network_game_dark.png")
        app.show_menu()
    finally:
        app.shutdown()
        node_b.stop()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="shashki-shots-") as temp_dir:
        app = App(
            data_dir=Path(temp_dir),
            settings=AppSettings(theme="dark", animations=False, ai_level=6, sound=False),
            size=(1280, 840),
            enable_network=False,
        )
        app.mouse_pos = (-1, -1)
        _save(app, "menu_dark.png")

        app.open_modal(SettingsModal())
        app.mouse_pos = (-1, -1)
        _save(app, "settings_dark.png")
        for tab, filename in (
            ("themes", "settings_themes_dark.png"),
            ("layout", "settings_layout_dark.png"),
            ("pieces", "settings_pieces_dark.png"),
            ("hint", "settings_hint_dark.png"),
        ):
            app.modal.tab = tab
            app.mouse_pos = (-1, -1)
            _save(app, filename)
        app.close_modal()

        app.open_modal(ThemeEditorModal(app))
        app.mouse_pos = (-1, -1)
        _save(app, "theme_editor_dark.png")
        app.modal.close(app)
        app.close_modal()

        app.prepare_ai_game(6, "podavki")
        app.mouse_pos = (-1, -1)
        _save(app, "side_choice_dark.png")

        app.prepare_pvp("podavki")
        if app.scene is not None and hasattr(app.scene, "field_values"):
            app.scene.field_values = ["Аня", "Боря"]
        app.mouse_pos = (-1, -1)
        _save(app, "side_choice_pvp_dark.png")
        app.update_setting("variant", "russian")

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

        # Умная подсказка и стрелка по доске.
        scene._clear_selection()
        hint_result = HintEngine(scene.session.variant).suggest(
            scene.session.position, 0.6
        )
        scene.hint_move = hint_result.move
        scene.hint_result = hint_result
        app.open_modal(HintModal(
            hint_result.notation, hint_result.explanation, result=hint_result
        ))
        app.mouse_pos = (-1, -1)
        _save(app, "hint_dark.png")
        app.close_modal()

        app._set_scene(GameScene(_demo_podavki_session()))
        app.mouse_pos = (-1, -1)
        _save(app, "game_podavki_dark.png")

        app.open_save_dialog()
        app.mouse_pos = (-1, -1)
        _save(app, "save_dialog_dark.png")
        app.close_modal()

        app.open_editor(board=_editor_board(), turn=BLACK, variant_key="russian")
        app.mouse_pos = (-1, -1)
        _save(app, "editor_dark.png")

        app.show_tutorial()
        app.mouse_pos = (-1, -1)
        _save(app, "tutorial_dark.png")

        app.start_tutorial_lesson(2)
        assert app.scene is not None
        app.scene._show_hint(app)
        app.mouse_pos = (-1, -1)
        _save(app, "lesson_dark.png")

        app.show_menu()
        app.update_setting("theme", "light")
        app.mouse_pos = (-1, -1)
        _save(app, "menu_light.png")
        app.shutdown()
        with tempfile.TemporaryDirectory(prefix="shashki-welcome-") as welcome_dir:
            welcome_app = App(
                data_dir=Path(welcome_dir), settings=None,
                size=(1280, 840), enable_network=False,
            )
            welcome_app.mouse_pos = (-1, -1)
            _save(welcome_app, "welcome_dark.png")
            welcome_app.shutdown()
        _network_screenshots(Path(temp_dir) / "network-shots")


if __name__ == "__main__":
    main()
