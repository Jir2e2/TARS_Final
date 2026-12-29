"""Каталог моделей: загрузка списка от провайдера и кэш в таблице models."""

from __future__ import annotations

import time
from typing import Any

from . import config, db, errors, pricing, secrets


def models_urls(base_url: str) -> list[str]:
    """Адреса списка моделей с альтернативным путём /api/v1."""
    base = base_url.rstrip("/")
    urls = [f"{base}/models"]
    if not base.endswith("/api/v1"):
        urls.append(f"{base}/api/v1/models")
    return urls


def provider_key(provider: dict[str, Any]) -> str:
    """Достаёт ключ провайдера из зашифрованных secrets. Значение не логируется."""
    name = provider.get("api_key_secret")
    if not name:
        return ""
    return secrets.get_value(name) or ""


def _normalize(data: Any, provider_id: Any) -> list[dict[str, Any]]:
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("нет списка data")
    models = []
    for item in items:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id") or item.get("name")
        if not model_id:
            continue
        arch = item.get("architecture") or {}
        models.append(
            {
                "provider_id": provider_id,
                "model_id": str(model_id),
                "name": str(item.get("name") or model_id),
                "context_length": item.get("context_length") or item.get("context"),
                "input_modalities": ",".join(arch.get("input_modalities") or [])
                or str(item.get("input_modalities") or ""),
                "output_modalities": ",".join(arch.get("output_modalities") or [])
                or str(item.get("output_modalities") or ""),
                "description": str(item.get("description") or "")[:500],
            }
        )
    return models


def _save(provider_id: Any, models: list[dict[str, Any]]) -> None:
    db.execute("DELETE FROM models WHERE provider_id = ?", (provider_id,))
    for item in models:
        db.execute(
            "INSERT INTO models (provider_id, model_id, name, context_length, "
            "input_modalities, output_modalities, description) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                provider_id,
                item["model_id"],
                item["name"],
                item["context_length"],
                item["input_modalities"],
                item["output_modalities"],
                item["description"],
            ),
        )


def list_models(provider: dict[str, Any], use_cache: bool = False) -> list[dict[str, Any]]:
    """Загружает модели провайдера и кладёт их в кэш таблицы models."""
    if use_cache:
        rows = db.fetch_all(
            "SELECT * FROM models WHERE provider_id = ? ORDER BY model_id",
            (provider.get("id"),),
        )
        if rows:
            return rows
    api_key = provider_key(provider)
    last: Exception | None = None
    for attempt in range(config.NETWORK_RETRIES):
        for url in models_urls(provider["base_url"]):
            try:
                response = _get(url, api_key)
                payload = response.json()
                models = _normalize(payload, provider["id"])
                _save(provider["id"], models)
                # Цены провайдера лежат в ответе рядом с моделями: кэш models
                # их не хранит, поэтому кладём их в таблицу model_prices.
                pricing.save_prices(payload)
                return models
            except errors.ProviderError as exc:
                if exc.status in (401, 402, 403):
                    raise
                last = exc
            except ValueError as exc:
                # Провайдер может отдавать HTML на первом URL и JSON на втором.
                # Запоминаем ошибку и пробуем следующий адрес из models_urls.
                last = errors.ProviderError(
                    "Провайдер ответил не списком моделей. Проверьте Base URL.",
                    step="модели",
                )
                last.__cause__ = exc
                continue
        time.sleep(config.NETWORK_PAUSE_SECONDS)
    raise last or errors.ProviderError("Не удалось загрузить модели.", step="модели")


def _get(url: str, api_key: str):
    import httpx

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        with httpx.Client(timeout=90.0, follow_redirects=True) as client:
            response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise errors.ProviderError(
            "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
            step="модель",
        ) from exc
    if response.status_code >= 400:
        raise errors.ProviderError(
            _translate(response.status_code, response.text),
            status=response.status_code,
        )
    return response


def _translate(status: int, body: str) -> str:
    from .providers import translate_http

    return translate_http(status, body)


def fallback_model(current_model: str | None) -> str | None:
    """Резервная модель из кэша: другая, та же при отсутствии вариантов."""
    rows = db.fetch_all("SELECT model_id FROM models ORDER BY cached_at DESC")
    ids = [row["model_id"] for row in rows]
    if not ids:
        return None
    for model_id in ids:
        if model_id != current_model:
            return model_id
    return ids[0]


def current_model_id() -> str:
    """Текущая модель из настроек. Сохранённое значение не подменяем.

    Модель могла исчезнуть из каталога провайдера (переименовали, сняли с
    публикации, кэш models устарел). Раньше программа молча переключалась на
    резервную и перезаписывала настройку: заказчик не понимал, почему чат
    отвечает другой моделью. Теперь сохранённое значение возвращается как
    есть, а UI показывает заметку NOT_FOUND_NOTE и просит проверить
    подключение. Функция fallback_model осталась для совместимости: её
    могут вызывать тесты и внешний код.
    """
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'model_id'")
    value = (row or {}).get("value")
    return value or config.DEFAULT_MODEL


def active_provider() -> dict[str, Any] | None:
    row = db.fetch_one("SELECT * FROM providers WHERE is_active = 1 LIMIT 1")
    if row:
        return row
    return db.fetch_one("SELECT * FROM providers LIMIT 1")


def provider_by_id(provider_id: int) -> dict[str, Any] | None:
    return db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))


# Почему в current_model_id больше нет подмены модели: молчаливая замена
# писала в settings чужую модель, и заказчик не понимал, кто ему отвечает.
# Ошибку «модель не найдена» показываем заметкой в интерфейсе (NOT_FOUND_NOTE
# в interact_tools), а не исправляем за спиной. Резервный выбор остаётся за
# человеком: select_model.