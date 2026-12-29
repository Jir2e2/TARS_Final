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