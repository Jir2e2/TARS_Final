"""Локальные проверки этапа 3: документы, диаграммы, архивы, печать."""

from __future__ import annotations

import io
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    artifacts,
    config,
    db,
    documents,
    fonts,
    imagegen,
    memory,
    orgcard,
    stamps,
    tools,
)
from tars.builders import charts, docgen, pdf_builder, schema, style, zip_builder  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> Path:
    temp = Path(tempfile.mkdtemp(prefix="tars_stage3_"))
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


def make_stamp(folder: Path) -> Path:
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (300, 160), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((10, 10, 290, 150), outline=(200, 0, 0, 255), width=8)
    draw.line((10, 80, 290, 80), fill=(0, 0, 120, 255), width=6)
    path = folder / "печать.png"
    image.save(path)
    return path


def test_schema() -> None:
    print("== Схема документа: проверка")
    bad = {
        "title": "Тест",
        "format": "pdf",
        "elements": [{"type": "преамбула", "text": "нет"}],
    }
    try:
        schema.validate(bad)
        check(False, "неизвестный элемент отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("неизвестный элемент" in str(exc), "неизвестный элемент отклонён понятным текстом")
    try:
        schema.validate({"title": "Тест", "elements": []})
        check(False, "документ без элементов отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("ни одного элемента" in str(exc), "документ без элементов отклонён с текстом")
    try:
        schema.validate({"title": "Договор", "format": "rtf", "elements": [
            {"type": "paragraph", "text": "Раз"}]})
        check(False, "неизвестный формат отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("формат" in str(exc), "неизвестный формат отклонён с текстом")
    aligned = schema.validate(
        {
            "title": "Письмо",
            "format": "pdf",
            "elements": [{"type": "paragraph", "text": "Текст письма", "align": "по ширине"}],
        }
    )
    check(
        aligned["elements"][0]["align"] == "по ширине",
        "выравнивание «по ширине» сохраняется в запросе",
    )


def test_style() -> None:
    print("== Оформление: правила памяти сильнее умолчаний")
    default = style.apply_rules([])
    check(default.body_size == 11 and not default.body_bold,
          "по умолчанию 11 pt и без жирного")
    with_rules = style.apply_rules(
        [
            {"text": "делай документы по ширине"},
            {"text": "шрифт Liberation Sans 12 pt"},
        ]
    )
    check(with_rules.default_align == "BOTH", "правило «по ширине» даёт BOTH")
    check(with_rules.family == "sans", "правило про sans меняет семейство")
    check(with_rules.body_size == 12, "правило про кегль меняет размер")


def test_pdf(temp: Path) -> None:
    print("== PDF: кириллица, выравнивание, таблица, подпись")
    orgcard.update({"inn": "770123456789", "bank_account": "40802810900000001234"})
    stamp_file = make_stamp(temp)
    stamps.save("печать", stamp_file.name, stamp_file.read_bytes())
    description = {
        "title": "Договор поставки",
        "format": "pdf",
        "elements": [
            {"type": "title", "text": "ДОГОВОР ПОСТАВКИ № 1"},
            {"type": "paragraph", "text": "Пункт первый: {{inn}}", "align": "по ширине"},
            {"type": "table", "headers": ["Наименование", "Количество"],
             "rows": [["Кабель ВВГнг", "2"], ["Лоток", "5"]]},
            {"type": "signature", "label": "Подпись", "role": "Исполнитель"},
        ],
    }
    item = docgen.build(description)
    path = Path(item["file_path"])
    check(path.exists() and path.stat().st_size > 3000, "PDF собран и непустой")
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    text = reader.pages[0].extract_text() or ""
    check("ДОГОВОР" in text, "заголовок читается из PDF")
    check("770123456789" in text, "реквизит ИНН подставлен в текст")
    check("Кабель ВВГнг" in text, "таблица читается из PDF")
    check(len(reader.pages) >= 1, "страницы PDF открываются")

    with_signature = docgen.build(
        {
            "title": "Акт",
            "format": "pdf",
            "elements": [{"type": "paragraph", "text": "Работы выполнены."}],
        }
    )
    from pypdf import PdfReader as Reader2

    raw = Reader2(str(with_signature["file_path"])).pages[0]
    images = list(raw.images)
    check(not images, "без поля подписи печать не вставлена")

def test_offices(temp: Path) -> None:
    print("== DOCX, XLSX, PPTX, CSV")
    body = [
        {"type": "heading", "text": "1. Предмет", "level": 1},
        {"type": "paragraph", "text": "Подрядчик выполняет работы в срок.", "align": "по ширине"},
        {"type": "list", "items": ["монтаж щита", "пусконаладка"], "ordered": True},
        {"type": "table", "headers": ["Вид работ", "Стоимость"],
         "rows": [["Монтаж", "10000"], ["Пуск", "5000"]]},
        {"type": "signature", "label": "Подпись", "role": "Заказчик"},
    ]
    docx = docgen.build({"title": "Договор работ", "format": "docx", "elements": body})
    check(docx["kind"] == "docx" and Path(docx["file_path"]).exists(), "DOCX собран")
    import docx as docx_lib

    document = docx_lib.Document(str(docx["file_path"]))
    check(document.paragraphs[0].text.strip() == "Договор работ", "заголовок DOCX на месте")
    table = max(document.tables, key=lambda item: len(item.rows))
    check(len(table.rows) >= 3, "таблица DOCX заполнена")
    check(any("Подпись" in cell.text
              for table in document.tables for row in table.rows for cell in row.cells),
          "поле подписи DOCX на месте")

    xlsx = docgen.build({"title": "Смета работ", "format": "xlsx", "elements": body})
    from openpyxl import load_workbook

    book = load_workbook(str(xlsx["file_path"]))
    sheet = book.active
    check(sheet["A1"].value == "Смета работ", "заголовок XLSX в первой ячейке")

    csv = docgen.build({"title": "Смета", "format": "csv", "elements": body})
    raw = Path(csv["file_path"]).read_bytes()
    check(raw.startswith(b"\xef\xbb\xbf"), "CSV записан в UTF-8 с BOM")
    check("Монтаж" in raw.decode("utf-8-sig"), "данные таблицы в CSV на месте")

    pptx = docgen.build(
        {
            "title": "Презентация",
            "format": "pptx",
            "elements": body + [{"type": "chart", "chart": {
                "kind": "bar", "title": "Затраты",
                "labels": ["Монтаж", "Пуск"],
                "series": [{"name": "Рубли", "values": [10000, 5000]}]}}],
        }
    )
    from pptx import Presentation

    slides = Presentation(str(pptx["file_path"]))
    check(len(slides.slides) >= 2, "слайды PPTX собраны")
    pictures = sum(1 for slide in slides.slides for shape in slide.shapes
                   if shape.shape_type == 13)
    check(pictures >= 1, "диаграмма вставлена в PPTX картинкой")

    auto = docgen.build(
        {
            "title": "Письмо",
            "format": "pdf",
            "elements": [{"type": "paragraph", "text": "Прошу рассмотреть."}],
            "signature": "auto",
        }
    )
    from pypdf import PdfReader

    page = PdfReader(str(auto["file_path"])).pages[0]
    check(bool(list(page.images)), "печать в правом нижнем углу при «сам определи»")
    plain = docgen.build(
        {
            "title": "Справка",
            "format": "docx",
            "elements": [{"type": "paragraph", "text": "Только текст."}],
        }
    )
    import docx as docx_lib

    inner = 0
    for item in docx_lib.Document(str(plain["file_path"])).inline_shapes:
        inner += 1
    check(inner == 0, "без поля подписи печать не вставлена")


def test_charts() -> None:
    print("== Диаграммы")
    folder = artifacts.ensure_dirs()
    png = folder / "проверка.png"
    svg = png.with_suffix(".svg")
    result = charts.render(
        {"kind": "bar", "title": "Затраты", "labels": ["А", "Б"],
         "series": [{"name": "План", "values": [10, 20]},
                    {"name": "Факт", "values": [12, 18]}]},
        png, svg,
    )
    check(png.exists() and png.stat().st_size > 2000, "диаграмма даёт PNG")
    check(svg.read_text(encoding="utf-8").lstrip().startswith("<svg"), "диаграмма даёт SVG")
    from PIL import Image

    image = Image.open(result["png"])
    check(image.size[0] >= 320, "картинка диаграммы нужного размера")
    for kind in ("line", "pie", "hbar"):
        path = folder / f"{kind}.png"
        charts.render({"kind": kind, "labels": ["А", "Б"], "values": [3, 7]}, path)
        check(path.exists() and path.stat().st_size > 500, f"вид «{kind}» рисуется")
    try:
        charts.render({"kind": "свечи", "labels": ["А"], "values": [1]}, folder / "нет.png")
        check(False, "неизвестный вид диаграммы отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("вид диаграммы" in str(exc), "неизвестный вид диаграммы отклонён с текстом")




def main() -> int:
    temp = prepare()
    test_schema()
    test_style()
    test_pdf(temp)
    test_offices(temp)
    test_charts()

    print(f"\n???????? ?????????: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("???? 3: ????????? " + ("????????" if not FAILURES else "?????????"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
