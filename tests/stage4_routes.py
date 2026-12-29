"""Проверки маршрутов этапа 4 по HTTP: РосТендер, склад, почта, расписание, веб."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, memory, rostender, websearch  # noqa: E402
from stage4_tenders import FAILURES, check, prepare  # noqa: E402


def stub_rostender() -> None:
    rostender.CLIENT.daily = {"limit": 200, "used_today": 5, "remaining": 195,
                              "resets_at": "2026-12-03T00:00:00+03:00"}
    rostender.CLIENT.info = lambda fresh=False: rostender.CLIENT.daily
    rostender.CLIENT.templates = lambda fresh=False: [{"id": "7",
                                                       "name": "Электро"}]
    rostender.CLIENT.search = lambda **kwargs: [rostender.parse_tender(
        {"number": "7701", "title": "Кабель", "stage": "application",
         "price": 1000})]
    rostender.CLIENT.tender = lambda number, fresh=False: rostender.parse_tender(
        {"number": number, "title": "Поставка кабеля", "stage": "planned",
         "price": {"value": 999}, "link": "https://rostender.info/7701"})


def main() -> int:
    prepare()
    stub_rostender()
    memory.learn_rule("в ТЗ должна быть автовышка при монтаже выше 12 м")
    from tars import secrets, warehouse

    real_import = secrets.import_keys_env  # @allow: без подмены тест уходит в сеть живыми ключами
    secrets.import_keys_env = lambda path=None: []
    try:
        from tars.server.app import create_app  # @allow: модуль стартует приложение при импорте

        app_factory = create_app()
    finally:
        secrets.import_keys_env = real_import

    port = config.find_free_port()
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(app_factory, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=url, timeout=60) as client:
            for _ in range(80):
                try:
                    if client.get("/api/health", timeout=5).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.25)

            info = client.get("/api/rostender/info").json()
            check(info["ok"] and "195" in info["text"],
                  "GET /api/rostender/info показывает остаток дня")
            templates = client.get("/api/rostender/templates").json()
            check(templates["ok"] and len(templates["templates"]) == 1,
                  "GET /api/rostender/templates перечисляет шаблоны")
            found = client.get("/api/rostender/search",
                               params={"query": "кабель"}).json()
            check(found["ok"] and "Кабель" in found["text"],
                  "GET /api/rostender/search отвечает текстом")
            card = client.get("/api/rostender/tender/7701").json()
            check(card["ok"] and "Планируемая закупка" in card["text"],
                  "GET /api/rostender/tender/{id} даёт карточку")

            analyze = client.post("/api/tenders/analyze",
                                  json={"documents": [
                                      {"title": "ТЗ",
                                       "text": "Монтаж на высоте 14 метров. "
                                               "В смете предусмотрена автовышка."}
                                  ]}).json()
            check(analyze["ok"] and analyze["report"]["verdict"] == "брать",
                  "POST /api/tenders/analyze даёт вердикт с цитатами")

            client.post("/api/warehouse", json={"name": "Кабель ВВГнг",
                                                 "unit": "м", "quantity": 10,
                                                 "min_quantity": 5})
            listing = client.get("/api/warehouse").json()
            check(listing["ok"] and listing["items"][0]["name"] == "Кабель ВВГнг",
                  "GET /api/warehouse отдаёт позиции")
            item_id = listing["items"][0]["id"]
            moved = client.post(f"/api/warehouse/{item_id}/move",
                                json={"delta": -4}).json()
            check(moved["ok"] and moved["item"]["quantity"] == 6,
                  "POST /api/warehouse/{id}/move меняет остаток")
            xlsx = config.DATA_DIR / "смета.xlsx"
            from openpyxl import Workbook

            book = Workbook()
            sheet = book.active
            sheet.append(["Наименование", "Количество", "Ед. изм"])
            sheet.append(["Кабель ВВГнг", 20, "м"])
            book.save(xlsx)
            checked = client.post("/api/warehouse/check",
                                  json={"xlsx_path": str(xlsx)}).json()
            check(checked["ok"] and "докупить 14 м" in checked["text"],
                  "POST /api/warehouse/check сверяет смету")
            removed = client.delete(f"/api/warehouse/{item_id}")
            check(removed.status_code == 200, "DELETE /api/warehouse/{id} убирает позицию")

            preview = client.post("/api/mail/preview", json={
                "to": "zakaz@example.com",
                "subject": "Разъяснение условий закупки",
                "body": "Прошу прислать документы."}).json()
            check(preview["ok"] and "Прошу прислать документы." in preview["text"],
                  "POST /api/mail/preview готовит письмо без отправки")
            sent = client.post("/api/mail/send", json={
                "to": "zakaz@example.com", "subject": "Тема",
                "body": "Текст"})
            check(sent.status_code == 400 and "Почта не подключена"
                  in sent.json()["message"], "POST /api/mail/send без ключей отвечает понятно")

            schedule = client.get("/api/schedule").json()
            check(schedule["ok"] and schedule["schedule"]["send_time"] == "09:00",
                  "GET /api/schedule отдаёт расписание")
            updated = client.post("/api/schedule", json={
                "send_time": "18:45", "days": "1,3,5", "enabled": True}).json()
            check(updated["ok"] and updated["schedule"]["send_time"] == "18:45",
                  "POST /api/schedule сохраняет время и дни")
            disabled = client.delete("/api/schedule").json()
            check(disabled["ok"] and not disabled["schedule"]["enabled"],
                  "DELETE /api/schedule останавливает рассылку")
            action = client.post("/api/schedule/action",
                                 json={"tender_number": "7701",
                                       "action": "pack"}).json()
            check(action["ok"] and "пакет" in action["text"],
                  "POST /api/schedule/action сохраняет действие")

            real_search = websearch.search
            real_fetch = websearch.fetch_page
            real_text = websearch.fetch_text
            websearch.search = lambda query, count=5: {
                "source": "проверка", "query": query,
                "results": [{"title": "Кабель", "url": "https://example.org/k",
                             "snippet": "про кабель"}]}
            websearch.fetch_page = lambda url: {
                "url": url, "kind": "страница",
                "title": "Страница", "text": "Текст страницы по ссылке."}
            websearch.fetch_text = lambda url: "Текст страницы по ссылке."
            try:
                web = client.post("/api/web/search",
                                  json={"query": "кабель"}).json()
                check(web["ok"] and "https://example.org/k" in web["text"],
                      "POST /api/web/search отдаёт результаты")
                page = client.post("/api/web/fetch",
                                   json={"url": "https://example.org/k"}).json()
                check(page["ok"] and "Текст страницы по ссылке." in page["text"],
                      "POST /api/web/fetch читает страницу по ссылке")
            finally:
                websearch.search = real_search
                websearch.fetch_page = real_fetch
                websearch.fetch_text = real_text
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 4: МАРШРУТЫ " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())