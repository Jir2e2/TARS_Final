"""Маршруты карточки организации: реквизиты ИП и выписка ЕГРИП."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, UploadFile

from .. import config, documents, errors, knowledge, orgcard

router = APIRouter(tags=["org"])


@router.get("/org")
def get_org() -> dict[str, Any]:
    return {"ok": True, "org": orgcard.get(), "labels": orgcard.LABELS}


@router.post("/org")
def save_org(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    if not payload:
        raise errors.TarsError("Заполните хотя бы одно поле реквизитов.", step="реквизиты")
    return {"ok": True, "org": orgcard.update(payload), "labels": orgcard.LABELS}


@router.get("/org/files")
def list_org_files() -> dict[str, Any]:
    """Файлы организации на диске: выписка и прочие документы одним списком."""
    folder = config.DATA_DIR / "org"
    items = []
    if folder.exists():
        for path in sorted(folder.iterdir()):
            if path.is_file():
                items.append({
                    "name": path.name,
                    "path": str(path),
                    "size": path.stat().st_size,
                })
    return {"ok": True, "files": items}


@router.post("/org/files")
def upload_org_file(file: UploadFile = File(...)) -> dict[str, Any]:
    """Любой документ организации файлом: сохранять, индексировать, отдавать список."""
    data = file.file.read()
    name = file.filename or "document.pdf"
    documents.check_upload(data, name)
    path = documents.unique_path(config.DATA_DIR / "org", name)
    path.write_bytes(data)
    try:
        knowledge.add_file(path.name, data)
    except Exception as exc:  # noqa: BLE001 - файл уже сохранён, текст доберётся позже
        errors.log_error(exc, f"документ организации {path.name}")
    return list_org_files()


