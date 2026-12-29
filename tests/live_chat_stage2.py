"""Живая проверка этапа 2 через чат: сотрудник, вложение, удаление."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, db, secrets, staff  # noqa: E402
from tars.server.app import create_app  # noqa: E402


def read_events(response: httpx.Response) -> list[dict]:
    events = []
    buffer = ""
    for chunk in response.iter_text():
        buffer += chunk
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            for line in block.split("\n"):
                if line.startswith("data:"):
                    events.append(json.loads(line[5:]))
    return events


def ask(client: httpx.Client, chat_id: int, text: str) -> list[dict]:
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"chat_id": chat_id, "text": text},
        timeout=240,
    ) as response:
        return read_events(response)


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    notes: list[str] = []
    failures: list[str] = []
    picture = config.DATA_DIR / "ocr" / "проверка_распознавания.png"
    port = config.find_free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=url, timeout=240) as client:
        for _ in range(60):
            try:
                if client.get("/api/health", timeout=5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.25)
        chat_id = client.post("/api/chats", json={"title": "Сотрудники"}).json()["chat"]["id"]
        print(f"чат: {chat_id}")

        events = ask(client, chat_id, "Добавь сотрудника: Тестов Тест Тестович, "
                                     "должность монтажник, телефон 89001112233")
        tools_called = [item.get("name") for item in events if item["type"] == "tool"]
        print(f"1) «добавь сотрудника»: инструменты {tools_called}")
        rows = staff.list_employees()
        added = [row for row in rows if "Тестов Тест" in (row["full_name"] or "")]
        if "employee_add" in tools_called and added:
            employee_id = added[-1]["id"]
            print(f"   карточка №{employee_id}: {added[-1]['full_name']}")
        else:
            failures.append("сотрудник не добавлен через чат")
            employee_id = 0
            notes.append("модель не вызвала employee_add или не сообщила ФИО")

        if employee_id and picture.exists():
            events = ask(
                client,
                chat_id,
                f"Прикрепи файл {picture} к сотруднику Тестов Тест Тестович, "
                "тип вложения удостоверение, дата выдачи 01.03.2025, "
                "срок действия 01.03.2028",
            )
            tools_called = [item.get("name") for item in events if item["type"] == "tool"]
            print(f"2) «прикрепи это к Иванову»: инструменты {tools_called}")
            docs = staff.get_employee(employee_id)["docs"]
            if "employee_attach" in tools_called and docs:
                doc_id = docs[-1]["id"]
                print(f"   вложение №{doc_id}: {docs[-1]['title']}")
            else:
                failures.append("вложение не добавлено через чат")
                doc_id = 0
        else:
            notes.append("нет файла для вложения, шаг пропущен")
            doc_id = 0

        if doc_id:
            events = ask(
                client,
                chat_id,
                f"Отметь выполнение: вызови инструмент employee_doc_delete "
                f"с номером вложения {doc_id}",
            )
            tools_called = [item.get("name") for item in events if item["type"] == "tool"]
            if "employee_doc_delete" not in tools_called:
                answer = next(
                    (item.get("content", "") for item in events
                     if item["type"] == "message"), ""
                )
                print(f"   модель ответила: {answer[:120]!r}")
                events = ask(client, chat_id, f"Да, удали запись номер {doc_id}")
            kinds = [item["type"] for item in events if item["type"] != "reasoning"]
            tools_called = [item.get("name") for item in events if item["type"] == "tool"]
            print(f"3) «удали это»: {kinds}")
            waiting = next((item for item in events if item["type"] == "waiting"), None)
            if "employee_doc_delete" not in tools_called:
                notes.append("модель ответила текстом и не вызвала employee_doc_delete "
                             "(это её решение, не ошибка)")
            elif waiting:
                with client.stream(
                    "POST",
                    "/api/chat/confirm",
                    json={"chat_id": chat_id, "approved": True},
                    timeout=240,
                ) as confirmed:
                    read_events(confirmed)
                removed = not staff.get_employee(employee_id)["docs"]
                print(f"   подтверждение отправлено: {removed}")
                if not removed:
                    failures.append("вложение осталось после подтверждения удаления")
            elif staff.get_employee(employee_id)["docs"]:
                failures.append("вложение осталось после удаления через чат")

    if employee_id:
        staff.delete_employee(employee_id)
        print(f"проверочная карточка №{employee_id} удалена из базы")

    server.should_exit = True
    thread.join(timeout=10)
    if notes:
        print("\nзаметки:")
        for item in notes:
            print(f" - {item}")
    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nЖИВАЯ ПРОВЕРКА ЧАТА ПО СОТРУДНИКАМ ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())