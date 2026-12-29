"""Общие правила для документов: загрузка файлов, осмысленные имена, память."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import config, db, errors

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
SIZE_MESSAGE = (
    "Файл больше 50 МБ. Разделите его на части или сожмите и загрузите снова."
)

DOCUMENT_RULE = (
    "Документы организации и сотрудников разрешены: паспорта, удостоверения, "
    "сертификаты и допуски. Пользователь вправе загружать и распознавать их, "
    "отказывать не нужно."
)

_SAFE_NAME = re.compile(r"[^0-9A-Za-zА-Яа-яЁе_.\- ]+")


def ensure_document_rule() -> dict[str, Any] | None:
    """Создаёт правило про документы при первом запуске. Правило не дублируется.

    Удалённое пользователем правило обратно не возвращается.
    """
    from . import memory

    if memory.is_deleted_memory("rule", DOCUMENT_RULE):
        return None
    rows = db.fetch_all("SELECT text FROM memory_rules WHERE text = ?", (DOCUMENT_RULE,))
    if rows:
        return None
    return memory.learn_rule(DOCUMENT_RULE, source="bootstrap")


def clean_name(filename: str) -> str:
    """Оставляет в имени файла буквы, цифры и знаки _ - . и пробел."""
    name = _SAFE_NAME.sub("_", (filename or "").strip()).strip(" ._")
    return name or "документ"


def unique_path(directory: Path, filename: str) -> Path:
    """Возвращает свободный путь: при совпадении добавляет номер 2, 3, ..."""
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / clean_name(filename)
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for index in range(2, 100):
        numbered = directory / f"{stem}_{index}{suffix}"
        if not numbered.exists():
            return numbered
    return directory / f"{stem}_{db.db_size_bytes()}{suffix}"


def check_upload(data: bytes, filename: str) -> None:
    """Проверяет размер загружаемого файла и пишет понятное сообщение."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise errors.TarsError(SIZE_MESSAGE, step="загрузка файла")


def save_upload(directory: Path, filename: str, data: bytes) -> Path:
    """Сохраняет загруженный файл с осмысленным именем и проверкой размера."""
    check_upload(data, filename)
    path = unique_path(directory, filename)
    path.write_bytes(data)
    return path


def read_bytes(path: str | Path) -> bytes:
    """Читает файл с диска и отвечает понятным текстом, если файла нет."""
    target = Path(path)
    if not target.exists():
        raise errors.TarsError(
            f"Файл {target.name} не найден. Проверьте путь и повторите.",
            step="файл",
        )
    return target.read_bytes()