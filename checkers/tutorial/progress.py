"""Сохранение прогресса обучения в JSON."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .lessons import LESSONS

PROGRESS_FORMAT = "shashki-tutorial-progress"
PROGRESS_VERSION = 1
_LESSON_IDS = tuple(lesson["id"] for lesson in LESSONS)


@dataclass(slots=True)
class TutorialProgress:
    """Какие уроки курса уже пройдены."""

    completed: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.completed = {lesson_id for lesson_id in self.completed if lesson_id in _LESSON_IDS}

    def is_completed(self, lesson_id: str) -> bool:
        """Пройден ли урок."""

        return lesson_id in self.completed

    def mark_completed(self, lesson_id: str) -> bool:
        """Отметить урок пройденным. Вернуть ``True``, если это произошло впервые."""

        if lesson_id not in _LESSON_IDS or lesson_id in self.completed:
            return False
        self.completed.add(lesson_id)
        return True

    def reset(self) -> None:
        """Сбросить весь прогресс."""

        self.completed.clear()

    @property
    def completed_count(self) -> int:
        """Число пройденных уроков."""

        return len(self.completed)

    @property
    def total(self) -> int:
        """Всего уроков в курсе."""

        return len(LESSONS)

    def to_dict(self) -> dict[str, Any]:
        """Словарь для JSON (порядок уроков фиксирован программой курса)."""

        return {
            "format": PROGRESS_FORMAT,
            "version": PROGRESS_VERSION,
            "completed": [lesson_id for lesson_id in _LESSON_IDS if lesson_id in self.completed],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "TutorialProgress":
        """Прочитать прогресс, игнорируя неизвестные уроки и мусор."""

        if not isinstance(data, dict):
            return cls()
        raw = data.get("completed", [])
        if not isinstance(raw, (list, tuple, set)):
            return cls()
        return cls({str(item) for item in raw if isinstance(item, str)})

    @classmethod
    def load(cls, path: Path) -> "TutorialProgress":
        """Загрузить прогресс; при ошибке вернуть пустой (курс всегда доступен)."""

        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return cls()
        return cls.from_dict(data)

    def save(self, path: Path) -> None:
        """Атомарно сохранить прогресс в JSON."""

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp.replace(path)
