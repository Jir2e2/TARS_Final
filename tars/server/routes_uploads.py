"""Вложения чата на диске: файлы отдаются для «Ответить заново»."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from .. import config, documents, errors

router = APIRouter(tags=["uploads"])


@router.get("/chats/{chat_id}/uploads/{name}")
def chat_upload_file(chat_id: int, name: str) -> FileResponse:
    """Отдаёт файл вложения по имени из messages.attachments."""
    # Имена в базе прошли clean_name: путь за пределы папки чата не уйти.
    path = config.DATA_DIR / "uploads" / str(chat_id) / documents.clean_name(name)
    if not path.is_file():
        raise errors.TarsError(
            f"Вложение «{name}» не найдено на диске.", step="вложения"
        )
    return FileResponse(path, filename=path.name)