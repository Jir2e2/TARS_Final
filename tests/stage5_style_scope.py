"""Локальные проверки: область правила оформления, целостность таблиц, шаблоны."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    config,
    db,
    memory,
    orgcard,
    templates,
)
from tars.builders import docgen, schema  # noqa: E402

FAILURES: list[str] = []

RULE = (
    "Оформление документов: шрифт Liberation Sans, размер 14 pt, поля 15 мм, "
    "выравнивание по ширине"
)
PLAIN_ASK = "сделай договор поставки кабеля"
POSITIONS = [
    ["Кабель ВВГнг-LS 3x2,5", "100 м", "25000"],
    ["Лоток монтажный", "5", "12500"],
]
WITH_LABELS = [
    ["Наименование", "Количество"],
    ["Кабель ВВГнг", "2"],
    ["Лоток", "5"],
]


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> None:
    temp = Path(tempfile.mkdtemp(prefix="tars_style_scope_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    orgcard.ensure_table()


def seed_setting(key: str, value: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
    )


def test_style_scope() -> None:
    print("== Правило оформления: только по просьбе")
    memory.learn_rule(RULE, source="chat")
    check(bool(memory.list_rules(enabled_only=True)), "правило из образца лежит в памяти")

    sample = docgen.style_for(7, ask="сделай договор как в образце")
    check(sample.rules_applied != [] and sample.body_size == 14,
          "просьба «как в образце» применяет правило оформления")
    check(sample.margin_mm == 15, "поля образца применены по просьбе")
    for phrase in ("как в примере", "по стилю", "оформление как",
                   "используй правило оформления", "по шаблону оформления"):
        check(docgen.style_for(7, ask=f"договор {phrase}").body_size == 14,
              f"просьба «{phrase}» тоже применяет правило")

    plain = docgen.style_for(7, ask=PLAIN_ASK)
    check(plain.rules_applied == [] and plain.body_size == 11 and plain.margin_mm == 20,
          "обычная просьба собирает документ по умолчаниям")

    check(docgen.style_asked("оформи по стилю образца") is True,
          "фраза просьбы распознаётся")
    check(docgen.style_asked(PLAIN_ASK) is False, "обычная просьба правила не требует")
    check(docgen.style_all_docs() is False,
          "по умолчанию правило не идёт во все документы")

    seed_setting("style_all_docs", "1")
    check(docgen.style_all_docs() is True, "настройка включается ключом style_all_docs")
    every = docgen.style_for(7, ask=PLAIN_ASK)
    check(every.body_size == 14 and every.rules_applied != [],
          "с настройкой правило применяется к любой просьбе")
    seed_setting("style_all_docs", "0")
    check(docgen.style_for(7, ask=PLAIN_ASK).body_size == 11,
          "настройку можно выключить")

    sized = docgen.build(
        {
            "title": "Письмо",
            "format": "docx",
            "elements": [{"type": "paragraph", "text": "Текст письма.",
                          "font_size": 18}],
        }
    )
    import docx as docx_lib

    runs = docx_lib.Document(sized["file_path"]).paragraphs[-1].runs
    check(any(run.font.size and run.font.size.pt == 18 for run in runs),
          "без просьбы документ собран по схеме: кегль 18 из запроса")
    styled = docgen.build(
        {
            "title": "Письмо по образцу",
            "format": "docx",
            "elements": [{"type": "paragraph", "text": "Текст письма.",
                          "font_size": 18}],
        },
        ask="сделай письмо как в образце",
    )
    import docx as docx_lib2

    styled_runs = docx_lib2.Document(styled["file_path"]).paragraphs[-1].runs
    check(any(run.font.size and run.font.size.pt == 18 for run in styled_runs),
          "просьба про образец не ломает кегль из схемы")
    check(docgen.style_for(7, ask=PLAIN_ASK).family == "serif",
          "обычный документ остаётся в умолчальном шрифте")


def test_table_positions() -> None:
    print("== Таблица: позиции не склеиваются")
    doc = schema.validate(
        {
            "title": "Спецификация",
            "format": "pdf",
            "elements": [{"type": "table", "rows": POSITIONS}],
        }
    )
    table = doc["elements"][0]
    check(len(table["rows"]) == 2, "без headers первый ряд остаётся данными")
    check(table["rows"][0][0] == POSITIONS[0][0], "позиция не съедена как заголовок")
    check(table["headers"] == ["Столбец 1", "Столбец 2", "Столбец 3"],
          "названия столбцов стали «Столбец 1..N»")

    named = schema.validate(
        {
            "title": "Спецификация",
            "format": "pdf",
            "elements": [{"type": "table",
                          "headers": ["Наименование", "Количество", "Цена"],
                          "rows": POSITIONS}],
        }
    )
    check(named["elements"][0]["headers"][0] == "Наименование"
          and len(named["elements"][0]["rows"]) == 2,
          "заданные headers сохраняются")

    short = schema.validate(
        {
            "title": "Спецификация",
            "format": "pdf",
            "elements": [{"type": "table", "rows": WITH_LABELS}],
        }
    )
    check(short["elements"][0]["headers"] == ["Наименование", "Количество"]
          and len(short["elements"][0]["rows"]) == 2,
          "настоящий ряд заголовков по-прежнему берётся из первого ряда")

    item = docgen.build(
        {
            "title": "Спецификация кабеля",
            "format": "pdf",
            "elements": [{"type": "table", "rows": POSITIONS}],
        }
    )
    from pypdf import PdfReader

    text = PdfReader(item["file_path"]).pages[0].extract_text() or ""
    check("ВВГнг" in text and "Лоток" in text,
          "PDF показывает обе позиции, первая не стала заголовком")


def test_templates() -> None:
    print("== Шаблоны: подсказка доступных названий и свой вид")
    check(templates.template_style().rules_applied == [],
          "шаблон собирается без правил памяти: свой вид остаётся")
    db.execute(
        "INSERT INTO doc_templates (name, file_name, file_path, placeholders) "
        "VALUES (?, ?, ?, ?)",
        ("Договор аренды", "dogovor.docx", "", "[]"),
    )
    db.execute(
        "INSERT INTO doc_templates (name, file_name, file_path, placeholders) "
        "VALUES (?, ?, ?, ?)",
        ("Акт выполненных работ", "akt.docx", "", "[]"),
    )
    found = templates.find_by_name("договор аренды")
    check(found["name"] == "Договор аренды", "шаблон ищется по названию без учёта регистра")
    try:
        templates.find_by_name("Договор купли-продажи")
        check(False, "неверное название шаблона отклонено")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("Договор аренды" in str(exc) and "Акт выполненных работ" in str(exc),
              "ошибка перечисляет доступные шаблоны")


def main() -> int:
    prepare()
    test_style_scope()
    test_table_positions()
    test_templates()

    print(f"\nПровалов: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 5: ПРАВИЛО ОФОРМЛЕНИЯ И ТАБЛИЦЫ "
          + ("ПРОЙДЕНЫ" if not FAILURES else "НЕ ПРОЙДЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())