"""Инструменты чата: создать свой инструмент и удалить его."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from . import custom_tools, errors, web_fetch

FETCH_TIMEOUT = 60.0
BLOB_MARK = "/blob/"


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
                "Не удалось загрузить описание инструмента: сервер не ответил "
                "за 60 секунд. Проверьте ссылку и повторите.",
                step="инструменты",
            ) from exc
    finally:
        # fetch_text повторяет попытки сама, поэтому общий срок держим потоком.
        pool.shutdown(wait=False)


def _register_new_tools() -> None:
    """Добавляет только что сохранённые инструменты в текущий реестр."""
    from . import tools

    custom_tools.load_into(tools.REGISTRY)


def tool_add(args: dict[str, Any]) -> str:
    """Сохраняет свой инструмент и подключает его к чату и субагентам."""
    args = args or {}
    name = str(args.get("name") or "").strip()
    description = str(args.get("description") or "").strip()
    prompt = str(args.get("prompt") or "").strip()
    url = str(args.get("url") or "").strip()
    if url:
        if not url.startswith(("http://", "https://")):
            raise errors.TarsError(
                "Ссылка должна начинаться с http:// или https://.", step="инструменты"
            )
        fetched = _fetch(_raw_url(url))
        if not fetched.strip():
            raise errors.TarsError(
                "По ссылке не нашёлся текст описания. Проверьте ссылку.",
                step="инструменты",
            )
        description = (
            f"{description}\n\n{fetched}" if description else fetched
        )
    row_id = custom_tools.save_tool(name, description, prompt, read_only=False)
    row = custom_tools.get_tool_by_id(row_id)
    saved_name = row["name"] if row else name
    _register_new_tools()
    source = " Описание взято со страницы по ссылке." if url else ""
    return (
        f"Инструмент «{saved_name}» сохранён.{source} Теперь его можно вызвать "
        "в чате по имени, и он появился в списке инструментов субагентов "
        "(Настройки, раздел субагентов)."
    )


def tool_remove(args: dict[str, Any]) -> str:
    """Удаляет свой инструмент из базы и из реестра."""
    args = args or {}
    name = str(args.get("name") or "").strip()
    row = custom_tools.get_tool(name)
    if row is None:
        raise errors.TarsError(
            f"Инструмент «{name}» не найден среди своих инструментов.",
            step="инструменты",
        )
    custom_tools.delete_tool(row["id"])
    from . import tools

    tools.REGISTRY.unregister(row["name"])
    return f"Инструмент «{row['name']}» удалён. Его больше нет в чате и в списке субагентов."


TOOLS = (
    {
        "name": "tool_add",
        "description": (
            "Создаёт свой инструмент: имя, что он делает и что выполнять при "
            "вызове. Вызывай, когда пользователь просит сделать инструмент, "
            "например «сделай инструмент проверка сметы: он проверяет суммы» "
            "или «создай инструмент по ссылке <url>». Если пользователь дал "
            "ссылку на GitHub или README, передай её в url — программа сама "
            "возьмёт текст оттуда как описание."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Имя инструмента: буквы, цифры, «_» или «-»",
                },
                "description": {
                    "type": "string",
                    "description": "Что делает инструмент",
                },
                "prompt": {
                    "type": "string",
                    "description": "Что выполнять при вызове инструмента "
                                   "(шаги для модели)",
                },
                "url": {
                    "type": "string",
                    "description": "Ссылка на README или SKILL.md на GitHub "
                                   "или raw-ссылка",
                },
            },
            "required": ["name", "description", "prompt"],
        },
        "handler": tool_add,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "tool_remove",
        "description": (
            "Удаляет свой инструмент по имени. Вызывай, когда пользователь "
            "просит убрать инструмент."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Имя инструмента"},
            },
            "required": ["name"],
        },
        "handler": tool_remove,
        "dangerous": False,
        "read_only": False,
    },
)