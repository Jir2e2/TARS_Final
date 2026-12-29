"""Локальные проверки этапа 4: склад расходников и ежедневная подборка."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from openpyxl import Workbook  # noqa: E402

from tars import config, db, errors, rostender, scheduler, warehouse  # noqa: E402
from stage4_tenders import FAILURES, check, prepare  # noqa: E402


def test_warehouse() -> None:
    print("== Склад: плюс-минус, поиск, сверка")
    warehouse.add_item("Кабель ВВГнг 3х2,5", "м", 100, 50)
    warehouse.add_item("Кабель ВВГнг 2х1,5", "м", 20, 10)
    warehouse.add_item("Лоток перфорированный", "м", 5, 10)
    check(len(warehouse.list_items("каб")) == 2, "поиск по «каб» находит кабели")
    cable = warehouse.find_item("Кабель ВВГнг 3х2,5")
    moved = warehouse.move_item(int(cable["id"]), 5)
    check(moved["quantity"] == 105, "плюс увеличил остаток")
    low = warehouse.move_item(int(cable["id"]), -200)
    check(low["quantity"] == 0, "минус не уводит остаток ниже нуля")
    check(len(warehouse.low_stock()) == 2, "предупреждение о позиции ниже минимума")
    book = Workbook()
    sheet = book.active
    sheet.append(["Наименование", "Количество", "Ед. изм"])
    sheet.append(["Кабель ВВГнг 2х1,5", 25, "м"])
    sheet.append(["Лоток перфорированный", 8, "м"])
    xlsx = config.DATA_DIR / "смета.xlsx"
    book.save(xlsx)
    positions = warehouse.positions_from_xlsx(xlsx.read_bytes())
    check(len(positions) == 2, "смета из xlsx прочитана")
    result = warehouse.check_estimate(positions)
    statuses = {item["name"]: item["status"] for item in result}
    check(statuses.get("Кабель ВВГнг 2х1,5") == "докупить",
          "сверка: кабеля докупить")
    check(statuses.get("Лоток перфорированный") == "докупить",
          "сверка: лоток докупить")
    text = warehouse.check_text(result)
    check("докупить 5 м" in text and "докупить 3 м" in text,
          "сверка называет количество для докупки")


def test_scheduler() -> None:
    print("== Подборка: фоновый поток, 6 часов, действия")
    real_templates = rostender.CLIENT.templates
    real_page = rostender.CLIENT.template_page
    real_send = scheduler.mail.send_message
    real_recipient = scheduler.mail_recipient
    real_now = scheduler._now_fn
    rostender.CLIENT.templates = lambda: [{"id": "7", "name": "Электро"},
                                          {"id": "9", "name": "Кабель"}]

    def fake_page(template_id, page=1, sort="", extra=None):
        first = [rostender.parse_tender({"number": "7701", "title": "Кабель",
                                         "stage": "application", "price": 20000}),
                 rostender.parse_tender({"number": "7702", "title": "Щит",
                                         "stage": "planned",
                                         "price": "150000 руб"})]
        if str(template_id) == "9":
            return [rostender.parse_tender({"number": "7701", "title": "Кабель",
                                            "stage": "application",
                                            "price": 20000}),
                    rostender.parse_tender({"number": "7703", "title": "Лоток",
                                            "stage": "application",
                                            "price": 8800})]
        return first

    rostender.CLIENT.template_page = fake_page
    sent: list[tuple] = []
    scheduler.mail.send_message = lambda to, subject, body, attachments=None, \
        cc="": sent.append((to, subject, body))
    scheduler.mail_recipient = lambda: "test@example.com"
    fixed = datetime(2026, 12, 2, 10, 15, tzinfo=timezone(timedelta(hours=3)))
    scheduler._now_fn = lambda tz=None: fixed
    try:
        scheduler.set_schedule("09:00", "1,2,3,4,5", True)
        result = scheduler.run_due()
        check(result["ran"] and result["tenders"] == 3,
              "подборка собралась по всем шаблонам без повторов")
        check(bool(sent) and "Ежедневная подборка" in sent[0][1],
              "подборка ушла письмом")
        check("Щит" in scheduler.last_digest()["text"]
              and "Лоток" in scheduler.last_digest()["text"],
              "в подборке закупки из разных шаблонов")
        digest = scheduler.last_digest()
        check("Лоток" in digest["text"], "в подборку попало предупреждение по складу")
        check(digest["actions"] == ["more", "pack", "ignore"],
              "кнопки подборки на месте")
        check(scheduler.run_due()["ran"] is False,
              "повторный запуск в тот же день не выполняется")
        db.execute("UPDATE mail_schedule SET last_run = NULL")
        late = scheduler.set_schedule("05:00", "1,2,3,4,5", True)
        check(scheduler.is_due(late, fixed), "пропущенная задача идёт в пределах 6 часов")
        late = scheduler.set_schedule("03:00", "1,2,3,4,5", True)
        check(not scheduler.is_due(late, fixed), "позже 6 часов задача не выполняется")
        check("Подробнее" in scheduler.record_action("7701", "more", "Кабель"),
              "действие «Подробнее» сохранено")
        scheduler.record_action("7701", "ignore", "Кабель")
        actions = scheduler.list_actions()
        check(len(actions) == 2 and actions[0]["label"] == "Проигнорировать",
              "действия по подборке в базе")
        try:
            scheduler.record_action("7701", "взять")
            check(False, "неизвестное действие отклонено")
        except errors.TarsError as exc:
            check("Действие только" in exc.message, "неизвестное действие отклонено")
        try:
            scheduler.parse_time("25:00")
            check(False, "неверное время отклонено")
        except ValueError:
            check(True, "неверное время отклонено")
    finally:
        rostender.CLIENT.templates = real_templates
        rostender.CLIENT.template_page = real_page
        scheduler.mail.send_message = real_send
        scheduler.mail_recipient = real_recipient
        scheduler._now_fn = real_now


def test_docs_autoload() -> None:
    print("== Документы закупок качаются сами")
    scheduler._docs_queue.clear()
    scheduler._docs_done.clear()
    real_download = rostender.CLIENT.download_docs
    calls: list[str] = []
    rostender.CLIENT.download_docs = lambda number: calls.append(str(number)) or {}
    try:
        check(scheduler.enqueue_docs(["7701"]) == 1,
              "номер новой закупки встал в очередь на скачивание")
        check(scheduler._docs_queue == ["7701"], "очередь держит номер")

        scheduler._download_docs("7701")
        check(calls == ["7701"], "архив закупки скачан без просьбы")
        check(scheduler.enqueue_docs(["7701"]) == 0,
              "второй раз тот же номер не качаем")

        db.execute("DELETE FROM kb_items")
        db.execute("INSERT INTO kb_items (title, text, entity_type, entity_id) "
                   "VALUES ('ТЗ', 'автовышка', 'tender', 7702)")
        check(scheduler.enqueue_docs(["7702"]) == 0,
              "закупка с документами в базе не качается снова")

        scheduler._docs_queue.clear()
        scheduler._docs_queue.extend(["busy"] * scheduler.DOCS_QUEUE_MAX)
        check(scheduler.enqueue_docs(["7703"]) == 0,
              "очередь не растёт без предела")
    finally:
        rostender.CLIENT.download_docs = real_download
        scheduler._docs_queue.clear()
        scheduler._docs_done.clear()
        db.execute("DELETE FROM settings WHERE key = 'docs_done'")


def main() -> int:
    prepare()
    test_warehouse()
    test_scheduler()
    test_docs_autoload()
    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 4: СКЛАД И ПОДБОРКА " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())