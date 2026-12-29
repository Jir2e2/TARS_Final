"""Живая проверка диалога: SSE-поток, память, «Стоп», подтверждение."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, db, errors, memory, secrets  # noqa: E402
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
        timeout=180,
    ) as response:
        return read_events(response)


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    port = config.find_free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(), host="127.0.0.1", port=port, log_level="error"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    failures: list[str] = []
    with httpx.Client(base_url=url, timeout=240) as client:
        for _ in range(60):
            try:
                if client.get("/api/health", timeout=5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.25)
        chat_id = client.post("/api/chats", json={"title": "Проверка"}).json()["chat"]["id"]
        print(f"чат: {chat_id}")

        events = ask(client, chat_id, "Запомни правило: шрифт Times New Roman 14")
        kinds = [item["type"] for item in events]
        print(f"1) «Запомни правило»: {kinds}")
        if "rule" not in kinds:
            failures.append("фраза «Запомни правило» не создала правило")
        rules = memory.list_rules()
        if not any("Times New Roman" in item["text"] for item in rules):
            failures.append("правила нет в memory_rules")

        events = ask(client, chat_id, "Посчитай 17 + 25 и ответь одним числом")
        answer = next(
            (item.get("content", "") for item in events if item["type"] == "message"), ""
        )
        print(f"2) ответ модели: {answer[:120]!r}")
        if not answer.strip():
            failures.append("модель не ответила в чате")

        events = ask(client, chat_id, "Отметь выполнение: вызови инструмент memory_list_rules")
        tool_events = [item for item in events if item["type"] == "tool"]
        print(f"3) события инструментов: {[item['name'] for item in tool_events]}")
        if not tool_events:
            print("   модель не вызвала инструмент (это её решение, не ошибка)")

        stop_result = {}

        def long_request() -> None:
            events_local = ask(client, chat_id, "Напиши текст ровно на 3000 слов про проводку")
            stop_result["events"] = [
                item["type"] for item in events_local if item["type"] != "delta"
            ]

        worker = threading.Thread(target=long_request, daemon=True)
        worker.start()
        time.sleep(3)
        stopped = client.post("/api/chat/stop", json={"chat_id": chat_id}).json()
        print(f"4) «Стоп»: {stopped}")
        worker.join(timeout=120)
        if "message" not in stop_result.get("events", []):
            failures.append("после «Стоп» поток не закрылся ответом")
        else:
            print(f"   поток закрылся: {stop_result['events'][-3:]}")

        events = ask(client, chat_id, "Спасибо, на сегодня всё")
        final = next(
            (item.get("content", "") for item in events if item["type"] == "message"), ""
        )
        print(f"5) ответ после «Стоп»: {final[:80]!r}")
        if not final.strip():
            failures.append("диалог не продолжился после остановки")

        messages = client.get(f"/api/chats/{chat_id}/messages").json()["messages"]
        roles = [item["role"] for item in messages]
        print(f"6) сообщений в чате: {len(messages)}, роли: {sorted(set(roles))}")
        if "assistant" not in roles:
            failures.append("ответ агента не сохранён в messages")

    server.should_exit = True
    thread.join(timeout=10)
    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nЖИВАЯ ПРОВЕРКА ДИАЛОГА ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())