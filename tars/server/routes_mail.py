"""Маршруты Яндекс.Почты и ежедневной подборки: проверка, письма, расписание."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, mail, scheduler

router = APIRouter(tags=["mail"])


@router.post("/mail/check")
def mail_check(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Проверяет почту: вход, список писем или одно письмо с вложениями."""
    body = payload or {}
    mode = str(body.get("mode") or "inbox")
    if mode == "connection":
        return {"ok": True, "text": mail.check_connection()}
    if mode == "letter":
        uid = str(body.get("uid") or "").strip()
        if not uid:
            raise errors.TarsError("Укажите номер письма.", step="почта")
        letter = mail.open_letter(uid)
        saved = mail.save_attachments(letter)
        text = (f"Письмо «{letter['subject']}»\nот: {letter['from']}\n"
                f"дата: {letter['date']}\n\n{letter['body'][:4000]}")
        if saved:
            text += f"\n\nВложения добавлены в базу знаний: {', '.join(saved)}."
        return {"ok": True, "letter": {"from": letter["from"],
                                       "subject": letter["subject"],
                                       "body": letter["body"][:4000]},
                "attachments": [item["filename"]
                                for item in letter["attachments"]],
                "text": text}
    letters = mail.list_inbox(limit=int(body.get("limit") or 10),
                              unseen_only=bool(body.get("unseen_only", True)))
    return {"ok": True, "letters": letters, "text": mail.inbox_text(letters)}


@router.post("/mail/preview")
def mail_preview(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Показывает письмо до отправки: без реальной отправки."""
    body = payload or {}
    to = str(body.get("to") or "").strip()
    subject = str(body.get("subject") or "").strip()
    text = str(body.get("body") or "").strip()
    if not to:
        raise errors.TarsError("Укажите адрес получателя.", step="почта")
    if not text:
        raise errors.TarsError("Текст письма пустой.", step="почта")
    preview = mail.preview_message(to, subject, text, body.get("attachments"))
    reply = (f"Письмо для {preview['to']}\n"
             f"Тема: {preview['subject']}\n\n{preview['body']}\n")
    if preview["attachments"]:
        reply += f"\nВложения: {', '.join(preview['attachments'])}"
    if not preview["ready"]:
        reply += "\n\nПисьмо не дописано. Заполните адрес и текст."
    return {"ok": True, "preview": preview, "text": reply}


@router.post("/mail/send")
def mail_send(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Отправляет письмо. Кнопку нажимает пользователь, это и есть подтверждение."""
    body = payload or {}
    result = mail.tool_mail_send(body)
    return {"ok": True, "text": result}


@router.get("/schedule")
def schedule_get() -> dict[str, Any]:
    schedule = scheduler.get_schedule()
    return {"ok": True, "schedule": schedule,
            "digest": scheduler.last_digest(),
            "actions": scheduler.list_actions()}


@router.post("/schedule")
def schedule_set(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    schedule = scheduler.set_schedule(
        send_time=str(body.get("send_time") or ""),
        days=str(body.get("days") or ""),
        enabled=body.get("enabled"),
    )
    return {"ok": True, "schedule": schedule,
            "text": scheduler.schedule_text(schedule)}


@router.delete("/schedule")
def schedule_delete() -> dict[str, Any]:
    schedule = scheduler.disable_schedule()
    return {"ok": True, "schedule": schedule,
            "text": "Ежедневная подборка выключена."}


@router.post("/schedule/action")
def schedule_action(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    number = str(body.get("tender_number") or "").strip()
    action = str(body.get("action") or "").strip()
    return {"ok": True,
            "text": scheduler.record_action(number, action,
                                            str(body.get("title") or ""))}