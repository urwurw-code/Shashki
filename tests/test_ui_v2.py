"""Headless-тесты новых экранов версии 2.0: обучение, подсказки и сеть."""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame as pg

from checkers.config import AppSettings
from checkers.network import NetworkNode
from checkers.ui.app import App
from checkers.ui.modals import ConfirmModal, HintModal, RulesModal, SettingsModal
from checkers.ui.network_screens import (
    IncomingConnectionModal,
    InviteModal,
    NetworkGameScene,
    NetworkScene,
)
from checkers.ui.tutorial import TutorialLessonScene, TutorialScene


def _free_port(kind: int) -> int:
    sock = socket.socket(socket.AF_INET, kind)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


class Rig:
    """Приложение с headless-окном и кликами по зарегистрированным областям."""

    def __init__(self, tmp_path: Path, *, network_node=None, **settings_kwargs):
        kwargs = {"animations": False, "theme": "dark", "sound": False}
        kwargs.update(settings_kwargs)
        if network_node is None:
            self.app = App(
                data_dir=tmp_path / "ui-data",
                settings=AppSettings(**kwargs),
                size=(900, 620),
                enable_network=False,
            )
        else:
            self.app = App(
                data_dir=tmp_path / "ui-data",
                settings=AppSettings(**kwargs),
                size=(900, 620),
                network_node=network_node,
            )
        self.frame()

    def frame(self, count: int = 1, *, draw: bool = True, dt: float = 0.016) -> None:
        for _ in range(count):
            self.app.update(dt)
            if draw:
                self.app.render_frame(flip=False)

    def target(self):
        return self.app.modal if self.app.modal is not None else self.app.scene

    def rect(self, action: str) -> pg.Rect:
        for rect, registered in reversed(self.target().hits):
            if registered == action:
                return rect
        raise AssertionError(
            f"Нет действия {action!r}; есть {[a for _, a in self.target().hits]}"
        )

    def click(self, action: str, *, frame: bool = True) -> None:
        rect = self.rect(action)
        for event in (
            pg.event.Event(pg.MOUSEMOTION, {"pos": rect.center, "rel": (1, 0), "buttons": (0, 0, 0)}),
            pg.event.Event(pg.MOUSEBUTTONDOWN, {"pos": rect.center, "button": 1}),
            pg.event.Event(pg.MOUSEBUTTONUP, {"pos": rect.center, "button": 1}),
        ):
            self.app.process_event(event)
        if frame:
            self.frame()

    def text(self, value: str) -> None:
        self.app.process_event(pg.event.Event(pg.TEXTINPUT, {"text": value}))

    def key(self, key: int, mod: int = 0) -> None:
        self.app.process_event(
            pg.event.Event(pg.KEYDOWN, {"key": key, "mod": mod, "unicode": ""})
        )

    def close(self) -> None:
        self.app.shutdown()


def _pump(rigs: list[Rig], predicate=None, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for rig in rigs:
            rig.app.update(0.016)
        if predicate is not None and predicate():
            return True
        time.sleep(0.008)
    for rig in rigs:
        rig.app.update(0.016)
    return bool(predicate is not None and predicate())


def _network_nodes():
    udp_a, udp_b = _free_port(socket.SOCK_DGRAM), _free_port(socket.SOCK_DGRAM)
    tcp_a, tcp_b = _free_port(socket.SOCK_STREAM), _free_port(socket.SOCK_STREAM)
    a = NetworkNode(
        name="PC-Alice", discovery_port=udp_a,
        discovery_targets=[("127.0.0.1", udp_b)], tcp_ports=(tcp_a,),
        announce_interval=0.08, peer_timeout=2.0,
    )
    b = NetworkNode(
        name="PC-Bob", discovery_port=udp_b,
        discovery_targets=[("127.0.0.1", udp_a)], tcp_ports=(tcp_b,),
        announce_interval=0.08, peer_timeout=2.0,
    )
    return a, b


# ---------------------------------------------------------------------- обучение
def test_tutorial_ui_flow_hint_and_progress(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        menu_actions = {action for _, action in app.scene.hits}
        assert {"tutorial", "network"} <= menu_actions
        rig.click("tutorial")
        assert isinstance(app.scene, TutorialScene)
        lesson_actions = [action for _, action in app.scene.hits if action.startswith("lesson:")]
        assert len(lesson_actions) == 10
        rig.click("lesson:0")
        assert isinstance(app.scene, TutorialLessonScene)
        scene = app.scene
        # Автоподсказка после простоя.
        scene.idle_started -= scene.AUTO_HINT_DELAY + 1.0
        rig.frame(draw=False)
        assert scene.hint_path is not None
        assert any(kind == "hint" for kind, _text in scene.feed)
        assert scene.session.hint_path() == scene.hint_path
        # Кнопка подсказки не дублирует текст в том же шаге.
        rig.frame()
        assert "hint" in {action for _, action in app.scene.hits}
        rig.click("hint")
        assert sum(1 for kind, _ in scene.feed if kind == "hint") == 1
        # Показать решение: урок проходит автоматически.
        rig.frame()
        rig.click("show_solution", frame=False)
        for _ in range(80):
            app.update(0.016)
            if scene.lesson_complete:
                break
        assert scene.lesson_complete
        assert app.tutorial_progress.is_completed("board_notation")
        saved = app.tutorial_progress_path.read_text(encoding="utf-8")
        assert "board_notation" in saved
        # Кнопка «Следующий урок» завершённого урока ведёт к шагу 1 следующего.
        app.render_frame(flip=False)
        assert "next" in {a for _, a in app.scene.hits}
        rig.click("next")
        assert isinstance(app.scene, TutorialLessonScene)
        assert app.scene.lesson_index == 1
        # В каталоге первый непройденный урок — второй, прогресс виден.
        app.show_tutorial()
        rig.frame()
        assert app.tutorial_next_index() == 1
        assert "continue" in {a for _, a in app.scene.hits}
        rig.click("continue")
        assert app.scene.lesson_index == 1
    finally:
        rig.close()


# ---------------------------------------------------------------------- подсказки и тренер
def test_game_hint_modal_and_trainer_toast(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        rig.click("pvp")
        scene = app.scene
        assert app.settings.trainer is True
        # Обычный ход: «Тренер» показывает оценку в тосте.
        scene._human_play(scene.session.legal_moves()[0], app)
        assert app._toast_text.startswith("Тренер: ")
        # Подсказка: подменяем асинхронный сервис, чтобы тест был детерминированным.
        calls = []

        def fake_request(position, variant_key, level, *, on_result, on_error, time_limit=0.0):
            calls.append((variant_key, level, position))
            on_result(scene.session.legal_moves()[0])

        app.ai_service.request = fake_request
        rig.frame()
        assert "hint" in {action for _, action in app.scene.hits}
        rig.click("hint", frame=False)
        assert isinstance(app.modal, HintModal)
        assert calls and calls[0][1] == 8
        assert scene.hint_move is not None
        assert app.modal.notation == scene.hint_move.notation()
        assert "Рекомендую" in app.modal.explanation
        rig.frame()  # рисуем окно подсказки и стрелку — не должно быть исключений
        app.modal.on_action("close", app)
        assert app.modal is None
        rig.frame()
        # После хода подсказка сбрасывается.
        scene._human_play(scene.session.legal_moves()[0], app)
        assert scene.hint_move is None
        # Отключаем тренера — новых оценок быть не должно.
        app.update_setting("trainer", False)
        assert app.settings.trainer is False
        app._toast_text = ""
        scene._human_play(scene.session.legal_moves()[0], app)
        assert not app._toast_text.startswith("Тренер: ")
    finally:
        rig.close()


# ---------------------------------------------------------------------- четыре варианта
def test_four_variants_in_settings_difficulty_editor_and_rules(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        rig.click("settings")
        assert isinstance(app.modal, SettingsModal)
        variant_hits = [a for _, a in app.modal.hits if a.startswith("settings.variant:")]
        assert len(variant_hits) == 4
        assert "settings.toggle:trainer" in {a for _, a in app.modal.hits}
        rig.click("settings.toggle:trainer")
        assert app.settings.trainer is False
        rig.click("close")
        assert app.modal is None
        rig.frame()
        rig.click("rules")
        assert isinstance(app.modal, RulesModal)
        assert "tab:russian_strict" in {a for _, a in app.modal.hits}
        rig.click("tab:russian_strict")
        assert app.modal.tab == "russian_strict"
        rig.frame()
        app.modal.on_action("close", app)
        if app.modal is not None:  # у RulesModal может не быть действия close
            app.modal = None
        app.show_difficulty()
        rig.frame()
        difficulty_variants = [a for _, a in app.scene.hits if a.startswith("variant:")]
        assert len(difficulty_variants) == 4
        app.open_editor()
        rig.frame()
        editor_hits = {a: r for r, a in app.scene.hits}
        assert "variant:russian_strict" in editor_hits
        assert len([a for a in editor_hits if a.startswith("variant:")]) == 4
        first = editor_hits["variant:russian"]
        second = editor_hits["variant:russian_strict"]
        third = editor_hits["variant:brazilian"]
        fourth = editor_hits["variant:english"]
        assert first.y == second.y and third.y == fourth.y and third.y > first.y
        assert first.x == third.x and second.x == fourth.x
    finally:
        rig.close()


# ---------------------------------------------------------------------- сеть: подключение, партия, чат, офлайн
def test_network_ui_connect_play_chat_and_continue_offline(tmp_path):
    node_a, node_b = _network_nodes()
    a = Rig(tmp_path / "a", network_node=node_a)
    b = Rig(tmp_path / "b", network_node=node_b)
    try:
        a.app.show_network()
        b.app.show_network()
        assert _pump([a, b], lambda: bool(node_a.peers()) and bool(node_b.peers()))
        a.frame()
        lobby_actions = {act for _, act in a.app.scene.hits}
        assert {"refresh", "manual.focus", "connect", "invite"} <= lobby_actions
        assert isinstance(b.app.scene, NetworkScene)

        # Ручной ввод IP: клик по полю, TEXTINPUT и Enter.
        a.click("manual.focus", frame=False)
        assert a.app.scene.input_focused
        manual = f"127.0.0.1:{node_b.server_port}"
        a.text(manual)
        assert a.app.scene.manual_text == manual
        a.key(pg.K_RETURN)
        assert _pump([a, b], lambda: isinstance(b.app.modal, IncomingConnectionModal))
        b.app.render_frame(flip=False)
        b.app.modal.on_action("confirm", b.app)
        assert _pump(
            [a, b],
            lambda: isinstance(a.app.scene, NetworkGameScene)
            and isinstance(b.app.scene, NetworkGameScene),
        )
        scene_a, scene_b = a.app.scene, b.app.scene
        assert scene_a.initiator is True and scene_b.initiator is False
        assert scene_a.phase == "setup" and scene_b.phase == "waiting_start"
        a.frame()
        assert "setup.propose" in {act for _, act in a.app.scene.hits}
        a.click("setup.color:black")
        assert scene_a.chosen_color == "black"
        a.click("setup.propose")
        assert _pump([a, b], lambda: scene_b.phase == "confirm_start")
        b.app.render_frame(flip=False)
        assert scene_b.pending_request == ("russian", "black")
        b.app.scene.on_action("confirm.accept", b.app)
        assert _pump([a, b], lambda: scene_a.phase == "playing" and scene_b.phase == "playing")
        assert scene_a.local_color == "black" and scene_b.local_color == "white"
        a.app.render_frame(flip=False)
        b.app.render_frame(flip=False)

        # Белые (B) ходят первыми. Ход применяется у обоих после move_ack.
        move_white = scene_b.session.legal_moves()[0]
        scene_b._choose_local_move(move_white, b.app)
        assert scene_b.pending_move is not None
        assert _pump(
            [a, b],
            lambda: len(scene_a.session.history) == 1
            and len(scene_b.session.history) == 1
            and scene_b.pending_move is None,
        )
        assert scene_a._position_hash() == scene_b._position_hash()
        assert scene_a.session.turn == "black"
        move_black = scene_a.session.legal_moves()[0]
        scene_a._choose_local_move(move_black, a.app)
        assert _pump(
            [a, b],
            lambda: len(scene_a.session.history) == 2
            and len(scene_b.session.history) == 2
            and scene_a.pending_move is None,
        )
        assert scene_a._position_hash() == scene_b._position_hash()

        # Чат: раскрыть, сфокусировать поле, напечатать и отправить Enter.
        b.app.render_frame(flip=False)
        b.click("chat.toggle")
        assert scene_b.chat_open
        b.app.render_frame(flip=False)
        b.click("chat.focus")
        assert scene_b.chat_focused
        b.text("Привет, Алиса!")
        assert scene_b.chat_input == "Привет, Алиса!"
        b.key(pg.K_RETURN)
        assert _pump(
            [a, b],
            lambda: scene_a.chat is not None and bool(scene_a.chat.messages),
        )
        assert scene_a.chat.messages[-1].text == "Привет, Алиса!"
        assert scene_a.chat.unread == 1 and not scene_a.chat_open
        a.app.render_frame(flip=False)
        a.click("chat.toggle")
        assert scene_a.chat_open and scene_a.chat.unread == 0
        a.app.render_frame(flip=False)
        a.click("chat.focus")
        a.text("Привет, Боб!")
        a.key(pg.K_RETURN)
        assert _pump([a, b], lambda: len(scene_b.chat.messages) == 2)
        assert scene_b.chat.messages[-1].text == "Привет, Боб!"
        a.app.render_frame(flip=False)

        # B покидает партию; A получает разрыв и продолжает локально.
        scene_b.on_action("back", b.app)
        assert isinstance(b.app.modal, ConfirmModal)
        b.app.modal.on_action("confirm", b.app)
        assert _pump(
            [a, b],
            lambda: isinstance(b.app.scene, NetworkScene)
            and isinstance(a.app.modal, ConfirmModal)
            and "Связь" in a.app.modal.title,
        )
        a.app.modal.on_action("confirm", a.app)
        _pump([a, b], timeout=0.15)
        assert a.app.modal is None
        assert scene_a.offline_mode and scene_a.phase == "playing"
        assert scene_a.online is False
        # Офлайн-ходы доступны без отправки по сети.
        history_before = len(scene_a.session.history)
        offline_move = scene_a.session.legal_moves()[0]
        scene_a._choose_local_move(offline_move, a.app)
        a.frame(draw=False)
        assert len(scene_a.session.history) == history_before + 1
        assert scene_a.phase == "playing"
        a.app.render_frame(flip=False)
    finally:
        a.close()
        b.close()


def test_network_ui_invitation_flow(tmp_path):
    node_a, node_b = _network_nodes()
    a = Rig(tmp_path / "a", network_node=node_a)
    b = Rig(tmp_path / "b", network_node=node_b)
    try:
        a.app.show_network()
        b.app.show_network()
        assert _pump([a, b], lambda: bool(node_a.peers()) and bool(node_b.peers()))
        a.frame()
        assert "invite" in {act for _, act in a.app.scene.hits}
        a.click("invite")
        assert _pump([a, b], lambda: isinstance(b.app.modal, InviteModal))
        b.app.render_frame(flip=False)
        b.app.modal.on_action("confirm", b.app)
        assert _pump(
            [a, b],
            lambda: isinstance(a.app.scene, NetworkGameScene)
            and isinstance(b.app.scene, NetworkGameScene),
        )
        # Пригласивший — инициатор партии: он выбирает правила и цвет.
        assert a.app.scene.initiator is True and a.app.scene.invited is True
        assert b.app.scene.initiator is False and b.app.scene.invited is False
        assert a.app.scene.phase == "setup" and b.app.scene.phase == "waiting_start"
    finally:
        a.close()
        b.close()


def test_network_desync_dialog_and_log(tmp_path):
    node = NetworkNode(
        name="PC-Test",
        discovery_port=_free_port(socket.SOCK_DGRAM),
        discovery_targets=[],
        tcp_ports=(_free_port(socket.SOCK_STREAM),),
        announce_interval=5.0,
    )
    rig = Rig(tmp_path, network_node=node)
    try:
        app = rig.app
        scene = app._make_network_game_scene({
            "session_id": 1, "peer_name": "PC-Bob", "address": "127.0.0.1",
            "rules": ("russian",), "initiator": True,
        })
        app._set_scene(scene)
        scene._begin_game(app, "russian", "white")
        # Совпадающий хэш при нулевом числе ходов не вызывает окна.
        scene._handle_sync({"type": "sync", "ply": 0, "hash": scene._position_hash()}, app)
        assert app.modal is None
        scene._handle_sync({"type": "sync", "ply": 0, "hash": "broken"}, app)
        assert isinstance(app.modal, ConfirmModal)
        assert app.modal.title == "Рассинхрон, партия прервана"
        rig.frame()
        app.modal.on_action("confirm", app)
        rig.frame(draw=False)
        assert isinstance(app.scene, NetworkScene)
        logs = list(app.data_dir.glob("network_desync_*.json"))
        assert len(logs) == 1
        data = json.loads(logs[0].read_text(encoding="utf-8"))
        assert data["reason"] and data["position_hash"] and data["ply"] == 0
    finally:
        rig.close()
