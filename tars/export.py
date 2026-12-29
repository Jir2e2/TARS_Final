"""Экспорт переписки в Markdown: один чат или все чаты одним файлом."""

from __future__ import annotations

import re
from typing import Any

from . import db

# Результат инструмента обрезаем: полный вывод раздувает файл экспорта.
TOOL_RESULT_LIMIT = 500
# Эти символы Windows не принимает в имени файла.
UNSAFE_NAME = re.compile(r'[:*?"<>|]')
ALL_CHATS_TITLE = "Все чаты"
MODE_TITLES = {"do": "Сделай", "advise": "Советуй"}
DEPTH_TITLES = {"fast": "Быстрый", "deep": "Глубокий", "auto": "Авто"}


def file_name(title: str, prefix: str = "ТАРС") -> str:
    """Имя файла для Windows: кириллица остаётся, опасные символы убираются."""
    clean = UNSAFE_NAME.sub(" ", str(title or "")).strip().strip(".")
    clean = re.sub(r"\s+", " ", clean) or "переписка"
    return f"{prefix} — {clean}.md"


def _time(value: Any) -> str:
    """Дата из базы «2026-12-10 09:15:22» показываем как «10.12.2026 09:15»."""
    raw = str(value or "")
    if len(raw) < 16:
        return ""
    return f"{raw[8:10]}.{raw[5:7]}.{raw[0:4]} {raw[11:16]}"


def _short(text: Any, limit: int = TOOL_RESULT_LIMIT) -> str:
    """Короткая выдержка: длина ограничена, конец помечен обрезкой."""
    raw = str(text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[:limit].rstrip() + f" […обрезка, ещё {len(raw) - limit} символов]"


def _attachments(raw: Any) -> list[str]:
    """Вложения сообщения: в базе список имён файлов в JSON."""
    items = db.loads(raw, [])
    if isinstance(items, list):
        return [str(item) for item in items if str(item or "").strip()]
    if isinstance(items, str) and items.strip():
        return [items]
    return []


def _meta(chat: dict[str, Any]) -> str:
    """Строка меты чата: дата создания, модель, режим, глубина анализа."""
    parts = [f"Создан: {_time(chat.get('created_at'))}"]
    model = str(chat.get("model_id") or "").strip()
    parts.append(f"Модель: {model}" if model else "Модель: не выбрана")
    mode = str(chat.get("mode") or "")
    parts.append(f"Режим: {MODE_TITLES.get(mode, mode or 'не указан')}")
    depth = str(chat.get("depth") or "")
    parts.append(f"Анализ: {DEPTH_TITLES.get(depth, depth or 'не указан')}")
    return " · ".join(parts)


def _tool_block(row: dict[str, Any]) -> list[str]:
    """Компактный блок вызова инструмента: имя, статус, короткий результат."""
    name = str(row.get("tool_name") or "инструмент")
    result = _short(row.get("tool_result") or row.get("content"))
    if str(row.get("tool_result") or "").strip():
        status = "готово"
    elif "отмен" in result.lower():
        status = "отменён"
    else:
        status = "нет результата"
    lines = [f"**Инструмент** `{name}` — {status}"]
    if result:
        lines.append(f"- Результат: {result}")
    return lines


def chat_markdown(chat_row: dict[str, Any]) -> str:
    """Переписка одного чата Markdown-текстом. Тексты берём как есть."""
    title = str(chat_row.get("title") or "Новый чат")
    lines = [f"# {title}", "", _meta(chat_row), ""]
    rows = db.fetch_all(
        "SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_row.get("id"),)
    )
    for row in rows:
        role = str(row.get("role") or "")
        stamp = _time(row.get("created_at"))
        if role == "user":
            content = str(row.get("content") or "").strip()
            lines.append(f"**Вы** ({stamp}): {content}")
            names = _attachments(row.get("attachments"))
            if names:
                lines.append(f"- Вложения: {', '.join(names)}")
            lines.append("")
        elif role == "assistant":
            content = str(row.get("content") or "").strip()
            if content:
                lines.append(f"**ТАРС**: {content}")
                lines.append("")
        elif role == "tool":
            lines.extend(_tool_block(row))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def all_chats_markdown() -> str:
    """Все чаты одним файлом: заголовки чатов разделены линией."""
    rows = db.fetch_all("SELECT * FROM chats ORDER BY id")
    parts = [chat_markdown(row) for row in rows]
    if not parts:
        return f"# {ALL_CHATS_TITLE}\n\nЧатов пока нет.\n"
    return "\n---\n\n".join(parts)