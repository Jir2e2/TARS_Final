"""Проверка интерактивных инструментов: вопрос, ключ, модель и ответ из чата.

Тест работает без провайдеров модели: обработчики вызываются через реестр, а
поток ответа замышан фейком providers.chat. Значения ключей не проверяем:
на экран уходит только маска.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import agent, config, db, providers, secrets  # noqa: E402
from tars import tools  # noqa: E402
from tars.server.app import create_app  # noqa: E402

# Команды, которые должны работать через POST /api/chat/stream.
SLASH_COMMANDS = [
    "/model", "/keys", "/connect", "/fast", "/deep", "/do", "/advise",
    "/tenders", "/memory", "/backup", "/help", "/clear", "/compact",
    "/skills",
]

# Модели, которые вставляем в таблицу models напрямую: провайдер не нужен.
TEST_MODELS = [
    {"model_id": "test-model-fast", "name": "Тест быстрый", "provider_id": 1},
    {"model_id": "test-model-deep", "name": "Тест глубокий", "provider_id": 1},
]


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        mark = "ок  " if condition else "ПРОВАЛ"
        print(f"{mark}: {message}")
        if not condition:
            self.failures.append(message)
        return condition


def fake_chat(state: dict[str, Any]):
    """Заменитель providers.chat: первый ответ просит вопрос, второй — текст."""

    def call(provider, model, messages, **kwargs):
        if not state["asked"]:
            state["asked"] = True
            return providers.ChatResult(
                tool_calls=[
                    providers.ToolCall(
                        id="call_1",
                        name="question",
                        arguments={
                            "questions": [
                                {
                                    "question": "Какой шаблон взять?",
                                    "options": ["Договор", "Акт"],
                                }
                            ]
                        },
                    )
                ],
                model=model,
                finish_reason="tool_calls",
            )
        return providers.ChatResult(
            text="Готово, отвечаю по шаблону.", model=model, finish_reason="stop"
        )

    return call


def route_checks(checks: Checks) -> None:
    """Проверка маршрутов чата: команды и ответ агента без ожидания."""
    import httpx
    import uvicorn

    chat_id = db.execute("INSERT INTO chats (title) VALUES (?)", ("маршруты",))

    config.ensure_dirs()
    port = config.find_free_port()
    app = create_app()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=url, timeout=60) as client:
            for _ in range(60):
                try:
                    if client.get("/api/health", timeout=5).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.25)
            for command in SLASH_COMMANDS:
                response = client.post(
                    "/api/chat/stream", json={"chat_id": chat_id, "text": command}
                )
                body = response.text
                data = _frames(body)
                checks.ok(response.status_code == 200,
                          f"команда {command}: ответ {response.status_code}")
                checks.ok(any(item.get("type") == "message" for item in data)
                          or any(item.get("type") == "question" for item in data),
                          f"команда {command}: событие ответа")
                if command == "/model":
                    question = next(
                        (item for item in data if item.get("type") == "question"), None
                    )
                    checks.ok(question is not None and bool(question.get("options")),
                              "команда /model: кнопки моделей")
            # Ответ без ожидания: понятная ошибка, а не молчание.
            response = client.post(
                "/api/chat/answer",
                json={"chat_id": chat_id, "value": "тест", "kind": "question"},
            )
            data = _frames(response.text)
            checks.ok(response.status_code == 200,
                      f"/api/chat/answer: ответ {response.status_code}")
            checks.ok(any(item.get("type") == "error" for item in data),
                      "/api/chat/answer без ожидания: событие error")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))


def _frames(body: str) -> list[dict[str, Any]]:
    """События SSE из ответа маршрута: «event: .../data: {...}»."""
    events: list[dict[str, Any]] = []
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                events.append(json.loads(line[5:].strip()))
            except ValueError:
                continue
    return events


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    checks = Checks()

    saved_model = db.fetch_one("SELECT value FROM settings WHERE key = 'model_id'")
    real_chat = providers.chat
    for item in TEST_MODELS:
        db.execute(
            "INSERT OR REPLACE INTO models (provider_id, model_id, name) "
            "VALUES (?, ?, ?)",
            (item["provider_id"], item["model_id"], item["name"]),
        )
    state: dict[str, Any] = {"asked": False}
    providers.chat = fake_chat(state)  # type: ignore[assignment]
    chat_id = 0
    try:
        # 1. Инструмент вопроса: pending_question с кнопками.
        result = tools.REGISTRY.execute(
            "question",
            {
                "questions": [
                    {
                        "question": "Какой шаблон взять?",
                        "options": [
                            {"label": "Договор", "description": "поставки"},
                            "Акт",
                        ],
                    }
                ]
            },
            mode="do",
        )
        checks.ok(result.status == "pending_question",
                  f"question: статус {result.status}")
        labels = [str(item.get("label")) for item in result.options]
        checks.ok(labels == ["Договор", "Акт"],
                  f"question: кнопки {labels}")
        checks.ok("Какой шаблон" in result.question,
                  "question: текст вопроса сохранён")

        # 2. Имя ключа не из белого списка — отказ.
        denied = tools.REGISTRY.execute(
            "request_secret", {"name": "ЧУЖОЙ_КЛЮЧ"}, mode="do"
        )
        checks.ok(denied.status == "error",
                  f"request_secret с чужим именем: {denied.status}")
        checks.ok("не из списка" in denied.output,
                  f"request_secret отказ по-русски: {denied.output.splitlines()[0]}")

        # 3. Имя ключа из белого списка — pending_secret.
        asked = tools.REGISTRY.execute(
            "request_secret",
            {"name": "ROUTERAI_API_KEY", "reason": "нужен для провайдера"},
            mode="do",
        )
        checks.ok(asked.status == "pending_secret",
                  f"request_secret: статус {asked.status}")
        checks.ok(asked.secret == "ROUTERAI_API_KEY",
                  f"request_secret: имя ключа {asked.secret}")
        checks.ok("провайдера" in asked.question,
                  "request_secret: причина показана")

        # 4. Список моделей отмечает текущую.
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
            ("test-model-deep",),
        )
        listing = tools.REGISTRY.execute("models", {"query": "test-model"}, mode="do")
        checks.ok("test-model-fast" in listing.output
                  and "test-model-deep" in listing.output,
                  f"models: список моделей ({listing.output.splitlines()[0]})")
        checks.ok("текущая" in listing.output,
                  "models: текущая модель отмечена")
        filtered = tools.REGISTRY.execute(
            "models", {"query": "test-model-deep"}, mode="do"
        )
        checks.ok("test-model-fast" not in filtered.output
                  and "test-model-deep" in filtered.output,
                  "models: поиск по подстроке работает")

        # 5. Выбор модели сохраняется в настройках.
        chosen = tools.REGISTRY.execute(
            "select_model", {"model_id": "test-model-fast"}, mode="do"
        )
        row = db.fetch_one("SELECT value FROM settings WHERE key = 'model_id'")
        checks.ok(row is not None and row["value"] == "test-model-fast",
                  f"select_model: настройка settings.model_id = "
                  f"{(row or {}).get('value')}")
        checks.ok(chosen.status == "ok" and "включена" in chosen.output,
                  f"select_model: {chosen.output}")
        unknown = tools.REGISTRY.execute(
            "select_model", {"model_id": "нет-такой-модели"}, mode="do"
        )
        checks.ok("нет в списке провайдера" in unknown.output,
                  f"select_model без молчаливой подмены: {unknown.output}")
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
            ("test-model-fast",),
        )

        # 6. Поток ответа: вопрос агенту, затем ответ пользователя.
        chat_id = db.execute("INSERT INTO chats (title) VALUES (?)",
                             ("интерактив",))
        events: list[dict[str, Any]] = []
        agent.run_chat(chat_id, "Возьми шаблон", events.append)
        question = next((item for item in events if item["type"] == "question"), None)
        checks.ok(question is not None, "поток: событие question пришло")
        if question:
            checks.ok(bool(question.get("options")),
                      f"поток: у вопроса кнопки "
                      f"{[i.get('label') for i in question.get('options') or []]}")
        session = agent.SESSIONS.get(chat_id)
        checks.ok(session is not None and session.waiting is not None
                  and session.waiting.get("kind") == "question",
                  "поток: сессия ждёт ответа (pending_question)")
        waited = dict(session.waiting or {})

        events = []
        agent.answer_chat(chat_id, "Договор", events.append)
        answer_messages = [
            item for item in session.messages if item.get("role") == "tool"
        ]
        checks.ok(any("Ответ пользователя: Договор" in str(item.get("content"))
                      for item in answer_messages),
                  "answer: в messages появился ответ пользователя")
        checks.ok(session.waiting is None, "answer: ожидание сброшено")
        done = [item for item in events if item["type"] == "done"]
        checks.ok(bool(done), "answer: ход продолжен и закрыт событием done")
        final = next((item.get("content", "") for item in events
                      if item["type"] == "message"), "")
        checks.ok("Готово" in final, f"answer: агент ответил после ответа ({final[:40]})")

        # 7. Ответ на вопрос, заданного напрямую: waiting выставили вручную.
        session.waiting = {
            "id": "call_2",
            "name": "question",
            "args": {"questions": [{"question": "Уточнить?"}]},
            "kind": "question",
            "question": "Уточнить?",
            "options": [],
            "secret": "",
        }
        session.messages = session.messages + [
            {"role": "assistant", "content": "Спрашиваю.", "tool_calls": None}
        ]
        events = []
        agent.answer_chat(chat_id, "тест", events.append)
        last_tool = [item for item in session.messages if item.get("role") == "tool"][-1]
        checks.ok("Ответ пользователя: тест" in str(last_tool.get("content")),
                  "answer: ручное ожидание ответа закрылось")
        checks.ok(last_tool.get("tool_call_id") == "call_2",
                  "answer: ответ привязан к вызову инструмента")

        # 8. Ответ без ожидания: понятная ошибка, а не молчание.
        events = []
        agent.answer_chat(chat_id, "ещё раз", events.append)
        error = next((item for item in events if item["type"] == "error"), None)
        checks.ok(error is not None, "answer без ожидания: событие error")

        # 9. Ключ: в ответе модели только маска, значение уходит в secrets.
        secret_name = "PROVIDER_TEST_KEY"
        secret_value = "dummy-7890"
        session.waiting = {
            "id": "call_3",
            "name": "request_secret",
            "args": {"name": secret_name, "reason": "проверка"},
            "kind": "secret",
            "question": "Вставьте ключ",
            "options": [],
            "secret": secret_name,
        }
        events = []
        agent.answer_chat(chat_id, secret_value, events.append)
        stored = secrets.get_value(secret_name)
        checks.ok(stored == secret_value, "secret: значение сохранено в secrets")
        reply = ""
        for item in session.messages:
            if item.get("role") == "tool" and item.get("tool_call_id") == "call_3":
                reply = str(item.get("content") or "")
        checks.ok("установлен" in reply and "7890" in reply,
                  f"secret: в ответе только маска ({reply})")
        checks.ok(secret_value not in reply, "secret: значение ключа не напечатано")
        rows = db.fetch_all(
            "SELECT content, tool_result FROM messages WHERE chat_id = ? "
            "AND role = 'tool'", (chat_id,)
        )
        checks.ok(
            all(secret_value not in str(row.get("content") or "")
                and secret_value not in str(row.get("tool_result") or "")
                for row in rows),
            "secret: значение ключа не попало в историю чата",
        )
        secrets.delete_value(secret_name)
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
        if saved_model is None:
            db.execute("DELETE FROM settings WHERE key = 'model_id'")
        else:
            db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
                (saved_model["value"],),
            )
        for item in TEST_MODELS:
            db.execute("DELETE FROM models WHERE model_id = ?", (item["model_id"],))
        if chat_id:
            db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
            db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))

    route_checks(checks)

    if checks.failures:
        print("\nПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("\nВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())