"""Headless-тесты интерфейса Pygame (фиктивный видеодрайвер)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

# Должно быть установлено до инициализации Pygame в этом процессе.
os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame as pg

from checkers import storage
from checkers.config import AppSettings
from checkers.engine import (
    BLACK,
    WHITE,
    Board,
    Piece,
    Position,
    parse_square,
)
from checkers.game import GameSession
from checkers.ui.app import App
from checkers.ui.editor import EditorScene
from checkers.ui.game_screen import GameScene
from checkers.ui.menu import DifficultyScene, MenuScene
from checkers.ui.side_choice import SideChoiceScene
from checkers.ui.modals import (
    ConfirmModal,
    ResultModal,
    RouteChoiceModal,
    RulesModal,
    SettingsModal,
)
from tests.conftest import pos


class UI:
    """Небольшая обёртка для кликов и кадров в тестах."""

    def __init__(self, tmp_path: Path, **settings_kwargs) -> None:
        kwargs = {"animations": False, "theme": "dark"}
        kwargs.update(settings_kwargs)
        self.app = App(
            data_dir=tmp_path / "ui-data",
            settings=AppSettings(**kwargs),
            size=(1280, 840),
            enable_network=False,
        )
        self.frame()

    def frame(self, dt: float = 0.016) -> None:
        self.app.update(dt)
        self.app.render_frame(flip=False)

    def _pos(self, event_pos) -> tuple[int, int]:
        return int(event_pos[0]), int(event_pos[1])

    def _send_mouse(self, pos: tuple[int, int], button: int = 1) -> None:
        self.app.process_event(
            pg.event.Event(
                pg.MOUSEMOTION, {"pos": pos, "rel": (1, 0), "buttons": (0, 0, 0)}
            )
        )
        self.app.process_event(
            pg.event.Event(pg.MOUSEBUTTONDOWN, {"pos": pos, "button": button})
        )
        self.app.process_event(
            pg.event.Event(pg.MOUSEBUTTONUP, {"pos": pos, "button": button})
        )

    def rect_for(self, action: str) -> pg.Rect:
        target = self.app.modal or self.app.scene
        for rect, act in reversed(target.hits):
            if act == action:
                return rect
        raise AssertionError(
            f"Нет кликабельного действия {action!r}; есть {[a for _, a in target.hits]}"
        )

    def click(self, action: str, *, frame: bool = True) -> None:
        rect = self.rect_for(action)
        self._send_mouse(rect.center)
        if frame:
            self.frame()

    def click_board(self, coord: tuple[int, int], *, button: int = 1) -> None:
        scene = self.app.scene
        assert scene is not None and scene._geometry is not None
        self._send_mouse(scene._geometry.center(coord), button)
        self.frame()

    def key(self, key: int) -> None:
        self.app.process_event(
            pg.event.Event(
                pg.KEYDOWN, {"key": key, "mod": 0, "unicode": "", "scancode": 0}
            )
        )
        self.frame()

    def wait(self, predicate, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.frame(0.02)
            if predicate():
                return
            time.sleep(0.008)
        self.frame(0.02)
        raise AssertionError("Условие не выполнилось за отведённое время")

    def close(self) -> None:
        self.app.shutdown()


@pytest.fixture
def ui_factory(tmp_path):
    created: list[UI] = []

    def make(**kwargs) -> UI:
        number = len(created)
        harness = UI(tmp_path / f"case-{number}", **kwargs)
        created.append(harness)
        return harness

    yield make
    for harness in created:
        harness.close()


def test_menu_to_ai_game_and_ai_reply(ui_factory):
    ui = ui_factory(ai_level=4)
    app = ui.app
    assert isinstance(app.scene, MenuScene)
    # Без сохранения кнопка загрузки недоступна.
    assert "load" not in [action for _, action in app.scene.hits]

    ui.click("ai")
    assert isinstance(app.scene, DifficultyScene)
    ui.click("level:6")
    assert app.scene.selected_level == 6
    assert app.settings.ai_level == 6
    ui.click("start")
    assert isinstance(app.scene, SideChoiceScene)
    ui.click("side:white")
    assert isinstance(app.scene, GameScene)
    scene = app.scene
    assert scene.session.mode == "ai"
    assert scene.session.ai_level == 6
    assert scene.session.human_color == WHITE
    assert scene.session.turn == WHITE

    ui.click_board(parse_square("c3"))
    assert scene.selected == parse_square("c3")
    assert {m.end for m in scene._selection_moves} == {
        parse_square("b4"),
        parse_square("d4"),
    }
    ui.click_board(parse_square("d4"))
    assert [entry.notation for entry in scene.session.history][:1] == ["c3-d4"]
    # Ход ИИ мог завершиться мгновенно или ещё в фоне — ждём его ответа.
    ui.wait(
        lambda: len(scene.session.history) == 2
        and scene.session.turn == WHITE
        and not scene.ai_thinking
        and scene.anim is None
    )
    assert [entry.notation for entry in scene.session.history][0] == "c3-d4"
    assert scene.session.history[1].by_ai is True
    assert scene.session.history[1].mover == BLACK
    assert scene.session.outcome is None
    # Кнопка отмены активна после ответа ИИ.
    assert "undo" in [action for _, action in scene.hits]
    ui.app.shutdown()
    # shutdown идемпотентен
    ui.app.shutdown()


def test_undo_cancels_thinking_ai_and_rolls_back_pair(ui_factory):
    ui = ui_factory(ai_level=10)
    app = ui.app
    # Позиция вне дебютной книги, чтобы поиск действительно шёл в фоне.
    app.start_ai_game(10, "russian", position=pos("Ka1", "Kh6", turn=WHITE))
    ui.frame()
    scene = app.scene
    assert isinstance(scene, GameScene)
    ui.click_board(parse_square("a1"))
    ui.click_board(parse_square("b2"))
    # Ход применён, ИИ запущен в фоне; кадр после клика ещё не получил ответ.
    assert len(scene.session.history) == 1
    assert scene.ai_thinking is True
    ui.click("undo")
    assert scene.session.history == []
    assert scene.session.turn == WHITE
    assert scene.ai_thinking is False
    assert scene.anim is None

    # Теперь даём ИИ ответить и отменяем пару ходов.
    ui.click_board(parse_square("a1"))
    ui.click_board(parse_square("b2"))
    ui.wait(
        lambda: len(scene.session.history) == 2
        and not scene.ai_thinking
        and scene.anim is None
    )
    assert scene.ai_thinking is False
    ui.click("undo")
    assert scene.session.history == []
    assert scene.session.turn == WHITE
    assert "undo" not in [action for _, action in scene.hits]


def test_save_load_new_game_resign_and_result_modal(ui_factory):
    ui = ui_factory(ai_level=1)
    app = ui.app
    app.start_ai_game(1)
    ui.frame()
    scene = app.scene
    ui.click_board(parse_square("c3"))
    ui.click_board(parse_square("d4"))
    ui.wait(
        lambda: len(scene.session.history) == 2
        and not scene.ai_thinking
        and scene.anim is None
    )
    saved_notations = [entry.notation for entry in scene.session.history]

    ui.click("save")
    from checkers.ui.file_dialogs import LoadGameModal, SaveGameDialog

    assert isinstance(app.modal, SaveGameDialog)
    ui.click("save.submit")
    assert app.modal is None
    assert storage.list_saved_games(app.data_dir)
    ui.click("new")
    assert isinstance(app.modal, ConfirmModal)
    ui.click("confirm")
    assert isinstance(app.scene, SideChoiceScene)
    ui.click("side:white")
    assert isinstance(app.scene, GameScene)
    assert app.modal is None
    assert app.scene.session.history == []

    ui.click("load")
    assert isinstance(app.modal, LoadGameModal)
    ui.click("load.continue")
    assert isinstance(app.scene, GameScene)
    assert [entry.notation for entry in app.scene.session.history] == saved_notations
    assert app.scene.session.history[1].mover == BLACK

    ui.click("resign")
    assert isinstance(app.modal, ConfirmModal)
    ui.click("confirm")
    assert isinstance(app.modal, ResultModal)
    assert app.scene.session.is_over
    assert app.scene.session.outcome is not None
    assert app.scene.session.outcome.reason == "resign"
    assert app.scene.session.outcome.winner == BLACK
    # После сдачи отмена недоступна.
    assert "undo" not in [action for _, action in app.scene.hits]

    ui.click("close")
    assert app.modal is None
    ui.click("menu")
    assert isinstance(app.scene, MenuScene)
    # Сохранение существует — кнопка загрузки теперь активна.
    ui.frame()
    assert "load" in [action for _, action in app.scene.hits]
    # Загрузка прямо из главного меню открывает сохранённую (ещё не завершённую)
    # партию — сдачу мы не сохраняли.
    ui.click("load")
    assert isinstance(app.modal, LoadGameModal)
    ui.click("load.continue")
    assert isinstance(app.scene, GameScene)
    assert [entry.notation for entry in app.scene.session.history] == saved_notations
    assert app.modal is None
    assert app.scene.session.outcome is None


def test_save_during_ai_thinking_resumes_after_load(ui_factory):
    ui = ui_factory(ai_level=10)
    app = ui.app
    # Вне дебютной книги: поиск идёт заметное время в фоне.
    initial = pos("Ka1", "Kh6", turn=WHITE)
    app.start_ai_game(10, "russian", position=initial)
    ui.frame()
    scene = app.scene
    ui.click_board(parse_square("a1"))
    ui.click_board(parse_square("b2"))
    assert len(scene.session.history) == 1
    assert scene.session.turn == BLACK
    assert scene.ai_thinking is True
    # Сохраняем именно состояние «ход сделан, ИИ ещё думает».
    ui.click("save")
    from checkers.ui.file_dialogs import SaveGameDialog

    assert isinstance(app.modal, SaveGameDialog)
    ui.click("save.submit")
    assert app.modal is None
    assert storage.list_saved_games(app.data_dir)
    app.load_saved_game(announce=False)
    restored = app.scene
    assert isinstance(restored, GameScene)
    assert restored is not scene
    assert [entry.notation for entry in restored.session.history] == ["a1-b2"]
    assert restored.session.turn == BLACK
    # После загрузки ИИ снова запускает расчёт и отвечает.
    ui.wait(
        lambda: len(restored.session.history) == 2
        and restored.session.turn == WHITE
        and not restored.ai_thinking
        and restored.anim is None
    )
    assert restored.session.history[1].mover == BLACK


def test_settings_modal_and_rules_modal(ui_factory):
    ui = ui_factory(animations=True)
    app = ui.app
    assert app.palette.name == "dark"
    ui.click("rules")
    assert isinstance(app.modal, RulesModal)
    assert app.modal.tab == "overview"
    ui.click("tab:brazilian")
    assert app.modal is not None and app.modal.tab == "brazilian"
    ui.click("close")
    assert app.modal is None

    ui.click("settings")
    assert isinstance(app.modal, SettingsModal)
    ui.click("settings.toggle:animations")
    assert app.settings.animations is False
    ui.click("settings.toggle:sound")
    assert app.settings.sound is False
    assert app.sound.enabled is False
    ui.click("settings.variant:english")
    assert app.settings.variant == "english"
    ui.click("settings.tab:themes")
    ui.click("settings.theme:light")
    assert app.settings.theme == "light"
    assert app.palette.name == "light"
    # Палитра применилась к текущему кадру без перезапуска.
    assert app.scene is not None
    ui.click("settings.theme:dark")
    assert app.palette.name == "dark"
    ui.click("close")
    assert app.modal is None
    app.flush_settings()
    saved = AppSettings().load(app.settings_path)
    assert saved.theme == "dark"
    assert saved.animations is False
    assert saved.sound is False
    assert saved.variant == "english"
    # Настройки переживают новый экземпляр приложения.
    ui.frame()
    assert isinstance(app.scene, MenuScene)


def test_editor_place_validate_save_load_and_start_pvp(ui_factory):
    ui = ui_factory()
    app = ui.app
    ui.click("editor")
    assert isinstance(app.scene, EditorScene)
    scene = app.scene
    assert scene.errors == []

    ui.click("editor.clear")
    assert scene.board == Board.empty()
    assert scene.errors
    assert "editor.start_pvp" not in [action for _, action in scene.hits]

    # Простая шашка на последней линии автоматически становится дамкой.
    ui.click("tool:w")
    ui.click_board(parse_square("b8"))
    assert scene.board.at(parse_square("b8")) == Piece(WHITE, True)

    ui.click("editor.clear")
    ui.click("tool:W")
    ui.click_board(parse_square("c3"))
    ui.click("tool:B")
    ui.click_board(parse_square("f6"))
    assert scene.board.at(parse_square("c3")) == Piece(WHITE, True)
    assert scene.board.at(parse_square("f6")) == Piece(BLACK, True)
    assert scene.errors == []
    assert "editor.start_pvp" in [action for _, action in scene.hits]

    # Сохранение и загрузка позиции редактора.
    ui.click("editor.save")
    assert app.position_path.exists()
    ui.click("editor.clear")
    assert scene.board == Board.empty()
    ui.click("editor.load")
    assert scene.board.at(parse_square("c3")) == Piece(WHITE, True)
    assert scene.board.at(parse_square("f6")) == Piece(BLACK, True)
    assert scene.errors == []

    # Запуск партии из произвольной позиции.
    ui.click("editor.start_pvp")
    assert isinstance(app.scene, SideChoiceScene)
    ui.click("side:white")
    assert isinstance(app.scene, GameScene)
    game = app.scene
    assert game.session.mode == "pvp"
    assert game.session.position.board.at(parse_square("c3")) == Piece(WHITE, True)
    assert game.session.turn == WHITE
    ui.click_board(parse_square("c3"))
    assert game.selected == parse_square("c3")
    assert {m.end for m in game._selection_moves} == {
        parse_square("g7"),
        parse_square("h8"),
    }
    ui.click_board(parse_square("g7"))
    assert game.session.is_over
    assert game.session.outcome is not None
    assert game.session.outcome.winner == WHITE
    assert isinstance(app.modal, ResultModal)
    assert game.session.history[0].notation == "c3:g7"


def test_keyboard_board_navigation_and_flip(ui_factory):
    ui = ui_factory()
    app = ui.app
    app.start_pvp()
    ui.frame()
    scene = app.scene
    # Первый кадр — выбираем первую шашку, у которой есть ход (a3).
    ui.key(pg.K_RIGHT)
    assert scene.keyboard_mode is True
    assert scene.cursor == parse_square("a3")
    ui.key(pg.K_SPACE)
    assert scene.selected == parse_square("a3")
    # Вверх — на светлое a5, вправо — на тёмное b4.
    ui.key(pg.K_UP)
    ui.key(pg.K_RIGHT)
    assert scene.cursor == parse_square("b4")
    ui.key(pg.K_RETURN)
    assert [entry.notation for entry in scene.session.history] == ["a3-b4"]
    assert scene.session.turn == BLACK
    ui.key(pg.K_f)
    assert app.settings.flip_board is True
    ui.frame()
    assert scene._geometry is not None and scene._geometry.flipped is True


def test_route_choice_modal_for_multiple_captures(ui_factory):
    ui = ui_factory()
    app = ui.app
    pieces = {parse_square("c1"): Piece(WHITE, True)}
    for square in ("d8", "c5", "e5", "g5", "b2"):
        pieces[parse_square(square)] = Piece(BLACK)
    initial = Position(Board.from_pieces(pieces), WHITE, 0)
    session = GameSession("russian", initial_position=initial, mode="pvp")
    app._set_scene(GameScene(session))
    ui.frame()
    scene = app.scene
    ui.click_board(parse_square("c1"))
    ui.click_board(parse_square("h6"))
    assert isinstance(app.modal, RouteChoiceModal)
    assert len(app.modal.moves) == 2
    ui.click("route:0")
    assert app.modal is None
    assert scene.session.history[0].notation == "c1:a3:d6:f4:h6"
    assert scene.session.history[0].move.captured_count == 4
    assert scene.session.history[0].mover == WHITE
    assert scene.session.turn == BLACK
    assert scene.session.position.board.at(parse_square("c1")) is None
    assert scene.session.position.board.at(parse_square("h6")) == Piece(WHITE, True)


def test_resize_clamps_to_minimum_and_scales(ui_factory):
    ui = ui_factory()
    app = ui.app
    app.process_event(
        pg.event.Event(pg.VIDEORESIZE, {"w": 700, "h": 500, "size": (700, 500)})
    )
    assert app.screen.get_size() == (900, 620)
    ui.frame()
    app.start_pvp()
    ui.frame()
    assert app.scene is not None and app.scene._geometry is not None
    g = app.scene._geometry
    assert g.frame.right <= app.screen.get_width() and g.frame.bottom <= app.screen.get_height()

    app.process_event(
        pg.event.Event(pg.VIDEORESIZE, {"w": 1000, "h": 720, "size": (1000, 720)})
    )
    assert app.screen.get_size() == (1000, 720)
    ui.frame()
    app.start_ai_game(1)
    ui.frame()
    scene = app.scene
    assert scene._geometry is not None
    assert scene._geometry.frame.bottom <= 720
    assert scene._geometry.frame.right <= 1000


def test_palettes_have_consistent_fields_and_contrast():
    from checkers.ui.theme import DARK, LIGHT

    def luminance(color):
        values = []
        for component in color[:3]:
            channel = component / 255.0
            values.append(
                channel / 12.92
                if channel <= 0.04045
                else ((channel + 0.055) / 1.055) ** 2.4
            )
        return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]

    def contrast(first, second):
        a, b = luminance(first), luminance(second)
        high, low = max(a, b), min(a, b)
        return (high + 0.05) / (low + 0.05)

    key_pairs = (
        ("text", "bg"), ("text", "surface"),
        ("text_muted", "surface"), ("text_muted", "bg"),
        ("text_faint", "surface"), ("text_faint", "bg"),
        ("accent", "surface"), ("accent", "accent_soft"),
        ("accent_text", "accent"), ("accent_text", "accent_hover"),
        ("teal", "surface"), ("teal", "teal_soft"),
        ("danger", "surface"), ("danger", "danger_soft"),
        ("success", "surface"), ("success", "success_soft"),
        ("board_coord", "board_frame"),
    )
    for palette in (DARK, LIGHT):
        # Ключевые текстовые пары проходят порог WCAG AA (4.5:1).
        for foreground, background in key_pairs:
            ratio = contrast(getattr(palette, foreground), getattr(palette, background))
            assert ratio >= 4.5, (
                f"{palette.name}: {foreground} on {background} = {ratio:.2f}"
            )
        assert palette.board_light != palette.board_dark
