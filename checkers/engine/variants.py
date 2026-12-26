"""Описание вариантов шашек.

За основу взяты правила IDF64 для русских и бразильских шашек (64-клеточная
доска) и правила WCDF для английских шашек (чекерс).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PromotionMode = Literal["russian", "brazilian", "english"]


@dataclass(frozen=True, slots=True)
class RuleVariant:
    """Параметры варианта правил.

    Флаги намеренно независимы, чтобы движок можно было расширять новыми
    вариантами без изменения алгоритма генерации ходов.
    """

    key: str
    name: str
    short_name: str
    tagline: str
    description: str
    men_capture_backwards: bool
    flying_kings: bool
    max_capture: bool
    promotion_mode: PromotionMode
    king_only_draw_plies: int
    rules_notes: tuple[str, ...]

    @property
    def flying_kings_capture(self) -> bool:
        """Могут ли дамки бить на расстоянии (совпадает с летучестью)."""

        return self.flying_kings


RUSSIAN = RuleVariant(
    key="russian",
    name="Русские шашки",
    short_name="Русские",
    tagline="Классика 64 клеток",
    description=(
        "Стремительная и тактичная классика: простые шашки бьют в обе стороны, "
        "дамки летают по диагонали, а достигнутая при бое дамочная линия "
        "сразу превращает шашку в дамку."
    ),
    men_capture_backwards=True,
    flying_kings=True,
    max_capture=False,
    promotion_mode="russian",
    king_only_draw_plies=30,
    rules_notes=(
        "Простая шашка ходит вперёд, но бьёт вперёд и назад.",
        "Дамка ходит и бьёт на любое расстояние по диагонали.",
        "Взятие обязательно; можно выбрать любое полное взятие (правило большинства не применяется).",
        "Взятые шашки остаются на доске до конца боя — «турецкий удар».",
        "Если простая шашка при бое выходит на последнюю линию и может бить дальше, она сразу становится дамкой и продолжает бой.",
    ),
)

BRAZILIAN = RuleVariant(
    key="brazilian",
    name="Бразильские шашки",
    short_name="Бразильские",
    tagline="Международные правила на 64 клетках",
    description=(
        "Международные шашки на доске 8×8: летучие дамки, бой в обе стороны "
        "и обязательное взятие наибольшего количества шашек."
    ),
    men_capture_backwards=True,
    flying_kings=True,
    max_capture=True,
    promotion_mode="brazilian",
    king_only_draw_plies=50,
    rules_notes=(
        "Простая шашка бьёт в обе стороны, дамка — летучая.",
        "Обязательно взятие наибольшего количества шашек (правило большинства).",
        "Взятые шашки остаются на доске до конца боя — «турецкий удар».",
        "Простая шашка, достигшая последней линии во время боя, остаётся простой до конца хода. Если она может бить дальше как простая — обязана продолжить. Если доступен только бой дамкой, она останавливается, превращается в дамку и бьёт уже следующим ходом.",
        "Превращение происходит только тогда, когда шашка заканчивает ход на последней линии.",
    ),
)

ENGLISH = RuleVariant(
    key="english",
    name="Английские шашки (чекерс)",
    short_name="Английские",
    tagline="Американский чекерс",
    description=(
        "Строгий и лаконичный чекерс: простые шашки ходят и бьют только вперёд, "
        "дамки — «короткие», а из нескольких взятий можно выбрать любое."
    ),
    men_capture_backwards=False,
    flying_kings=False,
    max_capture=False,
    promotion_mode="english",
    king_only_draw_plies=80,
    rules_notes=(
        "Простые шашки ходят и бьют только вперёд.",
        "Дамка («короткая») ходит и бьёт на одну клетку по диагонали в любую сторону.",
        "Взятие обязательно, но правило большинства не действует: можно выбрать любое взятие.",
        "Взятые шашки остаются на доске до конца боя и не могут быть взяты повторно.",
        "Простая шашка, дошедшая до последней линии, превращается в дамку, и ход заканчивается.",
    ),
)

VARIANT_LIST: tuple[RuleVariant, ...] = (RUSSIAN, BRAZILIAN, ENGLISH)
VARIANTS: dict[str, RuleVariant] = {variant.key: variant for variant in VARIANT_LIST}
DEFAULT_VARIANT = RUSSIAN


def get_variant(key: str) -> RuleVariant:
    """Найти вариант правил по ключу."""

    try:
        return VARIANTS[key]
    except KeyError as exc:
        known = ", ".join(VARIANTS)
        raise KeyError(f"Неизвестный вариант правил {key!r}. Доступны: {known}") from exc
