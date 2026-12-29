"""Маршруты документов: сборка по схеме, сборка по просьбе, скачивание, превью."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response

from .. import artifacts, db, errors
from ..builders import docgen, schema

router = APIRouter(tags=["docs"])


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.post("/docs")
def create_doc(payload: dict[str, Any]) -> dict[str, Any]:
    """Собирает документ по описанию (схеме) и возвращает карточку файла."""
    body = payload or {}
    chat_id = _chat_id(body.get("chat_id"))
    description = body.get("schema") or body.get("document") or body
    item = docgen.build(description, chat_id=chat_id, source="schema")
    return {"ok": True, "item": item, "artifacts": [item], "message": item["message"]}


@router.post("/docs/build")
def build_doc(payload: dict[str, Any]) -> dict[str, Any]:
    """Собирает документ по просьбе словами: структуру выбирает модель."""
    from .. import models_catalog, providers

    body = payload or {}
    ask = str(body.get("query") or body.get("text") or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, какой документ нужен, например «договор на поставку кабеля».",
            step="документ",
        )
    chat_id = _chat_id(body.get("chat_id"))
    description = docgen.schema_from_text(ask, chat_id)
    item = docgen.build(description, chat_id=chat_id, source="text", ask=ask)
    return {"ok": True, "item": item, "artifacts": [item], "message": item["message"]}


@router.get("/artifacts")
def list_artifacts(chat_id: int | None = None, kind: str = "",
                   limit: int = 50) -> dict[str, Any]:
    items = artifacts.list_items(chat_id=_chat_id(chat_id), kind=kind, limit=limit)
    return {"ok": True, "count": len(items), "artifacts": items, "items": items}


@router.get("/artifacts/{item_id}")
def get_artifact(item_id: int) -> dict[str, Any]:
    return {"ok": True, "item": artifacts.get(item_id)}


@router.get("/artifacts/{item_id}/download")
def download_artifact(item_id: int) -> Response:
    """Отдаёт файл на скачивание: и в телефоне, и в окне программы."""
    data, name, mime = artifacts.read(item_id)
    from urllib.parse import quote

    header = f"attachment; filename*=UTF-8''{quote(name)}"
    return Response(
        content=data,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": header},
    )


@router.get("/artifacts/{item_id}/preview")
def preview_artifact(item_id: int) -> Response:
    """Отдаёт картинку первой страницы для превью."""
    data, mime = artifacts.preview(item_id)
    return Response(content=data, media_type=mime)


@router.delete("/artifacts/{item_id}")
def delete_artifact(item_id: int) -> dict[str, Any]:
    artifacts.get(item_id)
    artifacts.delete(item_id)
    return {"ok": True, "message": "Файл убран из списка."}


@router.get("/docs/formats")
def doc_formats() -> dict[str, Any]:
    """Список форматов и элементов схемы: для проверки и отладки."""
    return {
        "ok": True,
        "formats": schema.FORMATS,
        "elements": schema.ELEMENTS,
        "fonts": fonts_state(),
    }


def fonts_state() -> Any:
    from .. import fonts

    return fonts.state()