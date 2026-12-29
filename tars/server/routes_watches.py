"""Маршруты слежения за закупками: список, создание, пауза, удаление."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import scheduler

router = APIRouter(tags=["watches"])


@router.get("/watches")
def watches_list() -> dict[str, Any]:
    """Список слежений с состоянием и временем последней проверки."""
    return {"ok": True, "watches": scheduler.list_watches()}


@router.post("/watches")
def watches_create(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Сохраняет слежку: слова поиска или номер шаблона."""
    body = payload or {}
    watch = scheduler.create_watch(
        name=str(body.get("name") or ""),
        query=str(body.get("query") or ""),
        template_id=str(body.get("template_id") or ""),
        region=str(body.get("region") or ""),
        frequency=str(body.get("frequency") or ""),
        email=body.get("email"),
    )
    return {"ok": True, "watch": watch, "text": scheduler.watch_created_text(watch)}


@router.put("/watches/{watch_id}")
def watches_update(watch_id: int,
                   payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Меняет слежку: пауза, название, слова, частоту, письмо."""
    body = payload or {}
    watch = scheduler.update_watch(
        watch_id,
        name=body.get("name"),
        query=body.get("query"),
        template_id=body.get("template_id"),
        region=body.get("region"),
        frequency=body.get("frequency"),
        email=body.get("email"),
        active=body.get("active"),
    )
    return {"ok": True, "watch": watch, "text": scheduler.watch_state_text(watch)}


@router.delete("/watches/{watch_id}")
def watches_delete(watch_id: int) -> dict[str, Any]:
    """Убирает слежку из списка."""
    scheduler.delete_watch(watch_id)
    return {"ok": True, "text": "Слежение удалено. Программа его больше не проверяет."}