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
