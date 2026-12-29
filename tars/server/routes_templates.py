"""Маршруты своих шаблонов документов: загрузка, список, удаление, заполнение."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile

from .. import db, errors, templates

router = APIRouter(tags=["templates"])


def _chat_id(value: Any) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.get("/templates")
def list_templates() -> dict[str, Any]:
    """Список загруженных шаблонов с найденными полями."""
    items = templates.list_items()
    return {
        "ok": True,
        "count": len(items),
        "templates": items,
        "items": items,
    }


@router.post("/templates")
async def upload_template(
    name: str = Form(""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Загружает бланк DOCX и запоминает его поля {{...}}."""
    data = await file.read()
    filename = file.filename or ""
    if not filename.lower().endswith(templates.DOCX_SUFFIX):
        raise errors.TarsError(templates.FORMAT_ERROR, step="шаблон")
    saved = templates.save((name or "").strip() or Path(filename).stem,
                           filename, data)
    fields = ", ".join(saved["placeholders"]) or "поля не заданы"
    return {
        "ok": True,
        "message": (
            f"Шаблон «{saved['name']}» загружен. Поля: {fields}. "
            "Метки {{...}} в бланке программа заменит на значения."
        ),
        "template": saved,
        "templates": templates.list_items(),
    }


@router.delete("/templates/{template_id}")
def delete_template(template_id: int) -> dict[str, Any]:
    templates.get(template_id)
    templates.delete(template_id)
    return {"ok": True, "message": "Шаблон удалён."}


@router.post("/templates/{template_id}/fill")
def fill_template(template_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Собирает документ по шаблону: карточка файла и ссылка на скачивание."""
    body = payload or {}
    task = str(body.get("task") or body.get("query") or "").strip()
    item = templates.fill(
        template_id, task, chat_id=_chat_id(body.get("chat_id"))
    )
    return {"ok": True, "item": item, "artifacts": [item], "message": item["message"]}