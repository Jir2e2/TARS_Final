"""Инструмент чата: подключить провайдера моделей по названию и ключу.

Заказчик работает только через чат и не открывает экран «Провайдеры».
Фраза «подключи провайдера RouterAI ключ ...» создаёт провайдера,
сохраняет ключ в зашифрованные secrets, загружает список моделей
и делает провайдера активным. Если ключа ещё нет, инструмент просит
его маскированным полем (как request_secret), а после вставки ключа
модель вызывает инструмент снова с теми же параметрами.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, models_catalog, secrets

# Заготовки провайдеров: название → (имя в базе, базовый адрес, имя ключа).
# Имя ключа для заготовок — принятое в программе: RouterAI живёт с ключом
# ROUTERAI_API_KEY из экрана «Ключи», поэтому инструмент берёт его же.
PRESETS: dict[str, tuple[str, str, str]] = {
    "routerai": ("RouterAI", "https://routerai.ru", "ROUTERAI_API_KEY"),
    "openrouter": ("OpenRouter", "https://openrouter.ai",
                   "OPENROUTER_API_KEY"),
    "deepseek": ("DeepSeek", "https://deepseek.com", "DEEPSEEK_API_KEY"),
    "openai": ("OpenAI", "https://openai.com", "OPENAI_API_KEY"),
}

_NAME_CLEAN = re.compile(r"[^A-Za-z0-9]+")


def _secret_name(name: str) -> str:
    """Имя ключа провайдера: PROVIDER_<НАЗВАНИЕ>_KEY.

    Такой вид проходит белый список инструмента request_secret
    (шаблон PROVIDER_*_KEY), поэтому поле ввода ключа не отклоняется.
    """
    cleaned = _NAME_CLEAN.sub("_", name).strip("_").upper()
    if not cleaned:
        cleaned = "DEFAULT"
    return f"PROVIDER_{cleaned}_KEY"


def _preset(name: str) -> tuple[str, str, str] | None:
    """Ищет название среди заготовок: «routerai» и «RouterAI» — одно и то же."""
    key = str(name or "").strip().lower()
    for alias, item in PRESETS.items():
        if key == alias or key == item[0].strip().lower():
            return item
    return None


def tool_connect(args: dict[str, Any]) -> str:
    """Сохраняет провайдера, проверяет ключ, грузит модели, включает провайдера."""
    args = args or {}
    raw_name = str(args.get("name") or "").strip()
    if not raw_name:
        raise errors.TarsError(
            "Укажите название провайдера, например RouterAI.", step="провайдер"
        )
    preset = _preset(raw_name)
    name = preset[0] if preset else raw_name
    base_url = str(
        args.get("base_url") or (preset[1] if preset else "")
    ).strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise errors.TarsError(
            "Нужен базовый адрес провайдера (http:// или https://). "
            "Скажите, например: «подключи провайдера RouterAI, "
            "адрес https://routerai.ru, ключ ...».",
            step="провайдер",
        )
    # Имя ключа: у заготовки принятое в программе (RouterAI →
    # ROUTERAI_API_KEY), у своего провайдера — шаблон PROVIDER_*_KEY.
    secret_name = preset[2] if preset else _secret_name(name)
    api_key = str(args.get("api_key") or "").strip()
    if api_key:
        secrets.set_value(secret_name, api_key)

    row = db.fetch_one(
        "SELECT * FROM providers WHERE lower(name) = lower(?)", (name,)
    )
    if row is None:
        provider_id = db.execute(
            "INSERT INTO providers (name, base_url, api_key_secret, is_active) "
            "VALUES (?, ?, ?, 0)",
            (name, base_url, secret_name),
        )
        row = {
            "id": provider_id,
            "name": name,
            "base_url": base_url,
            "api_key_secret": secret_name,
            "is_active": 0,
        }
    else:
        provider_id = int(row["id"])
        # Имя ключа: берём то, что уже заполнено значением. Строка могла
        # ошибиться в прошлом (имя без значения), тогда возвращаем принятое.
        stored = str(row.get("api_key_secret") or "")
        chosen = stored if (stored and secrets.get_value(stored)) else secret_name
        db.execute(
            "UPDATE providers SET name = ?, base_url = ?, api_key_secret = ? "
            "WHERE id = ?",
            (name, base_url, chosen, provider_id),
        )

    if not secrets.get_value(secret_name):
        # Ключа ещё нет: программа просит его маскированным полем в чате.
        # После вставки ключа инструмент вызывают снова с теми же данными.
        raise errors.NeedsInput(
            f"Для провайдера «{name}» нужен ключ API. Вставьте его в поле ниже.",
            kind="secret",
            question=(
                f"Ключ провайдера «{name}» (адрес {base_url}). Вставьте ключ "
                "одним сообщением: агент сохранит его и дозагрузит модели."
            ),
            secret=secret_name,
            step="провайдер",
        )

    try:
        models = models_catalog.list_models(row)
    except errors.ProviderError as exc:
        # Ошибку провайдера переводим в понятный текст: 401, 402, 429 и прочее.
        return (
            f"Провайдер «{name}» сохранён (адрес {base_url}), но список моделей "
            f"не получен: {exc.message}. Проверьте ключ и адрес, затем скажите "
            f"«подключи провайдера {name}» ещё раз."
        )
    except Exception as exc:  # noqa: BLE001 - сеть отдаёт любые ошибки
        errors.log_error(exc, f"провайдер {name}")
        return (
            f"Провайдер «{name}» сохранён, но соединение не удалось. "
            "Проверьте интернет и скажите «подключи провайдера» ещё раз."
        )

    db.execute("UPDATE providers SET is_active = 0")
    db.execute("UPDATE providers SET is_active = 1 WHERE id = ?", (provider_id,))
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('provider_id', ?)",
        (str(provider_id),),
    )
    return (
        f"Провайдер «{name}» подключён и стал активным. "
        f"Моделей загружено: {len(models)}. Выбор модели: команда /model "
        "или фраза «выбери модель ...»."
    )


TOOLS = (
    {
        "name": "provider_connect",
        "description": (
            "Подключает провайдера моделей по названию и ключу. Примеры: "
            "«подключи провайдера RouterAI ключ ...», «добавь провайдера "
            "OpenRouter адрес https://openrouter.ai ключ ...». Заготовки: "
            "RouterAI (https://routerai.ru), OpenRouter "
            "(https://openrouter.ai), DeepSeek (https://deepseek.com), "
            "OpenAI (https://openai.com). Если ключа ещё нет, инструмент "
            "просит его маскированным полем: после вставки ключа вызови "
            "инструмент снова с тем же названием и адресом, чтобы завершить "
            "подключение."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Название провайдера: RouterAI, "
                    "OpenRouter, DeepSeek, OpenAI или своё",
                },
                "base_url": {
                    "type": "string",
                    "description": "Базовый адрес, если провайдер не из "
                    "заготовок",
                },
                "api_key": {
                    "type": "string",
                    "description": "Ключ API, если пользователь сразу "
                    "назвал его",
                },
            },
            "required": ["name"],
        },
        "handler": tool_connect,
        "dangerous": False,
        "read_only": False,
    },
)