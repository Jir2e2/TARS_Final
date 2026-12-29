"""Проверка сжатия сессии и индикатора контекста: /compact и /api/chats/{id}/context."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import json  # noqa: E402
import uvicorn  # noqa: E402

from tars import providers  # noqa: E402
from tars.server.app import create_app  # noqa: E402
from tars.server.routes_chats import run_command  # noqa: E402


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


class FakeChat:
    """Замена providers.chat: сводка без платного вызова модели."""

    text = "Сводка: просили смету и договор, счёт выставлен, ждём оплату."


def fake_chat(provider, model, messages, **kwargs):
    return FakeChat()


def main() -> int:
    failures: list[str] = []
    port = 8045
    app = create_app()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=url, timeout=60) as client:
        wait_ready(client, url)
        print("health: готов")

        chat = client.post("/api/chats", json={"title": "Проверка сжатия"}).json()
        chat_id = chat["chat"]["id"]
        print(f"чат: {chat_id}, модель {chat['chat']['model_id']}")

        # 30 фальшивых сообщений: 15 пар вопрос-ответ.
        from tars import db

        for index in range(15):
            db.execute(
                "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
                (
                    chat_id,
                    "user",
                    f"Сообщение {index}: нужно подготовить смету по объекту номер {index}.",
                ),
            )
            db.execute(
                "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
                (
                    chat_id,
                    "assistant",
                    f"Ответ {index}: смета готова, сумма согласована, файл во вложениях.",
                ),
            )
        before = client.get(f"/api/chats/{chat_id}/context").json()
        print(f"контекст до сжатия: {before}")
        assert before["ok"], before
        assert before["source"] in ("usage", "estimate"), before
        assert before["percent"] >= 0, before
        assert before["context_limit"] > 0, before
        assert before["messages"] == 30, before

        # # Проверка обходится без платного вызова модели.
        real_chat = providers.chat
        providers.chat = fake_chat
        try:
            answer = run_command({"chat_id": chat_id, "text": "/compact"})
        finally:
            providers.chat = real_chat
        print(f"ответ /compact: {answer['message']}")
        assert answer["ok"], answer
        assert "было 30" in answer["message"], answer
        assert "стало 21" in answer["message"], answer
        assert "сводка" in answer["message"], answer

        rows = db.fetch_all(
            "SELECT id, role, content, steps FROM messages WHERE chat_id = ? "
            "ORDER BY id",
            (chat_id,),
        )
        assert len(rows) == 21, len(rows)
        digest = [row for row in rows if row["content"].startswith("Сжатие сессии")]
        assert len(digest) == 1, digest
        first_old = [row for row in rows if row["content"].startswith("Сообщение 0:")]
        assert not first_old, "старые сообщения должны быть удалены"
        kept = [row for row in rows if row["content"].startswith("Ответ 14:")]
        assert len(kept) == 1, "последние сообщения должны остаться"

        # Повторное сжатие: сжимать нечего.
        again = run_command({"chat_id": chat_id, "text": "/compact"})
        print(f"повтор /compact: {again['message']}")
        assert "Сжимать нечего" in again["message"], again

        # Команда через HTTP: тот же ответ.
        http = client.post(
            "/api/commands", json={"chat_id": chat_id, "text": "/compact"}
        ).json()
        assert "Сжимать нечего" in http["message"], http

        # Тот же путь, что у интерфейса: команда уходит в поток чата.
        fresh = client.post("/api/chats", json={"title": "Проверка сжатия"}).json()
        fresh_id = fresh["chat"]["id"]
        for index in range(15):
            db.execute(
                "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
                (fresh_id, "user", f"Сообщение {index}: вопрос про смету {index}."),
            )
            db.execute(
                "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
                (fresh_id, "assistant", f"Ответ {index}: смета {index} готова."),
            )
        providers.chat = fake_chat
        try:
            with client.stream(
                "POST",
                "/api/chat/stream",
                json={"chat_id": fresh_id, "text": "/compact"},
            ) as response:
                frames = [
                    line[5:]
                    for line in response.iter_lines()
                    if line.startswith("data:")
                ]
        finally:
            providers.chat = real_chat
        events = [json.loads(frame) for frame in frames]
        print("события потока:", [event.get("type") for event in events])
        replies = [
            event["content"] for event in events if event.get("type") == "message"
        ]
        assert replies, events
        print("ответ потока:", replies[0])
        assert "было 30" in replies[0], replies
        assert "стало 21" in replies[0], replies
        assert events[-1]["type"] == "done", events
        count = db.scalar(
            "SELECT COUNT(*) FROM messages WHERE chat_id = ?", (fresh_id,)
        )
        assert count == 21, count

        rows = db.fetch_all(
            "SELECT id, role, content, steps FROM messages WHERE chat_id = ? "
            "ORDER BY id",
            (chat_id,),
        )
        assert len(rows) == 21, len(rows)
        digest = [row for row in rows if row["content"].startswith("Сжатие сессии")]
        assert len(digest) == 1, digest
        first_old = [row for row in rows if row["content"].startswith("Сообщение 0:")]
        assert not first_old, "старые сообщения должны быть удалены"
        kept = [row for row in rows if row["content"].startswith("Ответ 14:")]
        assert len(kept) == 1, "последние сообщения должны остаться"

        # Повторное сжатие: сжимать нечего.
        again = run_command({"chat_id": chat_id, "text": "/compact"})
        print(f"повтор /compact: {again['message']}")
        assert "Сжимать нечего" in again["message"], again

        # Команда через HTTP: тот же ответ.
        http = client.post(
            "/api/commands", json={"chat_id": chat_id, "text": "/compact"}
        ).json()
        assert "Сжимать нечего" in http["message"], http

        after = client.get(f"/api/chats/{chat_id}/context").json()
        print(f"контекст после сжатия: {after}")
        assert after["messages"] == 21, after

        # Существующие команды работают.
        for command in ("/clear", "/help", "/skills", "/agents"):
            result = client.post(
                "/api/commands", json={"chat_id": chat_id, "text": command}
            ).json()
            assert result.get("ok"), result
            assert result.get("message"), result
            print(f"{command}: {result['message'][:60]}")
        client.post("/api/commands", json={"chat_id": chat_id, "text": "/compact"})

        # Оценочный источник контекста есть, лимит из каталога моделей.
        estimate = client.get(f"/api/chats/{chat_id}/context").json()
        assert estimate["source"] in ("usage", "estimate"), estimate
        print(f"итоговый контекст: {estimate}")

        print("ПРОВЕРКА ПРОЙДЕНА")
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())