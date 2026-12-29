"""Распознавание документов: выбор Vision-модели из кэша, черновик полей."""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from . import db, errors, models_catalog, orgcard, providers

PRIORITY_KEYS = ("vision", "vl", "gemini", "gpt-4o")
MAX_PAGES = 12
IMAGE_KIND_DEFAULT = "image/jpeg"

PASSPORT_FIELDS = (
    ("doc_type", "Тип документа"),
    ("full_name", "ФИО"),
    ("birth_date", "Дата рождения"),
    ("passport_series", "Серия"),
    ("passport_number", "Номер"),
    ("passport_issued_by", "Кем выдан"),
    ("passport_issued_at", "Дата выдачи"),
    ("passport_code", "Код подразделения"),
    ("passport_code_plain", "Код подразделения без дефиса"),
    ("gender", "Пол"),
)

ORG_KEYS = orgcard.FIELDS

RUSSIAN_ALIASES = {
    "фио": "full_name",
    "фамилия": "full_name",
    "дата рождения": "birth_date",
    "серия": "passport_series",
    "номер": "passport_number",
    "кем выдан": "passport_issued_by",
    "дата выдачи": "passport_issued_at",
    "код подразделения": "passport_code",
    "код подразделения без дефиса": "passport_code_plain",
    "тип документа": "doc_type",
    "пол": "gender",
}

PASSPORT_PROMPT = (
    "Ты распознаёшь паспорт гражданина РФ на фотографии или скане. "
    "Верни только JSON без пояснений и без markdown. "
    "Поля: doc_type, full_name, birth_date, passport_series, passport_number, "
    "passport_issued_by, passport_issued_at, passport_code, passport_code_plain, "
    "gender. Даты пиши как в документе. Код подразделения верни дважды: "
    "с дефисом (123-456) и без дефиса (123456). Нечитаемое поле оставь "
    "пустой строкой."
)

ORG_PROMPT = (
    "Ты распознаёшь реквизиты организации (ИП) на фотографии или скане "
    "документа. Верни только JSON без пояснений. Поля: inn, ogrnip, okpd, "
    "okved, bank_account, bank_name, bik, corr_account, address, phone, email, "
    "tax_system, tax_rate, egrip_file, egrip_expires. Нечитаемое поле оставь "
    "пустой строкой."
)

PAGE_MARK = re.compile(r"(?:[ _\-.])?\(?(?:стр|page|лист|p)[ _\-.]*(\d{1,3})\)?$", re.IGNORECASE)
BARE_NUM = re.compile(r"(?:[ _\-.])\(?(\d{1,2})\)?$")
_WORD = re.compile(r"[\w\-]+", re.UNICODE)


def page_key(stem: str) -> str:
    """Имя документа без признака страницы: «…_стр2» и «…» — один документ."""
    base = stem.strip()
    stripped = PAGE_MARK.sub("", base).rstrip(" _-.")
    if stripped != base:
        return stripped
    match = BARE_NUM.search(base)
    if match:
        without = BARE_NUM.sub("", base).rstrip(" _-.")
        if without and any(letter.isdigit() for letter in without):
            return without
    return base


def page_groups(names: list[str]) -> list[list[str]]:
    """Группирует имена файлов по документам. Порядок загрузки сохраняется."""
    groups: dict[str, list[str]] = {}
    order: list[str] = []
    for name in names:
        key = page_key(Path(name).stem).lower()
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(name)
    return [groups[key] for key in order]


def _score(model_id: str) -> int:
    low = (model_id or "").lower()
    for index, key in enumerate(PRIORITY_KEYS):
        if key in low:
            return index
    return len(PRIORITY_KEYS)


def _candidates() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Пары «провайдер, модель» из кэша: сначала активный провайдер."""
    provider = models_catalog.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="распознавание",
        )
    rows = db.fetch_all(
        "SELECT * FROM models WHERE provider_id = ? ORDER BY model_id", (provider["id"],)
    )
    pairs = [(provider, row) for row in rows]
    if pairs:
        return pairs
    rows = db.fetch_all("SELECT * FROM models ORDER BY cached_at DESC LIMIT 200")
    for row in rows:
        owner = models_catalog.provider_by_id(row["provider_id"]) or provider
        pairs.append((owner, row))
    return pairs


def _has_image(row: dict[str, Any]) -> bool:
    return "image" in str(row.get("input_modalities") or "").lower()


def pick_vision_model() -> tuple[dict[str, Any], str]:
    """Выбирает Vision-модель из кэша. Основная модель чата не меняется.

    Выбранная в чате мультимодальная модель идёт первой: человек выбрал
    её сам (например, GLM или Qwen с картинками), а не ту, что первой
    попалась в сортировке каталога.
    """
    pairs = _candidates()
    chat_model = models_catalog.current_model_id()
    for provider, row in pairs:
        if row["model_id"] == chat_model and _has_image(row):
            return provider, row["model_id"]
    vision = [pair for pair in pairs if _has_image(pair[1])]
    if vision:
        vision.sort(key=lambda item: (_score(item[1]["model_id"]), item[1]["model_id"]))
        return vision[0][0], vision[0][1]["model_id"]
    raise errors.TarsError(
        "В списке моделей нет модели, которая принимает картинки. "
        "Откройте Настройки и нажмите «Проверить подключение» у провайдера.",
        step="распознавание",
    )


def _image_parts(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    parts = []
    for page in pages[:MAX_PAGES]:
        encoded = base64.b64encode(page["data"]).decode("ascii")
        parts.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{page['mime']};base64,{encoded}"},
            }
        )
    return parts


def ask_model(
    provider: dict[str, Any],
    model: str,
    prompt: str,
    pages: list[dict[str, Any]],
) -> str:
    """Отправляет страницы документа на Vision-модель и возвращает её ответ."""
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    content.extend(_image_parts(pages))
    messages = [
        {"role": "system", "content": "Ты извлекаешь данные из документов. "
                                      "Отвечай кратко и только данными."},
        {"role": "user", "content": content},
    ]
    # reasoning_effort="none" обязателен: RouterAI без поля reasoning
    # отвечает 500 на любой запрос, а распознаванию размышления не нужны.
    # Поток, а не обычный режим: страница картинки может идти дольше
    # 90 секунд, под которые рассчитан обычный запрос.
    result = providers.chat(
        provider, model, messages, tools=None, reasoning_effort="none", stream=True
    )
    return str(result.text or "").strip()


def _extract_json(answer: str) -> dict[str, Any] | None:
    match = re.search(r"\{", answer or "")
    if not match:
        return None
    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(answer[match.start():])
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _from_lines(answer: str, keys: tuple[str, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for line in (answer or "").splitlines():
        if ":" not in line:
            continue
        label, _, value = line.partition(":")
        key = _normalize_key(label.strip())
        if key in keys and value.strip():
            result[key] = value.strip().strip("*`")
    return result


def _normalize_key(label: str) -> str:
    low = label.lower()
    if low in RUSSIAN_ALIASES:
        return RUSSIAN_ALIASES[low]
    return low


PASSPORT_KEYS = tuple(key for key, _ in PASSPORT_FIELDS)


def parse_draft(answer: str, kind: str) -> dict[str, Any]:
    """Превращает ответ модели в черновик полей документа."""
    keys = PASSPORT_KEYS if kind != "org" else ORG_KEYS
    data = _extract_json(answer)
    if data:
        draft = {}
        for label, value in data.items():
            key = _normalize_key(str(label))
            if key in keys:
                draft[key] = "" if value is None else str(value).strip()
        if draft:
            return draft
    return _from_lines(answer, keys)


FIELD_LABELS = dict(PASSPORT_FIELDS)
FIELD_LABELS.update({key: orgcard.LABELS.get(key, key) for key in ORG_KEYS})


def field_labels(kind: str) -> dict[str, str]:
    if kind == "org":
        return {key: orgcard.LABELS.get(key, key) for key in ORG_KEYS}
    return dict(FIELD_LABELS)


def recognize(pages: list[dict[str, Any]], kind: str = "passport") -> dict[str, Any]:
    """Распознаёт один документ: страницы склеиваются в один черновик."""
    if not pages:
        raise errors.TarsError("Страницы документа не переданы.", step="распознавание")
    provider, model = pick_vision_model()
    prompt = ORG_PROMPT if kind == "org" else PASSPORT_PROMPT
    if len(pages) > 1:
        prompt = (
            f"{prompt} Это страницы одного документа ({len(pages)} шт). "
            "Склей их в один ответ."
        )
    answer = ask_model(provider, model, prompt, pages)
    draft = parse_draft(answer, kind)
    if not draft:
        raise errors.TarsError(
            "Модель не вернула данные документа. Снимите фото ровнее, "
            "без бликов, и загрузите снова.",
            step="распознавание",
        )
    return {
        "draft": draft,
        "labels": field_labels(kind),
        "kind": kind,
        "model": model,
        "pages": [page["name"] for page in pages],
    }


def image_pages(name: str, data: bytes) -> list[dict[str, Any]]:
    """Одна картинка — одна страница. PDF разбирается на картинки страниц."""
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        pages = _pdf_pages(name, data)
        if pages:
            return pages
        raise errors.TarsError(
            "В PDF не нашлись картинки страниц. Сделайте снимок экрана страницы "
            "и загрузите его как PNG или JPG.",
            step="распознавание",
        )
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
        return [{"name": name, "data": data, "mime": _mime(suffix)}]
    raise errors.TarsError(
        "Загрузите фото, скан или страницу PDF в формате PNG, JPG или PDF.",
        step="распознавание",
    )


def _mime(suffix: str) -> str:
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
    }.get(suffix, IMAGE_KIND_DEFAULT)


def _pdf_pages(name: str, data: bytes) -> list[dict[str, Any]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    stem = Path(name).stem
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(reader.pages):
        for image in page.images:
            if len(pages) >= MAX_PAGES:
                return pages
            pages.append(
                {
                    "name": f"{stem}_стр{index + 1}_{Path(image.name).stem}",
                    "data": image.data,
                    "mime": _mime(Path(image.name).suffix.lower()),
                }
            )
    return pages