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