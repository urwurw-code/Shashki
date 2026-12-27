"""Собрать один переносимый ``Shashki.exe`` через PyInstaller.

Требования: ``pip install -r requirements-dev.txt`` (PyInstaller и Pillow).
Запуск из любой папки: ``python tools/build_exe.py``.

Результат: ``dist/Shashki.exe`` — один файл, без консольного окна, со звуками
и иконкой внутри. Настройки, ``saves/``, ``logs/`` и прогресс создаются рядом
с EXE (или в системной папке, если рядом писать нельзя).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.generate_icon import main as generate_icon  # noqa: E402

APP_NAME = "Shashki"
from checkers import __version__ as APP_VERSION  # noqa: E402


def _version_quad() -> str:
    """Версия для Windows-ресурса в виде ``(3, 0, 0, 0)``."""

    parts = [int(part) for part in APP_VERSION.split(".") if part.isdigit()]
    while len(parts) < 3:
        parts.append(0)
    return f"({parts[0]}, {parts[1]}, {parts[2]}, 0)"


def _data_arg(source: Path, destination: str) -> str:
    return f"{source}{os.pathsep}{destination}"


def _version_file(path: Path) -> Path:
    """Создать файл ресурсов версии Windows (ASCII, без проблем с кодировкой)."""

    version_quad = _version_quad()
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={version_quad},
    prodvers={version_quad},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'urwurw-code'),
          StringStruct('FileDescription', 'Shashki - checkers game'),
          StringStruct('FileVersion', '{APP_VERSION}'),
          StringStruct('InternalName', '{APP_NAME}'),
          StringStruct('OriginalFilename', '{APP_NAME}.exe'),
          StringStruct('ProductName', 'Shashki'),
          StringStruct('ProductVersion', '{APP_VERSION}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def build(*, name: str = APP_NAME, console: bool = False, skip_icon: bool = False) -> Path:
    """Запустить PyInstaller и вернуть путь к готовому EXE."""

    icon_ico = ROOT / "checkers" / "assets" / "images" / "shashki.ico"
    icon_png = ROOT / "checkers" / "assets" / "images" / "shashki_icon.png"
    if not skip_icon or not icon_ico.exists() or not icon_png.exists():
        generate_icon()

    build_root = ROOT / "build"
    work_dir = build_root / "pyinstaller"
    dist_dir = ROOT / "dist"
    version_file = _version_file(work_dir / "version_info.txt")

    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name", name,
        "--icon", str(icon_ico),
        "--version-file", str(version_file),
        "--distpath", str(dist_dir),
        "--workpath", str(work_dir / "work"),
        "--specpath", str(build_root),
        "--paths", str(ROOT),
        "--add-data", _data_arg(ROOT / "checkers" / "assets" / "sounds", "checkers/assets/sounds"),
        "--add-data", _data_arg(ROOT / "checkers" / "assets" / "images", "checkers/assets/images"),
        "--add-data", _data_arg(ROOT / "checkers" / "assets" / "themes", "checkers/assets/themes"),
        "--exclude-module", "numpy",
        "--exclude-module", "PIL",
        "--exclude-module", "tkinter",
        "--exclude-module", "pytest",
        "--noupx",
    ]
    command.append("--console" if console else "--windowed")
    command.append(str(ROOT / "main.py"))

    print("Сборка:", " ".join(command))
    subprocess.run(command, cwd=ROOT, check=True)
    exe_path = dist_dir / f"{name}.exe"
    if not exe_path.exists():
        raise RuntimeError(f"PyInstaller завершился, но файл не найден: {exe_path}")
    size_mb = exe_path.stat().st_size / (1024 * 1024)
    print(f"Готово: {exe_path} ({size_mb:.1f} МиБ)")
    return exe_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать однофайловый EXE «Шашки».")
    parser.add_argument("--name", default=APP_NAME, help="Имя исполняемого файла без .exe")
    parser.add_argument(
        "--console", action="store_true",
        help="Оставить консоль (для отладки; обычная сборка — оконная).",
    )
    parser.add_argument(
        "--skip-icon", action="store_true",
        help="Не пересоздавать иконку, если файлы уже существуют.",
    )
    args = parser.parse_args()
    build(name=args.name, console=args.console, skip_icon=args.skip_icon)


if __name__ == "__main__":
    main()
