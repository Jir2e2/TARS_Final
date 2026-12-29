"""Вывод схемы в SVG и в PNG: чистый Python плюс Pillow."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import fonts

AMP = chr(38)
ESCAPES = (
    (AMP, AMP + "amp;"),
    (chr(60), AMP + "lt;"),
    (chr(62), AMP + "gt;"),
    (chr(34), AMP + "quot;"),
)
INCH = 96.0


def escape(text: str) -> str:
    """Экранирует текст для XML: каждому знаку своя замена."""
    result = str(text)
    for key, value in ESCAPES:
        result = result.replace(key, value)
    return result


def to_svg(scene: list[dict[str, Any]], width: int, height: int) -> str:
    """Собирает SVG-строку: схема без сторонних библиотек."""
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]
    for item in scene:
        kind = item["kind"]
        if kind == "rect":
            parts.append(
                f'<rect x="{item["x"]:.1f}" y="{item["y"]:.1f}" width="{item["w"]:.1f}" '
                f'height="{item["h"]:.1f}" fill="{item["fill"]}"/>'
            )
        elif kind == "line":
            parts.append(
                f'<line x1="{item["x1"]:.1f}" y1="{item["y1"]:.1f}" x2="{item["x2"]:.1f}" '
                f'y2="{item["y2"]:.1f}" stroke="{item.get("stroke", "#000000")}" '
                f'stroke-width="{item.get("width", 1)}"/>'
            )
        elif kind == "circle":
            parts.append(
                f'<circle cx="{item["x"]:.1f}" cy="{item["y"]:.1f}" r="{item["r"]}" '
                f'fill="{item["fill"]}"/>'
            )
        elif kind == "poly":
            points = " ".join(f"{x:.1f},{y:.1f}" for x, y in item["points"])
            fill = item.get("fill") or "none"
            stroke = item.get("stroke", "none")
            parts.append(
                f'<polygon points="{points}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="{item.get("width", 1)}"/>'
            )
        elif kind == "text":
            rotate = item.get("rotate")
            extra = (
                f' transform="rotate({rotate} {item["x"]:.1f} {item["y"]:.1f})"'
                if rotate
                else ""
            )
            weight = ' font-weight="bold"' if item.get("bold") else ""
            parts.append(
                f'<text x="{item["x"]:.1f}" y="{item["y"]:.1f}" '
                f'font-family="Liberation Sans, Arial, sans-serif" '
                f'font-size="{item.get("size", 14)}" fill="#1F1F1F" '
                f'text-anchor="{item.get("anchor", "start")}"{weight}{extra}>'
                f'{escape(item["text"])}</text>'
            )
    parts.append("</svg>")
    return "\n".join(parts)


def to_png(scene: list[dict[str, Any]], width: int, height: int) -> bytes:
    """Растеризует схему в PNG через Pillow на файле шрифта с кириллицей."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    font_path = fonts.path_for("sans", "regular")
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    sizes = sorted({int(item.get("size", 14)) for item in scene if item["kind"] == "text"} | {14})
    loaded = {size: _font(font_path, size) for size in sizes}
    loaded_bold = {size: _font(font_path, size, True) for size in sizes}
    for item in scene:
        kind = item["kind"]
        if kind == "rect":
            draw.rectangle(
                [item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]],
                fill=item["fill"],
            )
        elif kind == "line":
            draw.line(
                [item["x1"], item["y1"], item["x2"], item["y2"]],
                fill=item.get("stroke", "#000000"),
                width=int(item.get("width", 1)),
            )
        elif kind == "circle":
            draw.ellipse(
                [item["x"] - item["r"], item["y"] - item["r"],
                 item["x"] + item["r"], item["y"] + item["r"]],
                fill=item["fill"],
            )
        elif kind == "poly":
            points = [(x, y) for x, y in item["points"]]
            fill = item.get("fill")
            draw.polygon(points, fill=fill or None, outline=item.get("stroke") or None)
            if item.get("width") and fill:
                draw.line(
                    points + [points[0]],
                    fill=item.get("stroke") or fill,
                    width=int(item.get("width", 1)),
                    joint="curve",
                )
        elif kind == "text":
            size = int(item.get("size", 14))
            font = loaded_bold.get(size) or loaded.get(size)
            _text(draw, item, font)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _font(font_path: Path, size: int, bold: bool = False):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(font_path), size)
    except Exception:  # noqa: BLE001 - шрифт может быть недоступен
        return ImageFont.load_default()


def _text(draw, item: dict[str, Any], font) -> None:
    text = str(item.get("text") or "")
    if not text:
        return
    x, y = float(item["x"]), float(item["y"])
    anchor = item.get("anchor", "start")
    try:
        box = draw.textbbox((0, 0), text, font=font)
        width, height = box[2] - box[0], box[3] - box[1]
    except Exception:  # noqa: BLE001 - замер не критичен
        width, height = len(text) * 7, 12
    if anchor == "middle":
        x -= width / 2
    elif anchor == "end":
        x -= width
    y -= height / 2
    draw.text((x, y), text, font=font, fill="#1F1F1F")


def text_page(lines: list[str], width: int = 1000, height: int = 700) -> bytes:
    """PNG с текстом: превью документа, когда страницу PDF нечем открыть."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    font_path = fonts.path_for("serif", "regular")
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width, 60], fill="#F2F2F2")
    draw.text((24, 18), (lines[0] if lines else "Документ")[:80], font=_font(font_path, 26),
              fill="#1F1F1F")
    y = 90
    font = _font(font_path, 16)
    for line in lines[1:]:
        if y > height - 40:
            break
        draw.text((24, y), line[:90], font=font, fill="#333333")
        y += 26
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()