"""Клиент к OpenAI-совместимым провайдерам моделей (RouterAI и другие)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from . import config, errors, models_catalog, usage

DEFAULT_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}

# Общий предел одного потокового ответа: глубокое размышление законно
# занимает минуты, но бесконечный поток из мелких чанков шаг не удержит.
STREAM_DEADLINE_SECONDS = 600.0


def chat_urls(base_url: str) -> list[str]:
    """Адреса chat/completions с альтернативным путём /api/v1."""
    base = base_url.rstrip("/")
    first = f"{base}/chat/completions"
    urls = [first]
    if not base.endswith("/api/v1"):
        urls.append(f"{base}/api/v1/chat/completions")
    return urls


def _key_note(status: int, low: str, body: str) -> str:
    """Добавка к ошибке провайдера: цифры ключа и куда идти в кабинете.

    Ошибки 401/402/403 и ответы про «недостаточно средств» чаще всего значат
    одно: у ключа кончился остаток или credits. Программа дописывает точные
    цифры последней проверки ключа, чтобы человек не искал причину сам.
    """
    try:
        from . import key_watch
    except ImportError:  # ключевой модуль недоступен: ошибка остаётся как была
        return ""
    account = key_watch.account_error(body)
    if account:
        # Провайдер не узнал ключ: объясняем это и всё равно называем цифры.
        state = key_watch.snapshot()
        tail = f" {account}"
        if state.get("has_key"):
            figures = key_watch.digits(state)
            tail += (" Состояние ключа: "
                     + (figures or "цифры провайдер не сообщил") + ".")
        else:
            tail += (" Пополните баланс в кабинете routerai.ru "
                     "(settings/billing) и вставьте ключ в Настройках.")
        return tail
    balance_words = ("spending limit", "insufficient", "credit", "лимит расход",
                     "баланс", "user not found")
    if status not in (401, 402, 403) and not any(
        word in low for word in balance_words
    ):
        return ""
    state = key_watch.snapshot()
    if not state.get("has_key"):
        return (" API-ключ провайдера не вставлен. Пополните баланс в кабинете "
                "routerai.ru (settings/billing) и вставьте ключ в Настройках.")
    figures = key_watch.digits(state)
    note = " Состояние ключа: " + (figures or "цифры провайдер не сообщил") + "."
    if state.get("level") in ("error", "warn") and state.get("message"):
        note += " " + str(state.get("message"))
    return note


def translate_http(status: int, body: str) -> str:
    """Переводит ответ провайдера с кодом ошибки в понятный русский текст."""
    detail = ""
    try:
        data = json.loads(body)
        error = data.get("error") if isinstance(data, dict) else None
        detail = str((error or {}).get("message") or (data or {}).get("message") or "")[:200]
    except (ValueError, AttributeError):
        detail = body[:200]
    low = detail.lower()
    if "spending limit" in low or "лимит расход" in low or "insufficient" in low or "credit" in low:
        text = ("Закончился лимит расходов на ключе провайдера. Пополните баланс "
                "или вставьте другой ключ в Настройках.")
    elif status in (401, 403):
        text = "Ключ провайдера отклонён. Откройте Настройки, проверьте ключ и сохраните заново."
    elif status == 402:
        text = "У провайдера нет средств на счету. Пополните баланс или выберите другого провайдера."
    elif status == 404:
        text = "Провайдер не нашёл этот метод. Проверьте Base URL в Настройках."
    elif status == 429:
        text = "Провайдер ограничил частоту запросов. Подождите минуту и повторите."
    elif status >= 500:
        text = "Провайдер временно не работает. Попробуйте позже или смените модель."
    else:
        text = f"Провайдер ответил ошибкой {status}. Попробуйте другую модель."
    return f"{text}{_key_note(status, low, body)} Ответ сервера: {detail}".strip()


def _headers(api_key: str) -> dict[str, str]:
    headers = dict(DEFAULT_HEADERS)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _request(
    method: str, url: str, api_key: str, payload: dict | None = None
) -> httpx.Response:
    import httpx

    try:
        with httpx.Client(timeout=90.0, follow_redirects=True) as client:
            response = client.request(method, url, json=payload, headers=_headers(api_key))
    except httpx.HTTPError as exc:
        raise errors.ProviderError(
            "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
            step="модель",
        ) from exc
    if response.status_code >= 400:
        raise errors.ProviderError(
            translate_http(response.status_code, response.text),
            status=response.status_code,
        )
    return response


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatResult:
    text: str = ""
    reasoning: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    finish_reason: str = ""
    # Токены из объекта usage потока (stream_options include_usage).
    usage: dict[str, int] = field(default_factory=dict)
    # Модель, которую платформа назвала в ответе: сравниваем с запрошенной.
    returned_model: str = ""
    # Заметка для чата, когда платформа молча подменила модель на резервную.
    backup_note: str = ""


def substitution_note(requested: str, returned: str) -> str:
    """Текст подмены модели: пусто, если платформа ответила запрошенной.

    Человек выбирает модель в тулбаре. Площадка может тихо ответить
    резервной: без этой строки чат отвечал другой моделью, а заказчик
    не понимал, кто ему отвечает.
    """
    want = str(requested or "").strip()
    got = str(returned or "").strip()
    if not want or not got or want == got:
        return ""
    return f"платформа подменила модель {want} на {got}"


# Уровни размышлений: для OpenRouter-стиля доступен и полный выключатель «none».
REASONING_LEVELS = (
    "none", "minimal", "low", "medium", "high", "xhigh", "max",
)
# Уровни, которые понимает OpenAI-стиль поля reasoning_effort.
OPENAI_EFFORTS = ("low", "medium", "high")

# Провайдеры с API в стиле OpenRouter: размышления задаются объектом reasoning.
ROUTER_HOSTS = ("routerai", "openrouter")


def _reasoning_style(base_url: str) -> str:
    low = str(base_url or "").lower()
    return "openrouter" if any(host in low for host in ROUTER_HOSTS) else "openai"


def build_payload(
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    reasoning_effort: str | None = None,
    stream: bool = False,
    provider: dict[str, Any] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3 if temperature is None else float(temperature),
        "stream": stream,
    }
    if tools:
        payload["tools"] = tools
    # Предел вывода: короткий запрос вроде классификатору не нужен длинный
    # «хвост» пустых токенов.
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)
    level = str(reasoning_effort or "").strip().lower()
    if level in REASONING_LEVELS:
        if _reasoning_style((provider or {}).get("base_url")) == "openrouter":
            # Объект reasoning: effort задаёт силу размышлений, none их выключает.
            payload["reasoning"] = {"effort": level}
        elif level in OPENAI_EFFORTS:
            payload["reasoning_effort"] = level
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload


def _parse_answer(data: dict[str, Any], model: str) -> ChatResult:
    result = ChatResult(model=model)
    result.returned_model = str(data.get("model") or "")
    result.backup_note = substitution_note(model, result.returned_model)
    result.usage = usage.parse_usage(data.get("usage"))
    choices = data.get("choices") or []
    if not choices:
        return result
    choice = choices[0]
    result.finish_reason = str(choice.get("finish_reason") or "")
    message = choice.get("message") or {}
    result.text = str(message.get("content") or "")
    result.reasoning = str(
        message.get("reasoning_content") or message.get("reasoning") or ""
    )
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        args = function.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {"_raw": args}
        result.tool_calls.append(
            ToolCall(
                id=str(call.get("id") or f"call_{len(result.tool_calls)}"),
                name=str(function.get("name") or ""),
                arguments=args if isinstance(args, dict) else {"_raw": args},
            )
        )
    return result


def chat(
    provider: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    reasoning_effort: str | None = None,
    stream: bool = False,
    on_event=None,
    stop=None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> ChatResult:
    """Один запрос к модели. Повторы только на той же модели."""
    api_key = models_catalog.provider_key(provider)
    payload = build_payload(model, messages, tools, reasoning_effort, stream,
                            provider, temperature, max_tokens)
    try:
        return _chat_once(provider, model, payload, api_key, on_event, stop)
    except errors.ProviderError as exc:
        if exc.reason == "deadline":
            raise
        transient = exc.status is None or exc.status in (408, 429) or exc.status >= 500
        if not transient:
            raise
        errors.log_error(exc, f"модель {model}")
        raise errors.ProviderError(
            f"Модель {model} не ответила после {config.NETWORK_RETRIES} попыток. "
            "Программа не подменяет модель: выберите другую модель в тулбаре "
            "или повторите позже.",
            step="модель",
        ) from exc


def _chat_once(
    provider: dict[str, Any],
    model: str,
    payload: dict[str, Any],
    api_key: str,
    on_event=None,
    stop=None,
) -> ChatResult:
    last: Exception | None = None
    for attempt in range(config.NETWORK_RETRIES):
        for url in chat_urls(provider["base_url"]):
            try:
                if payload.get("stream"):
                    return _stream_answer(url, api_key, payload, model, on_event, stop)
                response = _request("POST", url, api_key, payload)
                return _parse_answer(response.json(), model)
            except errors.ProviderError as exc:
                if exc.status in (401, 402, 403) or exc.reason == "deadline":
                    raise
                last = exc
        if attempt + 1 < config.NETWORK_RETRIES:
            # Видимая строка в блоке шагов: молчание между попытками
            # выглядит как зависание, хотя ход ещё жив.
            _emit(on_event, {
                "type": "rule",
                "text": f"Модель не ответила, повторяю попытку {attempt + 2}.",
            })
        time.sleep(config.NETWORK_PAUSE_SECONDS)
    raise last or errors.ProviderError("Модель не ответила.", step="модель")


def _emit(on_event, event: dict[str, Any]) -> None:
    if on_event is not None:
        try:
            on_event(event)
        except Exception as exc:  # noqa: BLE001 - потребитель события не ломает ответ
            errors.log_error(exc, "on_event")


def _finish_tool_calls(calls: dict[int, ToolCall]) -> None:
    """Собирает аргументы вызовов инструментов из накопленных фрагментов."""
    for item in calls.values():
        raw = item.arguments.pop("_raw_args", "")
        if not item.id:
            item.id = f"call_{abs(hash(item.name)) % 100000}"
        if raw:
            try:
                item.arguments = json.loads(raw)
            except ValueError:
                item.arguments = {"_raw": raw}


def _apply_chunk(
    data: dict[str, Any],
    result: ChatResult,
    calls: dict[int, ToolCall],
    on_event=None,
) -> None:
    # Последний чанк потока несёт usage вместо choices: запоминаем его.
    if data.get("usage"):
        result.usage = usage.parse_usage(data["usage"])
    # Платформа может назвать модель в любом чанке: запоминаем названную,
    # сравнение с запрошенной делаем один раз по окончании потока.
    returned = str(data.get("model") or "").strip()
    if returned:
        result.returned_model = returned
    choices = data.get("choices") or []
    if choices:
        delta = choices[0].get("delta") or {}
        piece = delta.get("content")
        if piece:
            result.text += piece
            _emit(on_event, {"type": "delta", "text": piece})
        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
        if reasoning:
            result.reasoning += reasoning
            _emit(on_event, {"type": "reasoning", "text": reasoning})
        for call in delta.get("tool_calls") or []:
            index = int(call.get("index") or 0)
            item = calls.setdefault(index, ToolCall(id="", name=""))
            if call.get("id"):
                item.id = str(call["id"])
            function = call.get("function") or {}
            if function.get("name"):
                item.name = str(function["name"])
                _emit(on_event, {"type": "tool_start", "name": item.name})
            args = function.get("arguments")
            if args:
                item.arguments["_raw_args"] = str(item.arguments.get("_raw_args", "")) + args
        finish = choices[0].get("finish_reason")
        if finish:
            result.finish_reason = str(finish)


def _stream_answer(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    model: str,
    on_event=None,
    stop=None,
) -> ChatResult:
    import httpx

    result = ChatResult(model=model)
    calls: dict[int, ToolCall] = {}
    started = time.monotonic()
    try:
        with httpx.Client(timeout=300.0, follow_redirects=True) as client:
            with client.stream(
                "POST", url, json=payload, headers=_headers(api_key)
            ) as response:
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", "ignore")
                    raise errors.ProviderError(
                        translate_http(response.status_code, body),
                        status=response.status_code,
                    )
                for line in response.iter_lines():
                    if stop is not None and stop.is_set():
                        result.finish_reason = "stopped"
                        break
                    if time.monotonic() - started > STREAM_DEADLINE_SECONDS:
                        problem = errors.ProviderError(
                            "Модель отвечала дольше отведённого времени "
                            f"({STREAM_DEADLINE_SECONDS:.0f} секунд) и шаг "
                            "остановлен. Повторите запрос или выберите "
                            "другую модель.",
                            step="модель",
                        )
                        problem.reason = "deadline"
                        raise problem
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except ValueError:
                        continue
                    if data.get("error"):
                        raise errors.ProviderError(
                            translate_http(500, json.dumps(data["error"])), status=500
                        )
                    _apply_chunk(data, result, calls, on_event)
    except errors.ProviderError:
        raise
    except httpx.HTTPError as exc:
        raise errors.ProviderError(
            "Поток ответа прервался. Проверьте интернет и повторите запрос.",
            step="модель",
        ) from exc
    result.finish_reason = result.finish_reason or "stop"
    _finish_tool_calls(calls)
    result.tool_calls = [calls[key] for key in sorted(calls)]
    # Подмену модели называем один раз по окончании потока.
    result.backup_note = substitution_note(model, result.returned_model)
    return result


# Псевдонимы: каталог моделей доступен и через этот модуль.
list_models = models_catalog.list_models
fallback_model = models_catalog.fallback_model
current_model_id = models_catalog.current_model_id
active_provider = models_catalog.active_provider