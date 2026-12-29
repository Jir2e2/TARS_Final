"""Этап 17: слежение за API-ключом провайдера RouterAI.

Headless: настоящей сети нет, key_watch._get подменяется на месте. База
настоящая, поэтому настройки тест убирает за собой. Значение ключа в
отчёты не попадает: проверяется только маска.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    app,
    config,
    db,
    key_watch,
    providers,
    secrets,
    tools,
)

SECRET_NAME = "ROUTERAI_API_KEY"
SECRET_VALUE = "ключ-только-для-этого-теста-1234"
TOOL = "provider_status"
STATE_KEY = "key_watch_state"

NO_KEY_BODY = json.dumps(
    {"error": {"message": "User not found.", "code": 503,
               "metadata": {"provider_error_code": "401"}}},
    ensure_ascii=False,
)


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        line = ("ок  " if condition else "ПРОВАЛ ") + message
        try:
            print(line)
        except UnicodeEncodeError:  # консоль в cp1251: печатаем без значков
            print(line.encode("ascii", "replace").decode("ascii"))
        if not condition:
            self.failures.append(message)
        return condition


class Fake:
    """Ответ провайдера без сети: status_code, text и json()."""

    def __init__(self, payload: dict | None = None, status: int = 200,
                 text: str = ""):
        self._payload = payload if payload is not None else {}
        self.status_code = status
        self.text = text or json.dumps(self._payload, ensure_ascii=False)

    def json(self) -> dict:
        return self._payload


def make_get(usage: float = 162.6, limit: float = 200.0,
             remaining: float = 37.36, reset: str = "monthly",
             name: str = "tars", disabled: bool = False,
             credits: float = 23.08, expires_at: str = "",
             key_status: int = 200, key_body: str = "",
             error: Exception | None = None):
    """Подменный key_watch._get: адрес запроса выбирает метод провайдера."""

    def get(url: str, api_key: str):
        if error is not None:
            raise error
        if url.endswith("/key"):
            payload: dict[str, Any] = {
                "data": {
                    "usage": usage,
                    "limit": limit,
                    "limit_remaining": remaining,
                    "limit_reset": reset,
                    "name": name,
                    "disabled": disabled,
                }
            }
            if expires_at:
                payload["data"]["expires_at"] = expires_at
            return Fake(payload, key_status, key_body)
        if url.endswith("/credits"):
            return Fake({"data": {"credits": credits}})
        return Fake({}, 404)

    return get


def ok_case(checks: Checks) -> None:
    key_watch._get = make_get(usage=100.0, remaining=100.0, credits=100.0)
    state = key_watch.status(force=True)
    checks.ok(state["ok"] is True, f"ключ в порядке: ok={state['ok']}")
    checks.ok(state["level"] == "ok", f"уровень ok, получен {state['level']}")
    checks.ok(key_watch.warning(state) == "", "предупреждения нет")
    checks.ok("100 из 200" in key_watch.digits(state),
              f"цифры названы: {key_watch.digits(state)}")
    checks.ok("бонусных рублей 100" in key_watch.digits(state),
              f"бонусные рубли названы: {key_watch.digits(state)}")


def low_case(checks: Checks) -> None:
    key_watch._get = make_get(usage=190.0, remaining=10.0, credits=23.08)
    state = key_watch.status(force=True)
    checks.ok(state["level"] == "warn", f"малый остаток: warn, "
                                       f"получен {state['level']}")
    text = key_watch.warning(state)
    checks.ok(text.startswith("Внимание:"),
              f"текст предупреждения начинается словами «Внимание:»: "
              f"{text[:40]}")
    checks.ok("10 из 200" in text and "23 рубля" in text,
              f"в предупреждении точные цифры: {text}")
    checks.ok("Пополните баланс" in text,
              "в предупреждении сказано, что делать")


def exhausted_case(checks: Checks) -> None:
    key_watch._get = make_get(remaining=0.0, credits=0.0)
    state = key_watch.status(force=True)
    checks.ok(state["level"] == "error", f"израсходованный баланс: error, "
                                        f"получен {state['level']}")
    text = key_watch.warning(state)
    checks.ok("Баланс API-ключа провайдера израсходован" in text,
              "стоп-текст назван балансом")
    checks.ok("остаток лимита 0 рублей, бонусных рублей 0" in text,
              f"стоп-текст называет нулевые цифры: {text}")
    checks.ok("settings/billing" in text and "settings/keys" in text,
              "стоп-текст называет и баланс, и лимит ключа")
    checks.ok("новые ответы не работают" in text,
              "стоп-текст объясняет последствие")


def disabled_case(checks: Checks) -> None:
    key_watch._get = make_get(usage=100.0, remaining=100.0, disabled=True)
    state = key_watch.status(force=True)
    checks.ok(state["level"] == "error", "отключённый ключ: error")
    text = key_watch.warning(state)
    checks.ok("отключён" in text and "routerai.ru" in text,
              f"текст отключённого ключа: {text}")
    checks.ok(state["disabled"] is True, "признак disabled прочитан")


def credits_case(checks: Checks) -> None:
    key_watch._get = make_get(usage=100.0, remaining=100.0, credits=0.0)
    state = key_watch.status(force=True)
    checks.ok(state["level"] == "error", "credits 0: error")
    text = key_watch.warning(state)
    checks.ok("израсходован" in text and "бонусных рублей 0" in text,
              f"бонусные рубли 0 останавливают работу: {text}")


def account_case(checks: Checks) -> None:
    key_watch._get = make_get(key_status=503, key_body=NO_KEY_BODY)
    state = key_watch.status(force=True)
    checks.ok(state["level"] == "error", "заблокированный аккаунт: error")
    text = key_watch.warning(state)
    checks.ok("не узнал ключ" in text, f"текст аккаунта: {text}")
    checks.ok("routerai.ru" in text and "settings/keys" not in text,
              "текст аккаунта ведёт в кабинет")
    checks.ok("support@routerai.ru" in text, "текст аккаунта называет поддержку")
    checks.ok(key_watch.account_error(NO_KEY_BODY) == text,
              "account_error узнаёт «User not found» с кодом 401")
    checks.ok(key_watch.account_error('{"error":{"message":"rate limited"}}')
              == "", "account_error молчит о посторонних ошибках")


def cache_case(checks: Checks) -> None:
    key_watch._get = make_get(usage=100.0, remaining=100.0, credits=100.0)
    first = key_watch.status(force=True)

    def broken(url: str, api_key: str):
        raise OSError("сеть отключена")

    key_watch._get = broken
    cached = key_watch.status()
    checks.ok(cached["level"] == "ok" and cached["ok"] is True,
              "кэш отдаёт последнюю проверку без сети")
    forced = key_watch.status(force=True)
    checks.ok(forced["ok"] is False and forced["level"] == "unknown",
              "сеть пропала: проверка помечается неудачной")
    checks.ok("сеть" in forced["message"],
              f"сообщение о сети: {forced['message']}")
    checks.ok(first["level"] == "ok", "состояние до обрыва сети было прежним")


def tool_case(checks: Checks) -> None:
    key_watch._get = make_get()
    state = key_watch.status(force=True)
    result = tools.REGISTRY.execute(TOOL, {"force": True}, mode="do")
    checks.ok(result.status == "ok", f"инструмент выполнился: {result.status}")
    text = result.output
    checks.ok("Ключ «tars»" in text, f"инструмент называет ключ: {text[:60]}")
    checks.ok("163 из 200" in text, "инструмент называет расход и лимит")
    checks.ok("остаток 37" in text, "инструмент называет остаток")
    checks.ok("бонусных рублей: 23" in text,
              f"инструмент называет бонусные рубли: {text[:140]}")
    checks.ok(state["level"] == "warn" and "Внимание:" in text,
              "инструмент добавляет предупреждение")
    checks.ok(SECRET_VALUE not in text, "значение ключа не попадает в отчёт")
    advised = tools.REGISTRY.execute(TOOL, {}, mode="advise")
    checks.ok(advised.status == "ok", "инструмент чтения работает в «Советуй»")


def settings_case(checks: Checks) -> None:
    key_watch._get = make_get()
    key_watch.status(force=True)
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (STATE_KEY,))
    checks.ok(row is not None, "настройка key_watch_state записана")
    saved = json.loads(str((row or {}).get("value") or "{}"))
    checks.ok(saved.get("usage") == 162.6 and saved.get("limit") == 200.0,
              f"в настройке цифры ключа: {saved.get('usage')} из "
              f"{saved.get('limit')}")
    checks.ok(saved.get("credits") == 23.08, "в настройке credits")
    public = key_watch.public_state()
    checks.ok(public["ok"] is True, "public_state помечает проверку выполненной")
    checks.ok(public["digits"] and "37" in public["digits"],
              f"public_state отдаёт цифры: {public['digits']}")
    checks.ok(SECRET_VALUE not in json.dumps(public, ensure_ascii=False),
              "public_state не отдаёт значение ключа")
    checks.ok(public["mask"].endswith(SECRET_VALUE[-4:]),
              f"public_state отдаёт только маску: {public['mask']}")
    stored = key_watch.read_state()
    checks.ok(stored.get("usage") == 162.6,
              "read_state читает настройку без сети")
    snapshot = key_watch.snapshot()
    checks.ok(snapshot.get("limit") == 200.0,
              "snapshot читает состояние без сети")


def translate_case(checks: Checks) -> None:
    key_watch._get = make_get()
    key_watch.status(force=True)
    text = providers.translate_http(401, NO_KEY_BODY)
    checks.ok("Ключ провайдера отклонён" in text,
              "прежний текст 401 сохранён")
    checks.ok("Состояние ключа" in text and "37" in text,
              f"к тексту 401 добавлены цифры ключа: {text}")
    checks.ok("не узнал ключ" in text,
              "ответ «User not found» объяснён по-русски")
    plain = providers.translate_http(404, '{"error":{"message":"no route"}}')
    checks.ok("Провайдер не нашёл этот метод" in plain
              and "Состояние ключа" not in plain,
              "404 остаётся без добавки про ключ")


def daemon_case(checks: Checks) -> None:
    key_watch._get = make_get(usage=100.0, remaining=100.0, credits=100.0)
    with key_watch._lock:
        key_watch._cache["status"] = {}
        key_watch._cache["checked_at"] = 0.0
    app.start_key_watch_daemon()
    deadline = time.monotonic() + 3.0
    filled = False
    while time.monotonic() < deadline:
        with key_watch._lock:
            if key_watch._cache.get("status"):
                filled = True
                break
        time.sleep(0.05)
    checks.ok(filled, "фоновый поток проверил ключ при запуске")
    checks.ok(config.KEY_WATCH_PERIOD_SECONDS == 1800,
              f"период слежения 1800 секунд: "
              f"{config.KEY_WATCH_PERIOD_SECONDS}")


def setup_provider() -> tuple[int, int, str, bool]:
    """Включает провайдера RouterAI с ключом этого теста и запоминает прежний.

    Активный провайдер в базе может быть любым, а проверка ключа смотрит
    именно на него. Прежние значения возвращаются в finally.
    """
    row = db.fetch_one(
        "SELECT * FROM providers WHERE lower(name) = lower(?)",
        (config.DEFAULT_PROVIDER_NAME,),
    )
    created = row is None
    if created:
        provider_id = db.execute(
            "INSERT INTO providers (name, base_url, api_key_secret, is_active) "
            "VALUES (?, ?, ?, 0)",
            (config.DEFAULT_PROVIDER_NAME, config.DEFAULT_BASE_URL, SECRET_NAME),
        )
        old_secret = SECRET_NAME
    else:
        provider_id = int(row["id"])
        old_secret = str(row.get("api_key_secret") or SECRET_NAME)
        db.execute(
            "UPDATE providers SET api_key_secret = ? WHERE id = ?",
            (SECRET_NAME, provider_id),
        )
    active = db.fetch_one("SELECT id FROM providers WHERE is_active = 1")
    saved_id = int(active["id"]) if active else 0
    db.execute("UPDATE providers SET is_active = 0")
    db.execute("UPDATE providers SET is_active = 1 WHERE id = ?", (provider_id,))
    return provider_id, saved_id, old_secret, created


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    checks = Checks()
    saved_key = secrets.get_value(SECRET_NAME)
    secrets.set_value(SECRET_NAME, SECRET_VALUE)
    provider_id, saved_id, old_secret, created = setup_provider()
    real_get = key_watch._get
    try:
        ok_case(checks)
        low_case(checks)
        exhausted_case(checks)
        disabled_case(checks)
        credits_case(checks)
        account_case(checks)
        cache_case(checks)
        tool_case(checks)
        settings_case(checks)
        translate_case(checks)
        daemon_case(checks)
    finally:
        key_watch._get = real_get
        with key_watch._lock:
            key_watch._cache["status"] = {}
            key_watch._cache["checked_at"] = 0.0
        db.execute("DELETE FROM settings WHERE key = ?", (STATE_KEY,))
        if saved_id:
            db.execute("UPDATE providers SET is_active = 0")
            db.execute(
                "UPDATE providers SET is_active = 1 WHERE id = ?", (saved_id,)
            )
        if old_secret != SECRET_NAME:
            db.execute(
                "UPDATE providers SET api_key_secret = ? WHERE id = ?",
                (old_secret, provider_id),
            )
        if created:
            db.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
        if saved_key is None:
            secrets.delete_value(SECRET_NAME)
        else:
            secrets.set_value(SECRET_NAME, saved_key)
        checks.ok(secrets.get_value(SECRET_NAME) == saved_key,
                  "прежнее значение ключа возвращено на место")

    if checks.failures:
        print("\nПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("\nСЛЕЖЕНИЕ ЗА КЛЮЧОМ ПРОЙДЕНО")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())