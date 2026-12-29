"""Поиск по чатам: строки в сообщениях и в названиях чатов."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from .. import db

router = APIRouter(tags=["search"])

# Окружение найденной строки в снипете: по 60 символов с каждой стороны.
SNIPPET_MARGIN = 60
DEFAULT_LIMIT = 30
MAX_LIMIT = 100

MESSAGES_SQL = (
    "SELECT m.id AS message_id, m.chat_id, m.role, m.content, m.created_at, "
    "c.title AS chat_title "
    "FROM messages m JOIN chats c ON c.id = m.chat_id "
    "WHERE fold(m.content) LIKE fold(?) ESCAPE '\\' COLLATE NOCASE "
    "ORDER BY m.id DESC LIMIT ?"
)

CHATS_SQL = (
    "SELECT id, title, updated_at FROM chats "
    "WHERE fold(title) LIKE fold(?) ESCAPE '\\' COLLATE NOCASE "
    "ORDER BY updated_at DESC, id DESC"
)


def like_pattern(query: str) -> str:
    """Шаблон LIKE: % и _ из запроса ищутся буквально, а не как маски."""
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def snippet(content: Any, query: str) -> str:
    """Найденная строка с окружением: видно, в каком сообщении совпадение."""
    text = str(content or "")
    needle = str(query or "")
    at = text.casefold().find(needle.casefold())
    if at < 0:
        at = 0
    start = max(0, at - SNIPPET_MARGIN)
    end = min(len(text), at + len(needle) + SNIPPET_MARGIN)
    body = text[start:end].replace("\r", " ").replace("\n", " ").strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{body}{suffix}"


def _message_result(row: dict[str, Any], query: str) -> dict[str, Any]:
    return {
        "chat_id": row["chat_id"],
        "chat_title": row["chat_title"],
        "message_id": row["message_id"],
        "role": row["role"],
        "snippet": snippet(row["content"], query),
        "content": row["content"],
        "created_at": row["created_at"],
    }


def _chat_result(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "chat_id": row["id"],
        "chat_title": row["title"],
        "message_id": None,
        "role": "chat",
        "snippet": row["title"],
        "content": "",
        "created_at": row["updated_at"],
    }


@router.get("/search")
def search(
    q: str = Query(default=""), limit: int = Query(default=DEFAULT_LIMIT)
) -> dict[str, Any]:
    """Ищет строку в сообщениях и названиях чатов: свежие сверху."""
    query = str(q or "").strip()
    try:
        limit = int(limit or DEFAULT_LIMIT)
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    limit = max(1, min(limit, MAX_LIMIT))
    if not query:
        return {"ok": True, "query": "", "count": 0, "results": []}
    pattern = like_pattern(query)
    results = [
        _message_result(row, query)
        for row in db.fetch_all(MESSAGES_SQL, (pattern, limit))
    ]
    known = {item["chat_id"] for item in results}
    for row in db.fetch_all(CHATS_SQL, (pattern,)):
        if row["id"] in known:
            continue
        results.append(_chat_result(row))
    results.sort(
        key=lambda item: (item["created_at"] or "", item["message_id"] or 0),
        reverse=True,
    )
    results = results[:limit]
    return {
        "ok": True,
        "query": query,
        "count": len(results),
        "results": results,
    }