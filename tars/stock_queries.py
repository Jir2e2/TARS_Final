"""Запросы к складу и разбор смет: поиск позиций, остатки, сверка."""
from __future__ import annotations

import io
import re
from typing import Any

from . import artifacts, db, errors, rostender

TABLE = "warehouse"
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_WORD = re.compile(r"[A-Za-zА-Яа-яёЁ0-9\-]{3,}", re.UNICODE)


def _clean_name(value: str) -> str:
    return " ".join((value or "").lower().split())


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    found = _NUM.search(str(value).replace(",", "."))
    return float(found.group(0)) if found else None


def list_items(query: str = "") -> list[dict[str, Any]]:
    """Позиции склада. Поиск по коротким словам: «каб» находит «кабель»."""
    rows = db.fetch_all(f"SELECT * FROM {TABLE} ORDER BY name")
    words = _WORD.findall(query or "")
    if not words:
        return rows
    result = []
    for row in rows:
        name = _clean_name(row["name"])
        if all(word.lower() in name for word in words):
            result.append(row)
    return result


def find_item(name: str) -> dict[str, Any] | None:
    """Ищет позицию по названию: полное совпадение, затем вхождение слов."""
    rows = db.fetch_all(f"SELECT * FROM {TABLE} ORDER BY name")
    clean = _clean_name(name)
    for row in rows:
        if _clean_name(row["name"]) == clean:
            return row
    for row in rows:
        row_name = _clean_name(row["name"])
        if clean and (clean in row_name or row_name in clean):
            return row
    words = _WORD.findall(name or "")
    for row in rows:
        row_name = _clean_name(row["name"])
        if all(word.lower() in row_name for word in words):
            return row
    return None


def low_stock() -> list[dict[str, Any]]:
    """Позиции, у которых остаток ниже минимума."""
    rows = db.fetch_all(
        f"SELECT * FROM {TABLE} WHERE min_quantity > 0 AND quantity < min_quantity "
        "ORDER BY name"
    )
    return rows


def positions_from_xlsx(data: bytes) -> list[dict[str, Any]]:
    """Читает смету пользователя из xlsx: названия, количество, единицы."""
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    positions: list[dict[str, Any]] = []
    for sheet in book.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        header = None
        name_idx = qty_idx = unit_idx = None
        for row in rows[:20]:
            for index, cell in enumerate(row):
                text = _clean_name(str(cell or ""))
                if name_idx is None and ("наимен" in text or "номенкл" in text
                                         or "позиц" in text):
                    name_idx = index
                elif qty_idx is None and ("кол" in text and "шт" not in text):
                    qty_idx = index
                elif unit_idx is None and text in ("ед", "ед. изм", "единица",
                                                   "единица измерения"):
                    unit_idx = index
            if name_idx is not None or qty_idx is not None:
                header = row
                break
        if header is None:
            name_idx, qty_idx, unit_idx = 0, 1, 2
        first_data = rows.index(header) + 1 if header in rows else 1
        for row in rows[first_data:]:
            name = row[name_idx] if name_idx is not None and name_idx < len(row) else None
            if not name or not str(name).strip():
                continue
            quantity = _number(
                row[qty_idx]) if qty_idx is not None and qty_idx < len(row) else None
            if quantity is None:
                continue
            unit = "шт"
            if unit_idx is not None and unit_idx < len(row) and row[unit_idx]:
                unit = str(row[unit_idx]).strip() or "шт"
            positions.append({"name": str(name).strip(), "quantity": quantity,
                              "unit": unit})
        if positions:
            break
    book.close()
    if not positions:
        raise errors.TarsError(
            "В смете не нашлись строки с названием и количеством. "
            "Проверьте, что в файле есть столбцы «Наименование» и «Количество».",
            step="склад",
        )
    return positions


def check_estimate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Сверяет позиции сметы со складом: хватает или докупить."""
    result = []
    for item in items:
        name = str(item.get("name") or "").strip()
        asked = _number(item.get("quantity") or item.get("qty"))
        if not name or not asked:
            continue
        unit = str(item.get("unit") or "шт")
        row = find_item(name)
        available = float(row["quantity"] or 0) if row else None
        need = max(0.0, asked - available) if available is not None else asked
        result.append({
            "name": name, "asked": asked, "available": available, "need": need,
            "unit": unit,
            "status": "достаточно" if need <= 0 else
                     ("докупить" if available is not None else "нет на складе"),
            "found": row["name"] if row else "",
        })
    return result


def _estimate_items(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Собирает позиции сметы из запроса: список, номер закупки или файл xlsx."""
    args = args or {}
    items = args.get("items")
    if isinstance(items, list) and items:
        return [item for item in items if isinstance(item, dict)]
    number = str(args.get("tender") or args.get("number") or "").strip()
    if number:
        card = rostender.CLIENT.tender(number)
        if not card["positions"]:
            raise errors.TarsError(
                f"В закупке №{number} не нашлись позиции для сверки.",
                step="склад",
            )
        return card["positions"]
    artifact_id = args.get("artifact_id")
    path = str(args.get("xlsx_path") or args.get("path") or "").strip()
    data = None
    if isinstance(artifact_id, int):
        data = artifacts.read(artifact_id)[0]
    elif path:
        from pathlib import Path

        source = Path(path)
        if not source.exists():
            raise errors.TarsError(
                f"Файл «{source.name}» не найден. Проверьте путь.", step="склад"
            )
        data = source.read_bytes()
    if data is None:
        raise errors.TarsError(
            "Укажите позиции, номер закупки или файл сметы (xlsx).", step="склад"
        )
    return positions_from_xlsx(data)