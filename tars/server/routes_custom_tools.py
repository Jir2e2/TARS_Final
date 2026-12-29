"""Маршруты своих инструментов: список, сохранение, удаление."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import custom_tools, errors, tools

router = APIRouter(tags=["custom_tools"])


@router.get("/custom_tools")
def list_custom_tools() -> dict[str, Any]:
    return {"ok": True, "tools": custom_tools.list_tools()}


@router.post("/custom_tools")
def create_custom_tool(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    tool_id = custom_tools.save_tool(
        payload.get("name") or "",
        payload.get("description") or "",
        payload.get("prompt") or "",
        read_only=bool(payload.get("read_only")),
    )
    row = custom_tools.get_tool_by_id(tool_id)
    if row is None:
        raise errors.TarsError("Инструмент не сохранился.", step="инструменты")
    custom_tools.load_into(tools.REGISTRY)
    return {"ok": True, "tool": row}


@router.delete("/custom_tools/{tool_id}")
def delete_custom_tool(tool_id: int) -> dict[str, Any]:
    row = custom_tools.get_tool_by_id(tool_id)
    if row is None:
        raise errors.TarsError("Инструмент не найден.", step="инструменты")
    custom_tools.delete_tool(tool_id)
    tools.REGISTRY.unregister(row["name"])
    return {"ok": True}