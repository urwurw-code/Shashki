"""Игровой экран: доска, часы, история, ИИ, отмена хода и сохранение."""

from __future__ import annotations

import logging
import random
import time
from typing import TYPE_CHECKING

import pygame as pg

from .. import storage
from ..ai import grade_move
from ..ai.hint import HintResult, explain_hint
from ..engine import (
    BLACK,
    WHITE,
    Coord,
    Move,
    Outcome,
    opponent,
)
from ..game import GameSession, SideSwitchEntry
from ..sides import color_word, instrumental_color
from .base import Scene
from .board_view import BoardGeometry, MoveAnimation, make_geometry
from .modals import (
    ConfirmModal,
    GameMenuModal,
    HintModal,
    ResultModal,
    RouteChoiceModal,
)
from .theme import ColorRGB, mix
from .topbar import draw_top_bar, handle_common_action
from .widgets import (
    draw_button,
    draw_pill,
    draw_shadow,
    draw_spinner,
    format_time,
    paint_background,
    rounded,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

logger = logging.getLogger(__name__)


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _plural_pieces(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "шашка"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "шашки"
    return "шашек"


def _plural_moves(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "ход"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "хода"
    return "ходов"


class GameScene(Scene):
    """Экран одной партии."""

    def __init__(self, session: GameSession) -> None:
        super().__init__()
        self.session = session
        self.selected: Coord | None = None
        self._selection_moves: list[Move] = []
        self._legal_all: list[Move] = []
        self._capture_origins: set[Coord] = set()
        self._unfiltered_capture_origins: set[Coord] = set()
        self.cursor: Coord | None = None
        self.keyboard_mode = False
        self.anim: MoveAnimation | None = None
        self.promo_flash: tuple[Coord, float] | None = None
        self.ai_thinking = False
        self.ai_started = 0.0
        self.hint_thinking = False
        self.hint_move: Move | None = None
        self.hint_result: HintResult | None = None
        self._geometry: BoardGeometry | None = None
        self._result_announced: Outcome | None = None
        self._active = False
        self._last_now = time.monotonic()
        self._refresh_hints()

    # ------------------------------------------------------------------ жизненный цикл
    def enter(self, app: "App") -> None:
        super().enter(app)
        self._active = True
        self.anim = None
        self.promo_flash = None
        self.ai_thinking = False
        self.hint_thinking = False
        self.hint_move = None
        self.hint_result = None
        self._last_now = time.monotonic()
        self._refresh_hints()
        if self.session.is_over:
            self._handle_game_over(app)
        elif self.session.is_ai_turn:
            self._start_ai(app)

    def exit(self, app: "App") -> None:
        self._active = False
        app.ai_service.cancel()
        app.hint_service.cancel()
        self.ai_thinking = False
        self.hint_thinking = False
        self.anim = None

    def _refresh_hints(self) -> None:
        if self.session.is_over:
            self._legal_all = []
            self._capture_origins = set()
            self._unfiltered_capture_origins = set()
        else:
            self._legal_all = self.session.legal_moves()
            self._capture_origins = {
                move.start for move in self._legal_all if move.is_capture
            }
            if self.session.variant.is_strict_russian:
                raw = self.session.rules.legal_moves(
                    self.session.position, enforce_capture_limit=False
                )
                self._unfiltered_capture_origins = {
                    move.start for move in raw if move.is_capture
                }
            else:
                self._unfiltered_capture_origins = set()

    def _clear_hint(self) -> None:
        self.hint_thinking = False
        self.hint_move = None
        self.hint_result = None

    def _clear_selection(self) -> None:
        self.selected = None
        self._selection_moves = []

    @property
    def _interactive(self) -> bool:
        return (
            self._active
            and not self.session.is_over
            and self.anim is None
            and not self.session.is_ai_turn
            and not self.ai_thinking
        )

    @property
    def can_switch_sides(self) -> bool:
        """Доступна ли кнопка «Сменить сторону» в меню партии."""

        return bool(self._active and self.session.can_switch_sides)

    @property
    def side_switch_hint(self) -> str:
        if self.session.network_game:
            return "В сетевой партии смена стороны недоступна"
        if self.session.is_over:
            return "Смена стороны недоступна после окончания партии"
        return ""

    # ------------------------------------------------------------------ события
    def handle_event(self, event: pg.event.Event, app: "App") -> None:
        if event.type == pg.MOUSEMOTION:
            if self.keyboard_mode:
                self.keyboard_mode = False
            return
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = self.hit_action(event.pos)
            if action is not None:
                self.on_action(action, app)
                return
            if self._geometry is not None:
                coord = self._geometry.coord_at(event.pos)
                if coord is not None:
                    self.keyboard_mode = False
                    self.cursor = None
                    self._handle_board_click(coord, app)
            return
        if event.type != pg.KEYDOWN:
            return
        key = event.key
        if key == pg.K_ESCAPE:
            if self.selected is not None or self.cursor is not None:
                self._clear_selection()
                self.cursor = None
                self.keyboard_mode = False
            else:
                self._request_menu(app)
        elif key == pg.K_u:
            self._undo(app)
        elif key == pg.K_f:
            self.on_action("flip", app)
        elif key == pg.K_n:
            self._new_game(app)
        elif app.is_hint_key(event):
            self._request_hint(app)
        elif key in (pg.K_LEFT, pg.K_a):
            self._move_cursor(0, -1, app)
        elif key in (pg.K_RIGHT, pg.K_d):
            self._move_cursor(0, 1, app)
        elif key in (pg.K_UP, pg.K_w):
            self._move_cursor(-1, 0, app)
        elif key in (pg.K_DOWN, pg.K_s):
            self._move_cursor(1, 0, app)
        elif key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
            self._activate_cursor(app)

    def on_action(self, action: str, app: "App") -> None:
        if handle_common_action(action, app):
            return
        if action == "flip":
            app.update_setting("flip_board", not app.settings.flip_board)
        elif action == "undo":
            self._undo(app)
        elif action == "hint":
            self._request_hint(app)
        elif action == "pause":
            app.open_modal(GameMenuModal())
        elif action == "new":
            self._new_game(app)
        elif action == "resign":
            self._resign(app)
        elif action == "save":
            self._save(app)
        elif action == "load":
            self._load(app)
        elif action == "editor":
            self._open_editor(app)
        elif action == "menu":
            self._request_menu(app)

    # ------------------------------------------------------------------ клики по доске
    def _handle_board_click(self, coord: Coord, app: "App") -> None:
        if not self._interactive:
            return
        board = self.session.position.board
        piece = board.at(coord)
        turn = self.session.turn

        if piece is not None and piece.color == turn:
            if self.selected == coord:
                self._clear_selection()
                return
            self.selected = coord
            self._selection_moves = [m for m in self._legal_all if m.start == coord]
            self.hint_move = None
            if not self._selection_moves:
                if self._capture_origins:
                    if (
                        self.session.variant.is_strict_russian
                        and coord in self._unfiltered_capture_origins
                    ):
                        app.toast(
                            "По строгим правилам вы обязаны бить максимальное количество шашек",
                            "info",
                        )
                    else:
                        app.toast(
                            "Сейчас обязательно взятие — выберите шашку с красным контуром.",
                            "info",
                        )
                else:
                    app.toast("У этой шашки нет допустимых ходов.", "info")
            return

        if self.selected is not None:
            candidates = [m for m in self._selection_moves if m.end == coord]
            if candidates:
                self._request_move_choice(candidates, app)
                return
            self._clear_selection()

    def switch_sides(self, app: "App") -> None:
        """Сменить стороны в локальной партии или игре против ИИ.

        Позиция, очередь хода и часы сохраняются; меняется только то, кто
        играет белыми и чёрными. В игре с ИИ после смены ход автоматически
        передаётся компьютеру, если его очередь.
        """

        if not self._active:
            return
        if not self.session.can_switch_sides:
            hint = self.side_switch_hint or "Смена стороны сейчас недоступна."
            app.toast(hint, "info")
            return
        app.ai_service.cancel()
        app.hint_service.cancel()
        self.ai_thinking = False
        self._clear_hint()
        self.anim = None
        self.promo_flash = None
        self._clear_selection()
        self.cursor = None
        self.keyboard_mode = False
        self._refresh_hints()
        try:
            self.session.switch_sides()
        except ValueError as exc:
            logger.info("Смена стороны недоступна: %s", exc)
            return
        self._refresh_hints()
        if self.session.mode == "ai":
            message = (
                "Стороны изменены. Теперь вы играете "
                f"{instrumental_color(self.session.human_color)}."
            )
        else:
            p = self.session.players
            message = (
                f"Стороны изменены. Теперь {p[WHITE].name} играет белыми, "
                f"{p[BLACK].name} — чёрными."
            )
        app.toast(message, "info", duration=4.0)
        app.sound.play("click")
        if hasattr(app, "autosave_current_game"):
            app.autosave_current_game()
        if self.session.is_ai_turn:
            self._start_ai(app)

    def _request_hint(self, app: "App") -> None:
        """Запустить/перезапустить фоновую высокоинтеллектуальную подсказку."""

        if self.session.is_over:
            return
        if not app.settings.hint_enabled:
            app.toast("Подсказка отключена в настройках.", "info")
            return
        if app.settings.hint_only_in_tutorial:
            app.toast("Подсказка включена только в обучении.", "info")
            return
        if self.session.network_game:
            app.toast("Подсказка отключена в сетевой игре", "info")
            return
        if not self._interactive:
            if self.ai_thinking:
                app.toast("Дождитесь ответа ИИ — затем подсказка будет доступна.", "info")
            return
        if self.hint_thinking:
            # Повторное нажатие H или кнопки во время расчёта: отмена и пересчёт.
            app.hint_service.cancel()
            self.hint_thinking = False
            self.hint_move = None
            self.hint_result = None
        else:
            remaining = app.hint_cooldown_left() if hasattr(app, "hint_cooldown_left") else 0.0
            if remaining > 0.0:
                app.toast(
                    f"Подсказка будет доступна через {remaining:.1f} с.", "info"
                )
                return
            if hasattr(app, "mark_hint_request"):
                app.mark_hint_request()
        position = self.session.position
        self.hint_thinking = True
        self.hint_move = None
        self.hint_result = None
        budget = float(getattr(app.settings, "hint_time_budget", 2.0))

        def on_result(result: HintResult) -> None:
            self.hint_thinking = False
            if (
                not self._active
                or self.session.position != position
                or self.session.is_over
                or self.anim is not None
            ):
                return
            canonical = self.session.rules.find_legal(
                self.session.position, result.move
            )
            if canonical is None:
                return
            result.move = canonical
            canonical_alternatives: list[Move] = []
            for alternative in result.alternatives:
                found = self.session.rules.find_legal(
                    self.session.position, alternative
                )
                if found is not None:
                    canonical_alternatives.append(found)
            result.alternatives = canonical_alternatives
            self.hint_move = canonical
            self.hint_result = result
            self._palette = app.palette
            text = self._format_hint_text(result, app)
            app.sound.play("click")
            if app.modal is None:
                app.open_modal(HintModal(canonical.notation(), text, result=result))
            else:
                app.toast("Подсказка готова — закройте окно, чтобы увидеть стрелку.", "info")

        def on_error(exc: BaseException) -> None:
            self.hint_thinking = False
            if self._active and self._interactive:
                logger.warning("Не удалось получить подсказку: %s", exc)
                app.toast(f"Не удалось получить подсказку: {exc}", "error")

        try:
            app.hint_service.request(
                position, self.session.variant.key,
                time_budget=budget, on_result=on_result, on_error=on_error,
            )
        except Exception as exc:  # noqa: BLE001
            self.hint_thinking = False
            logger.warning("Не удалось запустить подсказку: %s", exc)
            app.toast(f"Не удалось запустить подсказку: {exc}", "error")

    def _format_hint_text(self, result: HintResult, app: "App") -> str:
        if app.settings.hint_show_explanation:
            if app.settings.hint_show_eval:
                text = result.explanation
            else:
                text = explain_hint(
                    self.session.rules, self.session.position, result,
                    show_eval=False,
                )
        elif result.is_forced_loss:
            text = (
                f"Позиция проигрышная, лучший ход — {result.notation}, "
                f"оценка: {result.eval:.2f}."
            )
        else:
            text = f"Рекомендуемый ход: {result.notation}."
            if app.settings.hint_show_eval:
                text += f" Оценка: {result.eval:+.2f}."
        if result.alternatives:
            alternatives = ", ".join(move.notation() for move in result.alternatives)
            text += f"\n\nРавноценные ходы: {alternatives}."
        return text

    def _request_move_choice(self, candidates: list[Move], app: "App") -> None:
        # Разные пути, приводящие к одной и той же позиции, не различаем.
        unique: list[Move] = []
        seen: set[tuple[frozenset[Coord], Coord, bool]] = set()
        for move in candidates:
            key = (frozenset(move.captures), move.end, move.promoted)
            if key not in seen:
                seen.add(key)
                unique.append(move)
        if len(unique) == 1:
            self._human_play(unique[0], app)
        else:
            app.open_modal(
                RouteChoiceModal(unique, lambda chosen: self._human_play(chosen, app))
            )

    def _human_play(self, move: Move, app: "App") -> None:
        if not self._interactive:
            return
        canonical = self.session.rules.find_legal(self.session.position, move)
        if canonical is None:
            app.toast("Этот ход больше недоступен.", "error")
            return
        self._apply_and_play(canonical, by_ai=False, app=app)

    # ------------------------------------------------------------------ клавиатурная навигация
    def _first_cursor_coord(self) -> Coord:
        # Предпочитаем шашку, которой есть куда ходить; иначе — первую шашку.
        own_moves = [m.start for m in self._legal_all]
        if self.selected is not None and self.selected in own_moves:
            return self.selected
        if own_moves:
            return own_moves[0]
        own = self.session.position.board.coords_of(self.session.turn)
        return own[0] if own else (4, 3)

    def _move_cursor(self, d_view_row: int, d_view_col: int, app: "App") -> None:
        if not self._interactive:
            return
        self.keyboard_mode = True
        if self.cursor is None:
            self.cursor = self._first_cursor_coord()
            app.sound.play("click")
            return
        if self._geometry is not None:
            vr, vc = self._geometry.coord_to_view(self.cursor)
            vr = (vr + d_view_row) % 8
            vc = (vc + d_view_col) % 8
            self.cursor = self._geometry.view_to_coord(vr, vc)
        else:
            self.cursor = (
                (self.cursor[0] + d_view_row) % 8,
                (self.cursor[1] + d_view_col) % 8,
            )
        app.sound.play("click")

    def _activate_cursor(self, app: "App") -> None:
        if not self._interactive:
            return
        if self.cursor is None:
            self.keyboard_mode = True
            self.cursor = self._first_cursor_coord()
            return
        self._handle_board_click(self.cursor, app)

    # ------------------------------------------------------------------ применение хода
    def _sound_for_move(self, move: Move, app: "App") -> None:
        app.sound.play("capture" if move.is_capture else "move")

    def _apply_and_play(
        self, move: Move, *, by_ai: bool, app: "App"
    ) -> None:
        before = self.session.position
        canonical = self.session.rules.find_legal(before, move)
        if canonical is None:
            raise ValueError("Попытка применить недопустимый ход")
        trainer_grade = None
        if app.settings.trainer and not by_ai:
            try:
                trainer_grade = grade_move(self.session.rules, before, canonical)
            except ValueError:
                trainer_grade = None
        if self.hint_thinking:
            app.hint_service.cancel()
        self._clear_hint()
        self.session.apply_move(canonical, by_ai=by_ai)
        if hasattr(app, "autosave_current_game"):
            app.autosave_current_game()
        self._clear_selection()
        self.cursor = None
        self.keyboard_mode = False
        self.promo_flash = None
        self._refresh_hints()
        self._sound_for_move(canonical, app)
        if trainer_grade is not None:
            if trainer_grade.grade in ("Отлично", "Хорошо"):
                kind = "success"
            elif trainer_grade.grade == "Неточно":
                kind = "info"
            else:
                kind = "error"
            logger.info(
                "Тренер: %s — %s (ход %s)",
                trainer_grade.grade, trainer_grade.comment, canonical.notation(),
            )
            app.toast(
                f"Тренер: {trainer_grade.grade} — {trainer_grade.comment}",
                kind, duration=5.5,
            )
        if app.settings.animations:
            self.anim = MoveAnimation(
                before=before,
                move=canonical,
                started=time.monotonic(),
                segment_time=0.24 if canonical.is_capture else 0.20,
            )
            # Звук превращения прозвучит в момент завершения хода.
        else:
            self.anim = None
            if canonical.promoted:
                app.sound.play("king")
            self._after_turn_settled(app, canonical)

    def _finish_animation(self, app: "App") -> None:
        anim = self.anim
        if anim is None:
            return
        self.anim = None
        move = anim.move
        if move.promoted:
            self.promo_flash = (move.end, time.monotonic())
            app.sound.play("king")
        self._after_turn_settled(app, move)

    def _after_turn_settled(self, app: "App", move: Move | None = None) -> None:
        if not self._active:
            return
        if self.session.is_over:
            self._handle_game_over(app)
            return
        if self.session.is_ai_turn:
            self._start_ai(app)

    # ------------------------------------------------------------------ ИИ
    def _start_ai(self, app: "App") -> None:
        if self.ai_thinking or not self.session.is_ai_turn or self.session.is_over:
            return
        self.ai_thinking = True
        self.ai_started = time.monotonic()

        def on_result(move: Move) -> None:
            self.ai_thinking = False
            if not self._active or self.session.is_over or not self.session.is_ai_turn:
                return
            canonical = self.session.rules.find_legal(self.session.position, move)
            if canonical is None or self.anim is not None:
                return
            self._apply_and_play(canonical, by_ai=True, app=app)

        def on_error(exc: BaseException) -> None:
            self.ai_thinking = False
            if not self._active or self.session.is_over or not self.session.is_ai_turn:
                return
            logger.error("ИИ не смог выбрать ход: %s", exc)
            app.toast(
                "Не удалось рассчитать ход ИИ — выбран случайный допустимый ход.",
                "error",
            )
            moves = self.session.legal_moves()
            if moves:
                self._apply_and_play(random.choice(moves), by_ai=True, app=app)

        app.ai_service.request(
            self.session.position,
            self.session.variant.key,
            self.session.ai_level,
            on_result=on_result,
            on_error=on_error,
        )

    # ------------------------------------------------------------------ результат
    def _result_presentation(
        self, outcome: Outcome
    ) -> tuple[str, str, str, ColorRGB]:
        palette = self.app_palette
        session = self.session
        winner = outcome.winner
        if session.mode == "ai":
            human = session.human_color
            if winner is None:
                title, icon, accent = "Ничья", "users", palette.teal
            elif winner == human:
                title, icon, accent = "Вы победили!", "crown", palette.accent
            else:
                title, icon, accent = "Вы проиграли", "flag", palette.danger
        else:
            if winner is None:
                title, icon, accent = "Ничья", "users", palette.teal
            else:
                title = "Победа белых" if winner == WHITE else "Победа чёрных"
                icon, accent = "crown", palette.accent

        reason = outcome.reason
        if reason == "resign":
            resigner = opponent(winner) if winner is not None else session.turn
            if session.mode == "ai":
                text = "Вы сдались." if resigner == session.human_color else "ИИ сдался."
            else:
                text = "Белые сдались." if resigner == WHITE else "Чёрные сдались."
        elif reason == "no_moves":
            if session.variant.is_podavki:
                winner_color = winner if winner is not None else session.turn
                loser = opponent(winner_color)
                if session.mode == "ai":
                    text = (
                        "У вас не осталось допустимых ходов — в поддавках это победа."
                        if winner_color == session.human_color
                        else "У ИИ не осталось допустимых ходов — в поддавках побеждает он."
                    )
                else:
                    text = (
                        f"У {session.players[loser].name} не осталось допустимых ходов — "
                        f"в поддавках побеждает {session.players[winner_color].name}."
                    )
            else:
                loser = session.turn
                if session.mode == "ai":
                    text = (
                        "У вас не осталось допустимых ходов."
                        if loser == session.human_color
                        else "У ИИ не осталось допустимых ходов."
                    )
                else:
                    text = (
                        "У белых не осталось допустимых ходов."
                        if loser == WHITE
                        else "У чёрных не осталось допустимых ходов."
                    )
        elif reason == "repetition":
            text = "Позиция повторилась трижды — зафиксирована ничья."
        elif reason == "king_only":
            text = (
                f"{session.variant.king_only_draw_plies // 2} ходов только дамками "
                "без взятий — зафиксирована ничья."
            )
        elif reason == "quiet_limit":
            text = (
                "15 ходов каждой стороны без взятия — "
                "в поддавках зафиксирована ничья."
            )
        else:
            text = "Партия завершена."
        return title, text, icon, accent

    @property
    def app_palette(self):
        """Палитра текущего приложения (устанавливается в enter/draw)."""

        return self._palette

    def _handle_game_over(self, app: "App") -> None:
        outcome = self.session.outcome
        if outcome is None or not self._active:
            return
        if self._result_announced == outcome:
            return
        self._result_announced = outcome
        if hasattr(app, "autosave_current_game"):
            # Сдача и другие пути окончания партии тоже переносят автосейв
            # в saves/last_finished.json и убирают autosave.json.
            app.autosave_current_game()
        self.anim = None
        self.ai_thinking = False
        self._clear_hint()
        app.ai_service.cancel()
        app.hint_service.cancel()
        self._clear_selection()
        self.cursor = None
        self._refresh_hints()
        self._palette = app.palette
        title, reason, icon, accent = self._result_presentation(outcome)
        if self.session.mode == "ai":
            if outcome.winner is None:
                sound = "move"
            elif outcome.winner == self.session.human_color:
                sound = "win"
            else:
                sound = "lose"
        else:
            sound = "win"
        app.sound.play(sound)

        session = self.session

        def rematch() -> None:
            if session.mode == "ai":
                app.prepare_ai_game(session.ai_level, session.variant.key)
            else:
                app.prepare_pvp(
                    session.variant.key,
                    first_name=session.players[session.human_color].name,
                    second_name=session.players[opponent(session.human_color)].name,
                )

        app.open_modal(
            ResultModal(
                title, reason, icon=icon, accent=accent,
                on_rematch=rematch, on_menu=app.show_menu,
            )
        )

    # ------------------------------------------------------------------ действия
    def _undo(self, app: "App") -> None:
        if self.session.is_resigned:
            app.toast("После сдачи отмена недоступна. Начните новую партию.", "info")
            return
        if not self.session.can_undo():
            app.toast("Отменять пока нечего.", "info")
            return
        app.ai_service.cancel()
        app.hint_service.cancel()
        self.ai_thinking = False
        self._clear_hint()
        self.anim = None
        self.promo_flash = None
        before_len = len(self.session.timeline)
        removed_entry = self.session.undo()
        undone = before_len - len(self.session.timeline)
        self._result_announced = None
        self._clear_selection()
        self.cursor = None
        self.keyboard_mode = False
        self._refresh_hints()
        app.sound.play("undo")
        if hasattr(app, "autosave_current_game"):
            app.autosave_current_game()
        if isinstance(removed_entry, SideSwitchEntry):
            app.toast("Смена стороны отменена.", "info")
        elif undone <= 1:
            app.toast("Ход отменён.", "info")
        else:
            app.toast(f"Отменено ходов: {undone}.", "info")
        if self.session.is_ai_turn and not self.session.is_over:
            self._start_ai(app)

    def _restart_same(self, app: "App") -> None:
        session = self.session
        if session.mode == "ai":
            app.prepare_ai_game(session.ai_level, session.variant.key)
        else:
            app.prepare_pvp(
                session.variant.key,
                first_name=session.players[session.human_color].name,
                second_name=session.players[opponent(session.human_color)].name,
            )

    def _new_game(self, app: "App") -> None:
        if self.session.history or self.session.is_over:
            app.open_modal(
                ConfirmModal(
                    "Начать новую партию?",
                    "Текущая партия будет потеряна. Новая игра начнётся с теми же "
                    "правилами, режимом и уровнем ИИ.",
                    lambda a: self._restart_same(a),
                    confirm_label="Новая партия", cancel_label="Отмена",
                    icon="refresh",
                )
            )
        else:
            self._restart_same(app)

    def _resign(self, app: "App") -> None:
        if self.session.is_over:
            return
        if self.session.mode == "ai":
            resigner = self.session.human_color
            message = "Вы уверены, что хотите сдаться? Партия завершится победой ИИ."
        else:
            resigner = self.session.turn
            message = (
                "Вы уверены, что хотите сдаться? Победа достанется сопернику."
            )

        def do_resign(a: "App") -> None:
            if self.session.is_over:
                return
            a.ai_service.cancel()
            a.hint_service.cancel()
            self.ai_thinking = False
            self.anim = None
            try:
                self.session.resign(resigner)
            except ValueError:
                return
            self._clear_selection()
            self.cursor = None
            self._refresh_hints()
            self._handle_game_over(a)

        app.open_modal(
            ConfirmModal(
                "Сдаться?", message, do_resign,
                confirm_label="Сдаться", cancel_label="Продолжить игру",
                icon="flag", style="danger",
            )
        )

    def _save(self, app: "App") -> None:
        app.open_save_dialog()

    def _load(self, app: "App") -> None:
        app.open_load_dialog()

    def _open_editor(self, app: "App") -> None:
        session = self.session

        def open_it(a: "App") -> None:
            a.open_editor(
                board=session.position.board,
                turn=session.position.turn,
                variant_key=session.variant.key,
            )

        if session.history and not session.is_over:
            app.open_modal(
                ConfirmModal(
                    "Открыть редактор поля?",
                    "Текущая партия не сохранится. Её позиция будет перенесена в редактор.",
                    open_it, confirm_label="Открыть редактор",
                    cancel_label="Остаться в партии", icon="edit",
                )
            )
        else:
            open_it(app)

    def _request_menu(self, app: "App") -> None:
        if self.session.history and not self.session.is_over:
            saved_note = (
                "Партия будет автоматически сохранена для продолжения."
                if app.settings.auto_save_on_exit
                else "Автосохранение отключено — текущая партия не сохранится."
            )
            app.open_modal(
                ConfirmModal(
                    "Выйти в главное меню?",
                    saved_note,
                    lambda a: a.show_menu(),
                    confirm_label="Выйти в меню", cancel_label="Остаться",
                    icon="home",
                )
            )
        else:
            app.show_menu()

    # ------------------------------------------------------------------ обновление
    def update(self, dt: float, app: "App") -> None:
        self._palette = app.palette
        now = time.monotonic()
        self._last_now = now
        if self.promo_flash is not None and now - self.promo_flash[1] > 0.78:
            self.promo_flash = None
        if self.anim is not None and self.anim.finished(now):
            self._finish_animation(app)
        if (
            self._active
            and app.modal is None
            and not self.session.is_over
            and app.settings.timers
        ):
            self.session.tick(dt)

    # ------------------------------------------------------------------ отрисовка
    def draw(self, surface: pg.Surface, app: "App") -> None:
        self.reset_hits()
        self._palette = app.palette
        palette, book = app.palette, app.fonts
        paint_background(surface, palette, app)
        width, height = surface.get_size()
        # Пока открыто модальное окно, кадр партии «заморожен»: update() не
        # вызывается, поэтому используем время последнего обновления.
        now = self._last_now if app.modal is not None else time.monotonic()

        compact_top = width < 1130
        if compact_top:
            right_actions = (
                ("pause", "", "pause"),
                ("flip", "", "flip"),
                ("editor", "", "edit"),
                ("rules", "", "book"),
                ("settings", "", "gear"),
                ("menu", "", "home"),
            )
        else:
            right_actions = (
                ("pause", "Пауза", "pause"),
                ("flip", "Повернуть", "flip"),
                ("editor", "Редактор", "edit"),
                ("rules", "Правила", "book"),
                ("settings", "", "gear"),
                ("menu", "В меню", "home"),
            )
        title = self.session.variant.name if width >= 1100 else None
        bar_h = draw_top_bar(surface, app, self, right=right_actions, title=title)

        margin_x = _clamp(width * 0.025, 16, 32)
        top = bar_h + _clamp(height * 0.022, 13, 22)
        bottom = height - _clamp(height * 0.025, 14, 22)
        content_h = bottom - top
        sidebar_w = _clamp(width * 0.28, 300, 374)
        gutter = _clamp(width * 0.022, 16, 28)
        board_area_w = width - margin_x * 2 - sidebar_w - gutter
        board_area = pg.Rect(margin_x, top, board_area_w, content_h)
        geom = make_geometry(
            board_area,
            flipped=app.settings.flip_board,
            show_coords=app.settings.show_coordinates,
        )
        self._geometry = geom
        sidebar_x = width - margin_x - sidebar_w
        sidebar_h = content_h
        small = sidebar_h < 600

        # ----- доска -----
        hover_coord: Coord | None = None
        if self._interactive and self.anim is None:
            hover_coord = geom.coord_at(app.mouse_pos)
        last_move = self.anim.move if self.anim is not None else self.session.last_move
        destinations: list[tuple[Coord, bool]] = []
        if self.selected is not None and not self.session.is_over:
            dest_map: dict[Coord, bool] = {}
            for move in self._selection_moves:
                dest_map[move.end] = dest_map.get(move.end, False) or move.is_capture
            destinations = list(dest_map.items())
        promo = None
        if self.promo_flash is not None:
            promo = (self.promo_flash[0], now - self.promo_flash[1])
        hint_path = None
        hint_paths: list[tuple[Coord, ...]] | None = None
        if (
            self.hint_move is not None
            and self.anim is None
            and not self.session.is_over
            and self.selected is None
        ):
            hint_path = (self.hint_move.start, *self.hint_move.path)
            hint_paths = [hint_path]
            if self.hint_result is not None:
                for alternative in self.hint_result.alternatives:
                    extra = (alternative.start, *alternative.path)
                    if extra not in hint_paths:
                        hint_paths.append(extra)
        app.renderer.draw(
            surface, book, palette, geom, self.session.position,
            animation=self.anim, now=now,
            selected=self.selected if self.anim is None else None,
            destinations=destinations if self.anim is None else [],
            capture_origins=self._capture_origins if self.anim is None else (),
            last_move=last_move,
            show_hints=app.settings.show_hints and self.anim is None and not self.session.is_over,
            cursor=self.cursor if self.keyboard_mode and self._interactive else None,
            hover=hover_coord,
            promo_flash=promo,
            hint_path=hint_path,
            hint_paths=hint_paths,
            piece_style=app.settings.pieces_style,
        )

        # ----- боковая панель -----
        status_h = 190 if small else 218
        card_pad = 14 if small else 18
        status_rect = pg.Rect(sidebar_x, top, sidebar_w, status_h)
        draw_shadow(
            surface, status_rect, radius=20, offset=5,
            alpha_value=max(28, palette.shadow_alpha // 2),
        )
        rounded(
            surface, status_rect, palette.surface, radius=20, border=1,
            border_color=palette.border_soft,
        )
        self._draw_status_card(
            surface, app, status_rect, card_pad, small, now
        )

        # Кнопки действий.
        btn_gap = 8
        action_top = status_rect.bottom + (10 if small else 12)
        undo_h = 44 if small else 48
        row_h = 40 if small else 44
        btn_row_y = action_top + undo_h + btn_gap
        inner_x = sidebar_x
        inner_w = sidebar_w
        col_w = (inner_w - btn_gap) // 2
        undo_enabled = self.session.can_undo()
        hint_enabled = (
            self._interactive
            and app.settings.hint_enabled
            and not app.settings.hint_only_in_tutorial
            and not self.session.network_game
        )
        resign_enabled = not self.session.is_over
        load_enabled = bool(storage.list_saved_games(app.data_dir))

        hint_rect = pg.Rect(inner_x, action_top, col_w, undo_h)
        undo_rect = pg.Rect(hint_rect.right + btn_gap, action_top, inner_w - col_w - btn_gap, undo_h)
        draw_button(
            surface, book, palette, hint_rect,
            "Думаю…" if self.hint_thinking else "Подсказка", icon="book",
            style="soft", enabled=hint_enabled,
            hovered=hint_enabled and hint_rect.collidepoint(app.mouse_pos),
            font_size=13 if small else 14, icon_size=18,
        )
        if hint_enabled:
            self.register_hit("hint", hint_rect)
        draw_button(
            surface, book, palette, undo_rect, "Отменить ход", icon="undo",
            style="soft", enabled=undo_enabled,
            hovered=undo_enabled and undo_rect.collidepoint(app.mouse_pos),
            font_size=13 if small else 14, icon_size=18,
        )
        if undo_enabled:
            self.register_hit("undo", undo_rect)

        new_rect = pg.Rect(inner_x, btn_row_y, col_w, row_h)
        resign_rect = pg.Rect(new_rect.right + btn_gap, btn_row_y, inner_w - col_w - btn_gap, row_h)
        draw_button(
            surface, book, palette, new_rect, "Новая игра", icon="refresh",
            style="secondary", hovered=new_rect.collidepoint(app.mouse_pos),
            font_size=13, icon_size=17,
        )
        draw_button(
            surface, book, palette, resign_rect, "Сдаться", icon="flag",
            style="danger", enabled=resign_enabled,
            hovered=resign_enabled and resign_rect.collidepoint(app.mouse_pos),
            font_size=13, icon_size=17,
        )
        self.register_hit("new", new_rect)
        if resign_enabled:
            self.register_hit("resign", resign_rect)

        row2_y = btn_row_y + row_h + btn_gap
        save_rect = pg.Rect(inner_x, row2_y, col_w, row_h)
        load_rect = pg.Rect(save_rect.right + btn_gap, row2_y, inner_w - col_w - btn_gap, row_h)
        draw_button(
            surface, book, palette, save_rect, "Сохранить", icon="save",
            style="secondary", hovered=save_rect.collidepoint(app.mouse_pos),
            font_size=13, icon_size=17,
        )
        draw_button(
            surface, book, palette, load_rect, "Загрузить", icon="folder",
            style="secondary", enabled=load_enabled,
            hovered=load_enabled and load_rect.collidepoint(app.mouse_pos),
            font_size=13, icon_size=17,
        )
        self.register_hit("save", save_rect)
        if load_enabled:
            self.register_hit("load", load_rect)

        actions_bottom = row2_y + row_h
        history_top = actions_bottom + (10 if small else 12)
        history_rect = pg.Rect(sidebar_x, history_top, sidebar_w, bottom - history_top)
        if history_rect.height >= 70:
            self._draw_history_card(surface, app, history_rect, card_pad)

    def _draw_status_card(
        self,
        surface: pg.Surface,
        app: "App",
        rect: pg.Rect,
        pad: int,
        small: bool,
        now: float,
    ) -> None:
        palette, book = app.palette, app.fonts
        session = self.session
        x, y = rect.x + pad, rect.y + pad
        iw = rect.width - pad * 2

        # Верхняя строка: название партии и режим.
        variant_label = f"ПАРТИЯ · {session.variant.short_name.upper()}"
        book.text(
            surface, variant_label, (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
            max_width=iw - 120,
        )
        if session.mode == "ai":
            mode_text = f"ИИ · ур. {session.ai_level}"
        else:
            mode_text = "Вдвоём"
        mode_w = book.measure(mode_text, family="body", size=10, bold=True)[0] + 20
        draw_pill(
            surface, book, palette, rect.right - pad - mode_w, y - 4,
            mode_text, bg=palette.surface_alt, fg=palette.text_muted,
            size=10, pad_x=10, pad_y=4, border=palette.border_soft,
        )
        if session.mode == "ai":
            side_line = f"Вы играете: {color_word(session.human_color)}"
        else:
            side_line = (
                f"Первый игрок: {session.players[session.human_color].name} — "
                f"{color_word(session.human_color)}"
            )
        book.text(
            surface, side_line, (x, y + 16),
            family="body", size=10, color=palette.accent, bold=True,
            max_width=iw,
        )

        # Заголовок статуса.
        outcome = session.outcome
        if outcome is not None:
            self._palette = palette
            status_title = self._status_title_for_outcome(outcome)
        elif self.ai_thinking:
            dots = "." * (1 + int((now - self.ai_started) * 2.2) % 3)
            status_title = "ИИ думает" + dots
        elif self.hint_thinking:
            status_title = "Думаю…"
        elif self.anim is not None:
            status_title = "Ход выполняется…"
        elif session.mode == "ai":
            status_title = "Ваш ход"
        else:
            mover = session.players[session.turn].name
            status_title = f"Ход: {mover} ({color_word(session.turn)})"
        title_size = 25 if small else 28
        title_y = y + (38 if small else 42)
        book.text(
            surface, status_title, (x, title_y),
            family="display", size=title_size, color=palette.text, bold=True,
            max_width=iw,
        )

        # Подсказка/пояснение под заголовком.
        subtitle_y = title_y + (33 if small else 38)
        if outcome is not None:
            _, reason_short, _, _ = self._result_presentation(outcome)
            subtitle = reason_short
        elif self.ai_thinking:
            subtitle = "Расчёт идёт в фоне — интерфейс остаётся отзывчивым."
        elif self.anim is not None:
            subtitle = "Дождитесь завершения анимации."
        elif self.hint_thinking:
            subtitle = "Подсказка считает: ищу лучший ход и готовлю объяснение…"
        elif self.hint_move is not None and self.selected is None:
            subtitle = f"Подсказка: {self.hint_move.notation()}. Можно сделать этот ход."
        elif self._capture_origins:
            count = len(self._capture_origins)
            subtitle = f"Обязательное взятие — {count} {_plural_pieces(count)}."
            if self.selected is not None and self._selection_moves and self._selection_moves[0].is_capture:
                subtitle = "Выберите поле для взятия."
        elif self.selected is not None and self._selection_moves:
            subtitle = "Выберите подсвеченное поле для хода."
        elif session.history:
            subtitle = "Выберите шашку — доступные ходы подсветятся."
        else:
            subtitle = "Белые начинают. Выберите шашку и сделайте ход."
        sub_size = 11 if small else 12
        book.text(
            surface, subtitle, (x, subtitle_y),
            family="body", size=sub_size, color=palette.text_muted,
            max_width=iw,
        )

        # Карточки игроков с часами и счётом.
        player_h = 52 if small else 62
        players_y = rect.bottom - pad - player_h
        players_gap = 8
        pw = (iw - players_gap) // 2
        active_color = None if outcome is not None else session.turn
        for index, color in enumerate((WHITE, BLACK)):
            px = x + index * (pw + players_gap)
            prect = pg.Rect(px, players_y, pw, player_h)
            active = color == active_color
            fill = mix(palette.surface_alt, palette.accent_soft, 0.55) if active else palette.surface_alt
            border_color = mix(palette.surface_alt, palette.accent, 0.45) if active else palette.border_soft
            rounded(surface, prect, fill, radius=12, border=1, border_color=border_color)
            # Мини-шашка.
            ccx, ccy = px + 20, prect.centery
            rim = palette.piece_white_rim if color == WHITE else palette.piece_black_rim
            body = palette.piece_white_base if color == WHITE else palette.piece_black_base
            pg.draw.circle(surface, rim, (ccx, ccy + 1), 11)
            pg.draw.circle(surface, body, (ccx, ccy), 9)
            pg.draw.circle(surface, palette.surface_alt, (ccx, ccy), 3)
            # Имя игрока из GameState.
            name = session.players[color].name
            book.text(
                surface, name, (px + 37, players_y + (7 if small else 9)),
                family="body", size=12 if small else 13, color=palette.text, bold=True,
                max_width=pw - 42,
            )
            # Счёт (взятые шашки).
            captured_text = f"взято {session.captured_by(color)}"
            book.text(
                surface, captured_text, (prect.right - 9, players_y + (9 if small else 11)),
                family="body", size=10 if small else 11, color=palette.text_muted,
                anchor="topright", max_width=66,
            )
            # Часы.
            clock_text = format_time(session.clocks[color]) if app.settings.timers else "—"
            book.text(
                surface, clock_text, (px + 37, players_y + (24 if small else 29)),
                family="mono", size=12 if small else 14,
                color=palette.text if active else palette.text_muted, bold=active,
            )

        # Индикатор ожидания ИИ поверх карточки.
        if self.ai_thinking and outcome is None:
            spinner_center = (rect.right - pad - 14, title_y + 16)
            draw_spinner(
                surface, spinner_center, 11, now * 5.2,
                palette.accent, palette.surface_alt,
            )

    def _status_title_for_outcome(self, outcome: Outcome) -> str:
        title, _, _, _ = self._result_presentation(outcome)
        # В боковой панели длинные заголовки чуть короче.
        if title == "Вы победили!":
            return "Победа!"
        if title == "Вы проиграли":
            return "Поражение"
        return title

    def _move_rows(self) -> list[tuple[int, str | None, str | None]]:
        rows: list[tuple[int, str | None, str | None]] = []
        number = 1
        white_text: str | None = None
        for event in self.session.timeline:
            if isinstance(event, SideSwitchEntry):
                if white_text is not None:
                    rows.append((number, white_text, None))
                    number += 1
                    white_text = None
                rows.append((number, "смена стороны", None))
                continue
            if event.mover == WHITE:
                if white_text is not None:
                    rows.append((number, white_text, None))
                    number += 1
                white_text = event.notation
            else:
                if white_text is not None:
                    rows.append((number, white_text, event.notation))
                    white_text = None
                else:
                    rows.append((number, None, event.notation))
                number += 1
        if white_text is not None:
            rows.append((number, white_text, None))
        return rows

    def _draw_history_card(
        self, surface: pg.Surface, app: "App", rect: pg.Rect, pad: int
    ) -> None:
        palette, book = app.palette, app.fonts
        draw_shadow(
            surface, rect, radius=20, offset=5,
            alpha_value=max(24, palette.shadow_alpha // 2),
        )
        rounded(
            surface, rect, palette.surface, radius=20, border=1,
            border_color=palette.border_soft,
        )
        x, y = rect.x + pad, rect.y + (11 if rect.height < 220 else 14)
        iw = rect.width - pad * 2
        book.text(
            surface, "ИСТОРИЯ ХОДОВ", (x, y),
            family="body", size=10, color=palette.text_faint, bold=True,
        )
        rows = self._move_rows()
        move_count = len(self.session.history)
        count_text = f"{move_count} {_plural_moves(move_count)}"
        book.text(
            surface, count_text, (rect.right - pad, y),
            family="body", size=10, color=palette.text_faint, anchor="topright",
        )
        list_top = y + (23 if rect.height < 220 else 27)
        list_bottom = rect.bottom - pad
        row_h = 20 if rect.height < 250 else 22
        max_rows = max(1, (list_bottom - list_top) // row_h)
        if not rows:
            book.text(
                surface, "Ходы появятся здесь", (rect.centerx, list_top + 18),
                family="body", size=12, color=palette.text_faint, anchor="midtop",
            )
            return
        visible = rows[-max_rows:]
        number_w = max(22, book.measure(str(len(rows)), family="mono", size=11)[0] + 10)
        col_w = (iw - number_w) // 2
        start_y = list_top
        for row_index, (number, white_text, black_text) in enumerate(visible):
            is_last = row_index == len(visible) - 1
            ry = start_y + row_index * row_h
            if is_last:
                rounded(
                    surface, pg.Rect(rect.x + pad - 5, ry - 2, iw + 10, row_h - 1),
                    mix(palette.surface, palette.accent_soft, 0.55), radius=6,
                )
            book.text(
                surface, f"{number}.", (x + number_w - 6, ry + row_h // 2 - 1),
                family="mono", size=11, color=palette.text_faint, anchor="midright",
            )
            c = palette.text if is_last else palette.text_muted
            if white_text is not None:
                book.text(
                    surface, white_text, (x + number_w, ry + row_h // 2 - 1),
                    family="mono", size=11, color=c, anchor="midleft",
                    max_width=col_w - 6,
                )
            if black_text is not None:
                book.text(
                    surface, black_text, (x + number_w + col_w + 2, ry + row_h // 2 - 1),
                    family="mono", size=11, color=c, anchor="midleft",
                    max_width=col_w - 6,
                )
