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

from checkers import storage
from checkers.config import AppSettings
from checkers.engine import BLACK, WHITE
from checkers.game import GameSession, SideSwitchEntry
from checkers.ai.hint import HintResult
from checkers.network import NetworkNode
from checkers.tutorial import LESSONS
from checkers.ui.app import App
from checkers.ui.analysis import AnalysisScene
from checkers.ui.file_dialogs import LoadGameModal, ResumeGameModal, SaveGameDialog
from checkers.ui.game_screen import GameScene
from checkers.ui.menu import MenuScene
from checkers.ui.modals import (
    ConfirmModal, GameMenuModal, HintModal, ResultModal, RulesModal,
)
from checkers.ui.side_choice import SideChoiceScene
from checkers.ui.welcome import WelcomeScene
from checkers.ui.settings_modal import SettingsModal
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
        # В каталоге 13 уроков; из-за прокрутки в кадре видны не все карточки.
        assert len(lesson_actions) >= 5
        assert len(LESSONS) == 13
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
        assert "side:white" in {action for _, action in app.scene.hits}
        rig.click("side:white")
        scene = app.scene
        assert app.settings.trainer is True
        # Обычный ход: «Тренер» показывает оценку в тосте.
        scene._human_play(scene.session.legal_moves()[0], app)
        assert app._toast_text.startswith("Тренер: ")
        # Подсказка: подменяем асинхронный сервис, чтобы тест был детерминированным.
        calls = []

        def fake_request(position, variant_key, *, time_budget, on_result, on_error, max_depth=None):
            move = scene.session.legal_moves()[0]
            calls.append((variant_key, time_budget, position))
            on_result(HintResult(
                move=move, eval=0.35, depth=8, nodes=1234, elapsed=0.1,
                score_cp=35,
                explanation=f"Рекомендуемый ход: {move.notation()}. Оценка: +0.35 (в вашу пользу).",
            ))

        app.hint_service.request = fake_request
        rig.frame()
        assert "hint" in {action for _, action in app.scene.hits}
        rig.click("hint", frame=False)
        assert isinstance(app.modal, HintModal)
        assert calls and abs(calls[0][1] - app.settings.hint_time_budget) < 1e-6
        assert scene.hint_move is not None
        assert app.modal.notation == scene.hint_move.notation()
        assert "Рекомендуемый" in app.modal.explanation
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
        assert len(variant_hits) == 5
        assert "settings.toggle:trainer" in {a for _, a in app.modal.hits}
        assert "settings.toggle:auto_save_on_exit" in {a for _, a in app.modal.hits}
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
        assert len(difficulty_variants) == 5
        app.open_editor()
        rig.frame()
        editor_hits = {a: r for r, a in app.scene.hits}
        assert "variant:russian_strict" in editor_hits
        assert len([a for a in editor_hits if a.startswith("variant:")]) == 5
        first = editor_hits["variant:russian"]
        second = editor_hits["variant:russian_strict"]
        third = editor_hits["variant:brazilian"]
        fourth = editor_hits["variant:english"]
        fifth = editor_hits["variant:podavki"]
        assert first.y == second.y == third.y
        assert fourth.y == fifth.y and fourth.y > first.y
        assert first.x == fourth.x and second.x == fifth.x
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
        logs = list((app.data_dir / "logs").glob("network_desync_*.json"))
        assert len(logs) == 1
        data = json.loads(logs[0].read_text(encoding="utf-8"))
        assert data["reason"] and data["position_hash"] and data["ply"] == 0
    finally:
        rig.close()


# ---------------------------------------------------------------------- выбор стороны, имена, автосохранение
def test_ai_side_choice_random_and_pause_menu_switch(tmp_path, monkeypatch):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        monkeypatch.setattr(
            "checkers.ui.side_choice.resolve_side_option",
            lambda option: WHITE if option == "random" else option,
        )
        app.prepare_ai_game(4, "russian")
        rig.frame()
        assert isinstance(app.scene, SideChoiceScene)
        actions = {act for _, act in app.scene.hits}
        assert {"side:white", "side:black", "side:random"} <= actions
        rig.click("side:random", frame=False)
        rig.frame()
        scene = app.scene
        assert isinstance(scene, GameScene)
        assert scene.session.human_color == WHITE
        assert app.settings.default_side == "random"
        assert scene.session.players[WHITE].kind == "human"
        assert scene.session.players[BLACK].kind == "ai"

        assert "pause" in {act for _, act in scene.hits}
        rig.click("pause")
        assert isinstance(app.modal, GameMenuModal)
        assert "pause.side" in {act for _, act in app.modal.hits}
        rig.click("pause.side")
        assert app.modal is None
        scene = app.scene
        assert scene.session.human_color == BLACK
        assert scene.session.players[BLACK].kind == "human"
        assert scene.session.players[WHITE].kind == "ai"
        assert any(isinstance(e, SideSwitchEntry) for e in scene.session.timeline)
        assert app._toast_text == "Стороны изменены. Теперь вы играете чёрными."
        assert app.autosave_path.exists()
        # После смены стороны ИИ (белые) получает очередь и ходит сам —
        # либо ещё думает, либо уже сделал ход.
        assert scene.session.is_ai_turn or any(e.by_ai for e in scene.session.history)
        scene._undo(app)
        assert scene.session.human_color == WHITE
        assert not any(isinstance(e, SideSwitchEntry) for e in scene.session.timeline)
        assert app.modal is None
    finally:
        rig.close()


def test_pvp_side_choice_names_and_switch_with_undo(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        app.prepare_pvp("russian")
        rig.frame()
        assert isinstance(app.scene, SideChoiceScene)
        app.scene.field_values = ["Аня", "Боря"]
        rig.click("side:black")
        scene = app.scene
        assert isinstance(scene, GameScene)
        assert scene.session.human_color == BLACK
        assert scene.session.players[BLACK].name == "Аня"
        assert scene.session.players[WHITE].name == "Боря"
        assert scene.session.turn == WHITE
        turn_before = scene.session.turn
        rig.click("pause")
        assert isinstance(app.modal, GameMenuModal)
        rig.click("pause.side")
        assert scene.session.turn == turn_before  # активный ход сохраняется
        assert scene.session.players[WHITE].name == "Аня"
        assert scene.session.players[BLACK].name == "Боря"
        assert scene.session.human_color == WHITE
        assert app._toast_text == (
            "Стороны изменены. Теперь Аня играет белыми, Боря — чёрными."
        )
        scene._undo(app)
        assert scene.session.players[BLACK].name == "Аня"
        assert scene.session.players[WHITE].name == "Боря"
        assert scene.session.human_color == BLACK
        assert app._toast_text == "Смена стороны отменена."
    finally:
        rig.close()


def test_first_run_welcome_and_name_settings(tmp_path):
    data = tmp_path / "welcome"
    app = App(
        data_dir=data, settings=None, size=(900, 620), enable_network=False
    )
    try:
        app.update(0.016)
        app.render_frame(flip=False)
        assert isinstance(app.scene, WelcomeScene)
        assert {act for _, act in app.scene.hits} >= {"name", "start", "skip"}
        app.process_event(pg.event.Event(pg.TEXTINPUT, {"text": "  Новичок   42 "}))
        app.process_event(pg.event.Event(
            pg.KEYDOWN, {"key": pg.K_RETURN, "mod": 0, "unicode": ""}
        ))
        app.update(0.016)
        assert isinstance(app.scene, MenuScene)
        assert app.settings.player_name == "Новичок 42"
        assert app.settings.network.player_name == "Новичок 42"
        raw = json.loads(app.settings_path.read_text(encoding="utf-8"))
        assert raw["player_name"] == "Новичок 42"
        assert raw["default_side"] == "white" and raw["default_ruleset"] == "russian"
        assert app.autosave_path.parent.is_dir()
        assert app.position_path.parent.is_dir()
        rig = Rig(tmp_path / "settings")
        try:
            rig.click("settings")
            modal = rig.app.modal
            assert isinstance(modal, SettingsModal)
            modal.name_text = ""
            rig.click("settings.name.focus")
            rig.text("  Иван   Петров ")
            rig.click("settings.name.save")
            assert rig.app.settings.player_name == "Иван Петров"
            assert rig.app.settings.network.player_name == "Иван Петров"
            assert modal.name_error == ""
            modal.name_text = "<Иван>"
            rig.click("settings.name.save")
            assert modal.name_error
            assert rig.app.settings.player_name == "Иван Петров"
            rig.click("settings.toggle:auto_save_on_exit")
            assert rig.app.settings.auto_save_on_exit is False
            rig.app.flush_settings()
            saved = json.loads(rig.app.settings_path.read_text(encoding="utf-8"))
            assert saved["player_name"] == "Иван Петров"
            assert saved["auto_save_on_exit"] is False
            assert saved["network"]["player_name"] == "Иван Петров"
        finally:
            rig.close()
    finally:
        app.shutdown()


def test_autosave_resume_manual_save_and_analysis(tmp_path):
    data = tmp_path / "data"
    app = App(
        data_dir=data,
        settings=AppSettings(animations=False, theme="dark", sound=False),
        size=(900, 620), enable_network=False,
    )
    try:
        app.start_pvp("russian", human_color=WHITE, white_name="Аня", black_name="Боря")
        app.update(0.016)
        app.render_frame(flip=False)
        scene = app.scene
        scene._human_play(scene.session.legal_moves()[0], app)
        app.update(0.016)
        assert app.autosave_path.exists()
        assert not app.last_finished_path.exists()
        history_notations = [e.notation for e in scene.session.history]
    finally:
        app.shutdown()

    app2 = App(data_dir=data, settings=None, size=(900, 620), enable_network=False)
    try:
        app2.update(0.016)
        app2.render_frame(flip=False)
        assert isinstance(app2.modal, ResumeGameModal)
        assert {"resume.continue", "resume.new", "resume.delete"} <= {
            act for _, act in app2.modal.hits
        }
        app2.modal.on_action("resume.continue", app2)
        app2.update(0.016)
        app2.render_frame(flip=False)
        restored = app2.scene
        assert isinstance(restored, GameScene)
        assert [e.notation for e in restored.session.history] == history_notations
        assert restored.session.players[WHITE].name == "Аня"
        assert restored.session.players[BLACK].name == "Боря"

        app2.open_save_dialog()
        app2.update(0.016)
        app2.render_frame(flip=False)
        modal = app2.modal
        assert isinstance(modal, SaveGameDialog)
        assert modal.folder == "saves" and modal.filename.startswith("party_")
        modal.filename = "party_ui.json"
        modal._submit(app2)
        app2.update(0.016)
        assert app2.modal is None
        assert (data / "saves" / "party_ui.json").is_file()
        assert "Партия сохранена: saves/party_ui.json" in app2._toast_text

        app2.open_load_dialog()
        app2.update(0.016)
        app2.render_frame(flip=False)
        load_modal = app2.modal
        assert isinstance(load_modal, LoadGameModal)
        assert {"load.continue", "load.analysis"} <= {act for _, act in load_modal.hits}
        load_modal.on_action("load.analysis", app2)
        app2.update(0.016)
        app2.render_frame(flip=False)
        analysis = app2.scene
        assert isinstance(analysis, AnalysisScene)
        assert analysis.index == analysis.total == len(restored.session.timeline)
        analysis.on_action("analysis.start", app2)
        app2.update(0.016)
        app2.render_frame(flip=False)
        assert analysis.index == 0
        assert analysis.view.position == restored.session.initial_position
        analysis.on_action("analysis.next", app2)
        app2.update(0.016)
        app2.render_frame(flip=False)
        assert analysis.index == 1
        assert analysis.view.position == restored.session.position
    finally:
        app2.shutdown()


def test_resign_archives_autosave_to_last_finished(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        app.start_pvp("russian")
        rig.frame()
        scene = app.scene
        scene._human_play(scene.session.legal_moves()[0], app)
        assert app.autosave_path.exists()
        rig.click("resign")
        assert isinstance(app.modal, ConfirmModal)
        rig.click("confirm")
        assert isinstance(app.modal, ResultModal)
        assert app.scene.session.is_resigned
        assert app.last_finished_path.exists()
        assert not app.autosave_path.exists()
    finally:
        rig.close()


def _connected_ui_pair(tmp_path):
    node_a, node_b = _network_nodes()
    a = Rig(tmp_path / "a", network_node=node_a)
    b = Rig(tmp_path / "b", network_node=node_b)
    a.app.show_network()
    b.app.show_network()
    assert _pump([a, b], lambda: bool(node_a.peers()) and bool(node_b.peers()))
    a.frame()
    a.click("manual.focus", frame=False)
    a.text(f"127.0.0.1:{node_b.server_port}")
    a.key(pg.K_RETURN)
    assert _pump([a, b], lambda: isinstance(b.app.modal, IncomingConnectionModal))
    b.app.render_frame(flip=False)
    b.app.modal.on_action("confirm", b.app)
    assert _pump(
        [a, b],
        lambda: isinstance(a.app.scene, NetworkGameScene)
        and isinstance(b.app.scene, NetworkGameScene),
    )
    return a, b, node_a, node_b


def test_network_side_random_draw_shown_to_both(tmp_path, monkeypatch):
    a, b, _na, _nb = _connected_ui_pair(tmp_path)
    try:
        scene_a, scene_b = a.app.scene, b.app.scene
        assert scene_a.initiator is True and scene_b.initiator is False
        monkeypatch.setattr(
            "checkers.ui.network_screens.random.choice",
            lambda sequence: WHITE,
        )
        scene_a.on_action("setup.color:random", a.app)
        assert scene_a.chosen_color == "random"
        scene_a.on_action("setup.propose", a.app)
        assert _pump([a, b], lambda: scene_b.phase == "confirm_start")
        assert scene_b.pending_request == ("russian", "random")
        b.app.render_frame(flip=False)
        assert "confirm.swap" not in {act for _, act in scene_b.hits}
        scene_b.on_action("confirm.accept", b.app)
        assert _pump(
            [a, b], lambda: scene_a.phase == "playing" and scene_b.phase == "playing"
        )
        assert scene_a.local_color == WHITE
        assert scene_b.local_color == BLACK
        assert scene_a.session.human_color == WHITE
        assert scene_b.session.human_color == BLACK
        assert a.app.settings.default_side == "random"
    finally:
        a.close()
        b.close()


def test_network_second_player_can_choose_opposite_side(tmp_path):
    a, b, _na, _nb = _connected_ui_pair(tmp_path)
    try:
        scene_a, scene_b = a.app.scene, b.app.scene
        scene_a.on_action("setup.color:white", a.app)
        scene_a.on_action("setup.propose", a.app)
        assert _pump([a, b], lambda: scene_b.phase == "confirm_start")
        b.app.render_frame(flip=False)
        assert "confirm.swap" in {act for _, act in scene_b.hits}
        scene_b.on_action("confirm.swap", b.app)
        assert _pump(
            [a, b], lambda: scene_a.phase == "playing" and scene_b.phase == "playing"
        )
        # Инициатор предложил белые, второй выбрал противоположную — поменялись.
        assert scene_a.local_color == BLACK
        assert scene_b.local_color == WHITE
        assert scene_a.session.players[WHITE].name == "PC-Bob"
        assert scene_b.session.players[WHITE].name == "PC-Bob"
    finally:
        a.close()
        b.close()
