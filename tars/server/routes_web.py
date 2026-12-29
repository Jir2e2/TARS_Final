"""Маршруты веба: поиск без ключей и чтение страниц и документов по ссылке."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, websearch

router = APIRouter(tags=["web"])


@router.post("/web/search")
def search(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    query = str(body.get("query") or "").strip()
    if not query:
        raise errors.TarsError("Напишите, что искать.", step="веб-поиск")
    data = websearch.search(query, int(body.get("count") or 5))
    return {"ok": True, "text": websearch.results_text(data),
            "results": data["results"], "source": data["source"]}


@router.post("/web/fetch")
def fetch(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    url = str(body.get("url") or "").strip()
    if not url:
        raise errors.TarsError("Передайте ссылку на страницу или документ.",
                               step="веб-поиск")
    data = websearch.fetch_page(url)
    return {"ok": True, "page": data,
            "text": websearch.fetch_text(url)}