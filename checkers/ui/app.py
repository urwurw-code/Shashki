"""Приложение Pygame: окно, сцены, модальные окна, настройки и жизненный цикл."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import pygame as pg

from .. import __version__
from ..ai import get_level
from ..config import AppSettings, default_data_dir
from ..engine import WHITE, Color, Position, VARIANTS, get_variant
from ..game import GameSession, SaveError, load_game
from ..network import NetworkEvent, NetworkNode
from ..tutorial import LESSONS, TutorialProgress
from .ai_service import AIService
from .base import Modal, Scene
from .board_view import BoardRenderer
from .editor import EditorScene
from .game_screen import GameScene
from .menu import DifficultyScene, MenuScene
from .network_screens import (
    IncomingConnectionModal,
    InviteModal,
    NetworkGameScene,
    NetworkScene,
)
from .sound import SoundManager
from .theme import Palette, get_palette, mix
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
        size: tuple[int, int] = DEFAULT_WINDOW_SIZE,
        caption: str = "Шашки — классическая настольная игра",
        start_scene: str = "menu",
        enable_network: bool = True,
        network_options: dict[str, Any] | None = None,
        network_node: NetworkNode | None = None,
    ) -> None:
        self.data_dir: Path = Path(data_dir) if data_dir is not None else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.data_dir / "settings.json"
        self.save_path = self.data_dir / "game.json"
        self.position_path = self.data_dir / "position.json"
        self.tutorial_progress_path = self.data_dir / "tutorial_progress.json"
        self.tutorial_progress = TutorialProgress.load(self.tutorial_progress_path)

        self.settings: AppSettings = (
            settings.normalized() if settings is not None else AppSettings().load(self.settings_path)
        )
        try:
            self.settings.save(self.settings_path)
        except OSError:
            logger.warning("Не удалось сохранить настройки при запуске", exc_info=True)

        pg.mixer.pre_init(44100, -16, 2, 512)
        pg.init()
        self._windowed_size = (
            max(MIN_WINDOW_WIDTH, int(size[0])),
            max(MIN_WINDOW_HEIGHT, int(size[1])),
        )
        self.fullscreen = False
        self.screen = pg.display.set_mode(self._windowed_size, pg.RESIZABLE)
        pg.display.set_caption(caption)
        self._set_window_icon()

        self.fonts = FontBook()
        self.renderer = BoardRenderer()
        asset_dir = Path(__file__).resolve().parents[1] / "assets" / "sounds"
        self.sound = SoundManager(asset_dir, enabled=self.settings.sound)
        self.ai_service = AIService()
        self.network_node: NetworkNode | None = network_node
        if self.network_node is None and enable_network:
            self.network_node = NetworkNode(**(network_options or {}))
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

        if start_scene == "difficulty":
            self._set_scene(
                DifficultyScene(self.settings.ai_level, self.settings.variant)
            )
        elif start_scene == "editor":
            self._set_scene(
                EditorScene(variant_key=self.settings.variant)
            )
        else:
            self._set_scene(MenuScene())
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

        return get_palette(self.settings.theme)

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
        """Изменить настройку, применить её и сохранить на диск."""

        allowed = {
            "variant", "theme", "ai_level", "flip_board", "show_hints",
            "animations", "sound", "show_coordinates", "timers",
            "trainer",
        }
        if key not in allowed:
            return
        setattr(self.settings, key, value)
        self.settings = self.settings.normalized()
        if key == "sound":
            self.sound.set_enabled(self.settings.sound)
        try:
            self.settings.save(self.settings_path)
        except OSError:
            logger.warning("Не удалось сохранить настройки", exc_info=True)
            self.toast("Не удалось сохранить настройки на диск.", "error")

    # ------------------------------------------------------------------ сцены и модальные окна
    def _set_scene(self, scene: Scene) -> None:
        if self.scene is not None:
            self.scene.exit(self)
        self.ai_service.cancel()
        self.modal = None
        self.scene = scene
        self.mouse_pos = pg.mouse.get_pos() if pg.display.get_init() else (-1, -1)
        scene.enter(self)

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
        node.auto_accept_allowed = not offline_busy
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
    ) -> None:
        """Начать новую партию против ИИ."""

        chosen_level = self.settings.ai_level if level is None else int(level)
        get_level(chosen_level)
        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        get_variant(chosen_variant)
        self.update_setting("ai_level", chosen_level)
        self.update_setting("variant", chosen_variant)
        session = GameSession(
            chosen_variant,
            initial_position=position,
            mode="ai",
            ai_level=chosen_level,
            human_color=human_color,
        )
        self._set_scene(GameScene(session))
        logger.info("Новая партия с ИИ: %s", session.summary())

    def start_pvp(
        self,
        variant_key: str | None = None,
        *,
        position: Position | None = None,
    ) -> None:
        """Начать новую локальную партию для двух игроков."""

        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        get_variant(chosen_variant)
        self.update_setting("variant", chosen_variant)
        session = GameSession(
            chosen_variant,
            initial_position=position,
            mode="pvp",
        )
        self._set_scene(GameScene(session))
        logger.info("Новая партия вдвоём: %s", session.summary())

    def open_editor(
        self,
        board=None,
        turn: Color = WHITE,
        variant_key: str | None = None,
    ) -> None:
        """Открыть редактор поля (при необходимости — с текущей позицией)."""

        chosen_variant = variant_key if variant_key in VARIANTS else self.settings.variant
        self._set_scene(EditorScene(board=board, turn=turn, variant_key=chosen_variant))

    def load_saved_game(self, announce: bool = True) -> bool:
        """Загрузить партию из файла сохранения и открыть игровой экран."""

        try:
            session = load_game(self.save_path)
        except SaveError as exc:
            logger.warning("Не удалось загрузить партию: %s", exc)
            self.toast(str(exc), "error")
            return False
        except Exception as exc:  # noqa: BLE001 - не роняем приложение из-за файла
            logger.exception("Неожиданная ошибка загрузки партии")
            self.toast(f"Не удалось загрузить партию: {exc}", "error")
            return False
        self.update_setting("variant", session.variant.key)
        self.update_setting("ai_level", session.ai_level)
        self._set_scene(GameScene(session))
        if announce:
            self.toast("Сохранённая партия загружена.", "success")
        logger.info("Партия загружена: %s", session.summary())
        return True

    # ------------------------------------------------------------------ события
    def process_event(self, event: pg.event.Event) -> None:
        """Обработать одно событие Pygame (удобно для тестов)."""

        if event.type == pg.QUIT:
            self.running = False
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

    # ------------------------------------------------------------------ кадр
    def update(self, dt: float) -> None:
        """Обновить приложение на ``dt`` секунд."""

        dt = max(0.0, min(0.05, float(dt)))
        self.frame_time += dt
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
        self._closed = True
        self.running = False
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
