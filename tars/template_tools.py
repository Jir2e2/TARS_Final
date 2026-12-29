"""Инструмент агента: документ по загруженному шаблону клиента."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import errors, templates


def tool_template_add(args: dict[str, Any]) -> str:
    """Сохраняет присланный бланк как шаблон и возвращает его название."""
    raw_path = str(args.get("path") or "").strip().strip('"')
    if not raw_path:
        raise errors.TarsError(
            "Укажите путь к файлу бланка из пометки о вложении.",
            step="шаблон",
        )
    path = Path(raw_path)
    if not path.exists():
        raise errors.TarsError(
            f"Файл бланка «{path.name}» не найден на диске.", step="шаблон"
        )
    name = str(args.get("name") or "").strip() or path.stem
    item = templates.save_template(name, path)
    fields = item.get("placeholders") or []
    return (
        f"Бланк сохранён как шаблон «{item['name']}». "
        + (
            f"Полей для заполнения: {len(fields)}. "
            "Теперь заполни его инструментом doc_from_template "
            f"с названием «{item['name']}»."
            if fields
            else "Полей-меток в бланке нет: программа допишет разделы "
            "под заголовками бланка. Заполни его инструментом "
            f"doc_from_template с названием «{item['name']}»."
        )
    )


def tool_from_template(args: dict[str, Any]) -> str:
    """Собирает документ по названию шаблона и возвращает ссылку на файл."""
    name = str(args.get("name") or args.get("template") or "").strip()
    if not name:
        raise errors.TarsError(
            "Назовите шаблон, по которому нужен документ.", step="шаблон"
        )
    task = str(
        args.get("task") or args.get("query") or args.get("text") or ""
    ).strip()
    if not task:
        raise errors.TarsError(
            "Напишите, какой документ нужен по шаблону, например «договор "
            "на кабель 100 м по 250 рублей».",
            step="шаблон",
        )
    chat_id = args.get("chat_id")
    if not isinstance(chat_id, int):
        chat_id = None
    template = templates.find_by_name(name)
    item = templates.fill(template["id"], task, chat_id=chat_id)
    return item["message"] + f" Ссылка: {item['download']}"


TOOLS = (
    {
        "name": "template_add",
        "description": (
            "Сохраняет прикреплённый ПУСТОЙ бланк как шаблон, чтобы потом "
            "заполнять его документом. Отвечай этим инструментом только "
            "когда пользователь присылает пустую форму или бланк и просит "
            "заполнить его: «вот бланк, заполни», «заполни эту форму». "
            "Путь возьми из пометки о вложении (строка «файл на диске: ...»)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Путь к файлу бланка DOCX"},
                "name": {"type": "string",
                         "description": "Название шаблона, например «Аттестационный лист»"},
                "chat_id": {"type": "integer", "description": "Номер чата"},
            },
            "required": ["path"],
        },
        "handler": tool_template_add,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_from_template",
        "description": (
            "Собирает документ по ПУСТОМУ бланку клиента: бланк, шапка и "
            "неизменяемые поля остаются на месте, модель заполняет только "
            "переменные части. Этот инструмент ДОПИСЫВАЕТ разделы, поэтому "
            "для просьбы «сделай точную копию этого документа, но с другими "
            "данными» он НЕ подходит: там отвечай doc_copy_edit (DOCX) или "
            "xls_copy_edit (XLS, XLSX). Отвечай этим инструментом на "
            "человеческие просьбы: «по шаблону «Мой договор»», «как в "
            "бланке», «оформи по образцу из шаблонов». Пример: «сделай "
            "договор по шаблону «Мой договор» для кабеля 100 м по 250 "
            "рублей»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Название шаблона из Настройки «Шаблоны документов»",
                },
                "task": {
                    "type": "string",
                    "description": "Какой документ нужен и по каким данным",
                },
                "chat_id": {
                    "type": "integer",
                    "description": "Номер чата для списка файлов",
                },
            },
            "required": ["name", "task"],
        },
        "handler": tool_from_template,
        "dangerous": False,
        "read_only": False,
    },
)