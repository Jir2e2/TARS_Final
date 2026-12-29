"""Маршруты своих команд: список, сохранение, правка, удаление.

Адрес /api/commands уже занимал встроенный запуск команд (/clear, /help) с
телом {"text": ...}. Чтобы оба способа работали, тело с ключом «name»
сохраняет свою команду, а всё остальное уходит во встроенный запуск.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import commands as cmd, db, errors
from . import routes_chats

router = APIRouter(tags=["commands"])


def _command(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "prompt": row["prompt"],
        "created_at": row["created_at"],
    }


@router.get("/commands")
def list_commands() -> dict[str, Any]:
    return {"ok": True, "commands": cmd.list_commands()}


@router.post("/commands")
def create_command(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if "name" not in payload:
        return routes_chats.run_command(payload)
    command_id = cmd.save_command(
        payload.get("name") or "", payload.get("prompt") or ""
    )
    row = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    if row is None:
        raise errors.TarsError("Команда не сохранилась.", step="команды")
    return {"ok": True, "command": _command(row)}


@router.put("/commands/{command_id}")
def update_command(command_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    if row is None:
        raise errors.TarsError("Команда не найдена.", step="команды")
    cmd.save_command(
        payload.get("name") or row["name"],
        payload.get("prompt") or row["prompt"],
        command_id,
    )
    fresh = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    return {"ok": True, "command": _command(fresh or row)}


@router.delete("/commands/{command_id}")
def delete_command(command_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM chat_commands WHERE id = ?", (command_id,))
    if row is None:
        raise errors.TarsError("Команда не найдена.", step="команды")
    cmd.delete_command(command_id)
    return {"ok": True}