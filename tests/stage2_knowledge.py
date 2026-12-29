"""Локальные проверки этапа 2: OCR-черновик, склейка страниц, вложения, поиск."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    config,
    db,
    documents,
    knowledge,
    orgcard,
    stamps,
    staff,
    tools,
    vision,
)

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> Path:
    """Поднимает временную базу и папки данных для проверок."""
    temp = Path(tempfile.mkdtemp(prefix="tars_stage2_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    documents.ensure_document_rule()
    knowledge.ensure_index()
    orgcard.ensure_table()
    return temp


def make_image(text: str, name: str, folder: Path) -> Path:
    """Рисует картинку с текстом шрифтом по умолчанию."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (420, 140), "white")
    draw = ImageDraw.Draw(image)
    draw.text((10, 20), text, fill="black")
    draw.text((10, 60), "Иванов Иван Иванович", fill="black")
    draw.text((10, 100), "4510 123456", fill="black")
    path = folder / name
    image.save(path)
    return path


def make_stamp(folder: Path) -> Path:
    """Прозрачный PNG с красным кругом: печать организации."""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((10, 10, 190, 190), outline=(200, 0, 0, 255), width=6)
    path = folder / "печать.png"
    image.save(path)
    return path


def stub_answer(prompt: str, pages: list[dict]) -> str:
    """Ответ модели виду: JSON с полями паспорта."""
    del prompt
    names = ",".join(page["name"] for page in pages)
    return (
        "```json\n"
        '{"doc_type": "Паспорт РФ", "full_name": "Иванов Иван Иванович", '
        '"birth_date": "12.03.1985", "passport_series": "4510", '
        '"passport_number": "123456", "passport_issued_by": "ОВД Москвы", '
        '"passport_issued_at": "15.04.2010", "passport_code": "123-456", '
        '"passport_code_plain": "123456", "gender": "муж"}\n'
        "```\n"
        f"Страниц: {len(pages)} ({names})"
    )


def test_readers() -> None:
    print("== База знаний: форматы документов закупок")
    folder = prepare()
    rtf = folder / "Печатная форма.rtf"
    rtf.write_bytes(
        "{\\rtf1\\ansi\\ansicpg1251{\\fonttbl}\\f0 \\'cf\\'e5\\'f7\\'e0\\'f2\\'fc "
        "\\'f1\\'f2\\'f0\\'ee\\'ea\\'e0\\par Заявка на участие: лот 1.\\par}"
        .encode("cp1251")
    )
    text = knowledge.extract_text(rtf)
    check("печать" in text.lower() and "Заявка на участие" in text,
          "RTF читается: служебные команды убраны, hex-коды раскрыты")

    xml = folder / "извещение.xml"
    xml.write_text(
        "<?xml version='1.0' encoding='utf-8'?><root><p>Извещение о закупке "
        "№97278795</p></root>", encoding="utf-8")
    text = knowledge.extract_text(xml)
    check("Извещение о закупке №97278795" in text, "XML читается без тегов")

    html = folder / "описание.html"
    html.write_text(
        "<html><body><h1>Техническое задание</h1><p>Автовышка при монтаже "
        "выше 12 м.</p></body></html>", encoding="utf-8")
    text = knowledge.extract_text(html)
    check("Автовышка при монтаже выше 12 м." in text, "HTML читается без тегов")

    doc = folder / "Печатная форма: Запрос цен (ред. 1).doc"
    doc.write_bytes(
        "Печатная форма: запрос цен. Срок приёма заявок до 20 числа. "
        "Требования к участникам: опыт работ не менее двух лет. "
        "Обеспечение заявки 5000 рублей.".encode("utf-16-le"))
    text = knowledge.extract_text(doc)
    check("запрос цен" in text.lower() and "20 числа" in text,
          "старый DOC читается выжимкой цитируемого текста")


def main() -> int:
    temp = prepare()

    test_readers()

    print("== База знаний: поиск по короткому слову")
    knowledge.add_text(
        "Кабель ВВГнг",
        "Кабель ВВГнг 3х2,5 применяется для проводки в помещениях.",
        entity_type="org",
    )
    knowledge.add_text(
        "Договор поставки",
        "Поставщик обязуется поставить кабельные лотки до 1 числа.",
        entity_type="tender",
        entity_id=0,
    )
    short = knowledge.search("каб", 5)
    check(bool(short), "слово «каб» находит «кабель»")
    full = knowledge.search("кабель", 5)
    check(
        any(item["title"] == "Кабель ВВГнг" for item in full),
        "слово «кабель» тоже находит документ",
    )
    empty = knowledge.search("абракадабра", 5)
    check(empty == [], "несуществующее слово не находит документов")
    tool_out = tools.REGISTRY.execute("knowledge_search", {"query": "каб"}).output
    check("Кабель ВВГнг" in tool_out, "инструмент knowledge_search возвращает выжимку")

    print("== Организация: реквизиты")
    saved = orgcard.update({"inn": "770123456789", "bank_account": "40802810900000001234"})
    check(saved["inn"] == "770123456789", "org_update сохраняет ИНН")
    org_tool = tools.REGISTRY.execute("org_get", {}).output
    check("770123456789" in org_tool, "инструмент org_get показывает реквизиты")

    print("== Сотрудники: карточка, вложение, удаление")
    card = staff.add_employee(
        {
            "full_name": "Иванов Иван Иванович",
            "position": "Электрик",
            "passport_series": "4510",
            "passport_number": "123456",
            "birth_date": "12.03.1985",
        }
    )
    employee_id = card["employee"]["id"]
    check(employee_id > 0, "employee_add создаёт карточку")
    picture = make_image("ПАСПОРТ РФ", "паспорт_Иванов_4510.jpg", temp)
    data = picture.read_bytes()
    file_path = documents.save_upload(
        config.DATA_DIR / "staff_docs", "Иванов_удостоверение.jpg", data
    )
    attached = staff.attach_doc(
        "Иванов", str(file_path), doc_type="удостоверение",
        issued_at="01.02.2024", expires_at="01.02.2027",
    )
    doc_id = attached["doc_id"]
    docs = staff.get_employee(employee_id)["docs"]
    check(len(docs) == 1 and docs[0]["expires_at"] == "01.02.2027", "вложение прикреплено")
    staff.delete_doc(doc_id)
    check(staff.get_employee(employee_id)["docs"] == [], "вложение удалено")
    updated = staff.update_employee(employee_id, {"position": "Старший электрик"})
    check(updated["employee"]["position"] == "Старший электрик", "employee_update меняет поле")
    resolved = staff.resolve("Иванов Иван Иванович")
    check(resolved["id"] == employee_id, "сотрудник находится по ФИО")

    print("== Печать и подпись")
    stamp_file = make_stamp(temp)
    saved = stamps.save("печать", stamp_file.name, stamp_file.read_bytes())
    check(saved["kind"] == "stamp", "печать сохранена в Data/stamps")
    state = stamps.state()
    check(state["stamp"] is not None and state["signature"] is None, "stamps_state различает виды")
    light = stamps.preview_bytes("stamp", "light")
    dark = stamps.preview_bytes("stamp", "dark")
    check(light.startswith(b"\x89PNG"), "превью на светлом фоне — PNG")
    check(dark.startswith(b"\x89PNG") and light != dark, "превью на тёмном фоне другое")
    opaque = temp / "белый.png"
    from PIL import Image

    Image.new("RGBA", (60, 60), (255, 255, 255, 255)).save(opaque)
    try:
        stamps.save("подпись", opaque.name, opaque.read_bytes())
        check(False, "файл без прозрачности отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("фона" in str(exc), "пустой файл отклонён с понятным текстом")

    print("== Распознавание: черновик и склейка страниц")
    groups = vision.page_groups(
        [
            "паспорт_Иванов_4510.jpg",
            "паспорт_Иванов_4510_2.jpg",
            "паспорт_Иванов_4510_стр3.jpg",
            "договор_1.pdf",
            "договор_2.pdf",
        ]
    )
    check(len(groups) == 3, "страницы одного документа склеиваются, разные — нет")
    check(len(groups[0]) == 3, "три страницы паспорта собраны в один документ")
    check(len(groups[1]) == 1 and len(groups[2]) == 1, "разные договоры не склеиваются")

    real_ask = vision.ask_model
    calls: list[int] = []

    def counting_ask(provider, model, prompt, pages):
        calls.append(len(pages))
        return stub_answer(prompt, pages)

    vision.ask_model = counting_ask
    vision.pick_vision_model = lambda: ({"base_url": "https://routerai.ru"}, "test/vision")
    try:
        page_one = {"name": "паспорт_Иванов_4510.jpg", "data": data, "mime": "image/jpeg"}
        page_two = {"name": "паспорт_Иванов_4510_2.jpg", "data": data, "mime": "image/jpeg"}
        result = vision.recognize([page_one, page_two], "passport")
        check(len(calls) == 1, "страницы ушли одним запросом")
        draft = result["draft"]
        check(draft["passport_series"] == "4510", "в черновике серия паспорта")
        check(draft["passport_code"] == "123-456", "код подразделения с дефисом")
        check(draft["passport_code_plain"] == "123456", "код подразделения без дефиса")
        check(draft["full_name"] == "Иванов Иван Иванович", "в черновике ФИО")
        check(result["model"] == "test/vision", "указана модель распознавания")
        check(result["pages"] == ["паспорт_Иванов_4510.jpg", "паспорт_Иванов_4510_2.jpg"],
              "в ответе перечислены страницы")
        fallback = vision.parse_draft(
            "ФИО: Петров Пётр Петрович\nСерия: 4511\nНомер: 654321\nКем выдан: ОВД Твери",
            "passport",
        )
        check(fallback.get("passport_series") == "4511", "ответ без JSON разобран по строкам")
    finally:
        vision.ask_model = real_ask

    print("== Ограничение размера файла")
    try:
        documents.check_upload(b"x" * (51 * 1024 * 1024), "большой.pdf")
        check(False, "файл больше 50 МБ отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("50 МБ" in str(exc), "файл больше 50 МБ отклонён с понятным текстом")

    print("== Реестр инструментов")
    names = {tool.name: tool for tool in tools.REGISTRY.list()}
    expected = {
        "knowledge_search", "knowledge_add_doc", "org_get", "org_update",
        "employee_add", "employee_update", "employee_attach", "employee_list",
        "employee_doc_delete", "stamps_state",
    }
    check(expected <= set(names), "все инструменты этапа 2 в реестре")
    check(names["knowledge_search"].read_only, "поиск только читает")
    check(not names["employee_add"].read_only, "добавление сотрудника помечено как запись")
    denied = tools.REGISTRY.execute("employee_add", {"full_name": "Тест"}, mode="advise")
    check(denied.status == "denied", "режим «Советуй» не пускает запись")
    deleted = tools.REGISTRY.execute("employee_doc_delete", {"doc_id": 1}, mode="do")
    check(deleted.status != "pending_confirmation", "удаление вложения без подтверждения")

    print("== Правило про документы в памяти")
    check(
        any("разрешены" in rule["text"] for rule in db.fetch_all("SELECT text FROM memory_rules")),
        "правило про документы создано при первом запуске",
    )
    check(documents.ensure_document_rule() is None, "правило не дублируется")

    db.reset()
    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 2: ЯДРО " + ("ПРОЙДЕНО" if not FAILURES else "ПРОВАЛЕНО"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
