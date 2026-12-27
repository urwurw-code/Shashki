"""Правила для имён игроков: нормализация, проверка и уникальные подписи."""

from __future__ import annotations

from typing import Iterable

DEFAULT_PLAYER_NAME = "Игрок"
MAX_PLAYER_NAME_LENGTH = 32


def _is_name_char(char: str) -> bool:
    """Буквы (кириллица/латиница), цифры, пробел, подчёркивание и дефис."""

    return char in " _-" or char.isalpha() or char.isdecimal()


def _collapse_spaces(text: str) -> str:
    return " ".join(str(text).split())


def validate_player_name(value: object) -> str:
    """Проверить имя для ввода в интерфейсе.

    Возвращает нормализованное имя (trim + схлопывание пробелов). Пустая
    строка заменяется на «Игрок». Слишком длинное имя или запрещённые символы
    являются ошибкой (``ValueError`` с понятным текстом).
    """

    text = _collapse_spaces("" if value is None else str(value))
    if not text:
        return DEFAULT_PLAYER_NAME
    if len(text) > MAX_PLAYER_NAME_LENGTH:
        raise ValueError(
            f"Имя должно быть не длиннее {MAX_PLAYER_NAME_LENGTH} символов."
        )
    invalid = sorted({char for char in text if not _is_name_char(char)})
    if invalid:
        shown = " ".join(repr(char) for char in invalid[:6])
        raise ValueError(
            "Имя может содержать только буквы, цифры, пробел, «_» и «-». "
            f"Недопустимые символы: {shown}."
        )
    return text


def normalize_player_name(
    value: object, *, default: str = DEFAULT_PLAYER_NAME
) -> str:
    """Мягко нормализовать имя из внешнего источника (сеть, старый JSON).

    Удаляет запрещённые символы, схлопывает пробелы и ограничивает длину.
    Пустой результат заменяется на ``default``. Для пользовательского ввода,
    где важна явная ошибка, используется :func:`validate_player_name`.
    """

    text = _collapse_spaces("" if value is None else str(value))
    filtered = "".join(char for char in text if _is_name_char(char))
    filtered = _collapse_spaces(filtered)[:MAX_PLAYER_NAME_LENGTH].rstrip()
    return filtered or (default[:MAX_PLAYER_NAME_LENGTH] or DEFAULT_PLAYER_NAME)


def unique_display_name(base: str, taken: Iterable[str]) -> str:
    """Подобрать подпись, если имя уже занято: ``PC-Alice (2)``."""

    used = set(taken)
    name = normalize_player_name(base)
    if name not in used:
        return name
    number = 2
    while True:
        suffix = f" ({number})"
        stem = name[: MAX_PLAYER_NAME_LENGTH - len(suffix)].rstrip() or "Игрок"
        candidate = f"{stem}{suffix}"
        if candidate not in used:
            return candidate
        number += 1


def normalize_display_name(value: object, *, default: str = "Игрок") -> str:
    """Мягкая очистка внутреннего имени (например, «ИИ (Уровень 5)»).

    В отличие от имён людей, служебные имена ИИ могут содержать скобки.
    Управляющие символы удаляются, пробелы схлопываются.
    """

    text = "".join(
        ch for ch in (" " if value is None else str(value))
        if ch >= " " and ch != "\x7f"
    )
    text = _collapse_spaces(text)[:64].strip()
    return text or default


__all__ = [
    "DEFAULT_PLAYER_NAME",
    "MAX_PLAYER_NAME_LENGTH",
    "normalize_player_name",
    "normalize_display_name",
    "unique_display_name",
    "validate_player_name",
]
