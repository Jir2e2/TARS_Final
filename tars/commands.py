"""Свои команды чата: имя и текст запроса (таблица chat_commands)."""

from __future__ import annotations

import re
from typing import Any

from . import db, errors

NAME_PATTERN = re.compile(r"^[a-zA-Zа-яА-Я0-9_-]+$")

# Имена встроенных команд чата: своя команда не может их заменить.
BUILTIN_NAMES = ("clear", "help", "skills", "agents")

NAME_LIMIT = 64
PROMPT_LIMIT = 4000


def check_name(name: str) -> str:
    """Проверяет имя команды и возвращает его без начального «/»."""
    cleaned = str(name or "").strip()
    if cleaned.startswith("/"):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        raise errors.TarsError("Укажите имя команды.", step="команды")
    if not NAME_PATTERN.match(cleaned):
        raise errors.TarsError(
            "Имя команды может содержать только буквы, цифры, «_» и «-».",
            step="команды",
        )
    if cleaned.lower() in BUILTIN_NAMES:
        raise errors.TarsError(
            f"Имя «{cleaned}» уже занято встроенной командой. Выберите другое имя.",
            step="команды",
        )
    if len(cleaned) > NAME_LIMIT:
        raise errors.TarsError(
            f"Имя команды длиннее {NAME_LIMIT} символов.", step="команды"
        )
    return cleaned


def check_prompt(prompt: str) -> str:
    """Проверяет текст запроса и возвращает его без лишних пробелов."""
    cleaned = str(prompt or "").strip()
    if not cleaned:
        raise errors.TarsError("Укажите текст команды.", step="команды")
    if len(cleaned) > PROMPT_LIMIT:
        raise errors.TarsError(
            f"Текст команды длиннее {PROMPT_LIMIT} символов.", step="команды"
        )
    return cleaned


def list_commands() -> list[dict[str, Any]]:
    return db.fetch_all("SELECT * FROM chat_commands ORDER BY name COLLATE NOCASE")


def get_command(name: str) -> dict[str, Any] | None:
    """Ищет команду по имени. Регистр букв и «/» в начале не важны."""
    cleaned = str(name or "").strip().lower().lstrip("/")
    if not cleaned:
        return None
    for row in db.fetch_all("SELECT * FROM chat_commands"):
        if str(row["name"]).lower() == cleaned:
            return row
    return None


def save_command(name: str, prompt: str, command_id: int | None = None) -> int:
    """Сохраняет команду. Повторное имя обновляет старую команду."""
    cleaned = check_name(name)
    text = check_prompt(prompt)
    if command_id:
        db.execute(
            "UPDATE chat_commands SET name = ?, prompt = ? WHERE id = ?",
            (cleaned, text, command_id),
        )
        return command_id
    taken = db.fetch_one(
        "SELECT id FROM chat_commands WHERE name = ? COLLATE NOCASE", (cleaned,)
    )
    if taken:
        db.execute(
            "UPDATE chat_commands SET name = ?, prompt = ? WHERE id = ?",
            (cleaned, text, taken["id"]),
        )
        return int(taken["id"])
    return db.execute(
        "INSERT INTO chat_commands (name, prompt) VALUES (?, ?)", (cleaned, text)
    )


def delete_command(command_id: int) -> None:
    db.execute("DELETE FROM chat_commands WHERE id = ?", (command_id,))