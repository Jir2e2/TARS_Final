"""Проверка своего сжатия сессии: порог 75%, заметка в чат, событие compact.

Пять проверок: сжатие по порогу, выключенный флажок, мало сообщений, сбой
сводки, ручное /compact. Платных вызовов модели нет: providers.chat подменён.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import db, errors, memory, providers  # noqa: E402
from tars.server.app import create_app  # noqa: E402
from tars.server.routes_chats import (  # noqa: E402
    AUTO_COMPACT_MIN_MESSAGES,
    AUTO_COMPACT_PERCENT,
)

PORT = 8057
DIGEST = "Сводка: просили смету и договор, счёт выставлен, ждём оплату."
ANSWER = "Готово: смета и договор на месте, жду оплату."
TITLE = "Проверка авто-сжатия"


def fake_chat(provider, model, messages, **kwargs):
    """Сводка для сжатия (stream=False) и ответ хода (stream=True)."""
    if not kwargs.get("stream"):
        return providers.ChatResult(
            text=DIGEST, model=model, finish_reason="stop"
        )
    return providers.ChatResult(text=ANSWER, model=model, finish_reason="stop")


def failing_chat(provider, model, messages, **kwargs):
    """Сводка для сжатия падает: провайдер не ответил."""
    if not kwargs.get("stream"):
        raise errors.ProviderError("Провайдер модели не ответил.", status=502)
    return providers.ChatResult(text=ANSWER, model=model, finish_reason="stop")


def wait_ready(client: httpx.Client, url: str, tries: int = 80) -> dict:
    for _ in range(tries):
        try:
            response = client.get(url + "/api/health", timeout=5)
            if response.status_code == 200:
                return response.json()
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Сервер не ответил на /api/health")


def seed(count: int) -> int:
    """Новый чат с длинными сообщениями: контекст выше порога."""
    response = httpx.post(f"http://127.0.0.1:{PORT}/api/chats",
                          json={"title": TITLE}, timeout=60)
    chat_id = response.json()["chat"]["id"]
    limit = int(context(chat_id)["context_limit"] or 0)
    # Заполнение гарантированно выше порога сжатия: берём порог + 2%.
    fill = min(0.99, (AUTO_COMPACT_PERCENT + 2) / 100)
    per_message = max(400, int(limit * fill * memory.CHARS_PER_TOKEN) // count)
    for index in range(count):
        base = (
            f"Сообщение {index}: просили смету по объекту номер {index}, "
            "сроки и суммы согласованы, счёт на оплате. "
        )
        body = (base * (per_message // len(base) + 1))[:per_message]
        role = "user" if index % 2 == 0 else "assistant"
        db.execute(
            "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
            (chat_id, role, body),
        )
    return chat_id


def context(chat_id: int) -> dict:
    response = httpx.get(
        f"http://127.0.0.1:{PORT}/api/chats/{chat_id}/context", timeout=60
    )
    return response.json()


def turn(chat_id: int, text: str) -> list[dict]:
    """Один ход чата: события потока от первого до «done»."""
    frames: list[dict] = []
    with httpx.stream(
        "POST",
        f"http://127.0.0.1:{PORT}/api/chat/stream",
        json={"chat_id": chat_id, "text": text},
        timeout=180,
    ) as response:
        for line in response.iter_lines():
            if line.startswith("data:"):
                frames.append(json.loads(line[5:]))
    return frames


def counts(chat_id: int) -> int:
    return int(db.scalar("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,)))


def rows(chat_id: int) -> list[dict]:
    return db.fetch_all(
        "SELECT role, content, steps FROM messages WHERE chat_id = ? ORDER BY id",
        (chat_id,),
    )


def main() -> int:
    failures: list[str] = []
    app = create_app()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="error")
    )
    threading.Thread(target=server.run, daemon=True).start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=180) as client:
            wait_ready(client, f"http://127.0.0.1:{PORT}")
            print("health: готов")

            settings = client.get("/api/settings").json()["settings"]
            print(f"флажок по умолчанию: auto_compact={settings.get('auto_compact')}")
            if str(settings.get("auto_compact")) != "1":
                failures.append("флажок своего сжатия не включён по умолчанию")

            real_chat = providers.chat
            providers.chat = fake_chat
            try:
                # 1. Порог достигнут: сессия сжата сама, ход отвечает.
                chat_id = seed(40)
                info = context(chat_id)
                print(f"контекст до хода: {info['percent']}% из "
                      f"{info['context_limit']}, сообщений {info['messages']}")
                if int(info["percent"]) < AUTO_COMPACT_PERCENT:
                    failures.append(f"подготовка не дала порога: {info['percent']}%")
                before = counts(chat_id)
                frames = turn(chat_id, "Проверь смету по объекту")
                print(f"события хода: {[item['type'] for item in frames]}")
                compact = [item for item in frames if item.get("type") == "compact"]
                print(f"событие compact: {compact}")
                if not compact:
                    failures.append("своё сжатие не выдало событие compact")
                else:
                    if int(compact[0]["before"]) != before:
                        failures.append(
                            f"compact.before {compact[0]['before']} != {before}"
                        )
                    # После сжатия: сводка вместо старых + последние 20.
                    if int(compact[0]["after"]) != before - 20 + 1:
                        failures.append(
                            f"compact.after {compact[0]['after']} != {before - 19}"
                        )
                answers = [item.get("content") for item in frames
                           if item.get("type") == "message"]
                if not answers or ANSWER not in answers[0]:
                    failures.append(f"ход не ответил после сжатия: {answers}")
                if frames[-1].get("type") != "done":
                    failures.append(f"поток не закрылся: {frames[-1]}")
                notes = [row for row in rows(chat_id)
                         if (row["content"] or "").startswith("Сессия сжата сама")]
                if len(notes) != 1:
                    failures.append(f"заметка в чат не одна: {notes}")
                else:
                    print(f"заметка в чате: {notes[0]['content']!r}")
                # Итог хода: сводка + 20 + заметка + вопрос + ответ.
                if counts(chat_id) != before - 20 + 4:
                    failures.append(
                        f"сообщений {counts(chat_id)}, ожидалось {before - 16} "
                        "(сводка + 20 + заметка + вопрос + ответ)"
                    )
                digests = [row for row in rows(chat_id)
                           if (row["content"] or "").startswith("Сжатие сессии")]
                if len(digests) != 1:
                    failures.append(f"сводка сжатия отсутствует: {digests}")
                if [row for row in rows(chat_id)
                        if (row["content"] or "").startswith("Сообщение 0:")]:
                    failures.append("самое старое сообщение осталось в чате")
                if not [row for row in rows(chat_id)
                        if (row["content"] or "").startswith("Сообщение 39:")]:
                    failures.append("последние 20 сообщений не сохранились")

                # 2. Флажок выключен: сжатия нет, ход отвечает.
                client.put("/api/settings", json={"auto_compact": "0"})
                stored = client.get("/api/settings").json()["settings"]
                print(f"флажок после выключения: {stored.get('auto_compact')}")
                if str(stored.get("auto_compact")) != "0":
                    failures.append("PUT /api/settings не сохранил auto_compact=0")
                quiet = seed(40)
                if int(context(quiet)["percent"]) < AUTO_COMPACT_PERCENT:
                    failures.append("подготовка тихого чата не дала порога")
                quiet_before = counts(quiet)
                frames = turn(quiet, "Проверь смету по объекту")
                print(f"события с выключенным флажком: "
                      f"{[item['type'] for item in frames]}")
                if [item for item in frames if item.get("type") == "compact"]:
                    failures.append("с выключенным флажком сессия сжалась сама")
                if not [item for item in frames if item.get("type") == "message"]:
                    failures.append("ход с выключенным флажком не ответил")
                if [row for row in rows(quiet)
                        if (row["content"] or "").startswith("Сессия сжата сама")]:
                    failures.append("заметка появилась при выключенном флажке")
                if counts(quiet) != quiet_before + 2:
                    failures.append(
                        f"без сжатия сообщений {counts(quiet)}, "
                        f"ожидалось {quiet_before + 2}"
                    )

                client.put("/api/settings", json={"auto_compact": "1"})

                # 3. Мало сообщений: сжатия нет.
                small = seed(AUTO_COMPACT_MIN_MESSAGES - 2)
                small_info = context(small)
                print(f"малый чат: {small_info['percent']}%, "
                      f"сообщений {small_info['messages']}")
                if int(small_info["percent"]) < AUTO_COMPACT_PERCENT:
                    failures.append(
                        f"малый чат не дошёл до порога: {small_info['percent']}%"
                    )
                small_before = counts(small)
                frames = turn(small, "Проверь смету по объекту")
                print(f"события малого чата: {[item['type'] for item in frames]}")
                if [item for item in frames if item.get("type") == "compact"]:
                    failures.append("чат из 24 сообщений сжался сам")
                if counts(small) != small_before + 2:
                    failures.append(
                        f"малый чат: сообщений {counts(small)}, "
                        f"ожидалось {small_before + 2}"
                    )

                # 4. Сводка падает: ход отвечает, сжатия нет.
                providers.chat = failing_chat
                broken = seed(40)
                broken_before = counts(broken)
                frames = turn(broken, "Проверь смету по объекту")
                print(f"события при сбое сводки: "
                      f"{[item['type'] for item in frames]}")
                if [item for item in frames if item.get("type") == "compact"]:
                    failures.append("сбой сводки отмечен как сжатие")
                answers = [item.get("content") for item in frames
                           if item.get("type") == "message"]
                if not answers or ANSWER not in answers[0]:
                    failures.append(f"сбой сводки сломал ход: {answers}")
                if frames[-1].get("type") != "done":
                    failures.append("сбой сводки не закрыл поток")
                if counts(broken) != broken_before + 2:
                    failures.append(
                        f"при сбое сводки сообщений {counts(broken)}, "
                        f"ожидалось {broken_before + 2}"
                    )
                if [row for row in rows(broken)
                        if (row["content"] or "").startswith("Сессия сжата сама")]:
                    failures.append("при сбое сводки в чат легла заметка")

                # 5. Ручное /compact работает как раньше.
                providers.chat = fake_chat
                manual = client.post(
                    "/api/commands", json={"chat_id": broken, "text": "/compact"}
                ).json()
                print(f"ручное /compact: {manual['message']}")
                if not manual.get("ok") or "стало" not in manual["message"]:
                    failures.append(f"/compact сломался: {manual}")
                if counts(broken) != broken_before - 20 + 1:
                    failures.append(
                        f"после /compact сообщений {counts(broken)}, "
                        f"ожидалось {broken_before - 20 + 1} "
                        "(сводка + 20 + вопрос + ответ)"
                    )
            finally:
                providers.chat = real_chat
                for chat_id in [
                    row["id"] for row in db.fetch_all(
                        "SELECT id FROM chats WHERE title = ?", (TITLE,)
                    )
                ]:
                    db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
                    db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
                print("мусор проверки убран")
    finally:
        server.should_exit = True

    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nПРОВЕРКА АВТО-СЖАТИЯ ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())