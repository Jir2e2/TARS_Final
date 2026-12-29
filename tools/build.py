"""Сборка TARS.exe: PyInstaller onefile, окно без консоли, иконки внутри."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"
PYI_WORK = BUILD_DIR / "pyinstaller"
ENTRY = ROOT / "tools" / "tars_entry.py"

sys.path.insert(0, str(ROOT))

from tars import icons  # noqa: E402


def step(text: str) -> None:
    print(f"\n=== {text}")


def compile_sources() -> None:
    step("Проверка синтаксиса")
    result = subprocess.run(
        [sys.executable, "-m", "compileall", "-q", "tars"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr)
        raise SystemExit("compileall упал. Сборка остановлена.")
    print("compileall: код 0")


def make_icons() -> Path:
    step("Иконки")
    result = icons.ensure_icons()
    print(f"иконки PWA: {result}")
    ico = icons.windows_ico(BUILD_DIR / "TARS.ico")
    print(f"ICO: {ico} ({ico.stat().st_size // 1024} КБ, размеры 16/32/48/256)")
    return ico


def run_pyinstaller(ico: Path) -> None:
    step("PyInstaller")
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile", "--windowed",
        "--name", "TARS",
        "--icon", str(ico),
        "--distpath", str(DIST_DIR),
        "--workpath", str(PYI_WORK),
        "--specpath", str(BUILD_DIR),
        "--paths", str(ROOT),
        "--add-data", f"{ROOT / 'tars' / 'server' / 'static'}"
                       f"{';' if sys.platform == 'win32' else ':'}"
                       "tars/server/static",
        "--add-data", f"{ROOT / 'icon.png'}"
                      f"{';' if sys.platform == 'win32' else ':'}"
                      "icon.png",
        "--hidden-import", "qrcode",
        "--hidden-import", "qrcode.image.svg",
        "--hidden-import", "PIL._imagingtk",
        "--hidden-import", "pywebview",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "multipart",
        "--hidden-import", "multipart.multipart",
        str(ENTRY),
    ]
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit("PyInstaller упал. Смотри вывод выше.")


def copy_keys_env() -> None:
    step("keys.env")
    source = ROOT / "keys.env"
    target = DIST_DIR / "keys.env"
    if not source.is_file():
        print("keys.env нет: программа возьмёт ключи из раздела «Ключи».")
        return
    try:
        shutil.copyfile(source, target)
    except OSError as exc:
        raise SystemExit(f"Не скопировать keys.env: {exc}")
    print(f"keys.env скопирован: {target}")


def report() -> Path:
    exe = DIST_DIR / "TARS.exe"
    step("Итог")
    if not exe.exists():
        raise SystemExit("TARS.exe не собран.")
    size = exe.stat().st_size
    print(f"TARS.exe: {exe} ({size / 1048576:.0f} МБ)")
    print(f"Папка Data создаётся рядом с exe при первом запуске: "
          f"{DIST_DIR / 'Data'}")
    return exe


def main() -> int:
    compile_sources()
    ico = make_icons()
    shutil.rmtree(PYI_WORK, ignore_errors=True)
    run_pyinstaller(ico)
    copy_keys_env()
    report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())