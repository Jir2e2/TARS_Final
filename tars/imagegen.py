"""Картинки: запрос к моделям RouterAI с выходом image, сохранение файла."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any

from . import artifacts, db, documents, errors, models_catalog, providers

IMAGE_MODELS = (
    "recraft/recraft-v4",
    "bytedance-seed/seedream-4.5",
    "sourceful/riverflow-v2.5-fast",
    "google/gemini-3.1-flash-image-preview",
)
DEFAULT_MODEL = IMAGE_MODELS[1]
DATA_URL = re.compile(r"data:(image/[a-zA-Z+.-]+);base64,([A-Za-z0-9+/=]+)")


def image_models() -> list[str]:
    """Модели с выходом image: сначала из кэша, остальные из списка."""
    rows = db.fetch_all(
        "SELECT model_id, output_modalities FROM models ORDER BY cached_at DESC LIMIT 400"
    )
    known = [row["model_id"] for row in rows if "image" in str(row.get("output_modalities") or "")]
    result = [model for model in IMAGE_MODELS if model in known]
    result += [model for model in known if model not in result]
    for model in IMAGE_MODELS:
        if model not in result:
            result.append(model)
    return result


def pick_model() -> str:
    models = image_models()
    return models[0] if models else DEFAULT_MODEL


def _decode_image(payload: dict[str, Any]) -> tuple[bytes, str] | None:
    """Достаёт картинку из ответа провайдера: как base64 внутри сообщения."""
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    parts: list[Any] = []
    if isinstance(message.get("content"), list):
        parts.extend(message["content"])
    images = message.get("images")
    if isinstance(images, list):
        parts.extend(images)
    for part in parts:
        if not isinstance(part, dict):
            continue
        url = ""
        mime = "image/png"
        if isinstance(part.get("image_url"), dict):
            url = str(part["image_url"].get("url") or "")
        elif part.get("b64_json"):
            return base64.b64decode(str(part["b64_json"])), mime
        elif isinstance(part.get("url"), str):
            url = part["url"]
        if url:
            matched = DATA_URL.search(url)
            if matched:
                return base64.b64decode(matched.group(2)), matched.group(1)
            if url.startswith("http"):
                data, mime = _download(url)
                if data:
                    return data, mime
    return None


def _download(url: str) -> tuple[bytes, str] | None:
    import httpx

    try:
        with httpx.Client(timeout=120.0, follow_redirects=True) as client:
            response = client.get(url)
        if response.status_code < 400 and response.content:
            kind = response.headers.get("content-type", "image/png").split(";")[0]
            return response.content, kind or "image/png"
    except httpx.HTTPError as exc:
        errors.log_error(exc, "картинка")
    return None


def _request(provider: dict[str, Any], model: str, prompt: str) -> dict[str, Any]:
    """Запрос к провайдеру: пути перебираются, путь /api/v1 тоже подходит."""
    import httpx

    key = models_catalog.provider_key(provider)
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    last: Exception | None = None
    for url in providers.chat_urls(provider["base_url"]):
        try:
            with httpx.Client(timeout=180.0, follow_redirects=True) as client:
                response = client.post(url, json=payload, headers=_headers(key))
        except httpx.HTTPError as exc:
            last = exc
            continue
        if response.status_code >= 400:
            message = providers.translate_http(response.status_code, response.text)
            if response.status_code == 404:
                last = errors.ProviderError(message, status=404, step="картинка")
                continue
            raise errors.ProviderError(
                message, status=response.status_code, step="картинка"
            )
        return response.json()
    raise errors.ProviderError(
        "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
        step="картинка",
    ) from last


def _headers(key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def generate(prompt: str, model: str = "", chat_id: int | None = None) -> dict[str, Any]:
    """Рисует картинку по описанию и сохраняет её в готовые файлы."""
    ask = (prompt or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, что нарисовать, например «схема подключения щита».",
            step="картинка",
        )
    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="картинка",
        )
    chosen = model if model in IMAGE_MODELS else pick_model()
    payload = _request(provider, chosen, ask)
    found = _decode_image(payload)
    if found is None:
        raise errors.TarsError(
            f"Модель {chosen} не вернула картинку. Выберите другую модель изображений "
            "в Настройках и повторите.",
            step="картинка",
        )
    data, mime = found
    documents.check_upload(data, "картинка")
    target = documents.unique_path(artifacts.ensure_dirs(), title_name(ask, mime))
    target.write_bytes(data)
    item = artifacts.save(
        kind="image",
        file_name=target.name,
        file_path=target,
        mime=mime,
        chat_id=chat_id,
        title=ask[:80],
    )
    result = dict(item)
    result["model"] = chosen
    result["message"] = "Картинка готова. Нажмите «Скачать», чтобы сохранить файл."
    return result


def title_name(prompt: str, mime: str = "image/png") -> str:
    """Имя файла картинки: суть запроса и расширение по типу ответа."""
    clean = re.sub(r"[^\w\- ]+", " ", prompt or "", flags=re.UNICODE).strip()
    stem = documents.clean_name(clean or "картинка").strip()[:40].strip()
    suffix = mime.split("/")[-1].replace("jpeg", "jpg") or "png"
    return f"{stem}.{suffix}"


def tool_generate(args: dict[str, Any]) -> str:
    """Инструмент агента: рисует картинку по описанию."""
    prompt = str(args.get("prompt") or args.get("query") or "").strip()
    model = str(args.get("model") or "")
    chat_id = args.get("chat_id")
    if not isinstance(chat_id, int):
        chat_id = None
    item = generate(prompt, model=model, chat_id=chat_id)
    return item["message"] + f" Ссылка: {item['download']}"


TOOLS = (
    {
        "name": "image_generate",
        "description": (
            "Рисует картинку по описанию (модель с выходом image). "
            "Используй, когда просят нарисовать, начертить или показать схему."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Что нарисовать"},
                "model": {"type": "string", "description": "Модель изображений, если нужна"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["prompt"],
        },
        "handler": tool_generate,
        "dangerous": False,
        "read_only": False,
    },
)