"""Маршруты базы знаний: поиск по коротким словам и загрузка документов."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, UploadFile

from .. import documents, errors, knowledge

router = APIRouter(tags=["kb"])


@router.get("/kb")
def search_kb(q: str = "", limit: int = 10) -> dict[str, Any]:
    query = (q or "").strip()
    if not query:
        raise errors.TarsError("Напишите, что искать в базе знаний.", step="база знаний")
    items = knowledge.search(query, limit)
    return {"ok": True, "query": query, "count": len(items), "items": items}


@router.post("/kb/docs")
async def upload_doc(
    file: UploadFile = File(...),
    title: str = Form(""),
    entity_type: str = Form(""),
    entity_id: int | None = Form(None),
) -> dict[str, Any]:
    data = await file.read()
    documents.check_upload(data, file.filename or "документ")
    item = knowledge.add_file(
        file.filename or "документ",
        data,
        entity_type=entity_type,
        entity_id=entity_id,
        title=title,
    )
    return {
        "ok": True,
        "message": (
            f"Документ «{item['title']}» добавлен в базу знаний "
            f"({item['chars']} знаков)."
        ),
        "item": item,
    }