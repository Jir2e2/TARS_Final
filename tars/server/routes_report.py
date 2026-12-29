"""Маршруты отчёта об ошибке: сохранение файла и письмо на Яндекс.Почту."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, report

router = APIRouter(tags=["report"])


@router.post("/report")
def send_report(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Сохраняет отчёт файлом или отправляет письмом после нажатия кнопки."""
    body = payload or {}
    step = str(body.get("step") or "")
    message = str(body.get("message") or "")
    details = str(body.get("details") or "")
    mode = str(body.get("mode") or "save").strip().lower()
    try:
        if mode == "mail":
            return report.send(step, message, details, str(body.get("to") or ""))
        return report.save(step, message, details)
    except errors.TarsError as exc:
        return {"ok": False, "message": errors.handle(exc, "отчёт")}