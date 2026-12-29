"""Маршруты голосового ввода: запись с микрофона отдаёт распознанный текст."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import errors, transcribe

router = APIRouter(tags=["voice"])

MAX_AUDIO_BYTES = 25 * 1024 * 1024
EMPTY_MESSAGE = (
    "Запись пустая. Нажмите микрофон, скажите фразу и нажмите «Остановить запись»."
)
SIZE_MESSAGE = (
    "Запись больше 25 МБ. Скажите фразу короче и нажмите «Остановить запись»."
)


@router.post("/transcribe")
async def transcribe_audio(file: UploadFile = File(...)) -> dict[str, Any]:
    """Распознаёт запись голоса и возвращает текст для поля ввода."""
    data = await file.read()
    if not data:
        raise errors.TarsError(EMPTY_MESSAGE, step=transcribe.STEP)
    if len(data) > MAX_AUDIO_BYTES:
        raise errors.TarsError(SIZE_MESSAGE, step=transcribe.STEP)
    name = file.filename or "речь.webm"
    text = await run_in_threadpool(transcribe.transcribe, data, name)
    return {"ok": True, "text": text}