"""Локальные проверки: обучение оформлению по образцу и ручное правило."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    config,
    db,
    documents,
    memory,
    orgcard,
    tools,
)
from tars.builders import docgen, style  # noqa: E402
from tars import style_learn  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВЕРКА УПАЛА: ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> Path:
    temp = Path(tempfile.mkdtemp(prefix="tars_style_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    documents.ensure_document_rule()
    orgcard.ensure_table()
    return temp


def make_sample(path: Path) -> Path:
    """Образец DOCX: Times New Roman 14, поля 25 мм, выравнивание по ширине."""
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt

    document = docx.Document()
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(14)
    for section in document.sections:
        section.left_margin = Mm(25)
        section.right_margin = Mm(25)
        section.top_margin = Mm(25)
        section.bottom_margin = Mm(25)
    for text in ("Предмет договора", "Стороны договорились о следующем"):
        paragraph = document.add_paragraph(text)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    document.save(str(path))
    return path


def pdf_text_margins(path: Path) -> tuple[float, float]:
    """Левое и правое поле PDF по позициям текста, в пунктах."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    page = reader.pages[0]
    width = float(page.mediabox.width)
    points: list[tuple[float, float]] = []

    def visitor(text, cm, tm, font_dict, font_size):
        stripped = text.strip()
        if not stripped:
            return
        x = float(tm[4]) + float(cm[4])
        span = max(float(font_size or 10) * 0.5, 4.0) * max(len(stripped), 1)
        points.append((x, x + span))

    page.extract_text(visitor_text=visitor)
    left = min(item[0] for item in points)
    right = width - max(item[1] for item in points)
    return left, right


def rules() -> list[dict]:
    return memory.list_rules(enabled_only=True)


def clear_rules() -> None:
    db.execute("DELETE FROM memory_rules")


def style_rules() -> list[dict]:
    return [item for item in rules() if item["text"].startswith("Оформление документов")]


def test_sample_rule(temp: Path) -> None:
    print("== Образец DOCX: правило и применение в DOCX и PDF")
    clear_rules()
    sample = make_sample(temp / "образец.docx")
    reply = style_learn.learn_style({"path": str(sample)})
    print(reply)
    check(len(style_rules()) == 1, "образец даёт ровно одно правило")
    text = style_rules()[0]["text"] if style_rules() else ""
    check("Times New Roman" in text and "14" in text and "25" in text,
          "в правиле образца: шрифт Times New Roman, размер 14, поля 25 мм")
    check("Times New Roman" in reply, "ответ инструмента называет шрифт")

    docx_item = docgen.build({
        "title": "Договор по образцу",
        "format": "docx",
        "elements": [{"type": "paragraph", "text": "Текст договора."}],
    }, ask="как в образце")
    import docx as docx_lib

    document = docx_lib.Document(str(docx_item["file_path"]))
    margin = document.sections[0].left_margin.mm
    check(abs(margin - 25) < 0.05,
          f"DOCX: левое поле 25 мм из правила (получено {margin:.2f})")
    run = document.paragraphs[-1].runs[0]
    check(run.font.name == "Times New Roman", "DOCX: шрифт Times New Roman из правила")
    check(run.font.size.pt == 14, "DOCX: кегль 14 из правила")

    pdf_item = docgen.build({
        "title": "Договор по образцу",
        "format": "pdf",
        "elements": [{"type": "paragraph", "text": "Текст договора."}],
    }, ask="как в образце")
    left, right = pdf_text_margins(Path(pdf_item["file_path"]))
    mm = 72.0 / 25.4
    padding = 6.0
    check(25 * mm - 2.0 <= left <= 25 * mm + padding + 1.0,
          f"PDF: левое поле 25 мм из правила (получено {left / mm:.1f} мм)")
    check(25 * mm - 2.0 <= right <= 25 * mm + padding + 1.0,
          f"PDF: правое поле 25 мм из правила (получено {right / mm:.1f} мм)")


def test_manual_rule(temp: Path) -> None:
    print("== Ручное правило: те же параметры применяются")
    clear_rules()
    memory.learn_rule(
        "Оформление: шрифт Times New Roman 12, поля 15 мм, выравнивание по ширине",
        source="chat",
    )
    applied = style.apply_rules(rules())
    check(applied.font_name == "Times New Roman", "ручное правило даёт имя шрифта")
    check(applied.margin_mm == 15, "ручное правило даёт поля 15 мм")
    check(applied.body_size == 12, "ручное правило даёт кегль 12")
    check(applied.default_align == "BOTH", "ручное правило даёт выравнивание по ширине")

    docx_item = docgen.build({
        "title": "Акт",
        "format": "docx",
        "elements": [{"type": "paragraph", "text": "Работы выполнены."}],
    }, ask="как в образце")
    import docx as docx_lib

    document = docx_lib.Document(str(docx_item["file_path"]))
    check(abs(document.sections[0].left_margin.mm - 15) < 0.05,
          "DOCX: ручное правило даёт поля 15 мм")
    run = document.paragraphs[-1].runs[0]
    check(run.font.name == "Times New Roman" and run.font.size.pt == 12,
          "DOCX: ручное правило даёт Times New Roman 12")

    pdf_item = docgen.build({
        "title": "Акт",
        "format": "pdf",
        "elements": [{"type": "paragraph", "text": "Работы выполнены."}],
    }, ask="как в образце")
    left, right = pdf_text_margins(Path(pdf_item["file_path"]))
    mm = 72.0 / 25.4
    padding = 6.0
    check(15 * mm - 2.0 <= left <= 15 * mm + padding + 1.0,
          f"PDF: ручное правило даёт левое поле 15 мм (получено {left / mm:.1f} мм)")
    check(15 * mm - 2.0 <= right <= 15 * mm + padding + 1.0,
          f"PDF: ручное правило даёт правое поле 15 мм (получено {right / mm:.1f} мм)")


def test_pdf_sample(temp: Path) -> None:
    print("== Образец PDF: поля читаются, шрифт — подсказка")
    clear_rules()
    pdf_item = docgen.build({
        "title": "Образец",
        "format": "pdf",
        "elements": [{"type": "paragraph", "text": "Текст образца для проверки полей."}],
    })
    reply = style_learn.learn_style({"path": str(pdf_item["file_path"])})
    print(reply)
    text = style_rules()[-1]["text"] if style_rules() else ""
    check("поля 20 мм" in text, f"PDF: правило узнаёт поля 20 мм (получено: {text})")
    # Шрифт теперь читается из встроенных описаний PDF: подсказка «возьмите
    # вручную» не нужна, когда программа шрифт нашла.
    check("возьмите из образца вручную" not in text,
          "PDF: шрифт прочитан, подсказка не нужна")
    check("шрифт" in text, "PDF: правило называет шрифт из файла")


def test_spacing_rule(temp: Path) -> None:
    print("== Интервал: полуторный и вручную")
    clear_rules()
    memory.learn_rule("интервал полуторный", source="chat")
    applied = style.apply_rules(rules())
    check(applied.line_spacing == 1.5, "правило «полуторный» даёт интервал 1.5")
    clear_rules()
    memory.learn_rule("межстрочный интервал 2", source="chat")
    applied = style.apply_rules(rules())
    check(applied.line_spacing == 2.0, "правило «интервал 2» даёт интервал 2.0")
    docx_item = docgen.build({
        "title": "Письмо",
        "format": "docx",
        "elements": [{"type": "paragraph", "text": "Текст письма."}],
    }, ask="как в образце")
    import docx as docx_lib

    document = docx_lib.Document(str(docx_item["file_path"]))
    check(document.paragraphs[-1].paragraph_format.line_spacing == 2.0,
          "DOCX: интервал 2.0 применён к абзацам")


def test_other_formats(temp: Path) -> None:
    print("== XLSX, PPTX и ошибка формата")
    clear_rules()
    sample = make_sample(temp / "образец2.docx")
    style_learn.learn_style({"path": str(sample)})
    body = [{"type": "paragraph", "text": "Строка таблицы."}]
    xlsx_item = docgen.build({"title": "Смета", "format": "xlsx", "elements": body},
                             ask="как в образце")
    from openpyxl import load_workbook

    book = load_workbook(str(xlsx_item["file_path"]))
    margins = book.active.page_margins
    check(abs(margins.left - 25 / 25.4) < 0.01, "XLSX: поля печати 25 мм из правила")
    pptx_item = docgen.build({"title": "Слайды", "format": "pptx", "elements": body},
                             ask="как в образце")
    from pptx import Presentation

    slides = Presentation(str(pptx_item["file_path"]))
    names = set()
    for slide in slides.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if run.font.name:
                            names.add(run.font.name)
    check("Times New Roman" in names, f"PPTX: шрифт Times New Roman из правила ({names})")
    other = temp / "образец.txt"
    other.write_text("не образец", encoding="utf-8")
    try:
        style_learn.learn_style({"path": str(other)})
        check(False, "неподдерживаемый формат отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("DOCX или PDF" in str(exc), "неподдерживаемый формат отклонён понятным текстом")


def test_registry(temp: Path) -> None:
    print("== Реестр инструментов и промпт")
    del temp
    tool = tools.REGISTRY.get("doc_style_learn")
    check(tool is not None, "инструмент doc_style_learn зарегистрирован")
    if tool is not None:
        check(tool.schema()["function"]["name"] == "doc_style_learn",
              "схема инструмента называет doc_style_learn")
        check("оформляй" in tool.description, "описание инструмента на русском с примером")
        check(tool.read_only is False, "инструмент меняет память и потому не read_only")
    prompt = memory.build_system_prompt(None, "do")
    check("doc_style_learn" in prompt, "системный промпт учит вызывать doc_style_learn")


def test_backward(temp: Path) -> None:
    print("== Совместимость: правила без полей ведут себя как раньше")
    del temp
    default = style.apply_rules([])
    check(default.margin_mm == 20 and default.line_spacing == 1.15,
          "умолчания: поля 20 мм, интервал 1.15")
    check(default.font_name == "" and default.body_size == 11,
          "умолчания: без имени шрифта, кегль 11")
    with_rules = style.apply_rules([
        {"text": "делай документы по ширине"},
        {"text": "шрифт Liberation Sans 12 pt"},
    ])
    check(with_rules.default_align == "BOTH", "старое правило «по ширине» даёт BOTH")
    check(with_rules.family == "sans", "старое правило про sans меняет семейство")
    check(with_rules.body_size == 12, "старое правило про кегль меняет размер")
    check(with_rules.margin_mm == 20 and with_rules.line_spacing == 1.15,
          "правила без полей не трогают поля и интервал")


def main() -> int:
    temp = prepare()
    test_sample_rule(temp)
    test_manual_rule(temp)
    test_pdf_sample(temp)
    test_spacing_rule(temp)
    test_other_formats(temp)
    test_registry(temp)
    test_backward(temp)
    print(f"\nПровалов: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("Оформление по образцу: " + ("готово" if not FAILURES else "есть провалы"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())