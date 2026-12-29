"""Закупки из писем РосТендера: разбор, хранение списка и разбор по стоп-правилам."""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, mail, secrets

# Ссылка на карточку закупки в письме и номер закупки текстом.
LINK_PATTERN = re.compile(r"https?://rostender\.info/tender/(\d{7,9})", re.I)
NUMBER_PATTERN = re.compile(r"(?:№\s*|N\s*|номер\s+)(\d{7,9})", re.I)
PRICE_PATTERN = re.compile(
    r"(\d[\d\s\u00a0\u202f]{2,}(?:[.,]\d{1,2})?)\s*(?:₽|руб\.?|р\.)", re.I
)
DATE_PATTERN = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")
DOC_LINK_PATTERN = re.compile(
    r"https?://[^\s\"<>]+?\.(?:pdf|docx?|xlsx?|zip)", re.I)
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
WORDS = ("ростендер", "rostender")
MAIL_SKIP = "нет документов, нужен взгляд"
BATCH_CHARS = 300000
MAX_DOC_BYTES = 8 * 1024 * 1024


def mail_configured() -> bool:
    """Почта подключена: сохранены адрес и пароль приложения."""
    return bool(secrets.get_value(mail.EMAIL_SECRET)
                and secrets.get_value(mail.PASSWORD_SECRET))


def ensure_table() -> None:
    """Список закупок из писем: одна строка на номер закупки."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS tender_letters ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "number TEXT NOT NULL UNIQUE, "
        "title TEXT NOT NULL DEFAULT '', "
        "price TEXT NOT NULL DEFAULT '', "
        "deadline TEXT NOT NULL DEFAULT '', "
        "link TEXT NOT NULL DEFAULT '', "
        "verdict TEXT NOT NULL DEFAULT '', "
        "verdict_kind TEXT NOT NULL DEFAULT '', "
        "verdict_at TEXT NOT NULL DEFAULT '', "
        "asked_to TEXT NOT NULL DEFAULT '', "
        "asked_at TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    for column in ("asked_to TEXT NOT NULL DEFAULT ''",
                   "asked_at TEXT NOT NULL DEFAULT ''"):
        try:
            db.execute(f"ALTER TABLE tender_letters ADD COLUMN {column}")
        except Exception:  # noqa: BLE001 - колонка уже есть в старой базе
            pass


def _is_rostender(letter: dict[str, Any]) -> bool:
    """Письмо РосТендера: отправитель или тема письма."""
    source = f"{letter.get('from') or ''} {letter.get('subject') or ''}".casefold()
    return any(word in source for word in WORDS)


def _price(text: str) -> str:
    """Цена: первая сумма со знаком рубля или словом «рублей»."""
    match = PRICE_PATTERN.search(text)
    if not match:
        return ""
    return re.sub(r"[\s\u00a0\u202f]", "", match.group(1))


def _deadline(text: str) -> str:
    """Срок подачи заявок в виде дд.мм.гггг."""
    match = DATE_PATTERN.search(text)
    if not match:
        return ""
    return ".".join(match.groups())


def parse_letter(letter: dict[str, Any]) -> list[dict[str, Any]]:
    """Карточки закупок из одного письма: номер, название, цена, срок.

    Одна закупка это ссылка на rostender.info и строки под ней до следующей
    ссылки. Если ссылки нет, номер берётся из текста «№ ……».
    """
    body = str(letter.get("body") or "")
    lines = [line.strip() for line in body.splitlines()]
    cards: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        if not line:
            continue
        match = LINK_PATTERN.search(line)
        number = match.group(1) if match else ""
        if not number:
            found = NUMBER_PATTERN.search(line)
            number = found.group(1) if found else ""
        if not number or any(str(item["number"]) == number for item in cards):
            continue
        block = lines[index + 1:]
        for stop, ahead in enumerate(block):
            if LINK_PATTERN.search(ahead):
                block = block[:stop]
                break
        title = ""
        for ahead in block:
            if ahead:
                title = re.sub(r"\s+", " ", ahead).strip(" ,;—-\t")
                break
        cards.append({
            "number": number,
            "title": title or str(letter.get("subject") or "без названия"),
            "price": _price("\n".join(block)),
            "deadline": _deadline("\n".join(block)),
            "link": match.group(0) if match else "",
        })
    return cards


def fetch_letters(limit: int = 15) -> list[dict[str, Any]]:
    """Новые письма ящика целиком: сначала список, потом текст каждого письма."""
    count = max(1, min(int(limit), 50))
    preview = mail.list_inbox(limit=count)
    letters: list[dict[str, Any]] = []
    for item in preview:
        uid = str(item.get("uid") or "")
        full = mail.open_letter(uid) if uid else dict(item)
        full.setdefault("uid", uid)
        letters.append(full)
    return letters


def save_new(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Сохраняет закупки с новыми номерами. Повторы не создают дублей."""
    ensure_table()
    fresh: list[dict[str, Any]] = []
    for card in cards:
        number = str(card.get("number") or "")
        if not number:
            continue
        row = db.fetch_one(
            "SELECT number FROM tender_letters WHERE number = ?", (number,))
        if row is not None:
            continue
        db.execute(
            "INSERT INTO tender_letters (number, title, price, deadline, link) "
            "VALUES (?, ?, ?, ?, ?)",
            (number, str(card.get("title") or ""),
             str(card.get("price") or ""), str(card.get("deadline") or ""),
             str(card.get("link") or "")),
        )
        fresh.append(get_card(number))
    return fresh


def collect_new(limit: int = 15) -> list[dict[str, Any]]:
    """Читает новые письма РосТендера и возвращает закупки с новыми номерами.

    Письмо без закупок не помечается прочитанным: вдруг формат другой.
    Вложения и ссылки на документы из письма складываются в Базу Знаний.
    """
    fresh: list[dict[str, Any]] = []
    for letter in fetch_letters(limit=limit):
        if not _is_rostender(letter):
            continue
        cards = parse_letter(letter)
        if not cards:
            continue
        new_rows = save_new(cards)
        if new_rows:
            ingest_letter_files(new_rows, letter)
        uid = str(letter.get("uid") or "")
        fresh.extend(new_rows)
        if uid:
            try:
                mail.mark_seen(uid)
            except errors.TarsError as exc:
                errors.log_error(exc, "отметка о прочтении письма")
    return fresh


def ingest_letter_files(cards: list[dict[str, Any]],
                        letter: dict[str, Any]) -> None:
    """Вложения письма и ссылки на документы — в Базу Знаний к закупкам.

    Вложений столько же, сколько закупок: каждое вложение к своей закупке.
    Иначе все вложения уходят к первой закупке письма.
    """
    attachments = [item for item in (letter.get("attachments") or [])
                   if isinstance(item, dict) and item.get("data")]
    for index, card in enumerate(cards):
        number = str(card.get("number") or "")
        if len(attachments) == len(cards):
            part = [attachments[index]]
        elif index == 0:
            part = attachments
        else:
            part = []
        for item in part:
            _save_attachment(number, str(item.get("filename") or "doc"),
                             item["data"])
        _download_doc_links(number, str(letter.get("body") or ""))


def _save_attachment(number: str, filename: str, data: bytes) -> None:
    """Один файл письма — в Базу Знаний к закупке."""
    from . import knowledge

    entity_id = int(number) if number.isdigit() else None
    try:
        knowledge.add_file(filename, data, "tender", entity_id)
    except Exception as exc:  # noqa: BLE001 - формат файла может не читаться
        errors.log_error(exc, f"вложение письма {filename}")


def _download_doc_links(number: str, body: str) -> None:
    """Прямые ссылки на документы из текста письма — в Базу Знаний."""
    import httpx

    for url in DOC_LINK_PATTERN.findall(body or "")[:5]:
        try:
            with httpx.Client(timeout=60.0, follow_redirects=True) as client:
                response = client.get(url)
            if response.status_code >= 400 or len(response.content) > MAX_DOC_BYTES:
                continue
            name = url.rsplit("/", 1)[-1] or "doc.bin"
            _save_attachment(number, name, response.content)
        except Exception as exc:  # noqa: BLE001 - ссылка может быть битой
            errors.log_error(exc, f"ссылка на документ {url}")


def get_card(number: str) -> dict[str, Any]:
    """Строка списка по номеру закупки. Нет записи — понятная ошибка."""
    ensure_table()
    row = db.fetch_one(
        "SELECT * FROM tender_letters WHERE number = ?", (str(number),))
    if row is None:
        raise errors.TarsError(
            f"Закупки №{number} нет в списке писем.", step="письма РосТендера")
    return dict(row)


def list_cards(limit: int = 100) -> list[dict[str, Any]]:
    """Список закупок из писем: свежие сверху."""
    ensure_table()
    rows = db.fetch_all(
        "SELECT * FROM tender_letters ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 200)),),
    )
    return [dict(row) for row in rows]


def _batches(documents: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Пачки документов для разбора: по бюджету символов, документ не режем."""
    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    size = 0
    for document in documents:
        length = len(str(document.get("text") or ""))
        if current and size + length > BATCH_CHARS:
            batches.append(current)
            current, size = [], 0
        current.append(document)
        size += length
    if current:
        batches.append(current)
    return batches or [[]]


def analyze_card(number: str) -> dict[str, Any]:
    """Разбирает закупку по стоп-правилам и Базе Знаний: вердикт с цитатами.

    Документы читаются пачками по 5 файлов, разборы сводятся в один отчёт.
    Нет документов — статус «нужен взгляд».
    """
    from . import rostender, tenders, tender_fit

    number = str(number or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="письма РосТендера")
    documents = tenders.documents_for_tender(number)
    if not documents:
        try:
            result = rostender.CLIENT.download_docs(number)
        except errors.TarsError as exc:
            errors.log_error(exc, f"документы закупки {number}")
            set_verdict(number, exc.message, MAIL_SKIP)
            return {"ok": False, "number": number, "verdict": MAIL_SKIP,
                    "text": f"Закупка №{number}: {exc.message}"}
        if not result.get("count"):
            text = f"Закупка №{number}: документы не пришли, решите вручную."
            set_verdict(number, text, MAIL_SKIP)
            return {"ok": False, "number": number, "verdict": MAIL_SKIP,
                    "text": text}
        documents = tenders.documents_for_tender(number)
    batches = _batches(documents)
    reports = [tenders.analyze(number=number, documents=batch)
               for batch in batches]
    report = tender_fit.merge_reports(reports)
    text = tenders.report_text(report) + "\n\n" + tender_fit.fit_text(documents)
    set_verdict(number, text, str(report.get("verdict") or ""))
    return {"ok": True, "number": number,
            "verdict": str(report.get("verdict") or ""), "text": text}


def _skip_email(value: str, own: str) -> bool:
    """Свой адрес, robots РосТендера и рассылки не считаем заказчиком."""
    low = value.lower()
    local = low.split("@", 1)[0]
    return (low == own or "rostender" in low
            or local.startswith(("noreply", "no-reply", "donotreply", "robot")))


def _customer_email(card: dict[str, Any],
                    documents: list[dict[str, Any]]) -> str:
    """Почта заказчика: из контактов карточки закупки или из документов."""
    from . import orgcard

    own = str((orgcard.get() or {}).get("email") or "").strip().lower()
    sources: list[Any] = list(card.get("emails") or [])
    customer = card.get("customer") or {}
    if isinstance(customer, dict):
        contacts = customer.get("contacts") or {}
        if isinstance(contacts, dict):
            sources.append(contacts.get("email"))
    for email in sources:
        value = str(email or "").strip()
        if value and not _skip_email(value, own):
            return value
    for document in documents:
        for email in EMAIL_PATTERN.findall(str(document.get("text") or "")):
            value = email.strip()
            if value and not _skip_email(value, own):
                return value
    return ""


def ask_clarification(number: str) -> dict[str, Any]:
    """Письмо с вопросами заказчику закупки: реквизиты из карточки организации.

    Шапка и подпись берутся из карточки организации (ИП, ИНН, контакты).
    Почты заказчика нет в документах — просим адрес у пользователя.
    """
    from . import rostender, tenders

    number = str(number or "").strip()
    if not number:
        raise errors.TarsError("Укажите номер закупки.", step="письма РосТендера")
    row = get_card(number)
    if row.get("asked_to"):
        return {"ok": False, "reason": "sent",
                "text": (f"Письмо по закупке №{number} уже отправлено "
                         f"на {row['asked_to']}.")}
    documents = tenders.documents_for_tender(number)
    report = tenders.analyze(number=number, documents=documents)
    if report.get("verdict") != tenders.VERDICT_ASK:
        return {"ok": False, "reason": "no_questions",
                "text": f"Закупка №{number}: вопросов заказчику нет."}
    card: dict[str, Any] = {}
    try:
        card = rostender.CLIENT.tender(number)
    except errors.TarsError as exc:
        errors.log_error(exc, f"карточка закупки {number}")
    letter = tenders.clarification_letter(report, card)
    to = _customer_email(card, documents)
    if not to:
        return {"ok": False, "reason": "no_email",
                "text": (f"Закупка №{number}: почта заказчика в документах не "
                         "найдена. Напишите адрес в чат, и программа отправит "
                         "письмо.")}
    mail.send_message(to, letter["subject"], letter["body"])
    db.execute(
        "UPDATE tender_letters SET asked_to = ?, "
        "asked_at = datetime('now'), "
        "verdict = verdict || char(10) || char(10) || ? WHERE number = ?",
        (to, f"Письмо с вопросами отправлено на {to}.", number),
    )
    return {"ok": True, "to": to, "subject": letter["subject"],
            "body": letter["body"],
            "text": (f"Закупка №{number}: письмо с вопросами отправлено "
                     f"на {to}.")}


def set_verdict(number: str, verdict_text: str, kind: str) -> None:
    """Пишет вердикт в строку закупки из письма."""
    ensure_table()
    db.execute(
        "UPDATE tender_letters SET verdict = ?, verdict_kind = ?, "
        "verdict_at = datetime('now') WHERE number = ?",
        (str(verdict_text or "")[:4000], str(kind or ""), str(number)),
    )


def letters_message(cards: list[dict[str, Any]]) -> str:
    """Сообщение для чата: новые закупки из писем РосТендера."""
    if not cards:
        return ""
    lines = [f"Новые закупки из писем РосТендера: {len(cards)}."]
    for card in cards[:5]:
        lines.append(f"• №{card.get('number') or '—'} "
                     f"{card.get('title') or 'без названия'}")
        if card.get("verdict_kind"):
            lines.append(f"  вердикт: {card['verdict_kind']}")
        if card.get("asked_to"):
            lines.append(f"  письмо с вопросами отправлено на "
                         f"{card['asked_to']}")
    lines.append("Смотрите Настройки → Следить за закупками "
                 "→ Закупки из писем.")
    return "\n".join(lines)


def auto_enabled() -> bool:
    """Переключатель авто-разбора: ключ tender_letters_auto."""
    return _toggle_value("tender_letters_auto", "1") == "1"


def set_auto_enabled(enabled: Any) -> bool:
    """Включает или выключает разбор новых закупок из писем без просьбы."""
    value = "1" if enabled else "0"
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) "
        "VALUES ('tender_letters_auto', ?)", (value,))
    return value == "1"


def ask_enabled() -> bool:
    """Переключатель автоотправки писем заказчикам: ключ tender_letters_ask.

    По умолчанию выключено: письма организаторам уходят только когда
    пользователь попросил. Фоновый разбор писем при этом работает сам.
    """
    return _toggle_value("tender_letters_ask", "0") == "1"


def set_ask_enabled(enabled: Any) -> bool:
    """Включает или выключает отправку писем с вопросами заказчикам."""
    value = "1" if enabled else "0"
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) "
        "VALUES ('tender_letters_ask', ?)", (value,))
    return value == "1"


def _toggle_value(key: str, default: str = "0") -> str:
    """Значение переключателя: своё значение или значение по умолчанию."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    value = str((row or {}).get("value") or "").strip()
    if not value:
        return default
    return "1" if value in ("1", "true", "True", "on", "yes") else "0"


def toggle_text() -> str:
    """Состояние переключателей для маршрута и чата."""
    auto = "включён" if auto_enabled() else "выключен"
    ask = "включена" if ask_enabled() else "выключена"
    return (f"Авто-разбор новых закупок из писем: {auto}. "
            f"Автоотправка писем с вопросами заказчикам: {ask}.")