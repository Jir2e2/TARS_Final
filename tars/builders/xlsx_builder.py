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