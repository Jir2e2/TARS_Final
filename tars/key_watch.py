"""Слежение за API-ключом провайдера: остаток лимита, credits, активность.

RouterAI отвечает на состояние ключа двумя методами:
GET /api/v1/key - расход, лимит, остаток периода, срок сброса лимита,
название ключа и признак «отключён»;
GET /api/v1/credits - credits на счету.
Ответ вида:
{"data":{"usage":162.6,"limit":200.0,"limit_reset":"monthly",
"limit_remaining":37.36,"name":"tars","disabled":false}}

Модуль держит статус в памяти (кэш на 10 минут) и повторяет последний
результат в настройке key_watch_state, чтобы интерфейс и агент читали
цифры без сети. Ошибка сети не роняет ход программы: статус помечается
ok=False, а текст объясняет, что проверка не удалась.

Срок действия ключа: RouterAI сейчас не присылает expires_at. Код
поддерживает поля expires_at и expired_at на случай, если провайдер
добавит их позже, и предупреждает, когда до срока меньше двух суток.
Сейчас эта ветка не срабатывает, и это норм.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from . import config, db, errors, models_catalog, secrets

# Периодические адреса провайдера. Активный провайдер задаёт свой base_url,
# поэтому адрес собирается из него, а не хранится константой.
KEY_METHOD = "key"
CREDITS_METHOD = "credits"
# Кэш статуса в памяти: чаще этого проверка ключа не идёт в сеть.
KEY_CHECK_SECONDS = 600.0
# Настройка с последним результатом: интерфейс и агент читают её без сети.
STATE_KEY = "key_watch_state"
# Порог предупреждения: меньше 20% остатка лимита или меньше 20 рублей credits.
LOW_LIMIT_PERCENT = 20.0
LOW_CREDITS = 20.0
# Запас до конца срока действия ключа: меньше двух суток - предупреждение.
EXPIRY_WARN = timedelta(days=2)

NO_KEY_TEXT = (
    "API-ключ провайдера не вставлен. Скажите в чате «вставь ключ …» - "
    "программа сохранит его."
)
DISABLED_TEXT = (
    "API-ключ провайдера отключён в кабинете routerai.ru. Включите ключ "
    "или вставьте новый сообщением в чат."
)
NETWORK_TEXT = "Проверка ключа не удалась: сеть."
METHOD_TEXT = (
    "Провайдер не сообщает остаток ключа: метод проверки недоступен."
)
REJECTED_TEXT = (
    "Провайдер не принял API-ключ. Проверьте кабинет routerai.ru → Ключи "
    "и вставьте ключ заново сообщением в чат."
)
ACCOUNT_TEXT = (
    "Провайдер не узнал ключ. Проверьте кабинет routerai.ru → Ключи, "
    "вставьте ключ заново сообщением в чат. При повторе обратитесь в "
    "support@routerai.ru."
)
PENDING_TEXT = (
    "Проверка ключа ещё не выполнялась. Программа проверит ключ при запуске."
)

# Слова периода сброса лимита: провайдер отдаёт «monthly», «daily»,
# «weekly» или своё значение.
PERIODS = {
    "monthly": "на месяц",
    "daily": "на день",
    "weekly": "на неделю",
    "yearly": "на год",
}

_lock = threading.Lock()
_cache: dict[str, Any] = {"checked_at": 0.0, "status": {}}


def _url(base_url: str, method: str) -> str:
    """Адрес метода состояния ключа: провайдер живёт и на /api/v1, и без него."""
    base = str(base_url or "").strip().rstrip("/") or config.DEFAULT_BASE_URL
    if base.endswith("/api/v1"):
        return f"{base}/{method}"
    return f"{base}/api/v1/{method}"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _number(value: Any) -> float | None:
    """Число из ответа провайдера. None - значения нет или оно не число."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def money(value: Any) -> str:
    """Сумма для текста: рубли без копеек, как их показывает провайдер."""
    number = _number(value)
    if number is None:
        return "нет данных"
    return str(int(round(number)))


def rubles(value: Any) -> str:
    """Склонение слова «рубль» по числу: 1 рубль, 23 рубля, 25 рублей."""
    number = _number(value)
    if number is None:
        return "рублей"
    whole = abs(int(round(number)))
    if 5 <= whole % 100 <= 20:
        return "рублей"
    tail = whole % 10
    if tail == 1:
        return "рубль"
    if 2 <= tail <= 4:
        return "рубля"
    return "рублей"


def period_word(reset: str) -> str:
    """Период сброса лимита по-русски. Незнакомое значение остаётся как есть."""
    value = str(reset or "").strip().lower()
    return PERIODS.get(value, f"по расписанию ({value})" if value else "в периоде")


def digits(state: dict[str, Any] | None = None) -> str:
    """Строка точных цифр: остаток лимита и credits. Значение ключа не входит."""
    data = state if state is not None else snapshot()
    parts = []
    remaining = data.get("remaining")
    limit = data.get("limit")
    credits = data.get("credits")
    if remaining is not None:
        if limit is not None:
            parts.append(f"остаток {money(remaining)} из {money(limit)} рублей")
        else:
            parts.append(f"остаток {money(remaining)} рублей")
    if credits is not None:
        parts.append(f"бонусных рублей {money(credits)}")
    if not parts and data.get("has_key"):
        parts.append("цифры провайдер не сообщил")
    return ", ".join(parts)


def account_error(body: str) -> str:
    """Узнаёт ответ провайдера о заблокированном аккаунте.

    Ошибка чата при заблокированном аккаунте приходит так:
    {"error":{"message":"User not found.","code":503,
    "metadata":{"provider_error_code":"401"}}}
    Возвращает русский текст или пустую строку, если это не тот случай.
    """
    text = str(body or "")
    if not text.strip():
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return ""
    low = str(error.get("message") or "").lower()
    metadata = error.get("metadata")
    provider_code = ""
    if isinstance(metadata, dict):
        provider_code = str(metadata.get("provider_error_code") or "").strip()
    if "user not found" in low or provider_code == "401":
        return ACCOUNT_TEXT
    return ""


def _blank_state() -> dict[str, Any]:
    return {
        "ok": False,
        "level": "unknown",
        "message": "",
        "warning": "",
        "usage": None,
        "limit": None,
        "remaining": None,
        "limit_reset": "",
        "credits": None,
        "disabled": False,
        "name": "",
        "expires_at": "",
        "provider": "",
        "mask": "",
        "has_key": False,
        "checked_at": "",
    }


def _pending_state() -> dict[str, Any]:
    state = _blank_state()
    state.update(message=PENDING_TEXT, warning=PENDING_TEXT, level="unknown",
                 checked_at="")
    return state


def _apply(state: dict[str, Any], **values: Any) -> dict[str, Any]:
    """Заполняет итог проверки: уровень, текст и предупреждение.

    ok значит «проверка выполнена и цифры получены»: предупреждение (warn)
    это тоже успешная проверка, просто с запасом на грани.
    """
    state.update(values)
    state["ok"] = state.get("level") in ("ok", "warn")
    return state


def _expiry_state(state: dict[str, Any]) -> dict[str, Any] | None:
    """Итог по сроку действия ключа, если провайдер присылает expires_at.

    Поля expires_at и expired_at RouterAI не отдаёт, поэтому функция
    возвращает None, пока провайдер их не добавит.
    """
    raw = str(state.get("expires_at") or "").strip()
    if not raw:
        return None
    try:
        expires = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = datetime.now(expires.tzinfo) if expires.tzinfo else datetime.now()
    if now >= expires:
        return _apply(
            state,
            level="error",
            message=(
                f"Срок действия API-ключа истёк {expires:%d.%m.%Y}. "
                "Обновите ключ в кабинете routerai.ru → Ключи или вставьте "
                "новый сообщением в чат."
            ),
            warning="",
        )
    if expires - now <= EXPIRY_WARN:
        left = expires - now
        return _apply(
            state,
            level="warn",
            message=(
                f"Срок действия API-ключа истекает {expires:%d.%m.%Y} "
                f"(осталось {left.days} сут). Обновите ключ в кабинете "
                "routerai.ru → Ключи, чтобы программа не остановилась."
            ),
            warning="",
        )
    return None


def _verdict(state: dict[str, Any]) -> dict[str, Any]:
    """Итог проверки: предупреждение или «запас в порядке» с точными цифрами."""
    remaining = state.get("remaining")
    credits = state.get("credits")
    limit = state.get("limit")
    if not state.get("has_key"):
        return _apply(state, level="error", message=NO_KEY_TEXT, warning=NO_KEY_TEXT)
    if state.get("disabled"):
        return _apply(state, level="error", message=DISABLED_TEXT,
                      warning=DISABLED_TEXT)
    stop = ((remaining is not None and remaining <= 0)
            or (credits is not None and credits <= 0))
    if stop:
        text = (
            "Баланс API-ключа провайдера израсходован: остаток лимита "
            f"{money(remaining)} рублей, бонусных рублей {money(credits)}. "
            "Пополните баланс в кабинете routerai.ru (settings/billing) или "
            "увеличьте лимит ключа (settings/keys). До пополнения новые "
            "ответы не работают."
        )
        return _apply(state, level="error", message=text, warning=text)
    expiry = _expiry_state(state)
    if expiry is not None:
        expiry["warning"] = expiry["message"]
        return expiry
    low_limit = (remaining is not None and limit is not None and limit > 0
                 and remaining / limit * 100.0 < LOW_LIMIT_PERCENT)
    low_credits = credits is not None and credits < LOW_CREDITS
    if low_limit or low_credits:
        text = (
            f"Внимание: по API-ключу провайдера осталось {money(remaining)} "
            f"из {money(limit)} рублей {period_word(state.get('limit_reset'))} "
            f"и {money(credits)} {rubles(credits)} бонусных рублей. Пополните баланс "
            "заранее, чтобы программа не остановилась."
        )
        return _apply(state, level="warn", message=text, warning=text)
    ok_text = (
        f"Запас в порядке: остаток {money(remaining)} из {money(limit)} "
        f"рублей, бонусных рублей {money(credits)}."
    )
    return _apply(state, level="ok", message=ok_text, warning="")


def _get(url: str, key: str):
    """Один запрос к провайдеру. Отдельная функция: тест подменяет её на месте."""
    import httpx

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    with httpx.Client(timeout=10) as client:
        return client.get(url, headers=headers)


def _check() -> dict[str, Any]:
    """Один опрос провайдера: /key и /credits. Сеть подтайчивается через _get."""
    state = _blank_state()
    provider = models_catalog.active_provider() or {}
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    api_key = str(models_catalog.provider_key(provider) or "")
    state["provider"] = str(provider.get("name") or config.DEFAULT_PROVIDER_NAME)
    state["checked_at"] = _now()
    if not api_key:
        return _verdict(state)
    state["has_key"] = True
    state["mask"] = secrets.mask(api_key)
    try:
        key_response = _get(_url(base_url, KEY_METHOD), api_key)
        status_code = int(getattr(key_response, "status_code", 0) or 0)
        body = str(getattr(key_response, "text", "") or "")
        if status_code >= 400:
            account = account_error(body)
            if account:
                return _apply(state, level="error", message=account,
                              warning=account)
            if status_code in (401, 403):
                return _apply(state, level="error", message=REJECTED_TEXT,
                              warning=REJECTED_TEXT)
            if status_code in (404, 405):
                return _apply(state, level="unknown", message=METHOD_TEXT,
                              warning=METHOD_TEXT)
            errors.log_error(
                f"проверка ключа: провайдер ответил {status_code}: {body[:200]}",
                "ключ провайдера")
            return _apply(
                state, level="unknown",
                message=f"Проверка ключа не удалась: провайдер ответил "
                        f"{status_code}.",
                warning="")
        try:
            key_payload = key_response.json()
        except ValueError:
            return _apply(
                state, level="unknown",
                message="Проверка ключа не удалась: ответ провайдера не "
                        "разобран.",
                warning="")
        _read_key(state, key_payload)
        _read_credits(state, base_url, api_key)
    except ValueError:
        errors.log_error("проверка ключа: ответ провайдера без данных ключа",
                         "ключ провайдера")
        return _apply(
            state, level="unknown",
            message="Проверка ключа не удалась: ответ провайдера не разобран.",
            warning="")
    except Exception as exc:  # noqa: BLE001 - сеть отдаёт любые ошибки
        errors.log_error(exc, "проверка ключа")
        return _apply(state, level="unknown", message=NETWORK_TEXT,
                      warning=NETWORK_TEXT)
    return _verdict(state)


def _read_key(state: dict[str, Any], payload: Any) -> None:
    """Читает данные ключа: расход, лимит, остаток, сброс, признак отключения."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("провайдер не отдал данные ключа")
    state["name"] = str(data.get("name") or "")
    state["disabled"] = bool(data.get("disabled"))
    state["limit_reset"] = str(data.get("limit_reset") or "")
    state["usage"] = _number(data.get("usage"))
    state["limit"] = _number(data.get("limit"))
    remaining = _number(data.get("limit_remaining"))
    if remaining is None and state["usage"] is not None \
            and state["limit"] is not None:
        remaining = state["limit"] - state["usage"]
    state["remaining"] = remaining
    # Срок действия ключа: RouterAI поля не присылает, поддержка на будущее.
    state["expires_at"] = str(data.get("expires_at") or data.get("expired_at")
                              or "")


def _read_credits(state: dict[str, Any], base_url: str, api_key: str) -> None:
    """Читает credits. Недоступный метод не ломает проверку ключа."""
    try:
        response = _get(_url(base_url, CREDITS_METHOD), api_key)
        if int(getattr(response, "status_code", 0) or 0) >= 400:
            return
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict):
            state["credits"] = _number(data.get("credits"))
    except Exception as exc:  # noqa: BLE001 - credits не обязательны
        errors.log_error(exc, "проверка credits")


def status(force: bool = False) -> dict[str, Any]:
    """Состояние ключа провайдера. Кэш в памяти на 10 минут, force - сразу."""
    with _lock:
        cached = _cache.get("status") or {}
        checked_at = float(_cache.get("checked_at") or 0.0)
    if cached and not force and time.monotonic() - checked_at < KEY_CHECK_SECONDS:
        return dict(cached)
    state = _check()
    with _lock:
        _cache["status"] = dict(state)
        _cache["checked_at"] = time.monotonic()
    save_state(state)
    return dict(state)


def warning(state: dict[str, Any] | None = None) -> str:
    """Предупреждение по ключу. Пустая строка, когда запас в порядке."""
    data = state if state is not None else snapshot()
    return str(data.get("warning") or "")


def save_state(state: dict[str, Any]) -> None:
    """Пишет последний результат в настройку key_watch_state (JSON)."""
    try:
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (STATE_KEY, json.dumps(state, ensure_ascii=False)),
        )
    except Exception as exc:  # noqa: BLE001 - журнал настроек не роняет проверку
        errors.log_error(exc, "запись key_watch_state")


def read_state() -> dict[str, Any]:
    """Читает последний результат из настроек. Сеть не трогается."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (STATE_KEY,))
    value = str((row or {}).get("value") or "")
    if not value:
        return {}
    try:
        data = json.loads(value)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def snapshot() -> dict[str, Any]:
    """Последний известное состояние без сети: память, потом настройка."""
    with _lock:
        cached = _cache.get("status")
    if cached:
        return dict(cached)
    stored = read_state()
    if stored:
        return stored
    return _pending_state()


def public_state(state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Состояние ключа для интерфейса и агента: цифры без значения ключа."""
    data = state if state is not None else snapshot()
    return {
        "ok": bool(data.get("ok")),
        "level": str(data.get("level") or "unknown"),
        "message": str(data.get("message") or ""),
        "warning": str(data.get("warning") or ""),
        "digits": digits(data),
        "usage": data.get("usage"),
        "limit": data.get("limit"),
        "remaining": data.get("remaining"),
        "limit_reset": str(data.get("limit_reset") or ""),
        "credits": data.get("credits"),
        "disabled": bool(data.get("disabled")),
        "name": str(data.get("name") or ""),
        "expires_at": str(data.get("expires_at") or ""),
        "provider": str(data.get("provider") or ""),
        "mask": str(data.get("mask") or ""),
        "has_key": bool(data.get("has_key")),
        "checked_at": str(data.get("checked_at") or ""),
    }