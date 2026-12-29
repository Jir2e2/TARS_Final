"""Распознавание речи: запись с микрофона отдаёт текст через провайдера моделей."""

from __future__ import annotations

from typing import Any

from . import db, documents, errors, models_catalog, providers

TRANSCRIBE_MODELS = (
    "google/gemini-3.5-transcribe",
    "fish-audio/transcribe-1",
    "meta/muse-voice-transcribe-1.0",
)
DEFAULT_MODEL = TRANSCRIBE_MODELS[0]
LANGUAGE = "ru"
STEP = "распознавание речи"
AUDIO_MIME = "audio/webm"


def transcribe_models() -> list[str]:
    """Модели распознавания речи: проверенные плюс найденные в кэше каталога."""
    rows = db.fetch_all(
        "SELECT model_id, input_modalities FROM models ORDER BY cached_at DESC LIMIT 400"
    )
    known = [row["model_id"] for row in rows if "audio" in str(row.get("input_modalities") or "")]
    result = [model for model in TRANSCRIBE_MODELS if model in known]
    result += [model for model in known if model not in result]
    for model in TRANSCRIBE_MODELS:
        if model not in result:
            result.append(model)
    return result


def pick_model() -> str:
    models = transcribe_models()
    return models[0] if models else DEFAULT_MODEL


def transcribe(file_bytes: bytes, filename: str = "речь.webm", model: str = "") -> str:
    """Превращает запись голоса в текст: ответ провайдера одной строкой."""
    data = file_bytes or b""
    if not data:
        raise errors.TarsError(
            "Запись пустая. Нажмите микрофон, скажите фразу и нажмите «Остановить запись».",
            step=STEP,
        )
    provider = models_catalog.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step=STEP,
        )
    chosen = model if model in TRANSCRIBE_MODELS else pick_model()
    payload = _request(provider, chosen, data, filename)
    text = _text(payload)
    if not text:
        raise errors.TarsError(
            f"Модель {chosen} не вернула текст. Скажите фразу громче и повторите.",
            step=STEP,
        )
    return text


def _text(payload: dict[str, Any]) -> str:
    """Достаёт текст из ответа: поле text на верхнем уровне либо внутри data."""
    if not isinstance(payload, dict):
        return ""
    raw = payload.get("text")
    if raw is None and isinstance(payload.get("data"), dict):
        raw = payload["data"].get("text")
    return str(raw or "").strip()


def _urls(base_url: str) -> list[str]:
    """Адреса распознавания: прямой путь и запасной через /api/v1."""
    base = base_url.rstrip("/")
    urls = [f"{base}/audio/transcriptions"]
    if not base.endswith("/api/v1"):
        urls.append(f"{base}/api/v1/audio/transcriptions")
    return urls


def _filename(name: str) -> str:
    """Имя файла записи без пути: его видит провайдер в поле file."""
    cleaned = documents.clean_name(name or "речь.webm")
    return cleaned if "." in cleaned else f"{cleaned}.webm"


def _request(
    provider: dict[str, Any], model: str, data: bytes, filename: str
) -> dict[str, Any]:
    """Запрос к провайдеру: пути перебираются, путь /api/v1 тоже подходит."""
    import httpx

    key = models_catalog.provider_key(provider)
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    form = {"model": model, "language": LANGUAGE}
    files = {"file": (_filename(filename), data, AUDIO_MIME)}
    last: Exception | None = None
    for url in _urls(provider["base_url"]):
        try:
            with httpx.Client(timeout=180.0, follow_redirects=True) as client:
                response = client.post(url, data=form, files=files, headers=headers)
        except httpx.HTTPError as exc:
            last = exc
            continue
        if response.status_code >= 400:
            message = providers.translate_http(response.status_code, response.text)
            if response.status_code == 404:
                last = errors.ProviderError(message, status=404, step=STEP)
                continue
            raise errors.ProviderError(message, status=response.status_code, step=STEP)
        try:
            answer = response.json()
        except ValueError as exc:
            raise errors.ProviderError(
                "Провайдер ответил не текстом распознавания. Попробуйте другую модель.",
                step=STEP,
            ) from exc
        return answer if isinstance(answer, dict) else {}
    raise errors.ProviderError(
        "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
        step=STEP,
    ) from last