"""Иконки программы: PNG для PWA и ICO для окна и TARS.exe. Без обрезки."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

BACKGROUND = (15, 23, 42, 255)
PWA_SIZES = ((192, "icon-192.png"), (512, "icon-512.png"))
MASKABLE_SIZES = ((192, "icon-maskable-192.png"), (512, "icon-maskable-512.png"))
ICO_SIZES = (16, 32, 48, 256)


def source_path() -> Path:
    """Файл icon.png: рядом с программой или внутри собранного exe."""
    root = Path(__file__).resolve().parent.parent
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", root)) / "icon.png"
        if bundled.exists():
            return bundled
    return root / "icon.png"


def _load():
    from PIL import Image

    image = Image.open(source_path())
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    return image


def _resize(image, size: tuple[int, int]):
    """Уменьшает картинку с сохранением пропорций. Кадрирования нет."""
    from PIL import Image

    copy = image.copy()
    copy.thumbnail(size, Image.LANCZOS)
    return copy


def _pad(image, size: tuple[int, int], background=BACKGROUND):
    """Дополняет прозрачные поля, чтобы содержимое не обрезалось."""
    from PIL import Image

    canvas = Image.new("RGBA", size, background)
    offset = ((size[0] - image.width) // 2, (size[1] - image.height) // 2)
    canvas.paste(image, offset, image)
    return canvas


def pwa_icons(out_dir: Path | None = None) -> dict[str, str]:
    """Готовит набор иконок PWA. Возвращает имена файлов с размерами."""
    target = out_dir or (Path(__file__).resolve().parent / "server" / "static" / "icons")
    target.mkdir(parents=True, exist_ok=True)
    image = _load()
    written: dict[str, str] = {}
    for size, name in PWA_SIZES:
        icon = _resize(image, (size, size))
        path = target / name
        icon.save(path, format="PNG", optimize=True)
        written[name] = f"{icon.width}x{icon.height}"
    for size, name in MASKABLE_SIZES:
        inner = _resize(image, (int(size * 0.8), int(size * 0.8)))
        icon = _pad(inner, (size, size))
        icon.save(target / name, format="PNG", optimize=True)
        written[name] = f"{icon.width}x{icon.height} maskable"
    favicon = _resize(image, (32, 32))
    favicon.save(target / "favicon-32.png", format="PNG", optimize=True)
    written["favicon-32.png"] = "32x32"
    touch = _pad(_resize(image, (160, 160)), (180, 180))
    touch.save(target / "apple-touch-icon.png", format="PNG", optimize=True)
    written["apple-touch-icon.png"] = "180x180"
    return written


def windows_ico(path: Path | None = None) -> Path:
    """Собирает многоразмерный ICO: 16, 32, 48, 256."""
    target = path or (Path(__file__).resolve().parent.parent / "TARS.ico")
    target.parent.mkdir(parents=True, exist_ok=True)
    image = _load()
    target.unlink(missing_ok=True)
    image.save(
        target,
        format="ICO",
        sizes=[(size, size) for size in ICO_SIZES],
    )
    return target


def pwa_ready(out_dir: Path | None = None) -> bool:
    target = out_dir or (Path(__file__).resolve().parent / "server" / "static" / "icons")
    return all((target / name).exists() for _, name in PWA_SIZES)


def ensure_icons() -> dict[str, Any]:
    """Создаёт иконки PWA, если их ещё нет. Повторный запуск ничего не делает."""
    if not source_path().exists():
        return {"created": False, "reason": "файл icon.png не найден"}
    if pwa_ready():
        return {"created": False, "reason": "иконки уже есть"}
    return {"created": True, "icons": pwa_icons()}


def main() -> int:
    result = ensure_icons()
    ico = windows_ico()
    print(f"иконки: {result}")
    print(f"ICO: {ico}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())