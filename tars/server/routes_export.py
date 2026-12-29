"""Маршруты экспорта: переписка чата или всех чатов файлом Markdown."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .. import connect, db, errors, export

router = APIRouter(tags=["export"])

MARKDOWN_TYPE = "text/markdown; charset=utf-8"


def _markdown_response(text: str, name: str) -> Response:
    """Файл на скачивание: имя в кодировке UTF-8, кириллица не ломается."""
    header = f"attachment; filename*=UTF-8''{quote(name)}"
    return Response(
        content=text,
        media_type=MARKDOWN_TYPE,
        headers={"Content-Disposition": header},
    )


def _require_local(request: Any) -> None:
    """Запись на диске делает только хозяин: этот компьютер или сессия с токеном.

    Правило то же, что в routes_connect._require_owner, но отказ отдаём кодом
    403: сохранение файла по пути это доступ к диску компьютера.
    """
    if request is None:
        raise HTTPException(
            status_code=403,
            detail="Сохранение файла доступно с компьютера.",
        )
    client = request.client.host if request.client else ""
    if connect.is_local_host(client):
        return
    token = request.headers.get(connect.TOKEN_HEADER) or ""
    if not token:
        token = str(request.cookies.get(connect.TOKEN_COOKIE) or "")
    if not connect.verify_token(token):
        raise HTTPException(
            status_code=403,
            detail="Сохранение файла доступно только с компьютера.",
        )


def _target_path(payload: dict[str, Any]) -> Path:
    """Путь из запроса: проверяем папку и добавляем расширение .md."""
    raw = str((payload or {}).get("path") or "").strip().strip('"')
    if not raw:
        raise HTTPException(status_code=400, detail="Укажите путь для сохранения.")
    path = Path(raw).expanduser()
    if path.is_dir():
        raise HTTPException(
            status_code=400, detail="Это папка. Укажите имя файла."
        )
    if not path.name.lower().endswith(".md"):
        path = path.with_name(path.name + ".md")
    if not path.parent.is_dir():
        raise HTTPException(
            status_code=400, detail="Папки нет. Создайте её и повторите."
        )
    return path


@router.get("/chats/export.md")
def export_all_chats() -> Response:
    """Все чаты одним Markdown-файлом."""
    return _markdown_response(
        export.all_chats_markdown(), export.file_name(export.ALL_CHATS_TITLE)
    )


@router.get("/chats/{chat_id}/export.md")
def export_chat(chat_id: int) -> Response:
    """Один чат Markdown-файлом."""
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="экспорт")
    return _markdown_response(
        export.chat_markdown(row), export.file_name(row.get("title"))
    )


@router.post("/chats/{chat_id}/export/save")
def save_chat_export(
    chat_id: int,
    payload: dict[str, Any] = Body(default={}),
    request: Request = None,  # type: ignore[assignment]
) -> JSONResponse:
    """Сохраняет Markdown чата по пути с компьютера. Чужим адресам отказано."""
    _require_local(request)
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="экспорт")
    target = _target_path(payload)
    target.write_text(export.chat_markdown(row), encoding="utf-8")
    return JSONResponse({"ok": True, "path": str(target)})