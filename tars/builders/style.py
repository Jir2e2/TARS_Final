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