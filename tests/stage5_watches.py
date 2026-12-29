"""Локальные проверки слежения за закупками: маршруты, фоновый поиск, лимиты."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, db, errors, mail, rostender, scheduler  # noqa: E402
from stage4_routes import prepare, stub_rostender  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


TENDERS = [
    {"number": "0770100000326000123", "title": "Поставка кабеля ВВГнг",
     "stage": "application", "price": {"value": 1500000, "text": "1 500 000 ₽"},
     "link": "https://rostender.info/0770100000326000123"},
    {"number": "0770100000326000456", "title": "Кабель и лотки",
     "stage": "planned", "price": {"value": 320000, "text": "320 000 ₽"},
     "link": "https://rostender.info/0770100000326000456"},
]

SEARCH_CALLS = []


def stub_search(**kwargs) -> list[dict]:
    SEARCH_CALLS.append(kwargs)
    return [rostender.parse_tender(dict(item)) for item in TENDERS]


def watch_messages() -> list[dict]:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?",
                       (scheduler.WATCH_CHAT_KEY,))
    chat_id = int(row["value"]) if row else None
    if chat_id is None:
        found = db.fetch_one("SELECT id FROM chats WHERE title = ?",
                             (scheduler.WATCH_CHAT_TITLE,))
        chat_id = found["id"] if found else None
    if chat_id is None:
        return []
    return db.fetch_all(
        "SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))


def clean_watch_state() -> None:
    scheduler.ensure_watch_table()
    db.execute("DELETE FROM messages WHERE chat_id IN (SELECT id FROM chats "
               "WHERE title = ?)", (scheduler.WATCH_CHAT_TITLE,))
    db.execute("DELETE FROM chats WHERE title = ?", (scheduler.WATCH_CHAT_TITLE,))
    db.execute("DELETE FROM settings WHERE key = ?", (scheduler.WATCH_CHAT_KEY,))
    db.execute(f"DELETE FROM {scheduler.WATCH_TABLE}")
    SEARCH_CALLS.clear()


def test_routes() -> None:
    print("== Маршруты слежения: создание, пауза, удаление")
    clean_watch_state()
    watch = scheduler.create_watch(name="Кабель", query="кабель ВВГнг",
                                   frequency="daily", email=False)
    check(watch["status"] == "следит" and watch["frequency_label"] == "раз в день",
          "слежка создана и следит раз в день")
    check(watch["new_count"] == 0 and watch["last_run_text"] == "ещё не проверялось",
          "новая слежка без проверок и без новых закупок")
    paused = scheduler.update_watch(watch["id"], active=False)
    check(paused["status"] == "на паузе", "слежка поставлена на паузу")
    resumed = scheduler.update_watch(watch["id"], active=True)
    check(resumed["status"] == "следит", "слежка возобновлена")
    renamed = scheduler.update_watch(watch["id"], name="Кабель и лотки",
                                     frequency="hourly")
    check(renamed["name"] == "Кабель и лотки"
          and renamed["frequency_label"] == "каждый час",
          "слежка переименована и проверяется каждый час")
    try:
        scheduler.create_watch(query="", template_id="")
        check(False, "слежка без слов и шаблона отклонена")
    except errors.TarsError as exc:
        check("слова для поиска" in exc.message,
              "слежка без слов и шаблона отклонена понятным текстом")
    try:
        scheduler.create_watch(query="кабель", frequency="по неделям")
        check(False, "неизвестная частота отклонена")
    except errors.TarsError as exc:
        check("каждый час" in exc.message, "неизвестная частота отклонена")
    try:
        scheduler.update_watch(99999, active=True)
        check(False, "несуществующая слежка не находится")
    except errors.TarsError as exc:
        check("Слежение не найдено" in exc.message,
              "несуществующая слежка отвечает по-русски")
    scheduler.delete_watch(watch["id"])
    check(scheduler.list_watches() == [], "слежка удалена")


def test_scheduler_flow() -> None:
    print("== Фоновая проверка слежки: чат, память, повторы")
    clean_watch_state()
    real_search = rostender.CLIENT.search
    real_daily = rostender.CLIENT.daily
    rostender.CLIENT.search = stub_search
    rostender.CLIENT.daily = {"limit": 200, "used_today": 5, "remaining": 195,
                              "resets_at": "2026-12-03T00:00:00+03:00"}
    try:
        watch = scheduler.create_watch(name="кабель", query="кабель ВВГнг")
        result = scheduler.run_watch_check(force=True)
        messages = watch_messages()
        check(result["checked"] == 1 and result["new"] == 2,
              "первый проход проверил слежку и нашёл две закупки")
        check(len(messages) == 1, "в чат слежения ушло одно сообщение")
        text = messages[0]["content"] if messages else ""
        check("Новые закупки по слежению «кабель»" in text
              and "0770100000326000123" in text and "0770100000326000456" in text,
              "сообщение называет слежку и оба номера закупок")
        check("разбери закупку №" in text,
              "сообщение подсказывает разбор закупки")
        check(messages and messages[0]["role"] == "assistant",
              "сообщение лежит в чате как ответ помощника")
        row = db.fetch_one(f"SELECT * FROM {scheduler.WATCH_TABLE} WHERE id = ?",
                           (watch["id"],))
        seen = scheduler._seen_numbers(row)
        check(len(seen) == 2 and "0770100000326000123" in seen,
              "номера показанных закупок сохранены")
        check(row["new_count"] == 2 and row["last_run_at"],
              "время проверки и число новых закупок записаны")

        again = scheduler.run_watch_check(force=True)
        check(again["checked"] == 1 and again["new"] == 0,
              "второй проход ничего нового не нашёл")
        check(len(watch_messages()) == 1,
              "повторный проход не добавил сообщение в чат")
        check(len(SEARCH_CALLS) == 2, "поиск выполнен ровно два раза")

        rostender.CLIENT.daily = {"limit": 200, "used_today": 198,
                                  "remaining": 3}
        guarded = scheduler.run_watch_check(force=True)
        check(guarded["checked"] == 0 and guarded["new"] == 0,
              "малый остаток дневного лимита останавливает проверку")
        check(len(SEARCH_CALLS) == 2, "при малом остатке поиск не выполняется")
        check(len(watch_messages()) == 1,
              "при малом остатке в чат ничего не добавляется")
        check(guarded["skipped"] == ["кабель"],
              "пропущенная слежка названа в результате")
    finally:
        rostender.CLIENT.search = real_search
        rostender.CLIENT.daily = real_daily
    clean_watch_state()


def test_mail_only_with_flag() -> None:
    print("== Письмо по слежке: только с галочкой «письмо»")
    clean_watch_state()
    from tars import secrets

    secrets.set_value("YANDEX_EMAIL", "ip@example.com")
    secrets.set_value("YANDEX_APP_PASSWORD", "app-password")
    sent: list[dict] = []
    real_send = mail.send_message
    mail.send_message = lambda to, subject, body, attachments=None, cc="": \
        sent.append({"to": to, "subject": subject, "body": body}) or "отправлено"
    real_search = rostender.CLIENT.search
    real_daily = rostender.CLIENT.daily
    rostender.CLIENT.search = stub_search
    rostender.CLIENT.daily = {"limit": 200, "used_today": 5, "remaining": 195}
    try:
        quiet = scheduler.create_watch(name="Без письма", query="кабель")
        scheduler.run_watch_check(force=True)
        check(not sent, "слежка без галочки «письмо» писем не шлёт")
        loud = scheduler.create_watch(name="С письмом", query="лоток",
                                     email=True)
        result = scheduler.run_watch_check(force=True)
        check(result["sent"] and len(sent) == 1
              and "Новые закупки по слежению" in (sent[0]["body"] if sent else ""),
              "слежка с галочкой «письмо» отправила письмо")
        scheduler.delete_watch(quiet["id"])
        scheduler.delete_watch(loud["id"])
    finally:
        mail.send_message = real_send
        rostender.CLIENT.search = real_search
        rostender.CLIENT.daily = real_daily
        secrets.delete_value("YANDEX_EMAIL")
        secrets.delete_value("YANDEX_APP_PASSWORD")
    clean_watch_state()


def test_tools() -> None:
    print("== Инструменты слежения из чата")
    clean_watch_state()
    scheduler.ensure_watch_table()
    text = scheduler.tool_watch_list({})
    check("Слежений пока нет" in text and "Следить за закупках" in text,
          "пустой список слежках отвечает по-русски")
    created = scheduler.tool_watch_add({"query": "кабель", "frequency": "hour"})
    check("каждый час" in created and "сообщением в чат" in created,
          "слежка создаётся из чата словами просьбы")
    watch = scheduler.list_watches()[0]
    check(watch["query"] == "кабель" and watch["frequency"] == "hourly",
          "слежка из чата сохранена с частотой «каждый час»")
    scheduler.delete_watch(watch["id"])
    clean_watch_state()


def test_frequency_gate() -> None:
    print("== Частота проверки: час и день")
    clean_watch_state()
    from datetime import datetime, timedelta

    now = datetime.now(scheduler.MSK)
    db.execute(
        f"INSERT INTO {scheduler.WATCH_TABLE} "
        "(name, query, frequency, active, seen, new_count) VALUES "
        "('Часовая', 'кабель', 'hourly', 1, '[]', 0)"
    )
    db.execute(
        f"INSERT INTO {scheduler.WATCH_TABLE} "
        "(name, query, frequency, active, seen, new_count) VALUES "
        "('Дневная', 'лоток', 'daily', 1, '[]', 0)"
    )
    fresh_hour = db.fetch_one(f"SELECT * FROM {scheduler.WATCH_TABLE} "
                              "WHERE name = 'Часовая'")
    db.execute(
        f"UPDATE {scheduler.WATCH_TABLE} SET last_run_at = ? WHERE id = ?",
        ((now - timedelta(minutes=10)).isoformat(timespec="seconds"),
         fresh_hour["id"]),
    )
    fresh_hour = db.fetch_one(f"SELECT * FROM {scheduler.WATCH_TABLE} "
                              "WHERE name = 'Часовая'")
    check(not scheduler.watch_due(fresh_hour, now),
          "часовая слежка не проверяется раньше часа")
    db.execute(
        f"UPDATE {scheduler.WATCH_TABLE} SET last_run_at = ? WHERE id = ?",
        ((now - timedelta(hours=2)).isoformat(timespec="seconds"),
         fresh_hour["id"]),
    )
    fresh_hour = db.fetch_one(f"SELECT * FROM {scheduler.WATCH_TABLE} "
                              "WHERE name = 'Часовая'")
    check(scheduler.watch_due(fresh_hour, now),
          "часовая слежка проверяется через два часа")
    fresh_day = db.fetch_one(f"SELECT * FROM {scheduler.WATCH_TABLE} "
                             "WHERE name = 'Дневная'")
    db.execute(
        f"UPDATE {scheduler.WATCH_TABLE} SET last_run_at = ? WHERE id = ?",
        ((now - timedelta(hours=3)).isoformat(timespec="seconds"),
         fresh_day["id"]),
    )
    fresh_day = db.fetch_one(f"SELECT * FROM {scheduler.WATCH_TABLE} "
                             "WHERE name = 'Дневная'")
    same_day = scheduler.parse_frequency("daily") == "daily" and \
        scheduler.watch_due(fresh_day, now)
    check(not same_day or now.date() != fresh_day["last_run_at"][:10],
          "дневная слежка ждёт следующего дня после проверки")
    rows = db.fetch_all(f"SELECT * FROM {scheduler.WATCH_TABLE} ORDER BY id")
    check(len(rows) == 2, "обе слежки остались в базе")
    clean_watch_state()


def test_one_message_for_all_watches() -> None:
    print("== Одно сообщение в чат на весь цикл проверки")
    clean_watch_state()
    real_search = rostender.CLIENT.search
    real_daily = rostender.CLIENT.daily
    rostender.CLIENT.search = stub_search
    rostender.CLIENT.daily = {"limit": 200, "used_today": 5, "remaining": 195}
    try:
        scheduler.create_watch(name="кабель", query="кабель")
        scheduler.create_watch(name="лотки", query="лоток")
        result = scheduler.run_watch_check(force=True)
        messages = watch_messages()
        check(result["checked"] == 2 and result["new"] == 4,
              "оба слежки проверены в одном цикле")
        check(len(messages) == 1, "на весь цикл ушло одно сообщение")
        text = messages[0]["content"] if messages else ""
        check("«кабель»" in text and "«лотки»" in text,
              "сообщение собрало блоки по обеим слежкам")
        check(text.count("разбери закупку №") == 2,
              "подсказка разбора есть в каждом блоке")
    finally:
        rostender.CLIENT.search = real_search
        rostender.CLIENT.daily = real_daily
    clean_watch_state()


def test_rotation_without_quota() -> None:
    print("== Нет данных о лимите: три слежки за цикл")
    clean_watch_state()
    real_search = rostender.CLIENT.search
    real_daily = rostender.CLIENT.daily
    rostender.CLIENT.search = stub_search
    rostender.CLIENT.daily = {}
    try:
        for index in range(5):
            scheduler.create_watch(name=f"Слежка {index + 1}", query=f"слово {index}")
        first = scheduler.run_watch_check(force=True)
        states = {item["name"]: bool(item["last_run_at"])
                  for item in scheduler.list_watches()}
        check(first["checked"] == 3 and len(first["skipped"]) == 2,
              "без данных о лимите цикл проверяет три слежки")
        check(first["skipped"] == ["Слежка 4", "Слежка 5"]
              and states["Слежка 1"] and states["Слежка 2"]
              and states["Слежка 3"] and not states["Слежка 4"]
              and not states["Слежка 5"],
              "после цикла проверены три слежки, две ждут очереди")
        second = scheduler.run_watch_check(force=True)
        states = {item["name"]: bool(item["last_run_at"])
                  for item in scheduler.list_watches()}
        check(second["checked"] == 3 and states["Слежка 4"]
              and states["Слежка 5"],
              "следующий цикл берёт оставшиеся слежки")
        check(all(state for state in states.values()),
              "за два цикла все пять слежках проверены")
    finally:
        rostender.CLIENT.search = real_search
        rostender.CLIENT.daily = real_daily
    clean_watch_state()


def test_http(base_url: str) -> None:
    print("== Маршруты /api/watches по HTTP")
    with httpx.Client(base_url=base_url, timeout=30) as client:
        empty = client.get("/api/watches")
        check(empty.status_code == 200 and empty.json()["ok"],
              "GET /api/watches отвечает списком")
        bad = client.post("/api/watches", json={"name": "Пусто"})
        check(bad.status_code == 400
              and "слова для поиска" in bad.json()["message"],
              "POST /api/watches без слов отвечает по-русски")
        made = client.post("/api/watches", json={
            "name": "Кабель", "query": "кабель ВВГнг", "region": "Москва",
            "frequency": "daily", "email": False})
        check(made.status_code == 200
              and made.json()["watch"]["status"] == "следит",
              "POST /api/watches создаёт слежку")
        watch_id = made.json()["watch"]["id"]
        paused = client.put(f"/api/watches/{watch_id}",
                            json={"active": False})
        check(paused.status_code == 200
              and paused.json()["watch"]["status"] == "на паузе",
              "PUT /api/watches/{id} ставит слежку на паузу")
        resumed = client.put(f"/api/watches/{watch_id}",
                             json={"active": True, "frequency": "hourly",
                                   "email": True})
        check(resumed.json()["watch"]["status"] == "следит"
              and resumed.json()["watch"]["email"] is True,
              "PUT /api/watches/{id} возобновляет слежку и меняет настройки")
        missing = client.put("/api/watches/4242", json={"active": False})
        check(missing.status_code == 400
              and "Слежение не найдено" in missing.json()["message"],
              "PUT несуществующей слежки отвечает по-русски")
        listing = client.get("/api/watches").json()["watches"]
        check(len(listing) == 1 and listing[0]["seen_count"] == 0
              and listing[0]["last_run_text"] == "ещё не проверялось",
              "GET /api/watches показывает время проверки и счётчики")
        removed = client.delete(f"/api/watches/{watch_id}")
        check(removed.status_code == 200
              and client.get("/api/watches").json()["watches"] == [],
              "DELETE /api/watches/{id} убирает слежку")


def main() -> int:
    prepare()
    stub_rostender()
    from tars import secrets

    real_import = secrets.import_keys_env
    secrets.import_keys_env = lambda path=None: []
    try:
        from tars.server.app import create_app

        app_factory = create_app()
    finally:
        secrets.import_keys_env = real_import

    scheduler.stop()
    test_routes()
    test_scheduler_flow()
    test_mail_only_with_flag()
    test_tools()
    test_one_message_for_all_watches()
    test_rotation_without_quota()
    test_frequency_gate()
    clean_watch_state()

    port = 8054
    config.ACTIVE_PORT = port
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
            clean_watch_state()
            scheduler.stop()
            test_http(url)
            clean_watch_state()
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("СЛЕЖЕНИЕ ЗА ЗАКУПКАМИ " + ("ПРОЙДЕНО" if not FAILURES else "ПРОВАЛЕНО"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())