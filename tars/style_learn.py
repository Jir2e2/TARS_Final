"""Оформление документов по образцу: читает DOCX или PDF и хранит одно правило."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import errors, memory

SUPPORTED = (".docx", ".pdf")
POINTS_PER_MM = 72.0 / 25.4
FRAME_PADDING_PT = 6.0
RULE_HEAD = "Оформление документов"
PDF_FONT_HINT = "шрифт и размер возьмите из образца вручную"
PDF_LIMIT_NOTE = " (PDF анализируется ограниченно: читаются только поля)"
SUPPORT_ERROR = (
    "Образец должен быть файлом DOCX или PDF. "
    "Пришлите файл в одном из этих форматов."
)
NOTHING = (
    "Не удалось распознать оформление образца. В DOCX программа читает шрифт, "
    "размер, поля, выравнивание, интервал, красную строку и формат страницы. "
    "В PDF читает поля, формат страницы и шрифт по встроенным описаниям."
)

DOCX_ALIGN_NAMES = {
    "JUSTIFY": "по ширине",
    "LEFT": "по левому краю",
    "CENTER": "по центру",
    "RIGHT": "по правому краю",
}
PAPER_SIZES = {
    "A4": (595.28, 841.89),
    "A3": (841.89, 1190.55),
    "Letter": (612.0, 792.0),
}


def learn_style(args: dict[str, Any]) -> str:
    """Читает образец и сохраняет правило оформления в память."""
    raw_path = str(args.get("path") or "").strip().strip('"')
    if not raw_path:
        raise errors.TarsError("Укажите путь к файлу образца.", step="образец")
    path = Path(raw_path)
    if not path.exists():
        raise errors.TarsError(
            f"Файл образца «{raw_path}» не найден на диске.", step="образец"
        )
    note = str(args.get("note") or "").strip()
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise errors.TarsError(SUPPORT_ERROR, step="образец")
    limited = suffix == ".pdf"
    found = _read_docx(path) if suffix == ".docx" else _read_pdf(path)
    # Шрифт из PDF прочитан: ограничение «только поля» снимаем.
    if limited and (found.get("font_name") or found.get("size")):
        limited = False
        found.pop("limited", None)
    parts = _parts(found, limited)
    if note:
        parts.append(note)
    if not parts:
        raise errors.TarsError(NOTHING, step="образец")
    rule_text = _rule_text(parts)
    _save_rule(rule_text)
    return _confirmation(path, found, rule_text, limited)


def _parts(found: dict[str, Any], limited: bool) -> list[str]:
    """Части правила: только то, что признано в образце."""
    parts: list[str] = []
    if found.get("font_name"):
        parts.append(f"шрифт {found['font_name']}")
    if found.get("size"):
        parts.append(f"размер {found['size']}")
    if found.get("margin_mm"):
        parts.append(f"поля {found['margin_mm']} мм")
    if found.get("align"):
        parts.append(f"выравнивание {found['align']}")
    if found.get("line_spacing"):
        parts.append(f"интервал {_number(found['line_spacing'])}")
    if found.get("first_line_mm"):
        parts.append(f"красная строка {found['first_line_mm']} мм")
    if found.get("text_color"):
        parts.append(f"цвет текста {found['text_color']}")
    heading = found.get("heading") or {}
    if heading.get("font"):
        head_parts = [f"шрифт {heading['font']}"]
        if heading.get("size"):
            head_parts.append(f"размер {heading['size']}")
        if heading.get("bold"):
            head_parts.append("жирные")
        parts.append("заголовки: " + ", ".join(head_parts))
    if found.get("grid"):
        parts.append("таблицы с сеткой")
    if found.get("fill"):
        parts.append(f"шапка таблицы с заливкой {found['fill']}")
    if found.get("header_text"):
        parts.append(f"в шапке страницы: {found['header_text']}")
    if found.get("footer_text"):
        parts.append(f"в подвале страницы: {found['footer_text']}")
    if found.get("page"):
        # Только название формата: числа размера правило писать не должно.
        parts.append(f"формат страницы {str(found['page']).split()[0]}")
    if limited:
        parts.append(PDF_FONT_HINT + PDF_LIMIT_NOTE)
    return parts


def _rule_text(parts: list[str]) -> str:
    return f"{RULE_HEAD}: {', '.join(parts)}."


def _number(value: Any) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _save_rule(text: str) -> None:
    """Сохраняет правило тем же вызовом, каким память пишет правила сама."""
    saver = getattr(memory, "save_rule", None)
    if callable(saver):
        try:
            saver(text, source="chat")
        except TypeError:
            saver(text)
        return
    memory.learn_rule(text, source="chat")


def _confirmation(path: Path, found: dict[str, Any], rule_text: str,
                  limited: bool) -> str:
    lines = [f"Запомнил оформление по образцу «{path.name}»."]
    shown = _parts(found, False)
    lines.append("Распознано: " + (", ".join(shown) + "." if shown else "ничего."))
    if limited:
        lines.append("В PDF программа прочитала не всё: она берёт поля, "
                     "формат страницы и шрифт по встроенным описаниям "
                     "страниц.")
    if found.get("page"):
        lines.append(f"Формат страницы образца: {found['page']}.")
    lines.append(f"Правило сохранено: {rule_text}")
    lines.append(
        "Теперь документы всех форматов (PDF, DOCX, XLSX, PPTX) собираются с "
        "этими параметрами. Текст правила можно изменить в Настройки → Память."
    )
    return "\n".join(lines)


def _read_docx(path: Path) -> dict[str, Any]:
    """Шрифт, размер, поля, выравнивание, интервал и красная строка из DOCX."""
    import docx

    document = docx.Document(str(path))
    found: dict[str, Any] = {}
    font_name, size = _docx_font(document)
    if font_name:
        found["font_name"] = font_name
    if size:
        found["size"] = int(round(size))
    margin = _docx_margins(document)
    if margin:
        found["margin_mm"] = margin
    align = _docx_align(document)
    if align:
        found["align"] = align
    spacing = _docx_spacing(document, size or 11)
    if spacing:
        found["line_spacing"] = spacing
    first_line = _docx_first_line(document)
    if first_line:
        found["first_line_mm"] = first_line
    page = _docx_page(document)
    if page:
        found["page"] = page
    color = _docx_color(document)
    if color:
        found["text_color"] = color
    heading = _docx_headings(document)
    if heading:
        found["heading"] = heading
    table = _docx_table_style(document)
    if table:
        found.update(table)
    frame = _docx_frame(document)
    if frame:
        found.update(frame)
    return found


def _docx_first_line(document: Any) -> float | None:
    """Красная строка: самый частый отступ первой строки в миллиметрах."""
    counts: dict[float, int] = {}
    for paragraph in document.paragraphs:
        if not paragraph.text.strip():
            continue
        value = paragraph.paragraph_format.first_line_indent
        if value is None:
            continue
        millimetres = round(float(value.mm), 1)
        if 0 < millimetres <= 40:
            counts[millimetres] = counts.get(millimetres, 0) + 1
    if not counts:
        return None
    best = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
    return best


def _docx_color(document: Any) -> str:
    """Самый частый цвет текста в виде hex, без автоматического цвета."""
    counts: dict[str, int] = {}
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            if not (run.text or "").strip():
                continue
            try:
                rgb = run.font.color.rgb
            except Exception:  # noqa: BLE001 - цвет мог не читаться
                continue
            if rgb is None:
                continue
            code = str(rgb).upper()
            if len(code) == 6:
                counts[code] = counts.get(code, 0) + 1
    if not counts:
        return ""
    return max(counts.items(), key=lambda item: item[1])[0]


def _docx_headings(document: Any) -> dict[str, Any]:
    """Шрифт, размер и жирность заголовков из стилей Heading и Title."""
    found: dict[str, Any] = {}
    for name in ("Heading 1", "Heading 2", "Heading 3", "Title"):
        style = None
        try:
            style = document.styles[name]
        except Exception:  # noqa: BLE001 - в образце может не быть стиля
            continue
        font = getattr(style, "font", None)
        if font is None:
            continue
        if font.name and not found.get("font"):
            found["font"] = font.name
        if font.size is not None and not found.get("size"):
            found["size"] = int(round(font.size.pt))
        if font.bold is not None and not found.get("bold"):
            found["bold"] = bool(font.bold)
        if found.get("font") and found.get("size"):
            break
    return found


def _docx_table_style(document: Any) -> dict[str, Any]:
    """Сетка таблиц и заливка шапки из стиля таблицы образца."""
    found: dict[str, Any] = {}
    for table in document.tables[:3]:
        try:
            name = str(table.style.name or "")
        except Exception:  # noqa: BLE001 - стиль мог не читаться
            continue
        if "grid" in name.lower() or "сетк" in name.lower():
            found["grid"] = True
            break
    for table in document.tables[:3]:
        if not table.rows:
            continue
        for cell in table.rows[0].cells:
            code = _shd_fill(cell)
            if code:
                found["fill"] = code
                return found
    return found


def _shd_fill(cell: Any) -> str:
    """Цвет заливки ячейки из её свойств, иначе пусто."""
    try:
        from docx.oxml.ns import qn

        tc_pr = cell._tc.tcPr
        if tc_pr is None:
            return ""
        shd = tc_pr.find(qn("w:shd"))
        if shd is None:
            return ""
        code = str(shd.get(qn("w:fill")) or "").upper().lstrip("#")
        return code if len(code) == 6 and code != "AUTO" else ""
    except Exception:  # noqa: BLE001 - свойства ячейки могли не читаться
        return ""


def _docx_frame(document: Any) -> dict[str, Any]:
    """Текст шапки и подвала страницы из колонтитулов образца."""
    found: dict[str, Any] = {}
    try:
        head = " ".join(
            paragraph.text.strip()
            for paragraph in document.sections[0].header.paragraphs
            if paragraph.text.strip()
        )
        foot = " ".join(
            paragraph.text.strip()
            for paragraph in document.sections[0].footer.paragraphs
            if paragraph.text.strip()
        )
    except Exception:  # noqa: BLE001 - колонтитулы могли не читаться
        return found
    if head:
        found["header_text"] = head[:120]
    if foot:
        found["footer_text"] = foot[:120]
    return found


def _docx_page(document: Any) -> str:
    """Формат страницы образца: A4, A3 или точный размер."""
    POINTS_PER_MM = 72.0 / 25.4
    for section in document.sections:
        try:
            width = float(section.page_width.pt)
            height = float(section.page_height.pt)
        except Exception:  # noqa: BLE001 - размер страницы мог не читаться
            continue
        mm_width = round(width / POINTS_PER_MM)
        mm_height = round(height / POINTS_PER_MM)
        for name, (paper_w, paper_h) in PAPER_SIZES.items():
            if abs(width - paper_w) <= 5 and abs(height - paper_h) <= 5:
                return f"{name} {mm_width}×{mm_height} мм"
        return f"{mm_width}×{mm_height} мм"
    return ""


def _docx_font(document: Any) -> tuple[str, float | None]:
    """Шрифт образца: стиль Normal, иначе непосредственный текст абзацев.

    Уровень текста важнее произвольного стиля из шаблона: иначе программа
    берёт шрифт служебного стиля вместо настоящего шрифта документа.
    """
    normal = None
    try:
        normal = document.styles["Normal"]
    except Exception:  # noqa: BLE001 - в образце может не быть стиля Normal
        normal = None
    if normal is not None and (normal.font.name or normal.font.size is not None):
        return normal.font.name or "", (
            normal.font.size.pt if normal.font.size is not None else None
        )
    runs_font = ""
    runs_size = None
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            if run.font.name:
                runs_font = run.font.name
                if run.font.size:
                    runs_size = run.font.size.pt
                break
        if runs_font:
            break
    if runs_font:
        return runs_font, runs_size
    for style in document.styles:
        name = getattr(getattr(style, "font", None), "name", None)
        if name:
            return name, (
                style.font.size.pt if style.font.size is not None else None
            )
    return "", None


def _docx_margins(document: Any) -> int | None:
    for section in document.sections:
        values = [section.left_margin, section.right_margin]
        millimetres = [round(value.mm) for value in values if value is not None]
        if millimetres:
            margin = max(millimetres)
            return margin if 5 <= margin <= 50 else None
    return None


def _docx_align(document: Any) -> str | None:
    counts: dict[str, int] = {}
    for paragraph in document.paragraphs:
        if not paragraph.text.strip():
            continue
        name = _align_name(paragraph.alignment)
        if name:
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda item: item[1])[0]


def _align_name(alignment: Any) -> str | None:
    if alignment is None:
        return None
    text = str(alignment)
    for key, name in DOCX_ALIGN_NAMES.items():
        if text.startswith(key):
            return name
    return None


def _docx_spacing(document: Any, base_size: float) -> float | None:
    values: dict[Any, int] = {}
    for paragraph in document.paragraphs:
        value = paragraph.paragraph_format.line_spacing
        if value is not None:
            values[value] = values.get(value, 0) + 1
    if not values:
        return None
    best = max(values.items(), key=lambda item: item[1])[0]
    if hasattr(best, "pt"):
        spacing = best.pt / max(base_size, 1) / 1.15
    else:
        spacing = float(best)
    spacing = round(spacing, 2)
    return spacing if 1.0 <= spacing <= 3.0 else None


def _read_pdf(path: Path) -> dict[str, Any]:
    """Размер страницы, приблизительные поля, шрифт и размер из PDF."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    found: dict[str, Any] = {}
    margin = _pdf_margins(reader)
    if margin:
        found["margin_mm"] = margin
    page = _pdf_page(reader)
    if page:
        found["page"] = page
    font_name, size = _pdf_font(reader)
    if font_name:
        found["font_name"] = font_name
    if size:
        found["size"] = int(round(size))
    if font_name or size:
        found["limited"] = False
    return found


def _pdf_font(reader: Any) -> tuple[str, float | None]:
    """Самый частый шрифт документа по встроенным описаниям страниц."""
    names: dict[str, int] = {}
    sizes: dict[float, int] = {}
    for page in reader.pages[:3]:
        def visitor(text: str, cm: Any, tm: Any, font_dict: Any,
                    font_size: Any, store=(names, sizes)) -> None:
            families = store[0]
            points = store[1]
            if not (text or "").strip():
                return
            raw = str((font_dict or {}).get("/BaseFont") or "")
            name = raw.split("+")[-1].lstrip("/").strip()
            if name and name not in ("", "Type0"):
                families[name] = families.get(name, 0) + 1
            try:
                value = round(float(font_size or 0), 1)
            except (TypeError, ValueError):
                value = 0.0
            if 6 <= value <= 48:
                points[value] = points.get(value, 0) + 1

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:  # noqa: BLE001 - страница может не читаться
            continue
    if not names:
        return "", None
    best_name = max(names.items(), key=lambda item: item[1])[0]
    best_size = max(sizes.items(), key=lambda item: item[1])[0] if sizes else None
    return best_name, best_size


def _pdf_page(reader: Any) -> str:
    try:
        page = reader.pages[0]
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
    except Exception:  # noqa: BLE001 - PDF без корректного MediaBox
        return ""
    mm_width = round(width / POINTS_PER_MM)
    mm_height = round(height / POINTS_PER_MM)
    for name, (paper_w, paper_h) in PAPER_SIZES.items():
        if abs(width - paper_w) <= 5 and abs(height - paper_h) <= 5:
            return f"{name} {mm_width}×{mm_height} мм"
    return f"{mm_width}×{mm_height} мм"


def _pdf_margins(reader: Any) -> int | None:
    """Боковые поля в мм: самая левая и самая правая позиции текста первых страниц.

    Текст в PDF начинается на несколько пунктов правее поля: у фрейма reportlab
    внутренний отступ 6 пунктов, у знаков — боковой вынос. Эту поправку вычитаем,
    поэтому поля документа читаются с точностью до миллиметра.
    """
    sides: list[float] = []
    for page in reader.pages[:3]:
        try:
            box_left = float(page.mediabox.left)
            box_right = float(page.mediabox.right)
        except Exception:  # noqa: BLE001 - страница без MediaBox
            continue
        positions: list[tuple[float, float]] = []

        def visitor(text: str, cm: Any, tm: Any, font_dict: Any, font_size: Any) -> None:
            stripped = text.strip()
            if not stripped:
                return
            x = float(tm[4]) + float(cm[4])
            span = max(float(font_size or 10) * 0.5, 4.0) * max(len(stripped), 1)
            positions.append((x, x + span))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:  # noqa: BLE001 - страница может не читаться
            continue
        if not positions:
            continue
        sides.append(min(item[0] for item in positions) - box_left - FRAME_PADDING_PT)
        sides.append(box_right - max(item[1] for item in positions) - FRAME_PADDING_PT)
    if not sides:
        return None
    counts: dict[int, int] = {}
    for value in sides:
        millimetres = round(value / POINTS_PER_MM)
        counts[millimetres] = counts.get(millimetres, 0) + 1
    margin = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
    return margin if 5 <= margin <= 50 else None


TOOLS = (
    {
        "name": "doc_style_learn",
        "description": (
            "Запоминает оформление документов по образцу. Пример: «оформляй "
            "документы как этот файл» с прикреплённым образцом DOCX или PDF."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу образца DOCX или PDF",
                },
                "note": {
                    "type": "string",
                    "description": "Уточнение пользователя, например «поля 15 мм»",
                },
            },
            "required": ["path"],
        },
        "handler": learn_style,
        "dangerous": False,
        "read_only": False,
    },
)