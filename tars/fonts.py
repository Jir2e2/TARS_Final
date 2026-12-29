"""Шрифты с кириллицей: Liberation Serif и Liberation Sans в Data/fonts."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from typing import Any

from . import config, errors

LIB_DIR = config.DATA_DIR / "fonts"

# Файл .deb с нативными TTF. Альтернативные зеркала на случай сбоя одного.
DEB_URLS = (
    "https://mirror.yandex.ru/debian/pool/main/f/fonts-liberation2/"
    "fonts-liberation2_2.1.5-1_all.deb",
    "http://ftp.debian.org/debian/pool/main/f/fonts-liberation2/"
    "fonts-liberation2_2.1.5-1_all.deb",
    "https://deb.debian.org/debian/pool/main/f/fonts-liberation2/"
    "fonts-liberation2_2.1.5-1_all.deb",
)
DEB_INNER = "./usr/share/fonts/truetype/liberation2/"

# Liberation Sans берём одним начертанием: план требует три файла,
# поэтому жирный sans в документах не используется.
FONTS = {
    "serif": {"regular": "LiberationSerif-Regular.ttf", "bold": "LiberationSerif-Bold.ttf"},
    "sans": {"regular": "LiberationSans-Regular.ttf"},
}
REQUIRED = ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf", "LiberationSans-Regular.ttf")
MIN_BYTES = 100 * 1024
MIN_GLYPH = 1

CYRILLIC = (
    0x0410, 0x042F, 0x0401, 0x0451, 0x2116, 0x00AB, 0x00BB, 0x2014, 0x2116,
)
FONT_NAMES = {
    ("serif", "regular"): "TARS-Serif",
    ("serif", "bold"): "TARS-Serif-Bold",
    ("sans", "regular"): "TARS-Sans",
    ("sans", "bold"): "TARS-Sans-Bold",
}

_download_message = (
    "Не удалось скачать шрифты с кириллицей. Проверьте интернет: без них "
    "документы соберутся без русских букв."
)


def path_for(family: str, weight: str = "regular") -> Path:
    """Адрес файла шрифта. Семейство: serif или sans; начертание: regular или bold."""
    family = family if family in FONTS else "serif"
    weight = weight if weight in ("regular", "bold") else "regular"
    return LIB_DIR / FONTS[family][weight]


def _read_deb(url: str) -> bytes:
    import httpx

    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        response = client.get(url)
    if response.status_code >= 400:
        raise OSError(f"зеркало ответило {response.status_code}")
    return response.content


def _extract_fonts(deb: bytes) -> dict[str, bytes]:
    """Достаёт TTF из архива .deb: ar-конверт плюс data.tar.xz."""
    if deb[:8] != b"!<arch>\n":
        raise OSError("не архив .deb")
    found: dict[str, bytes] = {}
    position = 8
    while position + 60 <= len(deb):
        header = deb[position : position + 60]
        name = header[0:16].decode("ascii", "ignore").strip()
        size = int(header[48:58].decode("ascii", "ignore").strip() or 0)
        body = deb[position + 60 : position + 60 + size]
        if name.startswith("data.tar"):
            with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as tar:
                for member in tar.getmembers():
                    if not member.name.startswith(DEB_INNER) or not member.isfile():
                        continue
                    handle = tar.extractfile(member)
                    if handle is None:
                        continue
                    found[Path(member.name).name] = handle.read()
        position += 60 + size + (size % 2)
    return found


def _check_file(name: str, data: bytes) -> None:
    """Проверяет размер файла и наличие кириллических знаков."""
    if len(data) < MIN_BYTES:
        raise errors.TarsError(
            f"Шрифт {name} слишком маленький. Скачайте шрифты заново.",
            step="шрифты",
        )
    from reportlab.pdfbase.ttfonts import TTFont

    try:
        face = TTFont(name, io.BytesIO(data)).face
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        raise errors.TarsError(
            f"Файл шрифта {name} не читается. Скачайте шрифты заново.",
            step="шрифты",
        ) from exc
    for code in CYRILLIC:
        if not face.charToGlyph or face.charToGlyph.get(code, 0) < MIN_GLYPH:
            raise errors.TarsError(
                f"В шрифте {name} нет русских букв. Документы выйдут без кириллицы.",
                step="шрифты",
            )


def ready() -> bool:
    """True, если все нужные шрифты на диске и прошли проверку размера."""
    for name in REQUIRED:
        path = LIB_DIR / name
        if not path.exists() or path.stat().st_size < MIN_BYTES:
            return False
    return True


def ensure() -> dict[str, Path]:
    """Гарантирует шрифты с кириллицей: проверяет диск, при необходимости качает."""
    config.ensure_dirs()
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    missing = [name for name in REQUIRED if not (LIB_DIR / name).exists()]
    if missing:
        last: Exception | None = None
        for url in DEB_URLS:
            try:
                found = _extract_fonts(_read_deb(url))
            except Exception as exc:  # noqa: BLE001 - зеркало может не ответить
                last = exc
                continue
            for name in REQUIRED:
                data = found.get(name)
                if data:
                    (LIB_DIR / name).write_bytes(data)
            break
        else:
            errors.log_error(last or OSError("нет зеркал"), "шрифты")
            raise errors.TarsError(_download_message, step="шрифты")
    result: dict[str, Path] = {}
    for name in REQUIRED:
        path = LIB_DIR / name
        if not path.exists():
            raise errors.TarsError(_download_message, step="шрифты")
        data = path.read_bytes()
        _check_file(name, data)
        result[name] = path
    return result


def state() -> dict[str, Any]:
    """Состояние шрифтов для ответа пользователю: только имена и размеры."""
    items = []
    for name in REQUIRED:
        path = LIB_DIR / name
        items.append(
            {
                "name": name,
                "size": path.stat().st_size if path.exists() else 0,
                "ready": path.exists() and path.stat().st_size >= MIN_BYTES,
            }
        )
    return {"fonts": items, "ready": all(item["ready"] for item in items)}


def tool_state(args: dict[str, Any]) -> str:
    del args
    data = state()
    if data["ready"]:
        lines = [f"- {item['name']} ({item['size'] // 1024} КБ)" for item in data["fonts"]]
        return "Шрифты с кириллицей на месте:\n" + "\n".join(lines)
    return "Шрифты с кириллицей не загружены. Скачируются при первой генерации документа."