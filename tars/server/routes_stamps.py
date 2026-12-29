"""Маршруты печати и подписи: загрузка файла и превью на светлом и тёмном фоне."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response

from .. import documents, stamps

router = APIRouter(tags=["stamps"])


@router.get("/stamps")
def get_stamps() -> dict[str, Any]:
    return {"ok": True, "stamps": stamps.state()}


@router.post("/stamps")
async def upload_stamp(
    kind: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    data = await file.read()
    documents.check_upload(data, file.filename or "файл.png")
    saved = stamps.save(kind, file.filename or "файл.png", data)
    return {
        "ok": True,
        "message": saved["message"],
        "stamps": stamps.state(),
    }


@router.get("/stamps/{kind}/preview/{theme}")
def stamp_preview(kind: str, theme: str) -> Response:
    return Response(content=stamps.preview_bytes(kind, theme), media_type="image/png")