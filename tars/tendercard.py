"""Карточка закупки: терпимый разбор цены, этапов и списков РосТендера."""

from __future__ import annotations

import re
from typing import Any

STAGE_LABELS = {
    "planned": "Планируемая закупка",
    "plan": "Планируемая закупка",
    "planning": "Планируемая закупка",
    "application": "Приём заявок",
    "applications": "Приём заявок",
    "acceptance": "Приём заявок",
    "receiving": "Приём заявок",
    "open": "Приём заявок",
    "commission": "Работа комиссии",
    "work": "Работа комиссии",
    "evaluation": "Работа комиссии",
    "completed": "Завершён",
    "complete": "Завершён",
    "finished": "Завершён",
    "done": "Завершён",
    "canceled": "Отменён",
    "cancelled": "Отменён",
    "cancel": "Отменён",
}
TYPE_LABELS = {
    "commerce": "Коммерческая закупка",
    "commercial": "Коммерческая закупка",
    "44": "44-ФЗ",
    "223": "223-ФЗ",
    "615": "615-ПП",
}
SORTS = {
    "new-first": "new-first",
    "сначала новые": "new-first",
    "old-first": "old-first",
    "сначала старые": "old-first",
    "first-changed": "first-changed",
    "ранее изменённые": "first-changed",
    "most-relevant": "most-relevant",
    "по релевантности": "most-relevant",
    "cheap-top": "cheap-top",
    "сначала дешёвые": "cheap-top",
    "expensive-top": "expensive-top",
    "сначала дорогие": "expensive-top",
}
_MONEY = re.compile(r"\d+(?:\.\d+)?")
_SPACES = {" ", "\u00a0", "\u202f", "\u2009", "\ufeff"}


def parse_money(value: Any) -> float | None:
    """Достаёт число из цены любого вида: число, строка или объект."""
    if value is None or value is False or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = "".join(ch for ch in value if ch not in _SPACES)
        cleaned = cleaned.replace(",", ".")
        found = _MONEY.search(cleaned)
        if not found:
            return None
        try:
            return float(found.group(0))
        except ValueError:
            return None
    if isinstance(value, dict):
        for key in ("value", "amount", "price", "sum", "total"):
            if key in value:
                return parse_money(value.get(key))
    return None


def parse_money_or_false(value: Any) -> float | None:
    """Суммы взносов бывают false: это «не требуется»."""
    return parse_money(value)


def format_money(value: float | None, currency: str = "₽") -> str:
    if value is None:
        return "не указана"
    text = f"{value:,.0f}".replace(",", " ")
    return f"{text} {currency}"


def parse_price(value: Any) -> dict[str, Any]:
    """Разбирает поле price: число, строка или объект с amounts."""
    result = {"value": None, "currency": "₽", "text": "",
              "amounts": {"application": None, "collateral": None, "advance": None}}
    if value is None or value is False:
        return result
    currency = "₽"
    if isinstance(value, dict):
        result["value"] = parse_money(value)
        raw_currency = value.get("currency") or value.get("cur")
        if isinstance(raw_currency, str) and raw_currency.strip():
            currency = raw_currency.strip()
        amounts = value.get("amounts")
        if isinstance(amounts, dict):
            for name in result["amounts"]:
                result["amounts"][name] = parse_money_or_false(amounts.get(name))
    else:
        result["value"] = parse_money(value)
        if isinstance(value, str):
            lower = value.lower()
            if "$" in value or "usd" in lower:
                currency = "USD"
            elif "€" in value or "eur" in lower:
                currency = "EUR"
    result["currency"] = currency
    if result["value"] == 0:
        # Ноль на площадке значит «начальную цену не указали».
        result["value"] = None
    result["text"] = format_money(result["value"], currency)
    return result


def stage_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "не указан"
    return STAGE_LABELS.get(raw.lower(), raw)


def type_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "не указан"
    return TYPE_LABELS.get(raw.lower(), raw)


def _pick(data: dict[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return None


def _text(value: Any) -> str:
    """Поле бывает словарём (заказчик) или строкой: достаём текст."""
    if isinstance(value, dict):
        for key in ("name", "title", "label", "full_name"):
            inner = value.get(key)
            if isinstance(inner, str) and inner.strip():
                return inner.strip()
        return ""
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return ", ".join(parts[:2])
    return str(value or "").strip()


def _link(value: Any) -> str:
    """Ссылка на закупку: в ответах площадки бывает относительной."""
    text = _text(value)
    if text.startswith("/"):
        return "https://rostender.info" + text
    return text


def _title_from_url(url: Any) -> str:
    """Название из адреса закупки: .../97172236-tender-okazanie-uslug."""
    segment = _text(url).split("?")[0].rstrip("/").split("/")[-1]
    slug = re.sub(r"^\d+-", "", segment)
    for prefix in ("tender-", "izveshchenie-", "purchase-"):
        if slug.startswith(prefix):
            slug = slug[len(prefix):]
            break
    words = [part for part in slug.split("-") if part]
    if not words:
        return ""
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _title(card: dict[str, Any]) -> str:
    """Название закупки: title, потом описание, потом адрес страницы.
    В списке по шаблону площадка названий не отдаёт, только адрес."""
    for key in ("title", "name", "short_name", "descr", "description"):
        text = _text(card.get(key))
        if text:
            return text[:200]
    return _title_from_url(card.get("url") or card.get("link"))


def _deadline(card: dict[str, Any]) -> str:
    """Срок приёма заявок: у карточки это dte, у списка шаблона тоже dte."""
    return _text(_pick(card, ("dte-formatted", "dte", "application_deadline",
                              "deadline", "end_date", "acceptance_end")))


def _emails(card: dict[str, Any]) -> list[str]:
    """Адреса заказчика: список emails или контакт карточки."""
    raw = card.get("emails") if isinstance(card.get("emails"), list) else []
    emails = [str(item).strip() for item in raw if str(item).strip()]
    if emails:
        return emails
    contacts = card.get("customer")
    if isinstance(contacts, dict):
        inner = contacts.get("contacts")
        if isinstance(inner, dict):
            email = _text(inner.get("email"))
            if email:
                return [email]
    return []


def parse_tender(data: Any) -> dict[str, Any]:
    """Превращает ответ карточки в понятную структуру. Неизвестные поля игнорируются."""
    if not isinstance(data, dict):
        return {"number": "", "title": "", "stage": "не указан"}
    card = dict(data)
    nested = card.get("data")
    if isinstance(nested, dict) and not _pick(card, ("number", "id")):
        card = nested
    number = _pick(card, ("number", "tender_id", "purchase_number", "id"))
    files_raw = card.get("files") if isinstance(card.get("files"), dict) else {}
    archive = ""
    items = []
    if isinstance(files_raw.get("archive"), str):
        archive = files_raw["archive"]
    elif isinstance(files_raw.get("archive"), dict):
        archive = str(files_raw["archive"].get("url") or "")
    if isinstance(files_raw.get("items"), list):
        items = [item for item in files_raw["items"] if isinstance(item, dict)]
    positions_raw = _pick(card, ("positions", "lots", "items", "supplies")) or []
    positions = position_list(positions_raw)
    emails = _emails(card)
    customer_raw = _pick(card, ("customer", "organizer", "org_name"))
    customer_inn = _text(_pick(card, ("customer_inn", "inn")))
    if not customer_inn and isinstance(customer_raw, dict):
        customer_inn = _text(customer_raw.get("inn"))
    return {
        "number": str(number or ""),
        "title": _title(card),
        "customer": _text(customer_raw),
        "customer_inn": customer_inn,
        "region": _text(_pick(card, ("region", "customer_region"))),
        "type": type_label(_pick(card, ("type", "law", "fz"))),
        "stage": stage_label(_pick(card, ("stage", "status", "state"))),
        "price": parse_price(card.get("price")),
        "deadline": _deadline(card),
        "published": _text(_pick(card, ("dts", "published", "created_at",
                                        "start_date"))),
        "link": _link(_pick(card, ("url", "link", "tender_url"))),
        "archive": archive,
        "documents": items,
        "positions": positions,
        "emails": [str(item) for item in emails if item],
        "raw": card,
    }


def position_list(raw: Any) -> list[dict[str, Any]]:
    """Позиции сметы из карточки: названия и количества разного вида."""
    result = []
    if not isinstance(raw, list):
        return result
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = _pick(item, ("name", "title", "position", "product"))
        quantity_raw = _pick(item, ("quantity", "count", "qty", "amount"))
        if quantity_raw is None and isinstance(item.get("price"), dict):
            quantity_raw = item["price"].get("quantity")
        quantity = parse_money(quantity_raw)
        if not name or not quantity:
            continue
        result.append({"name": str(name), "quantity": quantity,
                       "unit": str(_pick(item, ("unit", "measure", "uom")) or "шт")})
    return result


def parse_tenders(payload: Any) -> list[dict[str, Any]]:
    """Разбирает список закупок: ответ бывает списком или объектом со списком."""
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        nested = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        items = []
        for key in ("tenders", "items", "results", "list", "data"):
            value = nested.get(key)
            if isinstance(value, list):
                items = value
                break
        else:
            items = []
    else:
        items = []
    return [parse_tender(item) for item in items if isinstance(item, dict)]


def parse_templates(payload: Any) -> list[dict[str, Any]]:
    """Шаблоны поиска из личного кабинета."""
    nested = payload
    if isinstance(payload, dict):
        for key in ("templates", "items", "results", "data", "list"):
            value = payload.get(key)
            if isinstance(value, list):
                nested = value
                break
        else:
            nested = []
    if not isinstance(nested, list):
        return []
    result = []
    for item in nested:
        if not isinstance(item, dict):
            continue
        result.append({
            "id": str(_pick(item, ("id", "template_id")) or ""),
            "name": str(_pick(item, ("name", "title")) or "без названия"),
        })
    return result


def parse_limits(payload: Any) -> dict[str, Any]:
    """Лимиты и остаток дня из ответа info."""
    data = payload
    if isinstance(payload, dict):
        nested = payload.get("data")
        if isinstance(nested, dict):
            merged = dict(nested)
            merged.update({key: value for key, value in payload.items() if key != "data"})
            data = merged
        nested_limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
        merged = dict(nested_limits)
        merged.update(data)
        data = merged
    if not isinstance(data, dict):
        return {"limit": None, "used_today": None, "remaining": None, "resets_at": ""}

    def pick(names: tuple[str, ...]) -> Any:
        for name in names:
            value = data.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return int(value)
        return None

    return {
        "limit": pick(("limit", "daily_limit", "total", "max", "per_day")),
        "used_today": pick(("used_today", "used", "today", "spent", "requests")),
        "remaining": pick(("remaining", "left", "available", "requests_left",
                           "remaining_today")),
        "resets_at": str(data.get("resets_at") or data.get("reset_at") or ""),
    }


def _line(title: str, cards: list[dict[str, Any]], daily: str) -> str:
    parts = [title]
    for card in cards:
        parts.append(f"• №{card['number'] or '—'} {card['title'] or 'без названия'} "
                     f"({card['stage']}, {card['price']['text']})")
    if cards:
        parts.append("")
    parts.append(daily)
    return "\n".join(parts)


def search_text(cards: list[dict[str, Any]], page: int = 1, daily: str = "") -> str:
    """Текст результата поиска для чата и ответа маршрута."""
    if not cards:
        return "По этим условиям закупок не нашлось. Измените условия и повторите."
    return _line(f"Нашлось закупок на странице {page}: {len(cards)}",
                 cards[:20], daily)


def card_text(card: dict[str, Any], daily: str = "") -> str:
    """Текст карточки закупки для чата и ответа маршрута."""
    number = card.get("number") or ""
    lines = [
        f"Закупка №{number or '—'}",
        f"название: {card.get('title') or 'без названия'}",
        f"заказчик: {card.get('customer') or 'не указан'}",
        f"регион: {card.get('region') or 'не указан'}",
        f"этап: {card.get('stage')}",
        f"тип: {card.get('type')}",
        f"начальная цена: {card['price']['text']}",
        f"приём заявок до: {card.get('deadline') or 'не указан'}",
        f"ссылка: {card.get('link') or 'нет'}",
    ]
    if card.get("positions"):
        lines.append("позиции: " + ", ".join(
            f"{item['name']} — {format_money(item['quantity'])} {item['unit']}"
            for item in card["positions"][:10]
        ))
    if card.get("archive"):
        lines.append("архив документов: есть")
    if daily:
        lines.append(daily)
    return "\n".join(lines)


def download_text(result: dict[str, Any]) -> str:
    """Текст результата скачивания документов закупки."""
    text = (f"Документы закупки №{result['number']} добавлены в базу знаний: "
            f"файлов {result['count']}, прочитано {len(result['added'])}.")
    if result.get("archives"):
        text += f" Вложенных архивов: {result['archives']}."
    if result.get("ignored"):
        text += f" Подписей и архивов пропущено: {result['ignored']}."
    if result.get("blocked"):
        names = ", ".join(str(item) for item in result["blocked"][:5])
        text += (f" Не удалось распаковать архивов: {len(result['blocked'])} "
                 f"({names}). Распакуйте их вручную и пришлите файлы по одному.")
    if result["skipped"]:
        text += f" Повреждённые файлы пропущены: {len(result['skipped'])}."
    if result["failed"]:
        names = ", ".join(str(item) for item in result["failed"][:5])
        text += (f" Не удалось прочитать: {len(result['failed'])} "
                 f"({names}).")
    folder = str(result.get("folder") or "").strip()
    if folder:
        # Путь нужен человеку: без него модель отвечает только «добавлены
        # в базу знаний», а где лежат файлы на диске, не знает никто.
        text += f" Папка на диске: {folder}."
    return text + " Искать их можно через базу знаний."