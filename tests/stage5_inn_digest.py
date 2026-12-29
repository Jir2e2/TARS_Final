"""Локальные проверки этапа 5: ИНН из сообщения, выжимка вложений, реквизиты в промпте."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    agent,
    attachments,
    config,
    db,
    knowledge,
    memory,
    orgcard,
)

FAILURES: list[str] = []

INN_TEXT = "ИП Иванов, ИНН 7701234567, ОГРНИП 315774600000000, Москва"
INN_12_TEXT = "инн: 770123456712"


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> Path:
    temp = Path(tempfile.mkdtemp(prefix="tars_inn_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    knowledge.ensure_index()
    orgcard.ensure_table()
    return temp


def test_extract_inn() -> None:
    print("== ИНН из свободного текста")
    check(memory.extract_inn(INN_TEXT) == "7701234567",
          "ИНН из 10 цифр найден в фразе «ИНН 7701234567»")
    check(memory.extract_inn(INN_12_TEXT) == "770123456712",
          "ИНН из 12 цифр найден в «инн: 770123456712»")
    check(memory.extract_inn("ИНН 77012345671") == "",
          "число не из 10 и не из 12 цифр ИННом не считается")
    check(memory.extract_inn("Реквизитов нет") == "",
          "без ИНН возвращается пустая строка")
    check(memory.extract_inn("ОГРНИП 315774600000000") == "",
          "ОГРНИП за ИНН не принимается")
    check(memory.extract_inn("Адрес: Москва. ИНН 7701234567. Счёт 40802810000000000000")
          == "7701234567", "первый ИНН текста найден")


def test_attachment_note(temp: Path) -> None:
    print("== Выжимка вложенного документа")
    added: list[tuple[str, int]] = []
    real_add_file = knowledge.add_file

    def fake_add_file(filename, data, entity_type="", entity_id=None, title="", mime=""):
        added.append((str(filename), len(data)))
        return {"chars": len(data), "title": "документ", "file_path": ""}

    knowledge.add_file = fake_add_file  # type: ignore[assignment]
    try:
        source = temp / "реквизиты.txt"
        source.write_text(
            "Карточка контрагента\n"
            "Наименование: ИП Иванов\n"
            "ИНН 7701234567\n"
            "ОГРНИП 315774600000000\n"
            "Адрес: Москва, улица Ленина, дом 1\n",
            encoding="utf-8",
        )
        result = attachments.prepare(7, [str(source)])
    finally:
        knowledge.add_file = real_add_file  # type: ignore[assignment]
    note = "\n".join(result.notes)
    print("   примечание: " + note.replace("\n", " | "))
    check(bool(added), "документ по-прежнему уходит в базу знаний")
    check("символов:" in note and "файл на диске:" in note,
          "примечание сохраняет прежний вид: символы и путь")
    check("полный текст документа:" in note,
          "модель видит весь текст документа")
    check("ИНН 7701234567" in note,
          "модель видит ИНН в полном тексте")
    check("обрезана" not in note,
          "примечание не обрезает текст")
    check("ИНН 7701234567" in result.text("что в файле?"),
          "ИНН доезжает до текста сообщения модели")


def test_orgcard_prompt() -> None:
    print("== Реквизиты карточки в системном промпте")
    empty_card = db.fetch_one("SELECT * FROM org_requisites WHERE id = 1")
    prompt_empty = memory.build_system_prompt(None, "do")
    check("Реквизиты организации (карточка)" not in prompt_empty,
          "без данных в карточке блока реквизитов в промпте нет")
    check(memory.ORGCARD_RULE in prompt_empty,
          "правило «данные сообщения важнее карточки» в промпте есть")

    db.execute(
        "INSERT OR REPLACE INTO org_requisites (id, inn, ogrnip, address, phone, email) "
        "VALUES (1, ?, ?, ?, ?, ?)",
        ("7701234567", "315774600000000", "Москва, улица Ленина, дом 1",
         "+7 495 123-45-67", "ip@example.ru"),
    )
    check((empty_card is None) and (orgcard.get()["inn"] == "7701234567"),
          "строка реквизитов легла в org_requisites")
    prompt = memory.build_system_prompt(None, "do")
    check("Реквизиты организации (карточка):" in prompt,
          "блок реквизитов появился в промпте")
    for value in ("7701234567", "315774600000000", "ip@example.ru"):
        check(value in prompt, f"в промпте виден реквизит {value}")
    check("Расчётный счёт" not in prompt,
          "пустые поля карточки в промпт не попадают")


def test_agent_load() -> None:
    print("== ИНН из сообщения в текст хода")
    db.execute(
        "INSERT INTO chats (id, title, mode) VALUES (5, 'Проверка ИНН', 'do')"
    )
    sent: list[dict] = []

    session = agent.AgentSession(5, sent.append)
    session.load("Договор с ИП Иванов, ИНН 7801234567, оформи акт")
    saved = db.fetch_all("SELECT role, content FROM messages WHERE chat_id = 5")
    user_rows = [row for row in saved if row["role"] == "user"]
    text = user_rows[-1]["content"] or ""
    check("Уточнение из сообщения: ИНН 7801234567." in text,
          "модель получает ИНН из сообщения отдельной строкой")
    check(orgcard.get()["inn"] == "7701234567",
          "ИНН из сообщения в карточку не сохраняется")
    check(orgcard.get()["address"] == "Москва, улица Ленина, дом 1",
          "адрес карточки не тронут")

    session_plain = agent.AgentSession(5, sent.append)
    session_plain.load("просто сообщение без реквизитов")
    plain = (db.fetch_all("SELECT content FROM messages WHERE chat_id = 5 "
                          "ORDER BY id DESC LIMIT 1")[0]["content"] or "")
    check("Уточнение из сообщения" not in plain,
          "без ИНН уточнение не добавляется")


def test_search_snippet() -> None:
    print("== Выжимка поиска длиннее 12 слов")
    body = (
        "Договор поставки кабеля. Исполнитель ИП Иванов, ИНН 7701234567, "
        "ОГРНИП 315774600000000. Заказчик ООО «Ромашка», ИНН 7712345678. "
        "Цена договора 1500000 рублей с налогом УСН шесть процентов. "
        "Срок поставки двадцать календарных дней после предоплаты. "
        "Поставка проходит со склада в Москве самовывозом."
    )
    knowledge.add_text("Договор кабеля", body)
    rows = knowledge.search("ИНН", 4)
    check(bool(rows), "поиск нашёл документ")
    snippet = str(rows[0].get("snippet") or "")
    print("   выжимка: " + snippet)
    check("7701234567" in snippet, "в выжимке виден ИНН целиком")
    check(len(snippet) <= knowledge.SNIPPET_MAX_CHARS + 1,
          f"выжимка не длиннее {knowledge.SNIPPET_MAX_CHARS} символов")
    check(len(snippet) > 60, "выжимка стала длиннее прежних 12 слов")
    many = knowledge.search("ИНН", 100)
    check(len(many) == len(rows),
          "предел числа результатов сохраняется")


def main() -> int:
    temp = prepare()
    test_extract_inn()
    test_attachment_note(temp)
    test_orgcard_prompt()
    test_agent_load()
    test_search_snippet()

    if FAILURES:
        for item in FAILURES:
            print(f"ПРОВАЛ: {item}")
        return 1
    print("ЭТАП 5: ИНН И РЕКВИЗИТЫ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())