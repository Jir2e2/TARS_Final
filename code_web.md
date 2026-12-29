This file is a merged representation of a subset of the codebase, containing specifically included files, combined into a single document by Repomix.

# File Summary

## Purpose
This file contains a packed representation of a subset of the repository's contents that is considered the most important context.
It is designed to be easily consumable by AI systems for analysis, code review,
or other automated processes.

## File Format
The content is organized as follows:
1. This summary section
2. Repository information
3. Directory structure
4. Repository files (if enabled)
5. Multiple file entries, each consisting of:
  a. A header with the file path (## File: path/to/file)
  b. The full contents of the file in a code block

## Usage Guidelines
- This file should be treated as read-only. Any changes should be made to the
  original repository files, not this packed version.
- When processing this file, use the file path to distinguish
  between different files in the repository.
- Be aware that this file may contain sensitive information. Handle it with
  the same level of security as you would the original repository.

## Notes
- Some files may have been excluded based on .gitignore rules and Repomix's configuration
- Binary files are not included in this packed representation. Please refer to the Repository Structure section for a complete list of file paths, including binary files
- Only files matching these patterns are included: tars/server/**/*.py, tars/server/static/**/*, tars/builders/*.py
- Files matching patterns in .gitignore are excluded
- Files matching default ignore patterns are excluded
- Files are sorted by Git change count (files with more changes are at the bottom)

# Directory Structure
```
tars/
  builders/
    __init__.py
    charts.py
    docgen.py
    docx_builder.py
    pdf_builder.py
    pptx_builder.py
    raster.py
    schema.py
    signature.py
    style.py
    xls_copy.py
    xlsx_builder.py
    zip_builder.py
  server/
    static/
      css/
        base.css
        chat.css
        panels.css
      fonts/
        Inter-Variable.woff2
      icons/
        apple-touch-icon.png
        favicon-32.png
        icon-192.png
        icon-512.png
        icon-maskable-192.png
        icon-maskable-512.png
      js/
        api.js
        app.js
        chat_cards.js
        chat_input.js
        chat_stream.js
        chat.js
        connect.js
        diag.js
        export_md.js
        files.js
        guide.js
        icons.js
        onboarding.js
        save_file.js
        settings_about.js
        settings_backup.js
        settings_commands.js
        settings_data.js
        settings_keys.js
        settings_mail.js
        settings_memory.js
        settings_providers.js
        settings_schedule.js
        settings_stock.js
        settings_templates.js
        settings_tenders.js
        settings_watches.js
        settings.js
        text.js
        ui.js
      index.html
      manifest.webmanifest
      sw.js
    __init__.py
    app.py
    routes_backup.py
    routes_charts.py
    routes_chats.py
    routes_commands.py
    routes_connect.py
    routes_custom_tools.py
    routes_diag.py
    routes_docs.py
    routes_export.py
    routes_guide.py
    routes_images.py
    routes_kb.py
    routes_keys.py
    routes_mail.py
    routes_memory.py
    routes_models.py
    routes_ocr.py
    routes_org.py
    routes_report.py
    routes_rostender.py
    routes_search.py
    routes_setup.py
    routes_staff.py
    routes_stamps.py
    routes_stream.py
    routes_system.py
    routes_templates.py
    routes_tender_letters.py
    routes_uploads.py
    routes_voice.py
    routes_warehouse.py
    routes_watches.py
    routes_web.py
    routes_zip.py
```

# Files

## File: tars/builders/__init__.py
```python
"""Сборщики файлов: PDF, DOCX, XLSX, PPTX, CSV, диаграммы, архивы."""

from __future__ import annotations

__all__ = (
    "charts",
    "docgen",
    "docx_builder",
    "pdf_builder",
    "pptx_builder",
    "raster",
    "schema",
    "signature",
    "style",
    "xlsx_builder",
    "zip_builder",
)
```

## File: tars/builders/charts.py
```python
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
```

## File: tars/builders/docgen.py
```python
"""Единая точка сборки документа: схема, реквизиты, правила, файл."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .. import artifacts, db, documents, errors, fonts, memory, orgcard, stamps
from . import schema, style
from .style import DocStyle

PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}", re.IGNORECASE)

# Незаполненная метка превращается в аккуратный пропуск, а не в {{inn}} в тексте.
BLANK = "_" * 8
SIGNATURE_BLANK = "_" * 16
SIGNATURE_MARK = re.compile(r"подпись|м\.п\.|signature", re.IGNORECASE)

# Сокращение имён в полях подписи: тройка слов кириллицей с заглавной буквы.
NAME_WORD = re.compile(r"[А-ЯЁ][а-яё]+")
SURNAME_SUFFIX = ("ов", "ев", "ёв", "ин", "ын", "ская", "ской", "ко", "ук", "их", "ых")
# В этих строках полное имя обязательно: паспортные данные и «в лице …».
NAME_GUARD = re.compile(r"в\s+лице|паспорт", re.IGNORECASE)


# Просьбы, после которых правило оформления из памяти применимо к документу.
STYLE_ASKS = (
    "как в образце",
    "как в примере",
    "по стилю",
    "оформление как",
    "используй правило оформления",
    "по шаблону оформления",
    # Пользователь назвал шрифт, размер, выравнивание или поля: это тоже
    # просьба об оформлении, правила памяти применяем.
    "шрифт",
    "размер шрифта",
    "кегль",
    "выравнивание",
    "поля",
    "times new roman",
    "arial",
    "как в прошлый раз",
    "как раньше",
    "так же как",
)
# Настройка «оформление из памяти на все документы»: ключ в таблице settings.
STYLE_ALL_KEY = "style_all_docs"

# Сколько последних реплик чата попадает в промпт модели, пишущей документ.
CONTEXT_TURNS = 6
# Предел одной реплики из чата и всей переписки в промпте документа: этот
# вызов делается один раз за документ, поэтому объём здесь дешевле повторов
# истории. Образец и правки должны доехать целиком.
CONTEXT_MSG_CHARS = 8000
CONTEXT_TOTAL_CHARS = 24000
# Сколько правил пользователя отдаём модели, пишущей документ.
RULES_LIMIT = 12
# Предел текста прикреплённого файла в промпте документа.
ATTACHMENT_FILE_CHARS = 20000
# Путь вложения в пометке, которую attachments добавляет к сообщению чата.
ATTACHMENT_PATH = re.compile(r"файл на диске:\s*(\S+)", re.IGNORECASE)
# Форматы картинок из чата: с ними модель видит разметку на скриншоте.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".webp": "image/webp"}
# Подсказка про разметку на скриншоте: модель ориентируется по ней.
SCREENSHOT_RULE = (
    "Если среди материалов есть скриншот с разметкой (стрелки, обводка, "
    "надписи от руки), это указание пользователя: куда в документе ставить "
    "печать, подпись, логотип и какой текст или блок куда идёт. "
    "Ориентируйся по разметке, а не по общему виду."
)


def _setting_value(key: str, default: str = "0") -> str:
    """Значение настройки из таблицы settings: своё или значение по умолчанию."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    value = str((row or {}).get("value") or "").strip()
    return value or default


def effort_for_chat(chat_id: int | None) -> str:
    """Уровень размышлений по режиму чата: «Быстрый» не думает, «Глубокий» думает.

    Документы пишет отдельный вызов модели. Б mode режима он тоже должен
    работать по-настоящему, а не думать вхолостую в быстром режиме.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return "none"
    row = db.fetch_one("SELECT depth FROM chats WHERE id = ?", (chat_id,))
    depth = str((row or {}).get("depth") or "fast")
    return "high" if depth == "deep" else "none"


def style_all_docs() -> bool:
    """Настройка применения правила оформления ко всем документам."""
    return _setting_value(STYLE_ALL_KEY, "0") == "1"


def style_asked(ask: str) -> bool:
    """True, если просьба содержит фразу о применении правила оформления."""
    low = str(ask or "").lower()
    return any(key in low for key in STYLE_ASKS)


def style_for(chat_id: int | None = None, ask: str = "") -> DocStyle:
    """Оформление документа: правила памяти только по просьбе или по настройке.

    Правило из памяти не применяется к каждому документу подряд: клиент просит
    «как в образце» или включает настройку style_all_docs. Иначе документ
    собирают так, как описала схема.
    """
    del chat_id
    if not (style_asked(ask) or style_all_docs()):
        return style.apply_rules([])
    # Память отдаёт правила от новых к старым. Применяем наоборот: свежее
    # правило важнее старого, иначе последний изученный образец проигрывает
    # самому первому.
    rules = list(memory.list_rules(enabled_only=True))
    rules.reverse()
    return style.apply_rules(rules)


def _replace(text: str, values: dict[str, str]) -> str:
    """Подставляет реквизиты организации в текст документа.

    Метку без данных оставляет на месте: ниже её заменит пустое место.
    """

    def swap(match: re.Match) -> str:
        key = match.group(1).lower()
        return values.get(key, match.group(0))

    return PLACEHOLDER.sub(swap, text)


def _leftover(text: str, signature: bool = False) -> str:
    """Метку без данных превращает в пустое место для ручного заполнения."""
    blank = SIGNATURE_BLANK if signature else BLANK
    return PLACEHOLDER.sub(blank, text)


def _is_signature(item: dict[str, Any]) -> bool:
    """True для строк подписи: там пропуск длиннее, чтобы хватило места руке."""
    if item.get("type") == "signature":
        return True
    return any(
        SIGNATURE_MARK.search(str(item.get(key) or ""))
        for key in ("text", "label", "role", "date", "line", "caption")
    )


def apply_requisites(schema_doc: dict[str, Any], values: dict[str, str]) -> dict[str, Any]:
    """Заменяет {{inn}} и подобные метки на реквизиты организации.

    Метку, которой нет в реквизитах, документ не показывает: вместо неё
    остаётся пустое место для заполнения от руки.
    """
    result = dict(schema_doc)
    elements = []
    for element in schema_doc.get("elements") or []:
        item = dict(element)
        signature = _is_signature(element)
        for key in ("text", "label", "role", "date", "line", "caption"):
            if isinstance(item.get(key), str):
                item[key] = _leftover(_replace(item[key], values), signature)
        for key in ("items",):
            if item.get(key):
                item[key] = [
                    _leftover(_replace(str(value), values), signature)
                    for value in item[key]
                ]
        if item.get("headers"):
            item["headers"] = [
                _leftover(_replace(str(value), values), signature)
                for value in item["headers"]
            ]
        if item.get("rows"):
            item["rows"] = [
                [_leftover(_replace(str(value), values), signature) for value in row]
                for row in item["rows"]
            ]
        elements.append(item)
    result["elements"] = elements
    result["title"] = _leftover(_replace(str(result.get("title") or ""), values))
    return result


def _is_name_word(token: str) -> bool:
    """Слово кириллицей с заглавной буквы: похоже на часть имени человека."""
    return bool(NAME_WORD.fullmatch(token))


def _surname_place(words: list[str]) -> int:
    """Номер слова-фамилии: по типичному окончанию, иначе первое слово."""
    for index, word in enumerate(words):
        if word.endswith(SURNAME_SUFFIX):
            return index
    return 0


def _shorten_name(words: list[str]) -> str:
    """Тройка «Фамилия Имя Отчество» в любом порядке → «Фамилия И.О.»."""
    place = _surname_place(words)
    rest = [word for index, word in enumerate(words) if index != place]
    initials = " ".join(f"{word[0]}." for word in rest)
    return f"{words[place]} {initials}"


def short_name(value: str) -> str:
    """Имя в поле подписи: полное имя сокращает до «Фамилия И.О.».

    Меняем только тройки слов кириллицей с заглавной буквы. Лишние слова
    вокруг остаются на месте. Значения с цифрами, кавычками и другими
    знаками, двухсловные значения и строки «в лице …» остаются как есть:
    там полное имя нужно или смысл неясен.
    """
    text = value if isinstance(value, str) else ""
    if not text.strip() or NAME_GUARD.search(text):
        return text
    words = text.split()
    result: list[str] = []
    changed = False
    index = 0
    while index < len(words):
        if not _is_name_word(words[index]):
            result.append(words[index])
            index += 1
            continue
        start = index
        while index + 1 < len(words) and _is_name_word(words[index + 1]):
            index += 1
        run = words[start : index + 1]
        if len(run) == 3:
            result.append(_shorten_name(run))
            changed = True
        else:
            result.extend(run)
        index += 1
    return " ".join(result) if changed else text


def shorten_signatures(schema_doc: dict[str, Any]) -> dict[str, Any]:
    """Имена в полях подписи пишет сокращённо, остальной текст не трогает."""
    result = dict(schema_doc)
    elements = []
    for element in schema_doc.get("elements") or []:
        if element.get("type") != "signature":
            elements.append(element)
            continue
        item = dict(element)
        for key in ("name", "role"):
            if isinstance(item.get(key), str):
                item[key] = short_name(item[key])
        elements.append(item)
    result["elements"] = elements
    return result


GENERIC_TITLES = frozenset({
    "документ", "новый документ", "без названия", "document", "untitled",
})


def ensure_title(schema_doc: dict[str, Any]) -> dict[str, Any]:
    """Ставит заголовок документа первым элементом, если модель его не назвала.

    Служебные названия вида «Документ» в тело не попадают: пользователь
    их не просил, а корневой title всё равно служит именем файла.
    """
    elements = list(schema_doc.get("elements") or [])
    cleaned = [
        element for element in elements
        if not (
            element.get("type") == "title"
            and str(element.get("text") or "").strip().lower() in GENERIC_TITLES
        )
    ]
    if any(element.get("type") == "title" for element in cleaned):
        result = dict(schema_doc)
        result["elements"] = cleaned
        return result
    root_title = str(schema_doc.get("title") or "").strip()
    if root_title.lower() in GENERIC_TITLES:
        result = dict(schema_doc)
        result["elements"] = cleaned
        return result
    result = dict(schema_doc)
    result["elements"] = [{"type": "title", "text": schema_doc["title"]}] + cleaned
    return result


def ensure_signature_field(schema_doc: dict[str, Any]) -> dict[str, Any]:
    result = dict(schema_doc)
    if result.get("signature") == "auto" and not result.get("elements"):
        return result
    if result.get("signature") != "auto":
        return result
    if schema.has_signature_field(schema_doc):
        return result
    elements = list(schema_doc.get("elements") or [])
    elements.append({"type": "signature", "label": "М.П.", "auto": True})
    result["elements"] = elements
    return result


def format_for(schema_doc: dict[str, Any]) -> str:
    """Формат берётся из format либо из kind, чтобы схема работала с любым полем."""
    return str(schema_doc.get("format") or schema_doc.get("kind") or "pdf").strip().lower()


def file_name(schema_doc: dict[str, Any]) -> str:
    """Имя файла из заголовка документа."""
    stem = documents.clean_name(schema_doc.get("title") or "документ")[:60]
    # Заголовок не должен тащить формат второй раз: «файл.xlsx.xlsx».
    suffix = f".{format_for(schema_doc)}"
    if stem.lower().endswith(suffix):
        stem = stem[: -len(suffix)]
    return f"{stem}{suffix}"


def _builder_for(fmt: str):
    if fmt == "pdf":
        from . import pdf_builder as builder
    elif fmt == "docx":
        from . import docx_builder as builder
    elif fmt == "csv":
        from . import xlsx_builder as builder
    elif fmt == "xlsx":
        from . import xlsx_builder as builder
    elif fmt == "pptx":
        from . import pptx_builder as builder
    else:
        raise errors.TarsError(
            f"Неизвестный формат «{fmt}». Доступно: {', '.join(schema.FORMATS)}.",
            step="документ",
        )
    return builder


def build(schema_doc: dict[str, Any], chat_id: int | None = None,
          source: str = "schema", ask: str = "") -> dict[str, Any]:
    """Собирает файл по проверенной схеме и запоминает его как готовый файл."""
    checked = schema.validate(schema_doc)
    doc_style = style_for(chat_id, ask)
    checked = ensure_signature_field(checked)
    checked = ensure_title(checked)
    orgcard.ensure_table()
    # Подстановка идёт всегда: с пустой карточкой организации метки
    # становятся пустыми местами, а не сырыми {{...}} в документе.
    requisites = {
        str(key): str(value) for key, value in orgcard.filled().items()
    }
    checked = apply_requisites(checked, requisites)
    # Имена в полях подписи сокращаем до «Фамилия И.О.» до отдачи построителям.
    checked = shorten_signatures(checked)
    fmt = format_for(checked)
    builder = _builder_for(fmt)
    name = file_name(checked)
    target = documents.unique_path(config_dir(), name)
    builder.build(checked, target, doc_style) if fmt != "csv" else builder.build_csv(
        checked, target, doc_style
    )
    item = artifacts.save(
        kind=fmt,
        file_name=target.name,
        file_path=target,
        mime=schema.MIME.get(fmt, "application/octet-stream"),
        chat_id=chat_id,
        title=checked["title"],
    )
    return report_item(item, checked, doc_style, source)


def config_dir():
    from .. import config

    return config.DATA_DIR / "artifacts"


def report_item(item: dict[str, Any], checked: dict[str, Any], doc_style: DocStyle,
                source: str) -> dict[str, Any]:
    """Ответ пользователю: карточка файла, без служебного JSON."""
    del checked, doc_style
    item = dict(item)
    item["source"] = source
    item["message"] = (
        f"Документ «{item['title']}» готов. Нажмите «Скачать», чтобы сохранить файл."
    )
    return item


def _chat_of(args: dict[str, Any]) -> int | None:
    """Настоящий номер чата из аргументов: 0 и строки означают «неизвестно»."""
    value = args.get("chat_id")
    if isinstance(value, int) and value > 0:
        return value
    return None


def _result_line(item: dict[str, Any]) -> str:
    """Ответ инструмента: карточка файла, путь на диске для поверки."""
    return (
        f"{item['message']} Ссылка: {item['download']} "
        f"файл на диске: {item['file_path']}"
    )


def _pairs(raw: Any) -> list[tuple[str, str]]:
    """Пары замен из ответа модели: только текст и без повторов."""
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        old = str(item.get("from") or "").strip()
        new = str(item.get("to") or "").strip()
        if not old or not new or old == new or old in seen:
            continue
        seen.add(old)
        pairs.append((old, new))
    return pairs


def _replace_in_paragraph(paragraph: Any, pairs: list[tuple[str, str]]) -> int:
    """Замена текста в абзаце целиком: верстка абзаца остаётся на месте."""
    full = paragraph.text
    if not full:
        return 0
    changed = 0
    for old, new in pairs:
        if old in full:
            full = full.replace(old, new)
            changed += 1
    if not changed:
        return 0
    if not paragraph.runs:
        paragraph.add_run(full)
        return changed
    paragraph.runs[0].text = full
    for run in paragraph.runs[1:]:
        run.text = ""
    return changed


def _replace_everywhere(document: Any, pairs: list[tuple[str, str]]) -> int:
    """Проходит абзацы и таблицы документа и применяет все пары замен."""
    changed = 0
    for paragraph in document.paragraphs:
        changed += _replace_in_paragraph(paragraph, pairs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    changed += _replace_in_paragraph(paragraph, pairs)
    for section in document.sections:
        for holder in (section.header, section.footer):
            for paragraph in holder.paragraphs:
                changed += _replace_in_paragraph(paragraph, pairs)
    return changed


def tool_copy_edit(args: dict[str, Any]) -> str:
    """Инструмент агента: копия образца с заменой данных."""
    import docx

    raw_path = str(args.get("file") or args.get("path") or "").strip().strip('"')
    if not raw_path:
        raise errors.TarsError(
            "Укажите путь к файлу образца из пометки о вложении.",
            step="документ",
        )
    path = Path(raw_path)
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{path.name}» не найден на диске. Прочитайте его "
            "doc_read_file и повторите.", step="документ",
        )
    pairs = _pairs(args.get("replacements"))
    if not pairs:
        raise errors.TarsError(
            "Список замен пуст. Прочитайте файл doc_read_file и передайте "
            "пары: [{from: «что заменить», to: «на что»}].", step="документ",
        )
    suffix = path.suffix.lower()
    if suffix in (".xls", ".xlsx"):
        # Модель часто зовёт этот инструмент и для таблиц: смысл просьбы
        # один — точная копия, поэтому самим отправляем копию в xls-инструмент.
        from . import xls_copy

        return xls_copy.tool_xls_copy_edit(args)
    if suffix != ".docx":
        raise errors.TarsError(
            "Точная копия работает с файлами Word (DOCX) и таблицами "
            "Excel (XLS, XLSX).", step="документ",
        )
    chat_id = _chat_of(args)
    target = documents.unique_path(
        config_dir(), path.name
    )
    target.write_bytes(path.read_bytes())
    document = docx.Document(str(target))
    changed = _replace_everywhere(document, pairs)
    document.save(str(target))
    item = artifacts.save(
        kind="docx",
        file_name=target.name,
        file_path=target,
        mime="application/vnd.openxmlformats-officedocument"
        ".wordprocessingml.document",
        chat_id=chat_id,
        title=path.stem[:120],
    )
    message = (
        f"Готово: копия файла «{path.name}» с заменой {changed} значений. "
        "Вёрстка, таблицы и шрифты те же, что в образце: изменены только "
        "данные. Нажмите «Скачать», чтобы сохранить файл."
    )
    return message + f" Ссылка: {item['download']} файл на диске: {target}"


def _has_content(body: dict[str, Any]) -> bool:
    """True, если в схеме есть хоть один элемент с настоящим содержимым."""
    for item in body.get("elements") or body.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("text") or item.get("items") or item.get("rows"):
            return True
        if item.get("type") in ("image", "chart", "signature", "pagebreak"):
            return True
    return False


def tool_create(args: dict[str, Any]) -> str:
    """Инструмент агента: собирает документ по описанию (схеме)."""
    body = args.get("schema") or args.get("document") or {}
    if not isinstance(body, dict) or not body:
        raise errors.TarsError(
            "Опишите документ: заголовок, формат и элементы.", step="документ"
        )
    if not _has_content(body):
        raise errors.TarsError(
            "В документе нет текста: опишите элементы с содержимым "
            "(заголовки, абзацы, таблицы, подпись). Пустой документ "
            "пользователю не нужен.", step="документ",
        )
    item = build(body, chat_id=_chat_of(args), source="schema")
    return _result_line(item)


def tool_build_from_text(args: dict[str, Any]) -> str:
    """Инструмент агента: собирает документ по просьбе словами."""
    ask = str(args.get("query") or args.get("text") or "").strip()
    if not ask:
        raise errors.TarsError("Напишите, какой документ нужен.", step="документ")
    chat_id = _chat_of(args)
    description = schema_from_text(ask, chat_id)
    # Каркас из заголовков без содержания пользователю не нужен.
    if not _has_content(description):
        raise errors.TarsError(
            "Документ собрался без содержания: модель вернула только "
            "заголовки. Опишите задачу подробнее: что за документ, по "
            "каким данным, какие разделы и таблицы.", step="документ",
        )
    item = build(description, chat_id=chat_id, source="text", ask=ask)
    return _result_line(item)


# Предел текста готового файла в просьбе о переделке.
REGENERATE_TEXT_CHARS = 60000


def _existing_text(file_path: Path) -> str:
    """Текст уже готового файла: по нему модель правит, а не пишет заново."""
    from .. import knowledge

    try:
        return str(knowledge.extract_text(file_path) or "").strip()
    except Exception as exc:  # noqa: BLE001 - текст мог не раскрыться
        errors.log_error(exc, f"текст файла для переделки {file_path.name}")
        return ""


def tool_regenerate(args: dict[str, Any]) -> str:
    """Инструмент агента: переделывает существующий файл, не создавая новый."""
    ask = str(args.get("query") or args.get("changes") or args.get("text") or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, что поправить в файле.", step="документ"
        )
    chat_id = _chat_of(args)
    found = artifacts.find_by_name(
        str(args.get("file") or args.get("name") or ""), chat_id
    )
    path = Path(found.get("file_path") or "")
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{found.get('file_name') or ''}» пропал с диска. "
            "Создайте документ заново.",
            step="документ",
        )
    current = _existing_text(path)[:REGENERATE_TEXT_CHARS]
    if current:
        ask = (
            f"{ask}\n\nТекущий текст файла «{found.get('title') or ''}» "
            f"(правь его, а не пиши новый):\n{current}"
        )
    description = schema_from_text(ask, chat_id)
    # Модель иногда отвечает каркаском: только заголовки без содержания.
    # Такой файл заменил бы полный документ пустышкой — не пускаем.
    if not _has_content(description):
        raise errors.TarsError(
            "Переделка получилась без содержания: модель вернула только "
            "заголовки. Поправьте документ ещё раз или опишите правки "
            "подробнее.", step="документ",
        )
    fresh = build(description, chat_id=None, source="text", ask=ask)
    fresh_path = Path(fresh["file_path"])
    item = artifacts.replace(
        found["id"], fresh_path,
        kind=fresh.get("kind") or found.get("kind") or "",
        mime=fresh.get("mime") or found.get("mime") or "",
        title=fresh.get("title") or found.get("title") or "",
    )
    # Свежая запись осталась без файла: файл перенесён на место старого.
    # Убираем её, иначе в «Файлах» висит строка «файл пропал с диска».
    artifacts.delete(fresh["id"])
    message = (
        f"Файл «{item['title']}» переделан: правки на месте, "
        f"новый файл не создан. Нажмите «Скачать», чтобы сохранить."
    )
    return message + f" Ссылка: {item['download']} файл на диске: {item['file_path']}"


TOOLS = (
    {
        "name": "doc_copy_edit",
        "description": (
            "Делает точную копию готового файла Word и меняет в ней только "
            "данные. Файл остаётся точь-в-точь как образец: та же вёрстка, "
            "таблицы, шрифты, шапка, те же абзацы — отличаются только "
            "подставленные значения. Отвечай этим инструментом ПЕРВЫМ на "
            "просьбы: «сделай точную копию», «точь-в-точь как оригинал», "
            "«такой же документ, но с другими данными», «сделай такой же, "
            "но с моими данными», «копия этого документа для Иванова». "
            "Сначала прочитай файл doc_read_file, потом вызови этот "
            "инструмент со списком замен: [{from, to}]. Строки from бери "
            "ДОСЛОВНО как в файле: если фамилия, имя и отчество стоят в "
            "разных ячейках, замени их отдельными парами. Не используй "
            "doc_from_template и doc_build_from_text: они дописывают "
            "содержимое и ломают структуру образца."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string",
                         "description": "Путь к файлу образца из пометки о вложении"},
                "replacements": {
                    "type": "array",
                    "description": "Пары «что заменить» → «на что»",
                    "items": {"type": "object"},
                },
                "chat_id": {"type": "integer", "description": "Номер чата"},
            },
            "required": ["file", "replacements"],
        },
        "handler": tool_copy_edit,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_create",
        "description": (
            "Собирает файл документа (PDF, DOCX, XLSX, PPTX, CSV) по строгому "
            "описанию: заголовок, абзацы с выравниванием, списки, таблицы, "
            "картинки, диаграммы, поле подписи. Оформитель добавляет реквизиты "
            "организации и печать."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "schema": {"type": "object", "description": "Описание документа"},
                "document": {"type": "object", "description": "Описание документа"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
        },
        "handler": tool_create,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_build_from_text",
        "description": (
            "Собирает документ с нуля по просьбе обычными словами. Отвечай "
            "этим инструментом на человеческие просьбы: «сделай договор "
            "поставки кабеля», «коммерческое предложение на щиты», «оформи "
            "письмо», «сделай бумагу», «нужный документ», «типовой "
            "договор», «сделай как вчера», «оформи как обычно». Если "
            "пользователь прикрепил файл-образец и просит «такую же, но с "
            "другими данными» или «точную копию» — это НЕ этот случай: там "
            "отвечай doc_copy_edit (DOCX) или xls_copy_edit (XLS, XLSX). "
            "Структуру и оформление выбирает модель, реквизиты подставляет сама."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Какой документ нужен"},
                "text": {"type": "string", "description": "Какой документ нужен"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["query"],
        },
        "handler": tool_build_from_text,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_regenerate",
        "description": (
            "Переделывает уже готовый файл по замечаниям: тот же файл "
            "обновляется на месте, новый не появляется. Отвечай этим "
            "инструментом на человеческие просьбы правок: «поправь письмо», "
            "«убери это», «добавь пункт», «переделай документ», «тот файл "
            "ещё раз», «сделай как надо было». Пример: «переделай файл "
            "Письмо.docx: убери пункт про аналоги»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string",
                         "description": "Имя файла или номер из «Файлы»"},
                "query": {"type": "string", "description": "Что поправить"},
                "changes": {"type": "string", "description": "Что поправить"},
                "chat_id": {"type": "integer", "description": "Номер чата"},
            },
            "required": ["file", "query"],
        },
        "handler": tool_regenerate,
        "dangerous": False,
        "read_only": False,
    },
)


# Одно правило и в подсказке, и в сообщениях модели: имена людей в документах.
SHORT_NAME_RULE = (
    "Имена людей пиши сокращённо: Фамилия И.О. — в подписях, таблицах, темах "
    "писем и полях. Полное имя (Фамилия Имя Отчество) оставляй только там, где "
    "это обязательно: паспортные данные, \"в лице …\", \"действующий на "
    "основании …\". Не сокращай названия организаций и должности."
)

# Правило целостности таблиц: позиции и лоты не склеиваются в одну строку.
TABLE_RULE = (
    "Каждая позиция или лот — отдельный ряд таблицы. Столбцы одинаковые во всех "
    "рядах. Названия столбцов задавай в headers. Не склеивай позиции в одну "
    "строку. Числа пиши без разделителей разрядов."
)

SCHEMA_HINT = (
    "Опиши документ как JSON. Поля: title (заголовок), format (pdf, docx, xlsx, "
    "csv, pptx), elements (список элементов). Элементы: title, heading (level 1-3), "
    "paragraph (text, align LEFT/CENTER/RIGHT/BOTH, font_size, bold), list (items), "
    "table (headers, rows), image (path), chart (kind bar/line/pie, labels, series), "
    "signature (label, role, date, stamp_position: right/left/under — "
    "печать справа, слева или под подписью; stamp_mm — размер печати "
    "в миллиметрах), pagebreak. Элемент title в тело добавляй только "
    "когда пользователь назвал заголовок документа. Для коротких записей "
    "и файлов без названия пользователя элемент title не нужен: корневой "
    "title всё равно нужен как имя файла, в тело он не попадёт. "
    "Реквизиты своей организации "
    "подставляй только метками {{inn}}, {{bank_account}}, {{address}}, "
    "{{bank_name}}, {{bic}} — программа вставит данные организации. "
    "Не придумывай реквизиты, суммы, названия контрагентов, даты и номера "
    "документов: для контрагента, дат и номеров пиши пропуск из подчёркиваний "
    "«________» или нейтральный текст, например «№ ________ от ________», "
    "«за период ________», «Контрагент ________». Остальные метки вида "
    "{{...}} использовать нельзя. "
    + TABLE_RULE
    + " "
    + SHORT_NAME_RULE
    + " "
    "Если пользователь назвал шрифт, размер или выравнивание, примени их к "
    "документу: поля font, font_size, align у элементов. Правила и образец "
    "из переписки важнее твоих привычек."
)

# Образец из чата или вложения: документ должен повторять его вид.
EXAMPLE_RULE = (
    "Если в переписке есть образец письма или документа (в чате или во "
    "вложении), повтори его структуру: те же разделы в том же порядке, те же "
    "названия полей и заголовки столбцов таблиц, те же типовые фразы и "
    "формулировки. Меняй только переменные части: номера, даты, наименования, "
    "количество. Свою иную структуру не придумывай."
)

# Ответ строго схемой: без этого модель «плывёт» и добавляет текст вокруг JSON.
JSON_ONLY = (
    "Ответь только JSON-схемой документа. Никаких слов, пояснений, markdown "
    "и приветствий: только JSON."
)


def _extract_json(text: str) -> dict[str, Any]:
    """Достаёт объект-схему из ответа модели, даже вокруг служебных слов."""
    from .. import errors

    start = text.find("{")
    if start < 0:
        raise errors.TarsError(
            "Модель не смогла описать документ. Скажите иначе, что нужно, "
            "например «сделай договор поставки».",
            step="документ",
        )
    import json

    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(text[start:])
    except ValueError as exc:
        raise errors.TarsError(
            "Ответ модели получился неполным. Попробуйте ещё раз или смените модель.",
            step="документ",
        ) from exc
    if not isinstance(data, dict):
        raise errors.TarsError(
            "Модель описала документ не в том виде. Попробуйте ещё раз.", step="документ"
        )
    return data


def _recent_turns(chat_id: int | None) -> str:
    """Последние реплики чата: образец письма, правки и требования пользователя.

    Модель, которая пишет документ, работает отдельным вызовом и переписку не
    видит. Без неё письмо выходит общим: образец и правки теряются.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return ""
    rows = db.fetch_all(
        "SELECT role, content FROM messages WHERE chat_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (chat_id, CONTEXT_TURNS),
    )
    turns: list[str] = []
    used = 0
    for row in reversed(rows):
        role = str(row.get("role") or "").strip()
        if role not in ("user", "assistant"):
            continue
        content = str(row.get("content") or "").strip()
        if not content:
            continue
        content = content[:CONTEXT_MSG_CHARS]
        label = "Пользователь:" if role == "user" else "Ассистент:"
        turn = f"{label} {content}"
        if used + len(turn) > CONTEXT_TOTAL_CHARS:
            break
        turns.append(turn)
        used += len(turn)
    return "\n\n".join(turns)


def _last_attachment_image(chat_id: int | None) -> Path | None:
    """Последняя картинка из чата: скин с разметкой для сборки документа.

    Модель, которая пишет документ, работает отдельным вызовом. Без этой
    картинки она не видит, куда поставить печать или подпись.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return None
    import json as _json

    rows = db.fetch_all(
        "SELECT attachments FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, CONTEXT_TURNS),
    )
    from .. import config as _config

    for row in rows:
        raw = row.get("attachments")
        if not raw:
            continue
        try:
            names = _json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            continue
        for name in reversed([str(item) for item in (names or [])]):
            if Path(name).suffix.lower() not in IMAGE_SUFFIXES:
                continue
            path = _config.DATA_DIR / "uploads" / str(chat_id) / name
            if path.exists():
                return path
    return None


def _image_part(path: Path) -> dict[str, Any]:
    """Картинка как часть сообщения image_url для запроса к модели."""
    import base64

    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    mime = IMAGE_MIME.get(path.suffix.lower(), "image/png")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{encoded}"},
    }


def _last_attachment_text(chat_id: int | None) -> str:
    """Текст последнего прикреплённого документа: ТЗ или образец письма.

    Пометка о вложении хранит только первые символры документа. Модель,
    которая пишет письмо, должна видеть перечень работ, поставок и модели из
    ТЗ целиком: иначе она их не переносит в письмо.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return ""
    rows = db.fetch_all(
        "SELECT content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, CONTEXT_TURNS),
    )
    from .. import knowledge

    for row in rows:
        content = str(row.get("content") or "")
        found = ATTACHMENT_PATH.search(content)
        if not found:
            continue
        path = Path(found.group(1).strip().strip('"'))
        try:
            text = str(knowledge.extract_text(path) or "").strip()
        except Exception as exc:  # noqa: BLE001 - файл мог не раскрыться
            errors.log_error(exc, f"вложение для документа {path.name}")
            continue
        if not text:
            continue
        head = text[:ATTACHMENT_FILE_CHARS]
        return f"Документ «{path.name}» целиком:\n{head}"
    return ""


def _rules_block() -> str:
    """Правила пользователя из памяти: он ставит их целенаправленно."""
    rules = memory.list_rules(enabled_only=True)[:RULES_LIMIT]
    lines: list[str] = []
    for index, rule in enumerate(rules, start=1):
        text = str(rule.get("text") or "").strip()
        if text:
            lines.append(f"{index}. {text}")
    return "\n".join(lines)


def _skills_block(ask: str) -> str:
    """Навыки, чьи имена названы в просьбе: свои правила для этих документов."""
    low = str(ask or "").lower()
    parts: list[str] = []
    for skill in memory.list_skills(enabled_only=True):
        name = str(skill.get("name") or "").strip()
        if not name or name.lower() not in low:
            continue
        content = str(skill.get("content") or "").strip()
        parts.append(f"Навык «{name}»:\n{content}")
    return "\n\n".join(parts)


RULES_BLOCK_HEADING = (
    "Правила пользователя. Выполняй их дословно: они важнее любых общих "
    "советов и твоих привычек."
)

CONTEXT_BLOCK_HEADING = (
    "Переписка с пользователем (образец письма, правки, требования). Если "
    "пользователь присылал образец или указывал, что должно содержаться в "
    "документе, бери формулировки, структуру и обязательные пункты из образца "
    "и правок."
)

FILES_BLOCK_HEADING = (
    "Прикреплённый пользователем документ (ТЗ, образец письма). Обязательные "
    "пункты документа бери из него: перечень работ и поставок, модели и "
    "характеристики переноси дословно."
)


def schema_from_text(ask: str, chat_id: int | None = None) -> dict[str, Any]:
    """Просит модель описать документ по просьбе и возвращает проверяемую схему."""
    from .. import models_catalog, providers

    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="документ",
        )
    model = models_catalog.current_model_id()
    system = (
        "Ты составляешь документы предпринимателя в России. "
        "Отвечай русским языком и только данными документа. "
        "Не придумывай реквизиты и суммы. "
        "Реквизиты своей организации подставляй только метками "
        "{{inn}}, {{bank_account}}, {{address}}, {{bank_name}}, {{bic}}. "
        "Для контрагента, дат и номеров документов пиши пропуск из подчёркиваний "
        "«________» или нейтральный текст: «№ ________ от ________», "
        "«за период ________», «Контрагент ________». "
        "Других меток вида {{...}} использовать нельзя. "
        + SHORT_NAME_RULE
        + "\n\n"
        + SCHEMA_HINT
    )
    # Изолированный вызов не знает ни правил, ни переписки: добираем их руками.
    extra: list[str] = []
    rules = _rules_block()
    if rules:
        extra.append(f"{RULES_BLOCK_HEADING}\n{rules}")
    skills = _skills_block(ask)
    if skills:
        extra.append(skills)
    turns = _recent_turns(chat_id)
    if turns:
        extra.append(f"{CONTEXT_BLOCK_HEADING}\n{turns}")
    attached = _last_attachment_text(chat_id)
    if attached:
        extra.append(f"{FILES_BLOCK_HEADING}\n{attached}")
    if extra:
        system = system + "\n\n" + "\n\n".join(extra) + "\n\n" + EXAMPLE_RULE
    system = system + "\n\n" + JSON_ONLY + "\n\n" + SCREENSHOT_RULE
    image = _last_attachment_image(chat_id)
    if image is not None:
        user_content: Any = [
            {"type": "text", "text": ask},
            _image_part(image),
        ]
    else:
        user_content = ask
    result = providers.chat(
        provider,
        model,
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
        tools=None,
        reasoning_effort=effort_for_chat(chat_id),
    )
    text = (result.text or "").strip()
    if not text:
        raise errors.TarsError(
            "Модель не ответила. Попробуйте ещё раз или смените модель.", step="документ"
        )
    return _extract_json(text)
```

## File: tars/builders/docx_builder.py
```python
"""DOCX на python-docx: кириллица, выравнивание, таблицы, картинки, печать."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import fonts
from . import signature as marks
from .style import DEFAULT_LINE_SPACING, DocStyle, normalize_align

ALIGN = {
    "LEFT": "LEFT",
    "CENTER": "CENTER",
    "RIGHT": "RIGHT",
    "BOTH": "JUSTIFY",
}


def _families(style: DocStyle) -> tuple[str, str]:
    """Начертания шрифтов в документе: обычное и жирное."""
    regular = fonts.FONTS[style.family if style.family in fonts.FONTS else "serif"]["regular"]
    bold = fonts.FONTS["serif"]["bold"]
    if style.font_name:
        return style.font_name, style.font_name
    return regular.replace(".ttf", ""), bold.replace(".ttf", "")


def _style_run(run: Any, style: DocStyle, element: dict[str, Any], bold: bool) -> None:
    from docx.shared import Pt

    regular, bold_family = _families(style)
    heading = element.get("type") in ("title", "heading")
    font_name = regular
    if heading and style.heading_font:
        font_name = style.heading_font
    elif bold and heading and style.heading_font:
        font_name = style.heading_font
    run.font.name = font_name
    run.font.size = Pt(style.size_for(element))
    run.bold = bold
    if style.text_color:
        from docx.shared import RGBColor

        run.font.color.rgb = RGBColor.from_string(style.text_color)


def _set_line_spacing(paragraph: Any, style: DocStyle) -> None:
    """Межстрочный интервал из правила памяти. Значение по умолчанию вид не меняет."""
    if style.line_spacing != DEFAULT_LINE_SPACING:
        paragraph.paragraph_format.line_spacing = style.line_spacing


def _set_first_line(paragraph: Any, style: DocStyle) -> None:
    """Красная строка из правила памяти: 0 — без отступа."""
    if style.first_line_mm > 0:
        from docx.shared import Mm

        paragraph.paragraph_format.first_line_indent = Mm(style.first_line_mm)


def _paragraph(document: Any, style: DocStyle, element: dict[str, Any],
               text: str, indent: int = 0) -> Any:
    """Абзац с выравниванием из запроса и шрифтом по умолчанию."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    wanted = normalize_align(element.get("align")) or style.default_align
    paragraph = document.add_paragraph()
    paragraph.alignment = getattr(WD_ALIGN_PARAGRAPH, ALIGN.get(wanted, "LEFT"))
    paragraph.paragraph_format.space_after = Pt(6)
    _set_line_spacing(paragraph, style)
    if indent:
        paragraph.paragraph_format.left_indent = Cm(indent)
    if element.get("type") not in ("title", "heading"):
        _set_first_line(paragraph, style)
    for index, line in enumerate(text.split("\n")):
        if index:
            paragraph.add_run().add_break()
        run = paragraph.add_run(line)
        _style_run(run, style, element, style.bold_for(element))
    return paragraph


def _frame(section: Any, style: DocStyle) -> None:
    """Шапка и подвал страницы из правила памяти."""
    from docx.shared import Pt

    for holder, text in ((section.header, style.header_text),
                         (section.footer, style.footer_text)):
        if not text:
            continue
        paragraph = holder.paragraphs[0] if holder.paragraphs else holder.add_paragraph()
        run = paragraph.add_run(text)
        run.font.name = style.font_name or _families(style)[0]
        run.font.size = Pt(max(8, style.body_size - 2))
        if style.text_color:
            from docx.shared import RGBColor

            run.font.color.rgb = RGBColor.from_string(style.text_color)


def _shade_cell(cell: Any, fill: str) -> None:
    """Заливка ячейки шапки таблицы из правила памяти."""
    try:
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement

        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), fill.lstrip("#"))
        tc_pr.append(shd)
    except Exception:  # noqa: BLE001 - заливка не обязательна для сборки
        pass


def _table(document: Any, element: dict[str, Any], style: DocStyle) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    headers = list(element.get("headers") or [])
    rows = element.get("rows") or []
    columns = max([len(headers)] + [len(row) for row in rows] + [1])
    headers += [""] * (columns - len(headers))
    table = document.add_table(rows=1, cols=columns)
    table.style = "Table Grid"
    for index, text in enumerate(headers):
        cell = table.rows[0].cells[index]
        paragraph = cell.paragraphs[0]
        run = paragraph.add_run(text)
        _style_run(run, style, element, True)
        if style.table_header_fill:
            _shade_cell(cell, style.table_header_fill)
    for row in rows:
        cells = table.add_row().cells
        for index in range(columns):
            value = row[index] if index < len(row) else ""
            paragraph = cells[index].paragraphs[0]
            run = paragraph.add_run(value)
            _style_run(run, style, element, False)
    if element.get("caption"):
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(element["caption"])
        run.font.size = Pt(10)
        run.font.name = _families(style)[0]


def _image(document: Any, element: dict[str, Any], style: DocStyle) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm

    wanted = normalize_align(element.get("align")) or "CENTER"
    paragraph = document.add_paragraph()
    paragraph.alignment = getattr(WD_ALIGN_PARAGRAPH, ALIGN.get(wanted, "CENTER"))
    paragraph.add_run().add_picture(str(element["path"]), width=Cm(element.get("width_mm") or 15))
    if element.get("caption"):
        caption = document.add_paragraph()
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _style_run(caption.add_run(element["caption"]), style, element, False)


def _signature(document: Any, element: dict[str, Any], style: DocStyle) -> None:
    """Поле «Подпись» и печать: справа (по умолчанию), слева или под подписью."""
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm

    label = element.get("label") or "Подпись"
    line = element.get("line") or "____________________ / ____________________"
    position = element.get("stamp_position") or "right"
    stamp_width = Cm((element.get("stamp_mm") or 45) / 10)
    stamps: list[Any] = []
    for path in marks.stamp_files():
        stamps.append(path)

    if position == "under":
        paragraph = document.add_paragraph()
        if element.get("role"):
            _style_run(paragraph.add_run(element["role"]), style, element, False)
        line_paragraph = document.add_paragraph()
        _style_run(line_paragraph.add_run(f"{label}: {line}"), style, element, False)
        if element.get("name"):
            name_paragraph = document.add_paragraph()
            _style_run(name_paragraph.add_run(element["name"]), style, element, False)
        stamp_paragraph = document.add_paragraph()
        for path in stamps:
            stamp_paragraph.add_run().add_picture(str(path), width=stamp_width)
        return

    table = document.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    cells = [table.cell(0, 0), table.cell(0, 1)]
    sign_cell = cells[1] if position == "left" else cells[0]
    stamp_cell = cells[0] if position == "left" else cells[1]
    paragraph = sign_cell.paragraphs[0]
    if element.get("role"):
        _style_run(paragraph.add_run(element["role"]), style, element, False)
    line_paragraph = sign_cell.add_paragraph()
    _style_run(line_paragraph.add_run(f"{label}: {line}"), style, element, False)
    if element.get("name"):
        name_paragraph = sign_cell.add_paragraph()
        _style_run(name_paragraph.add_run(element["name"]), style, element, False)
    stamp_paragraph = stamp_cell.paragraphs[0]
    stamp_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for path in stamps:
        stamp_paragraph.add_run().add_picture(str(path), width=stamp_width)


def _auto_signature(document: Any, style: DocStyle) -> None:
    """Печать и подпись в правом нижнем углу: место определила модель."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    paths = marks.stamp_files()
    if not paths:
        return
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(24)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _style_run(paragraph.add_run("М.П."), style, element={"type": "paragraph"}, bold=False)
    for path in paths:
        paragraph.add_run().add_picture(str(path), width=Cm(4.0))


def build(schema_doc: dict[str, Any], path: Path, style: DocStyle) -> Path:
    """Собирает DOCX по схеме документа."""
    import docx

    document = docx.Document()
    meta = schema_doc.get("meta") or {}
    document.core_properties.title = schema_doc["title"]
    document.core_properties.author = meta.get("author", "")
    from docx.shared import Mm, Pt

    normal = document.styles["Normal"]
    if style.font_name:
        normal.font.name = style.font_name
        normal.font.size = Pt(style.body_size)
    section = document.sections[0]
    margin = Mm(max(5, int(style.margin_mm)))
    section.left_margin = margin
    section.right_margin = margin
    _frame(section, style)
    for index, element in enumerate(schema_doc["elements"]):
        kind = element["type"]
        if kind == "pagebreak":
            document.add_page_break()
        elif kind == "title":
            element = dict(element)
            element["align"] = "CENTER"
            element["font_size"] = style.title_size
            _paragraph(document, style, element, element["text"])
        elif kind == "heading":
            level = max(1, min(3, int(element.get("level", 1))))
            element = dict(element)
            element["font_size"] = style.heading_sizes.get(level, style.body_size)
            _paragraph(document, style, element, element["text"])
        elif kind == "paragraph":
            _paragraph(document, style, element, element["text"])
        elif kind == "list":
            for number, item in enumerate(element["items"], start=1):
                mark = f"{number}." if element.get("ordered") else "•"
                _paragraph(document, style, element, f"{mark} {item}", indent=1)
        elif kind == "table":
            _table(document, element, style)
        elif kind == "image":
            _image(document, element, style)
        elif kind == "chart":
            from . import charts

            stem = str(path.with_suffix(""))
            rendered = charts.render(element["chart"], f"{stem}_рис{index + 1}.png")
            picture = dict(element)
            picture["path"] = rendered["png"]
            _image(document, picture, style)
        elif kind == "signature":
            if element.get("auto"):
                _auto_signature(document, style)
            else:
                _signature(document, element, style)
    document.save(str(path))
    return path


def extension() -> str:
    return "docx"
```

## File: tars/builders/pdf_builder.py
```python
"""PDF на reportlab: кириллица, выравнивание, таблицы, картинки, печать."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import errors, fonts
from . import signature as marks
from .style import DEFAULT_LINE_SPACING, DocStyle

MARGIN_MM = 20.0

_align_numbers = {"LEFT": 0, "CENTER": 1, "RIGHT": 2, "BOTH": 4}
AMP = chr(38)


def _leading(style: DocStyle, size: float, factor: float) -> float:
    """Высота строки: базовый множитель, растянутый интервалом из правила памяти."""
    return size * factor * (style.line_spacing / DEFAULT_LINE_SPACING)


def _page_margins_mm(margin_mm: int) -> tuple[float, float]:
    """Верхнее и нижнее поле PDF: 18 мм по умолчанию, но не больше бокового поля."""
    return min(18.0, float(margin_mm)), min(18.0, float(margin_mm))


def _escape(text: str) -> str:
    """Экранирует знаки разметки Paragraph."""
    result = str(text)
    result = result.replace(AMP, AMP + "amp;")
    result = result.replace(chr(60), AMP + "lt;")
    result = result.replace(chr(62), AMP + "gt;")
    return result


def _rich(text: str) -> str:
    """Текст с переносами строк в виде кода Paragraph."""
    return "<br/>".join(_escape(part) for part in text.split("\n"))


def register_fonts() -> None:
    """Регистрирует шрифты с кириллицей в reportlab."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    files = fonts.ensure()
    registered = pdfmetrics.getRegisteredFontNames()
    for (family, weight), name in fonts.FONT_NAMES.items():
        if name in registered:
            continue
        weights = fonts.FONTS[family]
        filename = weights.get(weight) or weights["regular"]
        path = files.get(filename)
        if path is None or not Path(path).exists():
            raise errors.TarsError(
                f"Не хватает шрифта {filename}. Документ без русских букв не собирается.",
                step="шрифты",
            )
        pdfmetrics.registerFont(TTFont(name, str(path)))


def _font_name(style: DocStyle, element: dict[str, Any], bold: bool) -> str:
    family = style.font_family(element)
    key = (family, "bold") if bold else (family, "regular")
    if key not in fonts.FONT_NAMES:
        key = (family, "regular")
    return fonts.FONT_NAMES[key]


def _styles(style: DocStyle) -> dict[str, Any]:
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.styles import ParagraphStyle

    enum = {"LEFT": 0, "CENTER": 1, "RIGHT": 2, "BOTH": 4}
    result: dict[str, Any] = {}
    body_color = None
    if style.text_color:
        from reportlab.lib.colors import HexColor

        body_color = HexColor(f"#{style.text_color}")
    result["body"] = ParagraphStyle(
        "body",
        fontName=_font_name(style, {}, False),
        fontSize=style.body_size,
        leading=_leading(style, style.body_size, 1.3),
        alignment=enum[style.default_align],
        spaceAfter=6,
        firstLineIndent=style.first_line_mm * 72.0 / 25.4,
    )
    if body_color is not None:
        result["body"].textColor = body_color
    for level, size in style.heading_sizes.items():
        result[f"h{level}"] = ParagraphStyle(
            f"h{level}",
            fontName=_font_name(style, {}, True),
            fontSize=size,
            leading=_leading(style, size, 1.25),
            alignment=enum[style.heading_align],
            spaceBefore=10,
            spaceAfter=6,
        )
        if body_color is not None:
            result[f"h{level}"].textColor = body_color
    result["title"] = ParagraphStyle(
        "title",
        fontName=_font_name(style, {}, True),
        fontSize=style.title_size,
        leading=_leading(style, style.title_size, 1.25),
        alignment=TA_CENTER,
        spaceBefore=14,
        spaceAfter=16,
    )
    result["caption"] = ParagraphStyle(
        "caption",
        fontName=fonts.FONT_NAMES[("sans", "regular")],
        fontSize=10,
        leading=13,
        alignment=TA_CENTER,
        spaceBefore=4,
    )
    result["cell"] = ParagraphStyle(
        "cell",
        fontName=fonts.FONT_NAMES[("sans", "regular")],
        fontSize=10,
        leading=12.5,
    )
    result["cell_head"] = ParagraphStyle(
        "cell_head",
        fontName=fonts.FONT_NAMES[("sans", "regular")],
        fontSize=10,
        leading=12.5,
    )
    return result


def _table_flow(element: dict[str, Any], styles: dict[str, Any],
                width: float, style: DocStyle | None = None) -> list[Any]:
    from reportlab.platypus import Paragraph, Table, TableStyle

    headers = list(element.get("headers") or [])
    rows = element.get("rows") or []
    columns = max([len(headers)] + [len(row) for row in rows] + [1])
    headers += [""] * (columns - len(headers))
    widths = element.get("widths")
    if widths and len(widths) == columns:
        total = sum(widths) or 1.0
        col_widths = [width * value / total for value in widths]
    else:
        col_widths = [width / columns] * columns
    data = [[Paragraph(text, styles["cell_head"]) for text in headers]]
    for row in rows:
        padded = list(row) + [""] * (columns - len(row))
        data.append([Paragraph(text, styles["cell"]) for text in padded])
    table = Table(data, colWidths=col_widths, repeatRows=1)
    head_fill = style.table_header_fill or "EDF0F7"
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, "#808080"),
                ("BACKGROUND", (0, 0), (-1, 0), f"#{head_fill.lstrip('#')}"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    flow: list[Any] = [table]
    if element.get("caption"):
        flow.append(Paragraph(element["caption"], styles["caption"]))
    return flow


def _image_flow(element: dict[str, Any], styles: dict[str, Any]) -> list[Any]:
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph

    size = element.get("width_mm") or 150
    ratio = _picture_ratio(element["path"])
    image = Image(
        element["path"], width=size * mm, height=size * mm * ratio, kind="direct"
    )
    image.hAlign = {"CENTER": "CENTER", "RIGHT": "RIGHT"}.get(element.get("align"), "LEFT")
    flow: list[Any] = [image]
    if element.get("caption"):
        flow.append(Paragraph(element["caption"], styles["caption"]))
    return flow


def _picture_ratio(path: str) -> float:
    """Отношение высоты картинки к ширине: чтобы не искажать пропорции."""
    from PIL import Image as Picture

    try:
        with Picture.open(path) as picture:
            return (picture.height or 1) / (picture.width or 1)
    except Exception:  # noqa: BLE001 - файл может быть нечитаем
        return 0.5


def _chart_flow(element: dict[str, Any], styles: dict[str, Any],
                index: int, path: Path) -> list[Any]:
    from . import charts

    stem = str(path.with_suffix(""))
    rendered = charts.render(element["chart"], f"{stem}_рис{index + 1}.png")
    return _image_flow(
        {
            "path": rendered["png"],
            "width_mm": element.get("width_mm") or 150,
            "caption": element.get("caption"),
            "align": element.get("align"),
        },
        styles,
    )


def _footer(canvas: Any, document: Any) -> None:
    from reportlab.lib.units import mm

    canvas.saveState()
    canvas.setFont(fonts_register_name(), 8)
    canvas.drawRightString(
        document.pagesize[0] - MARGIN_MM * mm, 12 * mm, f"Страница {document.page}"
    )
    canvas.restoreState()


def fonts_register_name() -> str:
    return fonts.FONT_NAMES[("serif", "regular")]


def build(schema_doc: dict[str, Any], path: Path, style: DocStyle) -> Path:
    """Собирает PDF по схеме документа."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )

    register_fonts()
    styles = _styles(style)
    margin_mm = max(5.0, float(style.margin_mm))
    top_mm, bottom_mm = _page_margins_mm(int(margin_mm))
    width = A4[0] - 2 * margin_mm * mm

    def _page_footer(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setFont(fonts_register_name(), 8)
        if style.header_text:
            canvas.drawString(
                margin_mm * mm,
                document.pagesize[1] - top_mm * mm * 0.55,
                style.header_text,
            )
        if style.footer_text:
            canvas.setFont(fonts_register_name(), 8)
            canvas.drawString(
                margin_mm * mm, 12 * mm, style.footer_text
            )
        canvas.drawRightString(
            document.pagesize[0] - margin_mm * mm, 12 * mm, f"Страница {document.page}"
        )
        canvas.restoreState()
    story: list[Any] = []
    for index, element in enumerate(schema_doc["elements"]):
        kind = element["type"]
        if kind == "pagebreak":
            story.append(PageBreak())
        elif kind == "title":
            story.append(Paragraph(_rich(element["text"]), styles["title"]))
        elif kind == "heading":
            level = max(1, min(3, int(element.get("level", 1))))
            story.append(Paragraph(_rich(element["text"]), styles[f"h{level}"]))
        elif kind == "paragraph":
            font = _font_name(style, element, style.bold_for(element))
            align = _align_numbers.get(element.get("align") or style.default_align, 0)
            story.append(
                Paragraph(
                    _rich(element["text"]),
                    ParagraphStyle(
                        f"p{index}",
                        parent=styles["body"],
                        fontName=font,
                        fontSize=style.size_for(element),
                        leading=_leading(style, style.size_for(element), 1.3),
                        alignment=align,
                        spaceAfter=6,
                    ),
                )
            )
        elif kind == "list":
            for number, item in enumerate(element["items"], start=1):
                mark = f"{number}." if element.get("ordered") else "•"
                story.append(
                    Paragraph(
                        f"{mark} {_rich(item)}",
                        ParagraphStyle(
                            f"li{index}_{number}",
                            parent=styles["body"],
                            leftIndent=16,
                            spaceAfter=3,
                        ),
                    )
                )
            story.append(Spacer(1, 4))
        elif kind == "table":
            story.append(KeepTogether(_table_flow(element, styles, width, style)))
        elif kind == "image":
            story.extend(_image_flow(element, styles))
        elif kind == "chart":
            story.append(KeepTogether(_chart_flow(element, styles, index, path)))
        elif kind == "signature":
            if element.get("auto"):
                story.extend(marks.auto_signature(styles, width))
            else:
                story.extend(marks.signature_flow(element, styles, width))
    document = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=margin_mm * mm,
        rightMargin=margin_mm * mm,
        topMargin=top_mm * mm,
        bottomMargin=bottom_mm * mm,
        title=schema_doc["title"],
        author=(schema_doc.get("meta") or {}).get("author", ""),
    )
    document.build(story, onFirstPage=_page_footer, onLaterPages=_page_footer)
    return path


def extension() -> str:
    return "pdf"
```

## File: tars/builders/pptx_builder.py
```python
"""PPTX на python-pptx: слайды по схеме документа, таблицы, картинки, печать."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import fonts
from . import signature as marks
from .style import DocStyle

SLIDE_W = 9144000.0
SLIDE_H = 6858000.0


def _font(style: DocStyle, bold: bool) -> str:
    if style.font_name:
        return style.font_name
    family = fonts.FONTS[style.family if style.family in fonts.FONTS else "serif"]
    name = fonts.FONTS["serif"]["bold"] if bold else family["regular"]
    return name.replace(".ttf", "")


def _slide_margins(slide: Any, style: DocStyle) -> None:
    """Поля слайда: python-pptx не задаёт поля печати, правило полей здесь молча пропускаем."""
    del slide, style


def _slide(document: Any, title: str = ""):
    """Новый слайд: пустой макет, текст добавляем сами."""
    layout = document.slide_layouts[6]
    slide = document.slides.add_slide(layout)
    return slide


def _textbox(slide: Any, left: float, top: float, width: float, height: float) -> Any:
    return slide.shapes.add_textbox(left, top, width, height)


def _fill_box(shape: Any, text: str, style: DocStyle, size: int, bold: bool,
              align: str = "LEFT") -> None:
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt

    from .style import normalize_align

    align_value = normalize_align(align) or "LEFT"
    mapping = {
        "LEFT": PP_ALIGN.LEFT,
        "CENTER": PP_ALIGN.CENTER,
        "RIGHT": PP_ALIGN.RIGHT,
        "BOTH": PP_ALIGN.JUSTIFY,
    }
    frame = shape.text_frame
    frame.word_wrap = True
    for index, line in enumerate(str(text).split("\n")):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        run = paragraph.add_run()
        run.text = line
        run.font.name = _font(style, bold)
        run.font.size = Pt(size)
        run.font.bold = bold
        paragraph.alignment = mapping.get(align_value, PP_ALIGN.LEFT)


def _bullets(slide: Any, element: dict[str, Any], style: DocStyle, top: float) -> None:
    from pptx.util import Emu

    shape = _textbox(slide, Emu(int(SLIDE_W * 0.12)), Emu(int(top)),
                     Emu(int(SLIDE_W * 0.76)), Emu(int(SLIDE_H * 0.7)))
    _fill_box(shape, "\n".join(element["items"]), style, style.body_size, False)


def _slide_title(slide: Any, text: str, style: DocStyle) -> None:
    from pptx.util import Emu

    shape = _textbox(slide, Emu(int(SLIDE_W * 0.08)), Emu(int(SLIDE_H * 0.06)),
                     Emu(int(SLIDE_W * 0.84)), Emu(int(SLIDE_H * 0.22)))
    _fill_box(shape, text, style, style.title_size, True, "CENTER")


def _table(slide: Any, element: dict[str, Any], style: DocStyle, top: float) -> None:
    from pptx.util import Emu, Pt

    headers = list(element.get("headers") or [])
    rows = element.get("rows") or []
    columns = max([len(headers)] + [len(row) for row in rows] + [1])
    headers += [""] * (columns - len(headers))
    shape = slide.shapes.add_table(
        len(rows) + 1, columns, Emu(int(SLIDE_W * 0.08)), Emu(int(top)),
        Emu(int(SLIDE_W * 0.84)), Emu(int(0.4 * SLIDE_H * min(1.0, 0.3 + len(rows) * 0.08))),
    )
    table = shape.table
    for column, text in enumerate(headers):
        cell = table.cell(0, column)
        cell.text = text
        run = cell.text_frame.paragraphs[0].runs[0]
        run.font.name = _font(style, False)
        run.font.size = Pt(max(11, style.body_size - 1))
        run.font.bold = True
    for row_index, row in enumerate(rows, start=1):
        for column in range(columns):
            value = row[column] if column < len(row) else ""
            cell = table.cell(row_index, column)
            cell.text = value
            run = cell.text_frame.paragraphs[0].runs[0]
            run.font.name = _font(style, False)
            run.font.size = Pt(max(11, style.body_size - 1))


def _picture(slide: Any, path: str, width_mm: int, top: float) -> None:
    from pptx.util import Emu

    picture = slide.shapes.add_picture(
        str(path), Emu(int(SLIDE_W * 0.5)), Emu(int(top)), width=Emu(int(width_mm * 36000))
    )
    picture.left = Emu(int(SLIDE_W * 0.5 - picture.width / 2))

def _signature(slide: Any, element: dict[str, Any], style: DocStyle) -> None:
    from pptx.util import Emu

    shape = _textbox(slide, Emu(int(SLIDE_W * 0.12)), Emu(int(SLIDE_H * 0.45)),
                     Emu(int(SLIDE_W * 0.5)), Emu(int(SLIDE_H * 0.3)))
    label = element.get("label") or "Подпись"
    line = element.get("line") or "____________________ / ____________________"
    text = f"{label}: {line}"
    if element.get("date"):
        text += f"\n{element['date']}"
    _fill_box(shape, text, style, style.body_size, False, "LEFT")
    paths = marks.stamp_files()
    if paths:
        picture = slide.shapes.add_picture(
            str(paths[0]), Emu(int(SLIDE_W * 0.7)), Emu(int(SLIDE_H * 0.55)),
            width=Emu(int(1800000)),
        )


def build(schema_doc: dict[str, Any], path: Path, style: DocStyle) -> Path:
    """Собирает PPTX по схеме документа."""
    from pptx import Presentation

    document = Presentation()
    document.slide_width = Emu_c(int(SLIDE_W))
    document.slide_height = Emu_c(int(SLIDE_H))
    title_slide = _slide(document)
    _slide_margins(title_slide, style)
    _slide_title(title_slide, schema_doc["title"], style)
    subtitle = _textbox(title_slide, Emu_c(int(SLIDE_W * 0.16)), Emu_c(int(SLIDE_H * 0.42)),
                        Emu_c(int(SLIDE_W * 0.68)), Emu_c(int(SLIDE_H * 0.2)))
    author = (schema_doc.get("meta") or {}).get("author") or ""
    _fill_box(subtitle, author, style, style.body_size, False, "CENTER")
    index = 0
    for element in schema_doc["elements"]:
        kind = element["type"]
        if kind == "pagebreak":
            continue
        if kind == "title":
            continue
        index += 1
        slide = _slide(document)
        _slide_margins(slide, style)
        top = SLIDE_H * 0.3
        if kind == "heading":
            level = max(1, min(3, int(element.get("level", 1))))
            _slide_title(slide, element["text"], style)
        elif kind == "paragraph":
            shape = _textbox(slide, Emu_c(int(SLIDE_W * 0.1)), Emu_c(int(top)),
                             Emu_c(int(SLIDE_W * 0.8)), Emu_c(int(SLIDE_H * 0.5)))
            _fill_box(shape, element["text"], style,
                      style.heading_sizes.get(3, style.body_size), False,
                      element.get("align") or style.default_align)
        elif kind == "list":
            _bullets(slide, element, style, top)
        elif kind == "table":
            _table(slide, element, style, top)
        elif kind in ("image", "chart"):
            source = element.get("path")
            if kind == "chart":
                from . import charts

                rendered = charts.render(element["chart"],
                                         f"{str(path.with_suffix(''))}_рис{index}.png")
                source = rendered["png"]
            if source and Path(source).exists():
                _picture(slide, source, element.get("width_mm") or 150, top)
            if element.get("caption"):
                shape = _textbox(slide, Emu_c(int(SLIDE_W * 0.1)), Emu_c(int(SLIDE_H * 0.72)),
                                 Emu_c(int(SLIDE_W * 0.8)), Emu_c(int(SLIDE_H * 0.15)))
                _fill_box(shape, element["caption"], style, 14, False, "CENTER")
        elif kind == "signature":
            if element.get("auto"):
                paths = marks.stamp_files()
                for number, item in enumerate(paths):
                    slide.shapes.add_picture(
                        str(item), Emu_c(int(SLIDE_W * 0.6 + number * 2200000)),
                        Emu_c(int(SLIDE_H * 0.6)), width=Emu_c(int(1900000)),
                    )
                shape = _textbox(slide, Emu_c(int(SLIDE_W * 0.1)),
                                 Emu_c(int(SLIDE_H * 0.6)), Emu_c(int(SLIDE_W * 0.4)),
                                 Emu_c(int(SLIDE_H * 0.15)))
                _fill_box(shape, "М.П.", style, style.body_size, False)
            else:
                _signature(slide, element, style)
    document.save(str(path))
    return path


def Emu_c(value: float):
    from pptx.util import Emu

    return Emu(int(value))


def extension() -> str:
    return "pptx"
```

## File: tars/builders/raster.py
```python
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
```

## File: tars/builders/schema.py
```python
"""Схема документа: проверка модели, умолчания, поиск полей подписи."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .. import errors

FORMATS = ("pdf", "docx", "xlsx", "csv", "pptx")

# Название столбца короче этого предела. Длиннее — уже значение, не заголовок.
HEADER_CELL_LIMIT = 40
# Значение-число: «12», «12,5», «1 500 ₽», «12 шт».
NUMBER_CELL = re.compile(
    r"^[-+]?\d+(?:[.,]\d+)?\s*"
    r"(?:шт|шт\.|м|кг|руб|руб\.|₽|%|л|кв\.\s*м|м2|м3|компл|компл\.)?\.?$",
    re.IGNORECASE,
)
# Служебные названия столбцов, где цифра — часть подписи.
HEADER_LABEL = re.compile(r"^(№|п/п|№\s*п/п|ед\.?\s*изм\.?)$", re.IGNORECASE)
# Цифра в значении ячейки: позиция таблицы, а не название столбца.
DIGIT = re.compile(r"\d")

ELEMENTS = (
    "title",
    "heading",
    "paragraph",
    "list",
    "table",
    "image",
    "chart",
    "signature",
    "pagebreak",
)
MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def _fail(message: str) -> None:
    raise errors.TarsError(message, step="схема документа")


def _text(value: Any, where: str, field_name: str, allow_empty: bool = False) -> str:
    if value is None:
        if allow_empty:
            return ""
        _fail(f"{where}: заполните поле «{field_name}».")
    if not isinstance(value, str):
        _fail(f"{where}: поле «{field_name}» должно быть текстом.")
    text = value.strip()
    if not text and not allow_empty:
        _fail(f"{where}: поле «{field_name}» не может быть пустым.")
    return text


def _number(value: Any, where: str, field_name: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", ".").replace(" ", "").replace("\u00a0", "")
        try:
            return float(cleaned)
        except ValueError:
            _fail(f"{where}: в поле «{field_name}» должно быть число.")
    _fail(f"{where}: в поле «{field_name}» должно быть число.")
    return None


def _check_format(schema: dict[str, Any]) -> str:
    raw = str(schema.get("format") or schema.get("kind") or "pdf").strip().lower().lstrip(".")
    if raw == "doc":
        raw = "docx"
    if raw == "xls":
        raw = "xlsx"
    if raw == "ppt":
        raw = "pptx"
    if raw not in FORMATS:
        _fail(
            f"Неизвестный формат документа «{raw}». Доступно: {', '.join(FORMATS)}."
        )
    return raw


def _check_list_element(item: Any, where: str) -> list[str]:
    """Возвращает строки одного пункта списка. Пункт — текст или вложенный список."""
    if isinstance(item, str):
        text = item.strip()
        if not text:
            _fail(f"{where}: строка списка не может быть пустой.")
        return [text]
    if isinstance(item, dict) and isinstance(item.get("items"), list):
        lines: list[str] = []
        for value in item["items"]:
            lines.extend(_check_list_element(value, where))
        return lines
    _fail(f"{where}: ожидался текст строки списка.")
    return []


def _is_number_cell(text: str) -> bool:
    """True, если значение ячейки — число: «12», «12,5», «1 500 ₽», «12 шт»."""
    cleaned = text.replace(" ", "").replace("\u00a0", "").replace(",", ".")
    return bool(NUMBER_CELL.fullmatch(cleaned))


def _looks_like_header(row: list[str]) -> bool:
    """True, если ряд — названия столбцов, а не позиции документа.

    Заголовки: от двух столбцов, каждый текст не длиннее 40 знаков и без
    значений-чисел. Цифру в названии допускаем только у служебных пометок
    вроде «№ п/п». Иначе ряд остаётся данными: позиции не съедаем.
    """
    if len(row) < 2:
        return False
    for cell in row:
        text = cell.strip()
        if not text or len(text) > HEADER_CELL_LIMIT:
            return False
        if _is_number_cell(text):
            return False
        if DIGIT.search(text) and not HEADER_LABEL.match(text):
            return False
    return True


def _check_table(element: dict[str, Any], where: str) -> dict[str, Any]:
    headers = element.get("headers") or element.get("header")
    rows = element.get("rows") or element.get("data") or []
    if not isinstance(rows, list) or not rows:
        _fail(f"{where}: таблице нужен хотя бы один ряд.")
    clean_rows: list[list[str]] = []
    for index, row in enumerate(rows, start=1):
        if isinstance(row, dict):
            row = [row.get(key, "") for key in (headers or row.keys())]
        if not isinstance(row, list):
            _fail(f"{where}: ряд {index} должен быть списком значений.")
        clean_rows.append([_cell(value, where, index, pos) for pos, value in enumerate(row)])
    if headers is None and clean_rows:
        if _looks_like_header(clean_rows[0]):
            headers = clean_rows.pop(0)
        else:
            # Столбцы модель не назвала: первый ряд — данные, названия придумаем.
            width = len(clean_rows[0])
            headers = [f"Столбец {place}" for place in range(1, width + 1)]
    if not isinstance(headers, list):
        _fail(f"{where}: заголовки таблицы должны быть списком.")
    clean_headers = [
        _cell(value, where, 0, pos) for pos, value in enumerate(headers)
    ]
    table = {"headers": clean_headers, "rows": clean_rows}
    widths = element.get("widths")
    if widths:
        if not isinstance(widths, list):
            _fail(f"{where}: ширина столбцов должна быть списком чисел.")
        table["widths"] = [
            _number(value, where, "widths") or 0 for value in widths
        ]
    if element.get("caption"):
        table["caption"] = _text(element.get("caption"), where, "caption")
    if element.get("align"):
        table["align"] = element["align"]
    return table


def _cell(value: Any, where: str, row: int, column: int) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, (int, float)):
        number = float(value)
        return str(int(number)) if number.is_integer() else f"{number:.2f}"
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        name = value.get("name") or value.get("title") or value.get("Наименование")
        if name is not None:
            return str(name)
        _fail(f"{where}: ряд {row}, столбец {column + 1} — непонятное значение.")
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    _fail(f"{where}: ряд {row}, столбец {column + 1} — непонятное значение.")
    return ""


def _check_image(element: dict[str, Any], where: str) -> dict[str, Any]:
    path_value = element.get("path") or element.get("file") or element.get("src")
    if not path_value:
        _fail(f"{where}: укажите адрес файла картинки в поле «path».")
    path = Path(str(path_value))
    if not path.exists():
        _fail(f"{where}: файл «{path.name}» не найден. Сначала создайте картинку.")
    result: dict[str, Any] = {"path": str(path)}
    width = _number(element.get("width_mm") or element.get("width"), where, "width_mm")
    if width:
        result["width_mm"] = min(int(width), 170)
    caption = element.get("caption")
    if caption:
        result["caption"] = _text(caption, where, "caption")
    if element.get("align"):
        result["align"] = element["align"]
    return result


def _normalize_element(raw: dict[str, Any]) -> dict[str, Any]:
    """Короткая запись элемента: {"paragraph": "текст"} без поля «type».

    Модель часто описывает элементы в короткой форме. Такой элемент
    принимаем как равный полноформенному: имя ключа становится типом,
    строка становится текстом, объект дополняет элемент.
    """
    for key, value in raw.items():
        name = str(key).strip().lower()
        if name not in ELEMENTS:
            continue
        if isinstance(value, dict):
            item = {"type": name}
            item.update(value)
            return item
        if name == "list":
            items = value if isinstance(value, list) else [str(value)]
            return {"type": name, "items": items}
        if name == "signature":
            return {"type": name, "label": str(value)}
        if name == "pagebreak":
            return {"type": name}
        return {"type": name, "text": str(value)}
    return raw


def _check_element(raw: Any, index: int) -> dict[str, Any]:
    where = f"Элемент №{index + 1}"
    if not isinstance(raw, dict):
        _fail(f"{where}: описание элемента должно быть объектом с полем «type».")
    raw = _normalize_element(raw)
    kind = str(raw.get("type") or "").strip().lower()
    if kind not in ELEMENTS:
        _fail(
            f"{where}: неизвестный элемент «{raw.get('type')}». "
            f"Доступно: {', '.join(ELEMENTS)}."
        )
    where = f"Элемент «{kind}» №{index + 1}"
    element: dict[str, Any] = {"type": kind}
    if kind == "pagebreak":
        return element
    if kind in ("title", "heading"):
        element["text"] = _text(raw.get("text") or raw.get("title"), where, "text")
        level = raw.get("level", 1 if kind == "heading" else 0)
        element["level"] = int(level) if isinstance(level, (int, float)) else 1
        if kind == "heading":
            element["level"] = max(1, min(3, element["level"]))
    elif kind == "paragraph":
        element["text"] = _text(raw.get("text") or raw.get("content"), where, "text")
    elif kind == "list":
        items = raw.get("items")
        if not isinstance(items, list) or not items:
            _fail(f"{where}: перечислите строки списка в поле «items».")
        element["items"] = [
            line for value in items for line in _check_list_element(value, where)
        ]
        element["ordered"] = bool(raw.get("ordered"))
    elif kind == "table":
        element.update(_check_table(raw, where))
    elif kind == "image":
        element.update(_check_image(raw, where))
    elif kind == "chart":
        spec = raw.get("chart") or raw.get("spec") or raw
        if not isinstance(spec, dict):
            _fail(f"{where}: описание диаграммы должно быть объектом.")
        element["chart"] = spec
        width = _number(raw.get("width_mm"), where, "width_mm")
        if width:
            element["width_mm"] = min(int(width), 170)
        caption = raw.get("caption")
        if caption:
            element["caption"] = _text(caption, where, "caption")
    elif kind == "signature":
        element["label"] = _text(raw.get("label"), where, "label", allow_empty=True) or "Подпись"
        for key in ("role", "name", "date", "line"):
            value = raw.get(key)
            if value:
                element[key] = _text(value, where, key)
        if raw.get("auto"):
            element["auto"] = True
        # Место печати словами: справа (по умолчанию), слева или под подписью.
        position = str(raw.get("stamp_position") or raw.get("stamp_side")
                       or "right").strip().lower()
        if position in ("left", "слева"):
            element["stamp_position"] = "left"
        elif position in ("under", "below", "под", "под подписью"):
            element["stamp_position"] = "under"
        stamp_mm = _number(raw.get("stamp_mm") or raw.get("stamp_size_mm"),
                           where, "stamp_mm")
        if stamp_mm:
            element["stamp_mm"] = max(20, min(90, int(stamp_mm)))
    if raw.get("align") and kind not in ("image", "chart", "table"):
        element["align"] = raw["align"]
    if raw.get("font_size") and kind in ("title", "heading", "paragraph"):
        element["font_size"] = raw["font_size"]
    if raw.get("font") and kind in ("title", "heading", "paragraph"):
        element["font"] = str(raw["font"])
    if raw.get("bold") is not None and kind in ("paragraph", "list"):
        element["bold"] = bool(raw.get("bold"))
    return element


def validate(data: Any) -> dict[str, Any]:
    """Проверяет схему и возвращает её с умолчаниями. Ошибки на русском."""
    if not isinstance(data, dict):
        _fail("Описание документа должно быть объектом с полем «title» и «elements».")
    schema = dict(data)
    schema["format"] = _check_format(data)
    schema["title"] = _text(data.get("title"), "Документ", "title")
    elements = data.get("elements")
    if not isinstance(elements, list) or not elements:
        # Модель иногда кладёт элементы не в «elements», а в похожие ключи.
        for key in ("content", "sections", "blocks", "body"):
            candidate = data.get(key)
            if isinstance(candidate, list) and candidate:
                elements = candidate
                break
    if not isinstance(elements, list) or not elements:
        _fail("В документе нет ни одного элемента. Опишите текст, таблицы или картинки.")
    schema["elements"] = [_check_element(raw, index) for index, raw in enumerate(elements)]
    meta = data.get("meta")
    if isinstance(meta, dict):
        schema["meta"] = {
            "author": str(meta.get("author") or "")[:120],
            "subject": str(meta.get("subject") or schema["title"])[:200],
        }
    signature = data.get("signature")
    if signature in ("auto", "auto_bottom", True):
        schema["signature"] = "auto"
    return schema


def signature_elements(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Элементы подписи из схемы: поле «Подпись» или «М.П.»."""
    result = []
    for element in schema.get("elements") or []:
        if element.get("type") == "signature":
            result.append(element)
    return result


def has_signature_field(schema: dict[str, Any]) -> bool:
    """True, если в документе есть поле подписи или печати."""
    return bool(signature_elements(schema))


def stamp_names() -> tuple[str, str]:
    """Имена файлов печати и подписи: путь и вид без данных."""
    return "stamp.png", "signature.png"
```

## File: tars/builders/signature.py
```python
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
```

## File: tars/builders/style.py
```python
"""Оформление документа: умолчания и правила из памяти поверх них."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .. import fonts

ALIGNS = ("LEFT", "CENTER", "RIGHT", "BOTH")
ALIGN_TITLES = {
    "left": "LEFT",
    "center": "CENTER",
    "right": "RIGHT",
    "both": "BOTH",
    "по левому краю": "LEFT",
    "влево": "LEFT",
    "слева": "LEFT",
    "по центру": "CENTER",
    "по центру страницы": "CENTER",
    "центр": "CENTER",
    "по правому краю": "RIGHT",
    "вправо": "RIGHT",
    "справа": "RIGHT",
    "по ширине": "BOTH",
    "по ширине страницы": "BOTH",
    "выклюнуть по ширине": "BOTH",
}
SIZE_RE = re.compile(r"(\d{1,2})\s*(?:pt|пт|кегл\w*)", re.IGNORECASE)
RULES_SIZE_RE = re.compile(r"(?:кегл\w*|размер\w*|шрифт\w*)\D{0,12}(\d{1,2})", re.IGNORECASE)
NAME_SIZE_RE = re.compile(
    r"[A-Za-z]{2,}(?:\s+[A-Za-z]{2,}){0,2}\s+(\d{1,2})(?!\s*(?:мм|cm|см|%))", re.IGNORECASE
)
MARGIN_RE = re.compile(
    r"(?:поля|полей|полем|полю|поле|отступ\w*|края|краев|краям)\D{0,16}?(\d{1,3})",
    re.IGNORECASE,
)
# Красная строка: отдельный параметр, слова «поля» и «отступ» в нём не
# участвуют, чтобы правило «красная строка 12.5 мм» не Confused с полями.
FIRST_LINE_RE = re.compile(
    r"красн\w*\s+строка\D{0,20}?(\d{1,2}(?:[.,]\d)?)",
    re.IGNORECASE,
)
SPACING_RE = re.compile(
    r"(?:интервал\w*|межстрочн\w*|межабзац\w*|интервалы)\D{0,14}?(\d(?:[.,]\d)?)",
    re.IGNORECASE,
)
SPACING_WORDS = {
    "одинарн": 1.0,
    "полуторн": 1.5,
    "двойн": 2.0,
}
FONT_NAME_LIST = ("Times New Roman", "Arial", "Calibri", "Georgia", "Verdana", "Tahoma")
# Цвет текста: шестнадцатеричная запись из правила, известные слова для
# правил, которые пишет человек.
COLOR_RE = re.compile(r"цвет\w*\s*(?:текста|шрифта)?\D{0,16}([0-9a-fA-F]{6})")
COLOR_WORDS = {
    "чёрный": "000000",
    "черный": "000000",
    "белый": "FFFFFF",
    "синий": "0000FF",
    "тёмно-синий": "1F3864",
    "темно-синий": "1F3864",
    "красный": "FF0000",
    "зелёный": "008000",
    "зеленый": "008000",
    "серый": "808080",
}
# Заголовки отдельным правилом: «заголовки: шрифт Arial, размер 16, жирные».
HEADING_RE = re.compile(r"заголовк\w*[:\s]+([^.;]+)", re.IGNORECASE)
# Таблицы: сетка и заливка шапки.
TABLE_GRID_RE = re.compile(r"таблиц\w*\s+(?:с\s+)?(?:сетк\w+|границ\w+|рамк\w+)", re.IGNORECASE)
FILL_RE = re.compile(r"(?:заливк\w+|фон\w*)\D{0,24}([0-9a-fA-F]{6})")
# Шапка и подвал страницы: текст берём до следующей пометки правила,
# иначе «в шапке: А, в подвале: Б» целиком уходило бы в шапку.
HEADER_TEXT_RE = re.compile(
    r"шапк\w*\s*(?:страницы)?\s*[:\-]\s*(.+?)(?=,\s*(?:в\s+)?подвал|,\s*шапк"
    r"|,\s*формат|$)",
    re.IGNORECASE,
)
FOOTER_TEXT_RE = re.compile(
    r"подвал\w*\s*(?:страницы)?\s*[:\-]\s*(.+?)(?=,\s*(?:в\s+)?шапк"
    r"|,\s*подвал|,\s*формат|$)",
    re.IGNORECASE,
)

DEFAULT_BODY_SIZE = 11
DEFAULT_ALIGN = "LEFT"
DEFAULT_MARGIN_MM = 20
DEFAULT_LINE_SPACING = 1.15
HEADING_SIZES = {1: 14, 2: 12, 3: 11}
HEADING_ALIGN = "LEFT"
TITLE_SIZE = 16


@dataclass
class DocStyle:
    """Итоговое оформление: семейство, кегль, выравнивание, жирный текст."""

    family: str = "serif"
    font_name: str = ""
    body_size: int = DEFAULT_BODY_SIZE
    body_bold: bool = False
    default_align: str = DEFAULT_ALIGN
    heading_align: str = HEADING_ALIGN
    heading_sizes: dict[int, int] = field(default_factory=lambda: dict(HEADING_SIZES))
    title_size: int = TITLE_SIZE
    margin_mm: int = DEFAULT_MARGIN_MM
    line_spacing: float = DEFAULT_LINE_SPACING
    # Красная строка первого абзаца, мм. 0 — без отступа.
    first_line_mm: float = 0.0
    # Цвет текста из правила: «1F3864» или пусто.
    text_color: str = ""
    # Отдельный шрифт заголовков из правила: «Arial» или пусто.
    heading_font: str = ""
    # Кегли заголовков заданы правилом явно: правило только про основной
    # кегль их не переписывает.
    heading_sizes_explicit: bool = False
    # Таблицы: сетка и заливка шапки из правила.
    table_grid: bool = False
    table_header_fill: str = ""
    # Текст шапки и подвала страницы из правила.
    header_text: str = ""
    footer_text: str = ""
    rules_applied: list[str] = field(default_factory=list)

    def align_for(self, element: dict[str, Any]) -> str:
        """Выравнивание элемента: запрос важнее общего значения."""
        return normalize_align(element.get("align")) or self.default_align

    def size_for(self, element: dict[str, Any]) -> int:
        """Кегль абзаца: запрос важнее общего значения."""
        raw = element.get("font_size") or element.get("size")
        if isinstance(raw, (int, float)) and 6 <= float(raw) <= 72:
            return int(raw)
        if isinstance(raw, str) and raw.strip().isdigit():
            value = int(raw.strip())
            if 6 <= value <= 72:
                return value
        return self.body_size

    def font_family(self, element: dict[str, Any]) -> str:
        """Семейство шрифта элемента: serif или sans."""
        raw = str(element.get("font") or "").strip().lower()
        if "sans" in raw or "arial" in raw or "calibri" in raw or "tahoma" in raw:
            return "sans"
        if "serif" in raw or "times" in raw or "georgia" in raw:
            return "serif"
        return self.family

    def bold_for(self, element: dict[str, Any]) -> bool:
        """Жирный элемент: только заголовок, если правило и запрос не сказали иное."""
        if element.get("type") in ("title", "heading"):
            return True
        raw = element.get("bold")
        if raw is not None:
            return bool(raw)
        return self.body_bold


def normalize_align(value: Any) -> str | None:
    """Приводит выравнивание к LEFT/CENTER/RIGHT/BOTH. Иначе None."""
    if value is None:
        return None
    text = str(value).strip().lower().rstrip(".")
    if not text:
        return None
    if text in ALIGNS:
        return text
    return ALIGN_TITLES.get(text)


def _family_from(text: str) -> str | None:
    low = text.lower()
    if any(key in low for key in ("sans", "arial", "calibri", "tahoma", "verdana")):
        return "sans"
    if any(key in low for key in ("serif", "times", "georgia", "Times")):
        return "serif"
    return None


def _align_from(text: str) -> str | None:
    low = text.lower()
    pairs = (
        ("по ширине", "BOTH"),
        ("выклюн", "BOTH"),
        ("по центру", "CENTER"),
        ("в центре", "CENTER"),
        ("по правому", "RIGHT"),
        ("вправо", "RIGHT"),
        ("по левому", "LEFT"),
        ("влево", "LEFT"),
    )
    for key, value in pairs:
        if key in low:
            return value
    return None


def _bold_from(text: str) -> bool | None:
    low = text.lower()
    if any(key in low for key in ("не жирн", "без жирн", "не использовать жирн",
                                  "тонкий шрифт", "не выделяй жирн")):
        return False
    if "жирн" in low or "полужирн" in low or "bold" in low:
        return True
    return None


def _size_from(text: str) -> int | None:
    match = SIZE_RE.search(text) or RULES_SIZE_RE.search(text) or NAME_SIZE_RE.search(text)
    if not match:
        return None
    value = int(match.group(1))
    return value if 6 <= value <= 72 else None


def _margin_from(text: str) -> int | None:
    """Поля страницы в мм из фраз «поля 20 мм», «поля: 20», «отступы 20 мм»."""
    match = MARGIN_RE.search(text)
    if not match:
        return None
    value = int(match.group(1))
    return value if 5 <= value <= 50 else None


def _spacing_from(text: str) -> float | None:
    """Межстрочный интервал: «интервал 1.5» или слова «одинарный/полуторный/двойной»."""
    match = SPACING_RE.search(text)
    if match:
        value = float(match.group(1).replace(",", "."))
        return value if 1.0 <= value <= 3.0 else None
    low = text.lower()
    for key, value in SPACING_WORDS.items():
        if key in low:
            return value
    return None


def _first_line_from(text: str) -> float | None:
    """Красная строка в мм из фразы «красная строка 12.5 мм»."""
    match = FIRST_LINE_RE.search(text)
    if not match:
        return None
    value = float(match.group(1).replace(",", "."))
    return value if 0 < value <= 40 else None


def _color_from(text: str) -> str | None:
    """Цвет текста: hex из правила или известное слово («тёмно-синий»)."""
    match = COLOR_RE.search(text)
    if match:
        return match.group(1).upper()
    low = text.lower()
    for word, code in COLOR_WORDS.items():
        if word in low:
            return code
    return None


def _heading_from(text: str) -> tuple[str, int | None, bool | None]:
    """Заголовки из правила: шрифт, размер, жирный."""
    match = HEADING_RE.search(text)
    if not match:
        return "", None, None
    body = match.group(1)
    font = _font_name_from(body) or ""
    size = None
    size_match = re.search(r"(\d{1,2})\s*(?:pt|пт|кегл\w*)?", body)
    if size_match:
        value = int(size_match.group(1))
        size = value if 6 <= value <= 72 else None
    bold = _bold_from(body)
    return font, size, bold


def _fill_from(text: str) -> str | None:
    """Цвет заливки шапки таблицы: hex из правила."""
    match = FILL_RE.search(text)
    if match:
        return match.group(1).upper()
    return None


def _font_name_from(text: str) -> str | None:
    """Конкретное имя шрифта из образца или правила: Times New Roman, Arial и другие."""
    low = text.lower()
    for name in FONT_NAME_LIST:
        if name.lower() in low:
            return name
    return None


def apply_rules(rules: list[str | dict[str, Any]] | None) -> DocStyle:
    """Собирает оформление: умолчания плюс правила памяти. Правило сильнее умолчания."""
    style = DocStyle()
    if not rules:
        return style
    for item in rules:
        text = item["text"] if isinstance(item, dict) else str(item)
        low = text.lower()
        margin = _margin_from(text)
        if margin is not None:
            style.margin_mm = margin
            style.rules_applied.append(f"поля {margin} мм")
        spacing = _spacing_from(text)
        if spacing is not None:
            style.line_spacing = spacing
            style.rules_applied.append(f"интервал {spacing}")
        about_align = "выравнив" in low or "край" in low or "ширине" in low or "центр" in low
        if about_align:
            align = _align_from(text)
            if align:
                style.default_align = align
                style.heading_align = align
                style.rules_applied.append(f"выравнивание {align}")
        general = HEADING_RE.sub(" ", text)
        font_name = _font_name_from(general)
        if font_name:
            style.font_name = font_name
            style.rules_applied.append(f"шрифт {font_name}")
        if "шрифт" in general.lower() or "font" in general.lower():
            family = _family_from(general)
            if family:
                style.family = family
                style.rules_applied.append(f"шрифт {family}")
        size = _size_from(text)
        if size is not None:
            style.body_size = size
            style.title_size = max(12, size + 5)
            if not style.heading_sizes_explicit:
                style.heading_sizes = {1: max(11, size + 3),
                                       2: max(11, size + 1), 3: size}
            style.rules_applied.append(f"кегль {size}")
        first_line = _first_line_from(text)
        if first_line is not None:
            style.first_line_mm = first_line
            style.rules_applied.append(f"красная строка {first_line} мм")
        color = _color_from(text)
        if color:
            style.text_color = color
            style.rules_applied.append(f"цвет текста {color}")
        heading_font, heading_size, heading_bold = _heading_from(text)
        if heading_font:
            style.heading_font = heading_font
            style.rules_applied.append(f"шрифт заголовков {heading_font}")
        if heading_size is not None:
            style.heading_sizes = {1: heading_size, 2: max(11, heading_size - 2),
                                   3: max(11, heading_size - 4)}
            style.heading_sizes_explicit = True
            style.rules_applied.append(f"кегль заголовков {heading_size}")
        if TABLE_GRID_RE.search(text):
            style.table_grid = True
            style.rules_applied.append("таблицы с сеткой")
        fill = _fill_from(text)
        if fill:
            style.table_header_fill = fill
            style.rules_applied.append(f"заливка шапки {fill}")
        header = HEADER_TEXT_RE.search(text)
        if header:
            style.header_text = header.group(1).strip().rstrip(".")
            style.rules_applied.append("текст шапки")
        footer = FOOTER_TEXT_RE.search(text)
        if footer:
            style.footer_text = footer.group(1).strip().rstrip(".")
            style.rules_applied.append("текст подвала")
        bold = _bold_from(text)
        if bold is not None:
            style.body_bold = bold
            style.rules_applied.append(f"жирный {'да' if bold else 'нет'}")
    return style


def font_files(style: DocStyle) -> dict[str, str]:
    """Имена зарегистрированных шрифтов reportlab для семейства."""
    family = style.family
    return {
        "regular": fonts.FONT_NAMES[(family, "regular")],
        "bold": fonts.FONT_NAMES[(family, "bold")]
        if (family, "bold") in fonts.FONT_NAMES
        else fonts.FONT_NAMES[(family, "regular")],
        "body": fonts.FONT_NAMES[(family, "regular")],
    }
```

## File: tars/builders/xls_copy.py
```python
"""Точная копия таблицы: старые .xls и новые .xlsx копируются как есть.

Инструмент делает копию файла образца и меняет в ней только данные:
те же листы, те же ячейки, те же объединённые диапазоны, ширины
столбцов и высоты строк, шрифты и жирность. Формат .xls программа
переводит в .xlsx: Excel открывает такой файл так же.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import artifacts, errors, documents
from .docgen import _chat_of, config_dir

XLS_MIME = "application/vnd.ms-excel"
XLSX_MIME = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)
MAX_CELLS = 200000


def _pairs(raw: Any) -> list[tuple[str, str]]:
    """Пары замен из ответа модели: [{from, to}]."""
    pairs: list[tuple[str, str]] = []
    if not isinstance(raw, list):
        return pairs
    for item in raw:
        if not isinstance(item, dict):
            continue
        source = str(item.get("from") or "").strip()
        target = str(item.get("to") or "")
        if source and source != target:
            pairs.append((source, target))
    return pairs


def _safe_title(name: str) -> str:
    """Имя листа для Excel: без лишних символов и не длиннее 31."""
    clean = "".join(sign if sign not in '[]:*?/\\' else "_" for sign in name)
    clean = clean.strip() or "Лист"
    return clean[:31]


def _read_xls(path: Path) -> tuple[list[dict[str, Any]], Any]:
    """Читает старый .xls: листы, ячейки, объединённые диапазоны, размеры."""
    import xlrd

    book = xlrd.open_workbook(str(path), formatting_info=True)
    sheets: list[dict[str, Any]] = []
    for index in range(book.nsheets):
        sheet = book.sheet_by_index(index)
        cells: list[tuple[int, int, Any]] = []
        for row in range(min(sheet.nrows, MAX_CELLS)):
            for col in range(sheet.ncols):
                if row * sheet.ncols + col > MAX_CELLS:
                    break
                cell = sheet.cell(row, col)
                if cell.ctype == 0:
                    continue
                value: Any = cell.value
                if cell.ctype == 3:
                    value = xlrd.xldate.xldate_as_datetime(
                        value, book.datemode)
                if isinstance(value, str) and not value.strip():
                    # Пустые строки Excel не хранит: копия не растёт.
                    continue
                cells.append((row, col, value))
        merges = [(m[0], m[2], m[1], m[3]) for m in sheet.merged_cells]
        widths = {col: round(info.width, 1)
                  for col, info in sheet.colinfo_map.items()
                  if getattr(info, "width", 0)}
        heights = {row: round(info.height, 1)
                   for row, info in sheet.rowinfo_map.items()
                   if getattr(info, "height", 0)}
        fonts = _fonts(sheet, cells)
        sheets.append({
            "name": sheet.name,
            "cells": cells,
            "merges": merges,
            "widths": widths,
            "heights": heights,
            "fonts": fonts,
        })
    return sheets, book.datemode


def _fonts(sheet: Any, cells: list[tuple[int, int, Any]]) -> dict[tuple[int, int], dict[str, Any]]:
    """Шрифт ячейки: жирность и размер. Нет разметки — пусто."""
    import xlrd

    fonts: dict[tuple[int, int], dict[str, Any]] = {}
    try:
        for row, col, _value in cells:
            xf_index = sheet.cell_xf_index(row, col)
            xf = book_xf(sheet.book, xf_index)
            font = book_font(sheet.book, xf.font_index)
            info: dict[str, Any] = {}
            if font.bold:
                info["bold"] = True
            if font.height:
                info["size"] = round(font.height, 1)
            if info:
                fonts[(row, col)] = info
    except Exception:  # noqa: BLE001 - разметка не обязательна
        return {}
    return fonts


def book_xf(book: Any, index: int) -> Any:
    return book.xf_list[index]


def book_font(book: Any, index: int) -> Any:
    return book.font_list[index]


def _read_xlsx(path: Path) -> list[dict[str, Any]]:
    """Читает новый .xlsx: листы, ячейки, объединённые диапазоны, размеры."""
    import openpyxl

    book = openpyxl.load_workbook(str(path))
    sheets: list[dict[str, Any]] = []
    for sheet in book.worksheets:
        cells: list[tuple[int, int, Any]] = []
        for row in range(1, sheet.max_row + 1):
            for col in range(1, sheet.max_column + 1):
                cell = sheet.cell(row=row, column=col)
                if cell.value is None:
                    continue
                cells.append((row - 1, col - 1, cell.value))
        merges = [(m.min_row - 1, m.min_col - 1, m.max_row, m.max_col)
                  for m in sheet.merged_cells.ranges]
        widths = {}
        for letter, dim in sheet.column_dimensions.items():
            if dim.width:
                try:
                    widths[openpyxl.utils.column_index_from_string(letter) - 1] \
                        = round(float(dim.width), 1)
                except ValueError:
                    continue
        heights = {row - 1: round(float(dim.height), 1)
                   for row, dim in sheet.row_dimensions.items()
                   if dim.height}
        fonts = {}
        for row, col, _value in cells:
            cell = sheet.cell(row=row + 1, column=col + 1)
            info = {}
            if cell.font and cell.font.bold:
                info["bold"] = True
            if cell.font and cell.font.size:
                info["size"] = round(float(cell.font.size), 1)
            if info:
                fonts[(row, col)] = info
        sheets.append({"name": sheet.title, "cells": cells, "merges": merges,
                       "widths": widths, "heights": heights, "fonts": fonts})
    return sheets


def _replace(cells: list[tuple[int, int, Any]], pairs: list[tuple[str, str]]) -> int:
    """Меняет данные в ячейках. Считает число изменений."""
    changed = 0
    for index, (row, col, value) in enumerate(cells):
        if not isinstance(value, str):
            continue
        text = value
        for source, target in pairs:
            if source and source in text:
                text = text.replace(source, target)
        if text != value:
            cells[index] = (row, col, text)
            changed += 1
    return changed


def _write_xlsx(target: Path, sheets: list[dict[str, Any]]) -> None:
    """Пишет копию в .xlsx с той же раскладкой."""
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = openpyxl.Workbook()
    book.remove(book.active)
    for sheet in sheets:
        page = book.create_sheet(_safe_title(sheet["name"]))
        for row, col, value in sheet["cells"]:
            page.cell(row=row + 1, column=col + 1, value=value)
        for row, col in sheet["fonts"]:
            info = sheet["fonts"][(row, col)]
            page.cell(row=row + 1, column=col + 1).font = Font(
                bold=info.get("bold", False), size=info.get("size", 11))
        for first_row, first_col, last_row, last_col in sheet["merges"]:
            if last_row > first_row and last_col > first_col:
                page.merge_cells(start_row=first_row + 1,
                                 start_column=first_col + 1,
                                 end_row=last_row, end_column=last_col)
        for col, width in sheet["widths"].items():
            page.column_dimensions[get_column_letter(col + 1)].width = width
        for row, height in sheet["heights"].items():
            page.row_dimensions[row + 1].height = height
    book.save(str(target))


def tool_xls_copy_edit(args: dict[str, Any]) -> str:
    """Инструмент агента: копия таблицы образца с заменой данных."""
    raw_path = str(args.get("file") or args.get("path") or "").strip().strip('"')
    if not raw_path:
        raise errors.TarsError(
            "Укажите путь к файлу образца из пометки о вложении.",
            step="таблица",
        )
    path = Path(raw_path)
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{path.name}» не найден на диске. Прочитайте его "
            "doc_read_file и повторите.", step="таблица",
        )
    pairs = _pairs(args.get("replacements"))
    if not pairs:
        raise errors.TarsError(
            "Список замен пуст. Прочитайте файл doc_read_file и передайте "
            "пары: [{from: «что заменить», to: «на что»}].", step="таблица",
        )
    suffix = path.suffix.lower()
    if suffix not in (".xls", ".xlsx"):
        raise errors.TarsError(
            "Копия таблицы работает с файлами Excel (XLS, XLSX). "
            "Для документов Word есть инструмент doc_copy_edit.",
            step="таблица",
        )
    chat_id = _chat_of(args)
    if suffix == ".xls":
        sheets, _datemode = _read_xls(path)
    else:
        sheets = _read_xlsx(path)
    changed = 0
    for sheet in sheets:
        changed += _replace(sheet["cells"], pairs)
    if changed == 0:
        raise errors.TarsError(
            "Ни одно значение не совпало с образцом. Перечитайте файл "
            "doc_read_file и берите строки для замены дословно.",
            step="таблица",
        )
    target = documents.unique_path(config_dir(), path.stem + ".xlsx")
    _write_xlsx(target, sheets)
    item = artifacts.save(
        kind="xlsx",
        file_name=target.name,
        file_path=target,
        mime=XLSX_MIME,
        chat_id=chat_id,
        title=path.stem[:120],
    )
    message = (
        f"Готово: копия таблицы «{path.name}» с заменой {changed} значений. "
        "Листы, ячейки, объединённые диапазоны и размеры те же, что в "
        "образце: изменены только данные. Формат .xlsx — Excel открывает "
        "так же. Нажмите «Скачать», чтобы сохранить файл."
    )
    return message + f" Ссылка: {item['download']} файл на диске: {target}"


TOOLS = (
    {
        "name": "xls_copy_edit",
        "description": (
            "Делает точную копию таблицы Excel (.xls или .xlsx) и меняет в "
            "ней только данные. Копия остаётся точь-в-точь как образец: те "
            "же листы, ячейки, объединённые диапазоны, ширины столбцов и "
            "шрифты — отличаются только подставленные значения. Старый "
            ".xls программа переводит в .xlsx. Отвечай этим инструментом "
            "ПЕРВЫМ на просьбы «сделай точную копию», «точь-в-точь как "
            "оригинал», «такая же таблица, но с другими данными», «копия "
            "этого расчета для других позиций». Сначала прочитай файл "
            "doc_read_file, потом вызови этот инструмент со списком "
            "замен: [{from, to}]. Строки from бери ДОСЛОВНО как в файле. "
            "Не используй doc_build_from_text: он собирает новый файл с "
            "нуля и теряет структуру образца."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string",
                         "description": "Путь к файлу образца из пометки о вложении"},
                "replacements": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Пары «что заменить» → «на что»",
                },
                "chat_id": {"type": "integer", "description": "Номер чата"},
            },
            "required": ["file", "replacements"],
        },
        "handler": tool_xls_copy_edit,
        "dangerous": False,
        "read_only": False,
    },
)
```

## File: tars/builders/xlsx_builder.py
```python
"""XLSX и CSV: таблицы, текст и картинки. CSV пишется в UTF-8 с BOM."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from .. import fonts
from .style import DocStyle

HEAD_FILL = "FFEDF0F7"


def _writer(path: Path, rows: list[list[str]]) -> Path:
    """Пишет CSV в UTF-8 с BOM: Excel открывает русский текст без кракозябр."""
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle, delimiter=";").writerows(rows)
    return path


def _rows_from_schema(schema_doc: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = [[schema_doc["title"]]]
    for element in schema_doc["elements"]:
        kind = element["type"]
        if kind == "title":
            continue
        if kind in ("heading", "paragraph"):
            rows.append([element["text"]])
        elif kind == "list":
            for number, item in enumerate(element["items"], start=1):
                mark = f"{number}." if element.get("ordered") else "•"
                rows.append([f"{mark} {item}"])
        elif kind == "table":
            rows.append(list(element.get("headers") or []))
            rows.extend(element.get("rows") or [])
    return rows


def build_csv(schema_doc: dict[str, Any], path: Path, style: DocStyle) -> Path:
    """Собирает CSV по схеме документа."""
    del style
    rows = _rows_from_schema(schema_doc)
    return _writer(path, rows)


def _columns(element: dict[str, Any], rows: list[list[str]]) -> int:
    return max([len(element.get("headers") or [])] + [len(row) for row in rows] + [1])


def build(schema_doc: dict[str, Any], path: Path, style: DocStyle) -> Path:
    """Собирает XLSX по схеме документа."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    regular, bold = _font_names(style)
    book = Workbook()
    sheet = book.active
    sheet.title = "Документ"
    _page_margins(sheet, style)
    row_index = 1
    title = sheet.cell(row_index, 1, schema_doc["title"])
    title.font = Font(name=bold, size=style.title_size, bold=True)
    row_index += 2
    for index, element in enumerate(schema_doc["elements"]):
        kind = element["type"]
        if kind == "pagebreak":
            row_index += 1
            continue
        if kind == "title":
            continue
        if kind in ("heading", "paragraph"):
            cell = sheet.cell(row_index, 1, element["text"])
            cell.font = Font(
                name=bold if kind != "paragraph" else regular,
                size=style.title_size if kind == "title" else _heading_size(style, element),
                bold=kind != "paragraph" or style.bold_for(element),
            )
            cell.alignment = _alignment(element.get("align") or style.default_align)
            row_index += 1
            continue
        if kind == "list":
            for number, item in enumerate(element["items"], start=1):
                mark = f"{number}." if element.get("ordered") else "•"
                cell = sheet.cell(row_index, 1, f"{mark} {item}")
                cell.font = Font(name=regular, size=style.body_size)
                row_index += 1
            row_index += 1
            continue
        if kind == "table":
            rows = element.get("rows") or []
            headers = list(element.get("headers") or [])
            for column, text in enumerate(headers, start=1):
                cell = sheet.cell(row_index, column, text)
                cell.font = Font(name=regular, size=style.body_size, bold=True)
                cell.fill = _fill()
            row_index += 1
            for row in rows:
                for column in range(_columns(element, rows)):
                    value = row[column] if column < len(row) else ""
                    cell = sheet.cell(row_index, column + 1, value)
                    cell.font = Font(name=regular, size=style.body_size)
                    _width(sheet, column + 1, value)
                row_index += 1
            row_index += 1
            continue
        if kind in ("image", "chart"):
            source = element.get("path")
            if kind == "chart":
                from . import charts

                rendered = charts.render(element["chart"], f"{path.with_suffix('')}_рис{index + 1}.png")
                source = rendered["png"]
            if source and Path(source).exists():
                from openpyxl.drawing.image import Image as SheetImage

                picture = SheetImage(str(source))
                picture.width = int((element.get("width_mm") or 150) * 3.8)
                picture.height = int(picture.width * 0.5)
                sheet.add_image(picture, f"A{row_index}")
                row_index += int(picture.height / 18) + 2
            if element.get("caption"):
                sheet.cell(row_index, 1, element["caption"])
                row_index += 1
            continue
        if kind == "signature":
            sheet.cell(row_index, 1, element.get("label") or "Подпись")
            sheet.cell(row_index, 4, element.get("line") or "____________________")
            row_index += 2
    for column in range(1, 7):
        _width(sheet, column, "")
    book.save(str(path))
    return path


def _fill():
    from openpyxl.styles import PatternFill

    return PatternFill("solid", fgColor=HEAD_FILL)


def _alignment(align: str):
    from openpyxl.styles import Alignment

    mapping = {
        "LEFT": "left",
        "CENTER": "center",
        "RIGHT": "right",
        "BOTH": "justify",
    }
    return Alignment(horizontal=mapping.get(align, "left"), wrap_text=True, vertical="top")


def _width(sheet: Any, column: int, value: str) -> None:
    from openpyxl.utils import get_column_letter

    letter = get_column_letter(column)
    current = sheet.column_dimensions[letter].width or 10
    needed = max(10, min(60, len(str(value)) + 2))
    if needed > current:
        sheet.column_dimensions[letter].width = needed


def _heading_size(style: DocStyle, element: dict[str, Any]) -> int:
    level = max(1, min(3, int(element.get("level", 1))))
    return style.heading_sizes.get(level, style.body_size)


def _font_names(style: DocStyle) -> tuple[str, str]:
    if style.font_name:
        return style.font_name, style.font_name
    family = fonts.FONTS[style.family if style.family in fonts.FONTS else "serif"]
    regular = family["regular"].replace(".ttf", "")
    bold = fonts.FONTS["serif"]["bold"].replace(".ttf", "")
    return regular, bold


def _page_margins(sheet: Any, style: DocStyle) -> None:
    """Поля печати из правила памяти. Интервал в таблицах не действует."""
    from openpyxl.worksheet.page import PageMargins

    inch = style.margin_mm / 25.4
    sheet.page_margins = PageMargins(
        left=inch, right=inch, top=inch, bottom=inch, header=0.3, footer=0.3
    )


def extension() -> str:
    return "xlsx"
```

## File: tars/builders/zip_builder.py
```python
"""Архивы zip: распаковка с защитой и упаковка набора файлов."""

from __future__ import annotations

import re
import zipfile
import zlib
from pathlib import Path
from typing import Any

from .. import db, errors

MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILE_BYTES = 300 * 1024 * 1024
MAX_RATIO = 120.0
SAFE_NAME = "архив.zip"
# Диск это «C:» в начале пути. Двоеточие внутри имени файла, например
# «Печатная форма: Запрос цен (ред. 1).doc», на безопасность не влияет.
_DRIVE = re.compile(r"^[A-Za-z]:")


def _unsafe(name: str) -> bool:
    """True, если путь ведёт вне папки назначения."""
    clean = name.replace("\\", "/").strip()
    if not clean:
        return True
    if clean.startswith("/") or _DRIVE.match(clean.split("/")[0]):
        return True
    return any(part == ".." for part in clean.split("/"))


def _repair_name(name: str) -> str:
    """Возвращает русские имена из архивов, собранных без флага UTF-8."""
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return name
    return decoded if any("\u0400" <= ch <= "\u04ff" for ch in decoded) else name


def _safe_target(directory: Path, name: str) -> Path:
    """Путь внутри папки: имя каждого файла проходит проверку знаков."""
    from .. import documents

    directory.mkdir(parents=True, exist_ok=True)
    clean = name.replace("\\", "/").strip().lstrip("/")
    parts = [part for part in clean.split("/") if part not in ("", ".", "..")]
    if not parts:
        parts = ["файл"]
    safe = [documents.clean_name(part) for part in parts]
    target = directory.joinpath(*safe).resolve()
    root = directory.resolve()
    if root not in target.parents and target != root:
        raise errors.TarsError(
            f"В архиве есть путь вне папки: {name}. Распаковка остановлена.",
            step="архив",
        )
    return target


def extract(data: bytes, directory: Path, source_name: str = "архив.zip",
            password: str = "") -> dict[str, Any]:
    """Распаковывает архив. Пути ../ и бомбы отклоняются, битые файлы пропускаются.

    password — пароль из письма: zipfile получает его в pwd, и защищённые
    записи читаются. Без пароля поведение прежнее: защищённые файлы
    пропускаются, а отказ называет причину.
    """
    if not data:
        raise errors.TarsError("Архив пустой. Загрузите файл .zip.", step="архив")
    if data[:2] != b"PK":
        raise errors.TarsError(
            f"Файл {source_name} не похож на архив zip. Загрузите файл .zip.",
            step="архив",
        )
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    key = bytes(str(password or ""), "utf-8")
    try:
        archive = zipfile.ZipFile(_as_bytes(data))
    except zipfile.BadZipFile as exc:
        raise errors.TarsError(
            f"Архив {source_name} повреждён. Попробуйте другой файл.", step="архив"
        ) from exc
    unpacked: list[str] = []
    skipped: list[str] = []
    encrypted = 0
    total = 0
    with archive:
        members = archive.infolist()
        names = {item.filename: _repair_name(item.filename) for item in members}
        for item in members:
            shown = names[item.filename]
            if _unsafe(shown) or _unsafe(item.filename):
                skipped.append(shown)
                continue
            if item.is_dir():
                continue
            if item.flag_bits & 0x1 and not key:
                # Архив с паролем: РосТендер присылает пароль отдельным
                # письмом. Без пароля файл не прочитать, объясняем это.
                skipped.append(shown)
                encrypted += 1
                continue
            if item.file_size > MAX_FILE_BYTES:
                raise errors.TarsError(
                    f"В архиве есть файл больше {MAX_FILE_BYTES // (1024 * 1024)} МБ: "
                    f"{item.filename}.",
                    step="архив",
                )
            if item.compress_size and item.file_size / item.compress_size > MAX_RATIO:
                raise errors.TarsError(
                    f"Архив подозрительно сильно сжат: {item.filename}. "
                    "Распаковка остановлена, файл не сохранён.",
                    step="архив",
                )
            if total + item.file_size > MAX_TOTAL_BYTES:
                raise errors.TarsError(
                    "В архиве больше 2 ГБ распакованных файлов. "
                    "Разделите архив на части.",
                    step="архив",
                )
            target = _safe_target(directory, shown)
            try:
                with archive.open(item, pwd=key) as source, \
                        open(target, "wb") as handle:
                    written = 0
                    while True:
                        block = source.read(1024 * 256)
                        if not block:
                            break
                        written += len(block)
                        handle.write(block)
            except (zipfile.BadZipFile, EOFError, OSError, zipfile.LargeZipFile,
                    RuntimeError, NotImplementedError, zlib.error) as exc:
                if target.exists():
                    target.unlink()
                skipped.append(shown)
                # Пароль не подошёл: zipfile отвечает RuntimeError.
                if key and isinstance(exc, RuntimeError):
                    encrypted += 1
                errors.log_error(exc, f"архив {item.filename}")
                continue
            total += written
            unpacked.append(str(target))
    _explain_failure(unpacked, skipped, encrypted, source_name)
    return {"files": unpacked, "skipped": skipped, "count": len(unpacked),
            "encrypted": encrypted}


def _explain_failure(unpacked: list[str], skipped: list[str],
                     encrypted: int, source_name: str) -> None:
    """Пустая распаковка получает причину по-русски, а не «0 файлов».
    Причина уходит ещё и машиночитаемым полем reason: по нему вызывающий
    код решает, устранить причину самому или объяснить её человеку."""
    if unpacked or not (skipped or encrypted):
        return
    if encrypted:
        raise errors.TarsError(
            f"Архив {source_name} защищён паролем. Пароль РосТендер присылает "
            "отдельным письмом или SMS. Распакуйте архив на компьютере "
            "(WinRAR или 7-Zip) и пришлите файлы по одному — программа "
            "прочитает PDF, DOCX, XLSX, DOC, RTF, TXT, CSV и картинки.",
            step="архив", reason="password",
        )
    raise errors.TarsError(
        f"Архив {source_name} не читается: все {len(skipped)} файлов внутри "
        "повреждены. Скачайте архив заново, а если снова так — распакуйте "
        "его на компьютере и пришлите файлы по одному.",
        step="архив", reason="corrupt",
    )


def _as_bytes(data: bytes):
    import io

    return io.BytesIO(data)


def pack(paths: list[Path], out_path: Path, names: dict[str, str] | None = None) -> Path:
    """Пакует файлы в один архив zip."""
    if not paths:
        raise errors.TarsError("Нечего упаковывать: список файлов пуст.", step="архив")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            source = Path(path)
            if not source.exists():
                raise errors.TarsError(
                    f"Файл «{source.name}» не найден. Упаковка отменена.", step="архив"
                )
            archive.write(source, arcname=(names or {}).get(str(source), source.name))
    return out_path


def tool_extract(args: dict[str, Any]) -> str:
    """Инструмент агента: распаковывает архив с защитой от бомб."""
    from .. import artifacts

    path = args.get("path") or args.get("file")
    if not path:
        item_id = args.get("artifact_id")
        if not isinstance(item_id, int):
            raise errors.TarsError(
                "Укажите архив: путь к файлу или номер готового файла.", step="архив"
            )
        data, name, _ = artifacts.read(item_id)
    else:
        source = Path(str(path))
        if not source.exists():
            raise errors.TarsError(
                f"Файл «{source.name}» не найден. Проверьте путь.", step="архив"
            )
        data = source.read_bytes()
        name = source.name
    target = artifacts.ensure_dirs() / "archives" / Path(name).stem
    result = extract(data, target, name)
    message = f"Распаковано файлов: {result['count']}."
    if result["skipped"]:
        message += f" Повреждённые файлы пропущены: {len(result['skipped'])}."
    return message


def tool_pack(args: dict[str, Any]) -> str:
    """Инструмент агента: пакует файлы в один архив."""
    from .. import artifacts, documents

    items = args.get("files") or args.get("items") or []
    if isinstance(items, (int, str)):
        items = [items]
    if not items:
        raise errors.TarsError("Назовите файлы для упаковки.", step="архив")
    paths: list[Path] = []
    for item in items:
        if isinstance(item, int):
            row = db.fetch_one("SELECT file_path FROM artifacts WHERE id = ?", (item,))
            if row is None:
                raise errors.TarsError(
                    f"Файл с номером {item} не найден.", step="архив"
                )
            paths.append(Path(row["file_path"]))
        else:
            paths.append(Path(str(item)))
    title = str(args.get("name") or "пакет документов").strip() or "пакет документов"
    target = documents.unique_path(
        artifacts.ensure_dirs(), f"{documents.clean_name(title)}.zip"
    )
    pack(paths, target)
    chat_id = args.get("chat_id")
    if not isinstance(chat_id, int):
        chat_id = None
    item = artifacts.save(
        kind="zip",
        file_name=target.name,
        file_path=target,
        mime="application/zip",
        chat_id=chat_id,
        title=title,
    )
    return f"Архив готов. Ссылка: {item['download']}"


TOOLS = (
    {
        "name": "zip_extract",
        "description": (
            "Распаковывает архив zip: файлы остаются в данных программы. "
            "Число файлов не ограничено, пути вне папки и архивы-бомбы отклоняются."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к архиву zip"},
                "artifact_id": {"type": "integer", "description": "Номер готового файла"},
            },
        },
        "handler": tool_extract,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "zip_pack",
        "description": "Пакует выбранные файлы в один архив zip для отправки.",
        "parameters": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "description": "Пути или номера файлов"},
                "name": {"type": "string", "description": "Название архива"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["files"],
        },
        "handler": tool_pack,
        "dangerous": False,
        "read_only": False,
    },
)


def extension() -> str:
    return "zip"
```

## File: tars/server/static/css/base.css
```css
/* Основа дизайн-системы: токены, кнопки, поля, сетка. Тёмная тема. */

@font-face {
  font-family: Inter;
  src: url("/fonts/Inter-Variable.woff2") format("woff2");
  font-weight: 100 900;
  font-style: normal;
  font-display: swap;
}

:root {
  color-scheme: dark;
  --bg: #0F172A;
  --surface: #222735;
  --muted: #272F42;
  --border: #334155;
  --text: #F8FAFC;
  --text-dim: #94A3B8;
  --accent: #3ECF8E;
  --accent-ink: #06210F;
  --warn: #F59E0B;
  --error: #EF4444;
  --radius: 12px;
  --radius-sm: 8px;
  --gap: 12px;
  --shadow: 0 10px 30px rgba(2, 6, 23, 0.45);
  --ring: 0 0 0 2px var(--bg), 0 0 0 4px var(--accent);
}

* { box-sizing: border-box; }

html, body {
  margin: 0;
  height: 100%;
  background: var(--bg);
  color: var(--text);
  font-family: Inter, "Segoe UI", system-ui, -apple-system, sans-serif;
  font-size: 15px;
  line-height: 1.5;
}

body { overflow: hidden; }

h1, h2, h3 { margin: 0; font-weight: 600; line-height: 1.3; }
h1 { font-size: 22px; }
h2 { font-size: 18px; }
h3 { font-size: 15px; }
p { margin: 0 0 10px; color: var(--text); }
a { color: var(--accent); }

.app { display: flex; flex-direction: column; height: 100%; }

/* Верхняя панель */
.topbar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.brand { letter-spacing: 0.04em; }
.status { color: var(--text-dim); font-size: 13px; }
.dot {
  width: 10px; height: 10px; border-radius: 50%;
  background: var(--accent); flex: none;
}
.dot.bad { background: var(--error); }
.dot.wait { background: var(--warn); }

.nav { margin-left: auto; display: flex; gap: 4px; flex-wrap: wrap; }
.nav a {
  color: var(--text-dim);
  text-decoration: none;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  min-height: 40px;
  display: inline-flex;
  align-items: center;
  cursor: pointer;
}
.nav a:hover { background: var(--muted); color: var(--text); }
.nav a.active { color: var(--text); background: var(--muted); }

.screen { flex: 1; overflow-y: auto; overflow-x: hidden; }

/* Кнопки */
button, .btn {
  font: inherit;
  color: var(--text);
  background: var(--muted);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 9px 14px;
  min-height: 44px;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease, transform 160ms ease;
}
button:hover, .btn:hover { background: #2F394E; }
button:active, .btn:active { transform: translateY(1px); }
button:focus-visible, .btn:focus-visible, a:focus-visible,
input:focus-visible, select:focus-visible, textarea:focus-visible {
  outline: none;
  box-shadow: var(--ring);
}
button.primary {
  background: var(--accent);
  color: var(--accent-ink);
  border-color: var(--accent);
  font-weight: 600;
}
button.primary:hover { filter: brightness(1.08); background: var(--accent); }
button.warn { background: var(--warn); border-color: var(--warn); color: #241500; font-weight: 600; }
button.danger { background: var(--error); border-color: var(--error); color: #2A0808; font-weight: 600; }
button.ghost { background: transparent; }
button:disabled, button[aria-disabled="true"] {
  opacity: 0.5; cursor: not-allowed;
}
button .icon { margin-right: 6px; }

/* Поля */
input, select, textarea {
  font: inherit;
  color: var(--text);
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 9px 10px;
  width: 100%;
  min-height: 44px;
}
textarea { min-height: 90px; resize: vertical; }
/* Флажки и переключатели не должны растягиваться по правилам полей выше. */
input[type="checkbox"], input[type="radio"] {
  width: 18px;
  height: 18px;
  min-height: 0;
  padding: 0;
  flex: none;
}
label { display: block; font-size: 13px; color: var(--text-dim); margin-bottom: 4px; }
.field { margin-bottom: 12px; }
fieldset { border: 1px solid var(--border); border-radius: var(--radius); margin: 0 0 14px; }
legend { color: var(--text-dim); font-size: 13px; padding: 0 6px; }

/* Карточки и сетки */
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 14px;
}
.card + .card { margin-top: 12px; }
.grid { display: grid; gap: var(--gap); }
.grid.two { grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); }
.grid.three { grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
.row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.muted { color: var(--text-dim); font-size: 13px; }
.mono { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 13px; }
.badge {
  display: inline-block; padding: 2px 8px; border-radius: 999px;
  font-size: 12px; border: 1px solid var(--border); color: var(--text-dim);
}
.badge.ok { color: var(--accent); border-color: var(--accent); }
.badge.warn { color: var(--warn); border-color: var(--warn); }
.badge.bad { color: var(--error); border-color: var(--error); }
.icon { width: 20px; height: 20px; vertical-align: -4px; flex: none; }
.icon.sm { width: 16px; height: 16px; vertical-align: -3px; }

/* Уведомления */
.toasts {
  position: fixed; right: 14px; bottom: 14px; z-index: 60;
  display: flex; flex-direction: column; gap: 8px; max-width: min(460px, 92vw);
}
.toast {
  background: var(--surface); border: 1px solid var(--border);
  border-left: 4px solid var(--accent);
  border-radius: var(--radius-sm); padding: 12px; box-shadow: var(--shadow);
}
.toast.error { border-left-color: var(--error); }
.toast.warn { border-left-color: var(--warn); }
.toast { position: relative; padding-right: 40px; }
.toast .close {
  position: absolute; top: 8px; right: 8px;
  display: inline-flex; align-items: center; justify-content: center;
  width: 28px; min-width: 28px; height: 28px; min-height: 28px;
  padding: 0; border: 0; background: transparent; color: var(--text-dim);
}
.toast .close:hover { background: var(--muted); color: var(--text); }
.toast .actions { margin-top: 8px; display: flex; gap: 8px; flex-wrap: wrap; }
.toast button { min-height: 38px; padding: 6px 12px; }

/* Модальное окно */
.modal {
  position: fixed; inset: 0; z-index: 70;
  background: rgba(2, 6, 23, 0.72);
  display: flex; align-items: center; justify-content: center; padding: 16px;
}
.modal[hidden] { display: none; }
.modal-box {
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 18px; box-shadow: var(--shadow);
  max-width: 640px; width: 100%; max-height: 88vh; overflow-y: auto;
}

/* Свёртка */
details {
  background: var(--muted); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 8px 10px; margin: 8px 0;
}
summary { cursor: pointer; color: var(--text); min-height: 32px; }
summary:hover { color: var(--accent); }

@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; animation: none !important; }
}

/* Адаптив: 375, 768, 1024, 1440 */
@media (max-width: 768px) {
  .topbar { padding: 8px 10px; }
  .nav { margin-left: 0; width: 100%; order: 3; }
  .nav a { flex: 1; justify-content: center; padding: 8px 6px; }
  body { font-size: 14px; }
}
@media (min-width: 1440px) {
  /* Экраны шире окна 1440 растут вместе с ним, а не сжимаются
     в узкую полосу по центру. */
  .screen { max-width: 1680px; margin: 0 auto; width: 100%; }
  /* Чат занимает всю ширину окна: панель управления одна строка,
     а сообщения колонкой по центру. */
  .screen.screen-chat { max-width: none; }
}
```

## File: tars/server/static/css/chat.css
```css
/* Экран чата: сообщения, ввод, живой свод шагов, карточки. */

/* Прозрачные оттенки от существующего --accent: новых цветов не вводим. */
:root {
  --accent-soft: rgba(62, 207, 142, 0.10);
  --accent-line: rgba(62, 207, 142, 0.32);
}

/* Экран чата занимает весь рост окна: сообщения скроллятся, ввод прижат к низу. */
.screen.screen-chat { overflow: hidden; }

/* Ссылки в ответах модели: видны и нажимаются. */
.msg .content a.link {
  color: var(--accent);
  text-decoration: underline;
  word-break: break-word;
}
.msg .content a.link:hover { text-decoration: none; opacity: 0.85; }

/* Ссылки в своде шагов, карточках вопросов и результатах поиска. */
.live .line a.link,
.confirm .question a.link,
.confirm .reason a.link,
.search-snippet a.link,
.msg.compact a.link {
  color: var(--accent);
  text-decoration: underline;
  word-break: break-word;
}
.live .line a.link:hover,
.confirm .question a.link:hover,
.confirm .reason a.link:hover,
.search-snippet a.link:hover {
  text-decoration: none;
  opacity: 0.85;
}

/* Сводка после сжатия сессии: видна, чем заменены старые сообщения. */
.msg.compact { border-left-color: var(--warn); }

.chat { display: flex; flex-direction: column; height: 100%; min-height: 0; }

/* Панель управления над списком сообщений: одна строка, все кнопки
   всегда на месте. Списки при нехватке места ужимаются и режут текст
   с многоточием, а кнопки не сжимаются и не прячутся. На узких экранах
   (медиа-запрос ниже) панель переносится на две строки. */
.chat-toolbar {
  display: flex; gap: 8px; align-items: center; flex-wrap: nowrap;
  padding: 8px 14px; border-bottom: 1px solid var(--border);
  background: var(--surface);
  min-height: 48px;
}
.chat-toolbar::-webkit-scrollbar { display: none; }
.chat-toolbar .spacer { margin-left: auto; }
.chat-toolbar label {
  margin: 0; font-size: 12px; white-space: nowrap;
  color: var(--text-dim);
}
.chat-toolbar select {
  width: auto; min-width: 0; padding: 6px 8px; min-height: 34px;
  font-size: 13px; flex: 0 1 auto;
}
#mode { max-width: 104px; }
#depth { max-width: 108px; }
.agent-pick { max-width: 220px; }
#model { max-width: 180px; }
#chat-select { max-width: 168px; }
#new-chat { flex: none; padding: 6px 10px; min-height: 34px; font-size: 13px; }
/* Удаление чата: рядом с «Новый чат», но предупреждающего цвета. */
#chat-manage {
  flex: none; padding: 6px 10px; min-height: 34px; font-size: 13px;
  display: inline-flex; align-items: center; gap: 6px; white-space: nowrap;
  color: var(--error); border-color: var(--error); background: transparent;
}
#chat-manage:hover { background: rgba(239, 68, 68, 0.12); }
#chat-manage .icon { margin-right: 0; }

/* Выбор субагента: кнопка как список плюс свой список в конце страницы.
   Список открывается вниз или вверх и всегда остаётся внутри экрана.
   Контейнер может ужиматься (min-width: 0), но не в ноль: кнопка внутри
   ограничена max-width и режет текст с многоточием. */
.agent-pick { flex: 0 1 auto; min-width: 0; }
.agent-pick-btn {
  display: inline-flex; align-items: center; gap: 6px;
  width: auto; min-width: 0; max-width: 220px; min-height: 34px; padding: 6px 8px;
  font-size: 13px; background: var(--bg); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  cursor: pointer; text-align: left;
}
.agent-pick-btn:hover { background: #2F394E; }
.agent-pick-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agent-pick-arrow { color: var(--text-dim); transform: rotate(90deg); }
.agent-pick-btn.open .agent-pick-arrow { transform: rotate(-90deg); }
.agent-list {
  position: fixed; z-index: 80; margin: 0; padding: 4px;
  list-style: none; overflow-x: hidden; overflow-y: auto;
  max-width: calc(100vw - 16px);
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius-sm); box-shadow: var(--shadow);
  font-size: 13px;
}
.agent-list[hidden] { display: none; }
.agent-option {
  padding: 8px 10px; border-radius: var(--radius-sm); cursor: pointer;
  overflow-wrap: anywhere;
}
.agent-option:hover, .agent-option.active { background: var(--muted); }
.agent-option.chosen { color: var(--accent); }

/* Вертикальная черта между группами управления */
.chat-toolbar .rule { width: 1px; align-self: stretch; background: var(--border);
  flex: none; margin: 2px 4px; }

/* Индикатор контекста: кольцо с процентом и числами токенов. */
.ctx {
  flex: none; display: inline-flex; align-items: center; gap: 6px;
  min-height: 34px; padding: 4px 8px; border-radius: 999px;
  border: 1px solid var(--border); background: transparent;
  color: var(--text); font-size: 12px; white-space: nowrap;
}
.ctx:hover { background: var(--muted); border-color: var(--accent-line); }
.ctx-ring { width: 22px; height: 22px; flex: none; transform: rotate(-90deg); }
.ctx-track { fill: none; stroke: var(--border); stroke-width: 3; }
.ctx-bar {
  fill: none; stroke: var(--accent); stroke-width: 3; stroke-linecap: round;
  stroke-dasharray: 97.4; stroke-dashoffset: 97.4;
  transition: stroke-dashoffset 200ms ease;
}
.ctx-num { font-variant-numeric: tabular-nums; }
.ctx-pct { color: var(--text-dim); font-variant-numeric: tabular-nums; }

/* Расход денег за чат: кнопка рядом с кольцом контекста, те же габариты. */
.cost {
  flex: none; display: inline-flex; align-items: center; gap: 6px;
  min-height: 34px; padding: 4px 8px; border-radius: 999px;
  border: 1px solid var(--border); background: transparent;
  color: var(--text); font-size: 12px; white-space: nowrap;
  cursor: pointer;
}
.cost:hover { background: var(--muted); border-color: var(--accent-line); }
.cost-sum { font-variant-numeric: tabular-nums; }
/* Платный расход заметен: число подсвечиваем акцентом. */
.cost.spent { border-color: var(--accent-line); }
.cost.spent .cost-sum { color: var(--accent); }

/* Глубина размышлений этого ходу: программа выбирает её сама и пишет
   причину. Подпись ужимается, длинная причина режется, полный текст
   остаётся в подсказке. */
.depth-note {
  flex: 0 1 auto; align-self: center; min-width: 0; max-width: 34ch;
  padding: 4px 10px; border: 1px solid var(--border); border-radius: 999px;
  background: transparent; color: var(--text-dim); font-size: 12px;
  line-height: 1.3; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis;
}
.depth-note[hidden] { display: none; }
.depth-note:hover { border-color: var(--accent-line); color: var(--text); }

/* На узком экране остаются кольцо и процент: числам места не хватает. */
@media (max-width: 480px) {
  .ctx { padding: 4px 6px; gap: 4px; }
  .ctx-num { display: none; }
  /* Расход на узком экране: значок рублей остаётся, число уходит. */
  .cost-sum { display: none; }
  /* Кнопке удаления хватает значка: надписям в ряду не хватает места. */
  #chat-manage span { display: none; }
}

/* Окно «Сессия»: две колонки, слева подписи, справа числа. */
.ctx-grid {
  display: grid; grid-template-columns: auto auto;
  gap: 6px 16px; margin: 0; align-items: baseline;
}
.ctx-grid dt { color: var(--text-dim); }
.ctx-grid dd {
  margin: 0; text-align: right; color: var(--text);
  font-variant-numeric: tabular-nums;
}
@media (max-width: 480px) {
  .ctx-grid { grid-template-columns: auto; }
  .ctx-grid dd { text-align: left; }
}

/* Окно «Сессия»: флажок своего сжатия под числами. */
.ctx-toggle {
  display: flex; align-items: center; gap: 8px;
  margin-top: 12px; font-size: 13px; color: var(--text-dim);
  cursor: pointer;
}
.ctx-toggle input { accent-color: var(--accent); width: 16px; height: 16px; }

@media (max-width: 999px) {
  .chat-toolbar { flex-wrap: wrap; overflow-x: visible; row-gap: 6px; }
  .chat-toolbar label { position: absolute; width: 1px; height: 1px;
    padding: 0; margin: -1px; overflow: hidden; clip: rect(0 0 0 0);
    white-space: nowrap; border: 0; }
  .chat-toolbar .rule { display: none; }
  .chat-toolbar .spacer { display: none; }
  /* Два ряда, а не четыре: список управления становится уже. */
  #mode { max-width: 90px; }
  #depth { max-width: 92px; }
  .agent-pick { max-width: 150px; }
  #model { max-width: 112px; }
  #chat-select { max-width: 112px; }
  .depth-note { max-width: 20ch; }
  #new-chat { padding: 6px 8px; }
  #chat-manage { padding: 6px 8px; }
  /* Элементы управления не мельче 36 px: попадать пальцем. */
  .chat-toolbar select, .chat-toolbar .agent-pick-btn,
  .chat-toolbar #new-chat, .chat-toolbar #chat-manage,
  .chat-toolbar .ctx, .chat-toolbar .cost {
    min-height: 36px;
  }
}

.messages {
  flex: 1; min-height: 0; overflow-y: auto; padding: 14px;
  display: flex; flex-direction: column; gap: 10px;
  /* Колонка растёт с шириной экрана: на широком мониторе сообщения
     не сжаты в узкую полосу, на телефоне занимают всю ширину. */
  width: 100%; max-width: min(1180px, 100%); margin: 0 auto;
}

/* Место для поля ввода: всегда внизу экрана, рядом со списком сообщений. */
.composer-host { flex: none; }

/* На экране чата тосты стоят над полем ввода, а не поверх кнопок отправки. */
#screen.screen-chat ~ #toasts { bottom: calc(var(--composer-h, 120px) + 14px); }

.msg {
  max-width: min(760px, 92%);
  padding: 10px 12px;
  border-radius: 14px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  user-select: text;
  -webkit-user-select: text;
}
.msg.user {
  align-self: flex-end;
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
}
.msg.agent {
  align-self: flex-start;
  background: transparent;
  border: 0;
  border-left: 2px solid var(--border);
  border-radius: 0;
  padding: 4px 0 4px 12px;
}
.msg .who { display: block; font-size: 12px; color: var(--text-dim); margin-bottom: 4px; }
.msg .files { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
.msg .chip {
  display: inline-flex; align-items: center; gap: 6px; max-width: 100%;
  background: var(--muted); border: 1px solid var(--border);
  border-radius: 999px; padding: 3px 10px; font-size: 12px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* Пустой чат: заголовок, примеры запросов, подсказка про вложения */
.empty-state {
  margin: auto; padding: 24px 8px;
  display: flex; flex-direction: column; align-items: center;
  gap: 16px; text-align: center;
  max-width: 640px; width: 100%;
}
.empty-title { font-size: 20px; font-weight: 500; color: var(--text); }
.empty-chips {
  display: flex; flex-wrap: wrap; justify-content: center; gap: 8px;
}
.empty-chip {
  min-height: 36px; padding: 7px 14px; font-size: 13px;
  border-radius: 999px; background: var(--surface);
  color: var(--text); white-space: nowrap;
}
/* На узком экране примеры встают в три колонки, а не в одну длинную строку. */
@media (max-width: 768px) {
  .empty-chips { width: 100%; }
  .empty-chip {
    white-space: normal; max-width: calc((100% - 16px) / 3);
    padding: 7px 8px; font-size: 12px; text-align: center;
    border-radius: var(--radius-sm);
  }
}
.empty-chip:hover { background: var(--muted); border-color: var(--accent-line); }
.empty-hint { font-size: 13px; color: var(--text-dim); margin: 0; }

/* Живой свод шагов агента: свёрнут в одну тихую строку */
.live {
  align-self: stretch; max-width: none;
  background: var(--muted);
  border: 1px solid var(--border);
}
.live > summary {
  color: var(--text-dim); font-size: 13px; min-height: 28px;
  display: flex; align-items: center; gap: 6px;
}
.live > summary::-webkit-details-marker { display: none; }
.live > summary::before {
  content: "›"; display: inline-block; color: var(--text-dim);
  transform: rotate(0deg); transition: transform 160ms ease;
  font-size: 16px; line-height: 1; width: 10px;
}
.live[open] > summary::before { transform: rotate(90deg); }
.live .lines {
  margin-top: 8px; max-height: 320px; overflow-y: auto;
  display: flex; flex-direction: column; gap: 4px;
}
.live .line { font-size: 12px; color: var(--text-dim); }

/* Вывод инструмента: тихая строка с началом ответа программы. */
.live .line.out {
  font-size: 11px; color: var(--text-dim); opacity: 0.75;
  padding-left: 12px; border-left: 2px solid var(--border);
  margin: 2px 0 4px; white-space: pre-wrap; word-break: break-word;
}
.live .line.tool { color: var(--accent); }
.live .line.error { color: var(--error); }
.live .line.compact { color: var(--warn); }

/* Размышления агента */
.think { background: #1A2030; border-style: dashed; }
.think summary { color: var(--text-dim); }

/* Карточка подтверждения */
.confirm {
  align-self: stretch; max-width: none;
  border: 1px solid var(--warn); background: #1E1A11;
}
.confirm .actions { margin-top: 10px; display: flex; gap: 8px; }
.confirm button { min-height: 46px; }

/* Карточка файла */
.artifact {
  display: flex; gap: 10px; align-items: center;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 10px; max-width: 640px;
}
.artifact .thumb {
  width: 56px; height: 56px; border-radius: var(--radius-sm);
  background: var(--bg); display: flex; align-items: center; justify-content: center;
  overflow: hidden; flex: none;
}
.artifact .thumb img { width: 100%; height: 100%; object-fit: cover; }
.artifact .body { flex: 1; min-width: 0; }
.artifact .name {
  font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.artifact .actions { display: flex; gap: 6px; flex-wrap: wrap; }
.artifact .actions button { min-height: 40px; padding: 6px 10px; }

/* Панель ввода */
.composer {
  border-top: 1px solid var(--border);
  background: var(--surface);
  padding: 10px 14px calc(10px + env(safe-area-inset-bottom));
}
.composer .attachments {
  display: flex; gap: 6px; flex-wrap: wrap;
  max-width: min(1180px, 100%); margin: 0 auto 8px;
}
.chip {
  display: inline-flex; align-items: center; gap: 6px;
  background: var(--muted); border: 1px solid var(--border);
  border-radius: 999px; padding: 4px 10px; font-size: 13px;
}
.chip button { min-height: 26px; padding: 0 6px; border: 0; background: transparent; }

.composer .line {
  display: flex; gap: 8px; align-items: flex-end;
  max-width: min(1180px, 100%); margin: 0 auto;
}
.composer textarea {
  flex: 1; min-width: 0; min-height: 48px; max-height: 180px; resize: none;
}
/* Кнопки ряда одной высоты, отправка зелёная и последняя справа */
.composer .line button {
  flex: none; width: 48px; min-width: 48px; height: 48px; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
}
.composer .line button .icon { margin-right: 0; }
/* Скрытая кнопка остаётся скрытой: specificity выше общей rules для кнопок. */
.composer .line button[hidden] { display: none; }
/* Пока открыта голосовая панель, обычный ряд кнопок скрыт. */
.composer .line[hidden] { display: none; }

/* Файл перетаскивают в чат: панель ввода подсвечивается рамкой. */
.composer.drag-over {
  outline: 2px dashed var(--accent);
  outline-offset: -6px;
  background: var(--accent-soft);
}

/* Голосовой ввод: панель внутри поля ввода вместо обычного ряда кнопок. */
.voice {
  --voice-grad: linear-gradient(90deg, #E7DEFF 0%, #FFFFFF 45%, #327DFF 100%);
  max-width: min(1180px, 100%);
  margin: 0 auto;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 10px 12px;
}
.voice[hidden] { display: none; }
.voice-live, .voice-done {
  display: flex;
  align-items: center;
  gap: 10px;
}
.voice-live[hidden], .voice-done[hidden] { display: none; }
.voice-side {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
  color: var(--text-dim);
}
.voice-timer {
  font-variant-numeric: tabular-nums;
  font-size: 15px;
  color: var(--text);
  min-width: 48px;
}
.voice-note { flex: none; font-size: 13px; color: var(--text-dim); }
.voice-note[hidden] { display: none; }

/* Полоски громкости: одна градиентная заливка, у каждой меняется только высота. */
.voice-bars {
  flex: 1;
  min-width: 0;
  max-width: 420px;
  margin: 0 auto;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 2.5px;
  overflow: hidden;
}
.voice-bars[hidden] { display: none; }
.voice-bars span {
  display: block;
  width: 12px;
  min-width: 2px;
  height: 4px;
  flex: 0 1 auto;
  border-radius: 999px;
  background-image: var(--voice-grad);
  background-size: 420px 100%;
  background-repeat: no-repeat;
  will-change: height;
}
.voice-btn {
  width: 44px;
  min-width: 44px;
  height: 44px;
  padding: 0;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: #0B1120;
  border: 1px solid var(--border);
  color: #FFFFFF;
  flex: none;
}
.voice-btn:hover { background: #1B2334; }
.voice-btn[hidden] { display: none; }
.voice-btn .icon { margin-right: 0; }
/* «Отправить» в результате: синяя таблетка со значком и подписью. */
.voice-btn.send {
  width: auto;
  min-width: 0;
  height: auto;
  min-height: 44px;
  padding: 8px 14px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border-radius: 999px;
  background: #327DFF;
  border: 1px solid #327DFF;
  color: #FFFFFF;
  font-size: 14px;
  line-height: 1;
  white-space: nowrap;
}
.voice-btn.send:hover { background: #327DFF; filter: brightness(1.08); }
.voice-btn.send .icon { flex: none; margin-right: 0; }

/* Кнопки записи подписаны словами: «Стоп» и «Отмена» без угадывания значка. */
.voice-btn.pill {
  width: auto;
  min-width: 0;
  height: 44px;
  padding: 0 16px;
  gap: 8px;
  border-radius: 999px;
  font-size: 14px;
  line-height: 1;
}
.voice-btn.pill .icon { flex: none; }
.voice-btn.pill.danger { border-color: var(--error); color: var(--error); }
.voice-btn.pill.danger:hover { background: rgba(239, 68, 68, 0.12); }
/* «Отмена» в виде результата: текстовая кнопка, не кружок. */
.voice-btn.text {
  width: auto;
  min-width: 0;
  height: auto;
  min-height: 44px;
  padding: 8px 12px;
  display: inline-flex;
  align-items: center;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: var(--text-dim);
  font-size: 14px;
  line-height: 1;
  white-space: nowrap;
}
.voice-btn.text:hover { background: var(--muted); color: var(--error); }
/* Две кнопки результата стоят рядом: без наложения и без обрезки. */
.voice-buttons {
  margin-left: auto;
  display: flex;
  gap: 10px;
  align-items: center;
  flex: none;
}

/* Распознанный текст: до четырёх строк со прокруткой. */
.voice-result {
  flex: 1;
  min-width: 0;
  max-height: 6.4em;
  overflow-y: auto;
  font-size: 15px;
  line-height: 1.6;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.voice-result .voice-interim { color: var(--text-dim); }

@media (max-width: 600px) {
  .voice-bars { height: 28px; gap: 2px; }
  .voice-timer { min-width: 42px; font-size: 14px; }
  .voice-btn { width: 40px; min-width: 40px; height: 40px; }
  .voice-result { max-height: 5.6em; font-size: 14px; }
}

/* Меню по «/» и «@» */
.suggest {
  position: absolute; left: 14px; right: 14px; bottom: 100%;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); box-shadow: var(--shadow);
  margin-bottom: 8px; overflow: hidden; z-index: 20;
}
.suggest[hidden] { display: none; }
.suggest .item {
  padding: 10px 12px; cursor: pointer; display: flex; gap: 8px;
  align-items: center; min-height: 44px;
}
.suggest .item:hover, .suggest .item.active { background: var(--muted); }
.suggest .item .hint { margin-left: auto; color: var(--text-dim); font-size: 12px; }

.composer-wrap { position: relative; max-width: min(1180px, 100%); margin: 0 auto; }

@media (max-width: 768px) {
  .messages { padding: 10px; }
  .msg { max-width: 96%; }
  .composer { padding: 8px 10px calc(8px + env(safe-area-inset-bottom)); }
  .artifact { max-width: 100%; }
  .msg .chip { font-size: 11px; padding: 3px 8px; }
  .composer .chip .name { max-width: 46vw; overflow: hidden; text-overflow: ellipsis; }
}

/* Поиск по чатам: кнопка в ряду управления, панель над сообщениями. */
#chat-find {
  flex: none; padding: 6px 10px; min-height: 34px; font-size: 13px;
  display: inline-flex; align-items: center; color: var(--text-dim);
}
#chat-find:hover { color: var(--text); border-color: var(--accent-line); }
#chat-find .icon { margin-right: 0; }
/* Скачивание переписки: кнопка с иконкой рядом с управлением чатом. */
#chat-export {
  flex: none; padding: 6px 10px; min-height: 34px; font-size: 13px;
  display: inline-flex; align-items: center; color: var(--text-dim);
}
#chat-export:hover { color: var(--text); border-color: var(--accent-line); }
#chat-export .icon { margin-right: 0; }
.chat-search {
  flex: none; border-bottom: 1px solid var(--border);
  background: var(--surface); padding: 8px 14px;
}
.chat-search[hidden] { display: none; }
.chat-search-row { display: flex; align-items: center; gap: 8px; }
.chat-search-row > .icon { color: var(--text-dim); }
.chat-search-row input { flex: 1; min-width: 0; min-height: 34px; font-size: 13px; }
.chat-search-count { font-size: 12px; color: var(--text-dim); white-space: nowrap; }
.chat-search-row button {
  flex: none; min-height: 34px; min-width: 34px; padding: 6px;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--text-dim);
}
.chat-search-row button:hover { color: var(--text); background: var(--muted); }
.chat-search-row button .icon { margin-right: 0; }
.chat-search-results {
  margin-top: 8px; max-height: 40vh; overflow-y: auto;
  display: flex; flex-direction: column; gap: 6px;
}
.search-row {
  display: flex; flex-direction: column; gap: 2px; text-align: left;
  padding: 8px 10px; min-height: 44px; font-size: 13px;
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  background: var(--muted); color: var(--text);
}
.search-row:hover { border-color: var(--accent-line); }
.search-head { display: flex; justify-content: space-between; gap: 8px; }
.search-chat { font-weight: 600; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; }
.search-time { color: var(--text-dim); font-size: 12px; white-space: nowrap; }
.search-snippet { color: var(--text-dim); white-space: pre-wrap; overflow-wrap: anywhere; }
.search-role {
  align-self: flex-start; font-size: 11px; color: var(--text-dim);
  border: 1px solid var(--border); border-radius: 999px; padding: 1px 8px;
}
.search-empty { margin: 4px 0; font-size: 13px; color: var(--text-dim); }

/* Повторный ответ: кнопка под последним ответом агента. */
.regen { margin-top: 6px; }
.regen button {
  display: inline-flex; align-items: center; gap: 6px;
  min-height: 30px; padding: 4px 10px; font-size: 12px;
  color: var(--text-dim); border: 1px solid var(--border);
  border-radius: 999px; background: transparent;
}
.regen button:hover {
  color: var(--text); border-color: var(--accent-line); background: var(--muted);
}
.regen .icon { margin-right: 0; width: 14px; height: 14px; }

/* Найденное сообщение светится, пока не снимут класс. */
.msg { transition: background 200ms ease, box-shadow 200ms ease; }
.msg.hit { background: var(--accent-soft); box-shadow: 0 0 0 2px var(--accent-line); }
```

## File: tars/server/static/css/panels.css
```css
/* Экраны: настройки, справка, диагностика, телефон, файлы, онбординг. */

.panel { padding: 16px 14px 40px; }
.panel > header { margin-bottom: 14px; }
.panel .lede { color: var(--text-dim); max-width: 780px; }

.sections { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }
.sections button { text-align: left; }

.section-body { margin-top: 14px; }

.kv { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; }
.kv dt { color: var(--text-dim); }
.kv dd { margin: 0; }

/* QR-коды */
.qr-grid { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
.qr-card {
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 14px; text-align: center;
}
.qr-card img {
  width: 100%; max-width: 260px; background: #FFFFFF;
  border-radius: var(--radius-sm); padding: 8px;
}
.qr-card .qr-note { margin-top: 6px; font-size: 13px; }
.qr-card .url { margin-top: 8px; font-size: 13px; overflow-wrap: anywhere; }
.qr-card .url a.link,
.check-row .url a.link {
  color: var(--accent);
  text-decoration: underline;
  word-break: break-word;
}
.qr-card .url a.link:hover,
.check-row .url a.link:hover { text-decoration: none; opacity: 0.85; }
.qr-card.unavailable { opacity: 0.65; }
.qr-card .placeholder {
  height: 180px; display: flex; flex-direction: column; gap: 8px;
  align-items: center; justify-content: center;
  border: 1px dashed var(--border); border-radius: var(--radius-sm);
  color: var(--text-dim); font-size: 13px; padding: 12px;
}

/* PIN для телефона */
.pin-card { text-align: center; }
.pin-card .pin-label { color: var(--text-dim); font-size: 14px; }
.pin-card .pin-digits {
  font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
  font-size: 56px; font-weight: 700; letter-spacing: 0.18em;
  line-height: 1.1; margin: 6px 0 10px; color: var(--accent);
}
.pin-card .pin-digits.masked { color: var(--text-dim); }

/* Состояние туннеля и проверка связи */
.tunnel-state { margin: 10px 0 0; font-size: 14px; }
.tunnel-state.ok { color: var(--accent); }
.tunnel-state.wait { color: var(--warn); }
.tunnel-state.bad { color: var(--error); }
.check-list { margin-top: 12px; display: grid; gap: 10px; }
.check-row { display: flex; gap: 10px; align-items: flex-start; }
.check-row .mark { font-size: 18px; font-weight: 700; }
.check-row .mark.ok { color: var(--accent); }
.check-row .mark.bad { color: var(--error); }
.check-row .url { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 13px; overflow-wrap: anywhere; }
.check-row .sub { font-size: 13px; margin-top: 2px; }

.progress {
  height: 10px; background: var(--bg); border: 1px solid var(--border);
  border-radius: 999px; overflow: hidden;
}
.progress > span { display: block; height: 100%; background: var(--accent); width: 0; transition: width 200ms ease; }

/* Справка */
.guide-index { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
.guide-index button { min-height: 40px; }
.guide-section h2 { margin-bottom: 6px; }
.guide-examples { display: flex; flex-direction: column; gap: 8px; }
.guide-examples button {
  text-align: left; display: flex; gap: 10px; align-items: center;
}
.guide-list { margin: 0; padding-left: 20px; }
.guide-list li { margin-bottom: 6px; overflow-wrap: anywhere; }
.callout {
  border-left: 4px solid var(--warn); background: var(--muted);
  padding: 10px 12px; border-radius: var(--radius-sm); margin: 10px 0;
}

/* Диагностика */
.check {
  display: flex; gap: 10px; align-items: flex-start;
  background: var(--surface); border: 1px solid var(--border);
  border-left-width: 4px; border-radius: var(--radius); padding: 12px;
}
.check.ok { border-left-color: var(--accent); }
.check.warn { border-left-color: var(--warn); }
.check.error { border-left-color: var(--error); }
.check .body { flex: 1; }
.check .hint { color: var(--text-dim); font-size: 13px; margin-top: 4px; }

/* Файлы: карточки заполняют ширину экрана сеткой */
.files-list {
  display: grid; gap: 10px;
  grid-template-columns: repeat(auto-fill, minmax(min(300px, 100%), 1fr));
}
.files-list > .msg {
  max-width: 100%; padding: 0;
  border: 0; background: transparent; border-radius: 0;
  white-space: normal;
}
.files-list .artifact { max-width: 100%; }
.files-list .actions button { min-height: 36px; }
@media (min-width: 560px) {
  .files-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (min-width: 1000px) {
  .files-list { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}

/* Мастер настройки при первом запуске */
.wiz-steps {
  display: grid; gap: 8px; margin: 0 0 14px; padding: 0;
  grid-template-columns: 1fr; list-style: none;
}
.wiz-step {
  display: flex; align-items: center; gap: 10px;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 10px 12px;
  cursor: pointer; text-align: left; min-width: 0;
}
.wiz-step:hover { background: var(--muted); }
.wiz-step.current { border-color: var(--accent); }
.wiz-step.done { border-color: var(--accent); color: var(--text-dim); }
.wiz-step .wiz-num {
  flex: none; width: 26px; height: 26px; border-radius: 999px;
  border: 1px solid var(--border); color: var(--text-dim);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 13px; font-weight: 600;
}
.wiz-step.current .wiz-num { border-color: var(--accent); color: var(--accent); }
.wiz-step.done .wiz-num { border-color: var(--accent); color: var(--accent-ink); background: var(--accent); }
.wiz-step-title { font-weight: 500; overflow-wrap: anywhere; }
.wiz-group { display: grid; gap: 10px; margin-top: 12px; }
.wiz-check {
  background: var(--bg); border: 1px solid var(--border);
  border-left-width: 4px; border-radius: var(--radius-sm); padding: 12px;
}
.wiz-check.ok { border-left-color: var(--accent); }
.wiz-check.warn { border-left-color: var(--warn); }
.wiz-check.error { border-left-color: var(--error); }
.wiz-check .wiz-check-title { overflow-wrap: anywhere; }
.wiz-check .icon { margin-right: 2px; }
.wiz-check .icon.ok { color: var(--accent); }
.wiz-check .icon.warn { color: var(--warn); }
.wiz-check .icon.error { color: var(--error); }
.wiz-fix {
  color: var(--text); font-size: 13px; margin: 6px 0 10px;
  background: var(--muted); border-radius: var(--radius-sm);
  padding: 8px 10px; overflow-wrap: anywhere;
}
.wiz-fix[hidden] { display: none; }
.wiz-fix-label { color: var(--warn); font-weight: 600; margin-right: 6px; }
.wiz-actions { margin-top: 2px; }
.wiz-actions button, .wiz-actions a { min-height: 40px; }
@media (min-width: 720px) {
  .wiz-steps { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

/* Онбординг и PIN-экран */
.onboard { max-width: 620px; margin: 0 auto; }
.steps { display: flex; gap: 8px; margin-bottom: 14px; }
.steps span {
  flex: 1; height: 6px; border-radius: 999px; background: var(--border);
}
.steps span.done { background: var(--accent); }
.gate { max-width: 420px; margin: 16vh auto 0; text-align: center; }
.gate input { text-align: center; letter-spacing: 0.5em; font-size: 24px; max-width: 220px; }

/* Форма настроек */
.form-grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }

/* Дни недели расписания: ряд переключателей вместо текста «1,2,3,4,5». */
.day-label { display: block; margin-bottom: 6px; color: var(--text-dim); font-size: 13px; }
.day-pick { display: flex; flex-wrap: wrap; gap: 6px; }
.day-chip {
  display: inline-flex; align-items: center; gap: 6px;
  min-height: 40px; padding: 6px 12px;
  border: 1px solid var(--border); border-radius: 999px;
  background: var(--bg); color: var(--text); font-size: 13px; cursor: pointer;
}
.day-chip:has(input:checked) { border-color: var(--accent-line); background: var(--accent-soft); }
.day-chip input { width: 16px; height: 16px; accent-color: var(--accent); }
.list { display: flex; flex-direction: column; gap: 8px; }
.list .item {
  display: flex; gap: 10px; align-items: center;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 10px;
}
.list .item .body { flex: 1; min-width: 0; }
.list .item .title { font-weight: 500; }
.list .item .sub { color: var(--text-dim); font-size: 13px; }
.list .item button { min-height: 40px; }

@media (max-width: 768px) {
  .panel { padding: 12px 10px 32px; }
  .qr-card img { max-width: 200px; }
  .kv { grid-template-columns: 1fr; gap: 2px; }
}

/* Инструменты субагента: список флажков с поиском */
.tool-pick {
  background: var(--bg); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 8px;
}
.tool-pick .tool-search { max-width: 280px; min-height: 40px; margin-bottom: 8px; }
.tool-rows {
  max-height: 280px; overflow-y: auto; overflow-x: hidden;
  display: flex; flex-direction: column; gap: 2px;
}
.tool-row {
  display: flex; align-items: center; gap: 8px;
  margin: 0; padding: 4px 6px; border-radius: var(--radius-sm);
  font-size: 13px; color: var(--text); cursor: pointer;
}
.tool-row:hover { background: var(--muted); }
.tool-row:focus-within { box-shadow: var(--ring); }
.tool-row[hidden] { display: none; }
.tool-row input[type="checkbox"] { margin: 0; }
.tool-row .tool-name {
  flex: none; max-width: 170px; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
  font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
}
.tool-row .tool-desc {
  flex: 1; min-width: 0; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
  color: var(--text-dim); font-size: 13px;
}
.tool-row .badge { flex: none; }
.tool-pick .tool-note { margin: 6px 0 0; }

@media (max-width: 520px) {
  .tool-row .tool-name { max-width: 120px; }
}

/* Сессии субагентов: фильтр, карточки запусков и текст одной сессии */
.runs-filter {
  display: flex; gap: 10px; align-items: center;
  flex-wrap: wrap; margin-bottom: 10px;
}
.runs-filter input { max-width: 280px; min-height: 40px; }
.runs-filter .runs-count { color: var(--text-dim); font-size: 13px; }
.runs-list .item { cursor: pointer; }
.runs-list .item:hover { border-color: var(--accent); }
.runs-list .item .title {
  display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
}
.runs-list .item .sub { overflow-wrap: anywhere; }
.runs-list .item .meta { overflow-wrap: anywhere; }

/* Текст одной сессии: шапка, задача, шаги с инструментами, отчёт. */
.session-head { display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.session-head .session-back { align-self: flex-start; min-height: 40px; }
.session-title-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.session-title { margin: 0; }
.session-meta { margin: 0; }
.session-block {
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 14px; margin-top: 14px;
}
.session-block > h2 { font-size: 15px; margin-bottom: 8px; }
.session-block[hidden] { display: none; }
.session-task, .session-report, .session-error-text {
  white-space: pre-wrap; overflow-wrap: anywhere; margin: 0;
}
.session-report { color: var(--text); }
.session-steps {
  display: flex; flex-direction: column; gap: 10px;
  margin: 0; padding: 0; list-style: none;
}
.session-step {
  background: var(--bg); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 10px 12px;
}
.session-step .step-head {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  margin-bottom: 4px;
}
.session-step .step-num { color: var(--text-dim); font-size: 13px; }
.session-step .step-tool {
  font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
  font-size: 13px; color: var(--accent); overflow-wrap: anywhere;
}
.session-step .step-args {
  font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
  font-size: 13px; color: var(--text-dim);
  white-space: pre-wrap; overflow-wrap: anywhere;
}
.session-step .step-arg + .step-arg { margin-top: 2px; }
.session-step .step-output {
  white-space: pre-wrap; overflow-wrap: anywhere; margin-top: 6px;
  font-size: 14px;
}
@media (max-width: 768px) {
  .session-block { padding: 12px; }
}
```

## File: tars/server/static/js/api.js
```javascript
/* Доступ к API: токен сессии, разбор ответов, событие «нужен PIN». */

const TOKEN_KEY = "tars_token";

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch (error) {
    return "";
  }
}

export function setToken(token) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  } catch (error) {
    /* приватный режим браузера: токен только на cookie */
  }
}

export function onNeedPin(handler) {
  window.addEventListener("tars:need-pin", handler);
}

function headers(options = {}) {
  const result = new Headers(options.headers || {});
  if (!result.has("Content-Type") && typeof options.body === "string") {
    result.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token) {
    result.set("X-TARS-Token", token);
  }
  return result;
}

// Без тайм-аута запрос к зависшему серверу висит вечно, и экран ждёт
// вместе с ним. 120 секунд: с запасом для долгих обычных запросов
// (загрузка, отчёты), а SSE-потоки идут своим fetch в chat_stream.js.
const REQUEST_TIMEOUT_MS = 120000;

export async function request(path, options = {}) {
  let response;
  const timeoutMs = options.timeoutMs ?? REQUEST_TIMEOUT_MS;
  const signal = options.signal ||
    (timeoutMs > 0 && typeof AbortSignal !== "undefined" && AbortSignal.timeout
      ? AbortSignal.timeout(timeoutMs)
      : undefined);
  try {
    response = await fetch(path, {
      method: options.method || "GET",
      headers: headers(options),
      body: options.body,
      signal,
      credentials: "same-origin",
    });
  } catch (error) {
    if (error && error.name === "AbortError") {
      throw error;
    }
    if (error && error.name === "TimeoutError") {
      const problem = new Error(
        "Программа не ответила вовремя. Проверьте, что ТАРС запущен, и повторите."
      );
      problem.timeout = true;
      throw problem;
    }
    const problem = new Error("Нет связи с программой. Проверьте, что ТАРС запущен.");
    problem.offline = true;
    throw problem;
  }
  if (response.status === 401) {
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      data = {};
    }
    if (data.need_pin) {
      window.dispatchEvent(new CustomEvent("tars:need-pin"));
      const problem = new Error(data.message || "Нужен PIN-код.");
      problem.need_pin = true;
      // Экран ввода PIN объясняет ситуацию сам: тост поверх него шумит.
      problem.silent = true;
      throw problem;
    }
  }
  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = { text };
    }
  }
  if (!response.ok || (data && data.ok === false)) {
    const problem = new Error(
      (data && data.message) || `Программа ответила ошибкой ${response.status}.`
    );
    problem.status = response.status;
    problem.details = data;
    throw problem;
  }
  return data === null ? {} : data;
}

export function get(path, options) {
  return request(path, { ...options, method: "GET" });
}

export function post(path, body, options) {
  return request(path, {
    ...options,
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function put(path, body, options) {
  return request(path, {
    ...options,
    method: "PUT",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function del(path, options) {
  return request(path, { ...options, method: "DELETE" });
}

export function send(path, body) {
  return request(path, {
    method: "POST",
    body,
  });
}

export function upload(path, form) {
  return request(path, { method: "POST", body: form });
}
```

## File: tars/server/static/js/app.js
```javascript
/* Каркас программы: маршруты экранов, PIN-экран, онбординг, статус связи. */

import { get, post, onNeedPin } from "./api.js";
import { el, qs, clear, showError, markNav, closeModal } from "./ui.js";

const state = {
  health: null,
  onboardingDone: true,
  chatId: null,
  currentRoute: "chat",
};

// Счётчик отрисовок защищает незавершённый экран: пока маршрут
// рисуется, другой маршрут его не подменяет и PIN-экран не показываем.
let renderToken = 0;
let rendering = 0;
let gatePending = false;

export function context() {
  return state;
}

function setStatus(text, level = "ok") {
  const dot = document.getElementById("dot");
  const status = document.getElementById("status");
  dot.className = "dot" + (level === "ok" ? "" : level === "wait" ? " wait" : " bad");
  status.textContent = text;
}

async function bootStatus() {
  try {
    const health = await get("/api/health");
    state.health = health;
    const parts = [
      `версия ${health.version}`,
      `этап ${health.stage}`,
      `правил: ${health.memory_rules}`,
    ];
    if (health.port) parts.push(`порт ${health.port}`);
    setStatus(parts.join(" · "));
  } catch (error) {
    state.health = null;
    setStatus("нет связи с ядром", "bad");
    showError(error, { step: "проверка связи", hint: "Запустите ТАРС заново." });
  }
}

function pinGate() {
  // Пока идёт отрисовка экрана, PIN-экран её не трогаем: очистка
  // посреди отрисовки оставляет незавершённый модуль без элементов
  // и он падает. Ждём конца отрисовки и показываем вход.
  if (rendering > 0) {
    gatePending = true;
    return;
  }
  const screen = document.getElementById("screen");
  clear(screen);
  screen.classList.remove("screen-chat");
  const local = Boolean(state.localMode);
  screen.appendChild(el(`
    <section class="gate card">
      <h1>Вход по PIN</h1>
      <p class="muted">Введите четыре цифры с экрана компьютера.
        Телефон получит доступ к той же базе и настройкам.</p>
      <div class="field">
        <input id="pin" inputmode="numeric" maxlength="4" autocomplete="off"
               aria-label="PIN-код" placeholder="••••">
      </div>
      <button class="primary" id="pin-go">Подключить</button>
      <p class="muted" id="pin-msg"></p>
    </section>`));
  const input = qs(screen, "#pin");
  const message = qs(screen, "#pin-msg");
  const submit = async () => {
    const code = input.value.trim();
    if (code.length !== 4) {
      message.textContent = "PIN состоит ровно из четырёх цифр.";
      return;
    }
    try {
      const result = await post("/api/connect/pin/login", { code });
      if (result.token) {
        localStorage.setItem("tars_token", result.token);
        window.dispatchEvent(new Event("tars:authorized"));
      }
      window.dispatchEvent(new Event("tars:authorized"));
      start();
    } catch (error) {
      message.textContent = error.message ||
        "PIN не подошёл. Проверьте четыре цифры.";
      input.value = "";
    }
  };
  qs(screen, "#pin-go").onclick = submit;
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") submit();
  });
  input.focus();
}

const SCREENS = {
  chat: () => import("./chat.js"),
  files: () => import("./files.js"),
  settings: () => import("./settings.js"),
  guide: () => import("./guide.js"),
  diag: () => import("./diag.js"),
  onboarding: () => import("./onboarding.js"),
};

async function renderRoute() {
  const hash = location.hash.replace(/^#\/?/, "") || "chat";
  const route = hash.split("/")[0];
  state.currentRoute = SCREENS[route] ? route : "chat";
  markNav(state.currentRoute);
  // Без этого фон оставленного окна перехватывает клики на новом экране.
  closeModal();
  rendering += 1;
  try {
    const module = await SCREENS[state.currentRoute]();
    // Старый экран сносим только после загрузки модуля: пока идёт загрузка,
    // на экране остаётся прежний живой экран, а не пустой тёмный узел.
    // Новый узел на каждый рендер: запаздывающий экран уйдёт в отцепленный
    // узел, и в чате не появятся два композера.
    const screen = freshScreen();
    screen.classList.toggle("screen-chat", state.currentRoute === "chat");
    renderToken += 1;
    screen.dataset.renderToken = String(renderToken);
  if (typeof module.default === "function") {
    await module.default(screen, context());
  } else {
    await module.render(screen, context());
  }
  } finally {
    rendering -= 1;
    if (gatePending && rendering === 0) {
      gatePending = false;
      pinGate();
    }
  }
}

function freshScreen() {
  const old = document.getElementById("screen");
  const fresh = old.cloneNode(false);
  old.replaceWith(fresh);
  return fresh;
}

function routeFromHash() {
  return (location.hash.replace(/^#\/?/, "") || "chat").split("/")[0];
}

async function start() {
  await bootStatus();
  await renderRoute();
}

async function checkAccess() {
  try {
    const result = await get("/api/connect/pin");
    state.localMode = result.local;
    if (result.pin) {
      state.pin = result.pin;
    }
    return true;
  } catch (error) {
    if (error.need_pin) {
      return false;
    }
    return true;
  }
}

async function checkOnboarding() {
  try {
    const result = await get("/api/setup/onboarding");
    state.onboardingDone = result.done;
    return Boolean(result.done);
  } catch (error) {
    return true;
  }
}

async function main() {
  onNeedPin(() => {
    if (routeFromHash() !== "chat") {
      location.hash = "#/chat";
    }
    pinGate();
  });
  window.addEventListener("hashchange", async () => {
    // Уходим с чата: сначала гасим его поток событий, иначе открытые
    // соединения SSE займут лимит браузера и запросы встанут в очередь.
    const nextRoute = (location.hash.replace(/^#\/?/, "") || "chat").split("/")[0];
    if (state.currentRoute === "chat" && nextRoute !== "chat") {
      window.dispatchEvent(new CustomEvent("tars:leave-chat"));
    }
    if (await checkAccess()) {
      await renderRoute();
    } else {
      pinGate();
    }
  });
  window.addEventListener("tars:authorized", async () => {
    await start();
  });
  window.tarsAsk = (value) => {
    if (state.currentRoute === "chat") {
      window.dispatchEvent(new CustomEvent("tars:fill", { detail: value }));
      return;
    }
    state.pendingAsk = value;
    location.hash = "#/chat";
  };

  if (!(await checkAccess())) {
    pinGate();
    return;
  }
  if (!(await checkOnboarding())) {
    location.hash = "#/onboarding";
  }
  await start();
  if (!state.onboardingDone && routeFromHash() === "onboarding") {
    await renderRoute();
  }
}

document.getElementById("modal").addEventListener("click", (event) => {
  if (event.target.id === "modal") {
    document.getElementById("modal").hidden = true;
  }
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}

main();
```

## File: tars/server/static/js/chat_cards.js
```javascript
/* Карточки чата: сообщения, живые шаги, размышления, подтверждения, файлы. */

import { el, qs, text, bytes, showError } from "./ui.js";
import { icon } from "./icons.js";
import { saveFile } from "./save_file.js";
import { richText } from "./text.js";

/* Разбор адресов живёт в text.js: одна функция на весь интерфейс. */
export { plainText, richText } from "./text.js";

export function messageNode(kind, body, who, attachments) {
  // kind приходит как «user» / «assistant»: класс задаёт сторону в CSS.
  const classes = new Set(["msg", kind === "user" ? "user" : "agent", kind]);
  const node = el(`<div class="${[...classes].join(" ")}"></div>`);
  if (who) {
    node.appendChild(el(`<span class="who"></span>`)).append(text(who));
  }
  const content = el('<div class="content"></div>');
  content.append(richText(body));
  node.appendChild(content);
  if (attachments && attachments.length) {
    const row = el(`<div class="files"></div>`);
    for (const name of attachments) {
      const chip = el(`<span class="chip"></span>`);
      chip.append(text(name));
      row.appendChild(chip);
    }
    node.appendChild(row);
  }
  return node;
}

export function liveBlock(title = "Шаги агента") {
  const node = el(`<details class="msg live">
    <summary>${title}</summary>
    <div class="lines"></div>
  </details>`);
  return node;
}

/* Одна тихая строка свода: «Шаги агента: N», где N — число строк внутри. */
function refreshSummary(block, title) {
  const summary = block.querySelector("summary");
  const host = block.querySelector(".lines");
  if (!summary || !host) return;
  summary.textContent = `${title}: ${host.querySelectorAll(".line").length}`;
}

export function addLiveLine(block, line, kind = "", title = "Шаги агента") {
  const host = block.querySelector(".lines");
  if (!host) return;
  const item = el(`<div class="line ${kind}"></div>`);
  // Строка свода приходит от инструмента: адреса в выводе делаем ссылками.
  item.append(richText(line));
  host.appendChild(item);
  host.scrollTop = host.scrollHeight;
  refreshSummary(block, title);
  return item;
}

export function thinkBlock(body) {
  const short = String(body || "").trim();
  const node = el(`<details class="msg think">
    <summary>Размышления агента</summary>
    <div class="content"></div>
  </details>`);
node.querySelector(".content").append(richText(short));
  return node;
}

/* Вопрос агенту: кнопки вариантов, свободный ответ и отправка в /api/chat/answer. */
export function errorNode(message) {
  const node = el(`<div class="msg error">${icon("alert", "icon")}</div>`);
  node.appendChild(text(message));
  node.style.background = "#2A1518";
  node.style.color = "#FFB4B4";
  return node;
}

/* Карточка готового файла: превью, имя, размер и кнопки действий. */
export function artifactNode(item, handlers = {}) {
  const node = el(`<div class="artifact">
    <div class="thumb"></div>
    <div class="body">
      <div class="name"></div>
      <div class="meta muted"></div>
      <div class="actions"></div>
    </div>
  </div>`);
  const name = String(item.title || item.file_name || "Файл");
  node.querySelector(".name").append(text(name));
  const kind = String(item.kind || "").toUpperCase();
  const size = Number(item.size || 0);
  const sizeText = size >= 1024 * 1024
    ? `${(size / 1024 / 1024).toFixed(1)} МБ`
    : size >= 1024 ? `${Math.ceil(size / 1024)} КБ` : "";
  node.querySelector(".meta").append(
    text([kind, sizeText].filter(Boolean).join(" · ")));
  const thumb = node.querySelector(".thumb");
  if (item.preview) {
    const img = el(`<img alt="превью файла">`);
    img.src = item.preview;
    img.onerror = () => thumb.classList.add("no-preview");
    thumb.appendChild(img);
  } else {
    thumb.classList.add("no-preview");
  }
  const actions = node.querySelector(".actions");
  const preview = el(`<button>Превью</button>`);
  preview.onclick = () => {
    if (handlers.preview) handlers.preview(item);
    else if (item.preview) window.open(item.preview, "_blank");
  };
  const download = el(`<button>Скачать</button>`);
  download.onclick = () => {
    if (handlers.download) handlers.download(item);
    else if (item.download) window.open(item.download, "_blank");
  };
  const open = el(`<button>Открыть</button>`);
  open.onclick = () => {
    if (handlers.open) handlers.open(item);
    else if (item.download) window.open(item.download, "_blank");
  };
  actions.appendChild(preview);
  actions.appendChild(download);
  actions.appendChild(open);
  return node;
}

export async function artifactCards(host, chatId, seen, handlers = {}) {
  if (!chatId) return [];
  const { get } = await import("./api.js");
  let data = {};
  try {
    data = await get(`/api/artifacts?chat_id=${chatId}&limit=20`);
  } catch (error) {
    return [];
  }
  const items = data.artifacts || [];
  for (const item of items) {
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    host.appendChild(artifactNode(item, handlers));
  }
  return items;
}

export { qs };
```

## File: tars/server/static/js/chat_input.js
```javascript
/* Поле ввода чата: меню команд по «/», микрофон, вложения, отправка, стоп. */

import { el, qs, clear, info, showError, toast } from "./ui.js";
import { icon } from "./icons.js";
import { post, upload } from "./api.js";

const SLASH_COMMANDS = [
  { value: "/clear", hint: "очистить чат" },
  { value: "/compact", hint: "сжать длинную сессию" },
  { value: "/help", hint: "справка по командам" },
  { value: "/skills", hint: "навыки" },
  { value: "/model", hint: "сменить модель" },
  { value: "/keys", hint: "ключи доступа" },
  { value: "/connect", hint: "подключить провайдера" },
  { value: "/fast", hint: "быстрый анализ" },
  { value: "/deep", hint: "глубокий анализ" },
  { value: "/do", hint: "режим «Сделай»" },
  { value: "/advise", hint: "режим «Советуй»" },
  { value: "/tenders", hint: "как искать закупки" },
  { value: "/memory", hint: "правила памяти" },
  { value: "/backup", hint: "резервная копия" },
];

/* Свои команды из Настроек стоят в том же меню, что и встроенные. */
function slashItems(commands) {
  const own = (commands || []).map((item) => ({
    value: `/${item.name}`,
    hint: String(item.prompt || "").slice(0, 40),
  }));
  return SLASH_COMMANDS.concat(own);
}

/* Заменяет свою команду её текстом. Дополнительные слова после команды остаются.
   Встроенные команды уходят как есть: их выполняет программа. */
function resolveCommand(value, commands) {
  const match = /^\/([^\s]+)([\s\S]*)$/.exec(value.trim());
  if (!match) return value;
  const name = match[1];
  const rest = match[2].trim();
  if (SLASH_COMMANDS.some((item) => item.value === `/${name.toLowerCase()}`)) {
    return value;
  }
  const saved = (commands || []).find((item) =>
    String(item.name).toLowerCase() === name.toLowerCase());
  if (!saved) return value;
  const prompt = String(saved.prompt || "").trim();
  return rest ? `${prompt} ${rest}` : prompt;
}

const MAX_FILES = 10;
const MAX_TOTAL_BYTES = 50 * 1024 * 1024;

function sizeText(bytes) {
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} КБ`;
  return `${(bytes / 1048576).toFixed(1)} МБ`;
}

/* Адрес программы в браузере: в окне программы microphone может быть закрыт. */
function browserUrl() {
  const port = location.port || "8000";
  return `http://127.0.0.1:${port}/`;
}

export function createComposer({ host, state, onSend, onStop, commands }) {
  const node = el(`
    <div class="composer">
      <div class="attachments" data-attachments hidden></div>
      <div class="composer-wrap">
        <div class="suggest" data-suggest hidden></div>
        <div class="line">
          <button class="side" data-attach aria-label="Прикрепить файл">
            ${icon("plus", "icon")}
          </button>
          <textarea data-text rows="1" placeholder="Напишите запрос или /help"
            aria-label="Сообщение"></textarea>
          <button class="side" data-mic aria-label="Голосовой ввод">${icon("mic", "icon")}</button>
          <button class="primary send" data-send aria-label="Отправить">
            ${icon("send", "icon")}
          </button>
          <button class="side stop" data-stop aria-label="Остановить" hidden>
            ${icon("stop", "icon")}
          </button>
        </div>
      </div>
    </div>`);
  host.appendChild(node);

  const area = qs(node, "[data-text]");
  const suggest = qs(node, "[data-suggest]");
  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.multiple = true;
  fileInput.hidden = true;
  node.appendChild(fileInput);

  qs(node, "[data-attach]").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    for (const file of fileInput.files) {
      addAttachment(file);
    }
    fileInput.value = "";
  };

  // Перетаскивание файлов в чат: панель подсвечивается, файлы
  // прикрепляются так же, как через кнопку «+».
  let dragDepth = 0;
  node.addEventListener("dragenter", (event) => {
    if (!event.dataTransfer?.types?.includes("Files")) return;
    dragDepth += 1;
    node.classList.add("drag-over");
  });
  node.addEventListener("dragover", (event) => {
    if (event.dataTransfer?.types?.includes("Files")) {
      event.preventDefault();
      node.classList.add("drag-over");
    }
  });
  node.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) node.classList.remove("drag-over");
  });
  node.addEventListener("drop", (event) => {
    const files = Array.from(event.dataTransfer?.files || []);
    if (!files.length) return;
    event.preventDefault();
    dragDepth = 0;
    node.classList.remove("drag-over");
    for (const file of files) addAttachment(file);
    if (files.length) info("Файлы прикреплены. Нажмите «Отправить».");
  });
  // Браузер не должен открывать файл вместо страницы при промахе мимо поля.
  const stopBrowserOpen = (event) => event.preventDefault();
  window.addEventListener("dragover", stopBrowserOpen);
  window.addEventListener("drop", stopBrowserOpen);

  // Вставка из буфера обмена (Ctrl+V): скриншот PrintScreen или
  // Win+Shift+S прикрепляется как вложение, а не вставляется ссылкой.
  let pastedCount = 0;
  area.addEventListener("paste", (event) => {
    const items = Array.from(event.clipboardData?.files || []);
    if (!items.length) return;
    event.preventDefault();
    for (const file of items) {
      let ready = file;
      if (!file.name || file.name === "blob") {
        pastedCount += 1;
        const ext = (file.type.split("/")[1] || "png").replace("jpeg", "jpg");
        ready = new File([file], `скриншот-${pastedCount}.${ext}`,
          { type: file.type });
      }
      addAttachment(ready);
    }
    info("Скриншот прикреплён. Нажмите «Отправить».");
  });

  let attached = [];

  function totalSize() {
    return attached.reduce((sum, item) => sum + item.size, 0);
  }

  function addAttachment(file) {
    if (attached.length >= MAX_FILES) {
      showError(new Error(`Можно прикрепить не больше ${MAX_FILES} файлов.`), {
        step: "вложения",
        hint: "Уберите лишние файлы кнопкой на чипе или отправьте их отдельным сообщением.",
      });
      return;
    }
    if (totalSize() + file.size > MAX_TOTAL_BYTES) {
      showError(
        new Error("Файлы занимают больше 50 МБ. Отправьте их частями."), {
          step: "вложения",
        }
      );
      return;
    }
    attached.push(file);
    const holder = qs(node, "[data-attachments]");
    const chip = el(`<span class="chip"><span class="name"></span></span>`);
    chip.querySelector(".name").append(document.createTextNode(
      `${file.name} (${sizeText(file.size)})`));
    const remove = el(`<button aria-label="Убрать вложение">${icon("close", "icon sm")}</button>`);
    remove.onclick = () => {
      attached = attached.filter((item) => item !== file);
      chip.remove();
      if (!holder.children.length) holder.hidden = true;
    };
    chip.appendChild(remove);
    holder.appendChild(chip);
    holder.hidden = false;
  }

  function clearAttachments() {
    attached = [];
    const holder = qs(node, "[data-attachments]");
    clear(holder);
    holder.hidden = true;
  }

  function autoGrow() {
    area.style.height = "auto";
    area.style.height = Math.min(area.scrollHeight, 180) + "px";
  }
  area.addEventListener("input", () => {
    autoGrow();
    updateSuggest();
  });

  let items = [];
  let activeIndex = 0;

  function updateSuggest() {
    const value = area.value;
    const head = value.slice(0, area.selectionStart);
    const match = /(^|\s)\/([\wА-Яа-яЁё]*)$/.exec(head);
    if (!match) {
      closeSuggest();
      return;
    }
    const query = match[2].toLowerCase();
    const source = slashItems(commands);
    items = source.filter((item) =>
      item.value.toLowerCase().includes(query)).slice(0, 6);
    if (!items.length) {
      closeSuggest();
      return;
    }
    activeIndex = 0;
    clear(suggest);
    suggest.hidden = false;
    items.forEach((item, index) => {
      const row = el(`<div class="item"><span class="value"></span>
        <span class="hint"></span></div>`);
      row.querySelector(".value").append(document.createTextNode(item.value));
      row.querySelector(".hint").append(document.createTextNode(item.hint || ""));
      if (index === 0) row.classList.add("active");
      row.onclick = () => apply(index);
      suggest.appendChild(row);
    });
  }

  function apply(index) {
    const item = items[index];
    if (!item) return;
    const start = area.value.lastIndexOf(item.value[0], area.selectionStart - 1);
    if (start < 0) return;
    area.value = area.value.slice(0, start) + item.value + " " +
      area.value.slice(area.selectionStart);
    area.focus();
    closeSuggest();
    autoGrow();
  }

  function closeSuggest() {
    suggest.hidden = true;
    clear(suggest);
    items = [];
  }

  area.addEventListener("keydown", (event) => {
    if (!suggest.hidden && items.length) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        activeIndex = (activeIndex + 1) % items.length;
        markActive();
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        activeIndex = (activeIndex - 1 + items.length) % items.length;
        markActive();
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        event.preventDefault();
        apply(activeIndex);
        return;
      }
      if (event.key === "Escape") {
        closeSuggest();
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  });

  function markActive() {
    [...suggest.children].forEach((row, index) => {
      row.classList.toggle("active", index === activeIndex);
    });
  }

  function submit() {
    const text = area.value.trim();
    if (!text && !attached.length) return;
    const files = attached.slice();
    const payload = resolveCommand(text, commands);
    clearAttachments();
    // Поле показывает текст запроса: видно, что уйдёт агенту вместо команды.
    area.value = payload;
    autoGrow();
    area.value = "";
    autoGrow();
    closeSuggest();
    onSend(payload, files);
  }

  qs(node, "[data-send]").onclick = submit;
  qs(node, "[data-stop]").onclick = () => onStop();

  let recognition = null;
  let recorder = null;
  let recordChunks = [];
  let voiceStream = null;
  let transcript = "";
  let interim = "";
  let voiceMode = "off";
  let voiceId = 0;
  let voiceTick = 0;
  let voiceGuard = 0;
  let voiceFrame = 0;
  let bars = [];
  // Запись идёт, пока пользователь не нажмёт «Стоп»: признак остановки ручной.
  let voiceStopping = false;
  let voiceStart = 0;
  // Запись завершается один раз: и от «onend», и по таймеру страховки.
  let voiceFinishId = 0;

  // Поток микрофона живёт всю запись: полоски берут настоящую громкость.
  let meterStream = null;
  let meterContext = null;
  let meterAnalyser = null;
  let meterData = null;
  let meterValue = 0;

  const VOICE_BARS = 40;
  const VOICE_MIN = 4;
  const VOICE_MAX = 30;
  const VOICE_STEP = 14.5;
  // Минимальная видимая высота: по молчащему микрофону полоски не гаснут.
  const VOICE_FLOOR = 0.07;
  const NO_SPEECH_TEXT = "Микрофон ничего не расслышал. Проверьте, что "
    + "микрофон разрешён, и нажмите «Стоп» ещё раз.";

  const voicePanel = el(`
    <div class="voice" data-voice hidden>
      <div class="voice-live" data-voice-live>
        <span class="voice-side">
          ${icon("mic", "icon")}
          <span class="voice-timer" data-voice-timer></span>
        </span>
        <div class="voice-bars" data-voice-bars aria-hidden="true"></div>
        <span class="voice-note" data-voice-note hidden>распознаю…</span>
        <span class="voice-buttons">
          <button class="voice-btn pill stop" data-voice-stop aria-label="Остановить запись">
            ${icon("stop", "icon")}<span class="voice-label">Стоп</span>
          </button>
          <button class="voice-btn pill danger" data-voice-cancel aria-label="Отменить запись">
            ${icon("close", "icon")}<span class="voice-label">Отмена</span>
          </button>
        </span>
      </div>
      <div class="voice-done" data-voice-done hidden>
        <div class="voice-result" data-voice-text></div>
        <span class="voice-buttons">
          <button class="voice-btn send" data-voice-send aria-label="Отправить текст">
            ${icon("send", "icon")}<span class="voice-label">Отправить</span>
          </button>
          <button class="voice-btn text" data-voice-drop aria-label="Отменить запись">
            Отмена
          </button>
        </span>
      </div>
    </div>`);
  node.appendChild(voicePanel);
  const voiceLine = qs(node, ".line");
  const micButton = qs(node, "[data-mic]");

  function voiceBox(selector) {
    return qs(voicePanel, selector);
  }

  function timeText(seconds) {
    const minutes = String(Math.floor(seconds / 60)).padStart(2, "0");
    const rest = String(seconds % 60).padStart(2, "0");
    return `${minutes}:${rest}`;
  }

  function showVoice(mode) {
    voiceMode = mode;
    const live = mode === "recording" || mode === "thinking";
    voicePanel.hidden = false;
    voiceLine.hidden = true;
    voiceBox("[data-voice-live]").hidden = !live;
    voiceBox("[data-voice-done]").hidden = mode !== "result";
    voiceBox("[data-voice-drop]").hidden = mode !== "result";
    voiceBox("[data-voice-bars]").hidden = mode !== "recording";
    voiceBox("[data-voice-note]").hidden = mode !== "thinking";
    voiceBox("[data-voice-stop]").hidden = mode !== "recording";
    voiceBox("[data-voice-send]").hidden = mode !== "result";
  }

  function hideVoice() {
    voiceMode = "off";
    voicePanel.hidden = true;
    voiceLine.hidden = false;
    stopTimer();
    stopBars();
    stopMeter();
  }

  function startTimer() {
    stopTimer();
    const started = Date.now();
    const box = voiceBox("[data-voice-timer]");
    box.textContent = timeText(0);
    voiceTick = setInterval(() => {
      box.textContent = timeText(Math.floor((Date.now() - started) / 1000));
    }, 1000);
  }

  function stopTimer() {
    if (voiceTick) clearInterval(voiceTick);
    voiceTick = 0;
  }

  function buildBars() {
    const host = voiceBox("[data-voice-bars]");
    clear(host);
    bars = [];
    for (let index = 0; index < VOICE_BARS; index += 1) {
      const bar = document.createElement("span");
      bar.style.backgroundPosition = `${-(index * VOICE_STEP)}px 0`;
      bar.style.height = `${VOICE_MIN}px`;
      host.appendChild(bar);
      bars.push(bar);
    }
  }

  /* Громкость с микрофона: RMS по времени, без спектра. */
  function meterLevel() {
    if (!meterAnalyser || !meterData) return 0;
    meterAnalyser.getByteTimeDomainData(meterData);
    let sum = 0;
    for (let index = 0; index < meterData.length; index += 1) {
      const value = (meterData[index] - 128) / 128;
      sum += value * value;
    }
    const rms = Math.sqrt(sum / meterData.length);
    return Math.min(1, rms * 4.5);
  }

  /* Атака быстрая, спад медленный: всплеск речи виден, тишина не дрожит. */
  function smoothLevel(target) {
    const step = target > meterValue ? 0.45 : 0.12;
    meterValue += (target - meterValue) * step;
    return meterValue;
  }

  function drawBars(now) {
    const time = now / 1000;
    const live = meterAnalyser !== null;
    const level = live
      ? VOICE_FLOOR + (1 - VOICE_FLOOR) * smoothLevel(meterLevel())
      : 0;
    for (let index = 0; index < bars.length; index += 1) {
      const bar = bars[index];
      let wave;
      if (live) {
        // Речь идёт в середину диапазона: центр громче краёв.
        const middle = 1 - Math.abs(index - (bars.length - 1) / 2)
          / ((bars.length - 1) / 2);
        const shake = 0.82 + 0.18 * Math.sin(time * 9 + index * 0.9);
        wave = Math.max(0, Math.min(1, level * (0.45 + 0.55 * middle) * shake));
      } else {
        // Микрофона нет: панель всё равно дышит, чтобы было видно запись.
        const phase = index * 0.37;
        wave = Math.min(1, Math.max(0, 0.55
          + 0.28 * Math.sin(time * 2.3 + phase)
          + 0.12 * Math.sin(time * 4.1 + phase * 1.7)
          + 0.05 * Math.sin(time * 7.7 + phase * 0.6)));
      }
      bar.style.height =
        `${Math.round(VOICE_MIN + (VOICE_MAX - VOICE_MIN) * wave)}px`;
    }
    voiceFrame = requestAnimationFrame(drawBars);
  }

  function startBars() {
    if (!bars.length) buildBars();
    if (!voiceFrame) voiceFrame = requestAnimationFrame(drawBars);
  }

  function stopBars() {
    if (voiceFrame) cancelAnimationFrame(voiceFrame);
    voiceFrame = 0;
  }

  /* Доступ к микрофону: браузер может отказать, тогда полоски остаются синусом. */
  async function startMeter(id) {
    const media = navigator.mediaDevices;
    if (!media || !media.getUserMedia) return;
    let stream = null;
    try {
      stream = await media.getUserMedia({ audio: true });
    } catch (error) {
      return;
    }
    // Запись могла закончиться, пока браузер спрашивал про микрофон.
    if (id !== voiceId) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    let context = null;
    try {
      context = new Context();
      const analyser = context.createAnalyser();
      analyser.fftSize = 1024;
      context.createMediaStreamSource(stream).connect(analyser);
      if (id !== voiceId) {
        context.close();
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      meterStream = stream;
      meterContext = context;
      meterAnalyser = analyser;
      meterData = new Uint8Array(analyser.fftSize);
      meterValue = 0;
    } catch (error) {
      if (context) context.close().catch(() => {});
      stream.getTracks().forEach((track) => track.stop());
    }
  }

  function stopMeter() {
    meterAnalyser = null;
    meterData = null;
    meterValue = 0;
    if (meterContext) {
      meterContext.close().catch(() => {});
      meterContext = null;
    }
    if (meterStream) {
      meterStream.getTracks().forEach((track) => track.stop());
      meterStream = null;
    }
  }

  function renderResult() {
    const box = voiceBox("[data-voice-text]");
    clear(box);
    const main = el(`<div class="voice-main"></div>`);
    main.append(document.createTextNode(transcript));
    box.appendChild(main);
    if (interim) {
      const ghost = el(`<div class="voice-interim"></div>`);
      ghost.append(document.createTextNode(interim));
      box.appendChild(ghost);
    }
    box.scrollTop = box.scrollHeight;
  }

  function voiceText() {
    return `${transcript} ${interim}`.replace(/\s+/g, " ").trim();
  }

  function speechMessage(code) {
    if (code === "audio-capture") return "Микрофон не найден. Проверьте микрофон в системе.";
    if (code === "network") return "Нет связи со службой распознавания. Проверьте интернет.";
    return "Не получилось распознать речь в браузере.";
  }

  function dropSpeech() {
    if (!recognition) return;
    const item = recognition;
    recognition = null;
    item.onresult = null;
    item.onerror = null;
    item.onend = null;
    try {
      item.abort();
    } catch (error) {
      /* Браузер уже закрыл распознавание. */
    }
  }

  function releaseStream() {
    if (!voiceStream) return;
    voiceStream.getTracks().forEach((track) => track.stop());
    voiceStream = null;
  }

  function startSpeech(Speech, id) {
    voiceStart = Date.now();
    let item;
    try {
      item = new Speech();
    } catch (error) {
      startMedia(id);
      return;
    }
    recognition = item;
    item.lang = "ru-RU";
    item.interimResults = true;
    item.onresult = (event) => {
      if (id !== voiceId) return;
      let ghost = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const piece = event.results[index];
        if (piece.isFinal) {
          transcript = `${transcript} ${piece[0].transcript}`.trim();
        } else {
          ghost += piece[0].transcript;
        }
      }
      interim = ghost.trim();
      renderResult();
      if (voiceMode !== "off") showVoice(voiceMode);
    };
    item.onerror = (event) => {
      if (id !== voiceId) return;
      const code = String((event && event.error) || "");
      if (code === "aborted") return;
      dropSpeech();
      if (voiceMode === "off") return;
      // Панель остаётся открытой в режиме записи: человек говорит снова,
      // жмёт «Стоп» или набирает текст с клавиатуры.
      showVoice("recording");
      startBars();
      // Служба распознавания браузера недоступна (нет интернета, нет прав,
      // WebView2 без службы): переходим на запись звука с распознаванием
      // на сервере. Панель остаётся в режиме записи.
      const fallback = code === "not-allowed" || code === "service-not-allowed"
        || code === "network" || code === "audio-capture"
        || code === "language-not-supported";
      if (fallback) {
        const media = navigator.mediaDevices;
        if (media && media.getUserMedia && typeof MediaRecorder !== "undefined") {
          info("Браузер не распознаёт речь. Записываю голос и отправлю на "
            + "распознавание: нажмите «Стоп», когда договорите.");
          startMedia(id);
          return;
        }
        // Записать тоже нельзя: закрываем панель, пользователь набирает текст.
        cancelVoice();
        showError(new Error(speechMessage(code)), {
          step: "микрофон",
          hint: "Наберите текст с клавиатуры и отправьте.",
        });
        return;
      }
      if (code === "no-speech") {
        toast(NO_SPEECH_TEXT, "error");
        return;
      }
      showError(new Error(speechMessage(code)), {
        step: "микрофон",
        hint: "Введите текст с клавиатуры и повторите.",
      });
    };
    item.onend = () => {
      if (id !== voiceId) return;
      const stopped = voiceStopping || voiceMode !== "recording";
      // Слушаем дальше, только если распознавание прожило больше двух секунд:
      // иначе браузер закрывает его сразу и получился бы цикл перезапусков.
      const alive = Date.now() - voiceStart > 2000;
      recognition = null;
      if (stopped || !alive) {
        finishVoice(id);
        return;
      }
      // Распознавание закрылось само (тишина, сбой сети): слушаем дальше.
      startSpeech(item.constructor, id);
    };
    try {
      item.start();
    } catch (error) {
      dropSpeech();
      startMedia(id);
    }
  }

  function startMedia(id) {
    const media = navigator.mediaDevices;
    if (!media || !media.getUserMedia || typeof MediaRecorder === "undefined") {
      // Без микрофона панель остаётся открытой: текст можно набрать с клавиатуры.
      if (voiceMode !== "off") showVoice("recording");
      startBars();
      info("Браузер не отдаёт микрофон. Запись идёт без звука: "
        + "наберите текст с клавиатуры или нажмите «Отмена». "
        + "Голос работает в браузере: " + browserUrl() + " (кнопка «Открыть в браузере» на экране «Диагностика»).");
      return;
    }
    media.getUserMedia({ audio: true }).then((stream) => {
      if (id !== voiceId) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      voiceStream = stream;
      const kinds = ["audio/webm", "audio/ogg", "audio/mp4"];
      const kind = kinds.find((item) => MediaRecorder.isTypeSupported(item)) || "";
      try {
        recorder = kind
          ? new MediaRecorder(stream, { mimeType: kind })
          : new MediaRecorder(stream);
      } catch (error) {
        releaseStream();
        if (voiceMode !== "off") showVoice("recording");
        startBars();
        showError(error, {
          step: "микрофон",
          hint: "Введите текст с клавиатуры.",
        });
        return;
      }
      recordChunks = [];
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) recordChunks.push(event.data);
      };
      recorder.onstop = () => sendAudio(id);
      recorder.start();
    }).catch(() => {
      if (id !== voiceId) return;
      // Нет доступа к микрофону: панель продолжает жить на синусе.
      if (voiceMode !== "off") showVoice("recording");
      startBars();
      info("Микрофон недоступен. Запись идёт без звука: разрешите доступ "
        + "к микрофону и нажмите микрофон снова или введите текст с клавиатуры. "
        + "Голос работает в браузере: " + browserUrl() + ".");
    });
  }

  async function sendAudio(id) {
    const kind = (recorder && recorder.mimeType) || "audio/webm";
    const blob = new Blob(recordChunks, { type: kind });
    recordChunks = [];
    releaseStream();
    recorder = null;
    if (id !== voiceId || !blob.size) {
      if (id === voiceId) {
        showVoice("recording");
        startBars();
        startTimer();
        toast("Запись не получилась. Нажмите «Стоп» ещё раз.", "warn");
      }
      return;
    }
    showVoice("thinking");
    const form = new FormData();
    form.append("file", blob, `voice.${kind.split("/")[1] || "webm"}`);
    try {
      const answer = await upload("/api/transcribe", form);
      if (id !== voiceId) return;
      transcript = String((answer && answer.text) || "").trim();
      interim = "";
      renderResult();
      if (!transcript) {
        showVoice("recording");
        startBars();
        startTimer();
        toast(NO_SPEECH_TEXT, "error");
        return;
      }
      showVoice("result");
    } catch (error) {
      if (id !== voiceId) return;
      showVoice("recording");
      startBars();
      showError(error, {
        step: "распознавание речи",
        hint: "Скажите фразу короче или введите текст с клавиатуры.",
      });
    }
  }

  function finishVoice(id) {
    if (id !== voiceId || voiceFinishId === id) return;
    voiceFinishId = id;
    stopBars();
    stopTimer();
    if (voiceGuard) clearTimeout(voiceGuard);
    voiceGuard = 0;
    voiceStopping = false;
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    const text = voiceText();
    voiceFinishId = 0;
    if (!text) {
      // Запись ещё идёт: слушаем дальше до «Стоп».
      if (recognition || recorder) {
        showVoice("recording");
        startBars();
        startTimer();
        toast(NO_SPEECH_TEXT, "error");
        return;
      }
      // Ничего не записывается: панель закрывается, иначе кнопки залипают.
      cancelVoice();
      toast(NO_SPEECH_TEXT, "error");
      return;
    }
    showVoice("result");
  }

  function cancelVoice() {
    voiceId += 1;
    voiceStopping = false;
    dropSpeech();
    if (recorder && recorder.state === "recording") {
      recorder.onstop = null;
      recorder.stop();
    }
    releaseStream();
    recorder = null;
    recordChunks = [];
    transcript = "";
    interim = "";
    if (voiceGuard) clearTimeout(voiceGuard);
    voiceGuard = 0;
    hideVoice();
    closeSuggest();
  }

  micButton.onclick = () => {
    if (!voicePanel.hidden) {
      cancelVoice();
      return;
    }
    voiceId += 1;
    const id = voiceId;
    voiceStopping = false;
    transcript = "";
    interim = "";
    buildBars();
    renderResult();
    showVoice("recording");
    startTimer();
    startBars();
    // Полоски сразу идут по синусу, а как откроют микрофон, переходят на громкость.
    startMeter(id);
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (Speech) {
      startSpeech(Speech, id);
      return;
    }
    startMedia(id);
  };

  voiceBox("[data-voice-stop]").onclick = () => {
    const id = voiceId;
    voiceStopping = true;
    stopTimer();
    stopBars();
    if (recognition) {
      recognition.stop();
      voiceGuard = setTimeout(() => finishVoice(id), 2500);
      return;
    }
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    finishVoice(id);
  };

  voiceBox("[data-voice-cancel]").onclick = () => cancelVoice();
  voiceBox("[data-voice-drop]").onclick = () => cancelVoice();

  voiceBox("[data-voice-send]").onclick = () => {
    const text = voiceText();
    cancelVoice();
    applyValue(text);
  };

  function applyValue(value) {
    area.value = value;
    autoGrow();
    area.focus();
  }

  return {
    node,
    value: () => area.value,
    set: applyValue,
    setStreaming: (running) => {
      // Пока идёт поток вместо «Отправить» показываем «Остановить».
      const send = qs(node, "[data-send]");
      const stop = qs(node, "[data-stop]");
      if (stop) stop.hidden = !running;
      if (send) send.hidden = running;
    },
    focus: () => area.focus(),
    attachments: () => attached.slice(),
    clearAttachments,
  };
}

export { post };
```

## File: tars/server/static/js/chat_stream.js
```javascript
/* Поток событий чата: разбор SSE и передача шагов в интерфейс. */

import { post } from "./api.js";
import { addLiveLine, errorNode,
  thinkBlock, messageNode } from "./chat_cards.js";
import { plainText, richText } from "./text.js";

function parseFrame(frame) {
  const lines = frame.split("\n");
  let payload = "";
  for (const line of lines) {
    if (line.startsWith("data:")) {
      payload += line.slice(5).trim();
    }
  }
  if (!payload) return null;
  try {
    return JSON.parse(payload);
  } catch (error) {
    return null;
  }
}

export function createStream({ host, state, onDone, onError, artifacts, handlers,
  seenText, setBusy, onUsage, onModel, onDepth }) {
  let controller = null;
  let follow = null;
  let buffer = "";
  let answer = "";
  let live = null;
  let think = null;
  // Живой пузырь ответа: текст дописывается по ходу потока одним узлом.
  let streamNode = null;
  // Append-only куски живого текста и размышлений: один текстовый узел
  // растёт через appendData, а не пересобирается на каждый токен.
  let streamTextNode = null;
  let thinkTextNode = null;
  let streamTimer = null;
  let scrollQueued = false;
  // Тексты ответов, которые уже лежат в истории чата: по ним помечаем повтор.
  const shown = seenText || new Set();
  // Чат, в котором начали ход, и признак «события идут из журнала»: после
  // перехода в другой чат события чужого хода не рисуем, иначе ответ одного
  // чата появляется в чужом. Журнал забирает attach(), когда чат открыт.
  let runChatId = null;
  let replay = false;

  function ensureLive() {
    if (live && live.isConnected) return live;
    return ensureBlock("Шаги агента", "live");
  }

  // Одна тихая строка «Шаги агента: N»: число строк внутри свода.
  function refreshLiveSummary() {
    if (!live) return;
    const summary = live.querySelector("summary");
    const lines = live.querySelector(".lines");
    if (!summary || !lines) return;
    const count = lines.querySelectorAll(".line").length;
    summary.textContent = `Шаги агента: ${count}`;
  }

  function ensureBlock(title, kind) {
    // Узел мог уйти с экрана: чат перерисовался, пока шёл ход. Дописывать в
    // отцепленный узел нельзя — текст там не виден, поэтому рисуем заново.
    if (kind === "live" && live && live.isConnected) return live;
    if (kind === "think" && think && think.isConnected) return think;
    const node = document.createElement("details");
    node.className = `msg ${kind}`;
    const summary = document.createElement("summary");
    summary.textContent = title;
    const lines = document.createElement("div");
    lines.className = kind === "think" ? "content" : "lines";
    node.appendChild(summary);
    node.appendChild(lines);
    // Размышления идут раньше шагов: агент сначала думает, потом действует.
    if (kind === "think" && live && live.isConnected) {
      host.insertBefore(node, live);
    } else {
      host.appendChild(node);
    }
    // Свод шагов свёрнут: пользователь раскрывает его сам.
    if (kind === "live") {
      live = node;
      node.removeAttribute("open");
      summary.textContent = `${title}: 0`;
    } else {
      think = node;
    }
    return node;
  }

function step(event) {
    const block = ensureLive();
    addLiveLine(block, `Шаг ${event.step} · ${
      event.mode === "advise" ? "Советуй" : "Сделай"}`);
    refreshLiveSummary();
  }

  // Последняя нарисованная строка свода: с ней сверяем дубликаты вызовов.
  function lastLine(block) {
    const host = block.querySelector(".lines");
    if (!host) return "";
    const items = host.querySelectorAll(".line");
    return items.length ? items[items.length - 1].textContent : "";
  }

  function tool(event) {
    const block = ensureLive();
    const args = event.args ? Object.keys(event.args).join(", ") : "";
    const line = `Инструмент ${event.name}` +
      `${args ? ` (${args})` : ""} · ${event.status || "готово"}`;
    // Одинаковый упавший вызов показываем одной строкой: повтор с тем же
    // инструментом, аргументами и статусом ошибки второй строки не даёт.
    if ((event.status || "") === "error" && lastLine(block) === line) return;
    addLiveLine(block, line, "tool");
    // Вывод инструмента — отдельной строкой свода: видно, что вернула программа.
    const output = String(event.output || "").trim();
if (output) {
      const short = output.length > 400 ? `${output.slice(0, 400)}…` : output;
      addLiveLine(block, short.split("\n").slice(0, 4).join(" "), "out");
    }
    refreshLiveSummary();
  }

  // Поток размышлений: блок «Размышления агента» растёт по ходу ответа.
  function reasoningStream(event) {
    const piece = String(event.text || "");
    if (!piece) return;
    const block = ensureBlock("Размышления агента", "think");
    const content = block.querySelector(".content");
    if (content) {
      if (!thinkTextNode || thinkTextNode.parentNode !== content) {
        thinkTextNode = document.createTextNode(piece);
        content.appendChild(thinkTextNode);
      } else {
        thinkTextNode.appendData(piece);
      }
    }
    scroll();
  }

// Сессия сжалась сама: тихая строка, ход продолжается без вопросов.
  function compact(event) {
    const line = event.text ||
      `Сессия сжата сама: было ${event.before || 0}, стало ${event.after || 0}.`;
    addLiveLine(ensureLive(), line, "compact");
    refreshLiveSummary();
  }

  function reasoning(event) {
    const block = ensureBlock("Размышления агента", "think");
    const content = block.querySelector(".content");
    thinkTextNode = null;
    if (content) content.replaceChildren(richText(event.text || ""));
  }

// Вопрос агенту: без карточки. Агент обычным сообщением спрашивает
  // и перечисляет варианты, следующее сообщение человека уходит ответом хода.
  let waitingQuestion = false;
  let waitingModel = false;
  function question(event) {
    detachFollow();
    const model = event.action === "model";
    const options = (event.options || [])
      .map((item) => item.label || item.value || "")
      .filter(Boolean);
    const optsText = options.length ? `\nВарианты: ${options.join(", ")}.` : "";
    host.appendChild(messageNode("assistant",
      `${event.question || "Что нужно?"}` + optsText +
      " Напишите вариант следующим сообщением в чат.", "ТАРС"));
    if (model) {
      waitingModel = true;
    } else {
      waitingQuestion = true;
    }
    scroll();
  }

  async function answerQuestion(value) {
    waitingQuestion = false;
    await post("/api/chat/answer", {
      chat_id: state.chatId,
      value: String(value || ""),
      kind: "question",
    });
    attach();
  }

  async function answerModel(value) {
    waitingModel = false;
    const modelId = String(value || "").trim();
    await post("/api/models/select", { model_id: modelId });
    if (onModel) onModel(modelId);
  }

// Ключ доступа: без карточки. Агент обычным сообщением просит
  // значение, а следующее сообщение человека уходит ответом хода.
  let waitingSecret = false;
  function secret(event) {
    detachFollow();
    waitingSecret = true;
    const reason = event.reason || event.question ||
      "Вставьте ключ: он сохранится в зашифрованном виде.";
    host.appendChild(messageNode("assistant",
      `Нужен ключ доступа (${event.secret || "ключ"}). ${reason} ` +
      "Напишите значение следующим сообщением в чат.", "ТАРС"));
    scroll();
  }

  async function answerSecret(value) {
    waitingSecret = false;
    await post("/api/chat/answer", {
      chat_id: state.chatId,
      value: String(value || ""),
      kind: "secret",
    });
    attach();
  }

  function message(event) {
    cancelStreamFlush();
    answer = "";
    if (event.reasoning) {
      reasoning({ text: event.reasoning });
    }
    const body = event.content || "";
    // Поток уже показывал текст и пузырь ещё на экране: дополняем тот же
    // узел, второй не рисуем. Узел ушёл с экрана — рисуем сообщение заново.
    const bubble = streamNode && streamNode.isConnected ? streamNode : null;
    streamNode = null;
    if (bubble) {
      const content = bubble.querySelector(".content");
      // Ссылки в финальном тексте тоже кликабельны: разбираем адреса на ходу.
      if (content) content.replaceChildren(richText(body));
      return;
    }
    appendAnswer(body);
  }

  /* Ответ хода: показываем всегда. Одинаковый текст в истории или повторный
     ответ события не повод скрывать сообщение — такое сообщение помечаем
     как повтор, но не удаляем и не скрываем. */
  function appendAnswer(body) {
    const clean = plainText(body);
    const seenBefore = shown.has(clean) ||
      [...host.querySelectorAll(".msg.agent .content")]
        .some((node) => node.textContent === clean);
    shown.add(clean);
    host.appendChild(messageNode("assistant", body,
      seenBefore ? "ТАРС · повтор" : "ТАРС"));
  }

  function cancelStreamFlush() {
    if (streamTimer) {
      clearTimeout(streamTimer);
      streamTimer = null;
    }
    streamTextNode = null;
  }

  // Живой текст растёт одним текстовым узлом; richText со ссылками
  // пересобирается не на каждый токен, а раз в 100 мс по таймеру ниже.
  // Полная пересборка на каждый чанк давала квадратичный рост работы.
  function flushStreamRich() {
    streamTimer = null;
    streamTextNode = null;
    if (!streamNode || !streamNode.isConnected) return;
    const content = streamNode.querySelector(".content");
    if (content) content.replaceChildren(richText(answer));
  }

  function updateStream(piece) {
    // Пузырь ушёл с экрана (чат перерисовался): текст ответа собираем заново,
    // иначе он дописывается в узел, которого не видно.
    let created = false;
    if (!streamNode || !streamNode.isConnected) {
      streamTextNode = null;
      streamNode = messageNode("assistant", "", "ТАРС");
      host.appendChild(streamNode);
      created = true;
    }
    const content = streamNode.querySelector(".content");
    if (content) {
      const text = piece !== undefined ? piece : "";
      if (!streamTextNode || streamTextNode.parentNode !== content) {
        // Новый пузырь: одним узлом кладём весь накопленный текст сразу,
        // иначе первый кусок продублируется поверх созданного пузыря.
        streamTextNode = document.createTextNode(created ? answer : text);
        content.appendChild(streamTextNode);
      } else if (text) {
        streamTextNode.appendData(text);
      }
      if (!streamTimer) {
        streamTimer = setTimeout(flushStreamRich, 100);
      }
    }
    scroll();
  }

  function scroll() {
    // Прокрутка на каждый чанк дёргает layout: не чаще одного кадра.
    if (scrollQueued) return;
    scrollQueued = true;
    const run = () => {
      scrollQueued = false;
      const box = host.closest(".messages") || host;
      box.scrollTop = box.scrollHeight;
    };
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(run);
    } else {
      setTimeout(run, 50);
    }
  }

  function finish() {
    controller = null;
    replay = false;
    detachFollow();
    if (streamTimer) {
      clearTimeout(streamTimer);
      streamTimer = null;
      flushStreamRich();
    }
    if (onDone) onDone();
  }

  // Возврат на экран чата: снимаем шаги идущего хода с журнала сервера.
  function detachFollow() {
    if (follow) {
      follow.abort();
      follow = null;
    }
  }

  /* Нарисованный ход убираем с экрана: журнал переигрываем с начала, иначе
     шаги и текст ответа дублируются. */
  function resetRunView() {
    cancelStreamFlush();
    thinkTextNode = null;
    if (streamNode && streamNode.isConnected) streamNode.remove();
    if (live && live.isConnected) live.remove();
    if (think && think.isConnected) think.remove();
    streamNode = null;
    live = null;
    think = null;
    answer = "";
  }

  /* Связь оборвалась посреди хода: на сервере агент работает дальше, поэтому
     ответ забираем из журнала. Без этого конец сообщения не появится вовсе.
     Возвращает true, если журнал забрали, и false, если ход уже кончился. */
  async function recover() {
    let active = false;
    try {
      const token = localStorage.getItem("tars_token") || "";
      const response = await fetch(
        `/api/chat/runs?chat_id=${state.chatId}`, {
          headers: { "X-TARS-Token": token },
          credentials: "same-origin",
        });
      active = Boolean((await response.json()).active);
    } catch (error) {
      active = false;
    }
    if (!active) return false;
    resetRunView();
    if (setBusy) setBusy(true);
    await attach();
    return true;
  }

  async function attach() {
    detachFollow();
    replay = true;
    // Узел ответа и свод шагов могли уйти с экрана вместе с прошлым чатом:
    // сбрасываем их, иначе журнал хода дописывается в невидимые узлы.
    if (!streamNode || !streamNode.isConnected) {
      streamNode = null;
      answer = "";
    }
    live = live && live.isConnected ? live : null;
    think = think && think.isConnected ? think : null;
    let status = { active: false, done: true };
    try {
      const token = localStorage.getItem("tars_token") || "";
      const response = await fetch(
        `/api/chat/runs?chat_id=${state.chatId}`, {
          headers: { "X-TARS-Token": token },
          credentials: "same-origin",
        });
      status = await response.json();
    } catch (error) {
      return false;
    }
    if (!status.active) {
      replay = false;
      return false;
    }
    // Поле ввода в режиме «агент работает»: доступна только кнопка «Стоп».
    if (setBusy) setBusy(true);
    controller = null;
    follow = new AbortController();
    try {
      const token = localStorage.getItem("tars_token") || "";
      const response = await fetch(
        `/api/chat/events?chat_id=${state.chatId}`, {
          headers: { "X-TARS-Token": token },
          credentials: "same-origin",
          signal: follow.signal,
        });
      if (!response.ok || !response.body) {
        finish();
        return true;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop();
        for (const frame of frames) {
          const event = parseFrame(frame);
          if (!event) continue;
          if (event.type === "done") {
            detachFollow();
            await artifacts();
            finish();
            return true;
          }
          handle(event);
        }
      }
      await artifacts();
      finish();
    } catch (error) {
      if (error.name !== "AbortError") finish();
    }
    return true;
  }

async function read(path, payload) {
    const token = localStorage.getItem("tars_token") || "";
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-TARS-Token": token,
      },
      body: payload,
      signal: controller.signal,
      credentials: "same-origin",
    });
    if (!response.ok || !response.body) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.message || "Программа не смогла ответить.");
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop();
      for (const frame of frames) {
        const event = parseFrame(frame);
        if (!event) continue;
        handle(event);
      }
    }
    await artifacts();
    finish();
  }

  function handle(event) {
    // Ушли в другой чат посреди хода: события чужого хода не рисуем.
    if (!replay && runChatId !== null && state.chatId !== runChatId) return;
    switch (event.type) {
      case "step": step(event); break;
      case "tool": tool(event); break;
case "compact": compact(event); break;
      case "reasoning_full": reasoning(event); break;
      case "delta": answer += event.text || ""; updateStream(event.text || ""); break;
      case "reasoning": reasoningStream(event); break;
case "question": question(event); break;
      case "secret": secret(event); break;
      case "waiting": host.appendChild(messageNode("assistant",
        "Жду вашего ответа.", "ТАРС")); break;
      case "message": message(event); break;
      // Глубина размышлений хода: {"depth": "deep", "reason": "...",
      // "auto": true}. Подпись в панели управления обновляется сразу.
      case "depth": if (onDepth) onDepth(event); break;
      // Токены хода: индикатор контекста обновляется сразу, без запроса к базе.
      case "usage": if (onUsage) onUsage(event); break;
      case "rule": addLiveLine(ensureLive(), event.text); refreshLiveSummary(); break;
      case "error": host.appendChild(errorNode(event.message)); break;
      default: break;
    }
    scroll();
  }

  return {
    start(text, payload = {}) {
      controller = new AbortController();
      cancelStreamFlush();
      thinkTextNode = null;
      answer = "";
      streamNode = null;
      runChatId = state.chatId;
      replay = false;
      const body = JSON.stringify({ chat_id: state.chatId, text, ...payload });
      read("/api/chat/stream", body).catch((error) => {
        if (error.name === "AbortError") {
          finish();
          return;
        }
        // Поток оборвался: на сервере ход живёт дальше, поэтому ответ
        // забираем из журнала. Ошибку показываем, только если ход кончился.
        recover().then((recovered) => {
          if (recovered) return;
          if (onError) onError(error);
          host.appendChild(errorNode(
            error.message || "Не получилось получить ответ."));
          finish();
        }).catch(() => finish());
      });
    },
    stop() {
      if (controller) controller.abort();
      detachFollow();
    },
attach,
    shown,
    get waitingSecret() { return waitingSecret; },
    get waitingQuestion() { return waitingQuestion; },
    get waitingModel() { return waitingModel; },
    answerSecret,
    answerQuestion,
    answerModel,
  };
}

export { post };
```

## File: tars/server/static/js/chat.js
```javascript
/* Экран чата: режимы, модель, сообщения, поток шагов, файлы ответа. */

import { get, post, put, upload, del } from "./api.js";
import { el, qs, clear, showError, info, modal, text, closeModal } from "./ui.js";
import { icon } from "./icons.js";
import { createComposer } from "./chat_input.js";
import { createStream } from "./chat_stream.js";
import { addLiveLine, artifactCards, artifactNode, errorNode, liveBlock, messageNode, thinkBlock } from "./chat_cards.js";
import { plainText, richText } from "./text.js";
import { save_markdown } from "./export_md.js";

const SEEN = new Set();
const HISTORY = new Set();
// Поток текущего экрана: им подхватываются шаги хода, начатого до ухода.
let liveStream = null;

// Уход с экрана чата: транспорт потока гасим сразу. Иначе соединения SSE
// остаются открытыми от прошлого экрана, копятся, и браузер перестаёт
// пропускать обычные запросы: вкладки не переключаются, экран пустой.
// Ход на сервере при этом продолжается, ответ подхватит attach().
function stopLiveStream() {
  if (!liveStream) return;
  const stream = liveStream;
  liveStream = null;
  stream.stop();
}
window.addEventListener("tars:leave-chat", stopLiveStream);
// Экран чата: номер открытого чата нужен индикатору контекста.
let currentState = null;
// Повторный ответ: узел сообщений, поле ввода и признак идущего потока.
let messagesHost = null;
let composerRef = null;
let regenerateBusy = false;

function attachmentNames(item) {
  if (!item.attachments) return [];
  try {
    const parsed = JSON.parse(item.attachments);
    return Array.isArray(parsed) ? parsed.filter((name) => typeof name === "string") : [];
  } catch (error) {
    return [];
  }
}

async function loadChats() {
  const data = await get("/api/chats");
  return data.chats || [];
}

/* Кэш моделей: список приходит из настроек, при сбое остаётся поле ввода. */
async function loadModelList() {
  try {
    const data = await get("/api/models");
    return data.models || [];
  } catch (error) {
    return [];
  }
}

async function loadCommands() {
  try {
    const data = await get("/api/commands");
    return data.commands || [];
  } catch (error) {
    return [];
  }
}

function fillModelControl(node, models, current) {
  if (node.tagName === "SELECT") {
    clear(node);
    const ids = new Set(models.map((item) => item.model_id).filter(Boolean));
    if (current && !ids.has(current)) {
      const option = document.createElement("option");
      option.value = current;
      option.textContent = current;
      node.appendChild(option);
    }
    for (const item of models) {
      if (!item.model_id) continue;
      const option = document.createElement("option");
      option.value = item.model_id;
      option.textContent = item.name || item.model_id;
      node.appendChild(option);
    }
    if (current) node.value = current;
  } else {
    node.value = current || "";
  }
}

/* Примеры запросов: chip — подпись кнопки, text — фраза в поле ввода. */
const EXAMPLE_PROMPTS = [
  { chip: "Составь смету", text: "Составь смету" },
  { chip: "Найди закупки", text: "Найди закупки" },
  { chip: "Разбери договор", text: "Разбери договор" },
  { chip: "Сделай коммерческое предложение", text: "Сделай коммерческое предложение" },
  { chip: "Что осталось на складе", text: "Что осталось на складе" },
  { chip: "Проверь почту", text: "Проверь почту" },
  { chip: "Диктовать акт", text: "Диктуй акт: я запишу словами, программа оформит документ" },
  { chip: "Добавь сотрудника из фото паспорта", text: "Добавь сотрудника из фото паспорта" },
];

function hasMessages(host) {
  return !!host.querySelector(".msg");
}

function removeEmptyState(host) {
  const node = host.querySelector(".empty-state");
  if (node) node.remove();
}

/* Пустой чат: заголовок, примеры запросов и подсказка про вложения. */
function renderEmptyState(host, composer) {
  removeEmptyState(host);
  const node = el(`
    <div class="empty-state">
      <h2 class="empty-title">С чем помогу?</h2>
      <div class="empty-chips" role="list">
        ${EXAMPLE_PROMPTS.map(() =>
          `<button class="empty-chip" type="button" role="listitem"></button>`).join("")}
      </div>
      <p class="empty-hint">Можно прикрепить фото или файл — разберу</p>
    </div>`);
  const chips = [...node.querySelectorAll(".empty-chip")];
  chips.forEach((chip, index) => {
    const item = EXAMPLE_PROMPTS[index];
    chip.append(text(item.chip));
    chip.onclick = () => {
      if (composer) composer.set(item.text);
    };
  });
  host.appendChild(node);
}

function removeRegenerate(host) {
  const node = host.querySelector(".regen");
  if (node) node.remove();
}

/* Кнопка «Ответить заново» стоит только под последним ответом агента. */
function renderRegenerate(host) {
  removeRegenerate(host);
  if (!host || regenerateBusy) return;
  const nodes = host.querySelectorAll(".msg.agent");
  const last = nodes[nodes.length - 1];
  if (!last) return;
  const row = el(`<div class="regen"><button type="button">` +
    `${icon("refresh", "icon")}<span>Ответить заново</span></button></div>`);
  row.querySelector("button").onclick = () => regenerate();
  last.appendChild(row);
}

/* Вложения прошлого запроса лежат на диске: забираем байты и шлём заново. */
async function attachmentFiles(chatId, names) {
  const files = [];
  for (const name of names) {
    const response = await fetch(
      `/api/chats/${chatId}/uploads/${encodeURIComponent(name)}`,
      { credentials: "same-origin" });
    if (!response.ok) {
      throw new Error(`Вложение «${name}» не получилось забрать с диска.`);
    }
    const blob = await response.blob();
    files.push(new File([blob], name));
  }
  return files;
}

/* Общий путь отправки: запрос из поля ввода и «Ответить заново». */
async function sendMessage(text, files, names) {
  const host = messagesHost;
  const composer = composerRef;
  if (!host || !composer || !liveStream) return;
  // Агент ждёт ключ обычным сообщением: следующее сообщение уходит
  // ответом хода и не печатается в ленте открытым текстом.
  if (liveStream.waitingSecret && String(text || "").trim()) {
    try {
      await liveStream.answerSecret(text);
    } catch (error) {
      showError(error, { step: "ключ доступа" });
    }
    return;
  }
removeEmptyState(host);
  host.appendChild(messageNode("user", text, "",
    names || (files || []).map((file) => file.name)));
  // Агент спросил вопросом или выбором модели: следующее сообщение
  // уходит ответом хода, а не новым запросом.
  if (liveStream.waitingQuestion && String(text || "").trim()) {
    try {
      await liveStream.answerQuestion(text);
    } catch (error) {
      showError(error, { step: "ответ агенту" });
    }
    return;
  }
  if (liveStream.waitingModel && String(text || "").trim()) {
    try {
      await liveStream.answerModel(text);
      info("Модель выбрана.");
    } catch (error) {
      showError(error, { step: "модель" });
    }
    return;
  }
  // Явная просьба показать файлы: снимаем метки виденных, чтобы карточки
  // снова появились в конце этого хода, и добавляем карточки файлов из
  // общего списка (вкладка «Файлы»), созданных в других чатах. Копий
  // при этом не плодим: карточка ведёт на тот же самый файл.
  // Без такой просьбы старые файлы под сообщениями не всплывают.
  const rawText = String(text || "");
  // Отрицание («не показывай», «пока не просят») показом не считается.
  const negated = /(не\s+(показ|скид|прис|прилож|суй|пихай|выдава|трогай)|пока\s+не\s+(покаж|скид|прис|прилож|суй|пихай|выдава|трогай|прош|скаж))/i.test(rawText);
  const wantsFiles = !negated && /(покаж|скинь|пришли|дай|приложи|поработай|нужн|открой|разбери|передел|перегенер|доработай|исправь|обнов)[^\n]{0,60}(файл|кп|коммерч|документ)|(файл|кп|коммерч|документ)[^\n]{0,60}(покаж|скинь|пришли|дай|приложи|поработай|нужн|открой|разбери|передел|перегенер|доработай|исправь|обнов)/i.test(rawText);
  if (wantsFiles && currentState && currentState.chatId) {
    try {
      const data = await get(`/api/artifacts?chat_id=${currentState.chatId}&limit=20`);
      for (const item of data.artifacts || []) SEEN.delete(item.id);
    } catch { /* метки снимем в следующий раз */ }
    try {
      const all = await get("/api/artifacts?limit=50");
      const needle = /коммерч|кп/i.test(String(text || "")) ? /коммерч|кп/i : null;
      for (const item of all.artifacts || []) {
        if (item.chat_id === currentState.chatId) continue;
        const hay = `${item.title || ""} ${item.file_name || ""}`;
        if (needle && !needle.test(hay)) continue;
        if (SEEN.has(item.id)) continue;
        host.appendChild(artifactNode(item, {}));
        SEEN.add(item.id);
      }
    } catch { /* общий список не обязателен для хода */ }
  }
  regenerateBusy = true;
  removeRegenerate(host);
  composer.setStreaming(true);
  await syncSettings(currentState);
  let paths = [];
  if (files && files.length) {
    try {
      const form = new FormData();
      for (const file of files) form.append("files", file);
      const saved = await upload("/api/chat/upload", form);
      paths = saved.files || [];
    } catch (error) {
      regenerateBusy = false;
      composer.setStreaming(false);
      renderRegenerate(host);
      host.appendChild(errorNode("Вложения не загрузились. Отправьте сообщение снова."));
      showError(error, { step: "вложения" });
      return;
    }
  }
  liveStream.start(text, { files: paths });
}

/* Повторный ответ: последний запрос из базы, прошлый ответ остаётся в чате. */
async function regenerate() {
  if (regenerateBusy || !currentState || !messagesHost) return;
  const chatId = currentState.chatId;
  let last = null;
  try {
    const data = await get(`/api/chats/${chatId}/messages`);
    const items = (data.messages || []).filter((item) => item.role === "user");
    last = items.length ? items[items.length - 1] : null;
  } catch (error) {
    showError(error, { step: "история чата" });
    return;
  }
  const text = String((last && last.content) || "").trim();
  if (!text) {
    info("В этом чате нет запроса, который можно повторить.");
    return;
  }
  const names = attachmentNames(last);
  let files = [];
  if (names.length) {
    try {
      files = await attachmentFiles(chatId, names);
    } catch (error) {
      showError(error, { step: "вложения" });
      return;
    }
  }
  info("Генерирую ответ заново.");
  await sendMessage(text, files, names);
}

async function ensureChat(state, select) {
  const chats = await loadChats();
  if (chats.length) {
    state.chatId = chats[0].id;
    if (select) fillSelect(chats, state.chatId);
    return chats;
  }
  const created = await post("/api/chats", {
    title: "Новый чат",
    ...(lastMode ? { mode: lastMode } : {}),
    ...(lastDepth ? { depth: lastDepth } : {}),
  });
  state.chatId = created.chat.id;
  if (select) fillSelect([created.chat], state.chatId);
  return [created.chat];
}

function fillSelect(chats, current) {
  const select = document.getElementById("chat-select");
  if (!select) return;
  clear(select);
  for (const chat of chats) {
    const option = document.createElement("option");
    option.value = String(chat.id);
    option.textContent = `Чат ${chat.id}: ${chat.title}`;
    if (chat.id === current) option.selected = true;
    select.appendChild(option);
  }
}

/* Название чата попадает в разметку: кавычки и угловые скобки обезвреживаем. */
function quoted(value) {
  return String(value)
    .replace(/\u0026/g, "\u0026amp;")
    .replace(/</g, "\u003clt;")
    .replace(/>/g, "\u003egt;")
    .replace(/"/g, "\u0022quot;");
}

/* Показывает свежий чат: если чатов не осталось, создаёт новый. */
async function freshChat(state, host, composer) {
  const list = await loadChats();
  if (!list.length) {
    const created = await post("/api/chats", {
    title: "Новый чат",
    ...(lastMode ? { mode: lastMode } : {}),
    ...(lastDepth ? { depth: lastDepth } : {}),
  });
    state.chatId = created.chat.id;
    fillSelect([created.chat], state.chatId);
    await openChat(host, composer, state.chatId);
    return;
  }
  state.chatId = list[0].id;
  fillSelect(list, state.chatId);
  await openChat(host, composer, state.chatId);
}

/* Окно управления чатом: переименование и удаление с подтверждением. */
async function manageChat(state, host, composer) {
  const chats = await loadChats();
  const current = chats.find((item) => item.id === state.chatId) || chats[0];
  if (!current) {
    info("Чатов нет. Нажмите «Новый чат», чтобы создать первый.");
    return;
  }
  const title = String(current.title || "Новый чат");
  const box = await modal(
    `Чат «${quoted(title)}»`,
    `<p class="muted">Удалить чат «${quoted(title)}»? Сообщения удалятся безвозвратно.</p>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const rename = el(`<button>${icon("edit", "icon")}Переименовать</button>`);
  rename.onclick = () => renameChat(state, host, composer, current);
  const remove = el(`<button class="danger">${icon("trash", "icon")}Удалить</button>`);
  remove.onclick = async () => {
    try {
      await del(`/api/chats/${current.id}`);
    } catch (error) {
      showError(error, { step: "чаты" });
      return;
    }
    closeModal();
    info("Чат удалён.");
    await freshChat(state, host, composer);
  };
  row.appendChild(rename);
  row.appendChild(remove);
  const download = el(`<button>${icon("download", "icon")}Скачать переписку (.md)</button>`);
  download.onclick = () => exportMarkdown(current);
  const downloadAll = el(`<button>${icon("download", "icon")}Скачать все чаты (.md)</button>`);
  downloadAll.onclick = () => exportMarkdown(null, true);
  row.appendChild(download);
  row.appendChild(downloadAll);
}

/* Скачивание переписки из окна управления чатом: один чат или все сразу. */
async function exportMarkdown(chat, all = false) {
  const title = String((chat && chat.title) || "Новый чат");
  const name = all ? "ТАРС — все чаты.md" : `ТАРС — ${title}.md`;
  const url = all ? "/api/chats/export.md" : `/api/chats/${chat.id}/export.md`;
  try {
    const answer = await save_markdown(name, url);
    info(answer && answer.path ? `Переписка сохранена: ${answer.path}`
      : `Переписка скачана: ${name}`);
  } catch (error) {
    showError(error, { step: "экспорт переписки" });
  }
}

/* Окно экспорта текущего чата: имя файла по умолчанию и кнопка «Скачать». */
async function exportChatModal(state, host, composer) {
  const chats = await loadChats();
  const current = chats.find((item) => item.id === state.chatId) || chats[0];
  if (!current) {
    info("Чатов нет. Скачивать нечего.");
    return;
  }
  const title = String(current.title || "Новый чат");
  const suggested = `ТАРС — ${title}.md`;
  const box = await modal(
    `Скачать переписку «${quoted(title)}»`,
    `<p class="muted">Файл Markdown сохранит переписку со всеми сообщениями, вызовами инструментов и вложениями.</p>
     <div class="field"><label for="export-name">Имя файла</label>
       <input id="export-name" value="${quoted(suggested)}"></div>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Скачать</button>`);
  save.onclick = async () => {
    const name = qs(box, "#export-name").value.trim() || suggested;
    save.disabled = true;
    try {
      const answer = await save_markdown(name, `/api/chats/${current.id}/export.md`);
      closeModal();
      info(answer && answer.path ? `Переписка сохранена: ${answer.path}`
        : `Переписка скачана: ${name}`);
    } catch (error) {
      save.disabled = false;
      showError(error, { step: "экспорт переписки" });
    }
  };
  row.appendChild(save);
}

async function renameChat(state, host, composer, current) {
  const box = await modal(
    `Название чата «${quoted(current.title || "Новый чат")}»`,
    `<div class="field"><label for="chat-title">Название чата</label>
       <input id="chat-title" value="${quoted(current.title || "Новый чат")}"></div>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Сохранить название</button>`);
  save.onclick = async () => {
    const title = qs(box, "#chat-title").value.trim();
    if (!title) {
      showError(new Error("Название чата пустое."), { step: "чаты" });
      return;
    }
    try {
      const answer = await put(`/api/chats/${current.id}`, { title });
      closeModal();
      info("Название чата сохранено.");
      const list = await loadChats();
      const saved = (answer && answer.chat) || null;
      const fresh = saved
        ? list.map((item) => (item.id === saved.id ? saved : item))
        : list;
      fillSelect(fresh, current.id);
      state.chatId = current.id;
      await openChat(host, composer, current.id);
    } catch (error) {
      showError(error, { step: "чаты" });
    }
  };
  row.appendChild(save);
}

/* Сводка после сжатия сессии: в строке сообщения стоит метка compact или
   auto_compact. Такая сводка заменяет старые сообщения в базе. */
function compactNote(item) {
  const steps = item && item.steps;
  if (!steps || typeof steps !== "object") return false;
  return Boolean(steps.compact || steps.auto_compact);
}

/* Номер запроса истории: быстрый переход между чатами не должен подмешать
   сообщения другого чата, а сбой сети не должен убирать показанное. */
let historyRequest = 0;

async function loadHistory(host, chatId) {
  if (!host || !host.isConnected) return;
  const request = ++historyRequest;
  let data = null;
  try {
    data = await get(`/api/chats/${chatId}/messages`);
  } catch (error) {
    // История не пришла: сообщения на экране оставляем, ошибку показываем.
    showError(error, { step: "история чата" });
    return;
  }
  // Пока шёл запрос, открыли другой чат: этот ответ уже не нужен.
  if (request !== historyRequest || !host.isConnected) return;
  clear(host);
  SEEN.clear();
  HISTORY.clear();
  // Шаги хода восстанавливаем из строк инструментов: раньше после
  // перезахода они не показывались вообще, проверить вызовы было нельзя.
  let pendingTools = [];
  const flushTools = () => {
    if (!pendingTools.length) return;
    const block = liveBlock("Шаги агента");
    for (const toolItem of pendingTools) {
      let argKeys = "";
      try {
        const parsed = typeof toolItem.tool_args === "string"
          ? JSON.parse(toolItem.tool_args || "{}") : (toolItem.tool_args || {});
        argKeys = Object.keys(parsed).join(", ");
      } catch { argKeys = ""; }
      const status = (toolItem.steps && toolItem.steps.status) || "";
      const line = `Инструмент ${toolItem.tool_name || "?"}` +
        `${argKeys ? ` (${argKeys})` : ""}${status ? ` · ${status}` : ""}`;
      addLiveLine(block, line, "tool");
      const output = String(toolItem.tool_result || toolItem.content || "").trim();
      if (output) {
        const short = output.length > 400 ? `${output.slice(0, 400)}…` : output;
        addLiveLine(block, short.split("\n").slice(0, 4).join(" "), "out");
      }
    }
    host.appendChild(block);
    pendingTools = [];
  };
  for (const item of data.messages || []) {
    if (item.role === "tool") {
      pendingTools.push(item);
    } else if (item.role === "user") {
      flushTools();
      host.appendChild(messageNode("user", item.content || "", "",
        attachmentNames(item)));
    } else if (item.role === "assistant") {
      flushTools();
      const body = item.content || "";
      if (item.reasoning) {
        host.appendChild(thinkBlock(item.reasoning));
      }
      HISTORY.add(plainText(body));
      // Сжатие сессии сводкой заменяет старые сообщения: помечаем такую
      // сводку, чтобы пропажа переписки была видна и объяснима.
      const compact = compactNote(item);
      const node = messageNode("assistant", body,
        compact ? "ТАРС · сжатие сессии" : "ТАРС");
      if (compact) node.classList.add("compact");
      host.appendChild(node);
    }
  }
  flushTools();
}

/* Открытие чата: история из базы, затем шаги хода, который идёт прямо сейчас. */
async function openChat(host, composer, chatId) {
  await loadHistory(host, chatId);
  // Существующие файлы чата помечаем виденными молча, без карточек:
  // карточка обязана появляться только когда файл создан в этом ходе
  // или его явно попросили, а не под каждым следующим сообщением.
  if (chatId) {
    try {
      const data = await get(`/api/artifacts?chat_id=${chatId}&limit=20`);
      for (const item of data.artifacts || []) SEEN.add(item.id);
    } catch { /* список файлов не обязателен для открытия чата */ }
  }
  if (!hasMessages(host)) renderEmptyState(host, composer);
  refreshContext();
  renderRegenerate(host);
  if (liveStream && chatId) {
    const attached = await liveStream.attach();
    // Ход идёт: кнопка повторного ответа ждёт конца потока.
    if (attached) {
      regenerateBusy = true;
      renderRegenerate(host);
    }
  }
}

/* Контекст чата: кольцо с процентом и числами токенов. */
const CONTEXT_RADIUS = 15.5;
const CONTEXT_CIRCUMFERENCE = 2 * Math.PI * CONTEXT_RADIUS;
const CONTEXT_LIMIT_FALLBACK = 131072;

let contextData = null;
let contextChatId = null;

/* Русская сокращённая запись: 488 тыс. */
function contextThousands(value) {
  return `${Math.round((Number(value) || 0) / 1000)} тыс.`;
}

function contextNumber(value) {
  return (Number(value) || 0).toLocaleString("ru-RU");
}

/* Расход за чат: рубли из ответа сервера или события usage хода. */
function paintCost(data) {
  if (!data) return;
  const sum = qs(document.body, "#cost-sum");
  if (sum && data.cost_text) sum.textContent = data.cost_text;
  // Ненулевой расход подсвечиваем акцентом: платно заметно, нуль — нет.
  const button = qs(document.body, "#cost-button");
  if (button) button.classList.toggle("spent", Number(data.cost) > 0);
}

function paintContext(data, chatId) {
  contextData = data;
  if (chatId) contextChatId = chatId;
  const button = qs(document.body, "#ctx-button");
  if (!button) return;
  const used = Number(data.used) || 0;
  const limit = Number(data.context_limit) || CONTEXT_LIMIT_FALLBACK;
  const share = Math.max(0, Math.min(1, used / limit));
  const bar = qs(button, ".ctx-bar");
  if (bar) {
    bar.style.strokeDasharray = `${CONTEXT_CIRCUMFERENCE}`;
    bar.style.strokeDashoffset = `${CONTEXT_CIRCUMFERENCE * (1 - share)}`;
  }
  const num = qs(button, ".ctx-num");
  if (num) num.textContent = contextThousands(used);
  const pct = qs(button, ".ctx-pct");
  if (pct) pct.textContent = `${Number(data.percent) || 0}%`;
  button.title = `Контекст: ${contextNumber(used)} из ${contextNumber(limit)} токенов`;
  paintCost(data);
}

/* Индикатор не критичен: сетевой сбой оставляет прошлые числа. */
async function refreshContext(chatId) {
  if (!chatId) chatId = currentState && currentState.chatId;
  if (!chatId) return;
  try {
    const data = await get(`/api/chats/${chatId}/context`);
    paintContext(data, chatId);
  } catch (error) {
    /* Окно «Сессия» покажет ошибку, индикатор молчит. */
  }
}

async function openContextPanel() {
  const chatId = currentState && currentState.chatId;
  // Числа кэша принадлежат другому чату: берём свежие.
  if (chatId && contextChatId !== chatId) contextData = null;
  let data = contextData;
  if (!data) {
    try {
      data = await get(`/api/chats/${chatId}/context`);
    } catch (error) {
      showError(error, { step: "контекст чата" });
      return;
    }
  }
  // Флажок сжатия: настройка общая для программы, лежит в /api/settings.
  let autoCompact = true;
  try {
    const stored = await get("/api/settings");
    autoCompact = String((stored.settings || {}).auto_compact || "1") !== "0";
  } catch (error) {
    /* Сбой настроек не должен закрывать окно: флажок встаёт по умолчанию. */
  }
  paintContext(data, chatId);
  const row = (label, value) =>
    `<dt>${label}</dt><dd>${quoted(value)}</dd>`;
  const source = data.source === "usage"
    ? "данные провайдера"
    : "оценка по символам";
  const box = await modal(
    "Сессия",
    `<dl class="ctx-grid">
      ${row("Провайдер", data.provider || "—")}
      ${row("Модель", data.model_name || data.model_id || "—")}
      ${row("Лимит контекста", contextNumber(data.context_limit))}
      ${row("Использование", `${contextNumber(data.used)} · ${Number(data.percent) || 0}%`)}
      ${row("Входные токены", contextNumber(data.prompt_tokens))}
      ${row("Выходные токены", contextNumber(data.completion_tokens))}
      ${row("Токены рассуждения", contextNumber(data.reasoning_tokens))}
      ${row("Расход", `${data.cost_text || "0,00 ₽"} · входные и выходные токены × цена модели`)}
      ${row("Сообщений", contextNumber(data.messages))}
      ${row("Сессия создана", data.chat_created || "—")}
      ${row("Последняя активность", data.last_active || "—")}
      ${row("Источник чисел", source)}
    </dl>
    <label class="ctx-toggle" for="auto-compact">
      <input type="checkbox" id="auto-compact" ${autoCompact ? "checked" : ""}>
      Сжать сессию сама, когда заполнится (75%)
    </label>`
  );
  const toggle = qs(box, "#auto-compact");
  if (toggle) {
    toggle.onchange = async () => {
      try {
        await put("/api/settings", { auto_compact: toggle.checked ? "1" : "0" });
        info(toggle.checked
          ? "Сессия сжата сама при заполнении (75%)."
          : "Сжатие только вручную: команда /compact.");
      } catch (error) {
        showError(error, { step: "настройки сессии" });
      }
    };
  }
}

async function syncSettings(state) {
  const mode = qs(document.body, "#mode").value;
  const depth = qs(document.body, "#depth").value;
  try {
    await put(`/api/chats/${state.chatId}/mode`, { mode });
    await put(`/api/chats/${state.chatId}/depth`, { depth });
    const model = qs(document.body, "#model").value.trim();
    if (model) {
      await put(`/api/chats/${state.chatId}/model`, { model_id: model });
      await post("/api/models/select", { model_id: model });
    }
  } catch (error) {
    showError(error, { step: "настройки чата" });
  }
}

/* Последний выбранные режим и анализ: новый чат их наследует. */
let lastMode = "";
let lastDepth = "";

/* Подпись глубины размышлений текущего хода. Глубину выбирает программа
   (tars/depth_pick.py) и сообщает её событием «depth»:
   {"type": "depth", "depth": "deep", "reason": "разбор закупки",
   "auto": true}. */
const DEPTH_TITLES = { fast: "быстрый", deep: "глубокий" };

function depthNoteText(depth, reason, auto) {
  if (depth === "auto") {
    return "Размышления: авто — программа выберет по сообщению";
  }
  const title = DEPTH_TITLES[depth] || DEPTH_TITLES.fast;
  return `Размышления: ${title}${auto ? " (авто)" : ""}` +
    (reason ? ` — ${reason}` : "");
}

function paintDepthNote(depth, reason, auto) {
  const node = qs(document.body, "#depth-note");
  if (!node) return;
  const note = depthNoteText(depth, reason, auto);
  node.textContent = note;
  node.title = reason ? `Причина: ${reason}` : note;
  node.hidden = false;
}

function hideDepthNote() {
  const node = qs(document.body, "#depth-note");
  if (node) node.hidden = true;
}


export default async function render(screen, state) {
  currentState = state;
  // Страховка на повторный вход мимо события ухода: старый транспорт
  // гасим до первых запросов, чтобы соединения не голодали.
  stopLiveStream();
  const settings = await get("/api/settings").catch(() => ({ settings: {} }));
  // Экран ввода PIN может заменить этот экран, пока идут запросы.
  // Дальше рисовать нечего: элементы старого экрана уже не в документе.
  if (!screen.isConnected) return;
  const commands = await loadCommands();
  const chats = await ensureChat(state, true).catch((error) => {
    showError(error, { step: "чаты" });
    return [];
  });
  if (!screen.isConnected) return;

  screen.appendChild(el(`
    <section class="chat">
      <div class="chat-toolbar">
        <label class="muted" for="mode">Режим</label>
        <select id="mode" aria-label="Режим">
          <option value="do">Сделай</option>
          <option value="advise">Советуй</option>
        </select>
        <label class="muted" for="depth">Анализ</label>
        <select id="depth" aria-label="Глубина анализа">
          <option value="fast">Быстрый</option>
          <option value="deep">Глубокий</option>
          <option value="auto">Авто</option>
        </select>
        <span class="depth-note" id="depth-note" hidden></span>
        <span class="rule" aria-hidden="true"></span>
        <div class="spacer"></div>
        <button class="ctx" id="ctx-button" type="button"
          aria-label="Контекст чата" title="Контекст чата">
          <svg class="ctx-ring" viewBox="0 0 36 36" aria-hidden="true">
            <circle class="ctx-track" cx="18" cy="18" r="15.5"></circle>
            <circle class="ctx-bar" cx="18" cy="18" r="15.5"></circle>
          </svg>
          <span class="ctx-num">…</span>
          <span class="ctx-pct">…</span>
        </button>
        <button class="cost" id="cost-button" type="button"
          aria-label="Расход за этот чат" title="Расход за этот чат">
          <span class="cost-sum" id="cost-sum">0,00 ₽</span>
        </button>
        <div id="model-slot"></div>
        <select id="chat-select" aria-label="Чат"></select>
        <button id="new-chat">Новый чат</button>
        <button id="chat-manage">${icon("trash", "icon")}<span>Удалить чат</span></button>
<button id="chat-export" type="button" aria-label="Скачать переписку"
  title="Скачать переписку">${icon("download", "icon")}</button>
        <button id="chat-find" type="button" aria-label="Поиск по чатам"
          title="Поиск по чатам">${icon("search", "icon")}</button>
      </div>
      <div class="chat-search" id="chat-search" hidden>
        <div class="chat-search-row">
          ${icon("search", "icon sm")}
          <input id="chat-search-input" type="search" autocomplete="off"
            placeholder="Поиск по сообщениям всех чатов"
            aria-label="Поиск по сообщениям всех чатов">
          <span class="chat-search-count" id="chat-search-count" role="status"
            aria-live="polite"></span>
          <button id="chat-search-close" type="button" aria-label="Закрыть поиск">
            ${icon("close", "icon sm")}
          </button>
        </div>
        <div class="chat-search-results" id="chat-search-results" role="list"></div>
      </div>
      <div class="messages" id="messages"></div>
      <div class="composer-host" id="composer-host"></div>
    </section>`));

  // Режим и анализ: значения текущего чата. Без этого тулбар после любой
  // перерисовки показывает «Сделай/Быстрый» и затирает настройки чата.
  const currentChat = (chats || []).find(
    (item) => Number(item.id) === Number(state.chatId)) || null;
  const modeSelect = qs(screen, "#mode");
  const depthSelect = qs(screen, "#depth");
  lastMode = (currentChat && currentChat.mode) || "do";
  lastDepth = (currentChat && currentChat.depth) || "fast";
  const saveChatMode = async (kind, value) => {
    try {
      await put(`/api/chats/${state.chatId}/${kind}`, { [kind]: value });
    } catch (error) {
      showError(error, { step: "настройки чата" });
    }
  };
  if (modeSelect) {
    modeSelect.value = lastMode;
    modeSelect.onchange = () => {
      lastMode = modeSelect.value;
      saveChatMode("mode", modeSelect.value);
    };
  }
  if (depthSelect) {
    depthSelect.value = lastDepth;
    depthSelect.onchange = () => {
      lastDepth = depthSelect.value;
      saveChatMode("depth", depthSelect.value);
      // «Авто»: программе предстоит выбрать глубину по сообщению, об этом
      // и пишем. Ручной выбор хода такую подпись не получает.
      if (lastDepth === "auto") {
        paintDepthNote("auto", "", true);
      } else {
        hideDepthNote();
      }
    };
  }
  // Чат с анализом «Авто»: подпись видна до первого ходу.
  if (lastDepth === "auto") paintDepthNote("auto", "", true);
  state.applyChatMode = (chat) => {
    if (modeSelect) modeSelect.value = (chat && chat.mode) || "do";
    if (depthSelect) depthSelect.value = (chat && chat.depth) || "fast";
    if ((chat && chat.depth) === "auto") {
      paintDepthNote("auto", "", true);
    } else {
      hideDepthNote();
    }
  };

  const modelId = settings.settings.model_id || "";
  const models = await loadModelList();
  if (!screen.isConnected) return;
  let modelControl;
  if (models.length) {
    modelControl = el(`<select id="model" aria-label="Модель"></select>`);
    fillModelControl(modelControl, models, modelId);
  } else {
    modelControl = el(`<input id="model" size="34" aria-label="Модель"
      placeholder="модель">`);
    modelControl.value = modelId;
  }
  const modelSlot = qs(screen, "#model-slot");
  // Экран могли заменить (новый маршрут или PIN), пока шёл запрос.
  if (modelSlot) {
    modelSlot.replaceWith(modelControl);
  }
  // Выбор модели сохраняется сразу: без этого поле сбрасывалось обратно.
  modelControl.onchange = async () => {
    const value = modelControl.value.trim();
    if (!value) return;
    try {
      await post("/api/models/select", { model_id: value });
      info("Модель переключена.");
    } catch (error) {
      showError(error, { step: "модель" });
    }
  };

  // Индикатор контекста открывает окно со статистикой сессии.
  qs(screen, "#ctx-button").onclick = () => openContextPanel();
  // Кнопка расхода открывает то же окно: там строки цен и пояснение.
  const costButton = qs(screen, "#cost-button");
  if (costButton) costButton.onclick = () => openContextPanel();

  fillSelect(chats, state.chatId);
  qs(screen, "#chat-select").onchange = async (event) => {
    state.chatId = Number(event.target.value);
    await openChat(host, composer, state.chatId);
    if (state.applyChatMode) {
      const next = (chats || []).find(
        (item) => Number(item.id) === Number(state.chatId)) || null;
      state.applyChatMode(next);
    }
  };

  const host = qs(screen, "#messages");
  messagesHost = host;
  const composerHost = qs(screen, "#composer-host");

  const streamHandlers = {
    preview: (item) => window.open(item.preview, "_blank"),
    open: (item) => window.open(item.download, "_blank"),
  };
  const stream = createStream({
    host,
    state,
    artifacts: () => artifactCards(host, state.chatId, SEEN, streamHandlers),
    onError: (error) => showError(error, { step: "ответ агента" }),
    onDone: () => {
      composer.setStreaming(false);
      regenerateBusy = false;
      renderRegenerate(host);
      refreshContext();
    },
    onUsage: (event) => {
      // Событие usage несёт стоимость хода: рубли показываем сразу.
      paintCost(event);
      refreshContext();
    },
    handlers: streamHandlers,
    seenText: HISTORY,
    setBusy: (value) => composer.setStreaming(value),
    // Глубина размышлений этого ходу: подпись в панели управления.
    onDepth: (event) => paintDepthNote(event.depth, event.reason, event.auto),
    // Команда /model ответила кнопками: после выбора поле модели обновляем.
    onModel: (modelId) => {
      const control = qs(document.body, "#model");
      if (!control || !modelId) return;
      if (control.tagName === "SELECT") {
        const has = [...control.options].some((option) => option.value === modelId);
        if (!has) {
          const option = document.createElement("option");
          option.value = modelId;
          option.textContent = modelId;
          control.appendChild(option);
        }
        control.value = modelId;
        return;
      }
      control.value = modelId;
    },
  });
  liveStream = stream;

  const composer = createComposer({
    host: composerHost,
    state,
    commands,
    onSend: (text, files) => sendMessage(text, files),
    onStop: () => {
      stream.stop();
      composer.setStreaming(false);
      regenerateBusy = false;
      renderRegenerate(host);
      post("/api/chat/stop", { chat_id: state.chatId }).catch(() => {});
      info("Остановил. Ответ не дописан.");
    },
  });
  composerRef = composer;

  await openChat(host, composer, state.chatId);

  // Числа контекста обновляются сами, пока экран чата открыт.
  const contextTick = window.setInterval(() => {
    if (document.hidden) return;
    const button = qs(screen, "#ctx-button");
    if (!button || !button.isConnected) {
      window.clearInterval(contextTick);
      return;
    }
    refreshContext();
  }, 30000);

  // Высота поля ввода в переменной: тосты поднимаются выше и не перекрывают кнопки.
  const composerNode = composerHost.firstElementChild;
  const measureComposer = () => {
    const height = composerNode ? composerNode.offsetHeight : 0;
    document.documentElement.style.setProperty("--composer-h", `${height}px`);
  };
  measureComposer();
  if (composerNode && "ResizeObserver" in window) {
    new ResizeObserver(measureComposer).observe(composerNode);
  }

  qs(screen, "#new-chat").onclick = async () => {
    const created = await post("/api/chats", {
    title: "Новый чат",
    ...(lastMode ? { mode: lastMode } : {}),
    ...(lastDepth ? { depth: lastDepth } : {}),
  });
    state.chatId = created.chat.id;
    const list = await loadChats();
    fillSelect(list, state.chatId);
    await openChat(host, composer, state.chatId);
  };

  qs(screen, "#chat-manage").onclick = () => manageChat(state, host, composer);
  qs(screen, "#chat-export").onclick = () => exportChatModal(state, host, composer);

  // ---- Поиск по сообщениям всех чатов ----
  const searchPanel = qs(screen, "#chat-search");
  const searchInput = qs(screen, "#chat-search-input");
  const searchCount = qs(screen, "#chat-search-count");
  const searchResults = qs(screen, "#chat-search-results");
  let searchTimer = 0;
  let searchQuery = "";

  /* Время из базы вида «2026-12-04 09:15» показываем как «04.12.2026 09:15». */
  function searchTime(value) {
    const raw = String(value || "");
    if (raw.length < 16) return "";
    return `${raw.slice(8, 10)}.${raw.slice(5, 7)}.${raw.slice(0, 4)} ` +
      raw.slice(11, 16);
  }

  function searchRole(role) {
    if (role === "user") return "Вы";
    if (role === "chat") return "Чат";
    return "ТАРС";
  }

  function searchRow(item) {
    const row = el(`<button class="search-row" type="button" role="listitem"></button>`);
    const head = el(`<span class="search-head"><span class="search-chat"></span>
      <span class="search-time"></span></span>`);
    head.querySelector(".search-chat").append(
      text(item.chat_title || `Чат ${item.chat_id}`));
    head.querySelector(".search-time").append(text(searchTime(item.created_at)));
    const body = el(`<span class="search-snippet"></span>`);
    // Строка поиска приходит из базы: адреса в ней делаем ссылками.
    body.append(richText(item.snippet || ""));
    const role = el(`<span class="search-role"></span>`);
    role.append(text(searchRole(item.role)));
    row.append(head, body, role);
    row.onclick = () => openSearchResult(item);
    return row;
  }

  function closeSearch() {
    if (searchTimer) window.clearTimeout(searchTimer);
    searchTimer = 0;
    searchQuery = "";
    searchPanel.hidden = true;
    searchInput.value = "";
    searchCount.textContent = "";
    clear(searchResults);
  }

  async function runSearch(query) {
    searchQuery = query;
    clear(searchResults);
    if (!query) {
      searchCount.textContent = "";
      return;
    }
    let data = null;
    try {
      data = await get(`/api/search?q=${encodeURIComponent(query)}&limit=30`);
    } catch (error) {
      searchCount.textContent = "Поиск не получился.";
      return;
    }
    const items = data.results || [];
    if (!items.length) {
      searchCount.textContent = "Найдено: 0";
      searchResults.appendChild(el(`<p class="search-empty">Ничего не найдено.</p>`));
      return;
    }
    searchCount.textContent = `Найдено: ${items.length}`;
    for (const item of items) searchResults.appendChild(searchRow(item));
  }

  /* Переход к результату: чат открывается тем же путём, что и список чатов. */
  async function openSearchResult(item) {
    const chatId = Number(item.chat_id);
    const query = searchQuery;
    closeSearch();
    if (!chatId) return;
    const select = qs(screen, "#chat-select");
    let known = false;
    for (const option of [...select.options]) {
      if (Number(option.value) === chatId) known = true;
    }
    if (!known) {
      const list = await loadChats();
      fillSelect(list, chatId);
    } else {
      select.value = String(chatId);
    }
    state.chatId = chatId;
    await openChat(host, composer, chatId);
    highlightMessage(item, query);
  }

  /* Найденное сообщение получает подсветку на пару секунд. */
  function highlightMessage(item, query) {
    const nodes = [...host.querySelectorAll(".msg")];
    const wanted = String(item.content || "");
    let target = null;
    if (wanted) {
      target = nodes.find((node) => {
        const body = node.querySelector(".content");
        if (!body) return false;
        // Текст на экране прошёл разбор markdown: сверяем и сырой вид тоже.
        return body.textContent === wanted ||
          body.textContent === plainText(wanted);
      }) || null;
    }
    if (!target && query) {
      const needle = query.casefold();
      target = nodes.find((node) =>
        node.textContent.casefold().includes(needle)) || null;
    }
    if (!target) return;
    target.scrollIntoView({ block: "center" });
    target.classList.add("hit");
    window.setTimeout(() => target.classList.remove("hit"), 2600);
  }

  searchInput.addEventListener("input", () => {
    if (searchTimer) window.clearTimeout(searchTimer);
    const query = searchInput.value.trim();
    searchTimer = window.setTimeout(() => runSearch(query), 180);
  });
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSearch();
  });
  qs(screen, "#chat-search-close").onclick = closeSearch;
  qs(screen, "#chat-find").onclick = () => {
    if (searchPanel.hidden) {
      searchPanel.hidden = false;
      searchInput.focus();
      const query = searchInput.value.trim();
      if (query) runSearch(query);
    } else {
      closeSearch();
    }
  };

  window.addEventListener("tars:fill", (event) => {
    composer.set(event.detail || "");
  });
  if (state.pendingAsk) {
    composer.set(state.pendingAsk);
    state.pendingAsk = "";
  }

  host.scrollTop = host.scrollHeight;
}
```

## File: tars/server/static/js/connect.js
```javascript
/* Экран «Подключение телефона»: Tailscale, QR-коды, PIN. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";
import { richText } from "./text.js";

const DOWNLOAD_URL = "https://tailscale.com/download";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Подключение телефона</h1>
      <p class="lede">Телефон работает везде через бесплатный Tailscale:
        дома, на мобильном интернете, в гостях. Один раз настройте по
        трём шагам ниже — дальше просто сканируйте QR.</p>
    </header>
    <div class="card">
      <h3>Три шага</h3>
      <ol class="muted" style="margin:8px 0 0 18px;line-height:1.7">
        <li><strong>Этот компьютер.</strong> Поставьте
          <a href="${DOWNLOAD_URL}" target="_blank" rel="noopener">Tailscale</a>
          и войдите в свой аккаунт (Google, Apple или Microsoft — любой).</li>
        <li><strong>Телефон.</strong> Поставьте приложение Tailscale из
          магазина телефона, войдите в <strong>тот же аккаунт</strong>
          и включите VPN одной кнопкой.</li>
        <li><strong>Здесь.</strong> Нажмите «Показать QR-коды» ниже,
          отсканируйте QR камерой телефона и введите PIN.</li>
      </ol>
      <p class="muted">Адрес и соединение Tailscale шифрует сам:
        пароль от программы не нужен, PIN этой программы остаётся
        своей защитой на всякий случай.</p>
    </div>
    <div class="card pin-card">
      <div class="pin-label">PIN для телефона</div>
      <div class="pin-digits" id="pin-digits">••••</div>
      <p class="muted">Введите эти четыре цифры на телефоне при первом
        подключении. Дальше телефон помнит программу.</p>
    </div>
    <p class="tunnel-state" id="tailscale-state">Проверяю Tailscale…</p>
    <div class="row">
      <button class="primary" id="qr">Показать QR-коды</button>
      <button id="link-check">Проверить связь</button>
    </div>
    <div class="qr-grid" id="codes"></div>
    <div class="check-list" id="check-results" hidden></div>
    <div class="card">
      <h3>Смена PIN</h3>
      <p class="muted">PIN задаётся при первом запуске. Телефон вводит его
        один раз и получает токен сессии.</p>
      <div class="row">
        <input id="pin" inputmode="numeric" maxlength="4" placeholder="4821"
        aria-label="Новый PIN" style="max-width:160px">
        <button class="primary" id="pin-save">Сменить PIN</button>
        <span id="pin-mask" class="badge"></span>
        <span id="pin-value" class="mono"></span>
      </div>
    </div>
  </section>`;
}

// Один основной QR-код: крупный, с подписью, какой это путь к телефону.
function primaryCard(code) {
  const node = el(`<div class="qr-card">
    <div class="label"></div>
    <img alt="QR-код">
    <div class="qr-note muted"></div>
    <div class="url"></div>
  </div>`);
  node.querySelector(".label").append(document.createTextNode(
    code.kind === "tailscale" ? "QR: через Tailscale (работает везде)"
                             : "QR: по Wi-Fi (телефон в той же сети)"));
  const img = node.querySelector("img");
  img.style.maxWidth = "320px";
  img.src = code.data_url;
  node.querySelector(".qr-note").append(
    document.createTextNode(code.note || ""));
  node.querySelector(".url").append(richText(code.payload));
  return node;
}

// Адреса текстом под QR: если камера не сработала, адрес можно набрать руками.
function addressCard(codes) {
  const node = el(`<div class="card">
    <h3>Адреса компьютера</h3>
    <p class="muted">Если QR-код не открывается, введите адрес в браузере
    телефона вручную.</p>
    <div class="list" style="display:grid;gap:8px;margin-top:8px"></div>
  </div>`);
  const list = node.querySelector(".list");
  for (const item of codes) {
    const row = el(`<div class="check-row"><div class="body"><div class="url"></div></div></div>`);
    row.querySelector(".url").append(richText(item));
    list.appendChild(row);
  }
  if (!codes.length) {
    list.appendChild(el(`<p class="muted">Адреса не найдены.</p>`));
  }
  return node;
}

function checkRow(item) {
  const node = el(`<div class="check-row">
    <span class="mark"></span>
    <div class="body">
      <div class="url"></div>
      <div class="sub muted"></div>
    </div>
  </div>`);
  const mark = node.querySelector(".mark");
  mark.append(document.createTextNode(item.ok ? "✓" : "✗"));
  mark.classList.add(item.ok ? "ok" : "bad");
  node.querySelector(".url").append(richText(item.url || ""));
  node.querySelector(".sub").append(document.createTextNode(item.message || ""));
  return node;
}

function renderChecks(host, data) {
  clear(host);
  host.hidden = false;
  const lanes = [];
  if (data.lan) {
    lanes.push({ title: "Wi-Fi: телефон в той же сети", rows: data.lan });
  }
  if (data.tailscale) {
    const row = { ok: data.tailscale.ok, url: data.tailscale.url || "",
                  message: data.tailscale.message || "" };
    lanes.push({ title: "Tailscale: телефон в любой сети", rows: [row] });
  }
  for (const lane of lanes) {
    const block = el(`<div class="card">
      <h3></h3><div class="list" style="margin-top:8px"></div></div>`);
    block.querySelector("h3").append(document.createTextNode(lane.title));
    const list = block.querySelector(".list");
    for (const row of lane.rows) {
      list.appendChild(checkRow(row));
    }
    host.appendChild(block);
  }
  if (!lanes.length) {
    host.appendChild(el(`<p class="muted">Программа не вернула результат
      проверки. Нажмите «Проверить связь» снова.</p>`));
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#codes");
  const tailscaleState = qs(screen, "#tailscale-state");
  const results = qs(screen, "#check-results");

  host.appendChild(el(`<div class="qr-card unavailable">
    <div class="placeholder">Нажмите «Показать QR-коды».</div></div>`));

  function tailscaleLine(state) {
    if (state.running) {
      tailscaleState.textContent = `Tailscale работает: ${state.dns || state.ips?.[0] || ""}. ` +
        "Телефон подключится из любой сети.";
      tailscaleState.className = "tunnel-state ok";
      return;
    }
    tailscaleState.textContent = state.message ||
      "Tailscale не включён. Выполните три шага выше.";
    tailscaleState.className = "tunnel-state warn";
  }

  async function showTailscale() {
    try {
      const data = await get("/api/connect/tailscale");
      tailscaleLine(data.tailscale || {});
    } catch (error) {
      tailscaleLine({ running: false, message: error.message });
    }
  }

  async function showPin() {
    try {
      const state = await get("/api/connect/pin");
      const digits = qs(screen, "#pin-digits");
      const mask = qs(screen, "#pin-mask");
      if (state.pin) {
        digits.textContent = state.pin;
        digits.classList.remove("masked");
      } else {
        digits.textContent = state.mask || "••••";
        digits.classList.add("masked");
      }
      mask.textContent = state.mask;
      if (state.pin) {
        qs(screen, "#pin-value").textContent = state.pin;
      }
    } catch (error) {
      showError(error, { step: "PIN" });
    }
  }

  async function showQr() {
    clear(host);
    try {
      const data = await get("/api/connect/qr");
      const codes = data.codes || [];
      const primary = data.primary;
      if (primary) {
        host.appendChild(primaryCard(primary));
      } else {
        const card = el(`<div class="qr-card unavailable">
          <div class="placeholder"></div></div>`);
        card.querySelector(".placeholder").append(
          document.createTextNode(data.message || ""));
        host.appendChild(card);
      }
      host.appendChild(addressCard(codes));
      const mask = qs(screen, "#pin-mask");
      mask.textContent = data.pin_mask;
      if (data.pin) {
        qs(screen, "#pin-value").textContent = data.pin;
      }
    } catch (error) {
      showError(error, { step: "подключение телефона" });
    }
  }

  async function runCheck() {
    const button = qs(screen, "#link-check");
    button.disabled = true;
    results.hidden = false;
    clear(results);
    results.appendChild(el(`<p class="muted">Проверяю связь…</p>`));
    try {
      const data = await post("/api/connect/check", {});
      renderChecks(results, data);
      info(data.message);
    } catch (error) {
      clear(results);
      showError(error, {
        step: "проверка связи",
        hint: "Проверьте Tailscale и нажмите «Проверить связь» снова.",
      });
    } finally {
      button.disabled = false;
    }
  }

  qs(screen, "#qr").onclick = showQr;
  qs(screen, "#link-check").onclick = runCheck;

  qs(screen, "#pin-save").onclick = async () => {
    const code = qs(screen, "#pin").value.trim();
    try {
      const result = await post("/api/connect/pin", { code });
      info(result.message);
      qs(screen, "#pin").value = "";
      qs(screen, "#pin-mask").textContent = result.mask;
      await showPin();
      await showQr();
    } catch (error) {
      showError(error, {
        step: "PIN",
        hint: "PIN состоит ровно из четырёх цифр, например 4821.",
      });
    }
  };

  await showPin();
  await showTailscale();
  await showQr();
}
```

## File: tars/server/static/js/diag.js
```javascript
/* Экран «Диагностика»: интернет, порт, база, ключи, Tailscale. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function checkCard(check) {
  const node = el(`<div class="check ${check.level}">
    <div class="icon">${icon(levelIcon(check.level), "icon")}</div>
    <div class="body">
      <div class="title"></div>
      <div class="sub"></div>
      <div class="hint"></div>
    </div>
    <div class="actions"></div>
  </div>`);
  node.querySelector(".title").append(document.createTextNode(check.title));
  node.querySelector(".sub").append(document.createTextNode(check.message));
  node.querySelector(".hint").append(document.createTextNode(check.hint || ""));
  return node;
}

function watchCard(state) {
  /* Строка состояния API-ключа: цифры из последней проверки программы. */
  const level = state.level === "ok" ? "ok"
    : (state.level === "error" ? "error" : "warn");
  return checkCard({
    level,
    title: `API-ключ провайдера${state.name ? ` «${state.name}»` : ""}`,
    message: state.message || "Состояние ключа неизвестно.",
    hint: state.digits || "",
  });
}

function levelIcon(level) {
  if (level === "ok") return "check";
  if (level === "warn") return "alert";
  return "alert";
}

export default async function render(screen) {
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Диагностика</h1>
        <p class="lede">Проверка занимает пару секунд. Если проверка не
          прошла, экран скажет, что сделать.</p>
      </header>
      <div class="row">
        <button class="primary" id="run">Проверить заново</button>
        <button id="port">Найти свободный порт</button>
        <button id="browser">Открыть в браузере</button>
      </div>
      <div class="list" id="checks" style="margin-top:12px"></div>
    </section>`));

  const host = qs(screen, "#checks");

  function paint(data) {
    clear(host);
    for (const check of data.checks || []) {
      host.appendChild(checkCard(check));
    }
    if (data.key_watch) {
      host.appendChild(watchCard(data.key_watch));
    }
    const summary = el(`<div class="card"><h3>Итог</h3>
      <p class="muted"></p></div>`);
    summary.querySelector(".muted").append(document.createTextNode(
      `${data.message} Версия ${data.version}, порт ${data.port}.`));
    host.appendChild(summary);
  }

  async function run() {
    if (!host || !host.isConnected) return;
    clear(host);
    host.appendChild(el(`<p class="muted">Проверяю…</p>`));
    let data = {};
    try {
      data = await get("/api/diagnostics");
    } catch (error) {
      // Программа отвечает ok:false, когда проверка нашла проблемы.
      // Это результат проверки, а не сбой: показываем список проверок.
      const details = (error && error.details) || {};
      if (Array.isArray(details.checks)) {
        paint(details);
        return;
      }
      clear(host);
      showError(error, { step: "диагностика" });
      return;
    }
    paint(data);
  }

  qs(screen, "#run").onclick = run;

  qs(screen, "#port").onclick = async () => {
    try {
      const result = await post("/api/diagnostics/port", {});
      info(result.message);
    } catch (error) {
      showError(error, {
        step: "порты",
        hint: "Закройте другую копию ТАРС и нажмите «Проверить заново».",
      });
    }
  };

  qs(screen, "#browser").onclick = () => {
    const url = `http://127.0.0.1:${location.port || "8000"}/`;
    window.open(url, "_blank");
    info("Программа открыта в браузере. В браузере работает микрофон.");
  };

  await run();
}
```

## File: tars/server/static/js/export_md.js
```javascript
/* Экспорт переписки в Markdown: сохранение с выбором места. */

import { getToken } from "./api.js";
import { el } from "./ui.js";

const MARKDOWN_TYPE = "text/markdown;charset=utf-8";

/* base64 по кускам: длинная переписка не влезает в один вызов btoa. */
function base64(buffer, chunk = 0x8000) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

/**
 * Скачивает Markdown и предлагает сохранить его с выбором места.
 * filename — имя файла по умолчанию, url — адрес export.md.
 * В окне программы открывается системный диалог «Сохранить как»,
 * в браузере файл уходит в обычное скачивание.
 * Возвращает { name, path } или null, если пользователь отменил сохранение.
 */
export async function save_markdown(filename, url) {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("X-TARS-Token", token);
  const response = await fetch(url, { credentials: "same-origin", headers });
  if (!response.ok) {
    let message = "";
    try {
      const data = await response.json();
      message = data && data.message ? data.message : "";
    } catch (error) {
      message = "";
    }
    throw new Error(message || `Программа ответила ошибкой ${response.status}.`);
  }
  const buffer = await response.arrayBuffer();
  const api = window.pywebview && window.pywebview.api;
  if (api && typeof api.save_file === "function") {
    const saved = await api.save_file(filename, base64(buffer));
    if (!saved) return null;
    return { name: filename, path: String(saved) };
  }
  const blob = new Blob([buffer], { type: MARKDOWN_TYPE });
  const objectUrl = URL.createObjectURL(blob);
  const link = el("<a></a>");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
  return { name: filename };
}
```

## File: tars/server/static/js/files.js
```javascript
/* Экран «Файлы»: всё, что создала программа, с превью и скачиванием. */

import { get, del } from "./api.js";
import { el, qs, clear, showError, info, modal, closeModal } from "./ui.js";
import { artifactNode } from "./chat_cards.js";
import { icon, iconButton } from "./icons.js";
import { saveFile } from "./save_file.js";

/* Название файла попадает в разметку: кавычки и угловые скобки обезвреживаем. */
function quoted(value) {
  return String(value)
    .replace(/\u0026/g, "\u0026amp;")
    .replace(/</g, "\u003clt;")
    .replace(/>/g, "\u003egt;")
    .replace(/"/g, "\u0022quot;");
}

function item(item, reload) {
  const node = artifactNode(item, {
    preview: (file) => modal(`Превью: ${file.file_name}`,
      `<img src="${file.preview}" alt="превью" style="max-width:100%;
        border-radius:8px;background:#0F172A">`),
    // Скачивание с выбором папки: окно «Сохранить как».
    open: (file) => saveFile(file.download, {
      suggested: file.file_name || "TARS-файл",
      description: "Документ ТАРС",
    }).then((saved) => {
      if (saved) info(`Файл «${saved.name}» сохранён.`);
    }).catch((error) => showError(error, { step: "файлы" })),
  });
  const remove = el(iconButton("trash", "Удалить", "danger"));
  remove.onclick = () => removeFile(item, node, reload);
  qs(node, ".actions").appendChild(remove);
  return node;
}

/* Удаление файла: окно подтверждения, потом запрос и исчезновение карточки. */
async function removeFile(file, node, reload) {
  const name = String(file.title || file.file_name || "файл");
  const box = await modal("Удалить файл",
    `<p class="muted">Удалить файл «${quoted(name)}»?
      Файл исчезнет из списка и с диска.</p>
     <div class="row" data-actions></div>`);
  const row = qs(box, "[data-actions]");
  const remove = el(`<button class="danger">${icon("trash", "icon")}Удалить</button>`);
  remove.onclick = async () => {
    try {
      await del(`/api/artifacts/${file.id}`);
    } catch (error) {
      showError(error, { step: "файлы" });
      return;
    }
    closeModal();
    info("Файл удалён.");
    node.remove();
    if (reload) await reload();
  };
  const cancel = el(`<button class="ghost">Отмена</button>`);
  cancel.onclick = closeModal;
  row.appendChild(remove);
  row.appendChild(cancel);
}

export default async function render(screen) {
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Файлы</h1>
        <p class="lede">Документы, таблицы и картинки, которые создал ТАРС.
          Файл остаётся на диске даже после закрытия программы.</p>
      </header>
      <div class="row">
        <button id="reload">${icon("refresh", "icon")}Обновить</button>
        <span class="muted" id="count"></span>
      </div>
      <div class="files-list" id="files"></div>
    </section>`));

  const host = qs(screen, "#files");
  const counter = qs(screen, "#count");

  async function load() {
    if (!host || !host.isConnected) return;
    clear(host);
    let data = {};
    try {
      data = await get("/api/artifacts?limit=50");
    } catch (error) {
      showError(error, { step: "файлы" });
      return;
    }
    const items = data.artifacts || [];
    counter.textContent = `всего файлов: ${items.length}`;
    if (!items.length) {
      host.appendChild(el(`<p class="muted">Файлов пока нет. Попросите
        ТАРС в чате составить документ.</p>`));
      return;
    }
    for (const entry of items) {
      const node = item(entry, load);
      host.appendChild(node);
    }
  }

  qs(screen, "#reload").onclick = load;
  await load();
}
```

## File: tars/server/static/js/guide.js
```javascript
/* Экран «Справка / Как пользоваться»: разделы, примеры, типичные ошибки. */

import { get } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function blockNode(block, onExample) {
  if (block.kind === "text") {
    return el(`<p></p>`);
  }
  if (block.kind === "list") {
    const node = el(`<ul class="guide-list"></ul>`);
    for (const item of block.items || []) {
      node.appendChild(el(`<li></li>`)).append(document.createTextNode(item));
    }
    return node;
  }
  if (block.kind === "warning") {
    const node = el(`<div class="callout">${icon("alert", "icon")} </div>`);
    node.appendChild(document.createTextNode(block.value));
    return node;
  }
  if (block.kind === "examples") {
    const node = el(`<div class="guide-examples"></div>`);
    for (const item of block.items || []) {
      const button = el(`<button>${icon("spark", "icon")}<span></span></button>`);
      button.querySelector("span").append(document.createTextNode(item));
      button.onclick = () => onExample(item);
      node.appendChild(button);
    }
    return node;
  }
  return el(`<p class="muted"></p>`);
}

function sectionNode(section, onExample) {
  const node = el(`<article class="card guide-section" id="guide-${
    section.id}"><h2>${section.title}</h2></article>`);
  for (const block of section.blocks || []) {
    const child = blockNode(block, onExample);
    if (block.kind === "text") {
      child.textContent = block.value;
    }
    node.appendChild(child);
  }
  return node;
}

export default async function render(screen) {
  let data = {};
  try {
    data = await get("/api/guide");
  } catch (error) {
    showError(error, { step: "справка" });
    return;
  }
  const sections = data.sections || [];
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Справка: как пользоваться</h1>
        <p class="lede"></p>
      </header>
      <div class="guide-index" id="index"></div>
      <div class="section-body" id="body"></div>
    </section>`));
  qs(screen, ".lede").textContent = data.intro || "";

  const index = qs(screen, "#index");
  const body = qs(screen, "#body");

  const onExample = (text) => {
    if (window.tarsAsk) {
      window.tarsAsk(text);
    } else {
      location.hash = "#/chat";
    }
  };

  for (const section of sections) {
    const button = el(`<button>${icon("chevron", "icon sm")}${section.title}</button>`);
    button.onclick = () => {
      const target = document.getElementById(`guide-${section.id}`);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };
    index.appendChild(button);
    body.appendChild(sectionNode(section, onExample));
  }
  qs(screen, ".lede").append(document.createTextNode(
    ` Разделов: ${sections.length}.`));
}
```

## File: tars/server/static/js/icons.js
```javascript
/* Иконки в стиле Lucide обычным SVG. Эмодзи в интерфейсе не используем. */

const PATHS = {
  send: "M4.5 19.5 20 12 4.5 4.5 6 12l-1.5 7.5ZM8 12h8",
  plus: "M12 5v14M5 12h14",
  mic: "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3",
  stop: "M7 7h10v10H7z",
  download: "M12 3v12M7 11l5 5 5-5M4 21h16",
  copy: "M9 9h10v10H9zM5 15V5h10",
  check: "M5 13l4 4L19 7",
  close: "M6 6l12 12M18 6 6 18",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM4 12h2M18 12h2M12 4v2M12 18v2",
  help: "M9.5 9a2.5 2.5 0 1 1 3.6 2.3c-.7.4-1.1 1-1.1 1.9M12 17h.01",
  phone: "M6 3h4l2 5-3 2a12 12 0 0 0 5 5l2-3 5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 4 5a2 2 0 0 1 2-2Z",
  wifi: "M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0M8 16a6 6 0 0 1 8 0M12 20h.01",
  refresh: "M20 12a8 8 0 1 1-2.5-5.8M20 4v4h-4",
  file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5ZM14 3v5h5",
  image: "M4 5h16v14H4zM8 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM4 17l5-5 4 4 3-3 4 4",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM17 17l4 4",
  alert: "M12 4 2 20h20L12 4ZM12 10v4M12 17h.01",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14",
  edit: "M4 20h4l10-10-4-4L4 16v4ZM14 6l4 4",
  play: "M8 5l11 7-11 7V5Z",
  external: "M14 4h6v6M20 4 10 14M18 14v5a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
  spark: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2 2-6Z",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3Z",
  chevron: "M9 6l6 6-6 6",
  box: "M3 8l9-5 9 5v8l-9 5-9-5V8ZM3 8l9 5 9-5M12 13v8",
  mail: "M3 6h18v12H3zM3 7l9 6 9-6",
  calendar: "M4 6h16v14H4zM8 3v4M16 3v4M4 11h16",
};

export function icon(name, cls = "") {
  const path = PATHS[name] || PATHS.file;
  const classes = cls ? ` class="${cls}"` : "";
  return `<svg${classes} viewBox="0 0 24 24" fill="none" stroke="currentColor" `
    + `stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" `
    + `aria-hidden="true"><path d="${path}"/></svg>`;
}

export function iconButton(name, label, cls = "") {
  return `<button class="${cls}" aria-label="${label}">${icon(name, "icon")}`
    + `<span class="sr-only">${label}</span></button>`;
}
```

## File: tars/server/static/js/onboarding.js
```javascript
/* Мастер настройки при первом запуске: шаги, проверки, что делать. */

import { get, post, upload } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

const STEPS = [
  {
    id: "keys",
    title: "Связь и ключи",
    what: "Проверим интернет, ключ провайдера, список моделей, ключ РосТендера "
      + "и почту. Каждая проверка говорит, что делать, если что-то не так.",
    checks: ["internet", "provider", "rostender", "mail"],
  },
  {
    id: "model",
    title: "Модель",
    what: "Выберите модель, которой программа отвечает по умолчанию. "
      + "Модель меняется в любой момент в настройках.",
    checks: ["model"],
  },
  {
    id: "org",
    title: "Организация и печать",
    what: "Реквизиты и картинки для документов. Шаг необязательный: "
      + "вернуться к нему можно позже из настроек.",
    checks: ["org", "stamps"],
  },
  {
    id: "ready",
    title: "Готово",
    what: "Итог проверок и переход к работе.",
    checks: [],
  },
];

const ORG_FIELDS = ["inn", "ogrnip", "address", "phone", "email",
  "bank_account", "bank_name", "bik", "corr_account", "tax_system"];

function shell(step) {
  const items = STEPS.map((item, index) => {
    const state = index < step ? "done" : index === step ? "current" : "";
    return `<li class="wiz-step ${state}" data-step="${index}">
      <span class="wiz-num">${index + 1}</span>
      <span class="wiz-step-title"></span>
    </li>`;
  }).join("");
  return `<section class="panel">
    <header>
      <h1>Настройка ТАРС</h1>
      <p class="lede">Мастер настройки проводит по шагам: связь, ключи, модель,
        реквизиты. Если хотите разобраться позже, нажмите «Пропустить»:
        программа откроется и будет ждать.</p>
    </header>
    <ol class="wiz-steps" id="steps">${items}</ol>
    <div class="card" id="wizard-body"></div>
    <div class="row" style="margin-top:14px">
      <button class="ghost" id="skip">Пропустить</button>
      <span class="spacer" style="margin-left:auto"></span>
      <button class="ghost" id="back">Назад</button>
      <button class="primary" id="next">Далее</button>
    </div>
  </section>`;
}

function levelIcon(level) {
  return level === "ok" ? "check" : "alert";
}

function levelBadge(level) {
  if (level === "ok") {
    return '<span class="badge ok">Готово</span>';
  }
  if (level === "warn") {
    return '<span class="badge warn">Не мешает работе</span>';
  }
  return '<span class="badge bad">Нужно исправить</span>';
}

function checkCard(check) {
  const node = el(`<div class="wiz-check ${check.level}">
    <div class="row">
      ${icon(levelIcon(check.level), "icon")}
      <div class="wiz-check-title" style="font-weight:500"></div>
      <span class="spacer" style="margin-left:auto"></span>
      ${levelBadge(check.level)}
    </div>
    <p class="muted"></p>
    <div class="wiz-fix" hidden><span class="wiz-fix-label">Что делать:</span>
      <span class="wiz-fix-text"></span></div>
    <div class="row wiz-actions"></div>
  </div>`);
  const title = qs(node, ".wiz-check-title");
  title.textContent = check.title || "";
  const line = qs(node, "p.muted");
  line.textContent = check.message || "";
  if (check.fix) {
    const box = qs(node, ".wiz-fix");
    box.hidden = false;
    qs(box, ".wiz-fix-text").textContent = check.fix;
  }
  const actions = qs(node, ".wiz-actions");
  if (check.link) {
    actions.appendChild(el(
      `<a class="ghost" href="${check.link}">Открыть: ${check.link_title}</a>`));
  }
  return node;
}

async function runCheck(host, checkId) {
  if (!host || !host.isConnected) {
    return null;
  }
  const old = qs(host, `[data-check="${checkId}"]`);
  const waiting = checkCard({
    id: checkId,
    title: "Проверяю…",
    level: "warn",
    message: "Проверка идёт, это займёт пару секунд.",
  });
  // Метка нужна, чтобы готовая карточка заменила заглушку, а не встала рядом.
  waiting.dataset.check = checkId;
  if (old) {
    old.replaceWith(waiting);
  } else {
    host.appendChild(waiting);
  }
  let fresh = {};
  try {
    fresh = await get(`/api/setup/checks?id=${encodeURIComponent(checkId)}`);
  } catch (error) {
    showError(error, { step: "мастер настройки" });
    waiting.replaceWith(checkCard({
      id: checkId,
      title: "Проверка не удалась",
      level: "error",
      message: error.message || "Программа не ответила.",
      fix: "Нажмите «Проверить» ещё раз.",
    }));
    return null;
  }
  if (!host.isConnected) {
    return null;
  }
  const item = (fresh.checks || [])[0] || {};
  item.id = checkId;
  const card = checkCard(item);
  const current = qs(host, `[data-check="${checkId}"]`);
  if (current) {
    current.replaceWith(card);
  } else {
    host.appendChild(card);
  }
  bindCheck(host, card, item);
  return item;
}

function bindCheck(host, card, check) {
  card.dataset.check = check.id;
  const actions = qs(card, ".wiz-actions");
  if (check.id === "rostender") {
    // Лимит РосТендера тратится только по кнопке пользователя.
    const button = el(`<button>Проверить лимит</button>`);
    button.onclick = async () => {
      button.disabled = true;
      try {
        const limits = await get("/api/rostender/info");
        const line = qs(card, "p.muted");
        line.textContent = `Ключ сохранён. ` +
          (limits.text || "Лимит неизвестен.").split("\n").slice(0, 4).join(" ");
      } catch (error) {
        showError(error, {
          step: "лимит РосТендера",
          hint: "Проверьте ключ РосТендера в «Настройки → Ключи». "
            + "Мастер не тратит лимит сам.",
        });
      } finally {
        button.disabled = false;
      }
    };
    actions.appendChild(button);
    return;
  }
  const button = el(`<button>Проверить</button>`);
  button.onclick = async () => {
    button.disabled = true;
    try {
      await runCheck(host, check.id);
    } finally {
      button.disabled = false;
    }
  };
  actions.appendChild(button);
}

async function drawChecks(body, ids) {
  body.appendChild(el(`<div class="wiz-group" id="checks"></div>`));
  const host = qs(body, "#checks");
  host.appendChild(el(`<p class="muted">Проверяю…</p>`));
  let data = {};
  try {
    data = await get("/api/setup/checks");
  } catch (error) {
    showError(error, { step: "мастер настройки" });
    clear(host);
    host.appendChild(el(
      `<p class="muted">Проверки не выполнились. Нажмите «Проверить» повторно.</p>`));
    return host;
  }
  clear(host);
  const all = {};
  for (const check of data.checks || []) {
    all[check.id] = check;
  }
  for (const checkId of ids) {
    const check = all[checkId] || {
      id: checkId,
      title: "Проверка",
      level: "warn",
      message: "Нет данных. Нажмите «Проверить».",
    };
    const card = checkCard(check);
    bindCheck(host, card, check);
    host.appendChild(card);
  }
  return host;
}

async function stepKeys(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[0].what;
  await drawChecks(body, STEPS[0].checks);
  body.appendChild(el(`<div class="card">
    <h3>Ключ можно ввести в чате</h3>
    <p class="muted">Ключ можно не вводить тут: вставьте его следующим
      сообщением в чат, агент сам сохранит.</p>
  </div>`));
  body.appendChild(el(`<div class="card">
    <h3>Если что-то не так</h3>
    <p class="muted">Ключи и пароль приложения хранятся зашифрованными.
      Программа показывает только маску. Добавить их можно в любой момент:
      вставьте ключ в Настройки → Ключи и нажмите «Сохранить ключ».</p>
  </div>`));
}

async function stepModel(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[1].what;
  await drawChecks(body, STEPS[1].checks);
  body.appendChild(el(`<div class="card">
    <h3>Модель</h3>
    <p class="muted">Список моделей загружается от провайдера.</p>
    <div class="form-grid">
      <div class="field"><label for="model">Модель по умолчанию</label>
        <input id="model" placeholder="deepseek/deepseek-v4.1-flash"></div>
      <div class="field"><label for="pick">Или выберите из списка</label>
        <select id="pick"><option value="">—</option></select></div>
    </div>
    <button class="primary" id="apply">Выбрать модель</button>
  </div>`));
  const pick = qs(body, "#pick");
  try {
    const data = await get("/api/models");
    for (const item of (data.models || []).slice(0, 200)) {
      pick.appendChild(el(
        `<option value="${item.model_id}">${item.name || item.model_id}</option>`));
    }
  } catch (error) {
    showError(error, { step: "список моделей" });
  }
  pick.onchange = () => {
    qs(body, "#model").value = pick.value;
  };
  const current = await get("/api/model/current").catch(() => ({}));
  if (current.model_id) {
    qs(body, "#model").value = current.model_id;
  }
  qs(body, "#apply").onclick = async () => {
    const model = qs(body, "#model").value.trim();
    if (!model) {
      showError(new Error("Укажите модель."), {
        step: "модель",
        hint: "Выберите модель из списка или вставьте название вручную.",
      });
      return;
    }
    try {
      await post("/api/models/select", { model_id: model });
      info("Модель выбрана.");
      await runCheck(qs(body, "#checks"), "model");
    } catch (error) {
      showError(error, { step: "модель" });
    }
  };
}

async function stepOrg(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[2].what;
  await drawChecks(body, STEPS[2].checks);
  body.appendChild(el(`<div class="card">
    <h3>Реквизиты организации</h3>
    <p class="muted">Программа подставляет реквизиты в документы сама.
      Достаточно заполнить ИНН, остальное допишете позже.</p>
    <div class="form-grid" id="org-fields"></div>
    <button class="primary" id="org-save">Сохранить реквизиты</button>
  </div>`));
  const org = (await get("/api/org").catch(() => ({}))) || {};
  const labels = org.labels || {};
  const fields = qs(body, "#org-fields");
  for (const key of ORG_FIELDS) {
    const value = String((org.org || {})[key] || "").replace(/"/g, "");
    fields.appendChild(el(`<div class="field">
      <label for="o-${key}">${labels[key] || key}</label>
      <input id="o-${key}" value="${value}"></div>`));
  }
  qs(body, "#org-save").onclick = async () => {
    const payload = {};
    for (const key of ORG_FIELDS) {
      const input = qs(body, `#o-${key}`);
      if (input && input.value.trim()) {
        payload[key] = input.value.trim();
      }
    }
    try {
      await post("/api/org", payload);
      info("Реквизиты сохранены.");
      await runCheck(qs(body, "#checks"), "org");
    } catch (error) {
      showError(error, { step: "реквизиты" });
    }
  };

  body.appendChild(el(`<div class="card">
    <h3>Печать и подпись</h3>
    <p class="muted">Подходит фото скана: PNG, JPG, WEBP, BMP, PDF (первая
      страница) или DOCX с картинкой. Белый фон бумаги программа убирает сама,
      наклон выравнивает.</p>
    <div class="form-grid">
      <div class="field"><label for="stamp">Печать</label>
        <input id="stamp" type="file"
          accept="image/png,image/jpeg,image/webp,image/bmp,application/pdf,.docx"></div>
      <div class="field"><label for="sign">Подпись</label>
        <input id="sign" type="file"
          accept="image/png,image/jpeg,image/webp,image/bmp,application/pdf,.docx"></div>
    </div>
    <button id="upload">Загрузить печать и подпись</button>
    <p class="muted" id="stamp-state"></p>
  </div>`));
  await paintStamps(body);
  qs(body, "#upload").onclick = async () => {
    const pairs = [["stamp", qs(body, "#stamp").files[0]],
      ["signature", qs(body, "#sign").files[0]]];
    let uploaded = 0;
    for (const [kind, file] of pairs) {
      if (!file) continue;
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      try {
        await upload("/api/stamps", form);
        uploaded += 1;
      } catch (error) {
        showError(error, { step: "печать и подпись" });
      }
    }
    info(uploaded ? "Файлы загружены."
      : "Файлы не выбраны: печать и подпись можно добавить позже в Настройках.");
    await paintStamps(body);
    await runCheck(qs(body, "#checks"), "stamps");
  };
}

async function paintStamps(body) {
  const line = qs(body, "#stamp-state");
  if (!line) return;
  let state = {};
  try {
    state = (await get("/api/stamps")) || {};
  } catch (error) {
    showError(error, { step: "печать и подпись" });
    return;
  }
  const saved = state.stamps || {};
  const parts = [];
  if (saved.stamp || saved.both) parts.push("печать загружена");
  if (saved.signature || saved.both) parts.push("подпись загружена");
  line.textContent = parts.length
    ? "Сохранено: " + parts.join(", ") + "."
    : "Файлов пока нет. Документы собираются без печати.";
}

async function stepReady(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[3].what;
  let data = {};
  try {
    data = await get("/api/setup/checks");
  } catch (error) {
    showError(error, { step: "мастер настройки" });
  }
  const checks = data.checks || [];
  const host = el(`<div class="wiz-group" id="ready-checks"></div>`);
  body.appendChild(host);
  for (const check of checks) {
    const card = checkCard(check);
    bindCheck(host, card, check);
    host.appendChild(card);
  }
  const missing = data.missing || [];
  const title = el(`<div class="card" id="ready-summary">
    <h3></h3><p class="muted"></p><div class="row"></div></div>`);
  const heading = qs(title, "h3");
  const text = qs(title, "p.muted");
  const row = qs(title, ".row");
  if (data.ready) {
    heading.textContent = "Готово к работе";
    text.textContent = missing.length
      ? "Основное настроено. Можно дописать: " +
        missing.map((item) => item.title).join(", ") + "."
      : "Все проверки пройдены. Программа отвечает, ищет закупки и собирает документы.";
  } else {
    heading.textContent = "Осталось: " + missing.map((item) => item.title).join(", ");
    text.textContent = "Вернитесь на шаг 1 и нажмите «Проверить»: " +
      "в каждой проверке написано, что делать. Либо нажмите «Пропустить» " +
      "и настройте позже.";
  }
  const open = el(`<button class="primary">Перейти к работе</button>`);
  open.onclick = () => finish();
  row.appendChild(open);
  body.appendChild(title);
}

export default async function render(screen) {
  let step = 0;

  async function draw() {
    const body = qs(screen, "#wizard-body");
    clear(body);
    if (step === 0) await stepKeys(body);
    if (step === 1) await stepModel(body);
    if (step === 2) await stepOrg(body);
    if (step === 3) await stepReady(body);
  }

  function paint(step) {
    clear(screen);
    screen.appendChild(el(shell(step)));
    const items = screen.querySelectorAll(".wiz-step");
    items.forEach((node, index) => {
      qs(node, ".wiz-step-title").textContent = STEPS[index].title;
      node.onclick = () => go(index);
    });
    const next = qs(screen, "#next");
    const back = qs(screen, "#back");
    const skip = qs(screen, "#skip");
    if (next) {
      next.textContent = step === STEPS.length - 1 ? "Готово" : "Далее";
      next.onclick = () => advance();
    }
    if (back) back.onclick = () => stepBack();
    if (skip) skip.onclick = () => finish();
  }

  async function go(index) {
    step = Math.min(STEPS.length - 1, Math.max(0, index));
    paint(step);
    await draw();
  }

  async function advance() {
    if (step < STEPS.length - 1) {
      await go(step + 1);
      return;
    }
    await finish();
  }

  function stepBack() {
    if (step > 0) {
      go(step - 1);
    }
  }

  paint(step);
  await draw();
}

async function finish() {
  try {
    await post("/api/setup/wizard-done");
  } catch (error) {
    showError(error, { step: "мастер настройки" });
    return;
  }
  location.hash = "#/chat";
  window.dispatchEvent(new Event("tars:authorized"));
}
```

## File: tars/server/static/js/save_file.js
```javascript
/* Сохранение файла с выбором места: диалог «Сохранить как» вместо тихой загрузки. */

import { el } from "./ui.js";

/* Окно «Сохранить как» есть в Chromium и в окне программы (WebView2). */
function canPick() {
  return typeof window.showSaveFilePicker === "function";
}

/* Имя файла из заголовка Content-Disposition, иначе из адреса. */
function nameFrom(response, fallback) {
  const raw = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(raw);
  const plain = /filename="?([^";]+)"?/i.exec(raw);
  if (encoded) return decodeURIComponent(encoded[1]);
  if (plain) return plain[1];
  return fallback || "TARS-файл";
}

/* Отмену диалога отличаем от ошибки: пользователь просто закрыл окно. */
function isAbort(error) {
  return Boolean(error) && error.name === "AbortError";
}

/**
 * Мост окна программы: настоящее системное окно «Сохранить как».
 * В веб-просмотрщике окна браузерный диалог сохранения недоступен, файл
 * молча уходил в служебную папку.
 */
export async function nativeSave(name, blob) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || typeof api.save_file !== "function") return null;
  const data = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
  const saved = await api.save_file(name, data);
  if (!saved) return null;
  return { name: String(saved).split(/[\\/]/).pop() || name, size: blob.size };
}

/**
 * Скачивает файл и предлагает сохранить его в выбранную папку.
 * suggested — имя файла по умолчанию, accept — фильтр расширений.
 * Возвращает { name, size } или null, если пользователь отменил сохранение.
 */
export async function saveFile(url, options = {}) {
  const suggested = options.suggested || "TARS-файл";
  const accept = options.accept || { "application/octet-stream": [""] };
  const headers = new Headers();
  const token = localStorage.getItem("tars_token") || "";
  if (token) headers.set("X-TARS-Token", token);
  const response = await fetch(url, { credentials: "same-origin", headers });
  if (!response.ok) {
    let message = "";
    try {
      const data = await response.json();
      message = data && data.message ? data.message : "";
    } catch (error) {
      message = "";
    }
    throw new Error(message || `Программа ответила ошибкой ${response.status}.`);
  }
  const blob = await response.blob();
  const name = nameFrom(response, suggested);
  const native = await nativeSave(name, blob);
  if (native) return native;
  if (canPick()) {
    try {
      const handle = await window.showSaveFilePicker({
        suggestedName: name,
        types: [{ description: options.description || "Файл ТАРС", accept }],
      });
      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();
      return { name: handle.name, size: blob.size };
    } catch (error) {
      if (isAbort(error)) return null;
      // Диалог недоступен (например, отказ браузера): качаем как обычно.
    }
  }
  const objectUrl = URL.createObjectURL(blob);
  const link = el(`<a></a>`);
  link.href = objectUrl;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
  return { name, size: blob.size };
}

export { canPick };
```

## File: tars/server/static/js/settings_about.js
```javascript
/* Настройки: о программе. Версия, порт, папка данных, журнал ошибок. */

import { get, post } from "./api.js";
import { el, qs, showError, copy, info } from "./ui.js";
import { icon } from "./icons.js";

function line(key, value) {
  return `<div class="item"><div class="body">
    <div class="title">${key}</div><div class="sub"></div></div></div>`;
}

export default async function render(screen) {
  let health = {};
  let settings = {};
  try {
    health = await get("/api/health");
    settings = await get("/api/settings");
  } catch (error) {
    showError(error, { step: "о программе" });
    return;
  }
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>О программе</h1>
        <p class="lede">ТАРС работает на этом компьютере. Все данные лежат
          в папке Data рядом с программой: база, печать, файлы, ключи, журнал.</p>
      </header>
      <div class="list" id="facts"></div>
      <div class="card">
        <h3>Журнал ошибок</h3>
        <p class="muted">Последние строки Data/tars_error.log.
          Значения ключей в журнал не попадают.</p>
        <button id="errors">Показать журнал</button>
        <button id="copy-log">Скопировать</button>
        <pre class="mono" id="log"></pre>
      </div>
      <div class="card">
        <h3>Справка</h3>
        <p class="muted">Раздел «Как пользоваться» открывается отдельным
          экраном с примерами запросов.</p>
        <button id="guide">Открыть справку</button>
        <button id="diag">Открыть диагностику</button>
      </div>
      <div class="card">
        <h3>Первая настройка</h3>
        <p class="muted">Мастер настройки проведёт по шагам заново: связь, ключи,
          модель, реквизиты. Настройки, печать и файлы остаются на месте.</p>
        <button id="wizard-again">Пройти настройку заново</button>
      </div>
    </section>`));

  const facts = qs(screen, "#facts");
  const rows = [
    [`${icon("spark", "icon")} Версия`, `${health.version} (этап ${health.stage})`],
    [`${icon("wifi", "icon")} Порт`, String(health.port || "—")],
    [`${icon("box", "icon")} Папка данных`, settings.settings ? settings.settings.data_dir : ""],
    [`${icon("search", "icon")} Модель`, settings.settings ? settings.settings.model_id : ""],
    ["Правила и агенты", `правил ${health.memory_rules}`],
    ["База данных", health.db ? "на месте" : "не найдена"],
  ];
  for (const [key, value] of rows) {
    const node = el(line(key, value));
    node.querySelector(".sub").append(document.createTextNode(value));
    facts.appendChild(node);
  }

  let lastText = "";
  qs(screen, "#errors").onclick = async () => {
    try {
      const result = await get("/api/errors?limit=50");
      lastText = (result.lines || []).join("\n");
      qs(screen, "#log").textContent = lastText || "Журнал пуст.";
    } catch (error) {
      showError(error, { step: "журнал" });
    }
  };
  qs(screen, "#copy-log").onclick = async () => {
    const done = await copy(lastText);
    info(done ? "Журнал скопирован."
      : "Не получилось скопировать журнал. Скопируйте текст выделением.");
  };
  qs(screen, "#guide").onclick = () => { location.hash = "#/guide"; };
  qs(screen, "#diag").onclick = () => { location.hash = "#/diag"; };
  qs(screen, "#wizard-again").onclick = async () => {
    try {
      await post("/api/setup/onboarding", { done: false });
      info("Мастер настройки открывается заново.");
      location.hash = "#/onboarding";
    } catch (error) {
      showError(error, { step: "первая настройка" });
    }
  };
}
```

## File: tars/server/static/js/settings_backup.js
```javascript
/* Настройки: резервная копия всех данных программы. */

import { get, getToken } from "./api.js";
import { el, qs, info, showError, toast } from "./ui.js";
import { icon } from "./icons.js";
import { saveFile, nativeSave } from "./save_file.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Резервная копия</h1>
      <p class="lede">Один архив хранит всё: переписку, документы, печать,
        справочники и настройки. Сохраняйте копию на другой диск или в облако,
        чтобы вернуть данные при поломке или на новом компьютере.</p>
    </header>
    <div class="card">
      <h3>Папка данных</h3>
      <p class="muted">Программа работает с этой папкой. Архив делает её копию.</p>
      <p class="mono" id="path">Смотрю…</p>
    </div>
    <div class="card">
      <h3>Сделать копию</h3>
      <p class="muted">Нажмите кнопку: программа соберёт архив и откроет окно
        «Сохранить как» — вы сами выберете папку и имя файла
        <span class="mono">TARS-копия-дата-время.zip</span>.
        Программа продолжает работать, данные не меняются.</p>
      <button class="primary" id="download">
        ${icon("download", "icon")}Скачать резервную копию</button>
      <p class="muted" id="backup-status"></p>
    </div>
    <div class="card">
      <h3>Восстановить из копии</h3>
      <p class="muted">Выберите архив, который сделали раньше. Файл до 2 ГБ.</p>
      <p class="muted" id="warning">Внимание: текущие данные будут заменены
        данными из архива. Программа сохранит старую папку под именем
        «старая-дата-время» и перезапустится.</p>
      <div class="field">
        <label for="confirm">
          <input type="checkbox" id="confirm">
          Я понимаю, что текущие данные будут заменены</label>
      </div>
      <div class="row">
        <button id="pick">Выбрать архив</button>
        <button class="danger" id="restore" disabled>Восстановить</button>
      </div>
      <input type="file" id="file" accept=".zip,application/zip" tabindex="-1"
        style="position:absolute;width:1px;height:1px;opacity:0">
      <p class="muted" id="restore-status"></p>
    </div>
    <div class="card">
      <h3>Куда сохранять и как часто</h3>
      <ul class="muted">
        <li>Держите копию не на этом компьютере: внешний диск, флешка
          или облако (Яндекс.Диск).</li>
        <li>Делайте копию раз в неделю, а после крупной работы,
          например ввода сотрудников или годового отчёта, сразу в тот же день.</li>
        <li>Название архива содержит дату и время: оставляйте несколько копий,
          тогда можно вернуться к состоянию на нужный день.</li>
        <li>Проверяйте архив: откройте папку с ним и убедитесь, что размер
          не ноль и файл на месте.</li>
      </ul>
    </div>
  </section>`;
}

function headers() {
  const result = new Headers();
  const token = getToken();
  if (token) {
    result.set("X-TARS-Token", token);
  }
  return result;
}

async function readError(response) {
  let message = "";
  try {
    const data = await response.json();
    message = data && data.message ? data.message : "";
  } catch (error) {
    message = "";
  }
  return message || `Программа ответила ошибкой ${response.status}.`;
}

function megabytes(size) {
  return (size / 1048576).toFixed(1);
}

function uploadArchive(file, onProgress) {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file, file.name);
    const request = new XMLHttpRequest();
    request.open("POST", "/api/backup/restore");
    request.withCredentials = true;
    const token = getToken();
    if (token) {
      request.setRequestHeader("X-TARS-Token", token);
    }
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress(event.loaded, event.total);
      }
    };
    request.onerror = () => {
      reject(new Error("Нет связи с программой. Проверьте, что ТАРС запущен."));
    };
    request.onload = () => {
      let data = {};
      try {
        data = JSON.parse(request.responseText || "{}");
      } catch (error) {
        data = {};
      }
      if (request.status >= 200 && request.status < 300 && data.ok !== false) {
        resolve(data);
        return;
      }
      const problem = new Error(
        data.message || `Программа ответила ошибкой ${request.status}.`
      );
      problem.status = request.status;
      reject(problem);
    };
    request.send(form);
  });
}

async function loadPath(host) {
  try {
    const body = await get("/api/backup/path");
    qs(host, "#path").textContent = body.path || "Папка не определена.";
  } catch (error) {
    qs(host, "#path").textContent = "Папка не определена.";
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  await loadPath(screen);

  qs(screen, "#download").onclick = async () => {
    const status = qs(screen, "#backup-status");
    status.textContent = "Собираю архив и файл базы…";
    try {
      const response = await fetch("/api/backup/create", {
        method: "POST",
        credentials: "same-origin",
        headers: headers(),
      });
      if (!response.ok) {
        showError(new Error(await readError(response)), { step: "резервная копия" });
        status.textContent = "";
        return;
      }
      // Диалог «Сохранить как»: папку и имя файла выбирает пользователь.
      const blob = await response.blob();
      const saved = await saveFromBlob(blob, response, status);
      if (saved === null) return;
      status.textContent = `Готово: ${saved.name}, ${megabytes(saved.size)} МБ. ` +
        "Сохранено туда, куда вы выбрали.";
    } catch (error) {
      showError(error, { step: "резервная копия" });
      status.textContent = "";
    }
  };

  // Сохранение архива из ответа программы: выбор места, иначе обычная загрузка.
  async function saveFromBlob(blob, response, status) {
    const raw = response.headers.get("Content-Disposition") || "";
    const encoded = /filename\*=UTF-8''([^;]+)/i.exec(raw);
    const plain = /filename="?([^";]+)"?/i.exec(raw);
    let name = encoded ? decodeURIComponent(encoded[1]) : "";
    if (!name && plain) name = plain[1];
    if (!name) {
      const now = new Date();
      const pad = (value) => String(value).padStart(2, "0");
      name = `TARS-копия-${now.getFullYear()}-${pad(now.getMonth() + 1)}-` +
        `${pad(now.getDate())}-${pad(now.getHours())}-${pad(now.getMinutes())}.zip`;
    }
    const size = Number(response.headers.get("X-TARS-Backup-Bytes") || blob.size);
    // Окно программы: системный диалог сохранения, иначе браузерный.
    const native = await nativeSave(name, blob);
    if (native) return { name: native.name, size };
    if (typeof window.showSaveFilePicker === "function") {
      try {
        const handle = await window.showSaveFilePicker({
          suggestedName: name,
          types: [{
            description: "Архив резервной копии ТАРС",
            accept: { "application/zip": [".zip"] },
          }],
        });
        const writable = await handle.createWritable();
        await writable.write(blob);
        await writable.close();
        return { name: handle.name, size };
      } catch (error) {
        if (error && error.name === "AbortError") {
          status.textContent = "Сохранение отменено.";
          return null;
        }
        // Окно выбора недоступно: качаем файл обычной ссылкой.
      }
    }
    const url = URL.createObjectURL(blob);
    const link = el(`<a></a>`);
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    return { name, size };
  }

  const gate = () => {
    qs(screen, "#restore").disabled = !qs(screen, "#confirm").checked;
  };
  qs(screen, "#confirm").onchange = gate;

  const fileInput = qs(screen, "#file");
  let chosen = null;

  qs(screen, "#pick").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    chosen = fileInput.files && fileInput.files[0] ? fileInput.files[0] : null;
    const status = qs(screen, "#restore-status");
    if (!chosen) {
      status.textContent = "";
      gate();
      return;
    }
    if (!qs(screen, "#confirm").checked) {
      status.textContent = "Поставьте отметку «Я понимаю, что текущие " +
        "данные будут заменены», затем нажмите «Восстановить».";
      gate();
      return;
    }
    status.textContent = `Выбран файл: ${chosen.name}. ` +
      "Нажмите «Восстановить».";
    gate();
  };

  qs(screen, "#restore").onclick = async () => {
    if (!qs(screen, "#confirm").checked) {
      info("Поставьте отметку «Я понимаю, что текущие данные будут заменены».");
      return;
    }
    if (!chosen) {
      info("Выберите архив: нажмите «Выбрать архив».");
      return;
    }
    const status = qs(screen, "#restore-status");
    qs(screen, "#restore").disabled = true;
    status.textContent = "Загружаю архив… Файл до 2 ГБ, ждите.";
    try {
      await uploadArchive(chosen, (loaded, total) => {
        status.textContent = `Загружено ${megabytes(loaded)} из ${megabytes(total)} МБ…`;
      });
      status.textContent = "Данные восстановлены. Программа перезапустится.";
      toast("Данные восстановлены. Программа перезапустится.", "info", "", 6000);
      setTimeout(() => location.reload(), 3000);
    } catch (error) {
      showError(error, { step: "резервная копия" });
      status.textContent = "Восстановление не удалось. Данные не изменились.";
      gate();
    }
  };
}
```

## File: tars/server/static/js/settings_commands.js
```javascript
/* Настройки: свои команды чата. Имя без «/» и текст, который уйдёт агенту. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `
    <section class="panel">
      <header>
        <h1>Команды</h1>
        <p class="lede">Своя команда — это имя и текст запроса. Наберите в чате
          «/имя», и программа отправит агенту сохранённый текст.</p>
      </header>
      <div class="card">
        <h3>Новая команда</h3>
        <div class="field"><label for="cmd-name">Имя команды, без «/»</label>
          <input id="cmd-name" placeholder="смета"></div>
        <div class="field"><label for="cmd-text">Что делать</label>
          <textarea id="cmd-text" rows="4"
            placeholder="Составь смету на кабель ВВГнг 100 м"></textarea></div>
        <button class="primary" id="cmd-add">Сохранить команду</button>
        <p class="muted">Имя из букв, цифр, «_» и «-». Имена встроенных команд
          (/clear, /help, /skills) занять нельзя.</p>
      </div>
      <h2 style="margin:16px 0 8px">Сохранённые команды</h2>
      <div class="list" id="commands"></div>
    </section>`;
}

async function loadCommands(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/commands");
  } catch (error) {
    showError(error, { step: "команды" });
    return;
  }
  if (!data.commands.length) {
    host.appendChild(el(`<p class="muted">Своих команд пока нет. Добавьте первую.</p>`));
    return;
  }
  for (const item of data.commands) {
    const node = el(`<div class="item">
      <div class="body"><div class="title"></div>
        <div class="sub"></div></div>
      <div class="row"></div>
    </div>`);
    node.querySelector(".title").append(document.createTextNode(`/${item.name}`));
    node.querySelector(".sub").append(document.createTextNode(item.prompt || ""));
    const row = qs(node, ".row");
    const edit = el(`<button>${icon("edit", "icon")}Править</button>`);
    edit.onclick = () => editCommand(item, host);
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      try {
        await del(`/api/commands/${item.id}`);
        info("Команда убрана.");
        await loadCommands(host);
      } catch (error) {
        showError(error, { step: "команды" });
      }
    };
    row.appendChild(edit);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function editCommand(command, host) {
  const { modal } = await import("./ui.js");
  const fresh = !command.id;
  const box = await modal(
    fresh ? "Новая команда" : `Команда: ${command.name}`,
    `<div class="field"><label for="c-name">Имя команды, без «/»</label>
       <input id="c-name"></div>
     <div class="field"><label for="c-text">Что делать</label>
       <textarea id="c-text" rows="6"></textarea></div>
     <div class="row" data-actions></div>`
  );
  const nameField = qs(box, "#c-name");
  const textField = qs(box, "#c-text");
  nameField.value = command.name || "";
  textField.value = command.prompt || "";
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Сохранить</button>`);
  save.onclick = async () => {
    const name = nameField.value.trim();
    const prompt = textField.value;
    if (!name || !prompt.trim()) {
      showError(new Error("Укажите имя команды и текст."), { step: "команды" });
      return;
    }
    try {
      if (fresh) {
        await post("/api/commands", { name, prompt });
      } else {
        await put(`/api/commands/${command.id}`, { name, prompt });
      }
      info("Команда сохранена.");
      document.getElementById("modal").hidden = true;
      await loadCommands(host);
    } catch (error) {
      showError(error, { step: "команды" });
    }
  };
  row.appendChild(save);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  await loadCommands(qs(screen, "#commands"));

  qs(screen, "#cmd-add").onclick = async () => {
    const name = qs(screen, "#cmd-name").value.trim();
    const prompt = qs(screen, "#cmd-text").value;
    if (!name || !prompt.trim()) {
      showError(new Error("Укажите имя команды и текст."), { step: "команды" });
      return;
    }
    try {
      await post("/api/commands", { name, prompt });
      qs(screen, "#cmd-name").value = "";
      qs(screen, "#cmd-text").value = "";
      info("Команда сохранена. В чате наберите «/" + name + "».");
      await loadCommands(qs(screen, "#commands"));
    } catch (error) {
      showError(error, { step: "команды" });
    }
  };
}

export { loadCommands };
```

## File: tars/server/static/js/settings_data.js
```javascript
/* Настройки: реквизиты ИП, сотрудники, печать и подпись. */

import { get, post, del, upload } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function page(title, lede, body) {
  return `<section class="panel">
    <header><h1>${title}</h1><p class="lede">${lede}</p></header>
    ${body}</section>`;
}

function row(label, name, value = "", type = "text") {
  return `<div class="field"><label for="o-${name}">${label}</label>
    <input id="o-${name}" name="${name}" type="${type}" value="${value}"></div>`;
}

export async function org(screen) {
  let data = {};
  try {
    data = await get("/api/org");
  } catch (error) {
    showError(error, { step: "реквизиты" });
    return;
  }
  const org = data.org || {};
  const labels = data.labels || {};
  // Файлы организации, включая выписку ЕГРИП, живут в карточке документов
  // с загрузкой, а не текстовыми полями в общей сетке реквизитов.
  const fields = Object.keys(labels).filter(
    (key) => key !== "egrip_file" && key !== "egrip_expires");
  const inputs = fields.map((key) => row(labels[key], key,
    String(org[key] || "").replace(/"/g, ""))).join("");
  screen.appendChild(el(page("Организация",
    "Реквизиты ИП программа вставляет в документы сама. " +
    "Заполните один раз, дальше она помнит их.", `
    <div class="card"><div class="form-grid">${inputs}</div>
      <button class="primary" id="save">Сохранить реквизиты</button>
      <button class="ghost" id="cancel">Отменить изменения</button>
    </div>
    <div class="card"><h3>Документы организации</h3>
      <p class="muted">Выписка ЕГРИП, устав, свидетельства, лицензии и прочие файлы.
        Агент видит этот список и сможет приложить нужный файл к письму.</p>
      <div id="org-files"></div>
      <div class="field"><label for="org-file">Файл документа</label>
        <input id="org-file" type="file"></div>
      <button class="primary" id="org-upload">Прикрепить документ</button>
      <div class="field"><label for="egrip-expires">Выписка ЕГРИП действует до</label>
        <input id="egrip-expires" type="text" placeholder="например, 28.05.2026"></div>
      <button id="egrip-save-date">Сохранить срок</button></div>`)));
  const expiresInput = qs(screen, "#egrip-expires");
  if (expiresInput) expiresInput.value = org.egrip_expires || "";
  qs(screen, "#egrip-save-date").onclick = async () => {
    try {
      await post("/api/org", {
        egrip_expires: qs(screen, "#egrip-expires").value.trim(),
      });
      info("Срок выписки сохранён.");
    } catch (error) {
      showError(error, { step: "выписка ЕГРИП" });
    }
  };
  const paintOrgFiles = (items) => {
    const host = qs(screen, "#org-files");
    if (!host) return;
    clear(host);
    if (!items || !items.length) {
      host.appendChild(el(`<p class="muted">Документов пока нет.</p>`));
      return;
    }
    for (const item of items) {
      const sizeKb = Math.max(1, Math.round((item.size || 0) / 1024));
      host.appendChild(el(`<p>${item.name} <span class="muted">· ${sizeKb} КБ</span></p>`));
    }
  };
  get("/api/org/files").then((data) => paintOrgFiles(data.files || []))
    .catch(() => paintOrgFiles([]));
  qs(screen, "#org-upload").onclick = async () => {
    const file = qs(screen, "#org-file").files[0];
    if (!file) {
      showError(new Error("Выберите файл документа."), { step: "документы организации" });
      return;
    }
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await upload("/api/org/files", form);
      paintOrgFiles(result.files || []);
      info("Документ прикреплён к организации.");
    } catch (error) {
      showError(error, { step: "документы организации" });
    }
  };
  const cancel = qs(screen, "#cancel");
  cancel.onclick = async () => {
    const fresh = await get("/api/org");
    for (const key of Object.keys(fresh.labels || {})) {
      const input = qs(screen, `#o-${key}`);
      if (input) input.value = fresh.org[key] || "";
    }
    info("Изменения отменены.");
  };
  qs(screen, "#save").onclick = async () => {
    const payload = {};
    for (const key of fields) {
      const input = qs(screen, `#o-${key}`);
      payload[key] = input.value.trim();
    }
    try {
      await post("/api/org", payload);
      info("Реквизиты сохранены.");
    } catch (error) {
      showError(error, { step: "реквизиты" });
    }
  };
}

export async function staff(screen) {
  let data = {};
  try {
    data = await get("/api/employees");
  } catch (error) {
    showError(error, { step: "сотрудники" });
    return;
  }
  const labels = data.labels || {};
  const fields = ["full_name", "position", "passport_series", "passport_number",
    "passport_issued_by", "passport_issued_at", "passport_code", "birth_date",
    "phone", "car"];
  const inputs = fields.map((key) =>
    row(labels[key] || key, `e-${key}`, "")).join("");
  screen.appendChild(el(page("Сотрудники",
    "Карточки людей: документы прикладываются к карточке и попадают " +
    "в базу знаний.", `
    <div class="card"><h3>Новый сотрудник</h3>
      <div class="form-grid">${inputs}</div>
      <button class="primary" id="add">Добавить сотрудника</button></div>
    <div class="list" id="list"></div>`)));

  async function load() {
    const host = qs(screen, "#list");
    if (!host || !host.isConnected) return;
    clear(host);
    const fresh = await get("/api/employees");
    if (!fresh.employees.length) {
      host.appendChild(el(`<p class="muted">Сотрудников пока нет.</p>`));
      return;
    }
    for (const person of fresh.employees) {
      const node = el(`<div class="item">
        <div class="body"><div class="title">${person.full_name}</div>
        <div class="sub">${person.position || "должность не указана"}</div></div>
        <div class="row"></div></div>`);
      const rowHost = qs(node, ".row");
      const docs = el(`<button>${icon("file", "icon")}Документы</button>`);
      docs.onclick = () => openPerson(person.id, person.full_name);
      const remove = el(`<button class="danger">${icon("trash", "icon")}</button>`);
      remove.onclick = async () => {
        await del(`/api/employees/${person.id}`);
        info("Сотрудник убран из списка.");
        await load();
      };
      rowHost.appendChild(docs);
      rowHost.appendChild(remove);
      host.appendChild(node);
    }
  }

  async function openPerson(id, name) {
    const { modal } = await import("./ui.js");
    const data2 = await get(`/api/employees/${id}`);
    const docs = (data2.docs || []).map((doc) => `<li>${doc.title ||
      doc.doc_type || "документ"}${doc.expires_at
        ? ` · до ${doc.expires_at}` : ""}</li>`).join("");
    const box = await modal(`Сотрудник: ${name}`,
      `<ul class="guide-list">${docs || "<li>Документов нет.</li>"}</ul>
       <div class="field"><label for="doc">Файл документа</label>
       <input id="doc" type="file"></div>
       <div class="row" data-actions></div>`);
    const rowHost = qs(box, "[data-actions]");
    const attach = el(`<button class="primary">Прикрепить</button>`);
    attach.onclick = async () => {
      const file = qs(box, "#doc").files[0];
      if (!file) {
        showError(new Error("Выберите файл."), { step: "вложения" });
        return;
      }
      const form = new FormData();
      form.append("file", file);
      form.append("doc_type", "документ");
      try {
        await upload(`/api/employees/${id}/docs`, form);
        info("Документ прикреплён.");
        document.getElementById("modal").hidden = true;
        await load();
      } catch (error) {
        showError(error, { step: "вложения" });
      }
    };
    rowHost.appendChild(attach);
  }

  qs(screen, "#add").onclick = async () => {
    const payload = {};
    for (const key of fields) {
      const input = qs(screen, `#e-${key}`);
      if (input && input.value.trim()) payload[key] = input.value.trim();
    }
    if (!payload.full_name) {
      showError(new Error("Укажите ФИО сотрудника."), { step: "сотрудники" });
      return;
    }
    try {
      await post("/api/employees", payload);
      info("Сотрудник добавлен.");
      await load();
    } catch (error) {
      showError(error, { step: "сотрудники" });
    }
  };
  await load();
}

const STAMP_KINDS = [
  { kind: "stamp", title: "Печать", done: "Печать загружена." },
  { kind: "signature", title: "Подпись", done: "Подпись загружена." },
  { kind: "both", title: "Печать и подпись вместе",
    done: "Печать и подпись вместе загружены." },
];

export async function stamps(screen) {
  const state = await get("/api/stamps");
  const data = state.stamps || {};
  screen.appendChild(el(page("Печать и подпись",
    "Подходит PNG, JPG, WEBP, BMP, PDF (первая страница) или DOCX с картинкой. " +
    "Белый фон бумаги программа делает прозрачным сама. " +
    "Вариант «Печать и подпись вместе» — одна картинка на всё: " +
    "программа ставит её на место М.П. и подписи.", `
    <div class="grid two" id="grid"></div>`)));
  const grid = qs(screen, "#grid");
  for (const item of STAMP_KINDS) {
    const kind = item.kind;
    const saved = data[kind];
    const card = el(`<div class="card">
      <h3>${item.title}</h3>
      <div class="thumb-box"></div>
      <div class="field"><label for="f-${kind}">Файл</label>
        <input id="f-${kind}" type="file"
          accept="image/png,image/jpeg,image/webp,image/bmp,application/pdf,.docx"></div>
      <button class="primary" id="u-${kind}">Загрузить</button>
      <p class="muted" id="m-${kind}"></p></div>`);
    const thumb = qs(card, ".thumb-box");
    const message = qs(card, `#m-${kind}`);
    if (saved) {
      thumb.appendChild(el(`<img src="${saved.preview_dark}" alt="превью"
        style="max-width:100%;border-radius:8px;background:#0F172A">`));
      message.textContent = "Файл загружен.";
    } else {
      thumb.appendChild(el(`<p class="muted">Файла нет.</p>`));
    }
    qs(card, `#u-${kind}`).onclick = async () => {
      const file = qs(card, `#f-${kind}`).files[0];
      if (!file) {
        showError(new Error("Выберите файл: PNG, JPG, WEBP, BMP, PDF или DOCX."), {
          step: "печать и подпись",
          hint: "PDF подойдёт с первой страницы, DOCX — с картинкой внутри. "
            + "Наклон программа выровняет сама.",
        });
        return;
      }
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      try {
        await upload("/api/stamps", form);
        info(item.done);
        const fresh = await get("/api/stamps");
        const updated = fresh.stamps[kind];
        clear(thumb);
        if (updated) {
          thumb.appendChild(el(`<img src="${updated.preview_dark}" alt="превью"
            style="max-width:100%;border-radius:8px;background:#0F172A">`));
        }
        message.textContent = "Файл загружен.";
      } catch (error) {
        showError(error, { step: "печать и подпись" });
      }
    };
    grid.appendChild(card);
  }
}

export default org;
```

## File: tars/server/static/js/settings_keys.js
```javascript
/* Настройки: ключи. Поле ввода и сохранение, значения остаются скрытыми. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";

const LABELS = {
  ROUTERAI_API_KEY: "Ключ RouterAI",
  ROSTENDER_API_KEY: "Ключ РосТендера",
  YANDEX_EMAIL: "Адрес Яндекс.Почты",
  YANDEX_APP_PASSWORD: "Пароль приложения Яндекс.Почты",
};

function shell() {
  return `<section class="panel">
    <header>
      <h1>Ключи</h1>
      <p class="lede">Ключ хранится зашифрованным. Программа показывает только
        маску, само значение она никому не отдаёт.</p>
    </header>
    <div class="card">
      <h3>Сохранённые ключи</h3>
      <div class="list" id="keys"></div>
    </div>
    <div class="card">
      <h3>Состояние ключа провайдера</h3>
      <div class="list" id="key-watch"></div>
    </div>
    <div class="card">
      <h3>Новый ключ</h3>
      <div class="form-grid">
        <div class="field"><label for="key-name">Какой ключ</label>
          <select id="key-name"></select></div>
        <div class="field"><label for="key-value">Значение</label>
          <input id="key-value" type="password"
            placeholder="вставьте ключ"></div>
      </div>
      <button class="primary" id="key-save">Сохранить ключ</button>
    </div>
  </section>`;
}

async function loadKeys(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/settings");
  } catch (error) {
    showError(error, { step: "ключи" });
    return;
  }
  const items = (data.settings ? data.settings.keys : []) || [];
  for (const item of items) {
    const name = document.createTextNode(
      `${LABELS[item.name] || item.name} (${item.name})`);
    const state = el(item.filled
      ? `<span class="badge ok"></span>`
      : `<span class="badge bad">не задан</span>`);
    if (item.filled) {
      state.append(document.createTextNode(item.mask));
    }
    const node = el(`<div class="item"><div class="body">
      <div class="title"></div></div></div>`);
    qs(node, ".title").append(name);
    qs(node, ".body").append(state);
    host.appendChild(node);
  }
}

const WATCH_BADGE = {
  ok: `<span class="badge ok">в порядке</span>`,
  warn: `<span class="badge warn">внимание</span>`,
  error: `<span class="badge bad">баланс израсходован</span>`,
  unknown: `<span class="badge">проверка…</span>`,
};

async function loadWatch(host, fresh) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get(fresh ? "/api/keys/watch?force=1" : "/api/keys/watch");
  } catch (error) {
    host.appendChild(el(
      `<p class="muted">Состояние ключа недоступно: программа не ответила.</p>`));
    return;
  }
  const state = data.key_watch || {};
  const level = WATCH_BADGE[state.level] ? state.level : "unknown";
  const node = el(`<div class="item"><div class="body">
    <div class="title"></div>
    <div class="sub"></div></div></div>`);
  const title = qs(node, ".title");
  title.append(document.createTextNode(
    (state.name || state.provider || "API-ключ провайдера") + ": "));
  title.append(el(WATCH_BADGE[level]));
  const line = level === "ok"
    ? `ключ в порядке: ${state.digits || "цифр нет"}`
    : `${state.message || "состояние ключа неизвестно"}`;
  const extra = level === "ok" || !state.digits
    ? ""
    : ` (${state.digits})`;
  qs(node, ".sub").append(document.createTextNode(line + extra));
  host.appendChild(node);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#keys");
  const watch = qs(screen, "#key-watch");
  const select = qs(screen, "#key-name");
  for (const name of Object.keys(LABELS)) {
    select.appendChild(el(
      `<option value="${name}">${LABELS[name]}</option>`));
  }
  await loadKeys(host);
  await loadWatch(watch);

  qs(screen, "#key-save").onclick = async () => {
    const name = select.value;
    const value = qs(screen, "#key-value").value.trim();
    if (!value) {
      showError(new Error("Введите значение ключа."), {
        step: "ключи",
        hint: "Поле значения пустое. Скопируйте ключ из личного кабинета.",
      });
      return;
    }
    const button = qs(screen, "#key-save");
    button.disabled = true;
    try {
      await post("/api/secrets", { name, value });
      qs(screen, "#key-value").value = "";
      info("Ключ сохранён.");
      await loadKeys(host);
      // Ключ новый, поэтому цифры перечитываем у провайдера, не из кэша.
      await loadWatch(watch, true);
    } catch (error) {
      showError(error, { step: "ключи" });
    } finally {
      button.disabled = false;
    }
  };
}
```

## File: tars/server/static/js/settings_mail.js
```javascript
/* Настройки: Яндекс.Почта. Проверка входа, письма, отправка с подтверждением. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Почта</h1>
      <p class="lede">Вход по паролю приложения Яндекс.Почты. Письмо
        отправляется только после нажатия кнопки «Отправить».</p>
    </header>
    <div class="row">
      <button class="primary" id="check">Проверить подключение</button>
      <button id="inbox">Показать новые письма</button>
    </div>
    <div class="list" id="letters" style="margin-top:12px"></div>
    <div class="card">
      <h3>Закупки из писем РосТендера</h3>
      <p class="muted">Программа сама проверяет письма с сайта rostender.info.
        Новые закупки она складывает в «Настройки → Следить за закупками →
        Закупки из писем», и каждую закупку видно в чате
        «Слеждение за закупками». Каждая закупка приходит один раз.</p>
      <label class="ctx-toggle" for="tender-letters">
        <input type="checkbox" id="tender-letters">
        Показывать закупки из писем РосТендера в чате
        «Слежение за закупками»
      </label>
    </div>
    <div class="card">
      <h3>Новое письмо</h3>
      <div class="form-grid">
        <div class="field"><label for="to">Кому</label>
          <input id="to" placeholder="zakaz@example.com"></div>
        <div class="field"><label for="subject">Тема</label>
          <input id="subject"></div>
      </div>
      <div class="field"><label for="body">Текст</label>
        <textarea id="body"></textarea></div>
      <div class="row">
        <button id="preview">Показать письмо</button>
        <button class="primary" id="send">Отправить письмо</button>
      </div>
      <pre class="mono" id="out"></pre>
    </div>
    <div class="card"><h3>Ключи почты</h3>
      <p class="muted">Адрес и пароль приложения меняются в разделе
        «Настройки → Ключи». Значения хранятся зашифрованными,
        в ответах видна только маска.</p>
      <div id="keys"></div></div>
  </section>`;
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  let settings = {};
  try {
    settings = await get("/api/settings");
  } catch (error) {
    showError(error, { step: "настройки" });
  }
  const keys = qs(screen, "#keys");
  for (const item of (settings.settings ? settings.settings.keys : []) || []) {
    if (item.name.includes("YANDEX")) {
      keys.appendChild(el(`<p>${item.name}: ${item.filled
        ? `<span class="badge ok">${item.mask}</span>`
        : '<span class="badge bad">не задан</span>'}</p>`));
    }
  }

  const letters = qs(screen, "#tender-letters");
  const saved = settings.settings ? settings.settings.tender_letters : "";
  letters.checked = saved === "1";
  letters.onchange = async () => {
    try {
      const result = await post("/api/settings/tender-letters",
        { enabled: letters.checked });
      info(result.text || "Настройка писем сохранена.");
    } catch (error) {
      showError(error, { step: "письма РосТендера" });
      letters.checked = saved === "1";
    }
  };

  qs(screen, "#check").onclick = async () => {
    try {
      const result = await post("/api/mail/check", { mode: "connection" });
      info(result.text || "Подключение работает.");
    } catch (error) {
      showError(error, {
        step: "почта",
        hint: "Создайте пароль приложения в Яндекс.Почте и сохраните его "
          + "в «Настройки → Ключи».",
      });
    }
  };

  qs(screen, "#inbox").onclick = async () => {
    const host = qs(screen, "#letters");
    if (!host || !host.isConnected) return;
    clear(host);
    try {
      const result = await post("/api/mail/check", { mode: "inbox", limit: 10 });
      const letters = result.letters || [];
      if (!letters.length) {
        host.appendChild(el(`<p class="muted">Новых писем нет.</p>`));
        return;
      }
      for (const letter of letters) {
        const node = el(`<div class="item"><div class="body">
          <div class="title"></div><div class="sub"></div></div></div>`);
        node.querySelector(".title").append(
          document.createTextNode(letter.subject || "Без темы"));
        node.querySelector(".sub").append(document.createTextNode(
          `${letter.from || ""} · ${letter.date || ""}`));
        host.appendChild(node);
      }
    } catch (error) {
      showError(error, { step: "почта" });
    }
  };

  qs(screen, "#preview").onclick = async () => {
    try {
      const result = await post("/api/mail/preview", {
        to: qs(screen, "#to").value.trim(),
        subject: qs(screen, "#subject").value.trim(),
        body: qs(screen, "#body").value,
      });
      qs(screen, "#out").textContent = result.text;
    } catch (error) {
      showError(error, { step: "письмо" });
    }
  };

  qs(screen, "#send").onclick = async () => {
    const to = qs(screen, "#to").value.trim();
    const subject = qs(screen, "#subject").value.trim();
    const body = qs(screen, "#body").value;
    if (!to || !body.trim()) {
      showError(new Error("Заполните адрес и текст письма."), {
        step: "письмо",
        hint: "Программа не отправит письмо с пустым текстом.",
      });
      return;
    }
    const { modal } = await import("./ui.js");
    const dialog = await modal("Отправить письмо?",
      `<p class="muted">Кому: ${to}</p>
       <p class="muted">Тема: ${subject || "Без темы"}</p>
       <p>Программа отправит письмо сразу после нажатия кнопки.</p>
       <div class="row" data-actions></div>`);
    const rowHost = qs(dialog, "[data-actions]");
    const confirm = el(`<button class="primary">Отправить</button>`);
    confirm.onclick = async () => {
      try {
        const result = await post("/api/mail/send", { to, subject, body });
        info(result.text || "Письмо отправлено.");
        document.getElementById("modal").hidden = true;
      } catch (error) {
        showError(error, { step: "письмо" });
      }
    };
    rowHost.appendChild(confirm);
  };
}
```

## File: tars/server/static/js/settings_memory.js
```javascript
/* Настройки: память и навыки. Правила оформления и файлы SKILL.md. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `
    <section class="panel">
      <header>
        <h1>Память и навыки</h1>
        <p class="lede">Правило запоминается навсегда и работает в каждом
          документе. Навык — это текст с названием, как файл SKILL.md.</p>
      </header>
      <div class="card">
        <h3>Новое правило</h3>
        <div class="field"><label for="rule">Текст правила</label>
          <textarea id="rule" placeholder="шрифт Times New Roman 14, поля 20 мм"></textarea></div>
        <button class="primary" id="rule-add">Запомнить правило</button>
        <p class="muted">То же самое работает голосом в чате:
          «Запомни правило: шрифт 14».</p>
      </div>
      <h2 style="margin:16px 0 8px">Правила</h2>
      <div class="list" id="rules"></div>
      <h2 style="margin:16px 0 8px">Навыки</h2>
      <div class="row">
        <button id="skill-new">Добавить навык</button>
        <button id="prompt">Показать промпт</button>
      </div>
      <div class="list" id="skills" style="margin-top:10px"></div>
    </section>`;
}

async function loadRules(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/memory/rules?enabled_only=false");
  } catch (error) {
    showError(error, { step: "память" });
    return;
  }
  if (!data.rules.length) {
    host.appendChild(el(`<p class="muted">Правил пока нет.</p>`));
    return;
  }
  for (const rule of data.rules) {
    const node = el(`<div class="item">
      <div class="body"><div class="title"></div>
      <div class="sub">источник: ${rule.source || "чат"} · ${rule.created_at || ""}</div></div>
      <div class="row"></div>
    </div>`);
    node.querySelector(".title").append(document.createTextNode(rule.text));
    const row = qs(node, ".row");
    const toggle = el(`<button>${rule.enabled ? "Выключить" : "Включить"}</button>`);
    toggle.onclick = async () => {
      await put(`/api/memory/rules/${rule.id}`, { enabled: !rule.enabled });
      await loadRules(host);
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      await del(`/api/memory/rules/${rule.id}`);
      await loadRules(host);
    };
    row.appendChild(toggle);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function loadSkills(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/memory/skills");
  } catch (error) {
    showError(error, { step: "навыки" });
    return;
  }
  if (!data.skills.length) {
    host.appendChild(el(`<p class="muted">Навыков пока нет. Добавьте первый.</p>`));
    return;
  }
  for (const skill of data.skills) {
    const node = el(`<div class="item">
      <div class="body"><div class="title">${skill.name}</div>
      <div class="sub">${skill.enabled ? "включён" : "выключен"} · ${
        (skill.content || "").slice(0, 120)}</div></div>
      <div class="row"></div>
    </div>`);
    const row = qs(node, ".row");
    const edit = el(`<button>${icon("edit", "icon")}Править</button>`);
    edit.onclick = () => editSkill(skill, host);
    const toggle = el(`<button>${skill.enabled ? "Выключить" : "Включить"}</button>`);
    toggle.onclick = async () => {
      await put(`/api/memory/skills/${skill.id}`, { enabled: !skill.enabled });
      await loadSkills(host);
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      await del(`/api/memory/skills/${skill.id}`);
      await loadSkills(host);
    };
    row.appendChild(edit);
    row.appendChild(toggle);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function editSkill(skill, host) {
  const { modal } = await import("./ui.js");
  const fresh = !skill.id;
  const box = await modal(
    `Навык: ${skill.name}`,
    `<div class="field"><label for="s-name">Название</label>
      <input id="s-name" value="${skill.name.replace(/"/g, "")}"></div>
     <div class="field"><label for="s-text">Текст навыка (SKILL.md)</label>
      <textarea id="s-text" rows="10">${skill.content}</textarea></div>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Сохранить</button>`);
  save.onclick = async () => {
    const name = qs(box, "#s-name").value.trim();
    const content = qs(box, "#s-text").value;
    if (!name || !content.trim()) {
      showError(new Error("Укажите название и текст навыка."), { step: "навыки" });
      return;
    }
    try {
      if (fresh) {
        await post("/api/memory/skills", { name, content });
      } else {
        await put(`/api/memory/skills/${skill.id}`, { name, content });
      }
      info("Навык сохранён.");
      document.getElementById("modal").hidden = true;
      await loadSkills(host);
    } catch (error) {
      showError(error, { step: "навыки" });
    }
  };
  row.appendChild(save);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  await loadRules(qs(screen, "#rules"));
  await loadSkills(qs(screen, "#skills"));

  qs(screen, "#rule-add").onclick = async () => {
    const text = qs(screen, "#rule").value.trim();
    if (!text) {
      showError(new Error("Текст правила пустой."), { step: "память" });
      return;
    }
    try {
      await post("/api/memory/rules", { text });
      qs(screen, "#rule").value = "";
      info("Правило запомнено.");
      await loadRules(qs(screen, "#rules"));
    } catch (error) {
      showError(error, { step: "память" });
    }
  };

  qs(screen, "#skill-new").onclick = () => editSkill(
    { id: 0, name: "Новый навык", content: "", enabled: true },
    qs(screen, "#skills")
  );

  qs(screen, "#prompt").onclick = async () => {
    try {
      const data = await get("/api/memory/prompt");
      const { modal } = await import("./ui.js");
      await modal("Системный промпт",
        `<p class="muted">Токенов: ${data.tokens} из бюджета ${data.budget}.</p>
         <pre class="mono">${data.prompt}</pre>`);
    } catch (error) {
      showError(error, { step: "память" });
    }
  };
}

export { loadSkills };
```

## File: tars/server/static/js/settings_providers.js
```javascript
/* Настройки: провайдеры и модели. Ключи показываются только маской. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info, bytes } from "./ui.js";
import { icon } from "./icons.js";

function form(providers, models) {
  return `
    <section class="panel">
      <header>
        <h1>Провайдеры и модели</h1>
        <p class="lede">Модель выбирается один раз и работает на компьютере
          и на телефоне. Ключ хранится зашифрованным, в ответах видна только маска.</p>
      </header>
      <div class="card">
        <h3>Добавить провайдера</h3>
        <div class="form-grid">
          <div class="field"><label for="p-name">Название</label>
            <input id="p-name" placeholder="RouterAI"></div>
          <div class="field"><label for="p-url">Base URL</label>
            <input id="p-url" placeholder="https://routerai.ru"></div>
          <div class="field"><label for="p-key">Ключ</label>
            <input id="p-key" type="password" placeholder="вставьте ключ"></div>
        </div>
        <button class="primary" id="p-add">Сохранить провайдера</button>
      </div>
      <h2 style="margin:16px 0 8px">Провайдеры</h2>
      <div class="list" id="providers"></div>
      <h2 style="margin:16px 0 8px">Модели</h2>
      <div class="row">
        <input id="q" placeholder="поиск модели" aria-label="Поиск модели">
        <button id="q-go">Найти</button>
        <span class="muted" id="m-count"></span>
      </div>
      <div class="list" id="models"></div>
    </section>`;
}

async function loadProviders(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/providers");
  } catch (error) {
    showError(error, { step: "провайдеры" });
    return;
  }
  if (!data.providers.length) {
    host.appendChild(el(`<p class="muted">Провайдеров пока нет.
      Добавьте первый сверху.</p>`));
    return;
  }
  for (const item of data.providers) {
    const node = el(`<div class="item">
      <div class="body">
        <div class="title">${item.name} ${item.is_active
          ? '<span class="badge ok">активный</span>'
          : '<span class="badge">выключен</span>'}</div>
        <div class="sub">${item.base_url} · ключ: ${item.key_filled
          ? item.key_mask : "не задан"}</div>
      </div>
      <div class="row"></div>
    </div>`);
    const row = qs(node, ".row");
    const activate = el(`<button>${icon("check", "icon")}Выбрать</button>`);
    activate.disabled = item.is_active;
    activate.onclick = async () => {
      try {
        await post(`/api/providers/${item.id}/activate`, {});
        info("Провайдер выбран.");
        await loadProviders(host);
      } catch (error) {
        showError(error, { step: "провайдеры" });
      }
    };
    const test = el(`<button>${icon("play", "icon")}Проверить</button>`);
    test.onclick = async () => {
      test.disabled = true;
      test.textContent = "Проверяю…";
      const result = await post(`/api/providers/${item.id}/test`, {})
        .catch((error) => ({ ok: false, message: error.message }));
      if (result.ok) {
        info(`Связь работает. Моделей получено: ${result.count || 0}.`);
      } else {
        showError(new Error(result.message || "Провайдер не ответил."), {
          step: "проверка провайдера",
          hint: "Проверьте ключ и Base URL. Без интернета проверка не пройдёт.",
        });
      }
      test.disabled = false;
      test.innerHTML = icon("play", "icon") + "Проверить";
      await loadModels(document.getElementById("models"), "");
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      if (!confirm("Убрать провайдера и его модели из кэша?")) return;
      await del(`/api/providers/${item.id}`);
      await loadProviders(host);
    };
    row.appendChild(activate);
    row.appendChild(test);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function loadModels(host, query) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get(`/api/models?q=${encodeURIComponent(query || "")}`);
  } catch (error) {
    showError(error, { step: "модели" });
    return;
  }
  const counter = document.getElementById("m-count");
  if (counter) counter.textContent = `найдено: ${data.count || 0}`;
  if (!data.models.length) {
    host.appendChild(el(`<p class="muted">Моделей нет. Нажмите «Проверить»
      у провайдера, чтобы загрузить список.</p>`));
    return;
  }
  for (const item of data.models.slice(0, 60)) {
    const node = el(`<div class="item">
      <div class="body">
        <div class="title">${item.name || item.model_id}</div>
        <div class="sub">${item.model_id}</div>
      </div>
      <div class="row"></div>
    </div>`);
    const row = qs(node, ".row");
    const choose = el(`<button class="primary">Выбрать</button>`);
    choose.onclick = async () => {
      try {
        await post("/api/models/select", { model_id: item.model_id });
        info(`Модель выбрана: ${item.model_id}. Изменение видно и на телефоне.`);
      } catch (error) {
        showError(error, { step: "модель" });
      }
    };
    row.appendChild(choose);
    host.appendChild(node);
  }
}

export default async function render(screen) {
  const node = el(form());
  screen.appendChild(node);
  await loadProviders(qs(screen, "#providers"));
  await loadModels(qs(screen, "#models"), "");

  qs(screen, "#p-add").onclick = async () => {
    const name = qs(screen, "#p-name").value.trim();
    const base_url = qs(screen, "#p-url").value.trim();
    const api_key = qs(screen, "#p-key").value.trim();
    if (!name || !base_url) {
      showError(new Error("Укажите название и Base URL провайдера."), {
        step: "провайдеры",
        hint: "Base URL берётся из личного кабинета провайдера моделей.",
      });
      return;
    }
    try {
      await post("/api/providers", { name, base_url, api_key });
      qs(screen, "#p-key").value = "";
      info("Провайдер сохранён. Нажмите «Проверить», чтобы загрузить модели.");
      await loadProviders(qs(screen, "#providers"));
    } catch (error) {
      showError(error, { step: "провайдеры" });
    }
  };

  qs(screen, "#q-go").onclick = () => {
    loadModels(qs(screen, "#models"), qs(screen, "#q").value);
  };
}
```

## File: tars/server/static/js/settings_schedule.js
```javascript
/* Настройки: ежедневная подборка закупок. */

import { get, post, del } from "./api.js";
import { el, qs, showError, info } from "./ui.js";

const DAY_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

function daysHtml(schedule) {
  const chosen = new Set(String(schedule.days || "1,2,3,4,5")
    .split(",").map((part) => part.trim()).filter(Boolean));
  return DAY_NAMES.map((name, index) => {
    const day = index + 1;
    const on = chosen.has(String(day)) ? " checked" : "";
    return `<label class="day-chip"><input type="checkbox" data-day="${day}"${on}>
      ${name}</label>`;
  }).join("");
}

function shell(schedule) {
  const enabled = Boolean(schedule.enabled);
  return `<section class="panel">
    <header>
      <h1>Расписание</h1>
      <p class="lede">Программа сама собирает подборку закупок и присылает
        письмо на Яндекс.Почту в назначенное время.</p>
    </header>
    <div class="card">
      <div class="form-grid">
        <div class="field"><label for="time">Время отправки</label>
          <input id="time" value="${schedule.send_time || "09:00"}"></div>
        <div class="field"><span class="day-label">Дни недели</span>
          <div class="day-pick" role="group" aria-label="Дни недели">
            ${daysHtml(schedule)}
          </div></div>
      </div>
      <p class="muted" id="state-text">${enabled
        ? "Рассылка включена: подборка придёт в выбранные дни в указанное время."
        : "Рассылка выключена: подборки не отправляются."}</p>
      <div class="row">
        <button class="primary" id="save">Сохранить расписание</button>
        <button id="toggle">${enabled ? "Выключить рассылку" : "Включить рассылку"}</button>
      </div>
    </div>
    <div class="card"><h3>Последняя подборка</h3>
      <p id="digest" class="muted">нет данных</p></div>
    <div class="card"><h3>Действия по закупкам</h3>
      <div class="form-grid">
        <div class="field"><label for="number">Номер закупки</label>
          <input id="number" placeholder="0770100000326000123"></div>
        <div class="field"><label for="action">Действие</label>
          <select id="action">
            <option value="interest">Интересно</option>
            <option value="pack">Собрать пакет</option>
            <option value="skip">Пропустить</option>
          </select></div>
      </div>
      <button id="mark">Запомнить действие</button>
      <div class="list" id="actions" style="margin-top:10px"></div>
    </div>
  </section>`;
}

export default async function render(screen) {
  let data = {};
  try {
    data = await get("/api/schedule");
  } catch (error) {
    showError(error, { step: "расписание" });
    return;
  }
  screen.appendChild(el(shell(data.schedule || {})));
  const digest = qs(screen, "#digest");
  if (data.digest) {
    digest.textContent = `${data.digest.text || ""}`;
    digest.className = "";
  }
  const host = qs(screen, "#actions");
  const actions = data.actions || [];
  if (actions.length) {
    for (const item of actions) {
      host.appendChild(el(`<div class="item"><div class="body">
        <div class="title">Закупка ${item.tender_number}</div>
        <div class="sub">${item.action} · ${item.created_at || ""}</div>
        </div></div>`));
    }
  } else {
    host.appendChild(el(`<p class="muted">Действий пока нет.</p>`));
  }

  const readDays = () => Array.from(
    screen.querySelectorAll("[data-day]:checked")).map((box) => box.dataset.day).join(",");
  const readTime = () => qs(screen, "#time").value.trim();
  const stateText = qs(screen, "#state-text");
  const toggleButton = qs(screen, "#toggle");
  let enabledNow = Boolean(data.schedule && data.schedule.enabled);
  const paintToggle = () => {
    toggleButton.textContent = enabledNow ? "Выключить рассылку" : "Включить рассылку";
    stateText.textContent = enabledNow
      ? "Рассылка включена: подборка придёт в выбранные дни в указанное время."
      : "Рассылка выключена: подборки не отправляются.";
  };

  qs(screen, "#save").onclick = async () => {
    try {
      const result = await post("/api/schedule", {
        send_time: readTime(),
        days: readDays(),
        enabled: enabledNow,
      });
      info(result.text || "Расписание сохранено.");
    } catch (error) {
      showError(error, { step: "расписание" });
    }
  };
  toggleButton.onclick = async () => {
    try {
      const result = enabledNow
        ? await del("/api/schedule")
        : await post("/api/schedule", {
            send_time: readTime(),
            days: readDays(),
            enabled: true,
          });
      enabledNow = !enabledNow;
      paintToggle();
      info(result.text || (enabledNow ? "Рассылка включена." : "Рассылка выключена."));
    } catch (error) {
      showError(error, { step: "расписание" });
    }
  };
  qs(screen, "#mark").onclick = async () => {
    const number = qs(screen, "#number").value.trim();
    if (!number) {
      showError(new Error("Укажите номер закупки."), { step: "расписание" });
      return;
    }
    try {
      const result = await post("/api/schedule/action", {
        tender_number: number,
        action: qs(screen, "#action").value,
      });
      info(result.text || "Действие сохранено.");
      host.appendChild(el(`<div class="item"><div class="body">
        <div class="title">Закупка ${number}</div>
        <div class="sub">${qs(screen, "#action").value}</div>
        </div></div>`));
    } catch (error) {
      showError(error, { step: "расписание" });
    }
  };
}
```

## File: tars/server/static/js/settings_stock.js
```javascript
/* Настройки: склад расходников и сверка со сметами. */

import { get, post, del } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Склад</h1>
      <p class="lede">Остатки держите здесь, тогда ТАРС сверяет их
        со сметой и говорит, что докупить.</p>
    </header>
    <div class="card">
      <h3>Новая позиция</h3>
      <div class="form-grid">
        <div class="field"><label for="n-name">Название</label>
          <input id="n-name" placeholder="Кабель ВВГнг 3х2,5"></div>
        <div class="field"><label for="n-unit">Единица</label>
          <input id="n-unit" value="шт"></div>
        <div class="field"><label for="n-qty">Остаток</label>
          <input id="n-qty" type="number" value="0"></div>
        <div class="field"><label for="n-min">Минимум</label>
          <input id="n-min" type="number" value="0"></div>
      </div>
      <button class="primary" id="add">Добавить</button>
    </div>
    <div class="row" style="margin:12px 0">
      <input id="q" placeholder="поиск по названию" aria-label="Поиск">
      <button id="find">Найти</button>
    </div>
    <div class="list" id="items"></div>
    <div class="card"><h3>Сверка со сметой</h3>
      <p class="muted">Попросите в чате «сверь остатки со сметой» приложив
        xlsx-файл, или вставьте позиции вручную:</p>
      <div class="field"><label for="check">Позиции через запятую</label>
        <textarea id="check" placeholder="Кабель ВВГнг 20 м, Автовышка 1 смена"></textarea></div>
      <button id="run">Сверить</button>
      <pre class="mono" id="out"></pre>
    </div>
  </section>`;
}

async function load(host, query = "") {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get(`/api/warehouse?q=${encodeURIComponent(query)}`);
  } catch (error) {
    showError(error, { step: "склад" });
    return;
  }
  if (!data.items.length) {
    host.appendChild(el(`<p class="muted">Позиций нет.</p>`));
    return;
  }
  for (const item of data.items) {
    const low = item.quantity <= item.min_quantity;
    const node = el(`<div class="item">
      <div class="body"><div class="title">${item.name}
        ${low ? '<span class="badge warn">мало</span>' : ""}</div>
      <div class="sub">остаток ${item.quantity} ${item.unit} · минимум ${item.min_quantity}</div></div>
      <div class="row"></div></div>`);
    const rowHost = qs(node, ".row");
    const minus = el(`<button>−1</button>`);
    minus.onclick = async () => {
      await post(`/api/warehouse/${item.id}/move`, { delta: -1 });
      await load(host, query);
    };
    const plus = el(`<button>+1</button>`);
    plus.onclick = async () => {
      await post(`/api/warehouse/${item.id}/move`, { delta: 1 });
      await load(host, query);
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}</button>`);
    remove.onclick = async () => {
      await del(`/api/warehouse/${item.id}`);
      await load(host, query);
    };
    rowHost.appendChild(minus);
    rowHost.appendChild(plus);
    rowHost.appendChild(remove);
    host.appendChild(node);
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#items");
  await load(host);
  qs(screen, "#find").onclick = () => load(host, qs(screen, "#q").value);
  qs(screen, "#add").onclick = async () => {
    const name = qs(screen, "#n-name").value.trim();
    if (!name) {
      showError(new Error("Укажите название позиции."), { step: "склад" });
      return;
    }
    try {
      await post("/api/warehouse", {
        name,
        unit: qs(screen, "#n-unit").value.trim() || "шт",
        quantity: Number(qs(screen, "#n-qty").value || 0),
        min_quantity: Number(qs(screen, "#n-min").value || 0),
      });
      qs(screen, "#n-name").value = "";
      info("Позиция добавлена.");
      await load(host);
    } catch (error) {
      showError(error, { step: "склад" });
    }
  };
  qs(screen, "#run").onclick = async () => {
    const text = qs(screen, "#check").value.trim();
    const items = text ? text.split(",").map((part) => ({
      name: part.trim(),
      quantity: Number(String((part.match(/(\d+[\.,]?\d*)/) || [])[1] || "0").replace(",", ".")),
    })).filter((item) => item.name) : [];
    if (!items.length) {
      showError(new Error("Введите хотя бы одну позицию."), { step: "сверка" });
      return;
    }
    try {
      const result = await post("/api/warehouse/check", { items });
      qs(screen, "#out").textContent = result.text;
    } catch (error) {
      showError(error, { step: "сверка" });
    }
  };
}
```

## File: tars/server/static/js/settings_templates.js
```javascript
/* Настройки: свои шаблоны документов. Бланк загружается один раз,
   дальше программа заполняет по нему документы. */

import { get, post, del, upload } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `
    <section class="panel">
      <header>
        <h1>Шаблоны документов</h1>
        <p class="lede">Загрузите свой бланк один раз: шапку, логотип и
          постоянные поля программа оставляет как есть. Метки вида
          {{counterparty_name}} в бланке она заменяет на значения от модели.
          Если меток нет, программа дописывает разделы под вашим титулом.</p>
      </header>
      <div class="card">
        <h3>Новый шаблон</h3>
        <div class="field"><label for="t-name">Название шаблона</label>
          <input id="t-name" placeholder="Мой договор"></div>
        <div class="field"><label for="t-file">Файл бланка (DOCX)</label>
          <input id="t-file" type="file" accept=".docx"></div>
        <button class="primary" id="t-add">Загрузить шаблон</button>
        <p class="muted">PDF как шаблон программа не поддерживает: сохраните
          бланк в Word в формате DOCX. Метки пишите в бланке двойными фигурными
          скобками, например {{amount}}.</p>
      </div>
      <h2 style="margin:16px 0 8px">Мои шаблоны</h2>
      <div class="list" id="templates"></div>
    </section>`;
}

async function loadTemplates(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/templates");
  } catch (error) {
    showError(error, { step: "шаблоны" });
    return;
  }
  if (!data.templates.length) {
    host.appendChild(el(`<p class="muted">Шаблонов пока нет. Загрузите первый.</p>`));
    return;
  }
  for (const item of data.templates) {
    const fields = item.placeholders.length
      ? `поля: ${item.placeholders.join(", ")}`
      : "поля не заданы: разделы допишутся под титулом";
    const node = el(`<div class="item">
      <div class="body"><div class="title"></div>
      <div class="sub">${fields} · ${item.created_at || ""}</div></div>
      <div class="row"></div>
    </div>`);
    node.querySelector(".title").append(document.createTextNode(item.name));
    const row = qs(node, ".row");
    const make = el(`<button class="primary">${icon("file", "icon")}Создать документ</button>`);
    make.onclick = () => openFill(item);
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      try {
        await del(`/api/templates/${item.id}`);
        info("Шаблон удалён.");
        await loadTemplates(host);
      } catch (error) {
        showError(error, { step: "шаблоны" });
      }
    };
    row.appendChild(make);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function openFill(item) {
  const { modal } = await import("./ui.js");
  const box = await modal(
    `Документ по шаблону «${item.name}»`,
    `<div class="field"><label for="fill-task">Что за документ и по каким данным</label>
      <textarea id="fill-task" rows="4"
        placeholder="договор на кабель 100 м по 250 рублей"></textarea></div>
     <p class="muted">Неизвестные контрагент, даты и номера программа оставит
       пустыми местами «________».</p>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const run = el(`<button class="primary">Создать</button>`);
  run.onclick = async () => {
    const task = qs(box, "#fill-task").value.trim();
    if (!task) {
      showError(new Error("Опишите, какой документ нужен."), { step: "шаблоны" });
      return;
    }
    run.disabled = true;
    try {
      const data = await post(`/api/templates/${item.id}/fill`, { task });
      const file = data.item || {};
      document.getElementById("modal").hidden = true;
      const done = await modal(
        "Документ готов",
        `<p>${data.message || "Документ собран."}</p>
         <div class="row"><button class="primary" id="dl">Скачать DOCX</button></div>
         <p class="muted">Файл появился в списке файлов и в чате.</p>`
      );
      const button = qs(done, "#dl");
      if (button) {
        button.onclick = () => window.open(file.download || "/api/artifacts", "_blank");
      }
    } catch (error) {
      run.disabled = false;
      showError(error, { step: "шаблоны" });
    }
  };
  row.appendChild(run);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#templates");
  await loadTemplates(host);

  qs(screen, "#t-add").onclick = async () => {
    const name = qs(screen, "#t-name").value.trim();
    const file = qs(screen, "#t-file").files[0];
    if (!file) {
      showError(new Error("Выберите файл бланка DOCX."), { step: "шаблоны" });
      return;
    }
    const form = new FormData();
    form.append("name", name);
    form.append("file", file);
    try {
      const data = await upload("/api/templates", form);
      info(data.message || "Шаблон загружен.");
      qs(screen, "#t-name").value = "";
      qs(screen, "#t-file").value = "";
      await loadTemplates(host);
    } catch (error) {
      showError(error, { step: "шаблоны" });
    }
  };
}
```

## File: tars/server/static/js/settings_tenders.js
```javascript
/* Настройки: РосТендер. Лимиты, шаблоны, поиск и разбор закупки. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info, text } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Тендеры</h1>
      <p class="lede">Поиск закупок и разбор карточек. Программа не подаёт
        заявки: она готовит документы и говорит, брать ли закупку.</p>
    </header>
    <div class="card">
      <h3>Лимиты на сегодня</h3>
      <button class="primary" id="info">Проверить остаток</button>
      <pre class="mono" id="limits"></pre>
    </div>
    <div class="card">
      <h3>Шаблоны поиска</h3>
      <button id="templates">Показать шаблоны</button>
      <p class="muted">Шаблон в личном кабинете означает сохранённый поиск:
        критерии задают один раз на сайте, а площадка сама держит в шаблоне
        все подходящие закупки, включая новые. Закупки в шаблон не добавляют
вручную. Программа читает шаблоны и закупки по ним, но не создаёт
        шаблоны и не добавляет в них закупки: создайте шаблон на РосТендере
        (Профиль → шаблоны). Чтобы следить за новыми закупками по
        шаблону, откройте раздел «Следить за закупками» и укажите там
        номер шаблона.</p>
      <div class="list" id="tpl"></div>
    </div>
    <div class="card">
      <h3>Найти закупки</h3>
      <div class="form-grid">
        <div class="field"><label for="query">Слова</label>
          <input id="query" placeholder="кабель"></div>
        <div class="field"><label for="template">Шаблон</label>
          <input id="template" placeholder="номер шаблона"></div>
      </div>
      <p class="muted">Поиск по шаблону работает всегда. Поиск по словам —
        дополнительная возможность: он срабатывает, если площадка отвечает
        на словесный поиск. Если ответа нет, программа сама покажет закупки
        по шаблону с подходящим названием.</p>
      <button class="primary" id="search">Искать</button>
      <div class="list" id="results"></div>
    </div>
    <div class="card">
      <h3>Разобрать закупку</h3>
      <div class="field"><label for="number">Номер закупки</label>
        <input id="number" placeholder="0770100000326000123"></div>
      <button id="analyze">Разобрать</button>
      <pre class="mono" id="report"></pre>
    </div>
  </section>`;
}

function templateRow(screen, item) {
  const node = el(`<div class="item"><div class="body"></div></div>`);
  const body = qs(node, ".body");
  const title = document.createElement("div");
  title.className = "title";
  title.appendChild(text(item.name || "шаблон"));
  body.appendChild(title);
  const sub = document.createElement("div");
  sub.className = "sub";
  sub.appendChild(text(`шаблон № ${item.id || "—"}`));
  body.appendChild(sub);
  return node;
}

async function showList(host, items, render) {
  if (!host || !host.isConnected) return;
  clear(host);
  if (!items.length) {
    host.appendChild(el(`<p class="muted">Ничего не найдено.</p>`));
    return;
  }
  for (const item of items) {
    host.appendChild(render(item));
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));

  qs(screen, "#info").onclick = async () => {
    try {
      const result = await get("/api/rostender/info");
      qs(screen, "#limits").textContent = result.text;
    } catch (error) {
      showError(error, {
        step: "РосТендер",
        hint: "Проверьте ключ РосТендера в «Настройки → Ключи». Дневной лимит "
          + "сбрасывается в полночь по московскому времени.",
      });
    }
  };

  qs(screen, "#templates").onclick = async () => {
    try {
      const result = await get("/api/rostender/templates");
      await showList(qs(screen, "#tpl"), result.templates || [],
        (item) => templateRow(screen, item));
    } catch (error) {
      showError(error, { step: "РосТендер" });
    }
  };

  qs(screen, "#search").onclick = async () => {
    const params = new URLSearchParams();
    if (qs(screen, "#query").value.trim()) {
      params.set("query", qs(screen, "#query").value.trim());
    }
    if (qs(screen, "#template").value.trim()) {
      params.set("template_id", qs(screen, "#template").value.trim());
    }
    try {
      const result = await get(`/api/rostender/search?${params.toString()}`);
      await showList(qs(screen, "#results"), result.tenders || [], (card) => {
        const node = el(`<div class="item"><div class="body">
          <div class="title"></div><div class="sub"></div></div>
          <div class="row"></div></div>`);
        node.querySelector(".title").append(
          document.createTextNode(card.title || card.number || "закупка"));
        node.querySelector(".sub").append(document.createTextNode(
          `№ ${card.number || "—"} · ${card.stage || ""}`));
        const rowHost = qs(node, ".row");
        const open = el(`<button>${icon("external", "icon")}Карточка</button>`);
        open.onclick = async () => {
          const fresh = await get(`/api/rostender/tender/${card.number}`);
          info(fresh.text.slice(0, 400));
        };
        const ask = el(`<button class="primary">Разобрать</button>`);
        ask.onclick = async () => {
          const result2 = await post("/api/tenders/analyze",
            { number: card.number });
          qs(screen, "#report").textContent = result2.text;
        };
        rowHost.appendChild(open);
        rowHost.appendChild(ask);
        return node;
      });
    } catch (error) {
      showError(error, { step: "РосТендер" });
    }
  };

  qs(screen, "#analyze").onclick = async () => {
    const number = qs(screen, "#number").value.trim();
    if (!number) {
      showError(new Error("Укажите номер закупки."), { step: "РосТендер" });
      return;
    }
    try {
      const result = await post("/api/tenders/analyze", { number });
      qs(screen, "#report").textContent = result.text;
    } catch (error) {
      showError(error, { step: "разбор закупки" });
    }
  };
}
```

## File: tars/server/static/js/settings_watches.js
```javascript
/* Настройки: слежение за закупками по словам и шаблонам. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info, spin } from "./ui.js";
import { icon } from "./icons.js";

function text(value) {
  const node = document.createElement("div");
  node.textContent = value === null || value === undefined ? "" : String(value);
  return node;
}

function letterTitle(card) {
  return card.title || `Закупка №${card.number || "—"}`;
}

function letterSub(card) {
  const parts = [];
  parts.push(`№ ${card.number || "—"}`);
  parts.push(`цена: ${card.price || "—"}`);
  parts.push(`срок: ${card.deadline || "—"}`);
  parts.push(`добавлена: ${card.created_at || "—"}`);
  if (card.verdict_kind) {
    parts.push(`вердикт: ${card.verdict_kind}`);
  }
  if (card.asked_to) {
    parts.push(`письмо заказчику: ${card.asked_to}`);
  }
  return parts.join(" · ");
}

/* Строка списка писем: текст карточки и вердикт показываем в той же строке. */
function letterRow(card) {
  const node = el(`<div class="item" style="align-items:flex-start"><div class="body">
    <div class="title"></div><div class="sub"></div>
    <pre class="mono" hidden style="white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 0"></pre></div>
    <div class="row"></div></div>`);
  qs(node, ".title").appendChild(text(letterTitle(card)));
  const sub = qs(node, ".sub");
  sub.appendChild(text(letterSub(card)));
  const out = qs(node, "pre");
  const rowHost = qs(node, ".row");
  const open = el(`<button>${icon("external", "icon")}Карточка</button>`);
  open.onclick = async () => {
    spin(open, true, "Читаю…");
    try {
      const fresh = await get(`/api/rostender/tender/${card.number}`);
      out.textContent = fresh.text;
      out.hidden = false;
      info(fresh.text.slice(0, 400));
    } catch (error) {
      showError(error, { step: "письма РосТендера" });
    } finally {
      spin(open, false);
    }
  };
  const ask = el(`<button class="primary">Разобрать</button>`);
  ask.onclick = async () => {
    spin(ask, true, "Разбираю…");
    try {
      const result = await post("/api/tender-letters/analyze",
        { number: card.number });
      out.textContent = result.text;
      out.hidden = false;
      const fresh = await get("/api/tender-letters");
      const row = (fresh.cards || []).find(
        (item) => String(item.number) === String(card.number));
      if (row) {
        clear(sub);
        sub.appendChild(text(letterSub(row)));
      }
      info("Разбор готов. Вердикт записан в список.");
    } catch (error) {
      const details = error && error.details;
      if (details && details.text) {
        out.textContent = details.text;
        out.hidden = false;
        info("Разбор закончен: вердикт записан в список.");
        const fresh = await get("/api/tender-letters");
        const row = (fresh.cards || []).find(
          (item) => String(item.number) === String(card.number));
        if (row) {
          clear(sub);
          sub.appendChild(text(letterSub(row)));
        }
      } else {
        showError(error, { step: "разбор закупки из письма" });
      }
    } finally {
      spin(ask, false);
    }
  };
  const letter = el(`<button>Спросить заказчика</button>`);
  letter.onclick = async () => {
    spin(letter, true, "Отправляю…");
    try {
      const result = await post("/api/tender-letters/ask",
        { number: card.number });
      out.textContent = result.text;
      out.hidden = false;
      const fresh = await get("/api/tender-letters");
      const row = (fresh.cards || []).find(
        (item) => String(item.number) === String(card.number));
      if (row) {
        clear(sub);
        sub.appendChild(text(letterSub(row)));
      }
      info(result.text || "Письмо отправлено.");
    } catch (error) {
      const details = error && error.details;
      if (details && details.text) {
        out.textContent = details.text;
        out.hidden = false;
        info(details.text);
      } else {
        showError(error, { step: "письмо заказчику" });
      }
    } finally {
      spin(letter, false);
    }
  };
  rowHost.appendChild(open);
  rowHost.appendChild(ask);
  rowHost.appendChild(letter);
  return node;
}

function watchTitle(watch) {
  return watch.name || watch.query || "Слежение";
}

function watchSub(watch) {
  const parts = [];
  parts.push(watch.query ? `слова: ${watch.query}` : `шаблон: ${watch.template_id}`);
  if (watch.region) parts.push(`регион: ${watch.region}`);
  parts.push(watch.frequency_label);
  parts.push(watch.email ? "письмо включено" : "только чат");
  parts.push(`проверка: ${watch.last_run_text}`);
  parts.push(`новых тогда: ${watch.new_count}`);
  parts.push(`в базе: ${watch.seen_count}`);
  return parts.join(" · ");
}

function shell() {
  return `<section class="panel">
    <header>
      <h1>Следить за закупками</h1>
      <p class="lede">Программа сама проверяет ваш шаблон или слова по расписанию
        и присылает новые закупки сообщением в чат «Слежение за закупками».
        Проверка по шаблону работает всегда, по словам — если площадка
        отвечает на словесный поиск.
        Новые закупки появляются в шаблоне сами, добавлять вручную ничего не нужно.
        С галочкой «Письмо» новости уходят и на Яндекс.Почту.</p>
    </header>
    <div class="card">
      <h3>Новая слежка</h3>
      <div class="form-grid">
        <div class="field"><label for="w-name">Название</label>
          <input id="w-name" placeholder="Кабель для подстанций"></div>
        <div class="field"><label for="w-query">Слова поиска</label>
          <input id="w-query" placeholder="кабель"></div>
        <div class="field"><label for="w-template">Номер шаблона</label>
          <input id="w-template" placeholder="7"></div>
        <div class="field"><label for="w-region">Регион (необязательно)</label>
          <input id="w-region" placeholder="Москва"></div>
        <div class="field"><label for="w-frequency">Частота проверки</label>
          <select id="w-frequency">
            <option value="daily">Раз в день</option>
            <option value="hourly">Каждый час</option>
          </select></div>
      </div>
      <div class="field"><label for="w-email">Письмо на Яндекс.Почту</label>
        <select id="w-email">
          <option value="0">Не присылать</option>
          <option value="1">Присылать</option>
        </select></div>
      <button class="primary" id="w-add">Следить</button>
      <p class="muted">Надёжный путь это шаблон поиска: проверка по номеру
        шаблона работает всегда. Слежение по словам срабатывает, только если
        площадка отвечает на словесный поиск. Шаблон создаётся на РосТендере:
        Профиль → шаблоны.
        Добавлять закупки в шаблон вручную не нужно: площадка делает это сама.</p>
    </div>
    <div class="list" id="w-list" style="margin-top:12px"></div>
    <div class="card">
      <h3>Закупки из писем РосТендера</h3>
      <p class="muted">Программа сама читает письма с сайта rostender.info.
        Новые закупки попадают в этот список, добавлять вручную ничего
        не нужно. Чтение писем включается в «Настройки → Почта».</p>
      <div class="list" id="t-list"></div>
      <label class="ctx-toggle" for="t-auto">
        <input type="checkbox" id="t-auto">
        Разбирать новые закупки из писем самому: автоматический разбор
        тратит запросы модели
      </label>
    </div>
  </section>`;
}

async function loadLetters(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/tender-letters");
  } catch (error) {
    showError(error, { step: "письма РосТендера" });
    return;
  }
  const cards = data.cards || [];
  if (!cards.length) {
    host.appendChild(el(`<p class="muted">Закупок из писем пока нет. Программа
      сама читает письма с сайта rostender.info, список заполнится сам.
      Чтение писем включается в «Настройки → Почта».</p>`));
    return;
  }
  for (const card of cards) {
    host.appendChild(letterRow(card));
  }
}

async function loadAuto(box) {
  let data = {};
  try {
    data = await get("/api/tender-letters/settings");
  } catch (error) {
    showError(error, { step: "письма РосТендера" });
    return;
  }
  box.checked = Boolean(data.auto);
}

async function load(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/watches");
  } catch (error) {
    showError(error, { step: "слежение" });
    return;
  }
  if (!data.watches.length) {
    host.appendChild(el(`<p class="muted">Слежений пока нет. Заполните номер
      шаблона или слова поиска и нажмите «Следить». Проверка по шаблону
      работает всегда, по словам — если площадка отвечает.</p>`));
    return;
  }
  for (const watch of data.watches) {
    const node = el(`<div class="item"><div class="body"></div>
      <div class="row"></div></div>`);
    const body = qs(node, ".body");
    const title = document.createElement("div");
    title.className = "title";
    title.appendChild(text(watchTitle(watch)));
    const badge = document.createElement("span");
    badge.className = watch.active ? "badge ok" : "badge warn";
    badge.textContent = watch.active ? "следит" : "на паузе";
    title.appendChild(badge);
    body.appendChild(title);
    const sub = document.createElement("div");
    sub.className = "sub";
    sub.appendChild(text(watchSub(watch)));
    body.appendChild(sub);
    const rowHost = qs(node, ".row");
    const pause = el(`<button>${watch.active ? "Пауза" : "Возобновить"}</button>`);
    pause.onclick = async () => {
      try {
        const result = await put(`/api/watches/${watch.id}`, {
          active: !watch.active,
        });
        info(result.text || "Слежение обновлено.");
        await load(host);
      } catch (error) {
        showError(error, { step: "слежение" });
      }
    };
    const mail = el(`<button>${watch.email ? "Без письма" : "С письмом"}</button>`);
    mail.onclick = async () => {
      try {
        const result = await put(`/api/watches/${watch.id}`, {
          email: !watch.email,
        });
        info(result.text || "Слежение обновлено.");
        await load(host);
      } catch (error) {
        showError(error, { step: "слежение" });
      }
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}</button>`);
    remove.onclick = async () => {
      try {
        const result = await del(`/api/watches/${watch.id}`);
        info(result.text || "Слежение удалено.");
        await load(host);
      } catch (error) {
        showError(error, { step: "слежение" });
      }
    };
    rowHost.appendChild(pause);
    rowHost.appendChild(mail);
    rowHost.appendChild(remove);
    host.appendChild(node);
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#w-list");
  await load(host);
  const lettersHost = qs(screen, "#t-list");
  await loadLetters(lettersHost);
  const auto = qs(screen, "#t-auto");
  await loadAuto(auto);
  let savedAuto = auto.checked;
  auto.onchange = async () => {
    try {
      const result = await post("/api/tender-letters/settings",
        { auto: auto.checked });
      savedAuto = Boolean(result.auto);
      auto.checked = savedAuto;
      info(result.text || "Настройка писем сохранена.");
    } catch (error) {
      showError(error, { step: "письма РосТендера" });
      auto.checked = savedAuto;
    }
  };
  qs(screen, "#w-add").onclick = async () => {
    const name = qs(screen, "#w-name").value.trim();
    const query = qs(screen, "#w-query").value.trim();
    const templateId = qs(screen, "#w-template").value.trim();
    if (!query && !templateId) {
      showError(new Error("Напишите слова поиска или укажите номер шаблона."),
                { step: "слежение" });
      return;
    }
    try {
      const result = await post("/api/watches", {
        name,
        query,
        template_id: templateId,
        region: qs(screen, "#w-region").value.trim(),
        frequency: qs(screen, "#w-frequency").value,
        email: qs(screen, "#w-email").value === "1",
      });
      info(result.text || "Слежение сохранено.");
      qs(screen, "#w-name").value = "";
      qs(screen, "#w-query").value = "";
      qs(screen, "#w-template").value = "";
      await load(host);
    } catch (error) {
      showError(error, { step: "слежение" });
    }
  };
}
```

## File: tars/server/static/js/settings.js
```javascript
/* Экран настроек: разделы и загрузка нужного модуля. */

import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";
import { get } from "./api.js";

const SECTIONS = [
  { id: "providers", title: "Провайдеры и модели", icon: "settings",
    hint: "Ключи, Base URL, список моделей, выбор активной",
    load: () => import("./settings_providers.js") },
  { id: "keys", title: "Ключи", icon: "settings",
    hint: "Ключ RouterAI, ключ РосТендера, почта Яндекс",
    load: () => import("./settings_keys.js") },
  { id: "memory", title: "Память и навыки", icon: "box",
    hint: "Правила оформления и навыки SKILL.md",
    load: () => import("./settings_memory.js") },
  { id: "commands", title: "Команды", icon: "play",
    hint: "Свои команды для чата: имя и что делать",
    load: () => import("./settings_commands.js") },
  { id: "org", title: "Организация", icon: "file",
    hint: "Реквизиты ИП и выписка ЕГРИП",
    load: () => import("./settings_data.js") },
  { id: "staff", title: "Сотрудники", icon: "shield",
    hint: "Карточки людей и их документы",
    load: () => import("./settings_data.js") },
  { id: "stamps", title: "Печать и подпись", icon: "edit",
    hint: "Прозрачные PNG для документов",
    load: () => import("./settings_data.js") },
  { id: "stock", title: "Склад", icon: "box",
    hint: "Остатки расходников и сверка со сметами",
    load: () => import("./settings_stock.js") },
  { id: "tenders", title: "Тендеры", icon: "search",
    hint: "Лимиты, шаблоны и поиск закупок",
    load: () => import("./settings_tenders.js") },
  { id: "watches", title: "Следить за закупками", icon: "search",
    hint: "Новые закупки по вашим словам и шаблонам",
    load: () => import("./settings_watches.js") },
  { id: "mail", title: "Почта", icon: "mail",
    hint: "Яндекс.Почта: вход, письма, отправка",
    load: () => import("./settings_mail.js") },
  { id: "schedule", title: "Расписание", icon: "calendar",
    hint: "Ежедневная подборка закупок",
    load: () => import("./settings_schedule.js") },
  { id: "connect", title: "Подключение телефона", icon: "phone",
    hint: "Tailscale, QR-коды, PIN",
    load: () => import("./connect.js") },
  { id: "backup", title: "Резервная копия", icon: "download",
    hint: "Скопировать и восстановить все данные программы",
    load: () => import("./settings_backup.js") },
  { id: "about", title: "О программе", icon: "help",
    hint: "Версия, порт, папка данных, журнал ошибок",
    load: () => import("./settings_about.js") },
];

/* «Путь через чат»: фраза, которая делает то же, что и раздел настроек. */
const CHAT_HINTS = {
  providers: "подключи провайдера RouterAI",
  keys: "вставлю ключ следующим сообщением",
  memory: "запомни правило: шрифт 14",
  commands: "запомни команду недельная отчётность",
  org: "покажи реквизиты организации",
  staff: "добавь сотрудника Иванов Иван Иванович",
  stamps: "добавь печать и подпись",
  stock: "сколько осталось медной трубки",
  tenders: "найди закупки на обслуживание кондиционеров",
  watches: "следи за закупками на кондиционеры",
  mail: "проверь почту",
  schedule: "включи ежедневную подборку в 9:00",
  connect: "покажи QR для телефона",
  backup: "сделай резервную копию",
  about: "где хранятся данные программы",
};

export function sectionTitles() {
  return SECTIONS.map((item) => item.title);
}

function sectionFromHash() {
  const hash = location.hash.replace(/^#\/?/, "");
  const parts = hash.split("/");
  return parts[1] || "";
}

/* Обращение к разделу по адресу: «#/settings/sessions/12» — сессия 12. */
function subFromHash() {
  const hash = location.hash.replace(/^#\/?/, "");
  return hash.split("/").slice(2).join("/");
}

/* Фраза уходит в чат: событие заполняет поле ввода, адрес открывает чат. */
function sayInChat(phrase) {
  if (window.tarsAsk) {
    // app.js сам решает: чат открыт сейчас или фраза ждёт его открытия.
    window.tarsAsk(phrase);
    return;
  }
  window.dispatchEvent(new CustomEvent("tars:fill", { detail: phrase }));
  location.hash = "#/chat";
}

function index(screen) {
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Настройки</h1>
        <p class="lede">Настройки одни на компьютер и телефон: изменения
          видны сразу на обоих. Раздел «Справка» открывается отдельным экраном.</p>
      </header>
      <div class="sections" id="sections"></div>
    </section>`));
  const host = qs(screen, "#sections");
  for (const section of SECTIONS) {
    // Карточка — div, а не button: внутри живёт вторая кнопка «Сказать в чате».
    const phrase = CHAT_HINTS[section.id] || "";
    const card = el(`<div class="card" style="cursor:pointer">
      <h3>${icon(section.icon, "icon")} ${section.title}</h3>
      <p class="muted">${section.hint}</p>
      <p class="muted" style="margin:6px 0 8px;overflow-wrap:anywhere">Или скажите в чате: "${phrase}"</p>
      <div class="row">
        <button style="min-height:40px;padding:7px 12px;font-size:13px">Сказать в чате</button>
      </div>
    </div>`);
    const say = qs(card, "button");
    say.onclick = (event) => {
      event.stopPropagation();
      sayInChat(phrase);
    };
    card.onclick = () => {
      if (section.href) {
        location.hash = section.href;
        return;
      }
      location.hash = `#/settings/${section.id}`;
    };
    host.appendChild(card);
  }
}

export default async function render(screen, state) {
  const section = sectionFromHash();
  if (!section) {
    index(screen);
    return;
  }
  const found = SECTIONS.find((item) => item.id === section);
  if (!found) {
    info("Такого раздела настроек нет. Выберите раздел из списка.");
    location.hash = "#/settings";
    index(screen);
    return;
  }
  if (found.href) {
    location.hash = found.href;
    return;
  }
  const module = await found.load();
  const renderer = module[found.id] || module.default || module.render;
  await renderer(screen, state, found, subFromHash());
}

export async function keysStatus() {
  return get("/api/settings");
}
```

## File: tars/server/static/js/text.js
```javascript
/* Текст сообщений: разбор адресов и сборка узлов. innerHTML не используем:
   текст приходит от модели и от пользователя, поэтому узлы собираем только
   из createTextNode и createElement. */

import { showError } from "./ui.js";

/* Модель иногда пишет markdown: убираем метки, слова текста остаются. */
export function plainText(body) {
  return String(body || "")
    .replace(/\*\*/g, "")
    .replace(/__/g, "")
    .replace(/^#{1,6}[ \t]*/gm, "")
    .replace(/^([ \t]*)[-*][ \t]+/gm, "$1• ");
}

/* Ответ модели приходит текстом: без разбора адресов ссылки не нажать. */
const URL_RE =
  /(?:https?:\/\/|www\.)[^\s<>"'()]+|(?:[a-z0-9а-я-]+\.)+(?:ru|com|org|net|by|kz|info|gov|edu|io|dev|ai|me|app|pro|online|store|рф)(?:\/[^\s<>"'()]*)?|\/api\/[^\s<>"'()]+/gi;
const TRAILING = /[.,;:!?]+$/;
/* Длинный адрес в подписи обрезаем: полный остаётся в title и в href. */
const LABEL_LIMIT = 60;

function label(raw) {
  if (raw.length <= LABEL_LIMIT) return raw;
  return `${raw.slice(0, LABEL_LIMIT - 15)}…${raw.slice(-14)}`;
}

/**
 * Текст разобран на части: обычный текст и ссылки.
 * Функция чистая: её проверяет скрипт без браузера.
 */
export function textParts(body) {
  const text = plainText(body);
  const parts = [];
  let last = 0;
  URL_RE.lastIndex = 0;
  let match = URL_RE.exec(text);
  while (match !== null) {
    const start = match.index;
    if (start > last) parts.push({ kind: "text", value: text.slice(last, start) });
    let raw = match[0];
    let tail = "";
    const trimmed = TRAILING.exec(raw);
    if (trimmed) {
      tail = trimmed[0];
      raw = raw.slice(0, -tail.length);
    }
    if (raw) {
      const local = raw.startsWith("/");
      parts.push({
        kind: "link",
        value: label(raw),
        href: local ? raw : (raw.startsWith("http") ? raw : `https://${raw}`),
        // Ссылки на файлы программы (/api/...) скачиваются через saveFile:
        // так работает и с телефона.
        download: local,
        title: raw.length > LABEL_LIMIT ? raw : "",
      });
    }
    if (tail) parts.push({ kind: "text", value: tail });
    last = start + match[0].length;
    match = URL_RE.exec(text);
  }
  if (last < text.length) parts.push({ kind: "text", value: text.slice(last) });
  return parts;
}

/**
 * Текст ответа со ссылками: адреса становятся кликабельными.
 * Внешние ссылки открываются в новой вкладке, ссылки на файлы программы
 * (/api/...) скачиваются через saveFile.
 */
export function richText(body) {
  const fragment = document.createDocumentFragment();
  for (const part of textParts(body)) {
    if (part.kind !== "link") {
      fragment.append(part.value);
      continue;
    }
    const link = document.createElement("a");
    link.href = part.href;
    link.textContent = part.value;
    link.className = "link";
    if (part.title) link.title = part.title;
    if (part.download) {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        import("./save_file.js").then(({ saveFile }) =>
          saveFile(part.href, { description: "Файл ТАРС" })
        ).catch((error) => showError(error, { step: "файлы" }));
      });
    } else {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    fragment.append(link);
  }
  return fragment;
}
```

## File: tars/server/static/js/ui.js
```javascript
/* Общие элементы интерфейса: узлы, уведомления об ошибках, модальное окно. */

import { icon } from "./icons.js";
import { post } from "./api.js";

export function el(html) {
  const template = document.createElement("template");
  template.innerHTML = html.trim();
  return template.content.firstElementChild;
}

export function qs(scope, selector) {
  return scope.querySelector(selector);
}

export function clear(node) {
  // Узел мог пропасть: экран перерисовался, пока шёл запрос.
  if (!node) return;
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function text(value) {
  const div = document.createElement("div");
  div.textContent = value === null || value === undefined ? "" : String(value);
  return div;
}

export function bytes(value) {
  const size = Number(value || 0);
  if (size < 1024) return `${size} Б`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} КБ`;
  return `${(size / 1048576).toFixed(1)} МБ`;
}

export function toggleHidden(node, hidden) {
  node.hidden = hidden;
}

export async function copy(value) {
  const body = String(value || "");
  try {
    await navigator.clipboard.writeText(body);
    return true;
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = body;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let done = false;
    try {
      done = document.execCommand("copy");
    } catch (second) {
      done = false;
    }
    area.remove();
    return done;
  }
}

export function info(message, ms = 4000) {
  toast(message, "info", "", ms);
}

export function warn(message, ms = 7000) {
  toast(message, "warn", "", ms);
}

const liveToasts = new Map();
const handledToasts = new WeakSet();

export function toast(message, kind = "info", extra = "", ms = 5000) {
  const key = `${kind}\0${message}\0${extra}`;
  const existing = liveToasts.get(key);
  if (existing && existing.isConnected) {
    return existing;
  }
  const host = document.getElementById("toasts");
  const node = el(
    `<div class="toast ${kind}"><div class="body"></div>${extra}</div>`
  );
  node.querySelector(".body").append(text(message));
  let timer = null;
  const remove = () => {
    if (timer) clearTimeout(timer);
    timer = null;
    if (liveToasts.get(key) === node) liveToasts.delete(key);
    node.remove();
  };
  const close = el(`<button class="close" aria-label="Закрыть">` +
    `${icon("close", "icon sm")}</button>`);
  close.onclick = remove;
  node.appendChild(close);
  host.appendChild(node);
  liveToasts.set(key, node);
  if (ms) {
    timer = setTimeout(remove, ms);
  }
  return node;
}

function detailsText(problem, step, hint) {
  const lines = [
    "Что произошло: " + (problem.message || "неизвестная ошибка"),
    "Шаг: " + (step || "не указан"),
  ];
  if (problem.status) {
    lines.push("Код ответа программы: " + problem.status);
  }
  if (hint) {
    lines.push("Что делать: " + hint);
  }
  lines.push("Время: " + new Date().toLocaleString("ru-RU"));
  return lines.join("\n");
}

function reportActions(problem, step, hint, node) {
  const row = document.createElement("div");
  row.className = "actions";
  const details = document.createElement("button");
  details.textContent = "Подробности";
  details.onclick = async () => {
    const body = detailsText(problem, step, hint);
    const done = await copy(body);
    toast(done ? "Текст скопирован. Отправьте его мастеру."
               : "Не получилось скопировать. Текст показан в окне.",
           done ? "info" : "warn");
    if (!done) {
      await modal("Подробности ошибки", text(body).outerHTML);
    }
  };
  const report = document.createElement("button");
  report.textContent = "Отправить отчёт";
  report.onclick = async () => {
    const body = detailsText(problem, step, hint);
    const answer = await modal(
      "Отчёт об ошибке",
      `<p class="muted">Отчёт сохраняется в папку Data/reports либо уходит
       письмом на Яндекс.Почту. Значения ключей в отчёт не попадают.</p>
       <div class="row" data-actions></div>`
    );
    const box = qs(document.getElementById("modal-box"), "[data-actions]");
    if (!box) return;
    const save = document.createElement("button");
    save.className = "primary";
    save.textContent = "Сохранить файл";
    save.onclick = async () => {
      const result = await post("/api/report", {
        mode: "save", step, message: problem.message, details: body,
      });
      toast(result && result.message ? result.message
        : "Отчёт не сохранился. Проверьте папку Data.",
        result ? "info" : "error");
      closeModal();
    };
    const mail = document.createElement("button");
    mail.textContent = "Письмо на Яндекс.Почту";
    mail.onclick = async () => {
      const result = await post("/api/report", {
        mode: "mail", step, message: problem.message, details: body,
      });
      toast(result && result.message ? result.message
        : "Письмо не ушло. Сохраните отчёт файлом.",
        result ? "info" : "error");
      closeModal();
    };
    box.appendChild(save);
    box.appendChild(mail);
  };
  row.appendChild(details);
  row.appendChild(report);
  node.appendChild(row);
  return row;
}

export function showError(problem, options = {}) {
  if (problem && problem.silent) {
    return null;
  }
  const step = options.step || "";
  const hint = options.hint || defaultHint(problem);
  const body = problem && problem.message ? problem.message
    : "Не получилось сделать это.";
  const node = toast(body, "error", "", 15000);
  // Повторная та же ошибка возвращает тот же тост: подсказку и кнопки
  // дописываем один раз, иначе они наслаиваются копиями.
  if (handledToasts.has(node)) {
    return node;
  }
  handledToasts.add(node);
  if (hint) {
    node.appendChild(el(`<p class="muted">${hint}</p>`));
  }
  reportActions(problem || {}, step, hint, node);
  return node;
}

export function defaultHint(problem) {
  if (problem && problem.need_pin) {
    return "Введите PIN-код с экрана компьютера.";
  }
  if (problem && problem.offline) {
    return "Запустите ТАРС и обновите страницу.";
  }
  if (problem && problem.status === 401) {
    return "Откройте «Настройки → Ключи» и проверьте ключи.";
  }
  if (problem && problem.status === 429) {
    return "Подождите минуту и повторите.";
  }
  return "Повторите действие. Если ошибка повторяется, нажмите «Отправить отчёт».";
}

export async function modal(title, html) {
  const host = document.getElementById("modal");
  const box = document.getElementById("modal-box");
  if (!host || !box) {
    toast("Окно не открылось: разметка экрана не загрузилась. "
      + "Обновите страницу.", "error");
    // Отдаём узел вне DOM, иначе код вызывателя упадёт на заполнении полей.
    return el("<div></div>");
  }
  closeModal();
  box.appendChild(el(`<h2>${title}</h2>`));
  if (html) {
    box.appendChild(el(`<div class="content">${html}</div>`));
  }
  const row = el('<div class="row" style="margin-top:14px"></div>');
  const close = document.createElement("button");
  close.className = "ghost";
  close.textContent = "Закрыть";
  close.onclick = closeModal;
  row.appendChild(close);
  box.appendChild(row);
  host.hidden = false;
  return box;
}

export function closeModal() {
  const host = document.getElementById("modal");
  if (host) host.hidden = true;
  const box = document.getElementById("modal-box");
  clear(box);
}

export function spin(node, on, label = "Жду…") {
  if (on) {
    node.dataset.label = node.dataset.label || node.innerHTML;
    node.innerHTML = `${icon("refresh", "icon")}${label}`;
    node.setAttribute("aria-disabled", "true");
  } else if (node.dataset.label) {
    node.innerHTML = node.dataset.label;
    node.removeAttribute("aria-disabled");
  }
}

export function markNav(route) {
  document.querySelectorAll("[data-nav]").forEach((node) => {
    const active = node.dataset.nav === route ||
      (route === "settings" && node.dataset.nav === "settings");
    node.classList.toggle("active", Boolean(active));
  });
}
```

## File: tars/server/static/index.html
```html
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>ТАРС • Универсальный ИИ-агент</title>
<meta name="description" content="ТАРС: документы, закупки, склад, почта и подключение телефона.">
<meta name="theme-color" content="#0F172A">
<style>
  /* Телефон открыл адрес самого себя: интерфейс не показываем. */
  html[data-self-phone] #app { background: #0F172A; min-height: 100vh; }
  html[data-self-phone] .topbar,
  html[data-self-phone] #screen,
  html[data-self-phone] #toasts,
  html[data-self-phone] #modal { display: none !important; }
</style>
<script>
(function () {
  var MOBILE = /Android|iPhone|iPad|iPod|Opera Mini|IEMobile|Windows Phone|Mobile|Silk/i;

  function card(title, text) {
    var box = document.createElement("div");
    box.setAttribute("style", "margin:24px auto;max-width:520px;background:#222735;" +
      "border:1px solid #334155;border-radius:16px;padding:28px;color:#F8FAFC;" +
      'font-family:Inter,"Segoe UI",system-ui,sans-serif;');
    var head = document.createElement("h1");
    head.textContent = title;
    head.setAttribute("style", "font-size:20px;margin:0 0 12px;");
    var body = document.createElement("p");
    body.textContent = text;
    body.setAttribute("style", "color:#94A3B8;line-height:1.5;margin:0;");
    box.appendChild(head);
    box.appendChild(body);
    return box;
  }

  // Любая ошибка интерфейса, даже в старом браузере, видна текстом.
  // Белый экран не должен оставлять пользователя без объяснения.
  function showCard(title, text) {
    var app = document.getElementById("app");
    if (!app) return;
    app.innerHTML = "";
    app.appendChild(card(title, text));
  }

  var FIX = "Обновите страницу. Если ошибка повторяется, перезапустите " +
    "программу ТАРС на компьютере.";

  window.addEventListener("error", function (event) {
    var message = (event && event.message) || "ошибка без описания";
    showCard("Экран не открылся", "Ошибка: " + message + ". " + FIX);
  });

  window.addEventListener("unhandledrejection", function (event) {
    var reason = event && event.reason;
    var message = (reason && reason.message) || String(reason || "ошибка без описания");
    showCard("Экран не открылся", "Ошибка: " + message + ". " + FIX);
  });

  // Телефон, открывший адрес самого себя: интернет уходит в никуда,
  // получается белый экран. Показываем причину вместо интерфейса.
  var host = String(location.hostname || "").toLowerCase();
  var selfPhone = host === "localhost" || host === "127.0.0.1" ||
    /^127(\.\d+){3}$/.test(host);
  if (selfPhone && MOBILE.test(String(navigator.userAgent || ""))) {
    document.documentElement.setAttribute("data-self-phone", "1");
    window.addEventListener("DOMContentLoaded", function () {
      showCard("Это адрес самого телефона",
        "Отсканируйте QR-код с компьютера заново. Этот адрес открывает " +
        "сам телефон, а не программу ТАРС.");
    });
  }
})();
</script>
<link rel="manifest" href="__STATIC__/manifest.webmanifest">
<link rel="icon" type="image/png" sizes="32x32" href="__STATIC__/icons/favicon-32.png">
<link rel="apple-touch-icon" href="__STATIC__/icons/apple-touch-icon.png">
<link rel="stylesheet" href="__STATIC__/css/base.css">
<link rel="stylesheet" href="__STATIC__/css/chat.css">
<link rel="stylesheet" href="__STATIC__/css/panels.css">
</head>
<body>
<div id="app" class="app">
  <header class="topbar">
    <span class="dot" id="dot" title="связь с ядром"></span>
    <strong class="brand">ТАРС</strong>
    <small id="status" class="status">проверяю связь…</small>
    <nav class="nav" id="nav">
      <a href="#/chat" data-nav="chat">Чат</a>
      <a href="#/files" data-nav="files">Файлы</a>
      <a href="#/settings" data-nav="settings">Настройки</a>
      <a href="#/guide" data-nav="guide">Справка</a>
      <a href="#/diag" data-nav="diag">Диагностика</a>
    </nav>
  </header>
  <main id="screen" class="screen" aria-live="polite"></main>
  <div id="toasts" class="toasts" role="status"></div>
  <div id="modal" class="modal" hidden>
    <div class="modal-box" id="modal-box" role="dialog" aria-modal="true"></div>
  </div>
</div>
<script>
  // Адрес самого телефона с мобильного браузера: интерфейс не грузим,
  // вместо него работает карточка из начала страницы.
  if (document.documentElement.hasAttribute("data-self-phone")) {
    var entry = document.querySelector('script[type="module"]');
    if (entry && entry.parentNode) {
      entry.parentNode.removeChild(entry);
    }
  }
</script>
<script type="module" src="__STATIC__/js/app.js"></script>
<noscript>Для работы ТАРС нужен JavaScript в программе.</noscript>
</body>
</html>
```

## File: tars/server/static/manifest.webmanifest
```
{
  "name": "ТАРС • Универсальный ИИ-агент",
  "short_name": "ТАРС",
  "description": "Документы, закупки, склад и почта: тот же ТАРС, что на компьютере.",
  "lang": "ru",
  "dir": "ltr",
  "start_url": "/",
  "scope": "/",
  "display": "standalone",
  "orientation": "portrait-primary",
  "background_color": "#0F172A",
  "theme_color": "#0F172A",
  "icons": [
    {
      "src": "/icons/icon-192.png",
      "sizes": "192x192",
      "type": "image/png",
      "purpose": "any"
    },
    {
      "src": "/icons/icon-512.png",
      "sizes": "512x512",
      "type": "image/png",
      "purpose": "any"
    },
    {
      "src": "/icons/icon-maskable-192.png",
      "sizes": "192x192",
      "type": "image/png",
      "purpose": "maskable"
    },
    {
      "src": "/icons/icon-maskable-512.png",
      "sizes": "512x512",
      "type": "image/png",
      "purpose": "maskable"
    }
  ]
}
```

## File: tars/server/static/sw.js
```javascript
/* Service worker: оболочка интерфейса открывается без интернета.

Файлы интерфейса берём из сети-first: после обновления программы
пользователь сразу видит новую версию, а не старую из кэша.
Кэш работает только когда сети нет.
Ответы других доменов не кэшируются: они к программе не относятся.
*/

const CACHE = "tars-shell-v5";
const SHELL = [
  "/",
  "/index.html",
  "/sw.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
    )).then(() => self.clients.claim())
  );
});

function notLoaded() {
  return new Response(
    "Программа не открылась: нет связи с компьютером. " +
      "Запустите ТАРС и откройте адрес заново.",
    { status: 504, headers: { "Content-Type": "text/plain; charset=utf-8" } }
  );
}

// Оболочка: одна повторная попытка сети, потом свежий index.html из кэша.
// Пустого ответа быть не должно: телефон увидел бы белый экран.
async function shellFromNetwork(request) {
  let response;
  try {
    response = await fetch(request);
  } catch (first) {
    try {
      response = await fetch("/index.html");
    } catch (second) {
      const cached = await caches.match("/index.html");
      return cached || notLoaded();
    }
  }
  if (response && response.ok) {
    const copy = response.clone();
    caches.open(CACHE).then((cache) => cache.put("/index.html", copy));
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }
  const wantsHtml = (request.headers.get("accept") || "").includes("text/html");
  if (request.mode === "navigate" || wantsHtml) {
    event.respondWith(shellFromNetwork(request));
    return;
  }
  if (url.pathname.includes("/api/")) {
    event.respondWith(fetch(request).catch(() => caches.match("/index.html")));
    return;
  }
  event.respondWith(
    fetch(request).then((response) => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy));
      }
      return response;
    }).catch(() => caches.match(request).then((cached) =>
      cached || caches.match("/index.html")))
  );
});
```

## File: tars/server/__init__.py
```python
"""Веб-сервер TARS: FastAPI-приложение и маршруты API."""

from .app import create_app

__all__ = ["create_app"]
```

## File: tars/server/app.py
```python
"""Сборка FastAPI-приложения: подключение модулей и обработка ошибок."""

from __future__ import annotations

import mimetypes

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import (
    config,
    connect,
    db,
    docskills,
    documents,
    errors,
    icons,
    knowledge,
    orgcard,
    scheduler,
    secrets,
    tools,
)
from . import (
    routes_backup,
    routes_charts,
    routes_chats,
    routes_commands,
    routes_custom_tools,
    routes_connect,
    routes_diag,
    routes_docs,
    routes_export,
    routes_guide,
    routes_images,
    routes_keys,
    routes_kb,
    routes_mail,
    routes_models,
    routes_memory,
    routes_ocr,
    routes_org,
    routes_report,
    routes_rostender,
    routes_search,
    routes_setup,
    
    routes_staff,
    routes_stamps,
    routes_stream,
    routes_system,
    routes_templates,
    routes_tender_letters,
    routes_uploads,
    routes_voice,
    routes_warehouse,
    routes_web,
    routes_watches,
    routes_zip,
)


class NoStoreStatic(StaticFiles):
    """Статика без кэша: после обновления программы браузер берёт новые файлы.

    Без этого окно или телефон могут показать старую версию интерфейса
    из своего кэша.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        return response


NO_STORE = {"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"}


def create_app() -> FastAPI:
    """Создаёт приложение и поднимает данные при старте процесса."""
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    config.ensure_dirs()
    errors.install_global_handlers()
    db.init_db()
    documents.ensure_document_rule()
    docskills.ensure_skills()
    knowledge.ensure_index()
    orgcard.ensure_table()
    imported = secrets.bootstrap()
    scheduler.ensure_table()
    scheduler.ensure_watch_table()
    scheduler.ensure_watch_chat_depth()
    scheduler.start()
    icons.ensure_icons()
    connect.ensure_pin()
    app = FastAPI(title="TARS", version=config.APP_VERSION)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(routes_connect.PinGuard)
    for router in (
        routes_system.router,
        routes_backup.router,
        routes_setup.router,
        routes_models.router,
        routes_memory.router,
        routes_commands.router,
        routes_custom_tools.router,
        routes_export.router,
        routes_chats.router,
        routes_stream.router,
        routes_connect.router,
        routes_diag.router,
        routes_guide.router,
        routes_keys.router,
        routes_report.router,
        routes_org.router,
        routes_staff.router,
        routes_stamps.router,
        routes_ocr.router,
        routes_kb.router,
        routes_docs.router,
        routes_templates.router,
        routes_charts.router,
        routes_images.router,
        routes_zip.router,
        routes_rostender.router,
        routes_search.router,
        routes_uploads.router,
        routes_warehouse.router,
        routes_mail.router,
        routes_web.router,
        routes_voice.router,
        routes_watches.router,

        routes_tender_letters.router,
    ):
        app.include_router(router, prefix="/api")

    @app.exception_handler(errors.TarsError)
    async def tars_error_handler(request: Request, exc: errors.TarsError):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "message": errors.handle(exc, exc.step)},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        message = errors.handle(exc, f"{request.method} {request.url.path}")
        return JSONResponse(status_code=500, content={"ok": False, "message": message})

    if config.STATIC_DIR.exists():
        prefix = config.STATIC_PREFIX

        @app.get("/", include_in_schema=False)
        @app.get("/index.html", include_in_schema=False)
        async def index_page() -> HTMLResponse:
            html = (config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
            html = html.replace("__STATIC__", prefix)
            return HTMLResponse(html, headers=NO_STORE)

        app.mount(prefix, NoStoreStatic(directory=str(config.STATIC_DIR), html=True))
        app.mount("/", NoStoreStatic(directory=str(config.STATIC_DIR), html=False))
    return app


app = create_app()
```

## File: tars/server/routes_backup.py
```python
"""Маршруты резервной копии: скачать все данные и восстановить их из архива."""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import APIRouter, File, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from .. import config, db, errors

router = APIRouter(tags=["backup"])

# Временный шум не попадает в архив: служебный файл порта,
# загрузки пользователя и файлы журналов базы.
# Остальное в папке Data копируем целиком.
SKIP_DIRS = {"__pycache__", "uploads"}
SKIP_FILES = {
    "port_busy.html",
    "tars.db-wal",
    "tars.db-shm",
}
SKIP_SUFFIXES = (".pyc", ".pyo")
UPLOAD_CHUNK = 1024 * 1024
MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024
DB_NAME = "tars.db"
OLD_PREFIX = "старая-"


def _skipped(parts: tuple[str, ...], skip_tools: bool = False) -> bool:
    """Решает, попадёт ли файл в архив или в распаковку."""
    if not parts:
        return True
    if skip_tools and parts[0] == "tools":
        return True
    if any(part in SKIP_DIRS for part in parts):
        return True
    name = parts[-1]
    if name in SKIP_FILES:
        return True
    return name.endswith(SKIP_SUFFIXES)


def _temp_file(prefix: str) -> tuple[Path, int]:
    """Создаёт пустой временный файл: архив собираем и читаем с диска."""
    handle, name = tempfile.mkstemp(prefix=prefix, suffix=".zip")
    return Path(name), handle


def _checkpoint() -> None:
    """Переносит записи журнала WAL в файл базы: архив получается полным."""
    try:
        conn = db.connect()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.commit()
    except Exception:  # noqa: BLE001 - архиву хватает файла базы без точки
        pass


def _build_archive() -> Path:
    """Собирает zip с папкой данных во временный файл и возвращает его путь."""
    source = config.DATA_DIR
    if not source.is_dir():
        raise errors.TarsError(
            "Папка данных не найдена. Проверьте папку Data рядом с программой.",
            step="резервная копия",
        )
    if not (source / DB_NAME).is_file():
        raise errors.TarsError(
            "База данных не найдена. Запустите программу и попробуйте снова.",
            step="резервная копия",
        )
    _checkpoint()
    target, handle = _temp_file("tars-backup-")
    os.close(handle)
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(source.rglob("*")):
                if not path.is_file():
                    continue
                relative = path.relative_to(source)
                if _skipped(relative.parts):
                    continue
                archive.write(path, arcname=relative.as_posix())
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise errors.TarsError(
            "Не получилось подготовить архив. Освободите место на диске "
            "и нажмите «Скачать резервную копию» снова.",
            step="резервная копия",
            cause=exc,
        )
    return target


def _backup_name() -> str:
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M")
    return f"TARS-копия-{stamp}.zip"


@router.get("/backup/path")
def backup_path() -> dict[str, Any]:
    """Путь к активной папке данных: той, которую использует программа."""
    folder = config.DATA_DIR
    return {"ok": True, "path": str(folder), "exists": folder.is_dir()}


@router.post("/backup/create")
def create_backup() -> Response:
    """Отдаёт архив всех данных на скачивание. Ничего не удаляет."""
    target = _build_archive()
    response = FileResponse(
        str(target),
        media_type="application/zip",
        filename=_backup_name(),
    )
    response.headers["X-TARS-Backup-Bytes"] = str(target.stat().st_size)
    response.background = BackgroundTask(target.unlink, missing_ok=True)
    return response


async def _save_upload(file: UploadFile) -> Path:
    """Пишет загруженный архив во временный файл, проверяя размер."""
    target, handle = _temp_file("tars-restore-")
    os.close(handle)
    written = 0
    try:
        with open(target, "wb") as out:
            while True:
                chunk = await file.read(UPLOAD_CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_BACKUP_BYTES:
                    raise errors.TarsError(
                        "Файл копии больше 2 ГБ. Возьмите другую копию "
                        "или освободите место на диске.",
                        step="резервная копия",
                    )
                out.write(chunk)
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise errors.TarsError(
            "Не получилось сохранить загруженный файл. Попробуйте ещё раз.",
            step="резервная копия",
            cause=exc,
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target


def _archive_entries(archive_path: Path) -> list[str]:
    """Имена файлов архива без папок и без общего корня, если он есть."""
    if not zipfile.is_zipfile(archive_path):
        raise errors.TarsError(
            "Это не резервная копия ТАРС: файл не похож на архив zip. "
            "Выберите файл «TARS-копия-дата-время.zip».",
            step="резервная копия",
        )
    with zipfile.ZipFile(archive_path) as archive:
        names = [name for name in archive.namelist() if not name.endswith("/")]
    if DB_NAME in names:
        return names
    tops = {PurePosixPath(name).parts[0] for name in names if name.strip()}
    if len(tops) == 1:
        top = tops.pop()
        if f"{top}/{DB_NAME}" in names:
            return [name[len(top) + 1:] for name in names]
    raise errors.TarsError(
        "Это не резервная копия ТАРС: в архиве нет файла базы tars.db. "
        "Выберите файл «TARS-копия-дата-время.zip», "
        "который вы сделали кнопкой «Скачать резервную копия».",
        step="резервная копия",
    )


def _extract(archive_path: Path, entries: list[str]) -> None:
    """Распаковывает архив в папку данных, пропуская папку tools."""
    root = config.DATA_DIR.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for name in entries:
            parts = PurePosixPath(name).parts
            if _skipped(parts, skip_tools=True):
                continue
            destination = (root.joinpath(*parts)).resolve()
            if destination != root and root not in destination.parents:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, open(destination, "wb") as out:
                shutil.copyfileobj(source, out)


def _restore(archive_path: Path) -> None:
    """Заменяет папку данных данными из архива. Старую папку переименовывает."""
    source = config.DATA_DIR
    if not source.is_dir():
        raise errors.TarsError(
            "Папка данных не найдена. Проверьте папку Data рядом с программой.",
            step="резервная копия",
        )
    entries = _archive_entries(archive_path)

    # Соединение с базой закрываем: иначе Windows не даст переименовать папку.
    db.reset()
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    old_folder = source.parent / f"{OLD_PREFIX}{stamp}"
    number = 2
    while old_folder.exists():
        old_folder = source.parent / f"{OLD_PREFIX}{stamp}-{number}"
        number += 1
    moved = False
    try:
        shutil.move(str(source), str(old_folder))
        moved = True
        source.mkdir(parents=True, exist_ok=True)
        _extract(archive_path, entries)
        _carry_missing(old_folder, source)
        config.ensure_dirs()
    except errors.TarsError:
        _rollback(old_folder, source, moved)
        raise
    except Exception as exc:
        _rollback(old_folder, source, moved)
        raise errors.TarsError(
            "Не получилось восстановить данные из архива. "
            "Старые данные остались на месте.",
            step="резервная копия",
            cause=exc,
        )


def _carry_missing(old_folder: Path, source: Path) -> None:
    """Переносит папки, которых не было в архиве: инструменты и загрузки.

    Без переноса восстановление удалило бы то, что скачала программа.
    """
    for entry in sorted(old_folder.iterdir()):
        if not entry.is_dir() or entry.name in SKIP_DIRS:
            continue
        if (source / entry.name).exists():
            continue
        try:
            shutil.copytree(entry, source / entry.name)
        except OSError:
            # Файл занят запущенным процессом: программа скачает его снова.
            continue


def _rollback(old_folder: Path, source: Path, moved: bool) -> None:
    """Возвращает старую папку на место, если распаковка не удалась."""
    if moved and old_folder.is_dir() and not source.exists():
        shutil.move(str(old_folder), str(source))


@router.post("/backup/restore")
async def restore_backup(file: UploadFile = File(...)) -> dict[str, Any]:
    """Принимает архив копии, заменяет данные и просит программу перезапуститься."""
    archive_path = await _save_upload(file)
    try:
        await run_in_threadpool(_restore, archive_path)
    finally:
        archive_path.unlink(missing_ok=True)
    return {
        "ok": True,
        "restart": True,
        "message": "Данные восстановлены. Программа перезапустится.",
    }
```

## File: tars/server/routes_charts.py
```python
"""Маршруты диаграмм: сборка картинки и вставка в документ."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter

from .. import artifacts, db, errors
from ..builders import charts

router = APIRouter(tags=["charts"])

KINDS = ("bar", "line", "pie", "hbar")


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


def _inline(path: str) -> str:
    """Картинка в ответе для показа в чате, если файл невелик."""
    from pathlib import Path

    file = Path(path)
    if not file.exists() or file.stat().st_size > 400 * 1024:
        return ""
    encoded = base64.b64encode(file.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


@router.post("/charts")
def create_chart(payload: dict[str, Any]) -> dict[str, Any]:
    """Рисует диаграмму по числам и возвращает карточку файла."""
    body = payload or {}
    spec = body.get("chart") or body.get("spec") or body
    from .. import documents

    target = artifacts.ensure_dirs()
    path = documents.unique_path(target, "диаграмма.png")
    rendered = charts.render(spec, path, path.with_suffix(".svg"))
    item = artifacts.save(
        kind="chart",
        file_name=path.name,
        file_path=path,
        mime="image/png",
        chat_id=_chat_id(body.get("chat_id")),
        title=str(spec.get("title") or "диаграмма"),
    )
    return {
        "ok": True,
        "item": item,
        "message": "Диаграмма готова. Её можно вставить в документ или скачать.",
        "image": _inline(rendered["png"]),
        "svg": rendered.get("svg", ""),
    }


@router.get("/charts/kinds")
def chart_kinds() -> dict[str, Any]:
    return {"ok": True, "kinds": list(KINDS), "message": ", ".join(KINDS)}


@router.post("/charts/inline")
def chart_inline(payload: dict[str, Any]) -> dict[str, Any]:
    """Рисует диаграмму и сразу отдаёт картинку без записи в список файлов."""
    body = payload or {}
    spec = body.get("chart") or body.get("spec") or body
    from pathlib import Path

    path = artifacts.ensure_dirs() / "черновик.png"
    rendered = charts.render(spec, path)
    try:
        path.unlink()
    except OSError:
        pass
    return {"ok": True, "image": _inline(rendered["png"]), "width": rendered["width"],
            "height": rendered["height"], "message": "Диаграмма готова."}
```

## File: tars/server/routes_chats.py
```python
"""Маршруты чатов: список, создание, сообщения, режимы, встроенные команды."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors, mail, memory, providers, secrets, usage

router = APIRouter(tags=["chats"])

# Сжатие сессии: своя сводка вместо десятков старых сообщений.
COMPACT_PROMPT = (
    "Сожми переписку для сохранения контекста. Дай коротко: "
    "1) что просили; 2) что сделано до сжатия — списком по пунктам "
    "(какие документы, заявки, письма, ответы по закупкам); "
    "3) какие документы и данные собраны; 4) открытые вопросы и "
    "договорённости. Без воды и общих слов."
)
COMPACT_KEEP = 20
# Своё сжатие сессии: порог заполнения контекста в процентах. Сессия живёт
# на всё окно модели и сжимается только у самого предела, как в opencode.
AUTO_COMPACT_PERCENT = 95
# Ниже этого числа сообщений сжать нечего: сводка не короче оставшейся истории.
AUTO_COMPACT_MIN_MESSAGES = 26


def _public_chat(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "agent_id": row["agent_id"],
        "mode": row["mode"],
        "depth": row["depth"],
        "model_id": row["model_id"] or providers.current_model_id(),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/chats")
def list_chats() -> dict[str, Any]:
    rows = db.fetch_all("SELECT * FROM chats ORDER BY updated_at DESC, id DESC")
    return {"ok": True, "chats": [_public_chat(row) for row in rows]}


@router.post("/chats")
def create_chat(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    chat_id = db.execute(
        "INSERT INTO chats (title, agent_id, mode, depth, model_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            str(payload.get("title") or "Новый чат"),
            payload.get("agent_id"),
            str(payload.get("mode") or "do"),
            str(payload.get("depth") or "fast"),
            payload.get("model_id") or providers.current_model_id(),
        ),
    )
    return {"ok": True, "chat": _public_chat(db.fetch_one(
        "SELECT * FROM chats WHERE id = ?", (chat_id,)
    ) or {})}


@router.get("/chats/{chat_id}")
def get_chat(chat_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="чаты")
    return {"ok": True, "chat": _public_chat(row)}


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: int) -> dict[str, Any]:
    db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
    db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    return {"ok": True}


@router.put("/chats/{chat_id}")
def rename_chat(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Меняет название чата."""
    title = str(payload.get("title") or "").strip()
    if not title:
        raise errors.TarsError("Укажите название чата.", step="чаты")
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="чаты")
    db.execute(
        "UPDATE chats SET title = ?, updated_at = datetime('now') WHERE id = ?",
        (title, chat_id),
    )
    return {"ok": True, "chat": _public_chat(
        db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,)) or row
    )}


@router.get("/chats/{chat_id}/messages")
def chat_messages(chat_id: int) -> dict[str, Any]:
    rows = db.fetch_all(
        "SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)
    )
    for row in rows:
        row["tool_args"] = db.loads(row.get("tool_args"))
        row["steps"] = db.loads(row.get("steps"))
    return {"ok": True, "messages": rows}


@router.put("/chats/{chat_id}/mode")
def set_mode(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    mode = str(payload.get("mode") or "do")
    if mode not in ("do", "advise"):
        raise errors.TarsError(
            "Режим только «Сделай» (do) или «Советуй» (advise).", step="режим"
        )
    db.execute("UPDATE chats SET mode = ? WHERE id = ?", (mode, chat_id))
    return {"ok": True, "mode": mode}


@router.put("/chats/{chat_id}/depth")
def set_depth(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    depth = str(payload.get("depth") or "fast")
    if depth not in db.DEPTH_VALUES:
        raise errors.TarsError(
            "Анализ только «Быстрый» (fast), «Глубокий» (deep) или «Авто» (auto).",
            step="режим",
        )
    db.set_chat_depth(chat_id, depth)
    return {"ok": True, "depth": depth}


@router.put("/chats/{chat_id}/model")
def set_model(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    model_id = str(payload.get("model_id") or "").strip()
    if not model_id:
        raise errors.TarsError("Укажите модель.", step="модель")
    db.execute("UPDATE chats SET model_id = ? WHERE id = ?", (model_id, chat_id))
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)", (model_id,)
    )
    return {"ok": True, "model_id": model_id}


@router.get("/chats/{chat_id}/context")
def chat_context(chat_id: int) -> dict[str, Any]:
    """Расход контекста чата: токены провайдера или оценка по символам."""
    return {"ok": True, **usage.context_info(chat_id)}


def _summary_messages(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Старые сообщения чата одним списком для просьбы о сжатии."""
    items: list[dict[str, Any]] = []
    for row in rows:
        role = row["role"]
        content = str(row.get("content") or "")
        if role == "user":
            items.append({"role": "user", "content": content})
        elif role == "assistant":
            if content:
                items.append({"role": "assistant", "content": content})
        elif role == "tool":
            items.append(
                {
                    "role": "user",
                    "content": f"Результат инструмента "
                    f"{row.get('tool_name')}: {row.get('tool_result')}",
                }
            )
    return items


def _removed_tokens(rows: list[dict[str, Any]]) -> int:
    """Оценка сэкономленных токенов: текст удаляемых сообщений."""
    total = 0
    for row in rows:
        text = str(row.get("content") or "")
        if not text:
            text = str(row.get("tool_result") or "")
        total += memory.estimate_tokens(text)
    return total


def _tokens_text(value: int) -> str:
    if value >= 1000:
        return f"{round(value / 1000)} тыс."
    return str(value)


def compact_session(chat_id: int) -> dict[str, Any]:
    """Сердце сжатия: сводка модели вместо старых сообщений, свежие 20 остаются.

    Один путь для команды /compact и для собственного сжатия сессии: правило
    «сводка + последние 20 сообщений» меняется только здесь.
    """
    chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if chat is None:
        raise errors.TarsError("Чат не найден.", step="команды")
    rows = db.fetch_all(
        "SELECT id, role, content, tool_name, tool_result FROM messages "
        "WHERE chat_id = ? ORDER BY id",
        (chat_id,),
    )
    # За последними 20 сообщениями остаётся только прежняя сводка: сжимать нечего.
    if len(rows) - COMPACT_KEEP <= 1:
        return {
            "compacted": False,
            "message": f"Сжимать нечего: в чате {len(rows)} сообщений.",
        }
    old = rows[:-COMPACT_KEEP]
    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки.", step="команды"
        )
    model = chat.get("model_id") or providers.current_model_id()
    try:
        result = providers.chat(
            provider,
            model,
            [{"role": "system", "content": COMPACT_PROMPT}]
            + _summary_messages(old),
            stream=False,
        )
    except errors.ProviderError as exc:
        return {
            "compacted": False,
            "message": f"Сессию сжать не получилось: {exc.message}",
        }
    digest = result.text.strip()
    if not digest:
        return {
            "compacted": False,
            "message": "Сессию сжать не получилось: модель вернула пустой ответ.",
        }
    saved = _removed_tokens(old)
    db.execute(
        "INSERT INTO messages (chat_id, role, content, steps) VALUES (?, ?, ?, ?)",
        (
            chat_id,
            "assistant",
            f"Сжатие сессии\n\n{digest}",
            db.dumps({"compact": True}),
        ),
    )
    ids = [row["id"] for row in old]
    marks = ",".join("?" * len(ids))
    db.execute(
        f"DELETE FROM messages WHERE chat_id = ? AND id IN ({marks})",
        (chat_id, *ids),
    )
    db.execute(
        "UPDATE chats SET updated_at = datetime('now') WHERE id = ?", (chat_id,)
    )
    kept = len(rows) - len(old)
    return {
        "compacted": True,
        "before": len(rows),
        "after": kept + 1,
        "saved": saved,
    }


def compact_chat(chat_id: int) -> dict[str, Any]:
    """Сжатие по команде /compact: ответ пользователю одной фразой."""
    result = compact_session(chat_id)
    if not result.get("compacted"):
        return {"ok": True, "message": result.get("message") or "Сжимать нечего."}
    return {
        "ok": True,
        "message": f"Сессия сжата: было {result['before']} сообщений, "
        f"стало {result['after']}. "
        f"Остатки: последние {COMPACT_KEEP} сообщений и сводка. "
        f"Примерная экономия контекста: {_tokens_text(result['saved'])} токенов.",
    }


def auto_compact_enabled() -> bool:
    """Настройка «сжать сессию сама»: ключ settings auto_compact, по умолчанию включена."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'auto_compact'")
    if row is None:
        return True
    return str(row.get("value") or "") != "0"


def maybe_auto_compact(chat_id: int) -> dict[str, Any] | None:
    """Сжатие сессии перед ходом: порог контекста достигнут — чат сжимается сам.

    Возвращает числа для заметки в чат или None, если сжатие не нужно либо не
    получилось. Сбой сводки ход не ломает: пользователь получает обычный ответ.
    После сжатия доля контекста падает ниже порога, поэтому одно и то же
    заполнение повторно не сжимается.
    """
    if not auto_compact_enabled():
        return None
    total = int(
        db.scalar("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,)) or 0
    )
    if total < AUTO_COMPACT_MIN_MESSAGES:
        return None
    try:
        info = usage.context_info(chat_id)
    except errors.TarsError:
        return None
    limit = int(info.get("context_limit") or 0)
    used = int(info.get("used") or 0)
    if not limit or used < limit * AUTO_COMPACT_PERCENT // 100:
        return None
    try:
        result = compact_session(chat_id)
    except Exception:  # noqa: BLE001 - ход пользователя важнее сжатия
        return None
    if not result.get("compacted"):
        return None
    return {
        "before": int(result.get("before") or total),
        "after": int(result.get("after") or 0),
    }


# Сколько моделей показываем кнопками в команде /model.
MODEL_BUTTON_LIMIT = 20
# Заготовки провайдеров для команды /connect: пользователь повторяет фразу.
CONNECT_TEXT = (
    "Провайдеры, которые подключаются из чата:\n"
    "- RouterAI — https://routerai.ru\n"
    "- OpenRouter — https://openrouter.ai\n"
    "- DeepSeek — https://deepseek.com\n"
    "- OpenAI — https://openai.com\n"
    "- свой OpenAI-совместимый провайдер — нужны только Base URL и ключ\n"
    "Скажите так: подключи провайдера <название>, базовый адрес <url>, "
    "ключ <ключ>. Например: подключи провайдера OpenRouter, базовый адрес "
    "https://openrouter.ai/api/v1, ключ sk-or-...."
)
TENDERS_TEXT = (
    "Напишите, что искать, например: найди закупки на обслуживание "
    "кондиционеров в Москве. Можно уточнить цену, срок и регион: "
    "«найди закупки на поставку бумаги А4 до 200 тысяч рублей в "
    "Санкт-Петербурге»."
)
MODEL_EMPTY_TEXT = (
    "Список моделей пуст. Добавьте провайдера в Настройках или скажите "
    "«подключи провайдера RouterAI ключ ...»."
)
BACKUP_FALLBACK_TEXT = (
    "Скопируйте папку данных целиком — это и есть резервная копия. "
    "Папка: {path}."
)


def _model_options() -> list[dict[str, str]]:
    """Кнопки моделей: текущая первой, дальше по идентификатору."""
    rows = db.fetch_all("SELECT model_id, name FROM models ORDER BY model_id")
    current = providers.current_model_id()
    ordered = sorted(
        rows,
        key=lambda row: (str(row.get("model_id") or "") != current,
                         str(row.get("model_id") or "")),
    )
    options: list[dict[str, str]] = []
    for row in ordered[:MODEL_BUTTON_LIMIT]:
        model_id = str(row.get("model_id") or "").strip()
        if not model_id:
            continue
        label = str(row.get("name") or "").strip() or model_id
        options.append({"label": label, "value": model_id})
    return options


def model_command(chat_id: Any, emit: Any = None) -> dict[str, Any]:
    """Команда /model: список моделей кнопками, выбор сохраняется."""
    if not chat_id:
        raise errors.TarsError("Выберите чат, чтобы сменить модель.", step="команды")
    options = _model_options()
    if not options:
        return {"ok": True, "message": MODEL_EMPTY_TEXT}
    question = "Какую модель включить?"
    if emit is None:
        # Команду вызвали без потока (POST /api/commands): отвечаем текстом.
        current = providers.current_model_id()
        lines = [question]
        for item in options:
            mark = " ← текущая" if item["value"] == current else ""
            lines.append(f"- {item['value']} — {item['label']}{mark}")
        lines.append("Скажите «включи модель <идентификатор>», чтобы переключить.")
        return {"ok": True, "message": "\n".join(lines)}
    emit({
        "type": "question",
        "question": question,
        "options": options,
        "action": "model",
        "text": question,
    })
    # Текст ответа не нужен: команда ответила карточкой с кнопками.
    return {"ok": True, "event": True, "message": question}


def keys_command() -> dict[str, Any]:
    """Команда /keys: какие ключи заполнены, а какие нужно вставить."""
    known = list(secrets.KEY_NAMES)
    for name in secrets.list_names():
        if name not in known:
            known.append(name)
    missing = [name for name in known if not secrets.get_value(name)]
    filled = [name for name in known if secrets.get_value(name)]
    lines = ["Ключи доступа:"]
    if missing:
        lines.append("Не заполнены: " + ", ".join(missing) + ".")
    if filled:
        masks = [
            f"{name} ({secrets.mask(secrets.get_value(name))})" for name in filled
        ]
        lines.append("Заполнены: " + ", ".join(masks) + ".")
    lines.append(
        "Вставьте ключ следующим сообщением, агент его сохранит: "
        "значение видно только вам и в чат не печатается."
    )
    return {"ok": True, "message": "\n".join(lines)}


def mode_command(chat_id: int, advise: bool) -> dict[str, Any]:
    """Команда /do и /advise: режим работы агента для этого чата."""
    mode = "advise" if advise else "do"
    _chat_row(chat_id)
    db.execute(
        "UPDATE chats SET mode = ?, updated_at = datetime('now') WHERE id = ?",
        (mode, chat_id),
    )
    title = "Советуй" if advise else "Сделай"
    return {"ok": True, "message": f"Режим «{title}» включён для этого чата."}


def depth_command(chat_id: int, deep: bool) -> dict[str, Any]:
    """Команда /deep и /fast: глубина анализа для чата и для новых чатов."""
    depth = "deep" if deep else "fast"
    _chat_row(chat_id)
    db.set_chat_depth(chat_id, depth)
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('default_depth', ?)",
        (depth,),
    )
    title = "Глубокий" if deep else "Быстрый"
    return {
        "ok": True,
        "message": f"Анализ «{title}» включён для этого чата и для новых чатов.",
    }


def memory_command() -> dict[str, Any]:
    """Команда /memory: список сохранённых правил."""
    rules = memory.list_rules(enabled_only=True)
    if not rules:
        return {
            "ok": True,
            "message": "Сохранённых правил нет. Скажите: «Запомни правило: "
            "шрифт 14».",
        }
    lines = [f"- {rule['text']}" for rule in rules]
    return {"ok": True, "message": "Правила:\n" + "\n".join(lines)}


def backup_command() -> str:
    """Команда /backup: резервная копия той же функцией, что и маршрут."""
    fallback = BACKUP_FALLBACK_TEXT.format(path=config.DATA_DIR)
    try:
        from .routes_backup import _backup_name, _build_archive
    except Exception:  # noqa: BLE001 - маршрут может быть недоступен
        return fallback
    try:
        target = _build_archive()
    except errors.TarsError as exc:
        return f"Резервную копию сделать не получилось: {exc.message}\n{fallback}"
    except Exception as exc:  # noqa: BLE001 - сбой архива не роняет чат
        errors.log_error(exc, "резервная копия")
        return f"Резервную копию сделать не получилось.\n{fallback}"
    return (
        f"Резервная копия готова: {_backup_name()}.\n"
        f"Файл: {target}\n"
        "Скачать её можно в Настройках, раздел «Данные». Файл остаётся "
        "во временной папке: после скачивания его можно удалить."
    )


def _chat_row(chat_id: int) -> dict[str, Any]:
    """Строка чата: команды меняют настройки этого чата."""
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="команды")
    return row


@router.post("/commands")
def run_command(payload: dict[str, Any] = Body(...), emit: Any = None) -> dict[str, Any]:
    """Команды чата: /clear, /compact, /help, /skills, /agents и новые.

    emit — поток событий SSE. Команда, которая отвечает карточкой с кнопками
    (/model), отправляет событие «question» сама и возвращает event: True.
    """
    text = str(payload.get("text") or "").strip()
    if not text.startswith("/"):
        raise errors.TarsError("Это не команда. Команды начинаются с «/».", step="команды")
    command = text.split()[0].lower()
    if command == "/clear":
        chat_id = payload.get("chat_id")
        if chat_id:
            db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        return {"ok": True, "message": "История чата очищена."}
    if command == "/compact":
        chat_id = payload.get("chat_id")
        if not chat_id:
            raise errors.TarsError("Выберите чат, чтобы сжать сессию.", step="команды")
        return compact_chat(int(chat_id))
    if command == "/help":
        return {
            "ok": True,
            "message": "Команды: /clear очистить чат, /compact сжать длинную "
            "сессию, /skills навыки, /agents субагенты. "
            "Субагента вызывайте так: @Юрист проверь договор. "
            "Правило запомните так: Запомни правило: шрифт 14.\n"
            "Ещё: /model сменить модель, /keys какие ключи заполнены, "
            "/connect как подключить провайдера, /fast быстрый анализ, "
            "/deep глубокий анализ, /do режим «Сделай», /advise режим "
            "«Советуй», /tenders как искать закупки, /memory правила, "
            "/backup резервная копия, /doctor диагностика почты "
                "(«/doctor selftest» — с тестовым письмом).",
        }
    if command == "/skills":
        items = memory.list_skills()
        if not items:
            return {"ok": True, "message": "Навыков пока нет. Добавьте их в Настройках."}
        lines = [f"- {item['name']}" for item in items]
        return {"ok": True, "message": "Навыки:\n" + "\n".join(lines)}
    if command == "/model":
        return model_command(payload.get("chat_id"), emit)
    if command == "/keys":
        return keys_command()
    if command == "/connect":
        return {"ok": True, "message": CONNECT_TEXT}
    if command in ("/fast", "/deep"):
        chat_id = payload.get("chat_id")
        if not chat_id:
            raise errors.TarsError("Выберите чат, чтобы сменить глубину анализа.",
                                   step="команды")
        return depth_command(int(chat_id), command == "/deep")
    if command in ("/do", "/advise"):
        chat_id = payload.get("chat_id")
        if not chat_id:
            raise errors.TarsError("Выберите чат, чтобы сменить режим.",
                                   step="команды")
        return mode_command(int(chat_id), command == "/advise")
    if command == "/tenders":
        return {"ok": True, "message": TENDERS_TEXT}
    if command == "/memory":
        return memory_command()
    if command == "/backup":
        return {"ok": True, "message": backup_command()}
    if command == "/doctor":
        # Диагностика почты из чата: файлы журналов заказчик не пришлёт.
        rest = text.split()[1:]
        mode = "selftest" if rest and rest[0].lower() == "selftest" else "check"
        return {"ok": True, "message": mail.tool_mail_doctor({"mode": mode})}
    raise errors.TarsError(
        f"Команда {command} пока не поддерживается. Доступны: /clear, /compact, "
        "/help, /model, /keys, /connect, /fast, /deep, /do, /advise, /tenders, "
        "/memory, /backup, /skills, /agents, /doctor.",
        step="команды",
    )
```

## File: tars/server/routes_commands.py
```python
"""Маршруты своих команд: список, сохранение, правка, удаление.

Адрес /api/commands уже занимал встроенный запуск команд (/clear, /help) с
телом {"text": ...}. Чтобы оба способа работали, тело с ключом «name»
сохраняет свою команду, а всё остальное уходит во встроенный запуск.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import commands as cmd, db, errors
from . import routes_chats

router = APIRouter(tags=["commands"])


def _command(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "prompt": row["prompt"],
        "created_at": row["created_at"],
    }


@router.get("/commands")
def list_commands() -> dict[str, Any]:
    return {"ok": True, "commands": cmd.list_commands()}


@router.post("/commands")
def create_command(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if "name" not in payload:
        return routes_chats.run_command(payload)
    command_id = cmd.save_command(
        payload.get("name") or "", payload.get("prompt") or ""
    )
    row = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    if row is None:
        raise errors.TarsError("Команда не сохранилась.", step="команды")
    return {"ok": True, "command": _command(row)}


@router.put("/commands/{command_id}")
def update_command(command_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    if row is None:
        raise errors.TarsError("Команда не найдена.", step="команды")
    cmd.save_command(
        payload.get("name") or row["name"],
        payload.get("prompt") or row["prompt"],
        command_id,
    )
    fresh = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    return {"ok": True, "command": _command(fresh or row)}


@router.delete("/commands/{command_id}")
def delete_command(command_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    if row is None:
        raise errors.TarsError("Команда не найдена.", step="команды")
    cmd.delete_command(command_id)
    return {"ok": True}
```

## File: tars/server/routes_connect.py
```python
"""Маршруты подключения телефона: QR-коды Tailscale и Wi-Fi, PIN и вход по токену."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from .. import config, connect, db, errors, tailscale

router = APIRouter(tags=["connect"])

OPEN_PATHS = (
    "/api/health",
    "/api/connect/pin",
    "/api/connect/pin/login",
)

LAN_CHECK_TIMEOUT = 1.5
LAN_PROBE_WORKERS = 5
LAN_HINT = "Телефон должен быть в той же Wi-Fi сети."
TAILSCALE_HINT = "Телефон подключится из любой сети через Tailscale."
PRIMARY_OK = ("QR для телефона через Tailscale: работает и дома, "
              "и вне дома. Покажите его камере телефона.")
NO_ADDRESS_MESSAGE = ("Основной QR не готов: Tailscale пока не сообщил "
                      "адрес, и ни один адрес по Wi-Fi не отвечает. "
                      "Включите Tailscale или проверьте, что телефон "
                      "в той же сети, и нажмите «Проверить связь».")


def _require_owner(request: Any) -> None:
    """Смену PIN делает только хозяин: этот компьютер или сессия с токеном."""
    if request is None:
        raise errors.TarsError("Смена PIN доступна с компьютера.", step="PIN")
    client = request.client.host if request.client else ""
    if connect.is_local_host(client):
        return
    token = request.headers.get(connect.TOKEN_HEADER) or ""
    if not token:
        token = str(request.cookies.get(connect.TOKEN_COOKIE) or "")
    if not connect.verify_token(token):
        raise errors.TarsError(
            "Смена PIN доступна только с компьютера.", step="PIN"
        )


def _port(request: Request) -> int:
    port = int(getattr(config, "ACTIVE_PORT", 0) or 0)
    if port:
        return port
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'server_port'")
    value = int(str((row or {}).get("value") or 0))
    return value or request.url.port or 8000


def _tailscale_code(port: int) -> dict[str, Any] | None:
    live_url = tailscale.url(port)
    if not live_url:
        return None
    return connect.qr_pair(live_url)


# Сколько адресов этого компьютера перечисляем текстом под QR. У машины
# бывает несколько сетей: Wi-Fi, Ethernet, VPN и виртуальные адаптеры, и
# телефон соединяется не с каждой. QR один, а запасные адреса видны списком.
LAN_CODES_LIMIT = 5


def _codes(port: int) -> list[str]:
    """Адреса текстом: список остаётся для разбора и подписей под QR."""
    codes: list[str] = []
    for ip, ok, problem in _probe_all(port, connect.qr_hosts()[:LAN_CODES_LIMIT]):
        url = connect.lan_url(port, ip)
        if ok:
            codes.append(f"Wi-Fi: {url} (адрес отвечает)")
        else:
            codes.append(f"Wi-Fi: {url} (адрес не отвечает: {problem})")
    live = tailscale.url(port)
    if live:
        codes.append(f"Tailscale: {live} (работает везде)")
    return codes


def _primary(port: int) -> dict[str, Any] | None:
    """Один основной QR: сначала адрес Tailscale, иначе локальная сеть.

    Адрес 127.0.0.1 в QR не попадает: телефон открывал бы сам себя.
    Если ничего не отвечает, QR-кода нет, и экран говорит почему.
    """
    ts_url = tailscale.url(port)
    if ts_url:
        pair = connect.qr_pair(ts_url)
        pair["kind"] = "tailscale"
        pair["note"] = TAILSCALE_HINT
        return pair
    for ip, ok, _problem in _probe_all(port, connect.qr_hosts()[:LAN_CODES_LIMIT]):
        if ok:
            pair = connect.qr_pair(connect.lan_url(port, ip))
            pair["kind"] = "lan"
            pair["note"] = f"{LAN_HINT} Адрес отвечает, телефон подключится."
            return pair
    return None


def _probe(url: str) -> tuple[bool, str]:
    """Один запрос к адресу. Успех: код 200."""
    import httpx

    try:
        with httpx.Client(timeout=LAN_CHECK_TIMEOUT,
                          follow_redirects=True) as client:
            response = client.get(url)
    except Exception:  # noqa: BLE001 - сеть отдаёт любые ошибки
        return False, "нет ответа"
    if response.status_code != 200:
        return False, f"код {response.status_code}"
    return True, ""


def _probe_all(port: int, hosts: list[str]) -> list[tuple[str, bool, str]]:
    """Проверяет адреса сразу и в том же порядке: (адрес, отвечает, проблема).

    У машины бывает несколько сетей: Wi-Fi, Ethernet, VPN и виртуальные
    адаптера. Часть адресов не отвечает вовсе, и последовательные проверки
    по пять секунд каждая съедали минуту: экран QR выглядел зависшим, а
    телефон не дожидался кода. Проверка одного адреса длится не дольше
    LAN_CHECK_TIMEOUT, адреса опрашиваются параллельно.
    """
    if not hosts:
        return []
    found: dict[str, tuple[bool, str]] = {}

    def work(ip: str) -> None:
        found[ip] = _probe(f"http://{ip}:{port}/api/health")

    with ThreadPoolExecutor(max_workers=min(len(hosts), LAN_PROBE_WORKERS)) as pool:
        for future in [pool.submit(work, ip) for ip in hosts]:
            try:
                future.result(timeout=LAN_CHECK_TIMEOUT * 2)
            except Exception:  # noqa: BLE001 - проверка адреса не-critical
                pass
    return [(ip, *found.get(ip, (False, "нет ответа"))) for ip in hosts]


def _lan_checks(port: int) -> list[dict[str, Any]]:
    """Проверяет каждый адрес этого компьютера, куда можно прийти по Wi-Fi.

    Адрес 127.0.0.1 здесь не проверяется: он отвечает всегда, но телефон
    через него не подключится. Для телефона считаются только адреса сети.
    """
    hosts = connect.qr_hosts()
    if not hosts:
        return [{
            "url": f"http://{config.WINDOW_HOST}:{port}/",
            "ok": False,
            "message": ("Адрес для телефона не найден. Подключите компьютер "
                        "к Wi-Fi сети и нажмите «Проверить связь» снова."),
        }]
    rows: list[dict[str, Any]] = []
    for host, ok, problem in _probe_all(port, hosts):
        rows.append({
            "url": f"http://{host}:{port}/api/health",
            "ok": ok,
            "message": ("Адрес отвечает, телефон подключится."
                        if ok else
                        f"Адрес не отвечает ({problem}). Проверьте Wi-Fi."),
        })
    return rows


def _tailscale_check(port: int) -> dict[str, Any]:
    """Состояние Tailscale: установлен, запущен, адрес отвечает."""
    state = tailscale.status(force=True)
    url = tailscale.url(port)
    if not state.get("installed"):
        return {
            "ok": False,
            "url": "",
            "message": ("Tailscale не установлен на этом компьютере. "
                        "Поставьте его по инструкции выше."),
        }
    if not state.get("running") or not url:
        return {
            "ok": False,
            "url": url,
            "message": ("Tailscale выключен. Запустите его на этом "
                        "компьютере и войдите в свой аккаунт."),
        }
    ok, problem = _probe(url)
    if ok:
        return {
            "ok": True,
            "url": url,
            "message": "Tailscale работает, телефон подключится из любой сети.",
        }
    return {
        "ok": False,
        "url": url,
        "message": f"Адрес Tailscale не отвечает ({problem}). Проверьте Tailscale.",
    }


def _check_summary(lan_ok: bool, tailscale_ok: bool, checked_tailscale: bool) -> str:
    if lan_ok and tailscale_ok:
        return "Телефон подключится и по Wi-Fi, и через Tailscale из любой сети."
    if lan_ok and checked_tailscale:
        return "Телефон подключится по Wi-Fi. Через Tailscale связь не работает."
    if lan_ok:
        return "Телефон подключится по Wi-Fi."
    if tailscale_ok:
        return ("Телефон подключится через Tailscale из любой сети. "
                "По Wi-Fi связь не проверена.")
    if checked_tailscale:
        return ("Телефон не подключится ни по Wi-Fi, ни через Tailscale. "
                "Проверьте сеть.")
    return "Телефон не подключится по Wi-Fi. Проверьте сеть."


@router.get("/connect/tailscale")
def tailscale_state() -> dict[str, Any]:
    """Статус Tailscale для экрана подключения телефона."""
    return {"ok": True, "tailscale": tailscale.status()}


@router.get("/connect/qr")
def connect_qr(request: Request) -> dict[str, Any]:
    """Один основной QR: адрес Tailscale, иначе адрес по Wi-Fi.

    Телефон сканирует один код и работает и дома, и вне дома. Под QR
    остаётся список адресов текстом — на случай, если камера не сработает.
    """
    port = _port(request)
    codes = _codes(port)
    ts_code = _tailscale_code(port)
    state = tailscale.status()
    primary = _primary(port)
    ts_block: dict[str, Any] = {
        "available": bool(ts_code),
        "running": bool(state.get("running")),
        "installed": bool(state.get("installed")),
        "url": tailscale.url(port),
        "message": str(state.get("message") or ""),
        "code": ts_code,
        "note": TAILSCALE_HINT,
    }
    return {
        "ok": True,
        "port": port,
        "window_url": connect.window_url(port),
        "codes": codes,
        "primary": primary,
        "tailscale": ts_block,
        "pin_mask": connect.pin_mask(),
        "message": PRIMARY_OK if primary else NO_ADDRESS_MESSAGE,
    }


@router.post("/connect/check")
def connect_check(payload: dict[str, Any] = Body(default={}),
                  request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
    """Проверяет оба пути к телефону: QR по Wi-Fi и адрес Tailscale.

    Tailscale считается работающим, только если адрес реально отвечает.
    """
    asked = (payload or {}).get("paths") or ["lan", "tailscale"]
    if isinstance(asked, str):
        asked = [asked]
    wanted = {str(item).strip().lower() for item in asked if str(item).strip()}
    wanted |= {"lan", "tailscale"} if not wanted else set()
    port = _port(request)
    result: dict[str, Any] = {"ok": False, "port": port, "paths": sorted(wanted)}
    lan_rows: list[dict[str, Any]] = []
    ts_row: dict[str, Any] = {"ok": False, "message": "Путь не проверен."}
    if "lan" in wanted:
        lan_rows = _lan_checks(port)
        result["lan"] = lan_rows
    if "tailscale" in wanted:
        ts_row = _tailscale_check(port)
        result["tailscale"] = ts_row
    lan_ok = any(row["ok"] for row in lan_rows) if lan_rows else False
    ts_ok = bool(ts_row.get("ok")) if "tailscale" in wanted else False
    result["ok"] = bool(lan_ok or ts_ok)
    result["message"] = _check_summary(lan_ok, ts_ok, "tailscale" in wanted)
    return result


@router.get("/connect/pin")
def pin_state(request: Request) -> dict[str, Any]:
    """Маска PIN. Сам код виден только с этого компьютера."""
    client = request.client.host if request.client else ""
    local = connect.is_local_host(client)
    return {
        "ok": True,
        "mask": connect.pin_mask(),
        "pin": connect.ensure_pin() if local else "",
        "local": local,
        "sessions": connect.token_count(),
        "message": ("PIN задан. Введите его на телефоне."
                    if local else "Введите PIN с компьютера."),
    }


@router.post("/connect/pin")
def pin_change(payload: dict[str, Any] = Body(...),
               request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
    """Смена PIN. После смены все телефоны входят заново."""
    _require_owner(request)
    code = str((payload or {}).get("code") or "").strip()
    connect.set_pin(code)
    return {"ok": True, "mask": connect.pin_mask(),
            "message": "PIN изменён. Телефоны нужно подключить заново."}


@router.post("/connect/pin/login")
def pin_login(payload: dict[str, Any] = Body(...)) -> JSONResponse:
    """Проверка PIN с телефона. Верный код даёт токен сессии."""
    code = str((payload or {}).get("code") or "").strip()
    if not connect.check_pin(code):
        return JSONResponse(
            status_code=403,
            content={"ok": False, "message": "PIN не подошёл. "
                                            "Проверьте четыре цифры."},
        )
    token = connect.issue_token()
    return JSONResponse(
        content={"ok": True, "token": token,
                 "message": "Телефон подключён. PIN больше не спрашивается."},
        headers={"Set-Cookie": connect.cookie_header(token)},
    )


def _token_from_scope(scope: dict) -> str:
    for name, value in scope.get("headers") or []:
        if name == b"x-tars-token":
            return value.decode("latin-1")
    for name, value in scope.get("headers") or []:
        if name == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, item = part.strip().partition("=")
                if key == connect.TOKEN_COOKIE:
                    return item
    return ""


class PinGuard:
    """Пропускает запросы без PIN только с этого компьютера."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        if not path.startswith("/api") or path in OPEN_PATHS:
            await self.app(scope, receive, send)
            return
        client = (scope.get("client") or ("", 0))[0]
        if connect.is_local_host(client):
            await self.app(scope, receive, send)
            return
        if connect.verify_token(_token_from_scope(scope)):
            await self.app(scope, receive, send)
            return
        await _deny(send)


async def _deny(send) -> None:
    body = json.dumps(
        {"ok": False, "need_pin": True,
         "message": "Нужен PIN-код. Введите четыре цифры с экрана компьютера."},
        ensure_ascii=False,
    ).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 401,
        "headers": [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
    })
    await send({"type": "http.response.body", "body": body})
```

## File: tars/server/routes_custom_tools.py
```python
"""Маршруты своих инструментов: список, сохранение, удаление."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import custom_tools, errors, tools

router = APIRouter(tags=["custom_tools"])


@router.get("/custom_tools")
def list_custom_tools() -> dict[str, Any]:
    return {"ok": True, "tools": custom_tools.list_tools()}


@router.post("/custom_tools")
def create_custom_tool(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    tool_id = custom_tools.save_tool(
        payload.get("name") or "",
        payload.get("description") or "",
        payload.get("prompt") or "",
        read_only=bool(payload.get("read_only")),
    )
    row = custom_tools.get_tool_by_id(tool_id)
    if row is None:
        raise errors.TarsError("Инструмент не сохранился.", step="инструменты")
    custom_tools.load_into(tools.REGISTRY)
    return {"ok": True, "tool": row}


@router.delete("/custom_tools/{tool_id}")
def delete_custom_tool(tool_id: int) -> dict[str, Any]:
    row = custom_tools.get_tool_by_id(tool_id)
    if row is None:
        raise errors.TarsError("Инструмент не найден.", step="инструменты")
    custom_tools.delete_tool(tool_id)
    tools.REGISTRY.unregister(row["name"])
    return {"ok": True}
```

## File: tars/server/routes_diag.py
```python
"""Маршруты диагностики: интернет, порт, база, ключи, Tailscale."""

from __future__ import annotations

import socket
from typing import Any

from fastapi import APIRouter, Request

from .. import config, connect, db, errors, key_watch, secrets, tailscale

router = APIRouter(tags=["diagnostics"])

NEEDED_KEYS = ("ROUTERAI_API_KEY", "ROSTENDER_API_KEY",
               "YANDEX_EMAIL", "YANDEX_APP_PASSWORD")


def _port(request: Request) -> int:
    return int(getattr(config, "ACTIVE_PORT", 0) or 0) or int(
        request.url.port or 8000
    )


def _check_internet() -> dict[str, Any]:
    online = config.online()
    return {
        "id": "internet",
        "title": "Интернет",
        "ok": online,
        "level": "ok" if online else "error",
        "message": ("Связь с интернетом есть."
                    if online else "Интернета нет."),
        "hint": ("" if online else
                 "Проверьте кабель или Wi-Fi и нажмите «Проверить снова». "
                 "Без интернета модели и РосТендер не работают."),
    }


def _check_port(port: int) -> dict[str, Any]:
    busy = []
    total = 0
    for item in config.PORT_RANGE:
        total += 1
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            # Та же проверка, что в config.find_free_port: без
            # SO_REUSEADDR и по wildcard-адресу, иначе занятый порт
            # выглядит свободным.
            try:
                sock.bind(("0.0.0.0", item))
            except OSError:
                busy.append(item)
    free = total - len(busy)
    ok = free > 0
    return {
        "id": "port",
        "title": "Порт",
        "ok": ok,
        "level": "ok" if ok else "error",
        "message": (f"Программа работает на порту {port}. "
                    f"Свободных портов в диапазоне 8000-8050: {free}."),
        "hint": ("" if ok else
                 "Все порты 8000-8050 заняты. Закройте другую копию программы "
                 "и нажмите «Повторить»."),
    }


def _check_db() -> dict[str, Any]:
    exists = config.DB_PATH.exists()
    tables = len(db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table'"))
    size = db.db_size_bytes()
    return {
        "id": "db",
        "title": "База данных",
        "ok": exists and tables > 0,
        "level": "ok" if exists and tables > 0 else "error",
        "message": (f"База на месте: {tables} таблиц, {size // 1024} КБ."
                    if exists else "База данных не найдена."),
        "hint": ("" if exists else
                 "Не удаляйте папку Data. В ней база, печать, файлы и ключи. "
                 "Если база потерялась, программа создаст её заново при запуске."),
    }


def _check_keys() -> dict[str, Any]:
    status = {item["name"]: item for item in secrets.secret_names_status()}
    missing = [name for name in NEEDED_KEYS if not status.get(name, {}).get("filled")]
    rows = db.fetch_all("SELECT id, name, is_active FROM providers ORDER BY id")
    active = next((row for row in rows if row["is_active"]), None)
    ok = not missing and active is not None
    parts = [f"{name}: {'задан' if status.get(name, {}).get('filled') else 'нет'}"
             for name in NEEDED_KEYS]
    return {
        "id": "keys",
        "title": "Ключи и провайдеры",
        "ok": ok,
        "level": "ok" if ok else "warn",
        "message": "; ".join(parts) + (
            f". Активный провайдер: {active['name']}." if active
            else ". Активный провайдер не выбран."),
        "hint": ("" if ok else
                 "Откройте «Настройки → Ключи», добавьте ключ и нажмите "
                 "«Сохранить ключ». Затем выберите провайдера в разделе "
                 "«Провайдеры и модели»."),
    }


def _check_tailscale() -> dict[str, Any]:
    """Tailscale: установлен, запущен и адрес машины известен."""
    state = tailscale.status()
    if state.get("running"):
        ok = True
        level = "ok"
        message = f"Tailscale работает: {state.get('dns') or state.get('ips', [''])[0]}. " \
            "Телефон подключится из любой сети."
        hint = ""
    elif state.get("installed"):
        ok = False
        level = "warn"
        message = "Tailscale установлен, но выключен. Запустите его и войдите в аккаунт."
        hint = ("Инструкция: раздел «Подключение телефона». "
                "Телефон подключается через Tailscale из любой сети.")
    else:
        ok = False
        level = "warn"
        message = "Tailscale не установлен на этом компьютере."
        hint = ("Поставьте Tailscale по инструкции в разделе "
                "«Подключение телефона». Без него телефон работает "
                "только в домашней Wi-Fi сети.")
    return {
        "id": "tailscale",
        "title": "Tailscale для телефона",
        "ok": ok,
        "level": level,
        "message": message,
        "hint": hint,
    }


def _check_window() -> dict[str, Any]:
    ips = connect.local_ips()
    return {
        "id": "lan",
        "title": "Адрес в локальной сети",
        "ok": bool(ips),
        "level": "ok" if ips else "warn",
        "message": ("Адреса: " + ", ".join(ips[:3]) if ips
                    else "Локальный адрес не определён."),
        "hint": "" if ips else (
            "Проверьте Wi-Fi на компьютере. Телефон должен быть "
            "в той же сети."),
    }


@router.get("/diagnostics")
def diagnostics(request: Request) -> dict[str, Any]:
    """Проверяет интернет, порт, базу, ключи, Tailscale и адреса."""
    port = _port(request)
    checks = [
        _check_internet(),
        _check_port(port),
        _check_db(),
        _check_keys(),
        _check_tailscale(),
        _check_window(),
    ]
    bad = [item for item in checks if item["level"] == "error"]
    warn = [item for item in checks if item["level"] == "warn"]
    # Состояние API-ключа лежит отдельной строкой, а не в списке проверок:
    # цифры берутся из последней проверки программы, сеть экран не трогает.
    watch = key_watch.public_state()
    return {
        "ok": not bad,
        "checks": checks,
        "errors": len(bad),
        "warnings": len(warn),
        "version": config.APP_VERSION,
        "stage": config.APP_STAGE,
        "port": port,
        "data_dir": str(config.DATA_DIR),
        "key_watch": watch,
        "message": ("Все проверки пройдены." if not bad and not warn else
                    ("Есть проблемы: " + ", ".join(item["title"] for item in bad)
                     if bad else
                     "Есть предупреждения: " + ", ".join(item["title"] for item in warn))),
    }


@router.post("/diagnostics/port")
def retry_port() -> dict[str, Any]:
    """Ищет свободный порт и подсказку, если диапазон занят."""
    try:
        port = config.find_free_port()
    except RuntimeError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "port": port,
            "message": f"Свободный порт: {port}. Перезапустите программу."}
```

## File: tars/server/routes_docs.py
```python
"""Маршруты документов: сборка по схеме, сборка по просьбе, скачивание, превью."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response

from .. import artifacts, db, errors
from ..builders import docgen, schema

router = APIRouter(tags=["docs"])


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.post("/docs")
def create_doc(payload: dict[str, Any]) -> dict[str, Any]:
    """Собирает документ по описанию (схеме) и возвращает карточку файла."""
    body = payload or {}
    chat_id = _chat_id(body.get("chat_id"))
    description = body.get("schema") or body.get("document") or body
    item = docgen.build(description, chat_id=chat_id, source="schema")
    return {"ok": True, "item": item, "artifacts": [item], "message": item["message"]}


@router.post("/docs/build")
def build_doc(payload: dict[str, Any]) -> dict[str, Any]:
    """Собирает документ по просьбе словами: структуру выбирает модель."""
    from .. import models_catalog, providers

    body = payload or {}
    ask = str(body.get("query") or body.get("text") or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, какой документ нужен, например «договор на поставку кабеля».",
            step="документ",
        )
    chat_id = _chat_id(body.get("chat_id"))
    description = docgen.schema_from_text(ask, chat_id)
    item = docgen.build(description, chat_id=chat_id, source="text", ask=ask)
    return {"ok": True, "item": item, "artifacts": [item], "message": item["message"]}


@router.get("/artifacts")
def list_artifacts(chat_id: int | None = None, kind: str = "",
                   limit: int = 50) -> dict[str, Any]:
    items = artifacts.list_items(chat_id=_chat_id(chat_id), kind=kind, limit=limit)
    return {"ok": True, "count": len(items), "artifacts": items, "items": items}


@router.get("/artifacts/{item_id}")
def get_artifact(item_id: int) -> dict[str, Any]:
    return {"ok": True, "item": artifacts.get(item_id)}


@router.get("/artifacts/{item_id}/download")
def download_artifact(item_id: int) -> Response:
    """Отдаёт файл на скачивание: и в телефоне, и в окне программы."""
    data, name, mime = artifacts.read(item_id)
    from urllib.parse import quote

    header = f"attachment; filename*=UTF-8''{quote(name)}"
    return Response(
        content=data,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": header},
    )


@router.get("/artifacts/{item_id}/preview")
def preview_artifact(item_id: int) -> Response:
    """Отдаёт картинку первой страницы для превью."""
    data, mime = artifacts.preview(item_id)
    return Response(content=data, media_type=mime)


@router.delete("/artifacts/{item_id}")
def delete_artifact(item_id: int) -> dict[str, Any]:
    artifacts.get(item_id)
    artifacts.delete(item_id)
    return {"ok": True, "message": "Файл убран из списка."}


@router.get("/docs/formats")
def doc_formats() -> dict[str, Any]:
    """Список форматов и элементов схемы: для проверки и отладки."""
    return {
        "ok": True,
        "formats": schema.FORMATS,
        "elements": schema.ELEMENTS,
        "fonts": fonts_state(),
    }


def fonts_state() -> Any:
    from .. import fonts

    return fonts.state()
```

## File: tars/server/routes_export.py
```python
"""Маршруты экспорта: переписка чата или всех чатов файлом Markdown."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .. import connect, db, errors, export

router = APIRouter(tags=["export"])

MARKDOWN_TYPE = "text/markdown; charset=utf-8"


def _markdown_response(text: str, name: str) -> Response:
    """Файл на скачивание: имя в кодировке UTF-8, кириллица не ломается."""
    header = f"attachment; filename*=UTF-8''{quote(name)}"
    return Response(
        content=text,
        media_type=MARKDOWN_TYPE,
        headers={"Content-Disposition": header},
    )


def _require_local(request: Any) -> None:
    """Запись на диске делает только хозяин: этот компьютер или сессия с токеном.

    Правило то же, что в routes_connect._require_owner, но отказ отдаём кодом
    403: сохранение файла по пути это доступ к диску компьютера.
    """
    if request is None:
        raise HTTPException(
            status_code=403,
            detail="Сохранение файла доступно с компьютера.",
        )
    client = request.client.host if request.client else ""
    if connect.is_local_host(client):
        return
    token = request.headers.get(connect.TOKEN_HEADER) or ""
    if not token:
        token = str(request.cookies.get(connect.TOKEN_COOKIE) or "")
    if not connect.verify_token(token):
        raise HTTPException(
            status_code=403,
            detail="Сохранение файла доступно только с компьютера.",
        )


def _target_path(payload: dict[str, Any]) -> Path:
    """Путь из запроса: проверяем папку и добавляем расширение .md."""
    raw = str((payload or {}).get("path") or "").strip().strip('"')
    if not raw:
        raise HTTPException(status_code=400, detail="Укажите путь для сохранения.")
    path = Path(raw).expanduser()
    if path.is_dir():
        raise HTTPException(
            status_code=400, detail="Это папка. Укажите имя файла."
        )
    if not path.name.lower().endswith(".md"):
        path = path.with_name(path.name + ".md")
    if not path.parent.is_dir():
        raise HTTPException(
            status_code=400, detail="Папки нет. Создайте её и повторите."
        )
    return path


@router.get("/chats/export.md")
def export_all_chats() -> Response:
    """Все чаты одним Markdown-файлом."""
    return _markdown_response(
        export.all_chats_markdown(), export.file_name(export.ALL_CHATS_TITLE)
    )


@router.get("/chats/{chat_id}/export.md")
def export_chat(chat_id: int) -> Response:
    """Один чат Markdown-файлом."""
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="экспорт")
    return _markdown_response(
        export.chat_markdown(row), export.file_name(row.get("title"))
    )


@router.post("/chats/{chat_id}/export/save")
def save_chat_export(
    chat_id: int,
    payload: dict[str, Any] = Body(default={}),
    request: Request = None,  # type: ignore[assignment]
) -> JSONResponse:
    """Сохраняет Markdown чата по пути с компьютера. Чужим адресам отказано."""
    _require_local(request)
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="экспорт")
    target = _target_path(payload)
    target.write_text(export.chat_markdown(row), encoding="utf-8")
    return JSONResponse({"ok": True, "path": str(target)})
```

## File: tars/server/routes_guide.py
```python
"""Маршруты гайдлайна «Справка / Как пользоваться»."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from .. import guide

router = APIRouter(tags=["guide"])


@router.get("/guide")
def get_guide() -> dict[str, Any]:
    """Весь гайдлайн: разделы, тексты и примеры запросов."""
    return guide.payload()


@router.get("/guide/{section_id}")
def get_section(section_id: str) -> dict[str, Any]:
    section = guide.section_by_id(section_id)
    if section is None:
        from .. import errors

        raise errors.TarsError(
            "Такого раздела справки нет. Откройте «Справка» и выберите раздел.",
            step="справка",
        )
    return {"ok": True, "section": section}
```

## File: tars/server/routes_images.py
```python
"""Маршруты картинок: генерация по описанию и список моделей."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter

from .. import db, errors, imagegen

router = APIRouter(tags=["images"])


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.post("/images")
def create_image(payload: dict[str, Any]) -> dict[str, Any]:
    """Рисует картинку по описанию и возвращает файл со ссылкой."""
    body = payload or {}
    prompt = str(body.get("prompt") or body.get("query") or body.get("text") or "")
    item = imagegen.generate(
        prompt, model=str(body.get("model") or ""), chat_id=_chat_id(body.get("chat_id"))
    )
    return {"ok": True, "item": item, "message": item["message"]}


@router.get("/images/models")
def image_model_list() -> dict[str, Any]:
    models = imagegen.image_models()
    return {"ok": True, "models": models, "count": len(models)}


@router.get("/images/inline/{item_id}")
def image_inline(item_id: int) -> dict[str, Any]:
    """Картинка в ответе для показа в чате, если файл невелик."""
    from pathlib import Path

    from .. import artifacts

    data, name, _ = artifacts.read(item_id)
    if len(data) > 900 * 1024:
        return {"ok": True, "image": "", "message": f"Картинка «{name}» большая."}
    encoded = base64.b64encode(data).decode("ascii")
    return {"ok": True, "image": f"data:image/png;base64,{encoded}", "message": ""}
```

## File: tars/server/routes_kb.py
```python
"""Маршруты базы знаний: поиск по коротким словам и загрузка документов."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, UploadFile

from .. import documents, errors, knowledge

router = APIRouter(tags=["kb"])


@router.get("/kb")
def search_kb(q: str = "", limit: int = 10) -> dict[str, Any]:
    query = (q or "").strip()
    if not query:
        raise errors.TarsError("Напишите, что искать в базе знаний.", step="база знаний")
    items = knowledge.search(query, limit)
    return {"ok": True, "query": query, "count": len(items), "items": items}


@router.post("/kb/docs")
async def upload_doc(
    file: UploadFile = File(...),
    title: str = Form(""),
    entity_type: str = Form(""),
    entity_id: int | None = Form(None),
) -> dict[str, Any]:
    data = await file.read()
    documents.check_upload(data, file.filename or "документ")
    item = knowledge.add_file(
        file.filename or "документ",
        data,
        entity_type=entity_type,
        entity_id=entity_id,
        title=title,
    )
    return {
        "ok": True,
        "message": (
            f"Документ «{item['title']}» добавлен в базу знаний "
            f"({item['chars']} знаков)."
        ),
        "item": item,
    }
```

## File: tars/server/routes_keys.py
```python
"""Маршруты ключей: сохранение секретов из интерфейса. Значения не отдаются."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, secrets

router = APIRouter(tags=["keys"])


@router.post("/secrets")
def save_secret(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    value = str(payload.get("value") or "")
    if name not in secrets.KEY_NAMES:
        raise errors.TarsError(
            "Неизвестное имя ключа. Программа сохраняет только ключи "
            "из раздела «Ключи».", step="ключи"
        )
    value = value.strip()
    if not value:
        raise errors.TarsError("Введите значение ключа.", step="ключи")
    secrets.set_value(name, value)
    return {"ok": True, "name": name}


@router.get("/keys/watch")
def key_watch(force: bool = False) -> dict[str, Any]:
    """Состояние API-ключа провайдера: цифры и предупреждение без значения ключа.

    Обычный вызов читает последнюю проверку программы: сеть здесь не
    трогается, поэтому экран «Ключи» открывается сразу. Параметр force=1
    опрашивает провайдера заново: им пользуются после сохранения нового
    ключа, когда прежние цифры уже не про этот ключ.
    """
    from .. import key_watch as watch

    state = watch.status(force=bool(force))
    return {"ok": True, "key_watch": watch.public_state(state)}
```

## File: tars/server/routes_mail.py
```python
"""Маршруты Яндекс.Почты и ежедневной подборки: проверка, письма, расписание."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, mail, scheduler

router = APIRouter(tags=["mail"])


@router.post("/mail/check")
def mail_check(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Проверяет почту: вход, список писем или одно письмо с вложениями."""
    body = payload or {}
    mode = str(body.get("mode") or "inbox")
    if mode == "connection":
        return {"ok": True, "text": mail.check_connection()}
    if mode == "letter":
        uid = str(body.get("uid") or "").strip()
        if not uid:
            raise errors.TarsError("Укажите номер письма.", step="почта")
        letter = mail.open_letter(uid)
        saved = mail.save_attachments(letter)
        text = (f"Письмо «{letter['subject']}»\nот: {letter['from']}\n"
                f"дата: {letter['date']}\n\n{letter['body'][:4000]}")
        if saved:
            text += f"\n\nВложения добавлены в базу знаний: {', '.join(saved)}."
        return {"ok": True, "letter": {"from": letter["from"],
                                       "subject": letter["subject"],
                                       "body": letter["body"][:4000]},
                "attachments": [item["filename"]
                                for item in letter["attachments"]],
                "text": text}
    letters = mail.list_inbox(limit=int(body.get("limit") or 10),
                              unseen_only=bool(body.get("unseen_only", True)))
    return {"ok": True, "letters": letters, "text": mail.inbox_text(letters)}


@router.post("/mail/preview")
def mail_preview(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Показывает письмо до отправки: без реальной отправки."""
    body = payload or {}
    to = str(body.get("to") or "").strip()
    subject = str(body.get("subject") or "").strip()
    text = str(body.get("body") or "").strip()
    if not to:
        raise errors.TarsError("Укажите адрес получателя.", step="почта")
    if not text:
        raise errors.TarsError("Текст письма пустой.", step="почта")
    preview = mail.preview_message(to, subject, text, body.get("attachments"))
    reply = (f"Письмо для {preview['to']}\n"
             f"Тема: {preview['subject']}\n\n{preview['body']}\n")
    if preview["attachments"]:
        reply += f"\nВложения: {', '.join(preview['attachments'])}"
    if not preview["ready"]:
        reply += "\n\nПисьмо не дописано. Заполните адрес и текст."
    return {"ok": True, "preview": preview, "text": reply}


@router.post("/mail/send")
def mail_send(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Отправляет письмо. Кнопку нажимает пользователь, это и есть подтверждение."""
    body = payload or {}
    result = mail.tool_mail_send(body)
    return {"ok": True, "text": result}


@router.get("/schedule")
def schedule_get() -> dict[str, Any]:
    schedule = scheduler.get_schedule()
    return {"ok": True, "schedule": schedule,
            "digest": scheduler.last_digest(),
            "actions": scheduler.list_actions()}


@router.post("/schedule")
def schedule_set(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    schedule = scheduler.set_schedule(
        send_time=str(body.get("send_time") or ""),
        days=str(body.get("days") or ""),
        enabled=body.get("enabled"),
    )
    return {"ok": True, "schedule": schedule,
            "text": scheduler.schedule_text(schedule)}


@router.delete("/schedule")
def schedule_delete() -> dict[str, Any]:
    schedule = scheduler.disable_schedule()
    return {"ok": True, "schedule": schedule,
            "text": "Ежедневная подборка выключена."}


@router.post("/schedule/action")
def schedule_action(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    number = str(body.get("tender_number") or "").strip()
    action = str(body.get("action") or "").strip()
    return {"ok": True,
            "text": scheduler.record_action(number, action,
                                            str(body.get("title") or ""))}
```

## File: tars/server/routes_memory.py
```python
"""Маршруты памяти: правила и навыки, обучение по фразе, предпросмотр промпта."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors, memory

router = APIRouter(tags=["memory"])


@router.get("/memory/rules")
def rules(enabled_only: bool = True) -> dict[str, Any]:
    return {"ok": True, "rules": memory.list_rules(enabled_only)}


@router.post("/memory/rules")
def create_rule(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise errors.TarsError("Текст правила пустой.", step="память")
    return {"ok": True, "rule": memory.learn_rule(text, source="settings")}


@router.put("/memory/rules/{rule_id}")
def update_rule(rule_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    memory.update_rule(
        rule_id,
        text=payload.get("text"),
        enabled=payload.get("enabled"),
    )
    return {"ok": True}


@router.delete("/memory/rules/{rule_id}")
def delete_rule(rule_id: int) -> dict[str, Any]:
    memory.delete_rule(rule_id)
    return {"ok": True}


@router.post("/memory/learn")
def learn(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Разбирает фразу «Запомни правило: ...» и сохраняет правило."""
    text = str(payload.get("text") or "").strip()
    if not text:
        raise errors.TarsError("Фраза пустая.", step="память")
    parsed = memory.parse_learn(text)
    if parsed is None:
        return {
            "ok": False,
            "message": "Не нашел фразу «Запомни правило: ...». Скажите, например: "
            "«Запомни правило: шрифт Times New Roman 14».",
        }
    rule = memory.learn_rule(parsed, source="chat")
    return {"ok": True, "rule": rule}


@router.get("/memory/skills")
def skills() -> dict[str, Any]:
    return {"ok": True, "skills": memory.list_skills(enabled_only=False)}


@router.post("/memory/skills")
def create_skill(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    content = str(payload.get("content") or "").strip()
    if not name or not content:
        raise errors.TarsError("Укажите название и текст навыка.", step="навыки")
    skill_id = memory.save_skill(name, content)
    return {"ok": True, "id": skill_id}


@router.put("/memory/skills/{skill_id}")
def update_skill(skill_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM skills WHERE id = ?", (skill_id,))
    if row is None:
        raise errors.TarsError("Навык не найден.", step="навыки")
    name = str(payload.get("name") or row["name"]).strip()
    content = str(payload.get("content") or row["content"])
    enabled = payload.get("enabled")
    memory.save_skill(name, content, skill_id)
    if enabled is not None:
        db.execute(
            "UPDATE skills SET enabled = ?, updated_at = datetime('now') WHERE id = ?",
            (1 if enabled else 0, skill_id),
        )
    return {"ok": True}


@router.delete("/memory/skills/{skill_id}")
def delete_skill(skill_id: int) -> dict[str, Any]:
    memory.delete_skill(skill_id)
    return {"ok": True}


@router.get("/memory/prompt")
def prompt_preview() -> dict[str, Any]:
    prompt = memory.build_system_prompt(None)
    return {
        "ok": True,
        "prompt": prompt,
        "tokens": memory.estimate_tokens(prompt),
        "budget": config.MEMORY_TOKEN_BUDGET,
    }


@router.get("/memory/stats")
def stats() -> dict[str, Any]:
    data = memory.stats()
    data["db_bytes"] = db.db_size_bytes()
    return {"ok": True, "stats": data}
```

## File: tars/server/routes_models.py
```python
"""Маршруты провайдеров и моделей: профили, проверка, кэш, выбор модели."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import db, errors, providers, secrets

router = APIRouter(tags=["models"])


def _public_provider(row: dict[str, Any]) -> dict[str, Any]:
    secret_name = row.get("api_key_secret")
    value = secrets.get_value(secret_name) if secret_name else None
    return {
        "id": row["id"],
        "name": row["name"],
        "base_url": row["base_url"],
        "api_key_secret": secret_name,
        "key_mask": secrets.mask(value),
        "key_filled": bool(value),
        "is_active": bool(row["is_active"]),
    }


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    rows = db.fetch_all("SELECT * FROM providers ORDER BY id")
    return {"ok": True, "providers": [_public_provider(row) for row in rows]}


@router.post("/providers")
def create_provider(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    if not name or not base_url:
        raise errors.TarsError("Укажите название и Base URL провайдера.", step="провайдер")
    secret_name = str(payload.get("api_key_secret") or f"PROVIDER_{name.upper()}_KEY")
    api_key = str(payload.get("api_key") or "")
    if api_key:
        secrets.set_value(secret_name, api_key)
    provider_id = db.execute(
        "INSERT INTO providers (name, base_url, api_key_secret, is_active) "
        "VALUES (?, ?, ?, ?)",
        (name, base_url, secret_name, 0),
    )
    return {"ok": True, "id": provider_id}


@router.put("/providers/{provider_id}")
def update_provider(provider_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
    if row is None:
        raise errors.TarsError("Провайдер не найден.", step="провайдер")
    name = str(payload.get("name") or row["name"]).strip()
    base_url = str(payload.get("base_url") or row["base_url"]).strip().rstrip("/")
    api_key = str(payload.get("api_key") or "")
    db.execute(
        "UPDATE providers SET name = ?, base_url = ? WHERE id = ?",
        (name, base_url, provider_id),
    )
    if api_key and row.get("api_key_secret"):
        secrets.set_value(row["api_key_secret"], api_key)
    if payload.get("api_key_secret"):
        db.execute(
            "UPDATE providers SET api_key_secret = ? WHERE id = ?",
            (payload["api_key_secret"], provider_id),
        )
    return {"ok": True}


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int) -> dict[str, Any]:
    db.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
    db.execute("DELETE FROM models WHERE provider_id = ?", (provider_id,))
    return {"ok": True}


@router.post("/providers/{provider_id}/activate")
def activate_provider(provider_id: int) -> dict[str, Any]:
    db.execute("UPDATE providers SET is_active = 0", ())
    db.execute("UPDATE providers SET is_active = 1 WHERE id = ?", (provider_id,))
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('provider_id', ?)",
        (str(provider_id),),
    )
    return {"ok": True}


@router.post("/providers/{provider_id}/test")
def test_provider(provider_id: int) -> dict[str, Any]:
    """Проверяет подключение и загружает модели в кэш."""
    row = db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
    if row is None:
        raise errors.TarsError("Провайдер не найден.", step="провайдер")
    try:
        models = providers.list_models(row)
    except errors.TarsError as exc:
        message = errors.handle(exc, f"провайдер {row['name']}")
        return {"ok": False, "message": message, "count": 0}
    return {"ok": True, "count": len(models), "models": models[:200]}


@router.get("/models")
def list_models(q: str = "", provider_id: int | None = None) -> dict[str, Any]:
    if provider_id is not None:
        rows = db.fetch_all(
            "SELECT * FROM models WHERE provider_id = ? ORDER BY model_id",
            (provider_id,),
        )
    else:
        rows = db.fetch_all("SELECT * FROM models ORDER BY model_id")
    query = (q or "").strip().lower()
    if query:
        rows = [
            row
            for row in rows
            if query in (row["model_id"] or "").lower()
            or query in (row["name"] or "").lower()
        ]
    return {"ok": True, "count": len(rows), "models": rows[:500]}


@router.post("/models/select")
def select_model(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    model_id = str(payload.get("model_id") or "").strip()
    if not model_id:
        raise errors.TarsError("Укажите модель.", step="модель")
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
        (model_id,),
    )
    return {"ok": True, "model_id": model_id}


@router.get("/model/current")
def current_model() -> dict[str, Any]:
    model_id = providers.current_model_id()
    cached = db.fetch_one("SELECT * FROM models WHERE model_id = ?", (model_id,))
    return {"ok": True, "model_id": model_id, "cached": cached}
```

## File: tars/server/routes_ocr.py
```python
"""Маршрут распознавания: фото, скан или страница PDF отдаёт черновик полей."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import config, documents, vision

router = APIRouter(tags=["ocr"])

SAVE_MESSAGE = "Черновик готов. Проверьте поля и нажмите «Сохранить»."
ORG_MESSAGE = "Черновик реквизитов готов. Проверьте поля и нажмите «Сохранить»."
KINDS = ("passport", "org")


def _recognize_all(
    uploads: list[tuple[str, bytes, str]], kind: str
) -> list[dict[str, Any]]:
    """Синхронное распознавание: вызывающий код уводит его в поток."""
    drafts = []
    groups = vision.page_groups([name for name, _, _ in uploads])
    for group in groups:
        pages: list[dict[str, Any]] = []
        group_files: list[str] = []
        for name in group:
            for uploaded_name, data, saved in uploads:
                if uploaded_name == name:
                    pages.extend(vision.image_pages(uploaded_name, data))
                    group_files.append(saved)
                    break
        result = vision.recognize(pages, kind)
        result["files"] = group_files
        drafts.append(result)
    return drafts


@router.post("/ocr")
async def recognize_document(
    files: list[UploadFile] = File(...),
    kind: str = Form("passport"),
) -> dict[str, Any]:
    kind = kind if kind in KINDS else "passport"
    uploads: list[tuple[str, bytes, str]] = []
    for item in files:
        data = await item.read()
        documents.check_upload(data, item.filename or "страница.png")
        path = documents.save_upload(
            config.DATA_DIR / "ocr", item.filename or "страница.png", data
        )
        uploads.append((item.filename or path.name, data, str(path)))

    # Распознавание сети и CPU не держит цикл событий: другие запросы
    # (переключение экранов, статусы) отвечают, пока идёт OCR.
    drafts = await run_in_threadpool(_recognize_all, uploads, kind)

    message = ORG_MESSAGE if kind == "org" else SAVE_MESSAGE
    return {
        "ok": True,
        "count": len(drafts),
        "drafts": drafts,
        "draft": drafts[0] if drafts else None,
        "message": message,
    }
```

## File: tars/server/routes_org.py
```python
"""Маршруты карточки организации: реквизиты ИП и выписка ЕГРИП."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, UploadFile

from .. import config, documents, errors, knowledge, orgcard

router = APIRouter(tags=["org"])


@router.get("/org")
def get_org() -> dict[str, Any]:
    return {"ok": True, "org": orgcard.get(), "labels": orgcard.LABELS}


@router.post("/org")
def save_org(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    if not payload:
        raise errors.TarsError("Заполните хотя бы одно поле реквизитов.", step="реквизиты")
    return {"ok": True, "org": orgcard.update(payload), "labels": orgcard.LABELS}


@router.get("/org/files")
def list_org_files() -> dict[str, Any]:
    """Файлы организации на диске: выписка и прочие документы одним списком."""
    folder = config.DATA_DIR / "org"
    items = []
    if folder.exists():
        for path in sorted(folder.iterdir()):
            if path.is_file():
                items.append({
                    "name": path.name,
                    "path": str(path),
                    "size": path.stat().st_size,
                })
    return {"ok": True, "files": items}


@router.post("/org/files")
def upload_org_file(file: UploadFile = File(...)) -> dict[str, Any]:
    """Любой документ организации файлом: сохранять, индексировать, отдавать список."""
    data = file.file.read()
    name = file.filename or "document.pdf"
    documents.check_upload(data, name)
    path = documents.unique_path(config.DATA_DIR / "org", name)
    path.write_bytes(data)
    try:
        knowledge.add_file(path.name, data)
    except Exception as exc:  # noqa: BLE001 - файл уже сохранён, текст доберётся позже
        errors.log_error(exc, f"документ организации {path.name}")
    return list_org_files()
```

## File: tars/server/routes_report.py
```python
"""Маршруты отчёта об ошибке: сохранение файла и письмо на Яндекс.Почту."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, report

router = APIRouter(tags=["report"])


@router.post("/report")
def send_report(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Сохраняет отчёт файлом или отправляет письмом после нажатия кнопки."""
    body = payload or {}
    step = str(body.get("step") or "")
    message = str(body.get("message") or "")
    details = str(body.get("details") or "")
    mode = str(body.get("mode") or "save").strip().lower()
    try:
        if mode == "mail":
            return report.send(step, message, details, str(body.get("to") or ""))
        return report.save(step, message, details)
    except errors.TarsError as exc:
        return {"ok": False, "message": errors.handle(exc, "отчёт")}
```

## File: tars/server/routes_rostender.py
```python
"""Маршруты РосТендера: лимиты, шаблоны, поиск, карточка, документы, разбор."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, rostender, rostender_tools, tenders
from ..tendercard import card_text, download_text, search_text

router = APIRouter(tags=["rostender"])


@router.get("/rostender/info")
def info() -> dict[str, Any]:
    limits = rostender.CLIENT.info()
    limits.setdefault("daily_limit", limits.get("limit"))
    return {"ok": True, "limits": limits,
            "text": rostender_tools.tool_info({})}


@router.get("/rostender/templates")
def templates() -> dict[str, Any]:
    items = rostender.CLIENT.templates()
    return {"ok": True, "templates": items,
            "text": rostender_tools.tool_templates({})}


@router.get("/rostender/search")
def search(template_id: int | None = None, query: str = "", region: str = "",
           okpd2: str = "", page: int = 1, sort: str = "") -> dict[str, Any]:
    cards = rostender.CLIENT.search(template_id=str(template_id or ""), query=query,
                                    region=region, okpd2=okpd2, page=page, sort=sort)
    return {"ok": True, "tenders": cards,
            "text": rostender_tools.search_note()
            + search_text(cards, page, rostender.CLIENT.daily_text())}


@router.get("/rostender/tender/{number}")
def tender_card(number: str) -> dict[str, Any]:
    card = rostender.CLIENT.tender(number)
    if not card.get("number") and not card.get("title"):
        raise errors.TarsError(f"Закупка №{number} не найдена.", step="РосТендер")
    return {"ok": True, "card": card,
            "text": card_text(card, rostender.CLIENT.daily_text())}


@router.post("/rostender/download")
def download(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    number = str(body.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="РосТендер")
    result = rostender.CLIENT.download_docs(number)
    return {"ok": True, "text": download_text(result),
            "result": {"number": result["number"], "count": result["count"],
                       "added": result["added"], "failed": result["failed"],
                       "skipped": result["skipped"]}}


@router.post("/tenders/analyze")
def analyze(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    number = str(body.get("number") or "").strip()
    documents = body.get("documents")
    if not number and not documents:
        raise errors.TarsError("Укажите номер закупки или документы.", step="разбор")
    docs = None
    if documents:
        docs = [{"title": str(item.get("title") or "документ"),
                 "text": str(item.get("text") or "")}
                for item in documents if isinstance(item, dict)]
    card = rostender.CLIENT.tender(number) if number and not docs else None
    report = tenders.analyze(number=number, documents=docs, card=card)
    return {"ok": True, "report": report, "text": tenders.report_text(report)}
```

## File: tars/server/routes_search.py
```python
"""Поиск по чатам: строки в сообщениях и в названиях чатов."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from .. import db

router = APIRouter(tags=["search"])

# Окружение найденной строки в снипете: по 60 символов с каждой стороны.
SNIPPET_MARGIN = 60
DEFAULT_LIMIT = 30
MAX_LIMIT = 100

MESSAGES_SQL = (
    "SELECT m.id AS message_id, m.chat_id, m.role, m.content, m.created_at, "
    "c.title AS chat_title "
    "FROM messages m JOIN chats c ON c.id = m.chat_id "
    "WHERE fold(m.content) LIKE fold(?) ESCAPE '\\' COLLATE NOCASE "
    "ORDER BY m.id DESC LIMIT ?"
)

CHATS_SQL = (
    "SELECT id, title, updated_at FROM chats "
    "WHERE fold(title) LIKE fold(?) ESCAPE '\\' COLLATE NOCASE "
    "ORDER BY updated_at DESC, id DESC"
)


def like_pattern(query: str) -> str:
    """Шаблон LIKE: % и _ из запроса ищутся буквально, а не как маски."""
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def snippet(content: Any, query: str) -> str:
    """Найденная строка с окружением: видно, в каком сообщении совпадение."""
    text = str(content or "")
    needle = str(query or "")
    at = text.casefold().find(needle.casefold())
    if at < 0:
        at = 0
    start = max(0, at - SNIPPET_MARGIN)
    end = min(len(text), at + len(needle) + SNIPPET_MARGIN)
    body = text[start:end].replace("\r", " ").replace("\n", " ").strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{body}{suffix}"


def _message_result(row: dict[str, Any], query: str) -> dict[str, Any]:
    return {
        "chat_id": row["chat_id"],
        "chat_title": row["chat_title"],
        "message_id": row["message_id"],
        "role": row["role"],
        "snippet": snippet(row["content"], query),
        "content": row["content"],
        "created_at": row["created_at"],
    }


def _chat_result(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "chat_id": row["id"],
        "chat_title": row["title"],
        "message_id": None,
        "role": "chat",
        "snippet": row["title"],
        "content": "",
        "created_at": row["updated_at"],
    }


@router.get("/search")
def search(
    q: str = Query(default=""), limit: int = Query(default=DEFAULT_LIMIT)
) -> dict[str, Any]:
    """Ищет строку в сообщениях и названиях чатов: свежие сверху."""
    query = str(q or "").strip()
    try:
        limit = int(limit or DEFAULT_LIMIT)
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    limit = max(1, min(limit, MAX_LIMIT))
    if not query:
        return {"ok": True, "query": "", "count": 0, "results": []}
    pattern = like_pattern(query)
    results = [
        _message_result(row, query)
        for row in db.fetch_all(MESSAGES_SQL, (pattern, limit))
    ]
    known = {item["chat_id"] for item in results}
    for row in db.fetch_all(CHATS_SQL, (pattern,)):
        if row["id"] in known:
            continue
        results.append(_chat_result(row))
    results.sort(
        key=lambda item: (item["created_at"] or "", item["message_id"] or 0),
        reverse=True,
    )
    results = results[:limit]
    return {
        "ok": True,
        "query": query,
        "count": len(results),
        "results": results,
    }
```

## File: tars/server/routes_setup.py
```python
"""Маршруты первого запуска: мастер настройки, его проверки и флаг."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors

router = APIRouter(tags=["setup"])

FLAG_KEY = "onboarding_done"

LINKS = {
    "keys": "#/settings/keys",
    "providers": "#/settings/providers",
    "org": "#/settings/org",
    "stamps": "#/settings/stamps",
    "mail": "#/settings/mail",
}
LINK_TITLES = {
    "keys": "Настройки → Ключи",
    "providers": "Настройки → Провайдеры и модели",
    "org": "Настройки → Организация",
    "stamps": "Настройки → Печать и подпись",
    "mail": "Настройки → Почта",
}


def _flag() -> bool:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (FLAG_KEY,))
    return str((row or {}).get("value") or "") == "1"


def _set_flag(value: bool) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        (FLAG_KEY, "1" if value else "0"),
    )


@router.get("/setup/onboarding")
def onboarding_state() -> dict[str, Any]:
    """Состояние онбординга: пройден ли и что уже заполнено."""
    from .. import orgcard, secrets

    org = orgcard.get()
    filled = [key for key, value in org.items() if str(value or "").strip()]
    return {
        "ok": True,
        "done": _flag(),
        "state": {
            "org_fields": len(filled),
            "keys": secrets.secret_names_status(),
            "model": db.fetch_one(
                "SELECT value FROM settings WHERE key = 'model_id'") or {},
        },
    }


@router.post("/setup/onboarding")
def onboarding_done(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Помечает онбординг пройденным. Повторно не показывается."""
    value = (payload or {}).get("done", True)
    _set_flag(bool(value))
    return {"ok": True, "done": _flag(), "version": config.APP_VERSION}


@router.get("/setup/checklist")
def checklist() -> dict[str, Any]:
    """Список того, что нужно заполнить перед работой."""
    from .. import orgcard, secrets, stamps

    org = orgcard.get()
    keys = {item["name"]: item["filled"] for item in secrets.secret_names_status()}
    stamp_state = stamps.state()
    return {
        "ok": True,
        "items": [
            {"id": "model", "title": "Модель выбрана", "done": True},
            {"id": "org", "title": "Реквизиты ИП заполнены",
             "done": bool([k for k, v in org.items() if str(v or "").strip()])},
            {"id": "stamp", "title": "Печать и подпись загружены",
             "done": all(stamp_state.get(kind) for kind in ("stamp", "signature"))},
            {"id": "keys", "title": "Ключи сохранены",
             "done": bool(keys.get("ROUTERAI_API_KEY"))},
            {"id": "phone", "title": "Телефон подключён", "done": False},
        ],
    }


CHECK_IDS = ("internet", "provider", "model", "rostender", "mail", "org", "stamps")


def _item(
    check_id: str,
    title: str,
    level: str,
    message: str,
    hint: str = "",
    fix: str = "",
    link: str = "",
    link_title: str = "",
    live: bool = False,
    required: bool = True,
) -> dict[str, Any]:
    """Одна проверка мастера: статус, объяснение и готовое решение."""
    return {
        "id": check_id,
        "title": title,
        "hint": hint,
        "level": level,
        "message": message,
        "fix": fix,
        "link": link,
        "link_title": link_title,
        # live проверка ходит в сеть по кнопке «Проверить лимит».
        "live": live,
        "required": required,
    }


def _check_internet() -> dict[str, Any]:
    """Связь с интернетом: готовая проверка из диагностики."""
    from .routes_diag import _check_internet as diag_internet

    base = diag_internet()
    return _item(
        "internet",
        "Интернет",
        base["level"],
        base["message"],
        hint="Без интернета программа не отвечает на вопросы и не ищет закупки.",
        fix=base.get("hint") or "",
        link=LINKS["keys"] if not base["ok"] else "",
        link_title=LINK_TITLES["keys"] if not base["ok"] else "",
    )


def _check_provider() -> dict[str, Any]:
    """Провайдер моделей: ключ на месте и список моделей отдаётся."""
    from .. import models_catalog, providers

    row = models_catalog.active_provider()
    if row is None:
        return _item(
            "provider",
            "Провайдер моделей",
            "error",
            "Провайдер не добавлен.",
            hint="Провайдер отдаёт список моделей и отвечает на вопросы.",
            fix="Откройте «Провайдеры и модели» и добавьте провайдера.",
            link=LINKS["providers"],
            link_title=LINK_TITLES["providers"],
        )
    title = f"Ключ провайдера {row['name']}"
    if not models_catalog.provider_key(row):
        return _item(
            "provider",
            title,
            "error",
            "Ключ провайдера не задан.",
            hint="Ключ провайдера лежит в «Настройки → Ключи». Само значение "
                 "программа не показывает, только маску.",
            fix="Ключа нет — вставьте ключ в «Настройки → Ключи» "
                "и нажмите «Сохранить ключ».",
            link=LINKS["keys"],
            link_title=LINK_TITLES["keys"],
        )
    cached = db.fetch_all(
        "SELECT model_id FROM models WHERE provider_id = ? LIMIT 1", (row["id"],)
    )
    if not cached:
        # Кэш пуст: один запрос списка моделей, как в проверке провайдера.
        try:
            models = providers.list_models(row)
        except Exception as exc:  # noqa: BLE001 - текст ошибки переводим в русский
            return _item(
                "provider",
                f"Провайдер {row['name']}",
                "error",
                errors.handle(exc, "модели"),
                hint="Ключ провайдера отклоняют или провайдер не отвечает.",
                fix="Проверьте интернет и ключ, затем нажмите «Проверить» ещё раз.",
                link=LINKS["providers"],
                link_title=LINK_TITLES["providers"],
            )
        return _item(
            "provider",
            f"Провайдер {row['name']}",
            "ok",
            f"Провайдер ответил списком моделей: {len(models)} моделей.",
            hint="Модели подтянулись от провайдера сами.",
        )
    count = int(db.fetch_one(
        "SELECT COUNT(*) AS n FROM models WHERE provider_id = ?", (row["id"],)
    )["n"])
    return _item(
        "provider",
        f"Провайдер {row['name']}",
        "ok",
        f"Ключ на месте, кэш списка моделей: {count} моделей.",
        hint="Список моделей уже загружен: сеть зря не тревожим.",
    )


def _check_model() -> dict[str, Any]:
    """Модель по умолчанию есть в кэше провайдера."""
    from .. import models_catalog

    model_id = models_catalog.current_model_id()
    cached = db.fetch_one(
        "SELECT model_id FROM models WHERE model_id = ?", (model_id,)
    )
    if cached:
        return _item(
            "model",
            "Модель по умолчанию",
            "ok",
            f"Модель {model_id} есть в списке провайдера.",
            hint="Этой моделью программа отвечает, пока вы не выберете другую.",
        )
    return _item(
        "model",
        "Модель по умолчанию",
        "warn",
        f"Модели {model_id} нет в списке провайдера.",
        hint="Список моделей загружается с первого шага.",
        fix="Нажмите «Проверить» на шаге 1, затем выберите модель из списка.",
        link=LINKS["providers"],
        link_title=LINK_TITLES["providers"],
    )


def _check_rostender() -> dict[str, Any]:
    """Ключ РосТендера: только наличие. Лимит тратится по кнопке."""
    from .. import rostender, secrets

    state = {item["name"]: item for item in secrets.secret_names_status()}
    item = state.get("ROSTENDER_API_KEY", {})
    if not item.get("filled"):
        return _item(
            "rostender",
            "Ключ РосТендера",
            "warn",
            "Ключ РосТендера не задан.",
            hint="Ключ нужен для поиска закупок и скачивания документов.",
            fix="Добавьте ключ РосТендера в «Настройки → Ключи».",
            link=LINKS["keys"],
            link_title=LINK_TITLES["keys"],
            required=False,
        )
    limits = rostender.CLIENT.daily or {}
    message = f"Ключ сохранён {item.get('mask') or '***'}."
    if limits.get("remaining") is not None:
        message += (f" Осталось запросов на сегодня: {limits['remaining']}. "
                    "Лимит обновится "
                    f"{limits.get('resets_at') or 'в 00:00 по московскому времени'}.")
    return _item(
        "rostender",
        "Ключ РосТендера",
        "ok",
        message,
        hint="Лимит проверяется по кнопке «Проверить лимит»: мастер не тратит "
             "запросы сам.",
        live=True,
        required=False,
    )


def _check_mail() -> dict[str, Any]:
    """Почта Яндекс: адрес и пароль приложения заданы."""
    from .. import secrets

    state = {item["name"]: item for item in secrets.secret_names_status()}
    missing = [name for name in ("YANDEX_EMAIL", "YANDEX_APP_PASSWORD")
               if not state.get(name, {}).get("filled")]
    if missing:
        names = {"YANDEX_EMAIL": "адрес Яндекс.Почты",
                 "YANDEX_APP_PASSWORD": "пароль приложения"}
        return _item(
            "mail",
            "Почта Яндекс",
            "warn",
            "Не заполнено: " + ", ".join(names[name] for name in missing) + ".",
            hint="Почта нужна, чтобы отправлять документы и отчёты.",
            fix="Заполните адрес и пароль приложения в «Настройки → Почта».",
            link=LINKS["mail"],
            link_title=LINK_TITLES["mail"],
            required=False,
        )
    return _item(
        "mail",
        "Почта Яндекс",
        "ok",
        "Адрес и пароль приложения сохранены.",
        hint="Документы и отчёты уходят письмом.",
        required=False,
    )


def _check_org() -> dict[str, Any]:
    """Реквизиты организации: ИНН и остальные поля."""
    from .. import orgcard

    filled = orgcard.filled()
    if not filled:
        return _item(
            "org",
            "Реквизиты организации",
            "warn",
            "Реквизиты не заполнены.",
            hint="Реквизиты ИП программа вставляет в документы сама.",
            fix="Заполните ИНН и реквизиты в «Настройки → Организация». "
                "Карточку можно заполнить из фото документа.",
            link=LINKS["org"],
            link_title=LINK_TITLES["org"],
            required=False,
        )
    if not filled.get("inn"):
        return _item(
            "org",
            "Реквизиты организации",
            "warn",
            "Заполнены не все реквизиты, ИНН не указан.",
            hint="Без ИНН документы не пройдут проверку.",
            fix="Допишите ИНН в «Настройки → Организация».",
            link=LINKS["org"],
            link_title=LINK_TITLES["org"],
            required=False,
        )
    return _item(
        "org",
        "Реквизиты организации",
        "ok",
        f"Реквизиты заполнены, полей: {len(filled)}.",
        hint="Документы собираются с этими реквизитами.",
        required=False,
    )


def _check_stamps() -> dict[str, Any]:
    """Печать и подпись загружены."""
    from .. import stamps

    state = stamps.state()
    stamp = state.get("stamp") or state.get("both")
    sign = state.get("signature") or state.get("both")
    if stamp and sign:
        return _item(
            "stamps",
            "Печать и подпись",
            "ok",
            "Печать и подпись загружены.",
            hint="Картинки вставляются в документы на место М.П. и подписи.",
            required=False,
        )
    missing = []
    if not stamp:
        missing.append("печать")
    if not sign:
        missing.append("подпись")
    return _item(
        "stamps",
        "Печать и подпись",
        "warn",
        "Не загружено: " + " и ".join(missing) + ".",
        hint="Подходит фото скана: белый фон бумаги программа убирает сама.",
        fix="Загрузите печать в «Настройки → Печать и подпись»: PNG, JPG, "
            "PDF или DOCX.",
        link=LINKS["stamps"],
        link_title=LINK_TITLES["stamps"],
        required=False,
    )


def _run_check(check_id: str) -> dict[str, Any]:
    """Выполняет одну проверку по имени."""
    builders = {
        "internet": _check_internet,
        "provider": _check_provider,
        "model": _check_model,
        "rostender": _check_rostender,
        "mail": _check_mail,
        "org": _check_org,
        "stamps": _check_stamps,
    }
    builder = builders.get(check_id)
    if builder is None:
        raise errors.TarsError(
            "Неизвестная проверка мастера настройки.", step="мастер настройки"
        )
    return builder()


def _summary(checks: list[dict[str, Any]]) -> dict[str, Any]:
    missing = [
        {"id": item["id"], "title": item["title"], "level": item["level"]}
        for item in checks
        if item["level"] != "ok"
    ]
    ready = all(
        item["level"] == "ok" for item in checks if item["required"]
    )
    return {"ready": ready, "missing": missing}


@router.get("/setup/checks")
def setup_checks(id: str = "") -> dict[str, Any]:
    """Проверки мастера настройки: связь, ключи, модель, реквизиты, печать."""
    wanted = (id or "").strip()
    if wanted:
        checks = [_run_check(wanted)]
    else:
        checks = [_run_check(name) for name in CHECK_IDS]
    result = {"ok": True, "done": _flag(), "version": config.APP_VERSION}
    result.update(_summary(checks))
    result["checks"] = checks
    return result


@router.post("/setup/wizard-done")
def wizard_done() -> dict[str, Any]:
    """Помечает мастер настройки пройденным и закрывает его."""
    _set_flag(True)
    return {"ok": True, "done": _flag(), "version": config.APP_VERSION}
```

## File: tars/server/routes_staff.py
```python
"""Маршруты сотрудников: карточки, вложения, даты допусков и их удаление."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, Form, UploadFile

from .. import config, documents, errors, staff

router = APIRouter(tags=["staff"])


@router.get("/employees")
def employees() -> dict[str, Any]:
    return {
        "ok": True,
        "employees": staff.list_employees(),
        "labels": staff.LABELS,
    }


@router.post("/employees")
def create_employee(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    data = staff.add_employee(payload)
    return {"ok": True, "employee": data["employee"], "labels": staff.LABELS}


@router.get("/employees/{employee_id}")
def employee_card(employee_id: int) -> dict[str, Any]:
    return {"ok": True, **staff.get_employee(employee_id)}


@router.patch("/employees/{employee_id}")
def edit_employee(employee_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    data = staff.update_employee(employee_id, payload)
    return {"ok": True, "employee": data["employee"], "labels": staff.LABELS}


@router.delete("/employees/{employee_id}")
def remove_employee(employee_id: int) -> dict[str, Any]:
    staff.delete_employee(employee_id)
    return {"ok": True}


@router.post("/employees/{employee_id}/docs")
async def attach_doc(
    employee_id: int,
    file: UploadFile = File(...),
    doc_type: str = Form(""),
    title: str = Form(""),
    issued_at: str = Form(""),
    expires_at: str = Form(""),
) -> dict[str, Any]:
    data = await file.read()
    documents.check_upload(data, file.filename or "документ")
    card = staff.attach_doc(
        employee_id,
        str(documents.save_upload(
            config.DATA_DIR / "staff_docs", file.filename or "документ", data
        )),
        doc_type=doc_type,
        title=title,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    return {"ok": True, "employee": card["employee"], "docs": card["docs"]}


@router.delete("/employees/{employee_id}/docs/{doc_id}")
def remove_doc(employee_id: int, doc_id: int) -> dict[str, Any]:
    row = staff.get_employee(employee_id)
    if not any(item["id"] == doc_id for item in row["docs"]):
        raise errors.TarsError("Вложение не найдено у этого сотрудника.", step="вложения")
    staff.delete_doc(doc_id)
    return {"ok": True}
```

## File: tars/server/routes_stamps.py
```python
"""Маршруты печати и подписи: загрузка файла и превью на светлом и тёмном фоне."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response

from .. import documents, stamps

router = APIRouter(tags=["stamps"])


@router.get("/stamps")
def get_stamps() -> dict[str, Any]:
    return {"ok": True, "stamps": stamps.state()}


@router.post("/stamps")
async def upload_stamp(
    kind: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    data = await file.read()
    documents.check_upload(data, file.filename or "файл.png")
    saved = stamps.save(kind, file.filename or "файл.png", data)
    return {
        "ok": True,
        "message": saved["message"],
        "stamps": stamps.state(),
    }


@router.get("/stamps/{kind}/preview/{theme}")
def stamp_preview(kind: str, theme: str) -> Response:
    return Response(content=stamps.preview_bytes(kind, theme), media_type="image/png")
```

## File: tars/server/routes_stream.py
```python
"""Маршруты живого диалога: SSE-поток, «Стоп», подтверждение опасного действия."""

from __future__ import annotations

import collections
import json
import queue
import threading
import time
from typing import Any

from fastapi import APIRouter, Body, File, UploadFile
from fastapi.responses import StreamingResponse

from .. import agent, attachments, config, db, documents, errors

router = APIRouter(tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

# Журнал хода по чатам: пользователь уходит с экрана чата, а агент работает.
# Вернувшись, клиент забирает шаги из журнала и дописывает новые.
RUNS: dict[int, dict[str, Any]] = {}
RUNS_LOCK = threading.Lock()
RUN_LOG = 500
# Follow-поток держит соединение не дольше этого времени: ход на сервере
# живёт дальше, а вернувшийся клиент подключается снова через attach().
FOLLOW_SECONDS = 600
# Тихий SSE-комментарий каждые несколько секунд простоя: соединение не
# выглядит мёртвым для браузера, а очередь событий ждёт с таймаутом.
HEARTBEAT_SECONDS = 15.0
STREAM_SECONDS = 1800.0


def _run_for(chat_id: int | None) -> dict[str, Any] | None:
    """Возвращает журнал чата, создавая его при первом обращении."""
    if not chat_id:
        return None
    with RUNS_LOCK:
        slot = RUNS.get(chat_id)
        if slot is None:
            slot = {
                "active": False,
                "done": False,
                "events": collections.deque(maxlen=RUN_LOG),
            }
            RUNS[chat_id] = slot
        return slot


def _start_run(chat_id: int | None) -> dict[str, Any] | None:
    """Новый ход: журнал чата очищается, прошлые шаги больше не нужны."""
    slot = _run_for(chat_id)
    if slot is None:
        return None
    with RUNS_LOCK:
        slot["events"].clear()
        slot["done"] = False
        slot["active"] = True
    return slot


def _log(slot: dict[str, Any] | None, event: dict[str, Any]) -> None:
    """Копит событие в журнале, чтобы вернувшийся клиент его увидел."""
    if slot is None:
        return
    with RUNS_LOCK:
        slot["events"].append(dict(event))
        if event.get("type") == "done":
            slot["done"] = True
            slot["active"] = False


def _finish_run(slot: dict[str, Any] | None) -> None:
    """Поток закончен: журнал остаётся для чтения и закрывается точкой."""
    if slot is None:
        return
    with RUNS_LOCK:
        if not slot["done"]:
            slot["done"] = True
            slot["events"].append({"type": "done"})
        slot["active"] = False


def _sse(event: dict[str, Any]) -> str:
    kind = event.get("type", "message")
    return f"event: {kind}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _files(value: Any) -> list[str]:
    """Пути вложений из payload: список путей, один путь или ничего."""
    if not value:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = [value]
    return [str(item) for item in items if str(item or "").strip()]


def _stream(runner, chat_id: int | None = None) -> StreamingResponse:
    """Запускает ход агента в потоке и отдаёт события клиенту.

    Ход агента живёт в своём потоке и не зависит от клиента: если пользователь
    ушёл с экрана чата, поток добивает ответ до конца, а события копятся в
    журнале чата (RUNS) для возвращающегося клиента.
    """
    events: "queue.Queue[dict[str, Any] | None]" = queue.Queue()
    slot = _start_run(chat_id)

    def emit(event: dict[str, Any]) -> None:
        events.put(event)
        _log(slot, event)

    def worker() -> None:
        try:
            runner(emit)
        except Exception as exc:  # noqa: BLE001 - поток не должен молчать
            emit({"type": "error", "message": errors.handle(exc, "поток чата")})
        finally:
            events.put(None)
            _finish_run(slot)

    threading.Thread(target=worker, daemon=True).start()

    def generate():
        started = time.monotonic()
        while True:
            try:
                item = events.get(timeout=HEARTBEAT_SECONDS)
            except queue.Empty:
                if time.monotonic() - started > STREAM_SECONDS:
                    break
                yield ": ping\n\n"
                continue
            if item is None:
                break
            yield _sse(item)

    return StreamingResponse(
        generate(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post("/chat/stream")
def chat_stream(payload: dict[str, Any] = Body(...)) -> StreamingResponse:
    chat_id = int(payload.get("chat_id") or 0)
    text = str(payload.get("text") or "").strip()
    files = _files(payload.get("files"))
    if not chat_id:
        raise errors.TarsError("Не выбран чат.", step="чат")
    if db.fetch_one("SELECT id FROM chats WHERE id = ?", (chat_id,)) is None:
        raise errors.TarsError("Чат не найден.", step="чат")
    if not text and not files:
        raise errors.TarsError("Сообщение пустое.", step="чат")
    if text.startswith("/"):
        from .routes_chats import run_command

        def runner(emit) -> None:
            try:
                result = run_command({"chat_id": chat_id, "text": text}, emit)
                if result.get("event"):
                    # Команда ответила карточкой (кнопки моделей): она уже
                    # ушла событием, второй раз текстом не дублируем.
                    emit({"type": "done"})
                    return
                emit({"type": "message", "role": "assistant",
                      "content": result["message"]})
            except errors.TarsError as exc:
                emit({"type": "error", "message": errors.handle(exc, "команда")})
            emit({"type": "done"})

        return _stream(runner, chat_id)
    return _stream(
        lambda emit: agent.run_chat(chat_id, text, emit, files), chat_id
    )


@router.post("/chat/upload")
async def chat_upload(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    """Сохраняет вложения чата в Data/uploads и возвращает список путей."""
    if not files:
        raise errors.TarsError("Выберите файлы для загрузки.", step="вложения")
    if len(files) > attachments.MAX_FILES:
        raise errors.TarsError(
            f"За раз можно загрузить не больше {attachments.MAX_FILES} файлов. "
            "Отправьте остальные отдельным сообщением.",
            step="вложения",
        )
    folder = config.DATA_DIR / "uploads"
    saved: list[dict[str, Any]] = []
    total = 0
    for item in files:
        data = await item.read()
        total += len(data)
        documents.check_upload(data, item.filename or "файл")
        if total > documents.MAX_UPLOAD_BYTES:
            raise errors.TarsError(
                "Вложения занимают больше 50 МБ. Отправьте их частями.",
                step="вложения",
            )
        path = documents.save_upload(folder, item.filename or "файл", data)
        saved.append({"name": path.name, "path": str(path), "size": len(data)})
    return {
        "ok": True,
        "count": len(saved),
        "files": [item["path"] for item in saved],
        "items": saved,
    }


@router.post("/chat/stop")
def chat_stop(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    chat_id = int(payload.get("chat_id") or 0)
    agent.request_stop(chat_id)
    return {"ok": True, "stopped": True}


@router.get("/chat/runs")
def chat_runs(chat_id: int = 0) -> dict[str, Any]:
    """Идёт ли ход агента: по ответу чат решает, подключаться к событиям."""
    slot = RUNS.get(int(chat_id or 0))
    if slot is None:
        return {"ok": True, "active": False, "done": False}
    with RUNS_LOCK:
        return {
            "ok": True,
            "active": bool(slot["active"]),
            "done": bool(slot["done"]),
        }


@router.get("/chat/events")
def chat_events(chat_id: int = 0) -> StreamingResponse:
    """События текущего хода: журнал для вернувшегося клиента и новые события."""
    slot = _run_for(int(chat_id or 0))

    def generate():
        if slot is None:
            yield _sse({"type": "done"})
            return
        started = time.monotonic()
        last_ping = started
        index = 0
        while True:
            with RUNS_LOCK:
                batch = list(slot["events"])[index:]
            if batch:
                index += len(batch)
                for event in batch:
                    yield _sse(event)
                continue
            with RUNS_LOCK:
                finished = slot["done"]
            if finished:
                break
            now = time.monotonic()
            if now - started > FOLLOW_SECONDS:
                break
            if now - last_ping >= 5.0:
                last_ping = now
                yield ": ping\n\n"
            time.sleep(0.2)
        yield _sse({"type": "done"})

    return StreamingResponse(
        generate(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post("/chat/answer")
def chat_answer(payload: dict[str, Any] = Body(...)) -> StreamingResponse:
    """Ответ пользователя агенту: текст ответа на вопрос или ключ доступа."""
    chat_id = int(payload.get("chat_id") or 0)
    value = str(payload.get("value") or "")
    kind = str(payload.get("kind") or "question")
    if kind not in ("question", "secret"):
        kind = "question"
    if not chat_id:
        raise errors.TarsError("Не выбран чат.", step="чат")
    return _stream(
        lambda emit: agent.answer_chat(chat_id, value, emit), chat_id
    )
```

## File: tars/server/routes_system.py
```python
"""Маршруты состояния программы: health, настройки, ключи (только маски)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors, scheduler, secrets

router = APIRouter(tags=["system"])


@router.get("/tools")
def tools_list() -> dict[str, Any]:
    """Список инструментов агента: встроенных и пользовательских."""
    from .. import tools as tool_registry

    return {"ok": True,
            "tools": [tool.public() for tool in tool_registry.REGISTRY.list()]}


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "status": "ok",
        "app": "TARS",
        "version": config.APP_VERSION,
        "stage": config.APP_STAGE,
        "db": config.DB_PATH.exists(),
        "db_bytes": db.db_size_bytes(),
        "memory_rules": len(db.fetch_all("SELECT id FROM memory_rules")),
        "errors_log": config.LOG_PATH.exists(),
        "onboarding_done": _onboarding_done(),
        "port": int(getattr(config, "ACTIVE_PORT", 0) or 0),
        "data_dir": str(config.DATA_DIR),
    }


def _onboarding_done() -> bool:
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'onboarding_done'")
    return str((row or {}).get("value") or "") == "1"


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    rows = db.fetch_all("SELECT key, value FROM settings")
    settings = {row["key"]: row["value"] for row in rows}
    # Сжатие сессии включено, пока пользователь не выключил его.
    settings.setdefault("auto_compact", "1")
    settings["tender_letters"] = scheduler.letters_enabled() and "1" or "0"
    settings["tender_letters_auto"] = (scheduler.letters_auto_enabled()
                                       and "1" or "0")
    settings["tender_letters_ask"] = (scheduler.letters_ask_enabled()
                                      and "1" or "0")
    settings["data_dir"] = str(config.DATA_DIR)
    settings["model_id"] = settings.get("model_id") or config.DEFAULT_MODEL
    settings["keys"] = secrets.secret_names_status()
    settings["imported_keys"] = secrets.import_keys_env()
    return {"ok": True, "settings": settings}


@router.put("/settings")
def put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    # auto_compact: «1» — сессия сжимается сама, «0» — только по команде /compact.
    # DEPTH_CLASSIFIER_MODEL: мелкая модель для выбора глубины размышлений.
    for key in ("model_id", "mode", "depth", "provider_id", "auto_compact",
                "DEPTH_CLASSIFIER_MODEL"):
        value = payload.get(key)
        if value is None:
            continue
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
    return {"ok": True, "settings": get_settings()["settings"]}


@router.post("/settings/tender-letters")
def post_tender_letters(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Переключатель закупок из писем РосТендера в чате «Слежение за закупками»."""
    body = payload or {}
    enabled = scheduler.set_letters_enabled(bool(body.get("enabled")))
    return {"ok": True, "enabled": enabled,
            "text": scheduler.tender_letters_text(enabled)}


@router.get("/errors")
def error_log() -> dict[str, Any]:
    return {"ok": True, "lines": errors.recent(50)}


@router.post("/errors/test")
def error_test() -> dict[str, Any]:
    """Искусственно пишет ошибку в tars_error.log для проверки перехвата."""
    try:
        raise RuntimeError("Тестовая ошибка перехвата")
    except RuntimeError as exc:
        message = errors.handle(exc, "проверка ошибок")
    return {"ok": True, "message": message, "log": str(config.LOG_PATH)}
```

## File: tars/server/routes_templates.py
```python
"""Маршруты своих шаблонов документов: загрузка, список, удаление, заполнение."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile

from .. import db, errors, templates

router = APIRouter(tags=["templates"])


def _chat_id(value: Any) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.get("/templates")
def list_templates() -> dict[str, Any]:
    """Список загруженных шаблонов с найденными полями."""
    items = templates.list_items()
    return {
        "ok": True,
        "count": len(items),
        "templates": items,
        "items": items,
    }


@router.post("/templates")
async def upload_template(
    name: str = Form(""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Загружает бланк DOCX и запоминает его поля {{...}}."""
    data = await file.read()
    filename = file.filename or ""
    if not filename.lower().endswith(templates.DOCX_SUFFIX):
        raise errors.TarsError(templates.FORMAT_ERROR, step="шаблон")
    saved = templates.save((name or "").strip() or Path(filename).stem,
                           filename, data)
    fields = ", ".join(saved["placeholders"]) or "поля не заданы"
    return {
        "ok": True,
        "message": (
            f"Шаблон «{saved['name']}» загружен. Поля: {fields}. "
            "Метки {{...}} в бланке программа заменит на значения."
        ),
        "template": saved,
        "templates": templates.list_items(),
    }


@router.delete("/templates/{template_id}")
def delete_template(template_id: int) -> dict[str, Any]:
    templates.get(template_id)
    templates.delete(template_id)
    return {"ok": True, "message": "Шаблон удалён."}


@router.post("/templates/{template_id}/fill")
def fill_template(template_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Собирает документ по шаблону: карточка файла и ссылка на скачивание."""
    body = payload or {}
    task = str(body.get("task") or body.get("query") or "").strip()
    item = templates.fill(
        template_id, task, chat_id=_chat_id(body.get("chat_id"))
    )
    return {"ok": True, "item": item, "artifacts": [item], "message": item["message"]}
```

## File: tars/server/routes_tender_letters.py
```python
"""Маршруты закупок из писем РосТендера: список, разбор, письма, настройки."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, tender_mail

router = APIRouter(tags=["tender-letters"])


@router.get("/tender-letters")
def letters_list() -> dict[str, Any]:
    """Список закупок из писем: свежие сверху, с вердиктами."""
    return {"ok": True, "cards": tender_mail.list_cards()}


@router.post("/tender-letters/analyze")
def letters_analyze(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Разбор закупки из письма по стоп-правилам: вердикт с цитатами."""
    body = payload or {}
    number = str(body.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="письма РосТендера")
    result = tender_mail.analyze_card(number)
    return {"ok": bool(result.get("ok")), "card": tender_mail.get_card(number),
            "text": result.get("text") or ""}


@router.post("/tender-letters/ask")
def letters_ask(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Письмо с вопросами заказчику закупки: по кнопке из настроек."""
    body = payload or {}
    number = str(body.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="письма РосТендера")
    result = tender_mail.ask_clarification(number)
    return {"ok": bool(result.get("ok")), "reason": result.get("reason") or "",
            "card": tender_mail.get_card(number),
            "text": result.get("text") or ""}


@router.get("/tender-letters/settings")
def letters_settings() -> dict[str, Any]:
    """Состояние переключателей закупок из писем."""
    return {"ok": True, "auto": tender_mail.auto_enabled(),
            "ask": tender_mail.ask_enabled(),
            "text": tender_mail.toggle_text()}


@router.post("/tender-letters/settings")
def letters_settings_save(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Включает или выключает авто-разбор и автоотправку писем."""
    body = payload or {}
    if body.get("auto") is not None:
        tender_mail.set_auto_enabled(bool(body.get("auto")))
    if body.get("ask") is not None:
        tender_mail.set_ask_enabled(bool(body.get("ask")))
    return {"ok": True, "auto": tender_mail.auto_enabled(),
            "ask": tender_mail.ask_enabled(),
            "text": tender_mail.toggle_text()}
```

## File: tars/server/routes_uploads.py
```python
"""Вложения чата на диске: файлы отдаются для «Ответить заново»."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from .. import config, documents, errors

router = APIRouter(tags=["uploads"])


@router.get("/chats/{chat_id}/uploads/{name}")
def chat_upload_file(chat_id: int, name: str) -> FileResponse:
    """Отдаёт файл вложения по имени из messages.attachments."""
    # Имена в базе прошли clean_name: путь за пределы папки чата не уйти.
    path = config.DATA_DIR / "uploads" / str(chat_id) / documents.clean_name(name)
    if not path.is_file():
        raise errors.TarsError(
            f"Вложение «{name}» не найдено на диске.", step="вложения"
        )
    return FileResponse(path, filename=path.name)
```

## File: tars/server/routes_voice.py
```python
"""Маршруты голосового ввода: запись с микрофона отдаёт распознанный текст."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import errors, transcribe

router = APIRouter(tags=["voice"])

MAX_AUDIO_BYTES = 25 * 1024 * 1024
EMPTY_MESSAGE = (
    "Запись пустая. Нажмите микрофон, скажите фразу и нажмите «Остановить запись»."
)
SIZE_MESSAGE = (
    "Запись больше 25 МБ. Скажите фразу короче и нажмите «Остановить запись»."
)


@router.post("/transcribe")
async def transcribe_audio(file: UploadFile = File(...)) -> dict[str, Any]:
    """Распознаёт запись голоса и возвращает текст для поля ввода."""
    data = await file.read()
    if not data:
        raise errors.TarsError(EMPTY_MESSAGE, step=transcribe.STEP)
    if len(data) > MAX_AUDIO_BYTES:
        raise errors.TarsError(SIZE_MESSAGE, step=transcribe.STEP)
    name = file.filename or "речь.webm"
    text = await run_in_threadpool(transcribe.transcribe, data, name)
    return {"ok": True, "text": text}
```

## File: tars/server/routes_warehouse.py
```python
"""Маршруты склада расходников: позиции, плюс-минус, сверка со сметами."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, warehouse

router = APIRouter(tags=["warehouse"])


@router.get("/warehouse")
def stock(query: str = "") -> dict[str, Any]:
    rows = warehouse.list_items(query)
    return {"ok": True, "items": rows, "low": warehouse.low_stock(),
            "text": warehouse.list_text(query)}


@router.post("/warehouse")
def add_item(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    body = payload or {}
    name = str(body.get("name") or "").strip()
    if not name:
        raise errors.TarsError("Название позиции не может быть пустым.", step="склад")
    item = warehouse.add_item(
        name,
        unit=str(body.get("unit") or "шт"),
        quantity=float(body.get("quantity") or 0),
        min_quantity=float(body.get("min_quantity") or 0),
    )
    return {"ok": True, "item": item,
            "text": f"Позиция «{item['name']}» сохранена: {item['quantity']:g} "
                    f"{item['unit']}."}


@router.post("/warehouse/{item_id}/move")
def move(item_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    delta = (payload or {}).get("delta")
    if delta is None:
        raise errors.TarsError(
            "Укажите, на сколько изменить остаток: плюс или минус.", step="склад"
        )
    moved = warehouse.move_item(item_id, float(delta))
    return {"ok": True, "item": moved,
            "text": f"{moved['name']}: остаток {moved['quantity']:g} "
                    f"{moved['unit']}."}


@router.delete("/warehouse/{item_id}")
def remove(item_id: int) -> dict[str, Any]:
    row = warehouse.get_item(item_id)
    warehouse.remove_item(item_id)
    return {"ok": True, "text": f"Позиция «{row['name']}» удалена."}


@router.post("/warehouse/check")
def check(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    items = body.get("items")
    if items:
        args = {"items": [item for item in items if isinstance(item, dict)]}
    elif body.get("tender") or body.get("number"):
        args = {"tender": body["tender"] or body["number"]}
    else:
        args = body
    result = warehouse.check_estimate(warehouse._estimate_items(args))
    return {"ok": True, "result": result, "text": warehouse.check_text(result)}
```

## File: tars/server/routes_watches.py
```python
"""Маршруты слежения за закупками: список, создание, пауза, удаление."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import scheduler

router = APIRouter(tags=["watches"])


@router.get("/watches")
def watches_list() -> dict[str, Any]:
    """Список слежений с состоянием и временем последней проверки."""
    return {"ok": True, "watches": scheduler.list_watches()}


@router.post("/watches")
def watches_create(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Сохраняет слежку: слова поиска или номер шаблона."""
    body = payload or {}
    watch = scheduler.create_watch(
        name=str(body.get("name") or ""),
        query=str(body.get("query") or ""),
        template_id=str(body.get("template_id") or ""),
        region=str(body.get("region") or ""),
        frequency=str(body.get("frequency") or ""),
        email=body.get("email"),
    )
    return {"ok": True, "watch": watch, "text": scheduler.watch_created_text(watch)}


@router.put("/watches/{watch_id}")
def watches_update(watch_id: int,
                   payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Меняет слежку: пауза, название, слова, частоту, письмо."""
    body = payload or {}
    watch = scheduler.update_watch(
        watch_id,
        name=body.get("name"),
        query=body.get("query"),
        template_id=body.get("template_id"),
        region=body.get("region"),
        frequency=body.get("frequency"),
        email=body.get("email"),
        active=body.get("active"),
    )
    return {"ok": True, "watch": watch, "text": scheduler.watch_state_text(watch)}


@router.delete("/watches/{watch_id}")
def watches_delete(watch_id: int) -> dict[str, Any]:
    """Убирает слежку из списка."""
    scheduler.delete_watch(watch_id)
    return {"ok": True, "text": "Слежение удалено. Программа его больше не проверяет."}
```

## File: tars/server/routes_web.py
```python
"""Маршруты веба: поиск без ключей и чтение страниц и документов по ссылке."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, websearch

router = APIRouter(tags=["web"])


@router.post("/web/search")
def search(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    query = str(body.get("query") or "").strip()
    if not query:
        raise errors.TarsError("Напишите, что искать.", step="веб-поиск")
    data = websearch.search(query, int(body.get("count") or 5))
    return {"ok": True, "text": websearch.results_text(data),
            "results": data["results"], "source": data["source"]}


@router.post("/web/fetch")
def fetch(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    url = str(body.get("url") or "").strip()
    if not url:
        raise errors.TarsError("Передайте ссылку на страницу или документ.",
                               step="веб-поиск")
    data = websearch.fetch_page(url)
    return {"ok": True, "page": data,
            "text": websearch.fetch_text(url)}
```

## File: tars/server/routes_zip.py
```python
"""Маршруты архивов: распаковка входящего zip и упаковка набора файлов."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import artifacts, db, documents, errors
from ..builders import zip_builder

router = APIRouter(tags=["zip"])


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.post("/zip/extract")
async def extract_archive(file: UploadFile = File(...), chat_id: int | None = None,
                          name: str = "") -> dict[str, Any]:
    """Распаковывает архив: файлы остаются в данных, битые пропускаются."""
    data = await file.read()
    documents.check_upload(data, file.filename or "архив.zip")
    folder = documents.clean_name(name or Path(file.filename or "архив").stem)
    target = artifacts.ensure_dirs() / "archives" / folder
    # Распаковка пишет файлы на диск: цикл событий её не ждёт.
    result = await run_in_threadpool(
        zip_builder.extract, data, target, file.filename or "архив.zip"
    )
    message = f"Распаковано файлов: {result['count']}."
    if result["skipped"]:
        message += f" Повреждённые файлы пропущены: {len(result['skipped'])}."
    return {
        "ok": True,
        "message": message,
        "count": result["count"],
        "files": [Path(item).name for item in result["files"]],
        "skipped": result["skipped"],
        "folder": str(target),
    }


@router.post("/zip/pack")
def pack_archive(payload: dict[str, Any]) -> dict[str, Any]:
    """Пакует выбранные файлы в один архив."""
    body = payload or {}
    items = body.get("items") or body.get("files") or []
    if isinstance(items, (int, str)):
        items = [items]
    if not items:
        raise errors.TarsError(
            "Выберите файлы для упаковки: передайте их номера.", step="архив"
        )
    paths: list[Path] = []
    for item in items:
        if isinstance(item, int):
            row = db.fetch_one("SELECT file_path FROM artifacts WHERE id = ?", (item,))
            if row is None:
                raise errors.TarsError(
                    f"Файл с номером {item} не найден.", step="архив"
                )
            paths.append(Path(row["file_path"]))
        else:
            paths.append(Path(str(item)))
    chat_id = _chat_id(body.get("chat_id"))
    title = str(body.get("name") or "пакет документов").strip() or "пакет документов"
    target = documents.unique_path(
        artifacts.ensure_dirs(), f"{documents.clean_name(title)}.zip"
    )
    zip_builder.pack(paths, target)
    item = artifacts.save(
        kind="zip",
        file_name=target.name,
        file_path=target,
        mime="application/zip",
        chat_id=chat_id,
        title=title,
    )
    return {
        "ok": True,
        "item": item,
        "message": f"Архив «{target.name}» готов. Нажмите «Скачать».",
    }
```
