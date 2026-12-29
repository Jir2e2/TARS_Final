"""Список задач чата: план большой работы и отметки о сделанном.

Список лежит в базе по chat_id: у каждого чата свой план. Инструмент
todo_write перезаписывает список целиком, todo_read показывает его
отметками «- [ ]» и «- [x]», чтобы ход работы был виден прямо в чате.
Номер чата подставляет сама программа: модель его не видит и не может
подменить.
"""

from __future__ import annotations

from typing import Any

from . import db, errors

# Предел пунктов: список это план, а не бесконечный журнал.
TODO_LIMIT = 50

EMPTY_LIST = "Список задач пуст. Скажите, что сделать, и программа составит план."
NO_CHAT = (
    "Список задач привязан к чату, а чат не выбран. "
    "Напишите просьбу в чате: номер чата программа подставит сама."
)


def _chat_id(args: dict[str, Any]) -> int:
    """Номер чата из аргументов: его добавляет агент перед вызовом."""
    raw = (args or {}).get("chat_id")
    if raw is None or str(raw).strip() == "":
        raise errors.TarsError(NO_CHAT, step="список задач")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise errors.TarsError(NO_CHAT, step="список задач") from exc


def _items(raw: Any) -> list[dict[str, Any]]:
    """Пункты из аргументов: строки или объекты {text, done}."""
    if raw is None:
        return []
    values = raw if isinstance(raw, (list, tuple)) else [raw]
    items: list[dict[str, Any]] = []
    for value in values:
        if isinstance(value, dict):
            text = str(value.get("text") or value.get("title") or "").strip()
            done = bool(value.get("done"))
        else:
            text = str(value or "").strip()
            done = False
        if text:
            items.append({"text": text[:500], "done": done})
    return items


def _rows(chat_id: int) -> list[dict[str, Any]]:
    return db.fetch_all(
        "SELECT text, done FROM chat_todos WHERE chat_id = ? "
        "ORDER BY position, id",
        (chat_id,),
    )


def _render(chat_id: int) -> str:
    """Список в markdown-виде: отметка «- [x]» у сделанного видна в чате."""
    rows = _rows(chat_id)
    if not rows:
        return EMPTY_LIST
    lines = [f"Задач в списке: {len(rows)}"]
    for row in rows:
        mark = "x" if row["done"] else " "
        lines.append(f"- [{mark}] {row['text']}")
    left = sum(1 for row in rows if not row["done"])
    lines.append(f"Осталось: {left}")
    return "\n".join(lines)


def todo_write(args: dict[str, Any]) -> str:
    """Перезаписывает список задач чата и показывает его отметками."""
    chat_id = _chat_id(args)
    items = _items((args or {}).get("items"))
    if len(items) > TODO_LIMIT:
        raise errors.TarsError(
            f"Пунктов больше {TODO_LIMIT}. Оставьте главные шаги, "
            "остальное программа сделает без списка.",
            step="список задач",
        )
    db.execute("DELETE FROM chat_todos WHERE chat_id = ?", (chat_id,))
    for position, item in enumerate(items):
        db.execute(
            "INSERT INTO chat_todos (chat_id, text, done, position) "
            "VALUES (?, ?, ?, ?)",
            (chat_id, item["text"], 1 if item["done"] else 0, position),
        )
    if not items:
        return "Список задач очищен."
    return _render(chat_id)


def todo_read(args: dict[str, Any]) -> str:
    """Показывает список задач чата с отметками о выполненных пунктах."""
    return _render(_chat_id(args))


TOOLS = (
    {
        "name": "todo_write",
        "description": (
            "Перезаписывает список задач чата: план большой работы шагами. "
            "Вызывай на сложную задачу до начала работы, затем отмечай "
            "сделанное повторным вызовом. Список виден в чате."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "description": (
                        "Пункты плана: строки или объекты {\"text\": «…», "
                        "\"done\": true}"
                    ),
                },
            },
            "required": ["items"],
        },
        "handler": todo_write,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "todo_read",
        "description": (
            "Показывает список задач чата с отметками «- [x]» о выполненных "
            "пунктах. Вызывай, чтобы сверить план с деланием."
        ),
        "parameters": {"type": "object", "properties": {}},
        "handler": todo_read,
        "dangerous": False,
        "read_only": True,
    },
)