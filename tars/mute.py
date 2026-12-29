"""Запрет упоминания: документ, о котором попросили не говорить.

Пользователь говорит «не трогай КП, пока не попрошу» — документ уходит
под запрет, и шлюз не пропускает ответ, который его называет. Снимает
запрет тоже инструмент: пользователь снова спрашивает о документе,
модель снимает запрет через doc_mute и показывает документ по
инструменту.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors

TABLE = "chat_mute"
# Короткое имя ловит случайные слова: «дом» сидит внутри «домой».
MIN_NAME = 4
# Короткий вопрос при снятии: «покажи КП» называют двумя знаками.
MIN_LIFT = 2

NO_CHAT = (
    "Запрет упоминания привязан к чату, а чат не выбран. "
    "Напишите просьбу в чате: номер чата программа подставит сама."
)
SHORT_NAME = (
    "Название документа слишком короткое: нужно 4 знака и больше, "
    "иначе запрет ловит случайные слова."
)
SHORT_LIFT = (
    "Назовите документ двумя знаками и больше: по нему сниму запрет."
)
EMPTY_NAME = "Назовите документ: имя файла или короткое название."
EMPTY_LIFT = "Назовите документ, чей запрет снять."


def ensure_table() -> None:
    """Таблица запретов лежит в базе: у каждого чата свой список."""
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "chat_id INTEGER NOT NULL, "
        "name TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )


def _chat(value: Any) -> int:
    """Номер чата: его добавляет агент перед вызовом инструмента."""
    if value is None or not str(value).strip():
        raise errors.TarsError(NO_CHAT, step="запрет упоминания")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise errors.TarsError(NO_CHAT, step="запрет упоминания") from exc


def _clean(value: Any) -> str:
    return str(value or "").strip()


def short(name: str) -> str:
    """Имя без расширения: «КП.docx» -> «КП», его и называет пользователь."""
    value = _clean(name)
    return value.rsplit(".", 1)[0] if "." in value else value


def names(chat_id: Any) -> list[str]:
    """Запреты чата по порядку: что нельзя упоминать."""
    chat = _chat(chat_id)
    ensure_table()
    rows = db.fetch_all(
        f"SELECT name FROM {TABLE} WHERE chat_id = ? ORDER BY id", (chat,)
    )
    return [str(row.get("name") or "") for row in rows if _clean(row.get("name"))]


def current() -> list[str]:
    """Все запреты всех чатов: шлюз сверяет с ними переданный список."""
    ensure_table()
    rows = db.fetch_all(f"SELECT name FROM {TABLE} ORDER BY id")
    return [str(row.get("name") or "") for row in rows if _clean(row.get("name"))]


def has(chat_id: Any, name: Any) -> bool:
    """Документ уже под запретом в этом чате (без учёта регистра)."""
    chat = _chat(chat_id)
    wanted = _clean(name).lower()
    if not wanted:
        return False
    return any(item.lower() == wanted for item in names(chat))


def add(chat_id: Any, name: Any) -> str:
    """Ставит запрет упоминания и возвращает русский текст ответа."""
    chat = _chat(chat_id)
    value = _clean(name)
    if not value:
        raise errors.TarsError(EMPTY_NAME, step="запрет упоминания")
    if len(value) < MIN_NAME:
        raise errors.TarsError(SHORT_NAME, step="запрет упоминания")
    ensure_table()
    if not has(chat, value):
        db.execute(
            f"INSERT INTO {TABLE} (chat_id, name) VALUES (?, ?)", (chat, value)
        )
    return _banned_text(value)


def remove(chat_id: Any, name: Any) -> str:
    """Снимает запрет: повторный вызов ошибкой не считается."""
    chat = _chat(chat_id)
    value = _clean(name)
    if not value:
        raise errors.TarsError(EMPTY_LIFT, step="запрет упоминания")
    if len(value) < MIN_LIFT:
        raise errors.TarsError(SHORT_LIFT, step="запрет упоминания")
    ensure_table()
    rows = db.fetch_all(
        f"SELECT id, name FROM {TABLE} WHERE chat_id = ?", (chat,)
    )
    lifted = False
    for row in rows:
        banned = str(row.get("name") or "")
        if banned.lower() == value.lower() or mentions(banned, value):
            db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (row["id"],))
            lifted = True
    if lifted:
        return f"Запрет с «{value}» снят."
    return f"Документа «{value}» в запретах не было: снимать нечего."


def list_text(chat_id: Any) -> str:
    """Текущие запреты чата одной строкой."""
    items = names(chat_id)
    if not items:
        return "Под запретом упоминания: ничего. Все документы можно называть."
    shown = "; ".join(f"«{item}»" for item in items)
    return f"Под запретом: {shown}. Скажите «покажи {short(items[0])}» — сниму запрет."


def mentions(banned: Any, text: Any) -> bool:
    """Ответ или вопрос называет документ под запретом.

    Совпадение без учёта регистра и в обе стороны: полное имя из ответа
    («КП.docx»), имя без расширения («кп») и короткая форма ответа,
    которая сидит внутри имени («поставки» для «Проект договора
    поставки.pdf»).
    """
    name_low = _clean(banned).lower()
    value = _clean(text).lower()
    if not name_low or not value:
        return False
    if name_low in value:
        return True
    stem = name_low.rsplit(".", 1)[0] if "." in name_low else ""
    if len(stem) >= MIN_LIFT and re.search(
        rf"(?<!\w){re.escape(stem)}(?!\w)", value
    ):
        return True
    for token in re.findall(r"[\w\-]+", value):
        if len(token) >= MIN_NAME and token in name_low:
            return True
    return False


def _banned_text(name: str) -> str:
    return (
        f"Документ «{name}» под запретом упоминания в этом чате. "
        f"Скажите «покажи {short(name)}» — сниму запрет."
    )