"""Подпись и печать: общие пути к файлам и блок для reportlab."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import config


def stamp_paths() -> list[Path]:
    """Файлы печати и подписи: печать, подпись и общая картинка."""
    return [
        config.DATA_DIR / "stamps" / "stamp.png",
        config.DATA_DIR / "stamps" / "signature.png",
        config.DATA_DIR / "stamps" / "both.png",
    ]


def both_path() -> Path:
    """Один файл с печатью и подписью вместе."""
    return config.DATA_DIR / "stamps" / "both.png"


def stamp_files() -> list[Path]:
    """Только существующие файлы: общая картинка заменяет раздельные печать и подпись."""
    combined = both_path()
    if combined.exists():
        return [combined]
    return [
        path
        for path in (config.DATA_DIR / "stamps" / "stamp.png",
                     config.DATA_DIR / "stamps" / "signature.png")
        if path.exists()
    ]


def _ratio(path: Path) -> float:
    """Отношение высоты картинки к ширине, чтобы не сплющить подпись."""
    from PIL import Image

    try:
        with Image.open(str(path)) as picture:
            return (picture.height or 1) / (picture.width or 1)
    except Exception:  # noqa: BLE001 - файл может быть нечитаем
        return 0.5


def _size(path: Path, width: float) -> tuple[float, float]:
    """Ширина и высота с сохранением пропорций и пределом по высоте."""
    ratio = _ratio(path)
    limit = 1.6 * width
    if ratio * width <= limit:
        return width, ratio * width
    return limit / ratio, limit


def images(width: int) -> list[Any]:
    """Картинки печати и подписи для вставки в документ."""
    from reportlab.platypus import Image

    result: list[Any] = []
    for path in stamp_files():
        wide, tall = _size(path, width)
        result.append(Image(str(path), width=wide, height=tall))
    return result


def signature_flow(element: dict[str, Any], styles: dict[str, Any],
                   width: float) -> list[Any]:
    """Поле «Подпись» и печать: справа (по умолчанию), слева или под подписью."""
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    label = element.get("label") or "Подпись"
    line = element.get("line") or "____________________ / ____________________"
    sign: list[Any] = []
    if element.get("role"):
        sign.append(Paragraph(element["role"], styles["body"]))
    sign.append(Paragraph(f"{label}: {line}", styles["body"]))
    if element.get("date"):
        sign.append(Paragraph(element["date"], styles["body"]))
    if element.get("name"):
        sign.append(Paragraph(element["name"], styles["body"]))
    position = element.get("stamp_position") or "right"
    stamps = images(56)
    right: Any = stamps if stamps else Spacer(1, 1)
    if position == "under":
        flow: list[Any] = [Spacer(1, 14)]
        for block in sign:
            flow.append(block)
        for stamp in stamps:
            flow.append(stamp)
        flow.append(Spacer(1, 6))
        return flow
    row = [right, sign] if position == "left" else [sign, right]
    widths = [width * 0.34, width * 0.66] if position == "left" \
        else [width * 0.66, width * 0.34]
    table = Table([row], colWidths=widths)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return [Spacer(1, 14), table, Spacer(1, 6)]


def auto_signature(styles: dict[str, Any], width: float) -> list[Any]:
    """Печать и подпись в правом нижнем углу: место определила модель."""
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    stamps = images(62)
    if not stamps:
        return []
    row = [Spacer(1, 1), Paragraph("М.П.", styles["body"])] + stamps
    widths = [width * 0.40, width * 0.12] + [width * 0.24 for _ in stamps]
    table = Table([row], colWidths=widths, hAlign="RIGHT")
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return [Spacer(1, 30), table]