"""Цена работы модели: рубли за токены провайдера и расход чата накопом."""

from __future__ import annotations

import time
from typing import Any

from . import db

# Один запрос списка моделей активного провайдера не чаще, чем раз в 2 минуты:
# цены берём из API, но без сетевого шума на каждый ход.
CACHE_SECONDS = 120.0
_last_fetch = 0.0

# Таблица цен создаётся на месте: база chats могла быть создана до этапа.
_ENSURE_SQL = (
    "CREATE TABLE IF NOT EXISTS model_prices ("
    "model_id TEXT PRIMARY KEY, "
    "prompt REAL NOT NULL DEFAULT 0, "
    "completion REAL NOT NULL DEFAULT 0, "
    "updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
)


def _price(value: Any) -> float:
    """Цена за токен из ответа провайдера. Пустота и мусор дают ноль."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number:  # NaN
        return 0.0
    return max(0.0, number)


def _rows(items: Any) -> list[dict[str, Any]]:
    """Модели из ответа провайдера: список data или сам список."""
    if isinstance(items, dict):
        items = items.get("data")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def save_prices(items: Any) -> None:
    """Сохраняет цены моделей из ответа провайдера: рубли за токен."""
    models = _rows(items)
    if not models:
        return
    db.execute(_ENSURE_SQL)
    for item in models:
        model_id = item.get("id") or item.get("name")
        pricing = item.get("pricing")
        if not model_id or not isinstance(pricing, dict):
            continue
        db.execute(
            "INSERT INTO model_prices (model_id, prompt, completion) "
            "VALUES (?, ?, ?) "
            "ON CONFLICT(model_id) DO UPDATE SET "
            "prompt = excluded.prompt, completion = excluded.completion, "
            "updated_at = datetime('now')",
            (
                str(model_id),
                _price(pricing.get("prompt")),
                _price(pricing.get("completion")),
            ),
        )


def _fetch_provider_prices() -> dict[str, tuple[float, float]]:
    """Цены активного провайдера одним запросом: кэш на CACHE_SECONDS."""
    global _last_fetch
    now = time.monotonic()
    if now - _last_fetch < CACHE_SECONDS:
        return {}
    _last_fetch = now
    # Импорт здесь: models_catalog тянет pricing, прямой импорт дал бы цикл.
    from . import errors, models_catalog

    provider = models_catalog.active_provider()
    if not provider:
        return {}
    api_key = models_catalog.provider_key(provider)
    for url in models_catalog.models_urls(provider["base_url"]):
        try:
            response = models_catalog._get(url, api_key)
            items = _rows(response.json())
        except (errors.ProviderError, ValueError):
            continue
        found = {
            str(item.get("id") or item.get("name")): (
                _price(item["pricing"].get("prompt")),
                _price(item["pricing"].get("completion")),
            )
            for item in items
            if (item.get("id") or item.get("name"))
            and isinstance(item.get("pricing"), dict)
        }
        if found:
            save_prices(items)
            return found
    return {}


def get(model_id: str | None) -> tuple[float, float]:
    """Цена модели: рубли за токен входа и выхода. Нет цены — запрос провайдера."""
    if not model_id:
        return 0.0, 0.0
    db.execute(_ENSURE_SQL)
    row = db.fetch_one(
        "SELECT prompt, completion FROM model_prices WHERE model_id = ?",
        (str(model_id),),
    )
    if row:
        return _price(row.get("prompt")), _price(row.get("completion"))
    return _fetch_provider_prices().get(str(model_id), (0.0, 0.0))


def cost(model_id: str | None, prompt_tokens: int, completion_tokens: int) -> float:
    """Стоимость вызова в рублях: вход и выход по цене модели."""
    prompt_price, completion_price = get(model_id)
    if not prompt_price and not completion_price:
        return 0.0
    value = (
        prompt_price * max(0, int(prompt_tokens or 0))
        + completion_price * max(0, int(completion_tokens or 0))
    )
    return round(value, 6)


def format(rub: float) -> str:
    """Рубли по-русски: «12,35 ₽», «0,98 ₽», «меньше 0,01 ₽»."""
    value = float(rub or 0.0)
    if value <= 0:
        return "0,00 ₽"
    if value < 0.01:
        return "меньше 0,01 ₽"
    return f"{value:.2f}".replace(".", ",") + " ₽"