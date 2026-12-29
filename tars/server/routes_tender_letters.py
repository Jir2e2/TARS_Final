"""Маршруты закупок из писем РосТендера: список, разбор, письма, настройки."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, tender_mail

router = APIRouter(tags=["tender-letters"])


@router.get("/tender-letters")
def letters_list() -> dict[str, Any]:
    """Список закупок из писем: свежие сверху, с вердиктами."""
    return {"ok": True, "cards": tender_mail.list_cards()}


@router.post("/tender-letters/analyze")
def letters_analyze(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Разбор закупки из письма по стоп-правилам: вердикт с цитатами."""
    body = payload or {}
    number = str(body.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="письма РосТендера")
    result = tender_mail.analyze_card(number)
    return {"ok": bool(result.get("ok")), "card": tender_mail.get_card(number),
            "text": result.get("text") or ""}


@router.post("/tender-letters/ask")
def letters_ask(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Письмо с вопросами заказчику закупки: по кнопке из настроек."""
    body = payload or {}
    number = str(body.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="письма РосТендера")
    result = tender_mail.ask_clarification(number)
    return {"ok": bool(result.get("ok")), "reason": result.get("reason") or "",
            "card": tender_mail.get_card(number),
            "text": result.get("text") or ""}


@router.get("/tender-letters/settings")
def letters_settings() -> dict[str, Any]:
    """Состояние переключателей закупок из писем."""
    return {"ok": True, "auto": tender_mail.auto_enabled(),
            "ask": tender_mail.ask_enabled(),
            "text": tender_mail.toggle_text()}


@router.post("/tender-letters/settings")
def letters_settings_save(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Включает или выключает авто-разбор и автоотправку писем."""
    body = payload or {}
    if body.get("auto") is not None:
        tender_mail.set_auto_enabled(bool(body.get("auto")))
    if body.get("ask") is not None:
        tender_mail.set_ask_enabled(bool(body.get("ask")))
    return {"ok": True, "auto": tender_mail.auto_enabled(),
            "ask": tender_mail.ask_enabled(),
            "text": tender_mail.toggle_text()}