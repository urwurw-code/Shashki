"""Базовые классы сцен и модальных окон."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame as pg

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class HitMixin:
    """Список кликабельных прямоугольников, зарегистрированных при отрисовке."""

    def __init__(self) -> None:
        self.hits: list[tuple[pg.Rect, str]] = []

    def reset_hits(self) -> None:
        """Очистить области перед очередным кадром."""

        self.hits.clear()

    def register_hit(self, action: str, rect: pg.Rect) -> None:
        """Запомнить действие для прямоугольника."""

        self.hits.append((pg.Rect(rect), action))

    def remove_hit(self, action: str) -> None:
        """Удалить область действия (например, для отключённой кнопки)."""

        self.hits = [(rect, act) for rect, act in self.hits if act != action]

    def hit_action(self, pos: tuple[int, int]) -> str | None:
        """Действие под точкой; приоритет у последних нарисованных элементов."""

        for rect, action in reversed(self.hits):
            if rect.collidepoint(pos):
                return action
        return None

    def is_hovered(self, rect: pg.Rect, app: "App") -> bool:
        """Наведён ли курсор на прямоугольник."""

        return rect.collidepoint(app.mouse_pos)


class Scene(HitMixin):
    """Базовая сцена приложения."""

    def __init__(self) -> None:
        super().__init__()

    def enter(self, app: "App") -> None:
        """Вызывается при показе сцены."""

        self.reset_hits()

    def exit(self, app: "App") -> None:
        """Вызывается при уходе со сцены."""

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        """Обработать событие Pygame."""

    def update(self, dt: float, app: "App") -> None:
        """Обновить состояние сцены."""

    def draw(self, surface: pg.Surface, app: "App") -> None:
        """Нарисовать сцену."""

    def on_action(self, action: str, app: "App") -> None:
        """Выполнить действие, зарегистрированное кнопкой."""


class Modal(HitMixin):
    """Базовое модальное окно с затемнением фона."""

    close_on_outside = False

    def __init__(self) -> None:
        super().__init__()
        self.card = pg.Rect(0, 0, 0, 0)

    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        """Закрытие по Esc, клик по кнопке или вне карточки."""

        if event.type == pg.KEYDOWN:
            if event.key == pg.K_ESCAPE:
                self.on_escape(app)
            elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.on_enter(app)
        elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)
            elif self.close_on_outside and not self.card.collidepoint(event.pos):
                self.on_action("close", app)

    def start_frame(self, surface: pg.Surface) -> None:
        """Сбросить области и вернуть размеры экрана."""

        self.reset_hits()

    def on_action(self, action: str, app: "App") -> None:
        """Обработать действие модального окна."""

    def on_escape(self, app: "App") -> None:
        """Поведение по Esc по умолчанию — закрыть окно."""

        self.close(app)

    def on_enter(self, app: "App") -> None:
        """Поведение по Enter по умолчанию — ничего."""

    def close(self, app: "App") -> None:
        """Закрыть это окно, если оно всё ещё открыто."""

        if app.modal is self:
            app.close_modal()

    def draw(self, surface: pg.Surface, app: "App") -> None:
        """Нарисовать содержимое окна."""
