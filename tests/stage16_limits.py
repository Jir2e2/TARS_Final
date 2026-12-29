"""Потолки шагов: мягкий предел продолжает ход по плану, жёсткий его останавливает.

Тест идёт без платных API: providers.chat подменяется заглушкой, инструмент
исполняется настоящим реестром. База настоящая, поэтому чаты, сообщения и
списки задач тест убирает за собой.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    agent,
    config,
    db,
    providers,
    secrets,
    tools,
)

TOOL_NAME = "stage16_noop"

TODOS = [
    "Собрать смету",
    "Подготовить договор",
    "Отправить письмо заказчику",
]


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        print(("ок  " if condition else "ПРОВАЛ ") + message)
        if not condition:
            self.failures.append(message)
        return condition


def stub_chat(state: dict[str, Any]):
    """Заглушка providers.chat: каждый шаг просит безобидный инструмент.

    На мягком пределе ход должен идти дальше сам, поэтому ответа без вызова
    инструмента здесь не бывает: иначе цикл закончился бы на первом шаге.
    """

    def call(provider, model, messages, **kwargs):
        state["calls"] += 1
        return providers.ChatResult(
            tool_calls=[
                providers.ToolCall(
                    id=f"call_{state['calls']}",
                    name=TOOL_NAME,
                    arguments={"n": state["calls"]},
                )
            ],
            model=model,
            finish_reason="tool_calls",
        )

    return call


def make_tool() -> tools.Tool:
    """Безобидный инструмент: отмечает шаг, ничего не меняет в системе."""
    return tools.Tool(
        name=TOOL_NAME,
        description="Тестовый инструмент: отмечает шаг работы.",
        parameters={
            "type": "object",
            "properties": {"n": {"type": "integer"}},
        },
        handler=lambda args: f"шаг {args.get('n')} отработан",
        dangerous=False,
        read_only=True,
    )


def run_turn(chat_id: int, state: dict[str, Any], checks: Checks) -> list[dict]:
    """Один ход целиком: события SSE и шаги сессии."""
    events: list[dict] = []
    agent.run_chat(chat_id, "Доведи работу до конца", events.append)
    session = agent.SESSIONS.get(chat_id)
    checks.ok(
        session is not None and session.steps > 0,
        "сессия хода сохранилась и сделала шаги",
    )
    state["steps"] = session.steps if session else 0
    state["events"] = events
    return events


def messages(chat_id: int, role: str | None = None) -> list[dict[str, Any]]:
    if role is None:
        rows = db.fetch_all(
            "SELECT role, content, steps FROM messages WHERE chat_id = ? "
            "ORDER BY id",
            (chat_id,),
        )
    else:
        rows = db.fetch_all(
            "SELECT role, content, steps FROM messages WHERE chat_id = ? "
            "AND role = ? ORDER BY id",
            (chat_id, role),
        )
    return [dict(row) for row in rows]


def no_plan_case(checks: Checks) -> None:
    """Список задач пуст: ход встаёт ровно на мягком пределе, без продолжения."""
    state: dict[str, Any] = {"calls": 0}
    chat_id = db.execute(
        "INSERT INTO chats (title) VALUES (?)", ("stage16 без плана",)
    )
    real_chat = providers.chat
    providers.chat = stub_chat(state)  # type: ignore[assignment]
    try:
        events = run_turn(chat_id, state, checks)
    finally:
        providers.chat = real_chat  # type: ignore[assignment]

    soft = config.AGENT_MAX_STEPS
    checks.ok(
        state["steps"] == soft,
        f"ход без списка задач встал на мягком пределе: {state['steps']}",
    )
    notes = [
        item for item in events
        if item.get("type") == "message" and "Продолжаю по плану" in str(item.get("content"))
    ]
    checks.ok(not notes, "без списка задач пометки «Продолжаю по плану» нет")
    chat_rows = messages(chat_id, "chat")
    checks.ok(not chat_rows, "без списка задач заметки программы в базе нет")
    last = messages(chat_id)[-1] if messages(chat_id) else {}
    steps = db.loads(last.get("steps"), {}) if last else {}
    checks.ok(
        isinstance(steps, dict) and steps.get("wrap_up") is True,
        "последнее сообщение хода собрано из отчёта по потолку",
    )
    wrap = next(
        (item for item in events if item.get("type") == "message"
         and "предела шагов" in str(item.get("content"))),
        None,
    )
    checks.ok(
        wrap is not None and str(soft) in str(wrap.get("content")),
        "отчёт называет предел шагов",
    )
    step_events = [item["step"] for item in events if item.get("type") == "step"]
    checks.ok(
        step_events == list(range(1, soft + 1)),
        "шаги пронумерованы подряд от 1 до предела",
    )


def plan_case(checks: Checks) -> None:
    """Три незакрытых пункта: ход идёт дальше сам и встаёт на жёстком пределе."""
    state: dict[str, Any] = {"calls": 0}
    chat_id = db.execute(
        "INSERT INTO chats (title) VALUES (?)", ("stage16 с планом",)
    )
    for position, text in enumerate(TODOS):
        db.execute(
            "INSERT INTO chat_todos (chat_id, text, done, position) "
            "VALUES (?, ?, 0, ?)",
            (chat_id, text, position),
        )
    real_chat = providers.chat
    providers.chat = stub_chat(state)  # type: ignore[assignment]
    try:
        events = run_turn(chat_id, state, checks)
    finally:
        providers.chat = real_chat  # type: ignore[assignment]

    soft = config.AGENT_MAX_STEPS
    hard = soft * agent.AGENT_HARD_TURNS
    checks.ok(
        state["steps"] == hard,
        f"ход с планом встал на жёстком пределе: {state['steps']}",
    )
    checks.ok(
        state["steps"] > soft,
        "ход прошёл мягкий предел и не остановился на нём",
    )
    notes = [
        item for item in events
        if item.get("type") == "message" and "Продолжаю по плану" in str(item.get("content"))
    ]
    checks.ok(
        len(notes) == (hard // soft) - 1,
        f"пометка «Продолжаю по плану» вышла на каждой границе мягкого предела: {len(notes)}",
    )
    first = str(notes[0].get("content")) if notes else ""
    checks.ok(
        first.startswith("Продолжаю по плану. Осталось: 3 — "),
        f"пометка называет остаток и пункты: {first[:80]!r}",
    )
    checks.ok(
        "Собрать смету" in first and "Подготовить договор" in first,
        "пометка перечисляет пункты списка задач",
    )
    chat_rows = messages(chat_id, "chat")
    checks.ok(
        len(chat_rows) == len(notes),
        "пометки сохранены в базе с ролью «chat»",
    )
    checks.ok(
        all("Продолжаю по плану" in str(row["content"]) for row in chat_rows),
        "в базе лежат именно пометки о продолжении",
    )
    # Роль «chat» не попадает модели в историю: _row_to_message её пропускает.
    session = agent.AgentSession(chat_id, lambda event: None)
    history = session._history()
    checks.ok(
        not any("Продолжаю по плану" in str(item.get("content") or "")
                for item in history),
        "модель не видит пометку в истории",
    )
    wrap = next(
        (item for item in events if item.get("type") == "message"
         and "предела шагов" in str(item.get("content"))),
        None,
    )
    wrap_text = str(wrap.get("content")) if wrap else ""
    checks.ok(
        "Осталось по списку задач:" in wrap_text and "нет" not in wrap_text,
        f"отчёт называет остаток по списку задач: {wrap_text[:120]!r}",
    )
    for text in TODOS:
        checks.ok(
            text in wrap_text,
            f"в отчёте назван пункт «{text}»",
        )
    done_rows = db.fetch_all(
        "SELECT text FROM chat_todos WHERE chat_id = ? AND done = 0",
        (chat_id,),
    )
    checks.ok(len(done_rows) == 3, "пункты списка остались незакрытыми")


def hard_limit_constant(checks: Checks) -> None:
    """Жёсткий предел считается от мягкого и не сжигает шаги бесконечно."""
    checks.ok(
        isinstance(agent.AGENT_HARD_TURNS, int) and agent.AGENT_HARD_TURNS > 1,
        f"AGENT_HARD_TURNS задан и больше мягкого предела: {agent.AGENT_HARD_TURNS}",
    )
    checks.ok(
        agent.AGENT_HARD_TURNS * config.AGENT_MAX_STEPS > config.AGENT_MAX_STEPS,
        "жёсткий потолок выше мягкого",
    )


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    
    checks = Checks()
    handle = make_tool()
    tools.REGISTRY.register(handle)
    title_plan = "stage16 с планом"
    title_none = "stage16 без плана"
    try:
        hard_limit_constant(checks)
        no_plan_case(checks)
        plan_case(checks)
    finally:
        tools.REGISTRY.unregister(TOOL_NAME)
        for title in (title_plan, title_none):
            rows = db.fetch_all("SELECT id FROM chats WHERE title = ?", (title,))
            for row in rows:
                chat_id = int(row["id"])
                db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
                db.execute("DELETE FROM chat_todos WHERE chat_id = ?", (chat_id,))
                db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
                agent.SESSIONS.pop(chat_id, None)

    if checks.failures:
        print("\nПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("\nПОТОЛКИ ШАГОВ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())