"""Headless UI-тесты 4.0: подсказка, темы/редактор, оформления, шашки, выход."""

from __future__ import annotations

import json

import pygame as pg

from checkers.ai.hint import HintResult
from checkers.config import AppSettings
from checkers.ui.file_dialogs import SaveErrorModal
from checkers.ui.layouts import LAYOUT_KEYS
from checkers.ui.menu import MenuScene
from checkers.ui.modals import HintModal
from checkers.ui.pieces import PIECE_STYLE_KEYS
from checkers.ui.settings_modal import SettingsModal
from checkers.ui.theme_editor import ThemeEditorModal
from checkers.ui.themes import BUILTIN_THEME_KEYS
from checkers.ui.tutorial import TutorialLessonScene
from tests.test_ui_v2 import Rig


def _open_pvp(rig: Rig):
    app = rig.app
    app.start_pvp("russian")
    rig.frame()
    return app.scene


def test_settings_tabs_live_theme_layout_pieces_and_persist(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        rig.click("settings")
        modal = app.modal
        assert isinstance(modal, SettingsModal) and modal.tab == "general"
        hits = {action for _, action in modal.hits}
        assert {"settings.tab:themes", "settings.tab:layout",
                "settings.tab:pieces", "settings.tab:hint"} <= hits
        assert "settings.theme:light" not in hits  # темы на своей вкладке

        rig.click("settings.tab:themes")
        theme_hits = {action for _, action in modal.hits}
        for key in BUILTIN_THEME_KEYS:
            assert f"settings.theme:{key}" in theme_hits
        assert "settings.theme_editor" in theme_hits
        # Превью и переключение без перезапуска.
        rig.click("settings.theme:midnight")
        assert app.settings.theme == "midnight"
        assert app.palette.name == "midnight"
        rig.frame()
        rig.click("settings.theme:light")
        assert app.palette.name == "light"
        rig.frame()

        rig.click("settings.tab:layout")
        assert len([a for _, a in modal.hits if a.startswith("settings.layout:")]) == 6
        rig.click("settings.layout:cards")
        assert app.settings.ui_layout == "cards"
        rig.frame()
        rig.click("settings.layout:sidebar")
        assert app.settings.ui_layout == "sidebar"

        rig.click("settings.tab:pieces")
        assert len([a for _, a in modal.hits if a.startswith("settings.piece_style:")]) == 6
        rig.click("settings.piece_style:wood")
        assert app.settings.pieces_style == "wood"
        rig.frame()

        rig.click("settings.tab:hint")
        hit_actions = {a for _, a in modal.hits}
        assert {"settings.toggle:hint_enabled", "settings.toggle:hint_show_explanation",
                "settings.toggle:hint_show_eval", "settings.toggle:hint_only_in_tutorial",
                "settings.hint_time:dec", "settings.hint_time:inc",
                "settings.hint_hotkey"} <= hit_actions
        rig.click("settings.toggle:hint_show_eval")
        assert app.settings.hint_show_eval is False
        rig.click("settings.toggle:hint_show_explanation")
        assert app.settings.hint_show_explanation is False
        before = app.settings.hint_time_budget
        rig.click("settings.hint_time:inc")
        assert app.settings.hint_time_budget == min(8.0, before + 0.5)
        # Переназначение клавиши: нажатие следующей клавиши сохраняет её.
        rig.click("settings.hint_hotkey")
        assert modal.hotkey_capture is True
        rig.key(pg.K_j)
        assert modal.hotkey_capture is False
        assert app.settings.hint_hotkey == "j"
        rig.click("settings.hint_hotkey")
        rig.key(pg.K_ESCAPE)  # отмена захвата
        assert app.settings.hint_hotkey == "j"
        rig.click("close")
        assert app.modal is None
        app.flush_settings()
        saved = AppSettings().load(app.settings_path)
        assert saved.theme == "light"
        assert saved.ui_layout == "sidebar"
        assert saved.pieces_style == "wood"
        assert saved.hint_show_eval is False
        assert saved.hint_show_explanation is False
        assert saved.hint_hotkey == "j"
        assert saved.hint_time_budget == app.settings.hint_time_budget
    finally:
        rig.close()


def test_theme_editor_creates_colors_live_preview_and_delete(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        rig.click("settings")
        rig.click("settings.tab:themes")
        rig.click("settings.theme_editor")
        editor = app.modal
        assert isinstance(editor, ThemeEditorModal)
        rig.frame()  # отрисовка редактора, списка цветов и живого превью
        assert editor.draft.key == "draft"
        editor.name_text = "Моя тема"
        editor.selected_color = "accent"
        editor.hex_text = "#123456"
        assert editor._apply_hex() is True
        assert editor.draft.colors["accent"] == "#123456"
        rig.frame()
        assert app.settings.ui_layout == "classic"  # редактор пока не применяет тему
        rig.click("theme_editor.save")
        key = app.settings.theme
        assert key == "user_theme_Моя тема"
        assert app.palette.name == key
        assert app.palette.accent == (0x12, 0x34, 0x56)
        theme_file = app.data_dir / "themes" / f"{key}.json"
        assert theme_file.is_file()
        data = json.loads(theme_file.read_text(encoding="utf-8"))
        assert data["name"] == "Моя тема" and data["colors"]["accent"] == "#123456"
        assert editor.base_user_key == key
        rig.frame()
        # Клонирование другой базовой темы выбирает из 14 встроенных.
        old_accent = editor.draft.colors["accent"]
        editor.on_action("theme_editor.base:next", app)
        assert editor.draft.key == "draft"
        assert editor.base_user_key is None
        assert editor.draft.colors["accent"] != old_accent or editor.name_text
        rig.frame()
        # Удаление пользовательской темы.
        editor.apply_imported({
            "name": "Моя тема", "type": "light",
            "colors": {k: getattr(editor.draft, k) for k in (
                "bg", "surface", "surface_alt", "text", "text_muted", "accent",
                "accent_text", "success", "warning", "danger", "board_light",
                "board_dark", "board_frame", "piece_white", "piece_black",
                "legal", "last_move", "capture", "hint_arrow",
            )},
        })
        assert editor.draft.type == "light"
        rig.frame()
        editor.name_text = "Новая тема"
        rig.click("theme_editor.save")
        assert editor.base_user_key in app.theme_manager.user
        user_file = app.data_dir / "themes" / f"{editor.base_user_key}.json"
        assert user_file.exists()
        # Импорт через диалог пути.
        rig.click("theme_editor.export")
        exports = list((app.data_dir / "themes").glob("export_*.json"))
        assert exports, "экспорт должен создать JSON в themes/"
        exported_data = json.loads(exports[0].read_text(encoding="utf-8"))
        assert exported_data["name"] and exported_data["type"] in ("light", "dark")
        # Удаляем пользовательскую тему; встроенная недоступна для удаления.
        saved_key = editor.base_user_key
        rig.click("theme_editor.delete")
        assert saved_key not in app.theme_manager.user
        assert not user_file.exists()
        assert app.settings.theme in app.theme_manager.builtin
        rig.click("theme_editor.import")
        assert app.modal is not None and app.modal.__class__.__name__ == "ThemeImportModal"
        path_field = app.modal
        path_field.text = str(exports[0])
        rig.click("import.submit")
        assert isinstance(app.modal, ThemeEditorModal)
        editor = app.modal
        assert editor.base_user_key is None
        assert editor.name_text == exported_data["name"]
        assert editor.draft.type == exported_data["type"]
    finally:
        rig.close()


def test_hint_hotkey_flags_cooldown_alternatives_and_recalc(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        app.settings.hint_time_budget = 0.8
        scene = _open_pvp(rig)
        calls = []
        mode = {"respond": True}

        def fake_request(position, variant_key, *, time_budget, on_result, on_error, max_depth=None):
            calls.append((position, variant_key, time_budget))
            if not mode["respond"]:
                return
            moves = scene.session.legal_moves()
            move = moves[0]
            alternative = moves[1] if len(moves) > 1 else None
            result = HintResult(
                move=move, eval=0.35, depth=8, nodes=321, elapsed=0.05,
                score_cp=35, explanation=f"Рекомендуемый ход: {move.notation()}. Оценка: +0.35 (в вашу пользу).",
                alternatives=[alternative] if alternative is not None else [],
                principal_variation=[move],
            )
            on_result(result)

        app.hint_service.request = fake_request
        rig.frame()
        rig.key(pg.K_h)
        assert isinstance(app.modal, HintModal)
        assert len(calls) == 1 and abs(calls[0][2] - 0.8) < 1e-6
        assert scene.hint_move is not None and scene.hint_result is not None
        assert app.modal.notation == scene.hint_move.notation()
        assert "Рекомендуемый" in app.modal.explanation
        assert "Равноценные ходы:" in app.modal.explanation
        assert app.modal.result.depth == 8
        rig.frame()
        app.modal.on_action("close", app)
        rig.frame()

        # Ограничение частоты: вторая H сразу после первой не запускает расчёт.
        rig.key(pg.K_h)
        assert len(calls) == 1 and app.modal is None
        assert app._toast_text.startswith("Подсказка будет доступна через")
        app._last_hint_request -= 10.0
        # Переназначенная клавиша.
        app.update_setting("hint_hotkey", "j")
        rig.key(pg.K_h)
        assert len(calls) == 1 and app.modal is None
        rig.key(pg.K_j)
        assert len(calls) == 2 and isinstance(app.modal, HintModal)
        assert app.modal.notation == scene.hint_move.notation()
        app.modal.on_action("close", app)
        app._last_hint_request -= 10.0

        # Выключенная подсказка и режим «только в обучении».
        app.update_setting("hint_enabled", False)
        rig.key(pg.K_j)
        assert len(calls) == 2 and app.modal is None
        assert app._toast_text == "Подсказка отключена в настройках."
        app.update_setting("hint_enabled", True)
        app.update_setting("hint_only_in_tutorial", True)
        rig.key(pg.K_j)
        assert len(calls) == 2 and app.modal is None
        assert app._toast_text == "Подсказка включена только в обучении."
        app.update_setting("hint_only_in_tutorial", False)
        app._last_hint_request -= 10.0

        # Без числовой оценки объяснение остаётся, но числа оценки нет.
        app.update_setting("hint_show_eval", False)
        rig.key(pg.K_j)
        assert isinstance(app.modal, HintModal)
        assert "Рекомендуемый ход:" in app.modal.explanation
        assert "Оценка:" not in app.modal.explanation
        app.modal.on_action("close", app)
        app.update_setting("hint_show_explanation", False)
        app.update_setting("hint_show_eval", True)
        app._last_hint_request -= 10.0
        rig.key(pg.K_j)
        assert isinstance(app.modal, HintModal)
        assert "Почему:" not in app.modal.explanation
        assert "Рекомендуемый ход:" in app.modal.explanation
        assert "Оценка:" in app.modal.explanation
        app.modal.on_action("close", app)
        app.update_setting("hint_show_explanation", True)
        app._last_hint_request -= 10.0

        # Повторная H во время расчёта отменяет и перезапускает его.
        mode["respond"] = False
        calls.clear()
        rig.key(pg.K_j)
        assert scene.hint_thinking is True and len(calls) == 1
        # Индикатор отрисовывается без ошибок, кнопка показывает «Думаю…».
        rig.frame()
        assert "hint" in {a for _, a in scene.hits}
        rig.key(pg.K_j)
        assert scene.hint_thinking is True and len(calls) == 2
        app.hint_service.cancel = lambda: None
        scene._clear_hint()
    finally:
        rig.close()


def test_hint_network_blocked_and_tutorial_h_means_solution(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        _open_pvp(rig)
        # Синтетическая сетевая партия: подсказка запрещена.
        app.update_setting("hint_hotkey", "h")
        net = app._make_network_game_scene({
            "session_id": 1, "peer_name": "PC-Bob", "address": "127.0.0.1",
            "rules": ("russian",), "initiator": True,
        })
        app._set_scene(net)
        rig.frame()
        rig.key(pg.K_h)
        assert app._toast_text == "Подсказка отключена в сетевой игре"

        # В обучении H работает как «Показать решение».
        app.show_tutorial()
        rig.frame()
        rig.click("lesson:0")
        lesson = app.scene
        assert isinstance(lesson, TutorialLessonScene)
        rig.frame()
        rig.key(pg.K_h)
        assert lesson.solution_mode is True
        # H отключается настройкой hint_enabled.
        app.settings.hint_enabled = False
        lesson2 = TutorialLessonScene(0)
        app._set_scene(lesson2)
        rig.frame()
        rig.key(pg.K_h)
        assert lesson2.solution_mode is False
        assert app._toast_text == "Подсказка отключена в настройках."
    finally:
        rig.close()


def test_exit_saves_everything_and_error_dialog_keeps_game_open(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        scene = _open_pvp(rig)
        scene._human_play(scene.session.legal_moves()[0], app)
        app.update_setting("ui_layout", "cards")
        app.update_setting("pieces_style", "neon")
        app.update_setting("theme", "forest")
        app.update_setting("hint_hotkey", "j")
        app.request_exit()
        assert app.running is False
        assert app.autosave_path.exists()
        saved = AppSettings().load(app.settings_path)
        assert saved.ui_layout == "cards"
        assert saved.pieces_style == "neon"
        assert saved.theme == "forest"
        assert saved.hint_hotkey == "j"
        assert saved.ui.window_width >= 900 and saved.ui.window_height >= 620
        assert saved.ui.window_x is not None and saved.ui.window_y is not None
        # Прогресс обучения тоже сохраняется при выходе.
        assert app.tutorial_progress_path.exists()
        assert (app.logs_dir / "app.log").exists()
        app.shutdown()
        assert app.autosave_path.exists()

        rig2 = Rig(tmp_path / "error")
        app2 = rig2.app
        try:
            app2.save_all_state = lambda: False  # type: ignore[method-assign]
            app2.request_exit()
            assert app2.running is True
            assert isinstance(app2.modal, SaveErrorModal)
            rig2.frame()
            hits = {a for _, a in app2.modal.hits}
            assert {"save_error.retry", "save_error.fallback", "save_error.force"} <= hits
            app2.save_all_state = lambda: True  # type: ignore[method-assign]
            rig2.click("save_error.retry")
            assert app2.running is False and app2.modal is None
            del app2.save_all_state
            app2.shutdown()
        finally:
            rig2.close()

        # Событие закрытия окна (крестик/Alt+F4) идёт через request_exit.
        rig3 = Rig(tmp_path / "quit")
        app3 = rig3.app
        try:
            called = []
            original = app3.request_exit
            app3.request_exit = lambda: (called.append(True), original())  # type: ignore[method-assign]
            app3.process_event(pg.event.Event(pg.QUIT))
            assert called == [True] and app3.running is False
            del app3.request_exit
            app3.shutdown()
        finally:
            rig3.close()
    finally:
        rig.close()


def test_all_layouts_and_themes_render_without_errors(tmp_path):
    rig = Rig(tmp_path)
    try:
        app = rig.app
        app.mouse_pos = (-1, -1)
        for layout in LAYOUT_KEYS:
            app.update_setting("ui_layout", layout)
            for theme in BUILTIN_THEME_KEYS:
                app.update_setting("theme", theme)
                app.show_menu()
                app.update(0.0)
                app.render_frame(flip=False)
                assert isinstance(app.scene, MenuScene)
        # Ключевые экраны — под каждым оформлением (на двух темах).
        for layout in LAYOUT_KEYS:
            app.update_setting("ui_layout", layout)
            for theme in ("light", "dark"):
                app.update_setting("theme", theme)
                app.show_menu()
                app.update(0.0); app.render_frame(flip=False)
                app.show_difficulty()
                app.update(0.0); app.render_frame(flip=False)
                app.open_editor()
                app.update(0.0); app.render_frame(flip=False)
                app.show_tutorial()
                app.update(0.0); app.render_frame(flip=False)
                app.prepare_ai_game(4, "podavki")
                app.update(0.0); app.render_frame(flip=False)
                app.prepare_pvp("russian")
                app.update(0.0); app.render_frame(flip=False)
                app.start_pvp("russian")
                app.update(0.0); app.render_frame(flip=False)
                app.open_modal(SettingsModal())
                for tab in ("general", "themes", "layout", "pieces", "hint"):
                    app.modal.tab = tab
                    app.update(0.0); app.render_frame(flip=False)
                app.close_modal()
                net = app._make_network_game_scene({
                    "session_id": 1, "peer_name": "PC-Bob", "address": "127.0.0.1",
                    "rules": ("russian", "podavki"), "initiator": True,
                })
                net.phase = "setup"
                app._set_scene(net)
                app.update(0.0); app.render_frame(flip=False)
        # Все шесть стилей шашек перерисовывают партию и меню.
        for style in PIECE_STYLE_KEYS:
            app.update_setting("pieces_style", style)
            app.show_menu()
            app.update(0.0); app.render_frame(flip=False)
            app.start_pvp("russian")
            app.update(0.0); app.render_frame(flip=False)
    finally:
        rig.close()
