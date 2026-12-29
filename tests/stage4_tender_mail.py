"""Локальные проверки закупок из писем РосТендера: разбор, дубли, вердикт, письма."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    config,
    db,
    knowledge,
    orgcard,
    rostender,
    scheduler,
    tender_mail,
    tenders,
)

FAILURES: list[str] = []

LETTER = {
    "uid": "11",
    "from": "noreply@rostender.info",
    "subject": "Новые тендеры по вашей подписке",
    "body": (
        "Обслуживание кондиционеров, Москва\n"
        "https://rostender.info/tender/92822826\n"
        "Начальная цена: 1 500 000 руб.\n"
        "Срок подачи заявок: 10.12.2026\n"
        "Мойка окон\n"
        "https://rostender.info/tender/92822827\n"
        "Цена 90000 ₽\n"
    ),
    "attachments": [
        {"filename": "tz_22826.pdf", "data": b"%PDF-1.4 fake"},
        {"filename": "smeta_22827.pdf", "data": b"%PDF-1.4 fake2"},
    ],
}


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> None:
    temp = Path(tempfile.mkdtemp(prefix="tars_letters_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    db.init_db()
    scheduler.ensure_table()
    scheduler.ensure_watch_table()


def main() -> int:
    prepare()
    letters = [LETTER]
    added: list[tuple[str, str]] = []
    sent: list[tuple[str, str, str]] = []
    pushes: list[str] = []
    analyzes: list[str] = []

    def fake_list(limit=10, unseen_only=True):
        return [{"uid": item["uid"], "from": item["from"],
                 "subject": item["subject"]} for item in letters]

    def fake_open(uid):
        for item in letters:
            if item["uid"] == uid:
                return dict(item)
        raise AssertionError("письмо не найдено")

    tender_mail.mail.list_inbox = fake_list  # type: ignore[assignment]
    tender_mail.mail.open_letter = fake_open  # type: ignore[assignment]
    tender_mail.mail.mark_seen = lambda uid: None  # type: ignore[assignment]
    scheduler.push_watch_to_chat = lambda text: pushes.append(text) or 1  # type: ignore[assignment]
    knowledge.add_file = (  # type: ignore[assignment]
        lambda filename, data, entity_type="", entity_id=None, title="", mime="":
            added.append((str(filename), str(entity_type))))

    cards = tender_mail.parse_letter(LETTER)
    check(len(cards) == 2 and cards[0]["number"] == "92822826"
          and cards[1]["number"] == "92822827",
          "письмо разобрано: две закупки с номерами")
    check(cards[0]["price"] == "1500000" and cards[0]["deadline"] == "10.12.2026",
          "цена и срок подачи вытащены из письма")

    fresh = tender_mail.collect_new()
    check(len(fresh) == 2, "новые закупки сохранены: 2")
    check(len(added) == 2,
          "вложения письма сложены в Базу Знаний к закупкам")
    check(all(item[1] == "tender" for item in added),
          "вложения привязаны к закупкам")

    again = tender_mail.collect_new()
    check(again == [], "повторный проход не создаёт дублей")
    check(len(tender_mail.list_cards()) == 2, "в списке две закупки")

    documents = [{"title": f"док {index}", "text": "требуется автовышка"
                  " и допуск к работам. Иначе отклонить."}
                 for index in range(7)]

    def fake_docs(number):
        return list(documents)

    def fake_analyze(number="", documents=None, card=None):
        analyzes.append(str(number))
        batch = documents or []
        return {"number": number, "title": "тест", "rules": [
            {"text": f"правило {index}", "status": "нет данных",
             "quotes": [], "relevant": True} for index in range(len(batch))],
            "verdict": "уточнить", "letter": {}}

    tenders.documents_for_tender = fake_docs  # type: ignore[assignment]
    tenders.analyze = fake_analyze  # type: ignore[assignment]
    orgcard.ensure_table()

    result = tender_mail.analyze_card("92822826")
    check(len(analyzes) == 1,
          "маленькие документы уходят одной пачкой: обрезки нет")
    check(result.get("verdict") == "уточнить",
          "разборы пачек сведены в один вердикт")
    check("Проверка по Базе Знаний" in str(result.get("text")),
          "вердикт дополнен проверкой по Базе Знаний")
    check("автовышка" in str(result.get("text")),
          "проверка по Базе Знаний видит требование техники")

    analyzes.clear()
    documents = [{"title": f"док {index}",
                  "text": "требуется автовышка. "
                          + "т" * (tender_mail.BATCH_CHARS + 1000)}
                 for index in range(3)]
    result = tender_mail.analyze_card("92822826")
    check(len(analyzes) == 3,
          "большие документы идут по одному: ни один не обрезан")

    orgcard.ensure = lambda: None  # type: ignore[assignment]
    orgcard.get = lambda: {"email": "ip@example.ru", "inn": "1234"}  # type: ignore[assignment]

    def fake_clarification(report, card):
        return {"to": "", "subject": "Разъяснение условий",
                "body": "Просим разъяснить условия."}

    tenders.clarification_letter = fake_clarification  # type: ignore[assignment]

    def fake_tender(number, fresh=False):
        return {"number": number, "title": "тест",
                "emails": ["noreply@rostender.info", "zakaz@example.com"]}

    rostender.CLIENT = type("C", (), {"tender": staticmethod(fake_tender),
                                      "download_docs": staticmethod(
                                          lambda n: {"count": 0})})()

    tender_mail.mail.send_message = (  # type: ignore[assignment]
        lambda to, subject, body: sent.append((to, subject, body)))

    ask = tender_mail.ask_clarification("92822826")
    check(ask.get("ok") is True and sent and sent[0][0] == "zakaz@example.com",
          "письмо с вопросами отправлено заказчику из документов")
    check("ip@example.ru" not in str(sent), "себе письмо не уходит")
    again_ask = tender_mail.ask_clarification("92822826")
    check(again_ask.get("reason") == "sent",
          "второе письмо по той же закупке не уходит")

    sent.clear()
    rostender.CLIENT.tender = staticmethod(  # type: ignore[assignment]
        lambda number, fresh=False: {"number": number, "emails": []})
    documents_no_mail = [{"title": "тз", "text": "почты заказчика тут нет"}]
    tenders.documents_for_tender = lambda number: list(documents_no_mail)  # type: ignore[assignment]
    ask = tender_mail.ask_clarification("92822827")
    check(ask.get("reason") == "no_email" and not sent,
          "без почты заказчика письмо не уходит, чат просит адрес")

    tenders.analyze = lambda number="", documents=None, card=None: {  # type: ignore[assignment]
        "number": number, "rules": [], "verdict": "брать", "letter": {}}
    tenders.documents_for_tender = fake_docs  # type: ignore[assignment]
    result = tender_mail.analyze_card("92822827")
    ask = tender_mail.ask_clarification("92822827")
    check(ask.get("reason") == "no_questions",
          "закупке без вопросов письмо не нужно")

    check(tender_mail.auto_enabled() is True,
          "авто-разбор новых писем включён по умолчанию")
    tender_mail.set_auto_enabled(False)
    check(tender_mail.auto_enabled() is False, "авто-разбор выключается")
    check(tender_mail.ask_enabled() is False,
          "автоотправка писем выключена по умолчанию")
    tender_mail.set_ask_enabled(False)
    check(tender_mail.ask_enabled() is False, "автоотправка выключается")

    if FAILURES:
        for item in FAILURES:
            print(f"ПРОВАЛ: {item}")
        return 1
    print("ЭТАП 4: ЗАКУПКИ ИЗ ПИСЕМ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())