"""Маршруты картинок: генерация по описанию и список моделей."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter

from .. import db, errors, imagegen

router = APIRouter(tags=["images"])


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.post("/images")
def create_image(payload: dict[str, Any]) -> dict[str, Any]:
    """Рисует картинку по описанию и возвращает файл со ссылкой."""
    body = payload or {}
    prompt = str(body.get("prompt") or body.get("query") or body.get("text") or "")
    item = imagegen.generate(
        prompt, model=str(body.get("model") or ""), chat_id=_chat_id(body.get("chat_id"))
    )
    return {"ok": True, "item": item, "message": item["message"]}


@router.get("/images/models")
def image_model_list() -> dict[str, Any]:
    models = imagegen.image_models()
    return {"ok": True, "models": models, "count": len(models)}


@router.get("/images/inline/{item_id}")
def image_inline(item_id: int) -> dict[str, Any]:
    """Картинка в ответе для показа в чате, если файл невелик."""
    from pathlib import Path

    from .. import artifacts

    data, name, _ = artifacts.read(item_id)
    if len(data) > 900 * 1024:
        return {"ok": True, "image": "", "message": f"Картинка «{name}» большая."}
    encoded = base64.b64encode(data).decode("ascii")
    return {"ok": True, "image": f"data:image/png;base64,{encoded}", "message": ""}