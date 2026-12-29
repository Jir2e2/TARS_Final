"""Проверки этапа 5: иконки PWA и ICO из icon.png без обрезки."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import icons  # noqa: E402
from stage4_routes import prepare  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def read_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as image:
        return image.width, image.height


def main() -> int:
    temp = prepare()
    target = Path(__file__).resolve().parents[1] / "tars" / "server" / "static" / "icons"
    written = icons.pwa_icons(target)
    check(written["icon-192.png"] == "192x192",
          "иконка 192 готовится с сохранением пропорций")
    check(written["icon-512.png"] == "512x512",
          "иконка 512 готовится с сохранением пропорций")
    check("maskable" in written["icon-maskable-512.png"],
          "маскабельная иконка готовится отдельно")
    source = read_size(icons.source_path())
    for name in ("icon-192.png", "icon-512.png"):
        size = read_size(target / name)
        check(size == (int(name.split("-")[1].split(".")[0]),) * 2,
              f"{name} имеет размер {size[0]}x{size[1]} без обрезки")
        check(size[0] <= source[0], f"{name} не увеличивает исходник")
    maskable = read_size(target / "icon-maskable-192.png")
    check(maskable == (192, 192), "маскабельная иконка 192 имеет полный кадр")

    ico = icons.windows_ico(temp / "TARS.ico")
    check(ico.exists(), "ICO-файл создаётся")
    from PIL import Image

    with Image.open(ico) as image:
        sizes = sorted(image.info.get("sizes") or [])
    check(image.size == (256, 256), "ICO несёт размер 256")
    check({(16, 16), (32, 32), (48, 48), (256, 256)}.issubset(set(sizes)),
          "ICO содержит 16, 32, 48 и 256")

    second = icons.ensure_icons()
    check(second["created"] is False, "повторная генерация не выполняется")

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 5: ИКОНКИ " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())