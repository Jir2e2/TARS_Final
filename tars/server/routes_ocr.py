"""Маршрут распознавания: фото, скан или страница PDF отдаёт черновик полей."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import config, documents, vision

router = APIRouter(tags=["ocr"])

SAVE_MESSAGE = "Черновик готов. Проверьте поля и нажмите «Сохранить»."
ORG_MESSAGE = "Черновик реквизитов готов. Проверьте поля и нажмите «Сохранить»."
KINDS = ("passport", "org")


def _recognize_all(
    uploads: list[tuple[str, bytes, str]], kind: str
) -> list[dict[str, Any]]:
    """Синхронное распознавание: вызывающий код уводит его в поток."""
    drafts = []
    groups = vision.page_groups([name for name, _, _ in uploads])
    for group in groups:
        pages: list[dict[str, Any]] = []
        group_files: list[str] = []
        for name in group:
            for uploaded_name, data, saved in uploads:
                if uploaded_name == name:
                    pages.extend(vision.image_pages(uploaded_name, data))
                    group_files.append(saved)
                    break
        result = vision.recognize(pages, kind)
        result["files"] = group_files
        drafts.append(result)
    return drafts


@router.post("/ocr")
async def recognize_document(
    files: list[UploadFile] = File(...),
    kind: str = Form("passport"),
) -> dict[str, Any]:
    kind = kind if kind in KINDS else "passport"
    uploads: list[tuple[str, bytes, str]] = []
    for item in files:
        data = await item.read()
        documents.check_upload(data, item.filename or "страница.png")
        path = documents.save_upload(
            config.DATA_DIR / "ocr", item.filename or "страница.png", data
        )
        uploads.append((item.filename or path.name, data, str(path)))

    # Распознавание сети и CPU не держит цикл событий: другие запросы
    # (переключение экранов, статусы) отвечают, пока идёт OCR.
    drafts = await run_in_threadpool(_recognize_all, uploads, kind)

    message = ORG_MESSAGE if kind == "org" else SAVE_MESSAGE
    return {
        "ok": True,
        "count": len(drafts),
        "drafts": drafts,
        "draft": drafts[0] if drafts else None,
        "message": message,
    }