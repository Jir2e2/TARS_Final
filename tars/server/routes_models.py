"""Маршруты провайдеров и моделей: профили, проверка, кэш, выбор модели."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import db, errors, providers, secrets

router = APIRouter(tags=["models"])


def _public_provider(row: dict[str, Any]) -> dict[str, Any]:
    secret_name = row.get("api_key_secret")
    value = secrets.get_value(secret_name) if secret_name else None
    return {
        "id": row["id"],
        "name": row["name"],
        "base_url": row["base_url"],
        "api_key_secret": secret_name,
        "key_mask": secrets.mask(value),
        "key_filled": bool(value),
        "is_active": bool(row["is_active"]),
    }


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    rows = db.fetch_all("SELECT * FROM providers ORDER BY id")
    return {"ok": True, "providers": [_public_provider(row) for row in rows]}


@router.post("/providers")
def create_provider(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    if not name or not base_url:
        raise errors.TarsError("Укажите название и Base URL провайдера.", step="провайдер")
    secret_name = str(payload.get("api_key_secret") or f"PROVIDER_{name.upper()}_KEY")
    api_key = str(payload.get("api_key") or "")
    if api_key:
        secrets.set_value(secret_name, api_key)
    provider_id = db.execute(
        "INSERT INTO providers (name, base_url, api_key_secret, is_active) "
        "VALUES (?, ?, ?, ?)",
        (name, base_url, secret_name, 0),
    )
    return {"ok": True, "id": provider_id}


@router.put("/providers/{provider_id}")
def update_provider(provider_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
    if row is None:
        raise errors.TarsError("Провайдер не найден.", step="провайдер")
    name = str(payload.get("name") or row["name"]).strip()
    base_url = str(payload.get("base_url") or row["base_url"]).strip().rstrip("/")
    api_key = str(payload.get("api_key") or "")
    db.execute(
        "UPDATE providers SET name = ?, base_url = ? WHERE id = ?",
        (name, base_url, provider_id),
    )
    if api_key and row.get("api_key_secret"):
        secrets.set_value(row["api_key_secret"], api_key)
    if payload.get("api_key_secret"):
        db.execute(
            "UPDATE providers SET api_key_secret = ? WHERE id = ?",
            (payload["api_key_secret"], provider_id),
        )
    return {"ok": True}


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int) -> dict[str, Any]:
    db.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
    db.execute("DELETE FROM models WHERE provider_id = ?", (provider_id,))
    return {"ok": True}


@router.post("/providers/{provider_id}/activate")
def activate_provider(provider_id: int) -> dict[str, Any]:
    db.execute("UPDATE providers SET is_active = 0", ())
    db.execute("UPDATE providers SET is_active = 1 WHERE id = ?", (provider_id,))
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('provider_id', ?)",
        (str(provider_id),),
    )
    return {"ok": True}


@router.post("/providers/{provider_id}/test")
def test_provider(provider_id: int) -> dict[str, Any]:
    """Проверяет подключение и загружает модели в кэш."""
    row = db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
    if row is None:
        raise errors.TarsError("Провайдер не найден.", step="провайдер")
    try:
        models = providers.list_models(row)
    except errors.TarsError as exc:
        message = errors.handle(exc, f"провайдер {row['name']}")
        return {"ok": False, "message": message, "count": 0}
    return {"ok": True, "count": len(models), "models": models[:200]}


@router.get("/models")
def list_models(q: str = "", provider_id: int | None = None) -> dict[str, Any]:
    if provider_id is not None:
        rows = db.fetch_all(
            "SELECT * FROM models WHERE provider_id = ? ORDER BY model_id",
            (provider_id,),
        )
    else:
        rows = db.fetch_all("SELECT * FROM models ORDER BY model_id")
    query = (q or "").strip().lower()
    if query:
        rows = [
            row
            for row in rows
            if query in (row["model_id"] or "").lower()
            or query in (row["name"] or "").lower()
        ]
    return {"ok": True, "count": len(rows), "models": rows[:500]}


@router.post("/models/select")
def select_model(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    model_id = str(payload.get("model_id") or "").strip()
    if not model_id:
        raise errors.TarsError("Укажите модель.", step="модель")
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
        (model_id,),
    )
    return {"ok": True, "model_id": model_id}


@router.get("/model/current")
def current_model() -> dict[str, Any]:
    model_id = providers.current_model_id()
    cached = db.fetch_one("SELECT * FROM models WHERE model_id = ?", (model_id,))
    return {"ok": True, "model_id": model_id, "cached": cached}