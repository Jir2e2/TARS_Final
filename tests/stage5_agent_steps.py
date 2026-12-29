"""Этап 5: шаги агента, отказ модели без подмены, сводка сжатия, отчёт.

Проверки идут без платных API: providers.chat и реестр инструментов
подменяются локально.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import agent, config, db, errors, providers, tools  # noqa: E402

FAILURES: list[str] = []

MAIN_MODEL = "deepseek/test-main"
FINAL_TEXT = "Готово: смета и договор собраны."
WRAP_UP_TEXT = "Отчёт: смета готова, договор остался, файл smeta.docx."

executed: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> None:
    temp = Path(tempfile.mkdtemp(prefix="tars_agent_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    db.init_db()


def new_chat() -> int:
    return int(db.execute("INSERT INTO chats (title) VALUES (?)", ("шаги агента",)))


def make_session(chat_id: int, events: list[dict[str, Any]]) -> agent.AgentSession:
    session = agent.AgentSession(chat_id, events.append)
    session.chat = {
        "id": chat_id,
        "model_id": MAIN_MODEL,
        "mode": "do",
        "depth": "fast",
    }
    return session


DEMO_SCHEMAS = [{
    "type": "function",
    "function": {"name": "demo_tool", "parameters": {"type": "object",
                                                    "properties": {}}},
}]


def turn(session: agent.AgentSession) -> None:
    session._agent_turns(
        {"name": "тест"}, MAIN_MODEL, "do", DEMO_SCHEMAS, None, "Системный промпт"
    )


def fake_execute(
    name: str, arguments: dict[str, Any], mode: str = "do", approve: bool = False
) -> tools.ToolResult:
    executed.append(str(name))
    return tools.ToolResult(name=str(name), status="ok", output="инструмент отработал")


def tool_result(model: str, number: int) -> providers.ChatResult:
    result = providers.ChatResult(model=model, finish_reason="tool_calls")
    for index in range(2):
        result.tool_calls.append(
            providers.ToolCall(
                id=f"call_{number}_{index}", name="demo_tool", arguments={"n": number}
            )
        )
    return result


def final_result(model: str, text: str = FINAL_TEXT) -> providers.ChatResult:
    return providers.ChatResult(model=model, text=text, finish_reason="stop")


def add_message(chat_id: int, role: str, content: str) -> None:
    db.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
        (chat_id, role, content),
    )


def run_with(fake_chat, session: agent.AgentSession) -> None:
    real_chat = providers.chat
    real_execute = tools.REGISTRY.execute
    providers.chat = fake_chat  # type: ignore[assignment]
    tools.REGISTRY.execute = fake_execute  # type: ignore[assignment]
    try:
        turn(session)
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
        tools.REGISTRY.execute = real_execute  # type: ignore[assignment]


def settings_case() -> None:
    """Потолок шагов и лимит результата заданы ожидаемо."""
    check(config.AGENT_MAX_STEPS >= 60, f"потолок шагов высокий: {config.AGENT_MAX_STEPS}")
    check(config.TOOL_RESULT_LIMIT >= 12000,
          f"результат инструмента режется позже: {config.TOOL_RESULT_LIMIT}")

    long_output = "я" * (config.TOOL_RESULT_LIMIT + 100)
    handle = tools.Tool(name="stage5_long", description="тест",
                        parameters={"type": "object", "properties": {}},
                        handler=lambda args: long_output)
    real_execute = tools.REGISTRY.execute
    tools.REGISTRY.register(handle)
    try:
        result = tools.REGISTRY.execute("stage5_long", {})
    finally:
        tools.REGISTRY.unregister("stage5_long")
        tools.REGISTRY.execute = real_execute  # type: ignore[assignment]
    check("результат обрезан" in result.output,
          "обрезка результата помечена текстом")
    check(str(config.TOOL_RESULT_LIMIT) in result.output,
          "пометка называет размер обрезки")


def long_loop_case() -> None:
    """Цикл идёт дальше 15 шагов и останавливается на текстовом ответе."""
    events: list[dict[str, Any]] = []
    session = make_session(new_chat(), events)
    session.messages = [{"role": "user", "content": "собери отчёт"}]
    calls = {"n": 0}

    def fake_chat(
        provider, model, messages, tools=None, reasoning_effort=None,
        stream=False, on_event=None, stop=None,
    ) -> providers.ChatResult:
        calls["n"] += 1
        if calls["n"] <= 30:
            return tool_result(model, calls["n"])
        return final_result(model)

    run_with(fake_chat, session)
    check(calls["n"] == 31, "цикл сделал 31 запрос: 30 с вызовами и один финальный")
    # Два одинаковых вызова на шаг: второй получает ссылку на первый,
    # документы не перечитываются по кругу (экономия времени и денег).
    check(len(executed) == 30, "инструменты отработали 30 раз: повторы схлопнуты")
    repeats = [
        item for item in events
        if item.get("type") == "tool"
        and "повтор хода" in str(item.get("output") or "")
    ]
    check(len(repeats) == 30, "второй одинаковый вызов отдал ссылку на первый")
    check(session.steps == 31, "последний шаг 31, а не обрыв на 15")
    check(session.steps <= config.AGENT_MAX_STEPS, "потолок шагов соблюдён")
    answers = [item for item in events if item.get("type") == "message"]
    final = str(answers[-1].get("content") or "") if answers else ""
    check(final.startswith(FINAL_TEXT),
          "финальный текст модели ушёл в чат как ответ агента")
    check("Что проверено:" in final and "demo_tool (" in final,
          "к ответу добавлена строка «Что проверено» с областью показа")
    check(bool(events) and events[-1] == {"type": "done"}, "ход закрыт событием done")


def no_fallback_case() -> None:
    """Отказ модели: подмены нет, пользователь видит понятный текст."""
    calls = {"n": 0}

    def fake_once(
        provider, model, payload, api_key, on_event=None, stop=None
    ) -> providers.ChatResult:
        calls["n"] += 1
        raise errors.ProviderError("Поток ответа прервался.", status=408)

    real_once = providers._chat_once
    providers._chat_once = fake_once  # type: ignore[assignment]
    try:
        try:
            providers.chat({"name": "тест"}, MAIN_MODEL,
                           [{"role": "user", "content": "привет"}])
            check(False, "отказ модели не молчит")
        except errors.ProviderError as exc:
            check("не подменяет модель" in str(exc.message),
                  "ошибка объясняет: программа не подменяет модель")
            check(MAIN_MODEL in str(exc.message), "ошибка называет выбранную модель")
    finally:
        providers._chat_once = real_once  # type: ignore[assignment]
    check(calls["n"] == 1, "резервная модель не вызывается")

    def fake_turn_fail(
        provider, model, payload, api_key, on_event=None, stop=None
    ) -> providers.ChatResult:
        raise errors.ProviderError("Площадка не отвечает.", status=503)

    providers._chat_once = fake_turn_fail  # type: ignore[assignment]
    try:
        events: list[dict[str, Any]] = []
        session = make_session(new_chat(), events)
        session.messages = [{"role": "user", "content": "собери отчёт"}]
        turn(session)
    finally:
        providers._chat_once = real_once  # type: ignore[assignment]
    check(any(item.get("type") == "error" for item in events),
          "пользователь видит ошибку по-русски")
    check(not any(item.get("type") == "note" for item in events),
          "заметок о подмене модели нет")


def compaction_pin_case() -> None:
    """Сводка сжатия всегда первая в истории, даже когда её вытеснили."""
    chat_id = new_chat()
    for index in range(30):
        add_message(chat_id, "user", f"сообщение {index}")
    summary_row = add_message(chat_id, "assistant", "Сжатие сессии\nсводка")
    for index in range(25):
        add_message(chat_id, "user", f"свежее {index}")
    session = agent.AgentSession(chat_id, lambda event: None)
    history = session._history()
    check(history[0].get("content", "").startswith("Сжатие сессии"),
          "сводка сжатия идёт первой")
    check(history[0] not in history[1:], "в теле истории сводка не дублируется")
    check(len([row for row in history
               if "Сжатие сессии" in str(row.get("content") or "")]) == 1,
          "сводка присутствует ровно один раз")

    chat_id = new_chat()
    for index in range(30):
        add_message(chat_id, "user", f"сообщение {index}")
    session = agent.AgentSession(chat_id, lambda event: None)
    history = session._history()
    check(not any("Сжатие сессии" in str(row.get("content") or "")
                  for row in history),
          "без сводки в истории ничего не появляется")


def wrap_up_case() -> None:
    """Потолок шагов: один запрос без инструментов за отчётом."""
    events: list[dict[str, Any]] = []
    session = make_session(new_chat(), events)
    session.messages = [{"role": "user", "content": "доводи до конца"}]
    seen: list[list[dict[str, Any]]] = []

    def fake_chat(
        provider, model, messages, tools=None, reasoning_effort=None,
        stream=False, on_event=None, stop=None,
    ) -> providers.ChatResult:
        seen.append(list(messages))
        return tool_result(model, 1)

    real_chat = providers.chat
    providers.chat = fake_chat  # type: ignore[assignment]
    try:
        turn(session)
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
    check(len(seen) == config.AGENT_MAX_STEPS,
          f"после потолка сделан ровно один лишний запрос: {len(seen)}")
    check(seen[-1][-1].get("content") == agent.WRAP_UP_ASK,
          "последний запрос просит отчёт без инструментов")

    events = []
    session = make_session(new_chat(), events)
    session.messages = [{"role": "user", "content": "доводи до конца"}]

    def fake_always_tools(
        provider, model, messages, tools=None, reasoning_effort=None,
        stream=False, on_event=None, stop=None,
    ) -> providers.ChatResult:
        if tools is None:
            return final_result(model, WRAP_UP_TEXT)
        return tool_result(model, 1)

    run_with(fake_always_tools, session)
    answers = [item for item in events if item.get("type") == "message"]
    check(bool(answers) and answers[-1].get("content") == WRAP_UP_TEXT,
          "отчёт модели ушёл в чат ответом")

    def fake_fail_wrap(
        provider, model, messages, tools=None, reasoning_effort=None,
        stream=False, on_event=None, stop=None,
    ) -> providers.ChatResult:
        if tools is None:
            raise errors.TarsError("Сеть отключена.", step="модель")
        return tool_result(model, 1)

    events = []
    session = make_session(new_chat(), events)
    session.messages = [{"role": "user", "content": "доводи до конца"}]
    run_with(fake_fail_wrap, session)
    answers = [item for item in events if item.get("type") == "message"]
    check(bool(answers)
          and "предела шагов" in answers[-1].get("content", ""),
          "без сети показан текст о пределе шагов")


def main() -> int:
    prepare()
    settings_case()
    long_loop_case()
    no_fallback_case()
    compaction_pin_case()
    wrap_up_case()

    if FAILURES:
        for item in FAILURES:
            print(f"ПРОВАЛ: {item}")
        return 1
    print("ЭТАП 5: ШАГИ АГЕНТА ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())