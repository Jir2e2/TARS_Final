"""Диаграммы: SVG на чистом Python и PNG через Pillow. Без сторонних библиотек."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import errors, fonts

KINDS = ("bar", "line", "pie", "hbar")
PALETTE = ("#2F5597", "#C00000", "#548235", "#7030A0", "#BF8F00", "#1F6F8B")
MIN_SIDE = 320
MAX_SIDE = 1600


def _fail(message: str) -> None:
    raise errors.TarsError(message, step="диаграмма")


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", ".").replace(" ", "").replace("\u00a0", "")
        try:
            return float(cleaned)
        except ValueError:
            return default
    return default


def _label(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize(spec: Any) -> dict[str, Any]:
    """Проверяет описание диаграммы и заполняет умолчания."""
    if not isinstance(spec, dict):
        _fail("Описание диаграммы должно быть объектом.")
    kind = str(spec.get("kind") or spec.get("type") or "bar").strip().lower()
    if kind in ("column", "столбик", "столб"):
        kind = "bar"
    if kind in ("row",):
        kind = "hbar"
    if kind not in KINDS:
        _fail(f"Неизвестный вид диаграммы «{spec.get('kind')}». Доступно: {', '.join(KINDS)}.")
    labels = spec.get("labels") or spec.get("categories") or []
    if not isinstance(labels, list) or not labels:
        _fail("Перечислите подписи диаграммы в поле «labels».")
    labels = [_label(item) for item in labels]
    series = spec.get("series") or spec.get("data")
    if series is None and "values" in spec:
        series = [{"name": spec.get("name") or spec.get("title") or "Данные",
                   "values": spec["values"]}]
    if not isinstance(series, list) or not series:
        _fail("Перечислите числа диаграммы в поле «series».")
    clean_series = []
    for item in series:
        if not isinstance(item, dict):
            _fail("Ряд диаграммы должен быть объектом с полями «name» и «values».")
        values = item.get("values") or item.get("data")
        if not isinstance(values, list) or not values:
            _fail(f"В ряде «{_label(item.get('name')) or 'без названия'}» нет чисел.")
        values = [_number(value) for value in values]
        if kind == "pie":
            values = [abs(value) for value in values]
        clean_series.append({"name": _label(item.get("name")) or "Данные", "values": values})
    width = int(min(max(_number(spec.get("width"), 900), MIN_SIDE), MAX_SIDE))
    height = int(min(max(_number(spec.get("height"), 480), MIN_SIDE), MAX_SIDE))
    return {
        "kind": kind,
        "title": _label(spec.get("title") or spec.get("caption")),
        "labels": labels,
        "series": clean_series,
        "width": width,
        "height": height,
        "y_title": _label(spec.get("y_title") or spec.get("axis_title")),
    }


def _nice_step(top: float) -> float:
    if top <= 0:
        return 1.0
    rough = top / 5.0
    power = 10 ** (len(str(int(rough))) - 1) if rough >= 1 else 0.1
    for factor in (1, 2, 5, 10):
        step = power * factor
        if step >= rough:
            return step
    return power * 10


def _fmt(value: float) -> str:
    if abs(value - round(value)) < 0.001:
        return str(int(round(value)))
    return f"{value:.1f}"


def _scene(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Рисуемые фигуры: прямоугольники, линии, текст."""
    items: list[dict[str, Any]] = []
    width, height = spec["width"], spec["height"]
    title = spec["title"]
    top = 20 if not title else 56
    left, right, bottom = 78, width - 24, height - 62
    labels, series = spec["labels"], spec["series"]
    if spec["kind"] == "pie":
        return _pie_scene(spec, items)
    biggest = max(max(item["values"]) for item in series)
    lowest = min(0, min(min(item["values"]) for item in series))
    span = (biggest - lowest) or 1.0
    step = _nice_step(span)
    ceiling = lowest + step
    while ceiling < biggest:
        ceiling += step
    floor = lowest
    scale = (bottom - top) / (ceiling - floor or 1.0)
    if title:
        items.append({"kind": "text", "x": width / 2, "y": 26, "text": title,
                      "size": 22, "anchor": "middle", "bold": True})
    if spec["y_title"]:
        items.append({"kind": "text", "x": 16, "y": (top + bottom) / 2,
                      "text": spec["y_title"], "size": 14, "rotate": -90,
                      "anchor": "middle"})
    value = floor
    while value <= ceiling + 0.001:
        y = bottom - (value - floor) * scale
        items.append({"kind": "line", "x1": left, "y1": y, "x2": right, "y2": y,
                      "stroke": "#BFBFBF", "width": 1})
        if abs(value) > 0.0001 or floor == 0:
            items.append({"kind": "text", "x": left - 8, "y": y + 5, "text": _fmt(value),
                          "size": 14, "anchor": "end"})
        value += step
    items.append({"kind": "line", "x1": left, "y1": top, "x2": left, "y2": bottom,
                  "stroke": "#404040", "width": 2})
    items.append({"kind": "line", "x1": left, "y1": bottom, "x2": right, "y2": bottom,
                  "stroke": "#404040", "width": 2})
    horizontal = spec["kind"] == "hbar"
    group_width = (bottom - top) if horizontal else (right - left)
    slot = group_width / max(1, len(labels))
    thickness = slot * 0.7 / max(1, len(series)) if slot > 0 else 10
    for label_index, label in enumerate(labels):
        base = top + slot * label_index if horizontal else left + slot * label_index
        for series_index, item in enumerate(series):
            value = item["values"][label_index] if label_index < len(item["values"]) else 0
            color = PALETTE[series_index % len(PALETTE)]
            if horizontal:
                y = base + slot * 0.15 + thickness * series_index
                length = max(0.0, (value - floor) * scale)
                items.append({"kind": "rect", "x": left, "y": y, "w": length,
                              "h": max(2.0, thickness * 0.82), "fill": color})
                items.append({"kind": "text", "x": left + length + 6, "y": y + thickness / 2,
                              "text": _fmt(value), "size": 13, "anchor": "start"})
            else:
                x = base + slot * 0.15 + thickness * series_index
                y = bottom - (value - floor) * scale
                items.append({"kind": "rect", "x": x, "y": y, "w": max(2.0, thickness * 0.82),
                              "h": max(1.0, bottom - y), "fill": color})
                if spec["kind"] == "bar":
                    items.append({"kind": "text", "x": x + thickness / 2,
                                  "y": y - 6, "text": _fmt(value), "size": 13,
                                  "anchor": "middle"})
        if horizontal:
            items.append({"kind": "text", "x": left - 8, "y": base + slot / 2,
                          "text": label, "size": 14, "anchor": "end"})
        else:
            items.append({"kind": "text", "x": base + slot / 2, "y": bottom + 20,
                          "text": label, "size": 14, "anchor": "middle"})
    if spec["kind"] == "line":
        for series_index, item in enumerate(series):
            color = PALETTE[series_index % len(PALETTE)]
            points = []
            for label_index, label in enumerate(labels):
                value = item["values"][label_index] if label_index < len(item["values"]) else 0
                x = left + slot * (label_index + 0.5)
                y = bottom - (value - floor) * scale
                points.append((x, y))
                items.append({"kind": "circle", "x": x, "y": y, "r": 4, "fill": color})
            if len(points) > 1:
                items.append({"kind": "poly", "points": points, "stroke": color,
                              "width": 3, "fill": None})
    _legend(items, spec, left, right, bottom)
    return items


def _pie_scene(spec: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import math

    width, height = spec["width"], spec["height"]
    title = spec["title"]
    series = spec["series"]
    labels = spec["labels"]
    if title:
        items.append({"kind": "text", "x": width / 2, "y": 26, "text": title,
                      "size": 22, "anchor": "middle", "bold": True})
    if len(series) > 1:
        _fail("Круговая диаграмма принимает один ряд чисел.")
    values = series[0]["values"]
    total = sum(values) or 1.0
    cx, cy, radius = width * 0.38, height * 0.55, min(width, height) * 0.30
    angle = -math.pi / 2
    for index, value in enumerate(values):
        share = value / total
        sweep = share * 2 * math.pi
        color = PALETTE[index % len(PALETTE)]
        points = [(cx, cy)]
        steps = max(2, int(sweep / 0.05))
        for part in range(steps + 1):
            current = angle + sweep * part / steps
            points.append((cx + radius * math.cos(current), cy + radius * math.sin(current)))
        items.append({"kind": "poly", "points": points, "fill": color,
                      "stroke": "#FFFFFF", "width": 2})
        label = labels[index] if index < len(labels) else ""
        middle = angle + sweep / 2
        lx, ly = cx + radius * 1.22 * math.cos(middle), cy + radius * 1.22 * math.sin(middle)
        text = f"{label} {share * 100:.0f}%" if label else f"{share * 100:.0f}%"
        items.append({"kind": "text", "x": lx, "y": ly, "text": text, "size": 14,
                      "anchor": "middle"})
        angle += sweep
    legend_y = top_legend(height)
    items.append({"kind": "text", "x": cx, "y": legend_y, "text": series[0]["name"],
                  "size": 14, "anchor": "middle"})
    return items


def top_legend(height: int) -> int:
    return height - 24


def _legend(items: list[dict[str, Any]], spec: dict[str, Any], left: int, right: int,
            bottom: int) -> None:
    series = spec["series"]
    if len(series) < 2:
        return
    cursor_x = float(left)
    y = float(bottom + 44)
    for index, item in enumerate(series):
        color = PALETTE[index % len(PALETTE)]
        items.append({"kind": "rect", "x": cursor_x, "y": y - 9, "w": 14, "h": 12,
                      "fill": color})
        items.append({"kind": "text", "x": cursor_x + 22, "y": y, "text": item["name"],
                      "size": 14, "anchor": "start"})
        cursor_x += 22 + 14 * max(4, len(item["name"])) + 18
        if cursor_x > right - 80:
            cursor_x = float(left)
            y += 22




from . import raster


def render(spec: Any, png_path: str | Path, svg_path: str | Path | None = None,
           style: Any = None) -> dict[str, Any]:
    """Рисует диаграмму: PNG (и SVG, если путь задан). Возвращает пути."""
    del style
    data = normalize(spec)
    scene = _scene(data)
    png = Path(png_path)
    png.parent.mkdir(parents=True, exist_ok=True)
    png.write_bytes(raster.to_png(scene, data["width"], data["height"]))
    result: dict[str, Any] = {"png": str(png), "width": data["width"], "height": data["height"]}
    if svg_path:
        svg = Path(svg_path)
        svg.parent.mkdir(parents=True, exist_ok=True)
        svg.write_text(
            raster.to_svg(scene, data["width"], data["height"]), encoding="utf-8"
        )
        result["svg"] = str(svg)
    return result


def tool_create(args: dict[str, Any]) -> str:
    """Инструмент агента: рисует диаграмму и отдаёт ссылку на файл."""
    from .. import artifacts, documents

    spec = args.get("chart") or args.get("spec") or args
    folder = artifacts.ensure_dirs()
    path = documents.unique_path(folder, "диаграмма.png")
    chart = render(spec, path, path.with_suffix(".svg"))
    chat_id = args.get("chat_id")
    if not isinstance(chat_id, int):
        chat_id = None
    item = artifacts.save(
        kind="chart",
        file_name=path.name,
        file_path=path,
        mime="image/png",
        chat_id=chat_id,
        title=str(spec.get("title") or "диаграмма"),
    )
    return "Диаграмма готова. Ссылка: " + item["download"] + " Файл: " + chart["png"]


TOOLS = (
    {
        "name": "chart_create",
        "description": (
            "Рисует диаграмму (столбики, линия, круги) по числам и сохраняет "
            "картинку. Используй, когда просят показать числа графиком."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "chart": {"type": "object", "description": "Описание диаграммы"},
                "spec": {"type": "object", "description": "Описание диаграммы"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["chart"],
        },
        "handler": tool_create,
        "dangerous": False,
        "read_only": False,
    },
)
