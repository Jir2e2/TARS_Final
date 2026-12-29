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