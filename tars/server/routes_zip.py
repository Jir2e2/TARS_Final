"""Маршруты архивов: распаковка входящего zip и упаковка набора файлов."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import artifacts, db, documents, errors
from ..builders import zip_builder

router = APIRouter(tags=["zip"])


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


@router.post("/zip/extract")
async def extract_archive(file: UploadFile = File(...), chat_id: int | None = None,
                          name: str = "") -> dict[str, Any]:
    """Распаковывает архив: файлы остаются в данных, битые пропускаются."""
    data = await file.read()
    documents.check_upload(data, file.filename or "архив.zip")
    folder = documents.clean_name(name or Path(file.filename or "архив").stem)
    target = artifacts.ensure_dirs() / "archives" / folder
    # Распаковка пишет файлы на диск: цикл событий её не ждёт.
    result = await run_in_threadpool(
        zip_builder.extract, data, target, file.filename or "архив.zip"
    )
    message = f"Распаковано файлов: {result['count']}."
    if result["skipped"]:
        message += f" Повреждённые файлы пропущены: {len(result['skipped'])}."
    return {
        "ok": True,
        "message": message,
        "count": result["count"],
        "files": [Path(item).name for item in result["files"]],
        "skipped": result["skipped"],
        "folder": str(target),
    }


@router.post("/zip/pack")
def pack_archive(payload: dict[str, Any]) -> dict[str, Any]:
    """Пакует выбранные файлы в один архив."""
    body = payload or {}
    items = body.get("items") or body.get("files") or []
    if isinstance(items, (int, str)):
        items = [items]
    if not items:
        raise errors.TarsError(
            "Выберите файлы для упаковки: передайте их номера.", step="архив"
        )
    paths: list[Path] = []
    for item in items:
        if isinstance(item, int):
            row = db.fetch_one("SELECT file_path FROM artifacts WHERE id = ?", (item,))
            if row is None:
                raise errors.TarsError(
                    f"Файл с номером {item} не найден.", step="архив"
                )
            paths.append(Path(row["file_path"]))
        else:
            paths.append(Path(str(item)))
    chat_id = _chat_id(body.get("chat_id"))
    title = str(body.get("name") or "пакет документов").strip() or "пакет документов"
    target = documents.unique_path(
        artifacts.ensure_dirs(), f"{documents.clean_name(title)}.zip"
    )
    zip_builder.pack(paths, target)
    item = artifacts.save(
        kind="zip",
        file_name=target.name,
        file_path=target,
        mime="application/zip",
        chat_id=chat_id,
        title=title,
    )
    return {
        "ok": True,
        "item": item,
        "message": f"Архив «{target.name}» готов. Нажмите «Скачать».",
    }