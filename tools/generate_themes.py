"""Пересобрать встроенные 14 цветовых тем (7 светлых + 7 тёмных).

Запуск: ``python tools/generate_themes.py``. Результат —
``checkers/assets/themes/builtin.json``. Скрипт также проверяет контраст
основных текстовых пар (WCAG AA 4.5:1).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from checkers.ui.themes import Theme, contrast_ratio  # noqa: E402


def _base(key: str, name: str, kind: str, **colors: str) -> dict:
    return {
        "key": key, "name": name, "type": kind,
        "colors": colors,
    }


RAW: list[dict] = [
    # ------------------------------------------------------------ 7 светлых
    _base("light", "Classic Light", "light",
          bg="#f5f0e7", surface="#fffcf6", surface_alt="#f7f1e6",
          text="#26231f", text_muted="#5d554b", accent="#98541d",
          accent_text="#fffaf1", success="#23714c", warning="#aa7020",
          danger="#ae3830", board_light="#f6e9d3", board_dark="#a6704c",
          board_frame="#664832", piece_white="#f8f0e1", piece_black="#333842",
          legal="#289f8f", last_move="#ffb75c", capture="#e05948",
          hint_arrow="#6a3fb0", board_coord="#f7ebd6", crown_white="#9a6022",
          crown_black="#f6c46c"),
    _base("paper", "Paper", "light",
          bg="#f7f1e3", surface="#fffdf6", surface_alt="#efe6d3",
          text="#3a2f24", text_muted="#665745", accent="#7a5c3e",
          accent_text="#fffdf6", success="#3f7350", warning="#936319",
          danger="#a54131", board_light="#efe0c3", board_dark="#b68a5a",
          board_frame="#7c5b3c", piece_white="#faf3e4", piece_black="#4d3e31",
          legal="#257f75", last_move="#c98936", capture="#b84a39",
          hint_arrow="#80532a", board_coord="#fbf1df", crown_white="#8a5a22",
          crown_black="#e8bd70"),
    _base("mint", "Mint", "light",
          bg="#f0faf4", surface="#fbfffc", surface_alt="#e2f2e9",
          text="#153329", text_muted="#48675b", accent="#0d7a58",
          accent_text="#f5fff9", success="#10805a", warning="#946310",
          danger="#ad3434", board_light="#d8edd9", board_dark="#3f8a70",
          board_frame="#245844", piece_white="#f4fff7", piece_black="#25453f",
          legal="#087e7a", last_move="#df9f36", capture="#c94c4c",
          hint_arrow="#7740b5", board_coord="#effbf0", crown_white="#8a5b12",
          crown_black="#f1c979"),
    _base("sky", "Sky", "light",
          bg="#f2f7fd", surface="#ffffff", surface_alt="#e6f0fb",
          text="#172739", text_muted="#4b6179", accent="#1468b8",
          accent_text="#ffffff", success="#1e7a58", warning="#936211",
          danger="#ad3636", board_light="#e6f0f9", board_dark="#5d95c6",
          board_frame="#2c4d70", piece_white="#f7fbff", piece_black="#23344b",
          legal="#147f9f", last_move="#db9934", capture="#cf4f4f",
          hint_arrow="#743cc1", board_coord="#f1f9ff", crown_white="#94601a",
          crown_black="#f4c975"),
    _base("sand", "Sand", "light",
          bg="#faf2df", surface="#fffaf0", surface_alt="#f0e4cb",
          text="#3e3222", text_muted="#65553e", accent="#9c6220",
          accent_text="#fffcf3", success="#4f6c3b", warning="#8f5b0f",
          danger="#a3372a", board_light="#f2e2bd", board_dark="#b5864d",
          board_frame="#785433", piece_white="#fdf4dd", piece_black="#46382a",
          legal="#2d8074", last_move="#cc8d29", capture="#bd4533",
          hint_arrow="#7a4a1e", board_coord="#fdf5e0", crown_white="#8f5b1a",
          crown_black="#edc278"),
    _base("rose", "Rose", "light",
          bg="#fdf2f5", surface="#fffafc", surface_alt="#f6e3ea",
          text="#3a2630", text_muted="#6e4e5c", accent="#a63a66",
          accent_text="#fff7fa", success="#4a7152", warning="#916018",
          danger="#ac3148", board_light="#f6e3e6", board_dark="#a76780",
          board_frame="#6e4255", piece_white="#fff5f6", piece_black="#3f3039",
          legal="#3c7d88", last_move="#d7944d", capture="#bd354f",
          hint_arrow="#8343a0", board_coord="#fff0f3", crown_white="#8e5b20",
          crown_black="#efc77d"),
    _base("mono_light", "Mono Light", "light",
          bg="#ffffff", surface="#f7f7f7", surface_alt="#ececec",
          text="#111111", text_muted="#4f4f4f", accent="#1f1f1f",
          accent_text="#ffffff", success="#2b6a44", warning="#735315",
          danger="#942929", board_light="#eeeeee", board_dark="#707070",
          board_frame="#303030", piece_white="#ffffff", piece_black="#333333",
          legal="#1c6b6b", last_move="#a06a21", capture="#b23a3a",
          hint_arrow="#3d3d3d", board_coord="#ffffff", crown_white="#8a5a1c",
          crown_black="#f0c36e"),
    # ------------------------------------------------------------ 7 тёмных
    _base("dark", "Classic Dark", "dark",
          bg="#0d1016", surface="#171c26", surface_alt="#1e2431",
          text="#f4f0e8", text_muted="#b0b9c8", accent="#eebe76",
          accent_text="#1d170f", success="#66c791", warning="#f6ae5d",
          danger="#ee776c", board_light="#e4d2b4", board_dark="#795843",
          board_frame="#26211f", piece_white="#f2e8d6", piece_black="#2d333f",
          legal="#6cdbc6", last_move="#fab260", capture="#ff846f",
          hint_arrow="#ffd27a", board_coord="#eadac1", crown_white="#966022",
          crown_black="#f2c471"),
    _base("midnight", "Midnight", "dark",
          bg="#080b12", surface="#101623", surface_alt="#172131",
          text="#eaf1ff", text_muted="#a3b4cf", accent="#66b0ff",
          accent_text="#051424", success="#58d29a", warning="#f4b85a",
          danger="#ff7c88", board_light="#d7e2f1", board_dark="#405b80",
          board_frame="#141d2d", piece_white="#eef5ff", piece_black="#1a2740",
          legal="#62d6e8", last_move="#f0b767", capture="#ff7188",
          hint_arrow="#a5d5ff", board_coord="#e4efff", crown_white="#98cfff",
          crown_black="#8fc9ff"),
    _base("forest", "Forest", "dark",
          bg="#08130d", surface="#102019", surface_alt="#172d23",
          text="#e6f3e7", text_muted="#a1bba8", accent="#7ccc7a",
          accent_text="#0c2112", success="#74d695", warning="#e7b65d",
          danger="#ef7f6c", board_light="#dce8d1", board_dark="#4b6d4c",
          board_frame="#1a2b1d", piece_white="#eef4e2", piece_black="#223828",
          legal="#8edb8c", last_move="#e7b45b", capture="#f27d6e",
          hint_arrow="#b4e599", board_coord="#e6f2e2", crown_white="#c7e9a0",
          crown_black="#b7df93"),
    _base("ocean", "Ocean", "dark",
          bg="#06111c", surface="#0d1f33", surface_alt="#142c47",
          text="#e8f3ff", text_muted="#9bbad8", accent="#4fc3e8",
          accent_text="#04161f", success="#5fd5b2", warning="#f0b65c",
          danger="#ff7e84", board_light="#d0e4f1", board_dark="#325f83",
          board_frame="#10283e", piece_white="#eff7ff", piece_black="#162d45",
          legal="#64e0e0", last_move="#f2b660", capture="#ff7886",
          hint_arrow="#89e2ff", board_coord="#e0f1ff", crown_white="#96dcf7",
          crown_black="#91d5ee"),
    _base("slate", "Slate", "dark",
          bg="#121417", surface="#1c2025", surface_alt="#272d34",
          text="#f1eee8", text_muted="#adb4bc", accent="#ff9348",
          accent_text="#1e1107", success="#62c58e", warning="#f3ae58",
          danger="#fb7a72", board_light="#dacdc0", board_dark="#665c56",
          board_frame="#252321", piece_white="#f2e6d8", piece_black="#332f2d",
          legal="#67d0c4", last_move="#ffb35d", capture="#ff7b6f",
          hint_arrow="#ffb347", board_coord="#f0e6dc", crown_white="#ffb16a",
          crown_black="#ffba78"),
    _base("amber_dark", "Amber Dark", "dark",
          bg="#171006", surface="#23180a", surface_alt="#302211",
          text="#fff1d6", text_muted="#cdb58f", accent="#ffc14d",
          accent_text="#241605", success="#94c86b", warning="#ffc14d",
          danger="#ff7560", board_light="#eed8b2", board_dark="#8b5d34",
          board_frame="#332211", piece_white="#fff4dd", piece_black="#3a2a18",
          legal="#86d2c0", last_move="#ffbe55", capture="#ff7a63",
          hint_arrow="#ffd36e", board_coord="#fbe7c5", crown_white="#ffd36e",
          crown_black="#ffd77a"),
    _base("mono_dark", "Mono Dark", "dark",
          bg="#0e0e0e", surface="#191919", surface_alt="#242424",
          text="#f2f2f2", text_muted="#bdbdbd", accent="#d7d7d7",
          accent_text="#101010", success="#8fbc8f", warning="#c9a85d",
          danger="#e07070", board_light="#d8d8d8", board_dark="#5c5c5c",
          board_frame="#262626", piece_white="#f7f7f7", piece_black="#262626",
          legal="#d4d4d4", last_move="#e0c08e", capture="#e98989",
          hint_arrow="#e6e6e6", board_coord="#eeeeee", crown_white="#e0e0e0",
          crown_black="#f0f0f0"),
]


def main() -> None:
    themes: list[dict] = []
    warnings_total = 0
    for row in RAW:
        theme = Theme.from_dict(row, key=row["key"], builtin=True)
        warnings = theme.warnings()
        if warnings:
            warnings_total += len(warnings)
            print(row["key"], "WARN:", "; ".join(warnings))
        for fg, bg in (("text", "bg"), ("text", "surface"), ("accent_text", "accent")):
            ratio = contrast_ratio(getattr(theme, fg), getattr(theme, bg))
            assert ratio >= 4.5, (row["key"], fg, bg, ratio)
        themes.append({
            "key": theme.key, "name": theme.name, "type": theme.type,
            "colors": theme.colors,
        })
    assert len(themes) == 14
    assert sum(1 for t in themes if t["type"] == "light") == 7
    assert sum(1 for t in themes if t["type"] == "dark") == 7
    assert len({t["key"] for t in themes}) == 14
    out = ROOT / "checkers" / "assets" / "themes" / "builtin.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"version": 1, "themes": themes}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("themes written:", out, "warnings:", warnings_total)


if __name__ == "__main__":
    main()
