"""Приложение Pygame: окно, сцены, модальные окна, настройки и жизненный цикл."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import pygame as pg

from .. import __version__, paths, storage
from ..ai import get_level
from ..config import AppSettings
from ..engine import BLACK, WHITE, Color, Position, VARIANTS, get_variant, opponent
from ..game import GameSession, PlayerInfo, SaveError, load_game
from ..names import (
    normalize_display_name, normalize_player_name, validate_player_name,
)
from ..network import NetworkEvent, NetworkNode
from ..sides import (
    normalize_side_option,
    resolve_side_option,
)
from ..tutorial import LESSONS, TutorialProgress
from .ai_service import AIService
from .base import Modal, Scene
from .board_view import BoardRenderer
from .editor import EditorScene
from .game_screen import GameScene
from .hint_service import HintService
from .menu import DifficultyScene, MenuScene
from .network_screens import (
    IncomingConnectionModal,
    InviteModal,
    NetworkGameScene,
    NetworkScene,
)
from .sound import SoundManager
from .theme import Palette, get_palette, mix
from .themes import ThemeManager
from .tutorial import TutorialLessonScene, TutorialScene
from .widgets import (
    FontBook,
    draw_icon,
    draw_shadow,
    rounded,
)

logger = logging.getLogger(__name__)

MIN_WINDOW_WIDTH = 900
MIN_WINDOW_HEIGHT = 620
DEFAULT_WINDOW_SIZE = (1280, 840)


class App:
    """Главный объект приложения."""

    def __init__(
        self,
        *,
        settings: AppSettings | None = None,
        data_dir: Path | None = None,
        size: tuple[int, int] | None = None,
        caption: str = "Шашки — классическая настольная игра",
        start_scene: str = "menu",
        enable_network: bool = True,
        network_options: dict[str, Any] | None = None,
        network_node: NetworkNode | None = None,
    ) -> None:
        self.data_dir: Path = Path(data_dir) if data_dir is not None else paths.default_data_dir()
        self.settings_path = paths.settings_path(self.data_dir)
        self.saves_dir = paths.saves_dir(self.data_dir)
        self.autosave_path = paths.autosave_path(self.data_dir)
        self.last_finished_path = paths.last_finished_path(self.data_dir)
        self.save_path = self.autosave_path  # совместимый псевдоним для старого кода
        self.position_path = paths.editor_position_path(self.data_dir)
        self.profiles_dir = paths.profiles_dir(self.data_dir)
        self.logs_dir = paths.logs_dir(self.data_dir)
        self.tutorial_progress_path = paths.tutorial_progress_path(self.data_dir)
        # Первый запуск: файла настроек ещё не было и его не задали явно.
        self._is_first_run = settings is None and not self.settings_path.exists()
        storage.ensure_storage(self.data_dir)
        if settings is not None:
            self.settings = settings.normalized()
            try:
                storage.save_settings(self.settings, self.settings_path)
            except OSError:
                logger.warning("Не удалось сохранить настройки при запуске", exc_info=True)
        else:
            self.settings = storage.load_settings(self.settings_path)
        self.tutorial_progress = TutorialProgress.load(self.tutorial_progress_path)
        self.theme_manager = ThemeManager(paths.themes_dir(self.data_dir))
        if self.settings.theme not in self.theme_manager.all_themes:
            self.settings.theme = "dark"
        self.theme_manager.select(self.settings.theme)

        pg.mixer.pre_init(44100, -16, 2, 512)
        pg.init()
        chosen_size = size if size is not None else (
            self.settings.ui.window_width, self.settings.ui.window_height
        )
        self._windowed_size = (
            max(MIN_WINDOW_WIDTH, int(chosen_size[0])),
            max(MIN_WINDOW_HEIGHT, int(chosen_size[1])),
        )
        self.fullscreen = False
        self.screen = pg.display.set_mode(self._windowed_size, pg.RESIZABLE)
        if size is None:
            ui = self.settings.ui
            if ui.fullscreen:
                self.fullscreen = True
                self.screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
            elif ui.window_x is not None and ui.window_y is not None:
                try:
                    pg.display.set_window_position((int(ui.window_x), int(ui.window_y)))
                except (AttributeError, TypeError, pg.error):
                    pass
        pg.display.set_caption(caption)
        self._set_window_icon()

        self.fonts = FontBook()
        self.renderer = BoardRenderer()
        asset_dir = Path(__file__).resolve().parents[1] / "assets" / "sounds"
        self.sound = SoundManager(
            asset_dir, enabled=self.settings.sound, volume=self.settings.sound_volume
        )
        self.ai_service = AIService()
        self.hint_service = HintService()
        self.network_node: NetworkNode | None = network_node
        if self.network_node is None and enable_network:
            if network_options is not None:
                node_options = dict(network_options)
            else:
                net = self.settings.network
                start, end = net.tcp_port_range
                node_options = {
                    "name": normalize_player_name(net.player_name),
                    "discovery_port": net.discovery_port,
                    "tcp_ports": tuple(range(start, end + 1)),
                }
            self.network_node = NetworkNode(**node_options)
        if self.network_node is not None:
            try:
                self.network_node.start()
            except Exception:  # noqa: BLE001 - сеть не должна мешать запуску игры
                logger.exception("Не удалось запустить сетевой слой")
        self._pending_network_prompts: list[NetworkEvent] = []
        self.scene: Scene | None = None
        self.modal: Modal | None = None
        self.running = True
        self.clock = pg.time.Clock()
        self.mouse_pos: tuple[int, int] = (-1, -1)
        self.frame_time = 0.0
        self._toast_text = ""
        self._toast_kind = "info"
        self._toast_until = 0.0
        self._closed = False
        self._settings_dirty = False
        self._settings_save_due = 0.0
        self._last_autosave = time.monotonic()
        self._resume_prompt_checked = False
        self._last_hint_request = -999.0
        self._last_periodic_save = time.monotonic()
        self._last_save_error: str | None = None
        self._force_exit = False

        if self._is_first_run and start_scene == "menu":
            from .welcome import WelcomeScene

            self._set_scene(WelcomeScene())
        elif start_scene == "difficulty":
            self._set_scene(
                DifficultyScene(self.settings.ai_level, self.settings.variant)
            )
        elif start_scene == "editor":
            self._set_scene(
                EditorScene(variant_key=self.settings.variant)
            )
        else:
            self._set_scene(MenuScene())
        if not self._is_first_run:
            self._maybe_prompt_resume()
        logger.info(
            "Приложение запущено: версия %s, окно %s, данные %s",
            __version__, self.screen.get_size(), self.data_dir,
        )

    # ------------------------------------------------------------------ оформление окна
    def _set_window_icon(self) -> None:
        icon_path = (
            Path(__file__).resolve().parents[1]
            / "assets" / "images" / "shashki_icon.png"
        )
        try:
            pg.display.set_icon(pg.image.load(str(icon_path)))
            return
        except (pg.error, FileNotFoundError, OSError):
            pass
        # Резервный вариант, если PNG-иконка недоступна.
        icon = pg.Surface((64, 64), pg.SRCALPHA)
        palette = get_palette(self.settings.theme)
        pg.draw.circle(icon, palette.accent, (23, 35), 19)
        pg.draw.circle(icon, palette.accent_hover, (18, 29), 11)
        pg.draw.circle(icon, palette.piece_white_base, (42, 30), 17)
        pg.draw.circle(icon, palette.piece_white_rim, (42, 30), 17, 2)
        pg.draw.circle(icon, palette.piece_white_shade, (42, 30), 7, 2)
        pg.display.set_icon(icon)

    @property
    def palette(self) -> Palette:
        """Палитра текущей темы."""

        manager = getattr(self, "theme_manager", None)
        if manager is None:
            return get_palette(self.settings.theme)
        return manager.palette_for(self.settings.theme)

    @property
    def theme_type(self) -> str:
        manager = getattr(self, "theme_manager", None)
        if manager is None:
            return "dark"
        return manager.get(self.settings.theme).type

    def toggle_theme(self) -> None:
        """Быстро переключить светлую и тёмную половину тем (кнопка в шапке)."""

        keys = self.theme_manager.light_keys if self.theme_type == "dark" else self.theme_manager.dark_keys
        if not keys:
            return
        # Возвращаемся к классической теме, если она есть в нужной половине.
        preferred = "light" if self.theme_type == "dark" else "dark"
        self.update_setting("theme", preferred if preferred in keys else keys[0])

    # ------------------------------------------------------------------ уведомления
    def toast(self, text: str, kind: str = "info", duration: float = 3.2) -> None:
        """Показать краткое сообщение внизу экрана."""

        self._toast_text = text
        self._toast_kind = kind
        self._toast_until = time.monotonic() + duration

    def _draw_toast(self) -> None:
        if not self._toast_text or time.monotonic() >= self._toast_until:
            return
        palette, book = self.palette, self.fonts
        screen_w, screen_h = self.screen.get_size()
        if self._toast_kind == "success":
            bg, fg, border, icon = palette.success_soft, palette.success, mix(palette.success_soft, palette.success, 0.35), "check"
        elif self._toast_kind == "error":
            bg, fg, border, icon = palette.danger_soft, palette.danger, mix(palette.danger_soft, palette.danger, 0.38), "close"
        else:
            bg, fg, border, icon = palette.surface_high, palette.text, palette.border, "info"
        max_text_w = screen_w - 150
        text = book.ellipsize(self._toast_text, max_text_w, family="body", size=13)
        text_w = book.measure(text, family="body", size=13)[0]
        toast_w = min(screen_w - 40, text_w + 24 + 22 + 20)
        toast_h = 42
        rect = pg.Rect(0, 0, toast_w, toast_h)
        rect.centerx = screen_w // 2
        rect.bottom = screen_h - 22
        draw_shadow(
            self.screen, rect, radius=14, offset=5,
            alpha_value=max(40, palette.shadow_alpha),
        )
        rounded(self.screen, rect, bg, radius=14, border=1, border_color=border)
        draw_icon(self.screen, icon, (rect.x + 22, rect.centery), 17, fg)
        book.text(
            self.screen, text, (rect.x + 42, rect.centery),
            family="body", size=13, color=palette.text if self._toast_kind == "info" else fg,
            bold=False, anchor="midleft", max_width=toast_w - 54,
        )

    # ------------------------------------------------------------------ настройки
    def update_setting(self, key: str, value: Any) -> None:
        """Изменить настройку, применить её и запланировать сохранение."""

        allowed = {
            "variant", "theme", "ai_level", "flip_board", "show_hints",
            "animations", "sound", "show_coordinates", "timers",
            "trainer", "player_name", "default_side", "sound_volume",
            "auto_save_on_exit", "hint_enabled", "hint_time_budget",
            "hint_show_explanation", "hint_show_eval", "hint_only_in_tutorial",
            "hint_hotkey", "ui_layout", "pieces_style",
        }
        if key not in allowed:
            return
        if key == "player_name":
            try:
                value = validate_player_name(value)
            except ValueError:
                value = normalize_player_name(value)
        elif key == "default_side":
            value = normalize_side_option(value)
        setattr(self.settings, key, value)
        self.settings = self.settings.normalized()
        if key == "sound":
            self.sound.set_enabled(self.settings.sound)
        if key == "sound_volume":
            self.sound.set_volume(self.settings.sound_volume)
        if key == "player_name":
            self._apply_player_name_to_network()
        if key == "theme":
            if value not in self.theme_manager.all_themes:
                value = "dark"
                self.settings.theme = value
            self.theme_manager.select(value)
            renderer = getattr(self, "renderer", None)
            if renderer is not None:
                renderer._pieces.clear()
        self._mark_settings_dirty()

    def _mark_settings_dirty(self) -> None:
        """Отложить запись settings.json (дебаунс около 0,5 с)."""

        self._settings_dirty = True
        self._settings_save_due = time.monotonic() + 0.5

    def flush_settings(self) -> bool:
        """Немедленно сохранить настройки, если есть несохранённые изменения."""

        if not self._settings_dirty and self.settings_path.exists():
            return True
        self._capture_window_geometry()
        try:
            storage.save_settings(self.settings, self.settings_path)
        except OSError as exc:
            logger.warning("Не удалось сохранить настройки: %s", exc)
            self.toast("Не удалось сохранить настройки на диск.", "error")
            return False
        self._settings_dirty = False
        return True

    def _capture_window_geometry(self) -> None:
        """Запомнить размер и позицию окна для следующего запуска."""

        ui = self.settings.ui
        try:
            width, height = self.screen.get_size()
            if width > 0 and height > 0:
                ui.window_width, ui.window_height = int(width), int(height)
        except (AttributeError, pg.error):
            pass
        ui.fullscreen = bool(getattr(self, "fullscreen", False))
        if not ui.fullscreen:
            try:
                import pygame._sdl2.video as video  # type: ignore[import-not-found]

                position = video.Window.from_display_module().position
                if isinstance(position, (tuple, list)) and len(position) >= 2:
                    ui.window_x, ui.window_y = int(position[0]), int(position[1])
            except Exception:  # noqa: BLE001 - позиция недоступна — оставляем прежнюю
                pass

    # ------------------------------------------------------------------ подсказка и выход
    def is_hint_key(self, event: pg.event.Event) -> bool:
        """Совпадает ли KEYDOWN с переназначаемой клавишей подсказки."""

        if event.type != pg.KEYDOWN:
            return False
        name = (self.settings.hint_hotkey or "h").strip().lower()
        try:
            code = pg.key.key_code(name)
        except (ValueError, pg.error):
            return event.key == pg.K_h
        return bool(code == event.key or (name == "h" and event.key == pg.K_h))

    def hint_cooldown_left(self) -> float:
        return max(0.0, 3.0 - (time.monotonic() - self._last_hint_request))

    def mark_hint_request(self) -> None:
        self._last_hint_request = time.monotonic()

    def save_all_state(self) -> bool:
        """Сохранить настройки, геометрию, прогресс и автосохранение партии."""

        if self._closed:
            return True
        self._capture_window_geometry()
        try:
            self.tutorial_progress.save(self.tutorial_progress_path)
        except OSError as exc:
            logger.warning("Не удалось сохранить прогресс обучения: %s", exc)
        try:
            self.autosave_current_game()
        except Exception as exc:  # noqa: BLE001 - сохранение не должно ронять выход
            logger.warning("Не удалось автосохранить партию при выходе: %s", exc)
        try:
            state = storage.AppState(
                settings=self.settings.normalized(),
                autosave_path=(
                    self.autosave_path if self.autosave_path.exists() else None
                ),
            )
            storage.save_all_state(state, self.data_dir)
        except Exception as exc:  # noqa: BLE001
            self._last_save_error = str(exc)
            logger.error("Не удалось сохранить полное состояние: %s", exc)
            return False
        self._last_save_error = None
        self._settings_dirty = False
        self._last_periodic_save = time.monotonic()
        logger.info("Полное состояние сохранено в %s", self.data_dir)
        return True

    def request_exit(self) -> None:
        """Выход с попыткой полного сохранения; при ошибке — диалог."""

        if self._closed:
            return
        if self.save_all_state():
            self.running = False
            return
        self._show_save_error_modal()

    def _show_save_error_modal(self) -> None:
        from .file_dialogs import SaveErrorModal

        if isinstance(self.modal, SaveErrorModal):
            return
        self.open_modal(SaveErrorModal(self._last_save_error or "Неизвестная ошибка записи"))

    def retry_exit_save(self) -> None:
        self.close_modal()
        self.request_exit()

    def retry_exit_with_fallback(self) -> None:
        """Сохранить данные в системную папку и повторить выход."""

        self.close_modal()
        fallback = paths.fallback_data_dir()
        try:
            same = fallback.resolve() == self.data_dir.resolve()
        except OSError:
            same = False
        if same:
            fallback = self.data_dir.parent / "ShashkiData"
        try:
            self.relocate_data_dir(fallback)
        except Exception as exc:  # noqa: BLE001
            self._last_save_error = f"Не удалось перейти в другую папку: {exc}"
            logger.warning(self._last_save_error)
            self._show_save_error_modal()
            return
        self.request_exit()

    def relocate_data_dir(self, new_root: Path | str) -> None:
        """Сменить папку данных на ходу (используется при ошибке сохранения)."""

        root = Path(new_root)
        self.data_dir = root
        self.settings_path = paths.settings_path(root)
        self.saves_dir = paths.saves_dir(root)
        self.autosave_path = paths.autosave_path(root)
        self.last_finished_path = paths.last_finished_path(root)
        self.save_path = self.autosave_path
        self.position_path = paths.editor_position_path(root)
        self.profiles_dir = paths.profiles_dir(root)
        self.logs_dir = paths.logs_dir(root)
        self.tutorial_progress_path = paths.tutorial_progress_path(root)
        storage.ensure_storage(root)
        self.theme_manager = ThemeManager(paths.themes_dir(root))
        if self.settings.theme not in self.theme_manager.all_themes:
            self.theme_manager.select(self.settings.theme)
        self.initial_data_dir = root
        logger.info("Папка данных изменена на %s", root)

    def force_exit_without_saving(self) -> None:
        self.close_modal()
        self._force_exit = True
        self.running = False

    def _apply_player_name_to_network(self) -> None:
        """Имя из настроек сразу становится именем в обнаружении (если сеть есть)."""

        self.settings.network.player_name = self.settings.player_name
        node = getattr(self, "network_node", None)
        if node is None:
            return
        node.name = self.settings.player_name
        if getattr(node, "discovery", None) is not None:
            node.discovery.name = self.settings.player_name

    def update_network_settings(self, **values: Any) -> None:
        """Изменить секцию network настроек (auto_accept, chat_enabled, имя)."""

        network = self.settings.network
        changed = False
        if "player_name" in values:
            try:
                network.player_name = validate_player_name(values["player_name"])
            except ValueError:
                network.player_name = normalize_player_name(values["player_name"])
            changed = True
        if "auto_accept" in values:
            network.auto_accept = bool(values["auto_accept"])
            changed = True
        if "chat_enabled" in values:
            network.chat_enabled = bool(values["chat_enabled"])
            changed = True
        if changed:
            self.settings = self.settings.normalized()
            self._mark_settings_dirty()

    # ------------------------------------------------------------------ сцены и модальные окна
    def _set_scene(self, scene: Scene) -> None:
        if self.scene is not None:
            old_scene = self.scene
            if isinstance(old_scene, GameScene) and old_scene is not scene:
                # Автосохранение при выходе из локальной партии.
                self.autosave_current_game(scene=old_scene)
            self.scene.exit(self)
        self.ai_service.cancel()
        try:
            self.hint_service.cancel()
        except AttributeError:
            pass
        self.modal = None
        self.scene = scene
        self.mouse_pos = pg.mouse.get_pos() if pg.display.get_init() else (-1, -1)
        scene.enter(self)
        self._last_autosave = time.monotonic()

    def open_modal(self, modal: Modal) -> None:
        """Открыть модальное окно поверх текущей сцены."""

        self.modal = modal

    def close_modal(self) -> None:
        """Закрыть текущее модальное окно."""

        self.modal = None

    def show_menu(self) -> None:
        """Перейти в главное меню."""

        self._set_scene(MenuScene())

    # ------------------------------------------------------------------ обучение
    def tutorial_next_index(self) -> int:
        """Индекс первого непройденного урока (или 0, если пройдены все)."""

        for index, lesson in enumerate(LESSONS):
            if not self.tutorial_progress.is_completed(str(lesson["id"])):
                return index
        return 0

    def complete_tutorial_lesson(self, lesson_id: str) -> None:
        """Отметить урок пройденным и сохранить прогресс в JSON."""

        if not self.tutorial_progress.mark_completed(str(lesson_id)):
            return
        try:
            self.tutorial_progress.save(self.tutorial_progress_path)
        except OSError as exc:
            logger.warning("Не удалось сохранить прогресс обучения: %s", exc)
            self.toast("Не удалось сохранить прогресс обучения.", "error")

    def show_tutorial(self) -> None:
        """Открыть каталог уроков."""

        self._set_scene(TutorialScene())

    def start_tutorial_lesson(self, index: int) -> None:
        """Открыть интерактивный урок по его номеру."""

        try:
            lesson_index = int(index)
        except (TypeError, ValueError):
            return
        if not 0 <= lesson_index < len(LESSONS):
            self.toast("Такого урока нет.", "error")
            return
        self._set_scene(TutorialLessonScene(lesson_index))

    # ------------------------------------------------------------------ сеть
    def _offline_busy(self) -> bool:
        """Идёт ли локальная партия, во время которой не стоит отвлекать игрока."""

        scene = self.scene
        return isinstance(scene, GameScene) and not scene.session.is_over

    def _sync_network_presence(self) -> None:
        node = self.network_node
        if node is None:
            return
        offline_busy = self._offline_busy()
        node.auto_accept_allowed = bool(
            self.settings.network.auto_accept and not offline_busy
        )
        network_game = isinstance(self.scene, NetworkGameScene) and self.scene.online
        node.set_has_game(bool(offline_busy or network_game))

    def show_network(self) -> None:
        """Открыть экран сетевой игры."""

        if self.network_node is None:
            self.toast("Сетевой модуль недоступен в этом режиме.", "info")
            return
        if isinstance(self.scene, NetworkGameScene):
            # Выход из партии/лобби: NetworkGameScene.exit отправит leave.
            self._set_scene(NetworkScene())
            return
        if self.network_node.session is not None:
            self._open_network_session_from_node()
            return
        self._set_scene(NetworkScene())

    def _make_network_game_scene(self, data: dict[str, Any]) -> NetworkGameScene:
        return NetworkGameScene(
            session_id=int(data.get("session_id", 0)),
            peer_name=str(data.get("peer_name", "PC")),
            address=str(data.get("address", "")),
            rules=tuple(data.get("rules", ())),
            initiator=bool(data.get("initiator", False)),
            invited=bool(data.get("invited", False)),
        )

    def _open_network_session_from_node(self) -> None:
        node = self.network_node
        if node is None or node.session is None:
            return
        meta = dict(node.session_meta or {})
        data = {
            "session_id": int(getattr(node, "_session_id", 0)),
            "peer_name": meta.get("peer_name", "PC"),
            "address": meta.get("address", ""),
            "rules": meta.get("rules", ()),
            "initiator": meta.get("initiator", False),
            "invited": meta.get("invited", False),
        }
        self._set_scene(self._make_network_game_scene(data))

    def accept_incoming(self, candidate_id: str) -> None:
        """Принять входящее подключение (из модального окна)."""

        node = self.network_node
        if node is None or not node.accept_incoming(candidate_id):
            self.toast("Подключение уже недоступно.", "info")

    def reject_incoming(self, candidate_id: str) -> None:
        """Отклонить входящее подключение (из модального окна)."""

        node = self.network_node
        if node is not None:
            node.reject_incoming(candidate_id, "Игрок отклонил подключение")

    def accept_invite_data(self, data: dict[str, Any]) -> None:
        """Принять UDP-приглашение: перейти в лобби и подключиться к пригласившему."""

        node = self.network_node
        if node is None:
            return
        if self._offline_busy():
            self.toast("Сейчас идёт партия — приглашение нельзя принять.", "info")
            return
        try:
            ip = str(data["ip"])
            port = int(data["tcp_port"])
            token = str(data["token"])
        except (KeyError, TypeError, ValueError):
            self.toast("Некорректное приглашение.", "error")
            return
        if not isinstance(self.scene, NetworkScene):
            self._set_scene(NetworkScene())
        if not isinstance(self.scene, NetworkScene):
            return
        self.scene.connect_invite(data)
        node.connect_to(
            ip, port, kind="invite_response", invite_token=token
        )

    def _close_incoming_prompt(self, candidate_id: str) -> None:
        modal = self.modal
        if isinstance(modal, IncomingConnectionModal) and modal.candidate_id == candidate_id:
            self.modal = None
        self._pending_network_prompts = [
            event for event in self._pending_network_prompts
            if not (
                event.type == "incoming_connection"
                and str(event.data.get("candidate_id", "")) == candidate_id
            )
        ]

    def _open_network_prompt(self, event: NetworkEvent) -> None:
        if event.type == "incoming_connection":
            self.open_modal(IncomingConnectionModal(dict(event.data)))
        elif event.type == "invite":
            self.open_modal(InviteModal(dict(event.data)))

    def _queue_or_open_network_prompt(self, event: NetworkEvent) -> None:
        node = self.network_node
        if node is None or self._offline_busy():
            return
        if event.type == "incoming_connection":
            candidate_id = str(event.data.get("candidate_id", ""))
            if node.candidate(candidate_id) is None:
                return
            key = ("incoming_connection", candidate_id)
        else:
            if node.session is not None or node.is_connecting:
                return
            key = ("invite", str(event.data.get("token", "")))
        if self.modal is None and not self._pending_network_prompts:
            self._open_network_prompt(event)
            return
        if any((item.type, str(item.data.get("candidate_id") or item.data.get("token", ""))) == key
               for item in self._pending_network_prompts):
            return
        self._pending_network_prompts.append(event)

    def _show_next_network_prompt(self) -> None:
        if self.modal is not None or self._offline_busy():
            return
        node = self.network_node
        if node is None:
            self._pending_network_prompts.clear()
            return
        while self._pending_network_prompts:
            event = self._pending_network_prompts.pop(0)
            if event.type == "incoming_connection":
                candidate_id = str(event.data.get("candidate_id", ""))
                if node.candidate(candidate_id) is None:
                    continue
            elif event.type == "invite":
                if node.session is not None or node.is_connecting:
                    continue
            self._open_network_prompt(event)
            return

    def _handle_network_event(self, event: NetworkEvent) -> None:
        etype = event.type
        data = event.data
        node = self.network_node
        if etype in ("incoming_connection", "invite"):
            self._queue_or_open_network_prompt(event)
        elif etype == "incoming_auto_accepted":
            candidate_id = str(data.get("candidate_id", ""))
            self._close_incoming_prompt(candidate_id)
            self.toast("Входящее подключение принято автоматически.", "info")
        elif etype == "incoming_rejected":
            candidate_id = str(data.get("candidate_id", ""))
            self._close_incoming_prompt(candidate_id)
            if data.get("auto"):
                self.toast(
                    "Входящее подключение отклонено: " + str(data.get("reason", "")),
                    "info",
                )
        elif etype == "session_started":
            self._pending_network_prompts.clear()
            self._set_scene(self._make_network_game_scene(dict(data)))
        elif etype == "session_closed":
            scene = self.scene
            if isinstance(scene, NetworkGameScene):
                scene.handle_network_event(event, self)
            else:
                logger.info("Сессия закрыта: %s", data.get("reason", ""))
        elif etype == "peer_message":
            scene = self.scene
            if not isinstance(scene, NetworkGameScene) and node is not None and node.session is not None:
                self._open_network_session_from_node()
                scene = self.scene
            if isinstance(scene, NetworkGameScene):
                scene.handle_network_event(event, self)
        elif etype == "connect_failed":
            scene = self.scene
            if hasattr(scene, "handle_network_event"):
                scene.handle_network_event(event, self)
            else:
                self.toast(str(data.get("message", "Не удалось подключиться.")), "error")
        elif etype == "server_error":
            self.toast(
                "Входящие подключения недоступны: " + str(data.get("message", "")),
                "error",
            )
        elif etype == "discovery_error":
            self.toast(str(data.get("message", "Автопоиск недоступен.")), "error")
        else:
            logger.debug("Необработанное сетевое событие: %s", etype)

    def show_difficulty(self) -> None:
        """Открыть выбор уровня ИИ."""

        self._set_scene(
            DifficultyScene(self.settings.ai_level, self.settings.variant)
        )

    def start_ai_game(
        self,
        level: int | None = None,
        variant_key: str | None = None,
        *,
        position: Position | None = None,
        human_color: Color = WHITE,
        player_name: str | None = None,
        ai_name: str | None = None,
    ) -> None:
        """Начать новую партию против ИИ."""

        chosen_level = self.settings.ai_level if level is None else int(level)
        get_level(chosen_level)
        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        get_variant(chosen_variant)
        if human_color not in (WHITE, BLACK):
            raise ValueError(f"Неизвестный цвет игрока: {human_color!r}")
        chosen_name = normalize_player_name(
            player_name if player_name is not None else self.settings.player_name
        )
        chosen_ai_name = normalize_display_name(
            ai_name or f"ИИ (Уровень {chosen_level})"
        )
        players = {
            human_color: PlayerInfo(chosen_name, "human"),
            opponent(human_color): PlayerInfo(chosen_ai_name, "ai", chosen_level),
        }
        self.update_setting("ai_level", chosen_level)
        self.update_setting("variant", chosen_variant)
        session = GameSession(
            chosen_variant,
            initial_position=position,
            mode="ai",
            ai_level=chosen_level,
            human_color=human_color,
            players=players,
        )
        storage.clear_autosave(self.autosave_path)
        self._set_scene(GameScene(session))
        logger.info("Новая партия с ИИ: %s", session.summary())

    def start_pvp(
        self,
        variant_key: str | None = None,
        *,
        position: Position | None = None,
        human_color: Color = WHITE,
        white_name: str | None = None,
        black_name: str | None = None,
    ) -> None:
        """Начать новую локальную партию для двух игроков."""

        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        get_variant(chosen_variant)
        if human_color not in (WHITE, BLACK):
            raise ValueError(f"Неизвестный цвет первого игрока: {human_color!r}")
        if human_color == WHITE:
            default_white, default_black = "Игрок 1", "Игрок 2"
        else:
            default_black, default_white = "Игрок 1", "Игрок 2"
        players = {
            WHITE: PlayerInfo(normalize_player_name(white_name or default_white), "human"),
            BLACK: PlayerInfo(normalize_player_name(black_name or default_black), "human"),
        }
        self.update_setting("variant", chosen_variant)
        session = GameSession(
            chosen_variant,
            initial_position=position,
            mode="pvp",
            human_color=human_color,
            players=players,
        )
        storage.clear_autosave(self.autosave_path)
        self._set_scene(GameScene(session))
        logger.info("Новая партия вдвоём: %s", session.summary())

    # ------------------------------------------------------------------ выбор стороны
    def prepare_ai_game(
        self, level: int | None = None, variant_key: str | None = None,
        *, position=None,
    ) -> None:
        """Перейти к экрану выбора стороны перед партией с ИИ."""

        chosen_level = self.settings.ai_level if level is None else int(level)
        get_level(chosen_level)
        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        get_variant(chosen_variant)
        self.update_setting("ai_level", chosen_level)
        self.update_setting("variant", chosen_variant)
        from .side_choice import SideChoiceScene

        self._set_scene(SideChoiceScene(
            mode="ai", variant_key=chosen_variant, level=chosen_level,
            default_side=self.settings.default_side,
            position=position,
        ))

    def prepare_pvp(
        self, variant_key: str | None = None, *, position=None,
        first_name: str | None = None, second_name: str | None = None,
    ) -> None:
        """Перейти к экрану выбора стороны перед локальной партией."""

        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        get_variant(chosen_variant)
        from .side_choice import SideChoiceScene

        self._set_scene(SideChoiceScene(
            mode="pvp", variant_key=chosen_variant,
            default_side=self.settings.default_side,
            position=position, first_name=first_name, second_name=second_name,
        ))

    def resolve_side_choice(self, option: str) -> Color:
        """Превратить выбор «белыми/чёрными/случайно» в фактический цвет."""

        return resolve_side_option(normalize_side_option(option))

    def open_editor(
        self,
        board=None,
        turn: Color = WHITE,
        variant_key: str | None = None,
    ) -> None:
        """Открыть редактор поля (при необходимости — с текущей позицией)."""

        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        self._set_scene(EditorScene(board=board, turn=turn, variant_key=chosen_variant))

    # ------------------------------------------------------------------ сохранение, загрузка, автосохранение
    def autosave_current_game(self, *, scene: Scene | None = None) -> "Path | None":
        """Автосохранить текущую локальную партию (или итог в last_finished)."""

        if not self.settings.auto_save_on_exit:
            return None
        target_scene = scene if scene is not None else self.scene
        if not isinstance(target_scene, GameScene) or target_scene.session is None:
            return None
        session = target_scene.session
        try:
            if session.is_over:
                path = storage.save_game(session, self.last_finished_path)
                storage.clear_autosave(self.autosave_path)
            else:
                path = storage.autosave_game(session, self.autosave_path)
            self._last_autosave = time.monotonic()
            return path
        except OSError as exc:
            logger.warning("Не удалось автосохранить партию: %s", exc)
            return None

    def _maybe_prompt_resume(self) -> None:
        if self._resume_prompt_checked or self._is_first_run:
            return
        self._resume_prompt_checked = True
        if not self.settings.auto_save_on_exit or self.modal is not None:
            return
        session = storage.load_autosave(self.autosave_path)
        if session is None or session.is_over:
            return
        from .file_dialogs import ResumeGameModal

        self.open_modal(ResumeGameModal(self, session))

    def resume_autosave(self, session: GameSession) -> None:
        """Продолжить автосохранённую партию (вызывается из окна продолжения)."""

        self._resume_prompt_checked = True
        self._open_loaded_session(session, announce=False)

    def start_new_after_resume(self) -> None:
        """«Начать новую»: удалить автосохранение и вернуться к выбору игры."""

        storage.clear_autosave(self.autosave_path)
        self._resume_prompt_checked = True
        self.show_menu()
        self.toast("Автосохранение очищено. Выберите новую игру.", "info")

    def delete_autosave(self) -> None:
        """«Удалить»: очистить автосохранение."""

        storage.clear_autosave(self.autosave_path)
        self._resume_prompt_checked = True
        self.toast("Автосохранение удалено.", "info")

    def _open_loaded_session(
        self, session: GameSession, *, analysis: bool = False, announce: bool = False
    ) -> None:
        if analysis:
            from .analysis import AnalysisScene

            self._set_scene(AnalysisScene(session))
            if announce:
                self.toast("Партия открыта в режиме анализа.", "success")
            return
        if session.network_game:
            from .file_dialogs import SavedNetworkModal

            self.open_modal(SavedNetworkModal(self, session))
            return
        self.update_setting("variant", session.variant.key)
        self.update_setting("ai_level", session.ai_level)
        self._set_scene(GameScene(session))
        if announce:
            self.toast("Сохранённая партия загружена.", "success")
        logger.info("Партия загружена: %s", session.summary())

    def load_saved_game(
        self,
        announce: bool = True,
        *,
        path: Path | None = None,
        analysis: bool = False,
    ) -> bool:
        """Загрузить сохранённую партию из файла (или самую свежую)."""

        if path is None:
            games = storage.list_saved_games(self.data_dir)
            if not games:
                self.toast("Сохранённые партии не найдены.", "info")
                return False
            path = games[0].path
        try:
            session = load_game(path)
        except SaveError as exc:
            logger.warning("Не удалось загрузить партию: %s", exc)
            self.toast(str(exc), "error")
            return False
        except Exception as exc:  # noqa: BLE001 - не роняем приложение из-за файла
            logger.exception("Неожиданная ошибка загрузки партии")
            self.toast(f"Не удалось загрузить партию: {exc}", "error")
            return False
        self._open_loaded_session(session, analysis=analysis, announce=announce)
        return True

    def open_load_dialog(self) -> None:
        """Показать список сохранённых партий для продолжения или анализа."""

        games = storage.list_saved_games(self.data_dir)
        if not games:
            self.toast("Сохранённые партии не найдены.", "info")
            return
        from .file_dialogs import LoadGameModal

        self.open_modal(LoadGameModal(self, games))

    def open_save_dialog(self) -> None:
        """Открыть диалог ручного сохранения текущей партии."""

        scene = self.scene
        session = getattr(scene, "session", None)
        if session is None or not isinstance(scene, (GameScene, NetworkGameScene)):
            self.toast("Сохранять можно только активную партию.", "info")
            return
        if isinstance(scene, NetworkGameScene) and scene.phase == "finished":
            self.toast("Партия уже завершена.", "info")
            return
        from .file_dialogs import SaveGameDialog

        self.open_modal(SaveGameDialog(self))

    def open_analysis_after_network(self, session: GameSession) -> None:
        """Продолжить сохранённую сетевую партию в режиме анализа."""

        from .analysis import AnalysisScene

        self._set_scene(AnalysisScene(session))

    def continue_saved_offline(self, session: GameSession) -> None:
        """Продолжить сохранённую сетевую партию офлайн (обычная локальная партия)."""

        session.network_game = False
        self._set_scene(GameScene(session))
        self.toast("Сетевая партия продолжена офлайн.", "info")

    def save_current_game(self, filename: str, folder: str = "saves") -> str | None:
        """Сохранить текущую партию в выбранную папку. Вернуть текст ошибки или None."""

        scene = self.scene
        session = getattr(scene, "session", None)
        if session is None or not isinstance(scene, (GameScene, NetworkGameScene)):
            return "Нет активной партии для сохранения."
        if isinstance(scene, NetworkGameScene):
            session.network_game = True
        name = str(filename or "").strip()
        if not name:
            return "Введите имя файла."
        if "/" in name or "\\" in name or name in (".", ".."):
            return "Имя файла не должно содержать путь или косые черты."
        if not name.lower().endswith(".json"):
            name += ".json"
        folder_text = str(folder or "saves").strip().replace("\\", "/")
        while folder_text.startswith("./"):
            folder_text = folder_text[2:]
        if not folder_text:
            folder_text = "saves"
        folder_path = Path(folder_text)
        if folder_path.is_absolute() or ".." in folder_path.parts:
            return "Папка должна быть относительным путём внутри папки данных (например, saves)."
        target = self.data_dir / folder_path / name
        try:
            storage.save_game(session, target)
            removed = storage.prune_saved_games(
                self.data_dir, limit=storage.MAX_SAVED_GAMES, keep=target
            )
        except OSError as exc:
            logger.warning("Не удалось сохранить партию: %s", exc)
            return f"Не удалось сохранить партию: {exc}"
        display = target.relative_to(self.data_dir).as_posix()
        message = f"Партия сохранена: {display}"
        if removed:
            message += f" Удалены старые сохранения: {len(removed)}."
        self.toast(message, "success", duration=4.2)
        logger.info("Партия сохранена вручную: %s", display)
        return None

    # ------------------------------------------------------------------ первый запуск
    def finish_welcome(self, name: str | None, *, skipped: bool = False) -> bool:
        """Завершить приветственный экран и перейти в меню."""

        if not skipped:
            try:
                chosen = validate_player_name(name)
            except ValueError as exc:
                self.toast(str(exc), "error")
                return False
            self.update_setting("player_name", chosen)
        else:
            self._apply_player_name_to_network()
            self._mark_settings_dirty()
        self.flush_settings()
        self._is_first_run = False
        self._set_scene(MenuScene())
        self._maybe_prompt_resume()
        return True

    # ------------------------------------------------------------------ события
    def process_event(self, event: pg.event.Event) -> None:
        """Обработать одно событие Pygame (удобно для тестов)."""

        if event.type == pg.QUIT:
            self.request_exit()
            return
        if event.type == pg.VIDEORESIZE:
            if self.fullscreen:
                return
            target = (
                max(MIN_WINDOW_WIDTH, int(event.w)),
                max(MIN_WINDOW_HEIGHT, int(event.h)),
            )
            self._windowed_size = target
            if target != self.screen.get_size():
                self.screen = pg.display.set_mode(target, pg.RESIZABLE)
            self.settings.ui.window_width, self.settings.ui.window_height = target
            self._mark_settings_dirty()
            return
        if event.type in (pg.MOUSEMOTION, pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
            self.mouse_pos = event.pos
        if event.type == pg.KEYDOWN and event.key == pg.K_F11:
            self.toggle_fullscreen()
            return

        target_obj: Any = self.modal if self.modal is not None else self.scene
        if target_obj is None:
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            try:
                hit = target_obj.hit_action(event.pos)
            except AttributeError:
                hit = None
            if hit is not None:
                self.sound.play("click")
        if self.modal is not None:
            modal = self.modal
            modal.handle_event(event, self)
        elif self.scene is not None:
            self.scene.handle_event(event, self)

    def toggle_fullscreen(self) -> None:
        """Переключить полноэкранный режим (F11)."""

        self.fullscreen = not self.fullscreen
        if self.fullscreen:
            self._windowed_size = self.screen.get_size()
            self.screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
        else:
            self.screen = pg.display.set_mode(self._windowed_size, pg.RESIZABLE)
        self.settings.ui.fullscreen = bool(self.fullscreen)
        self._mark_settings_dirty()

    # ------------------------------------------------------------------ кадр
    def update(self, dt: float) -> None:
        """Обновить приложение на ``dt`` секунд."""

        dt = max(0.0, min(0.05, float(dt)))
        self.frame_time += dt
        now = time.monotonic()
        if self._settings_dirty and now >= self._settings_save_due:
            self.flush_settings()
        if now - self._last_periodic_save >= 60.0:
            self.save_all_state()
        if (
            self.settings.auto_save_on_exit
            and isinstance(self.scene, GameScene)
            and not self.scene.session.is_over
            and now - self._last_autosave >= 30.0
        ):
            self.autosave_current_game()
        # Сеть продолжает работать и во время модальных окон (авто-принятие,
        # приглашения, подтверждения ходов, чат), но сцены/ИИ стоят на паузе.
        if self.network_node is not None:
            self._sync_network_presence()
            self.network_node.update()
            for event in self.network_node.poll_events():
                self._handle_network_event(event)
        # Пока открыто модальное окно, партия «на паузе»: не применяем
        # результаты ИИ и не завершаем анимации, чтобы окно не перекрылось
        # неожиданным итогом партии. Часы и таймеры также стоят.
        if self.modal is None:
            self._show_next_network_prompt()
            self.ai_service.poll()
            if self.scene is not None:
                self.scene.update(dt, self)
        # Результат подсказки доставляем и при открытом модальном окне:
        # callback сам решит, показывать ли окно объяснения.
        try:
            self.hint_service.poll()
        except AttributeError:
            pass

    def render_frame(self, *, flip: bool = True) -> None:
        """Нарисовать текущий кадр (без обработки событий)."""

        palette = self.palette
        self.screen.fill(palette.bg)
        if self.scene is not None:
            self.scene.draw(self.screen, self)
        if self.modal is not None:
            self.modal.draw(self.screen, self)
        self._draw_toast()
        if flip:
            pg.display.flip()

    def run(self) -> None:
        """Главный цикл приложения."""

        try:
            while self.running:
                dt = self.clock.tick(60) / 1000.0
                for event in pg.event.get():
                    self.process_event(event)
                self.update(dt)
                self.render_frame()
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Освободить фоновый поток и ресурсы Pygame."""

        if self._closed:
            return
        if not self._force_exit:
            try:
                self.save_all_state()
            except Exception:  # pragma: no cover
                logger.debug("Ошибка сохранения состояния при выходе", exc_info=True)
        self._closed = True
        self.running = False
        try:
            self.hint_service.shutdown()
        except Exception:  # pragma: no cover
            logger.debug("Ошибка остановки службы подсказки", exc_info=True)
        try:
            self.ai_service.shutdown()
        except Exception:  # pragma: no cover
            logger.debug("Ошибка остановки AI-службы", exc_info=True)
        if self.network_node is not None:
            try:
                self.network_node.stop()
            except Exception:  # pragma: no cover
                logger.debug("Ошибка остановки сетевого слоя", exc_info=True)
        pg.quit()
        logger.info("Приложение остановлено")
