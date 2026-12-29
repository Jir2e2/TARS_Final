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