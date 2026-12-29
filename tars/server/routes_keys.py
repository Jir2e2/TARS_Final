"""Маршруты ключей: сохранение секретов из интерфейса. Значения не отдаются."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, secrets

router = APIRouter(tags=["keys"])


@router.post("/secrets")
def save_secret(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    value = str(payload.get("value") or "")
    if name not in secrets.KEY_NAMES:
        raise errors.TarsError(
            "Неизвестное имя ключа. Программа сохраняет только ключи "
            "из раздела «Ключи».", step="ключи"
        )
    value = value.strip()
    if not value:
        raise errors.TarsError("Введите значение ключа.", step="ключи")
    secrets.set_value(name, value)
    return {"ok": True, "name": name}


@router.get("/keys/watch")
def key_watch(force: bool = False) -> dict[str, Any]:
    """Состояние API-ключа провайдера: цифры и предупреждение без значения ключа.

    Обычный вызов читает последнюю проверку программы: сеть здесь не
    трогается, поэтому экран «Ключи» открывается сразу. Параметр force=1
    опрашивает провайдера заново: им пользуются после сохранения нового
    ключа, когда прежние цифры уже не про этот ключ.
    """
    from .. import key_watch as watch

    state = watch.status(force=bool(force))
    return {"ok": True, "key_watch": watch.public_state(state)}