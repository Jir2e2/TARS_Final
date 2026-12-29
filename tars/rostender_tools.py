"""Инструменты агента по площадке РосТендер: лимиты, поиск, карточка, документы."""

from __future__ import annotations

from typing import Any

from . import errors, rostender
from .tendercard import card_text, download_text, search_text


def tool_info(args: dict[str, Any]) -> str:
    del args
    limits = rostender.CLIENT.info()
    return "\n".join([
        "Сведения о лимитах РосТендера:",
        f"допустимо запросов в сутки: {limits['limit']}",
        "использовано сегодня: "
        f"{limits['used_today'] if limits['used_today'] is not None else 'неизвестно'}",
        "осталось запросов на сегодня: "
        f"{limits['remaining'] if limits['remaining'] is not None else 'неизвестно'}",
        f"лимит обновится: {limits['resets_at'] or 'в 00:00 по московскому времени'}",
    ])


def tool_templates(args: dict[str, Any]) -> str:
    del args
    templates = rostender.CLIENT.templates()
    if not templates:
        return "Шаблонов поиска в личном кабинете нет. Создайте шаблон на площадке."
    lines = [f"Шаблонов поиска: {len(templates)}"]
    lines += [f"• №{item['id']} {item['name']}" for item in templates]
    return "\n".join(lines)


def search_note() -> str:
    """Примечание к последнему поиску: почему результаты пришли по шаблону.
    RostenderClient.search заполняет last_search_note, когда площадка не
    ответила на поиск по словам. Пустая строка значит, что объяснение не нужно."""
    note = getattr(rostender.CLIENT, "last_search_note", "")
    return f"{note}\n" if note else ""


def tool_search(args: dict[str, Any]) -> str:
    args = args or {}
    page = int(args.get("page") or 1)
    cards = rostender.CLIENT.search(
        template_id=str(args.get("template_id") or ""),
        query=str(args.get("query") or ""),
        region=str(args.get("region") or ""),
        okpd2=str(args.get("okpd2") or ""),
        page=page, sort=str(args.get("sort") or ""),
    )
    return search_note() + search_text(cards, page,
                                       rostender.CLIENT.daily_text())


def tool_tender_card(args: dict[str, Any]) -> str:
    number = str((args or {}).get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="РосТендер")
    card = rostender.CLIENT.tender(number)
    if not card.get("number") and not card.get("title"):
        raise errors.TarsError(f"Закупка №{number} не найдена.", step="РосТендер")
    return card_text(card, rostender.CLIENT.daily_text())


def tool_download_docs(args: dict[str, Any]) -> str:
    args = args or {}
    number = str(args.get("number") or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="РосТендер")
    result = rostender.CLIENT.download_docs(number)
    _ingest_report(args.get("chat_id"), number, result)
    return download_text(result)


def _ingest_report(chat_id: Any, number: str, result: dict[str, Any]) -> None:
    """Блоки отчёта по скачанным документам закупки: без них агент не
    знает, какие файлы программа прочла, а какие пропустила.

    Имена несут номер закупки: «ТЗ.docx» из двух закупок в одном отчёте
    перестали бы отличаться друг от друга."""
    from . import ingest_report, knowledge

    entries: list[dict[str, Any]] = []
    for name in result.get("added") or []:
        entries.append(ingest_report.entry(
            knowledge.tender_name(number, name), ingest_report.STATUS_READ,
            "документ закупки"))
    reasons = result.get("reasons") or {}
    for name in result.get("failed") or []:
        reason = str(reasons.get(name) or "документ закупки не распознан")
        entries.append(ingest_report.entry(
            knowledge.tender_name(number, name), ingest_report.STATUS_FAILED,
            "документ закупки", reason=reason))
    for name in result.get("blocked") or []:
        entries.append(ingest_report.entry(
            knowledge.tender_name(number, name), ingest_report.STATUS_FAILED,
            "архив", reason="вложенный архив не распакован"))
    if entries:
        ingest_report.save(_chat_number(chat_id), entries)


def _chat_number(chat_id: Any) -> int | None:
    try:
        return int(chat_id)
    except (TypeError, ValueError):
        return None


TOOLS = (
    {
        "name": "rostender_info",
        "description": ("Сведения о лимитах РосТендера: остаток запросов "
                        "на сегодня и дата сброса."),
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_info,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "rostender_templates",
        "description": "Список шаблонов поиска РосТендера из личного кабинета.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_templates,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "rostender_search",
        "description": ("Ищет закупки РосТендера по шаблону, словам, региону или "
                        "коду ОКПД2. Поиск по шаблону — надёжный путь, слова "
                        "дополнительная возможность: она работает, если площадка "
                        "отвечает на словесный поиск. Пример: «найди закупки по "
                        "шаблону 101» или «найди по слову кабель — если не выйдет, "
                        "подбери шаблон». Сортировки: new-first, old-first, "
                        "first-changed, most-relevant, cheap-top, expensive-top."),
        "parameters": {
            "type": "object",
            "properties": {
                "template_id": {"type": "integer",
                                "description": "Номер шаблона поиска: надёжный путь"},
                "query": {"type": "string",
                          "description": "Слова для поиска: работают, если площадка отвечает"},
                "region": {"type": "string", "description": "Регион закупки"},
                "okpd2": {"type": "string", "description": "Код ОКПД2"},
                "page": {"type": "integer", "description": "Страница результатов"},
                "sort": {"type": "string", "description": "Порядок сортировки"},
            },
        },
        "handler": tool_search,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "rostender_tender_card",
        "description": ("Карточка закупки РосТендера по номеру: цена, этап, "
                        "заказчик, сроки, вложения."),
        "parameters": {
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "Номер закупки"},
            },
            "required": ["number"],
        },
        "handler": tool_tender_card,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "rostender_download_docs",
        "description": ("Скачивает архив документов закупки и раскладывает файлы "
                        "в базу знаний для разбора."),
        "parameters": {
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "Номер закупки"},
            },
            "required": ["number"],
        },
        "handler": tool_download_docs,
        "dangerous": False,
        "read_only": False,
    },
)