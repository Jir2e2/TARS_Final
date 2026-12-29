"""Проверка поиска по чатам, выдачи вложений и подсказок guided-флоу."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, db, documents, memory  # noqa: E402
from tars.server.app import create_app  # noqa: E402
from tars.server.routes_search import SNIPPET_MARGIN  # noqa: E402

SNIPPET_CHARS = SNIPPET_MARGIN


def wait_ready(client: httpx.Client, url: str, tries: int = 80) -> None:
    for _ in range(tries):
        try:
            if client.get(url + "/api/health", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Сервер не ответил на /api/health")


def seed_chat(title: str, rows: list[tuple[str, str]]) -> int:
    chat_id = db.execute(
        "INSERT INTO chats (title) VALUES (?)", (title,)
    )
    for role, content in rows:
        db.execute(
            "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
            (chat_id, role, content),
        )
    return chat_id


def main() -> int:
    port = 8046
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    stamp = str(int(time.time()))
    marker = f"уник_{stamp}"
    with httpx.Client(base_url=url, timeout=60) as client:
        wait_ready(client, url)
        print("health: готов")

        smeta = seed_chat(f"Смета {stamp}", [
            ("user", f"Привет! Нужна {marker} по дому на Северной"),
            ("assistant", f"Готово: {marker} считается, файл во вложениях."),
            ("user", f"АКТ_{stamp} приёма-передачи тоже нужен"),
            ("assistant", f"АКТ_{stamp} приёма-передачи готов."),
        ])
        dogovor = seed_chat(f"Договор {stamp}", [
            ("user", "проверь договор поставки"),
            ("assistant", "Договор проверен, претензий нет."),
        ])
        print(f"чаты: смета {smeta}, договор {dogovor}")
        try:
            # Пустой запрос: ничего не ищем.
            empty = client.get("/api/search", params={"q": ""}).json()
            assert empty["ok"] and empty["count"] == 0 and empty["results"] == [], empty

            # Слово из сообщений: оба сообщения чата находятся.
            found = client.get("/api/search", params={"q": marker}).json()
            print("поиск метки:", found["count"],
                  [r["chat_title"] for r in found["results"]])
            assert found["count"] == 2, found
            assert all(r["chat_id"] == smeta for r in found["results"]), found
            first = found["results"][0]
            assert first["message_id"] > 0 and first["content"], first
            assert marker in first["snippet"], first
            assert set(first) >= {
                "chat_id", "chat_title", "message_id", "role", "snippet",
                "created_at",
            }, first

            # Регистр не важен: запрос строчками, сообщение с заглавной буквы.
            case = client.get(
                "/api/search", params={"q": f"акт_{stamp}"}).json()
            print("поиск без учёта регистра:", case["count"])
            assert case["count"] == 2, case
            assert all(f"АКТ_{stamp}" in r["content"]
                       for r in case["results"]), case

            # Снипет содержит совпадение и остаётся коротким.
            snippet = found["results"][0]["snippet"]
            assert marker in snippet, snippet
            assert len(snippet) <= 4 * SNIPPET_CHARS + 10, snippet

            # Поиск по названию чата: запрос строчными, название с заглавной.
            by_title = client.get(
                "/api/search", params={"q": f"договор {stamp}"}).json()
            print("поиск по названию:", by_title["count"])
            assert by_title["count"] >= 1, by_title
            assert any(r["role"] == "chat" and r["chat_id"] == dogovor
                       for r in by_title["results"]), by_title

            # Чего нет: ноль результатов.
            none = client.get(
                "/api/search", params={"q": f"заказ_{stamp}_нет"}).json()
            assert none["ok"] and none["count"] == 0, none
            print("нет результатов: ок")

            # Выдача вложения чата для «Ответить заново».
            path = documents.save_upload(
                config.DATA_DIR / "uploads" / str(smeta), f"акт_{stamp}.txt",
                "текст акта для проверки".encode("utf-8"))
            assert path.is_file(), path
            got = client.get(f"/api/chats/{smeta}/uploads/{path.name}")
            assert got.status_code == 200, got.status_code
            assert got.content == path.read_bytes(), got.content
            print("вложение отдано:", path.name, len(got.content), "байт")
            missing = client.get(f"/api/chats/{smeta}/uploads/нет_файла.txt")
            assert missing.status_code >= 400, missing.status_code

            # Подсказка про guided-флоу доехала до системного промпта.
            prompt = memory.build_system_prompt()
            assert "диктовать" in prompt and "doc_build_from_text" in prompt, \
                prompt[:400]
            assert "employee_add" in prompt, prompt[:400]
            print("подсказка в системном промпте: есть")

            print("ПРОВЕРКА ПРОЙДЕНА")
        finally:
            for chat_id in (smeta, dogovor):
                db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
                db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())