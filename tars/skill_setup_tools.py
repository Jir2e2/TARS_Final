"""Инструмент чата: сохранить навык (SKILL.md) по ссылке."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from . import errors, memory, web_fetch

FETCH_TIMEOUT = 60.0
BLOB_MARK = "/blob/"
NAME_LIMIT = 120


def _raw_url(url: str) -> str:
    """Ссылку на страницу файла GitHub превращает в ссылку на текст файла."""
    text = url.strip()
    if "github.com" not in text or BLOB_MARK not in text:
        return text
    head, _, tail = text.partition("github.com/")
    return f"{head}raw.githubusercontent.com/{tail.replace(BLOB_MARK, '/', 1)}"


def _fetch(url: str) -> str:
    """Читает текст по ссылке, но не дольше 60 секунд."""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future: Future = pool.submit(web_fetch.fetch_text, url)
        try:
            return str(future.result(timeout=FETCH_TIMEOUT))
        except FutureTimeout as exc:
            future.cancel()
            raise errors.TarsError(
                "Не удалось загрузить SKILL.md: сервер не ответил за 60 секунд. "
                "Проверьте ссылку и повторите.",
                step="навык",
            ) from exc
    finally:
        # fetch_text повторяет попытки сама, поэтому общий срок держим потоком.
        pool.shutdown(wait=False)


def _skill_body(text: str) -> str:
    """Возвращает текст навыка с первого заголовка Markdown."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") and stripped.lstrip("#").strip():
            return "\n".join(lines[index:]).strip()
    return ""


def _heading_name(text: str) -> str:
    """Название навыка из первого заголовка."""
    first = text.splitlines()[0].strip() if text else ""
    return first.lstrip("#").strip()[:NAME_LIMIT]


def tool_add_skill(args: dict[str, Any]) -> str:
    """Сохраняет навык из SKILL.md по ссылке и говорит, где его найти."""
    args = args or {}
    url = str(args.get("url") or "").strip()
    if not url:
        raise errors.TarsError("Укажите ссылку на файл SKILL.md.", step="навык")
    if not url.startswith(("http://", "https://")):
        raise errors.TarsError(
            "Ссылка должна начинаться с http:// или https://.", step="навык"
        )
    body = _skill_body(_fetch(_raw_url(url)))
    if not body:
        raise errors.TarsError(
            "По ссылке не нашёлся навык: в тексте нет заголовка Markdown, "
            "строки, которая начинается с #. Это не файл SKILL.md.",
            step="навык",
        )
    name = str(args.get("name") or "").strip() or _heading_name(body)
    existing = memory.list_skills(enabled_only=False)
    row = next((item for item in existing if item["name"] == name), None)
    memory.save_skill(name, body, row["id"] if row else None)
    action = "обновлён" if row is not None else "сохранён"
    return (
        f"Навык «{name}» {action}. Он появился в Настройках, раздел "
        f"«Память и навыки», и в списке команды /skills."
    )


TOOLS = (
    {
        "name": "skill_add",
        "description": (
            "Сохраняет навык (SKILL.md) по ссылке с GitHub. "
            "Пример: «добавь навык по ссылке <url> и проверь, что работает». "
            "Ссылку возьмите со страницы файла на GitHub, программа сама "
            "возьмёт текст файла."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Ссылка на файл SKILL.md на GitHub "
                                   "или raw-ссылка",
                },
                "name": {"type": "string", "description": "Название навыка"},
            },
            "required": ["url"],
        },
        "handler": tool_add_skill,
        "dangerous": False,
        "read_only": False,
    },
)