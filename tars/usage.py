"""Расход контекста чата: реальные токены провайдера и оценка по символам."""

from __future__ import annotations

import math
from typing import Any

from . import db, errors, memory, models_catalog, pricing

# Лимит контекста, когда провайдер не отдал context_length для модели.
DEFAULT_CONTEXT_LIMIT = 131072


def parse_usage(raw: Any) -> dict[str, int]:
    """Достаёт токены из объекта usage провайдера. Неизвестные поля равны нулю."""
    data = raw if isinstance(raw, dict) else {}
    details = data.get("completion_tokens_details")
    if not isinstance(details, dict):
        details = {}
    reasoning = data.get("reasoning_tokens")
    if not reasoning:
        reasoning = details.get("reasoning_tokens") or 0

    def number(value: Any) -> int:
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    return {
        "prompt": number(data.get("prompt_tokens")),
        "completion": number(data.get("completion_tokens")),
        "reasoning": number(reasoning),
        "total": number(data.get("total_tokens")),
    }


def record(
    chat_id: int, usage: dict[str, int] | None, model_id: str | None = None
) -> None:
    """Запоминает токены хода: запрос и итог последнего вызова, ответы накопом.

    Стоимость хода считается по цене модели: цена приходит из ответа
    провайдера и лежит в таблице model_prices. Модель можно передать явно,
    иначе берётся модель самого чата.
    """
    if not chat_id or not usage:
        return
    prompt = max(0, int(usage.get("prompt") or 0))
    completion = max(0, int(usage.get("completion") or 0))
    reasoning = max(0, int(usage.get("reasoning") or 0))
    total = max(0, int(usage.get("total") or 0))
    if not prompt and not completion and not total:
        return
    if not model_id:
        chat = db.fetch_one("SELECT model_id FROM chats WHERE id = ?", (chat_id,))
        model_id = (chat or {}).get("model_id") or models_catalog.current_model_id()
    turn_cost = pricing.cost(model_id, prompt, completion)
    db.execute(
        "INSERT INTO chat_usage (chat_id, prompt, completion, reasoning, total, cost) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(chat_id) DO UPDATE SET "
        "prompt = excluded.prompt, total = excluded.total, "
        "completion = completion + excluded.completion, "
        "reasoning = reasoning + excluded.reasoning, "
        "cost = cost + excluded.cost, "
        "updated_at = datetime('now')",
        (chat_id, prompt, completion, reasoning, total, turn_cost),
    )


def last(chat_id: int) -> dict[str, int] | None:
    """Последние сохранённые токены чата или None, если провайдер их не присылал."""
    row = db.fetch_one("SELECT * FROM chat_usage WHERE chat_id = ?", (chat_id,))
    if not row:
        return None
    return {
        "prompt": int(row.get("prompt") or 0),
        "completion": int(row.get("completion") or 0),
        "reasoning": int(row.get("reasoning") or 0),
        "total": int(row.get("total") or 0),
        "cost": float(row.get("cost") or 0.0),
        "updated_at": str(row.get("updated_at") or ""),
    }


def turn_cost(model_id: str | None, usage: dict[str, int] | None) -> dict[str, Any]:
    """Стоимость хода в рублях и её текст для события usage."""
    data = usage or {}
    value = pricing.cost(
        model_id,
        int(data.get("prompt") or 0),
        int(data.get("completion") or 0),
    )
    return {"cost": value, "cost_text": pricing.format(value)}


def context_limit(model_id: str | None) -> int:
    """Лимит контекста модели из кэша каталога, иначе общий резерв."""
    if model_id:
        row = db.fetch_one(
            "SELECT context_length FROM models WHERE model_id = ? "
            "ORDER BY cached_at DESC, id DESC LIMIT 1",
            (model_id,),
        )
        value = int((row or {}).get("context_length") or 0)
        if value > 0:
            return value
    return DEFAULT_CONTEXT_LIMIT


def model_name(model_id: str | None) -> str:
    if not model_id:
        return ""
    row = db.fetch_one(
        "SELECT name FROM models WHERE model_id = ? ORDER BY cached_at DESC, id DESC "
        "LIMIT 1",
        (model_id,),
    )
    return str((row or {}).get("name") or "")


def estimate_chat(chat_id: int) -> int:
    """Оценка контекста по символам: системный промпт и все сообщения чата."""
    chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if chat is None:
        return 0
    chars = len(memory.build_system_prompt(None, chat.get("mode") or "do"))
    rows = db.fetch_all(
        "SELECT content, tool_args, tool_result, attachments FROM messages "
        "WHERE chat_id = ?",
        (chat_id,),
    )
    for row in rows:
        for key in ("content", "tool_args", "tool_result", "attachments"):
            chars += len(str(row.get(key) or ""))
    return math.ceil(chars / memory.CHARS_PER_TOKEN)


def context_info(chat_id: int) -> dict[str, Any]:
    """Сводка по контексту чата для индикатора и окна «Сессия»."""
    chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if chat is None:
        raise errors.TarsError("Чат не найден.", step="чат")
    model_id = chat.get("model_id") or models_catalog.current_model_id()
    used_usage = last(chat_id)
    estimate = estimate_chat(chat_id)
    total = (used_usage or {}).get("total") or 0
    used = max(total, estimate)
    limit = context_limit(model_id)
    provider = models_catalog.active_provider() or {}
    cost = float((used_usage or {}).get("cost") or 0.0)
    return {
        "model_id": model_id,
        "model_name": model_name(model_id) or model_id,
        "provider": str(provider.get("name") or ""),
        "context_limit": limit,
        "used": used,
        "percent": round(used / limit * 100) if limit else 0,
        "cost": cost,
        "cost_text": pricing.format(cost),
        "messages": int(
            db.scalar("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,))
            or 0
        ),
        "prompt_tokens": (used_usage or {}).get("prompt") or 0,
        "completion_tokens": (used_usage or {}).get("completion") or 0,
        "reasoning_tokens": (used_usage or {}).get("reasoning") or 0,
        "chat_created": str(chat.get("created_at") or ""),
        "last_active": str(chat.get("updated_at") or ""),
        "source": "usage" if used_usage else "estimate",
    }