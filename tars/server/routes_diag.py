"""Маршруты диагностики: интернет, порт, база, ключи, Tailscale."""

from __future__ import annotations

import socket
from typing import Any

from fastapi import APIRouter, Request

from .. import config, connect, db, errors, key_watch, secrets, tailscale

router = APIRouter(tags=["diagnostics"])

NEEDED_KEYS = ("ROUTERAI_API_KEY", "ROSTENDER_API_KEY",
               "YANDEX_EMAIL", "YANDEX_APP_PASSWORD")


def _port(request: Request) -> int:
    return int(getattr(config, "ACTIVE_PORT", 0) or 0) or int(
        request.url.port or 8000
    )


def _check_internet() -> dict[str, Any]:
    online = config.online()
    return {
        "id": "internet",
        "title": "Интернет",
        "ok": online,
        "level": "ok" if online else "error",
        "message": ("Связь с интернетом есть."
                    if online else "Интернета нет."),
        "hint": ("" if online else
                 "Проверьте кабель или Wi-Fi и нажмите «Проверить снова». "
                 "Без интернета модели и РосТендер не работают."),
    }


def _check_port(port: int) -> dict[str, Any]:
    busy = []
    total = 0
    for item in config.PORT_RANGE:
        total += 1
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            # Та же проверка, что в config.find_free_port: без
            # SO_REUSEADDR и по wildcard-адресу, иначе занятый порт
            # выглядит свободным.
            try:
                sock.bind(("0.0.0.0", item))
            except OSError:
                busy.append(item)
    free = total - len(busy)
    ok = free > 0
    return {
        "id": "port",
        "title": "Порт",
        "ok": ok,
        "level": "ok" if ok else "error",
        "message": (f"Программа работает на порту {port}. "
                    f"Свободных портов в диапазоне 8000-8050: {free}."),
        "hint": ("" if ok else
                 "Все порты 8000-8050 заняты. Закройте другую копию программы "
                 "и нажмите «Повторить»."),
    }


def _check_db() -> dict[str, Any]:
    exists = config.DB_PATH.exists()
    tables = len(db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table'"))
    size = db.db_size_bytes()
    return {
        "id": "db",
        "title": "База данных",
        "ok": exists and tables > 0,
        "level": "ok" if exists and tables > 0 else "error",
        "message": (f"База на месте: {tables} таблиц, {size // 1024} КБ."
                    if exists else "База данных не найдена."),
        "hint": ("" if exists else
                 "Не удаляйте папку Data. В ней база, печать, файлы и ключи. "
                 "Если база потерялась, программа создаст её заново при запуске."),
    }


def _check_keys() -> dict[str, Any]:
    status = {item["name"]: item for item in secrets.secret_names_status()}
    missing = [name for name in NEEDED_KEYS if not status.get(name, {}).get("filled")]
    rows = db.fetch_all("SELECT id, name, is_active FROM providers ORDER BY id")
    active = next((row for row in rows if row["is_active"]), None)
    ok = not missing and active is not None
    parts = [f"{name}: {'задан' if status.get(name, {}).get('filled') else 'нет'}"
             for name in NEEDED_KEYS]
    return {
        "id": "keys",
        "title": "Ключи и провайдеры",
        "ok": ok,
        "level": "ok" if ok else "warn",
        "message": "; ".join(parts) + (
            f". Активный провайдер: {active['name']}." if active
            else ". Активный провайдер не выбран."),
        "hint": ("" if ok else
                 "Откройте «Настройки → Ключи», добавьте ключ и нажмите "
                 "«Сохранить ключ». Затем выберите провайдера в разделе "
                 "«Провайдеры и модели»."),
    }


def _check_tailscale() -> dict[str, Any]:
    """Tailscale: установлен, запущен и адрес машины известен."""
    state = tailscale.status()
    if state.get("running"):
        ok = True
        level = "ok"
        message = f"Tailscale работает: {state.get('dns') or state.get('ips', [''])[0]}. " \
            "Телефон подключится из любой сети."
        hint = ""
    elif state.get("installed"):
        ok = False
        level = "warn"
        message = "Tailscale установлен, но выключен. Запустите его и войдите в аккаунт."
        hint = ("Инструкция: раздел «Подключение телефона». "
                "Телефон подключается через Tailscale из любой сети.")
    else:
        ok = False
        level = "warn"
        message = "Tailscale не установлен на этом компьютере."
        hint = ("Поставьте Tailscale по инструкции в разделе "
                "«Подключение телефона». Без него телефон работает "
                "только в домашней Wi-Fi сети.")
    return {
        "id": "tailscale",
        "title": "Tailscale для телефона",
        "ok": ok,
        "level": level,
        "message": message,
        "hint": hint,
    }


def _check_window() -> dict[str, Any]:
    ips = connect.local_ips()
    return {
        "id": "lan",
        "title": "Адрес в локальной сети",
        "ok": bool(ips),
        "level": "ok" if ips else "warn",
        "message": ("Адреса: " + ", ".join(ips[:3]) if ips
                    else "Локальный адрес не определён."),
        "hint": "" if ips else (
            "Проверьте Wi-Fi на компьютере. Телефон должен быть "
            "в той же сети."),
    }


@router.get("/diagnostics")
def diagnostics(request: Request) -> dict[str, Any]:
    """Проверяет интернет, порт, базу, ключи, Tailscale и адреса."""
    port = _port(request)
    checks = [
        _check_internet(),
        _check_port(port),
        _check_db(),
        _check_keys(),
        _check_tailscale(),
        _check_window(),
    ]
    bad = [item for item in checks if item["level"] == "error"]
    warn = [item for item in checks if item["level"] == "warn"]
    # Состояние API-ключа лежит отдельной строкой, а не в списке проверок:
    # цифры берутся из последней проверки программы, сеть экран не трогает.
    watch = key_watch.public_state()
    return {
        "ok": not bad,
        "checks": checks,
        "errors": len(bad),
        "warnings": len(warn),
        "version": config.APP_VERSION,
        "stage": config.APP_STAGE,
        "port": port,
        "data_dir": str(config.DATA_DIR),
        "key_watch": watch,
        "message": ("Все проверки пройдены." if not bad and not warn else
                    ("Есть проблемы: " + ", ".join(item["title"] for item in bad)
                     if bad else
                     "Есть предупреждения: " + ", ".join(item["title"] for item in warn))),
    }


@router.post("/diagnostics/port")
def retry_port() -> dict[str, Any]:
    """Ищет свободный порт и подсказку, если диапазон занят."""
    try:
        port = config.find_free_port()
    except RuntimeError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "port": port,
            "message": f"Свободный порт: {port}. Перезапустите программу."}