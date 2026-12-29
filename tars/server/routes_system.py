"""Маршруты состояния программы: health, настройки, ключи (только маски)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors, scheduler, secrets

router = APIRouter(tags=["system"])


@router.get("/tools")
def tools_list() -> dict[str, Any]:
    """Список инструментов агента: встроенных и пользовательских."""
    from .. import tools as tool_registry

    return {"ok": True,
            "tools": [tool.public() for tool in tool_registry.REGISTRY.list()]}


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "status": "ok",
        "app": "TARS",
        "version": config.APP_VERSION,
        "stage": config.APP_STAGE,
        "db": config.DB_PATH.exists(),
        "db_bytes": db.db_size_bytes(),
        "memory_rules": len(db.fetch_all("SELECT id FROM memory_rules")),
        "errors_log": config.LOG_PATH.exists(),
        "onboarding_done": _onboarding_done(),
        "port": int(getattr(config, "ACTIVE_PORT", 0) or 0),
        "data_dir": str(config.DATA_DIR),
    }


def _onboarding_done() -> bool:
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'onboarding_done'")
    return str((row or {}).get("value") or "") == "1"


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    rows = db.fetch_all("SELECT key, value FROM settings")
    settings = {row["key"]: row["value"] for row in rows}
    # Сжатие сессии включено, пока пользователь не выключил его.
    settings.setdefault("auto_compact", "1")
    settings["tender_letters"] = scheduler.letters_enabled() and "1" or "0"
    settings["tender_letters_auto"] = (scheduler.letters_auto_enabled()
                                       and "1" or "0")
    settings["tender_letters_ask"] = (scheduler.letters_ask_enabled()
                                      and "1" or "0")
    settings["data_dir"] = str(config.DATA_DIR)
    settings["model_id"] = settings.get("model_id") or config.DEFAULT_MODEL
    settings["keys"] = secrets.secret_names_status()
    settings["imported_keys"] = secrets.import_keys_env()
    return {"ok": True, "settings": settings}


@router.put("/settings")
def put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    # auto_compact: «1» — сессия сжимается сама, «0» — только по команде /compact.
    # DEPTH_CLASSIFIER_MODEL: мелкая модель для выбора глубины размышлений.
    for key in ("model_id", "mode", "depth", "provider_id", "auto_compact",
                "DEPTH_CLASSIFIER_MODEL"):
        value = payload.get(key)
        if value is None:
            continue
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
    return {"ok": True, "settings": get_settings()["settings"]}


@router.post("/settings/tender-letters")
def post_tender_letters(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Переключатель закупок из писем РосТендера в чате «Слежение за закупками»."""
    body = payload or {}
    enabled = scheduler.set_letters_enabled(bool(body.get("enabled")))
    return {"ok": True, "enabled": enabled,
            "text": scheduler.tender_letters_text(enabled)}


@router.get("/errors")
def error_log() -> dict[str, Any]:
    return {"ok": True, "lines": errors.recent(50)}


@router.post("/errors/test")
def error_test() -> dict[str, Any]:
    """Искусственно пишет ошибку в tars_error.log для проверки перехвата."""
    try:
        raise RuntimeError("Тестовая ошибка перехвата")
    except RuntimeError as exc:
        message = errors.handle(exc, "проверка ошибок")
    return {"ok": True, "message": message, "log": str(config.LOG_PATH)}