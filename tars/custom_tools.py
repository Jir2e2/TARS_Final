"""Свои инструменты: имя, описание и запрос для модели (таблица custom_tools).

Инструмент не выполняет код. Он только говорит модели, что сделать:
обработчик возвращает инструкцию, а работу выполняют обычные инструменты.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors

NAME_PATTERN = re.compile(r"^[A-Za-zА-Яа-я0-9_-]+$")
NAME_LIMIT = 64
PROMPT_LIMIT = 4000


def _clean_name(name: str) -> str:
    """Проверяет имя инструмента и возвращает его без начального «/»."""
    from . import tools

    cleaned = str(name or "").strip()
    if cleaned.startswith("/"):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        raise errors.TarsError("Укажите имя инструмента.", step="инструменты")
    if not NAME_PATTERN.match(cleaned):
        raise errors.TarsError(
            "Имя инструмента может содержать только буквы, цифры, «_» и «-».",
            step="инструменты",
        )
    if len(cleaned) > NAME_LIMIT:
        raise errors.TarsError(
            f"Имя инструмента длиннее {NAME_LIMIT} символов.", step="инструменты"
        )
    if tools.REGISTRY.get(cleaned) is not None:
        raise errors.TarsError(
            f"Имя «{cleaned}» уже занято встроенным инструментом. "
            "Выберите другое имя.",
            step="инструменты",
        )
    return cleaned


def check_prompt(prompt: str) -> str:
    cleaned = str(prompt or "").strip()
    if not cleaned:
        raise errors.TarsError(
            "Укажите, что инструмент должен делать.", step="инструменты"
        )
    if len(cleaned) > PROMPT_LIMIT:
        raise errors.TarsError(
            f"Описание работы длиннее {PROMPT_LIMIT} символов.", step="инструменты"
        )
    return cleaned


def list_tools() -> list[dict[str, Any]]:
    return db.fetch_all("SELECT * FROM custom_tools ORDER BY name COLLATE NOCASE")


def get_tool(name: str) -> dict[str, Any] | None:
    cleaned = str(name or "").strip().lower().lstrip("/")
    if not cleaned:
        return None
    for row in list_tools():
        if str(row["name"]).lower() == cleaned:
            return row
    return None


def get_tool_by_id(tool_id: int) -> dict[str, Any] | None:
    return db.fetch_one("SELECT * FROM custom_tools WHERE id = ?", (tool_id,))


def save_tool(
    name: str,
    description: str,
    prompt: str,
    read_only: bool = False,
    tool_id: int | None = None,
) -> int:
    """Сохраняет свой инструмент. Повторное имя обновляет старый инструмент."""
    cleaned = _clean_name(name)
    text = check_prompt(prompt)
    note = str(description or "").strip()
    if tool_id:
        db.execute(
            "UPDATE custom_tools SET name = ?, description = ?, prompt = ?, "
            "read_only = ? WHERE id = ?",
            (cleaned, note, text, 1 if read_only else 0, tool_id),
        )
        return tool_id
    taken = get_tool(cleaned)
    if taken:
        db.execute(
            "UPDATE custom_tools SET name = ?, description = ?, prompt = ?, "
            "read_only = ? WHERE id = ?",
            (cleaned, note, text, 1 if read_only else 0, taken["id"]),
        )
        return int(taken["id"])
    return db.execute(
        "INSERT INTO custom_tools (name, description, prompt, read_only) "
        "VALUES (?, ?, ?, ?)",
        (cleaned, note, text, 1 if read_only else 0),
    )


def delete_tool(tool_id: int) -> None:
    db.execute("DELETE FROM custom_tools WHERE id = ?", (tool_id,))


def make_handler(name: str, description: str, prompt: str):
    """Возвращает обработчик, который отдаёт модели инструкцию с запросом."""

    def handler(args: dict[str, Any]) -> str:
        return (
            f"Инструмент «{name}»: {description or 'без описания'}. "
            f"Выполни по шагам: {prompt}"
        )

    return handler


def load_into(registry) -> int:
    """Добавляет сохранённые инструменты в реестр. Занятые имена не трогает."""
    from . import tools

    added = 0
    for row in list_tools():
        if registry.get(row["name"]) is not None:
            continue
        registry.register(
            tools.Tool(
                name=row["name"],
                description=str(row["description"] or "")[:500],
                parameters={"type": "object", "properties": {}},
                handler=make_handler(
                    row["name"], row["description"], row["prompt"]
                ),
                dangerous=False,
                read_only=bool(row["read_only"]),
                kind="custom",
            )
        )
        added += 1
    return added