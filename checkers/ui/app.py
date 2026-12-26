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
from .ai_service import AIService
from .base import Modal, Scene
from .board_view import BoardRenderer
from .editor import EditorScene
from .game_screen import GameScene
from .menu import DifficultyScene, MenuScene
from .sound import SoundManager
from .theme import Palette, get_palette, mix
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
    ) -> None:
        self.data_dir: Path = Path(data_dir) if data_dir is not None else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.data_dir / "settings.json"
        self.save_path = self.data_dir / "game.json"
        self.position_path = self.data_dir / "position.json"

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
        # Пока открыто модальное окно, партия «на паузе»: не применяем
        # результаты ИИ и не завершаем анимации, чтобы окно не перекрылось
        # неожиданным итогом партии. Часы и таймеры также стоят.
        if self.modal is None:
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
        pg.quit()
        logger.info("Приложение остановлено")
