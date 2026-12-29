"""Склад расходников: позиции, плюс-минус, поиск, сверка со сметами."""
from __future__ import annotations

import re
from typing import Any

from . import db, errors
from .stock_queries import (TABLE, _estimate_items, _number, check_estimate,
                            find_item, list_items, low_stock,
                            positions_from_xlsx)


def add_item(name: str, unit: str = "шт", quantity: float = 0,
             min_quantity: float = 0) -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        raise errors.TarsError("Название позиции не может быть пустым.", step="склад")
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE name = ?", (name,))
    if row is None:
        item_id = db.execute(
            f"INSERT INTO {TABLE} (name, unit, quantity, min_quantity) "
            "VALUES (?, ?, ?, ?)",
            (name, (unit or "шт").strip() or "шт", max(0.0, float(quantity or 0)),
             max(0.0, float(min_quantity or 0))),
        )
    else:
        item_id = row["id"]
        db.execute(
            f"UPDATE {TABLE} SET unit = ?, quantity = quantity + ?, "
            "min_quantity = ?, name = ? WHERE id = ?",
            ((unit or row["unit"] or "шт"), max(0.0, float(quantity or 0)),
             max(0.0, float(min_quantity or row["min_quantity"] or 0)), name, item_id),
        )
    return get_item(item_id)


def get_item(item_id: int) -> dict[str, Any]:
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(f"Позиция с номером {item_id} не найдена.", step="склад")
    return row


def move_item(item_id: int, delta: float) -> dict[str, Any]:
    """Изменяет остаток на плюс или минус. Ниже нуля остаток не уходит."""
    row = get_item(item_id)
    new_value = max(0.0, float(row["quantity"] or 0) + float(delta))
    db.execute(f"UPDATE {TABLE} SET quantity = ? WHERE id = ?", (new_value, item_id))
    return get_item(item_id)


def remove_item(item_id: int) -> None:
    db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (item_id,))


def check_text(result: list[dict[str, Any]]) -> str:
    """Текст сверки для чата."""
    if not result:
        return "В смете не нашлись позиции для сверки."
    lines = []
    for item in result:
        if item["status"] == "достаточно":
            lines.append(f"{item['name']}: достаточно "
                         f"(нужно {item['asked']:g} {item['unit']}, "
                         f"на складе {item['available']:g})")
        elif item["status"] == "докупить":
            lines.append(f"{item['name']}: докупить {item['need']:g} "
                         f"{item['unit']} (нужно {item['asked']:g}, "
                         f"на складе {item['available']:g})")
        else:
            lines.append(f"{item['name']}: нет на складе, докупить "
                         f"{item['need']:g} {item['unit']}")
    return "\n".join(lines)


def list_text(query: str = "") -> str:
    rows = list_items(query)
    if not rows:
        return "На складе ничего не нашлось." if query else "На складе позиций нет."
    lines = [f"Позиций: {len(rows)}"] if not query else [
        f"Нашлось позиций по запросу: {len(rows)}"]
    for row in rows:
        mark = ""
        if row["min_quantity"] and row["quantity"] < row["min_quantity"]:
            mark = " — ниже минимума, докупите"
        lines.append(f"• {row['name']}: {row['quantity']:g} {row['unit']}{mark}")
    return "\n".join(lines)


def tool_stock_list(args: dict[str, Any]) -> str:
    args = args or {}
    text = list_text(str(args.get("query") or ""))
    low = low_stock()
    if low:
        names = ", ".join(f"{row['name']} ({row['quantity']:g} "
                          f"{row['unit']})" for row in low)
        text += f"\nВнимание: ниже минимума — {names}. Докупите."
    return text


UNIT_WORDS = {
    "м": "м", "метр": "м", "метра": "м", "метров": "м", "метры": "м",
    "м2": "м2", "м.кв": "м2", "кв.м": "м2", "м3": "м3", "м.куб": "м3",
    "шт": "шт", "штук": "шт", "штуки": "шт",
    "кг": "кг", "килограмм": "кг", "килограмма": "кг",
    "л": "л", "литр": "л", "литра": "л", "литров": "л",
    "упаковка": "упак", "упаковок": "упак", "компл": "компл",
    "комплект": "компл", "комплекта": "компл",
}

_UNIT_IN_TEXT = re.compile(
    r"\s(\d+(?:[.,]\d+)?)\s*(" + "|".join(
        sorted((re.escape(key) for key in UNIT_WORDS), key=len, reverse=True)
    ) + r")\b",
    re.IGNORECASE,
)
_NAME_TAIL = re.compile(
    r",?\s*(?:размер(?:ом)?\s+)?\d+(?:[.,]\d+)?\s*"
    r"(?:м2|м3|м\b|метр\w*|шт\w*|кг\w*|л\b|литр\w*|упак\w*|компл\w*|"
    r"кв\.?\s*м\w*|м\.?кв\w*|м\.?куб\w*)\s*$",
    re.IGNORECASE,
)


def split_quantity(name: str) -> tuple[str, float, str]:
    """Достаёт из названия остаток и единицу: «лестница 2 метра» -> «лестница», 2, «м»."""
    text = (name or "").strip()
    found = _UNIT_IN_TEXT.search(text)
    if found is None:
        return text, 0.0, "шт"
    clean = _NAME_TAIL.sub("", text[:found.start()]).strip(" ,-—")
    return clean or text, float(found.group(1).replace(",", ".")), UNIT_WORDS[
        found.group(2).lower().replace(" ", "")
    ]


def tool_stock_add(args: dict[str, Any]) -> str:
    """Создаёт новую позицию склада: название, единица, остаток, минимум."""
    args = args or {}
    name = str(args.get("name") or "").strip()
    if not name:
        raise errors.TarsError(
            "Название позиции не может быть пустым.", step="склад"
        )
    base_name, parsed_quantity, parsed_unit = split_quantity(name)
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE name = ?", (base_name,))
    if row is None:
        row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE name = ?", (name,))
    if row is not None:
        raise errors.TarsError(
            f'Позиция "{row["name"]}" уже есть на складе: '
            f'{float(row["quantity"] or 0):g} {row["unit"]}',
            step="склад",
        )
    name = base_name
    unit = str(args.get("unit") or "").strip() or parsed_unit
    unit = UNIT_WORDS.get(unit.lower(), unit)
    quantity = _number(args.get("quantity"))
    if quantity is None:
        quantity = parsed_quantity
    min_quantity = _number(args.get("min_quantity"))
    if min_quantity is None:
        min_quantity = 0.0
    note = str(args.get("note") or "").strip()
    item_id = db.execute(
        f"INSERT INTO {TABLE} (name, unit, quantity, min_quantity) "
        "VALUES (?, ?, ?, ?)",
        (name, unit, max(0.0, float(quantity)), max(0.0, float(min_quantity))),
    )
    created = get_item(item_id)
    answer = (f'Позиция "{created["name"]}" добавлена: '
              f'{float(created["quantity"] or 0):g} {created["unit"]}.')
    if note:
        answer += f' Заметка: "{note}".'
    return answer


def tool_stock_move(args: dict[str, Any]) -> str:
    args = args or {}
    item_id = args.get("item_id") or args.get("id")
    name = str(args.get("name") or "").strip()
    delta = _number(args.get("delta") if args.get("delta") is not None
                    else args.get("value"))
    if delta is None:
        raise errors.TarsError(
            "Укажите, на сколько изменить остаток: плюс или минус.", step="склад"
        )
    if item_id is None and not name:
        raise errors.TarsError(
            "Укажите позицию: номер или название.", step="склад"
        )
    row = get_item(int(item_id)) if item_id is not None else find_item(name)
    if row is None:
        raise errors.TarsError(
            f"Позиция «{name or item_id}» не найдена. Проверьте название.", step="склад"
        )
    before = float(row["quantity"] or 0)
    moved = move_item(int(row["id"]), delta)
    sign = "+" if delta > 0 else ""
    return (f"{moved['name']}: остаток {moved['quantity']:g} {moved['unit']} "
            f"({sign}{delta:g}). Было {before:g} {moved['unit']}.")


def tool_stock_check_estimate(args: dict[str, Any]) -> str:
    items = _estimate_items(args)
    result = check_estimate(items)
    text = "Сверка со сметой:\n" + check_text(result)
    short = [item for item in result if item["need"] > 0]
    if short:
        text += f"\nПозиций для докупки: {len(short)}."
    return text


TOOLS = (
    {
        "name": "stock_list",
        "description": ("Показывает позиции склада расходников с остатками. "
                        "Поиск по коротким словам: «каб» найдёт «кабель». "
                        "Сообщает, что ниже минимума."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Слова для поиска позиций"},
            },
        },
        "handler": tool_stock_list,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "stock_add",
        "description": (
            "Добавляет новую позицию на склад расходников. "
            "Пример вызова: «добавь на склад лестницу 2 метра» -> "
            "name=«лестница», unit=«м», quantity=2. "
            "Название бери без числа и единицы: число идёт в quantity, единица в unit. "
            "Если позиции с таким названием ещё нет — создаёт её. "
            "Дубликат названия: инструмент отвечает ошибкой с текущим остатком, "
            "тогда меняй остаток через stock_move. "
            "Вызывай один раз и на ответе инструмента пиши итог пользователю."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "description": "Название позиции без числа и единицы"},
                "unit": {"type": "string",
                         "description": "Единица измерения: м, шт, кг, л, м2, м3"},
                "quantity": {"type": "number",
                             "description": "Остаток при создании, по умолчанию 0"},
                "min_quantity": {"type": "number",
                                 "description": "Минимум, ниже которого докупать"},
                "note": {"type": "string", "description": "Заметка к позиции"},
            },
            "required": ["name"],
        },
        "handler": tool_stock_add,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "stock_move",
        "description": ("Меняет остаток позиции склада: плюс или минус на указанное "
                        "число. Ниже нуля остаток не уходит. Позиция должна быть на "
                        "складе; новую позицию создаёт stock_add."),
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "integer", "description": "Номер позиции"},
                "name": {"type": "string", "description": "Название позиции"},
                "delta": {"type": "number", "description": "На сколько изменить: +5 или -2"},
            },
        },
        "handler": tool_stock_move,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "stock_check_estimate",
        "description": ("Сверяет смету со складом. Источник: позиции закупки, файл "
                        "сметы (xlsx) или список. Отвечает «достаточно» или "
                        "«докупить N» по каждой позиции."),
        "parameters": {
            "type": "object",
            "properties": {
                "tender": {"type": "string", "description": "Номер закупки"},
                "items": {"type": "array", "description": "Позиции: название, количество"},
                "xlsx_path": {"type": "string", "description": "Путь к файлу сметы"},
                "artifact_id": {"type": "integer", "description": "Номер готового файла сметы"},
            },
        },
        "handler": tool_stock_check_estimate,
        "dangerous": False,
        "read_only": True,
    },
)