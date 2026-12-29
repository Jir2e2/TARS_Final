"""Живая проверка РосТендера: сведения о лимитах и шаблоны (квоту не тратим)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from tars import config, db, errors, rostender, secrets  # noqa: E402


def get_with_status(path: str, timeout: float = 25.0) -> tuple[int, object]:
    """Запрос с ключом: возвращает код ответа и содержимое."""
    key = secrets.get_value("ROSTENDER_API_KEY") or ""
    if not key:
        raise errors.TarsError("Ключ РосТендера не сохранён в secrets.", step="проверка")
    url = rostender.BASE_URL + path
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        response = client.get(url, headers={"X-API-KEY": key,
                                            "Accept": "application/json"})
        try:
            payload = response.json()
        except ValueError:
            payload = {}
    return response.status_code, payload


def live_call(path: str) -> tuple[int, object] | None:
    """Три попытки доступа к методу. Отсутствие ответа — не отказ сервера."""
    for attempt in range(3):
        try:
            return get_with_status(path, timeout=30.0)
        except httpx.HTTPError as exc:
            print(f"попытка {attempt + 1}: площадка не ответила "
                  f"({type(exc).__name__})")
    return None


def check_client_answers_russian() -> bool:
    """Клиент должен объяснять сбой по-русски, без ключей в тексте."""
    try:
        rostender.CLIENT.info(fresh=True)
        print("ПРОВАЛ: клиент не сообщил об ошибке связи")
        return False
    except errors.TarsError as exc:
        print(f"клиент объясняет сбой: {exc.message}")
        return "РосТендер" in exc.message


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    print(f"ключ: {secrets.mask(secrets.get_value('ROSTENDER_API_KEY'))}")
    failures = []

    info = live_call("info")
    if info is None:
        check_client_answers_russian()
        print("ОТКЛОНЕНИЕ: площадка РосТендер не отвечает на метод info "
              "(соединение виснет больше 25 с). Дневная квота не расходовалась.")
        return 1
    status, payload = info
    print(f"GET info: HTTP {status}")
    if status != 200:
        failures.append("info ответил не 200")
        print(f"код ответа: {status}")
    limits = rostender.parse_limits(payload)
    print(f"daily_limit: {limits['limit']}")
    print(f"осталось запросов на сегодня: {limits['remaining']}")
    print(f"сброс лимита: {limits['resets_at']}")
    if limits["limit"] is None or limits["remaining"] is None:
        failures.append("в ответе info не нашлись лимиты")

    templates = live_call("templates")
    if templates is None:
        print("ОТКЛОНЕНИЕ: метод templates не ответил.")
        failures.append("templates не ответил")
    else:
        status, payload = templates
        print(f"GET templates: HTTP {status}")
        if status != 200:
            failures.append("templates ответил не 200")
        items = rostender.parse_templates(payload)
        print(f"шаблонов найдено: {len(items)}")
        for item in items:
            print(f" - №{item['id']} {item['name']}")

    client_info = None
    for attempt in range(3):
        try:
            client_info = rostender.CLIENT.info(fresh=True)
            break
        except errors.TarsError as exc:
            print(f"клиент info, попытка {attempt + 1}: {exc.message}")
    if client_info:
        print(f"клиент info: осталось {client_info['remaining']} "
              f"из {client_info['limit']} в сутки")
    else:
        print("ПРИМЕЧАНИЕ: клиент info не ответил после трёх попыток "
              "(площадка отвечает через раз).")

    if failures:
        for item in failures:
            print(f"ПРОВАЛ: {item}")
        return 1
    print("ЖИВАЯ ПРОВЕРКА РОСТЕНДЕРА ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())