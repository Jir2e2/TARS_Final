"""Маршруты РосТендера: лимиты, шаблоны, поиск, карточка, документы, разбор."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, rostender, rostender_tools, tenders
from ..tendercard import card_text, download_text, search_text

router = APIRouter(tags=["rostender"])


@router.get("/rostender/info")
def info() -> dict[str, Any]:
    limits = rostender.CLIENT.info()
    limits.setdefault("daily_limit", limits.get("limit"))
    return {"ok": True, "limits": limits,
            "text": rostender_tools.tool_info({})}


@router.get("/rostender/templates")
def templates() -> dict[str, Any]:
    items = rostender.CLIENT.templates()
    return {"ok": True, "templates": items,
            "text": rostender_tools.tool_templates({})}


@router.get("/rostender/search")
def search(template_id: int | None = None, query: str = "", region: str = "",
           okpd2: str = "", page: int = 1, sort: str = "") -> dict[str, Any]:
    cards = rostender.CLIENT.search(template_id=str(template_id or ""), query=query,
                                    region=region, okpd2=okpd2, page=page, sort=sort)
    return {"ok": True, "tenders": cards,
            "text": rostender_tools.search_note()
            + search_text(cards, page, rostender.CLIENT.daily_text())}


@router.get("/rostender/tender/{number}")
def tender_card(number: str) -> dict[str, Any]:
    card = rostender.CLIENT.tender(number)
    if not card.get("number") and not card.get("title"):
        raise errors.TarsError(f"Закупка №{number} не найдена.", step="РосТендер")
    return {"ok": True, "card": card,
            "text": card_text(card, rostender.CLIENT.daily_text())}


@router.post("/rostender/download")
def download(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    number = str(body.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="РосТендер")
    result = rostender.CLIENT.download_docs(number)
    return {"ok": True, "text": download_text(result),
            "result": {"number": result["number"], "count": result["count"],
                       "added": result["added"], "failed": result["failed"],
                       "skipped": result["skipped"]}}


@router.post("/tenders/analyze")
def analyze(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    number = str(body.get("number") or "").strip()
    documents = body.get("documents")
    if not number and not documents:
        raise errors.TarsError("Укажите номер закупки или документы.", step="разбор")
    docs = None
    if documents:
        docs = [{"title": str(item.get("title") or "документ"),
                 "text": str(item.get("text") or "")}
                for item in documents if isinstance(item, dict)]
    card = rostender.CLIENT.tender(number) if number and not docs else None
    report = tenders.analyze(number=number, documents=docs, card=card)
    return {"ok": True, "report": report, "text": tenders.report_text(report)}