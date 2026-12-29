"""Интерактивные инструменты агента: вопрос, ключ доступа, выбор модели.

Агент спрашивает пользователя, не бросая ход: обработчик бросает NeedsInput,
реестр превращает её в pending_question или pending_secret, а сессия ждёт
ответа и продолжает с того же места. Значения ключей не печатаются и не
логируются: наружу уходит только маска.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, models_catalog, secrets

# Сколько моделей отдаём списком по умолчанию.
MODEL_LIMIT = 20
# Сколько вариантов вопроса показываем кнопками.
OPTION_LIMIT = 8
# Имена ключей свои инструменты не выдумывают: только шаблон из Настроек.
PROVIDER_SECRET_RE = re.compile(r"^PROVIDER_[A-Z0-9_]{1,60}_KEY$")
# Текст отказа на имя ключа не из белого списка.
SECRET_DENIED = (
    "Ключ «{name}» не из списка разрешённых. Доступны: {known}. "
    "Обычно хватает PROVIDER_<НАЗВАНИЕ>_KEY или имени из Настроек."
)
NOT_FOUND_NOTE = (
    "Модель сохранена, но её нет в списке провайдера; нажмите "
    "«Проверить подключение» в настройках провайдера"
)


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _limit(args: dict[str, Any]) -> int:
    """Предел списка из аргументов: свой разумный, иначе по умолчанию."""
    try:
        value = int(args.get("limit") or MODEL_LIMIT)
    except (TypeError, ValueError):
        return MODEL_LIMIT
    return max(1, min(value, MODEL_LIMIT))


def _option(raw: Any) -> dict[str, str] | None:
    """Вариант ответа кнопкой: подпись, пояснение и значение для отправки."""
    if isinstance(raw, dict):
        label = _clean_text(raw.get("label") or raw.get("value") or raw.get("text"))
        if not label:
            return None
        item = {"label": label, "value": _clean_text(raw.get("value")) or label}
        note = _clean_text(raw.get("description") or raw.get("hint"))
        if note:
            item["description"] = note
        return item
    label = _clean_text(raw)
    if not label:
        return None
    return {"label": label, "value": label}


def _question_items(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Вопросы из аргументов: список словарей или строк, одной формой."""
    raw = args.get("questions")
    if not isinstance(raw, list):
        raw = [raw] if _clean_text(raw) else []
    items: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, dict):
            items.append(entry)
        elif isinstance(entry, str) and entry.strip():
            items.append({"question": entry.strip()})
    return [item for item in items if _clean_text(item.get("question"))]


def ask_user(args: dict[str, Any]) -> str:
    """Задаёт вопрос пользователю с кнопками ответа и ждёт ответ.

    Вызывай, когда нужно выбрать вариант или уточнение: «какой шаблон взять»,
    «какую модель включить». Свободный ввод пользователь наберёт сам.
    """
    args = args or {}
    items = _question_items(args)
    if not items:
        raise errors.TarsError(
            "Нужен хотя бы один вопрос пользователю.", step="вопрос"
        )
    lines: list[str] = []
    options: list[dict[str, str]] = []
    multiple = False
    for index, item in enumerate(items, start=1):
        text = _clean_text(item.get("question"))
        lines.append(f"{index}. {text}" if len(items) > 1 else text)
        if bool(item.get("multiple")):
            multiple = True
        if options:
            continue
        raw = item.get("options")
        if not isinstance(raw, list):
            raw = [raw] if _clean_text(raw) else []
        for entry in raw[:OPTION_LIMIT]:
            option = _option(entry)
            if option is not None:
                options.append(option)
    question = "\n".join(lines)
    if multiple:
        question += "\n(можно выбрать несколько вариантов: перечислите через запятую)"
    raise errors.NeedsInput(
        "Агент ждёт ответа пользователя на вопрос.",
        kind="question",
        question=question,
        options=options,
    )


def _secret_allowed(name: str) -> bool:
    """Белый список ключей: известные имена и ключи провайдеров."""
    if name in secrets.KEY_NAMES or PROVIDER_SECRET_RE.match(name):
        return True
    rows = db.fetch_all("SELECT api_key_secret FROM providers")
    return any(_clean_text(row.get("api_key_secret")) == name for row in rows)


def ask_secret(args: dict[str, Any]) -> str:
    """Просит у пользователя ключ доступа: он вводит его в чате маскированно.

    Вызывай, когда для работы нужен ключ: «нужен ключ RouterAI»,
    «вставьте ключ Rostender». Значение ключа программа не печатает.
    """
    args = args or {}
    name = _clean_text(args.get("name")).upper()
    reason = _clean_text(args.get("reason"))
    if not name:
        raise errors.TarsError(
            "Назовите ключ, например ROUTERAI_API_KEY.", step="ключ"
        )
    if not _secret_allowed(name):
        known = ", ".join(secrets.KEY_NAMES)
        raise errors.TarsError(
            SECRET_DENIED.format(name=name, known=known), step="ключ"
        )
    question = reason or "Вставьте ключ: он сохранится в зашифрованном виде."
    raise errors.NeedsInput(
        "Агент ждёт ключ доступа от пользователя.",
        kind="secret",
        question=question,
        secret=name,
    )


def model_list(args: dict[str, Any]) -> str:
    """Показывает список моделей провайдера и отмечает текущую.

    Вызывай, когда пользователь просит «какие модели есть», «покажи модели»
    или выбирает модель по названию.
    """
    args = args or {}
    query = _clean_text(args.get("query")).lower()
    limit = _limit(args)
    rows = db.fetch_all(
        "SELECT model_id, name, provider_id, context_length FROM models "
        "ORDER BY model_id"
    )
    current = models_catalog.current_model_id()
    if query:
        rows = [
            row
            for row in rows
            if query in str(row.get("model_id") or "").lower()
            or query in str(row.get("name") or "").lower()
        ]
    if not rows:
        if query:
            return f"По запросу «{args.get('query')}» моделей не нашлось."
        return "Список моделей пуст. Добавьте провайдера в Настройках."
    shown = rows[:limit]
    lines = [f"Моделей найдено: {len(rows)}, показываю {len(shown)}."]
    for row in shown:
        model_id = _clean_text(row.get("model_id"))
        name = _clean_text(row.get("name")) or model_id
        line = f"- {model_id} — {name}"
        context = row.get("context_length")
        if context:
            line += f" (контекст {context})"
        if model_id == current:
            line += " ← текущая"
        lines.append(line)
    return "\n".join(lines)


def select_model(args: dict[str, Any]) -> str:
    """Включает выбранную модель: выбор сохраняется для новых ответов.

    Вызывай, когда пользователь просит «включи модель deepseek-chat» или
    «переключи модель». Список моделей бери инструментом models.
    """
    args = args or {}
    model_id = _clean_text(args.get("model_id"))
    if not model_id:
        raise errors.TarsError(
            "Укажите модель, например «deepseek-chat».", step="модель"
        )
    cached = db.fetch_one(
        "SELECT model_id FROM models WHERE model_id = ?", (model_id,)
    )
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
        (model_id,),
    )
    if cached is None:
        # Молчаливую подмену не делаем: пользователь должен знать, что модели
        # нет в кэше провайдера и её надо проверить в Настройках.
        return NOT_FOUND_NOTE
    return f"Модель включена: {model_id}. Ответы будут на ней."


TOOLS = (
    {
        "name": "question",
        "description": (
            "Задаёт вопрос пользователю с кнопками ответа и ждёт ответа, "
            "не обрывая ход. Вызывай, когда нужно выбрать вариант или "
            "уточнить задачу: «на основе какой сметы считать», «какую модель "
            "включить». Для выбора нескольких вариантов ставь multiple: true."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "description": "Вопросы пользователю по порядку",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {
                                "type": "string",
                                "description": "Текст вопроса",
                            },
                            "options": {
                                "type": "array",
                                "description": (
                                    "Варианты ответа кнопками. Можно "
                                    "строками или объектами с полями label "
                                    "и description"
                                ),
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {"type": "string"},
                                        "description": {"type": "string"},
                                    },
                                },
                            },
                            "multiple": {
                                "type": "boolean",
                                "description": "Можно выбрать несколько вариантов",
                            },
                        },
                        "required": ["question"],
                    },
                },
            },
            "required": ["questions"],
        },
        "handler": ask_user,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "request_secret",
        "description": (
            "Просит у пользователя ключ доступа: пользователь вводит его в "
            "чате маскированно, значение сохраняется в secrets. Вызывай, когда "
            "для работы нужен ключ: «нужен ключ RouterAI», «вставьте ключ "
            "Rostender». Значение ключа не печатай."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Имя ключа из разрешённых: ROUTERAI_API_KEY, "
                        "ROSTENDER_API_KEY, YANDEX_EMAIL, "
                        "YANDEX_APP_PASSWORD или PROVIDER_<НАЗВАНИЕ>_KEY"
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "Зачем нужен ключ, показываем пользователю",
                },
            },
            "required": ["name"],
        },
        "handler": ask_secret,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "models",
        "description": (
            "Показывает список моделей провайдера и отмечает текущую. "
            "Вызывай, когда пользователь просит «какие модели есть» или "
            "выбирает модель по названию: «включи deepseek»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Поиск по названию или идентификатору модели",
                },
                "limit": {
                    "type": "integer",
                    "description": "Сколько моделей показать, по умолчанию 20",
                },
            },
        },
        "handler": model_list,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "select_model",
        "description": (
            "Включает выбранную модель: выбор сохраняется для новых ответов. "
            "Вызывай, когда пользователь просит «переключи модель» или "
            "«включи gpt-4o-mini». Список моделей бери инструментом models."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "model_id": {
                    "type": "string",
                    "description": "Идентификатор модели из списка models",
                },
            },
            "required": ["model_id"],
        },
        "handler": select_model,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
)