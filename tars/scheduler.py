"""Ежедневная подборка тендеров: фоновый поток, письмо на почту, действия в чате."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from typing import Any

from . import clock, db, errors, mail, rostender, warehouse

DEFAULT_TIME = "09:00"
DEFAULT_DAYS = "1,2,3,4,5"
LATE_WINDOW = timedelta(hours=6)
TICK_SECONDS = 30
ACTIONS_TABLE = "digest_actions"
ACTIONS = ("more", "pack", "ignore")
ACTION_LABELS = {"more": "Подробнее", "pack": "Добавить в пакет",
                 "ignore": "Проигнорировать"}
MSK = clock.MSK


def _now_fn(_tz: Any = None) -> datetime:
    """Время подборки и слежений: только московское, пояс машины не важен.

    Тексты подборки, слежения и писем идут человеку и модели, поэтому часы
    здесь одни на все машины. Аргумент прежнего вызова оставлен: путь
    зовёт функцию с часовым поясом.
    """
    return clock.now_msk()


_thread: threading.Thread | None = None
_stop_event = threading.Event()
# Документы новых закупок скачиваем сами: очередь без дневного лимита,
# отметка о загрузке, чтобы после перезапуска не качать то же самое вторым
# разом, и предохранитель по длине очереди.
DOCS_QUEUE_MAX = 200
_docs_queue: list[str] = []
_docs_lock = threading.Lock()
_docs_done: set[str] = set()
_docs_stop = threading.Event()


def ensure_table() -> None:
    """Таблица действий по подборке: подборку сохраняем в базе настроек."""
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {ACTIONS_TABLE} ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "tender_number TEXT, title TEXT, action TEXT, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )


def get_schedule() -> dict[str, Any]:
    """Расписание рассылки. Если записи нет, создаётся выключенное."""
    row = db.fetch_one("SELECT * FROM mail_schedule ORDER BY id LIMIT 1")
    if row is None:
        db.execute(
            "INSERT INTO mail_schedule (enabled, send_time, days) VALUES (0, ?, ?)",
            (DEFAULT_TIME, DEFAULT_DAYS),
        )
        row = db.fetch_one("SELECT * FROM mail_schedule ORDER BY id LIMIT 1")
    return dict(row or {})


def set_schedule(send_time: str = "", days: str = "",
                 enabled: bool | None = None) -> dict[str, Any]:
    """Задаёт время и дни рассылки. Время проверяется, дни — числами 1..7."""
    current = get_schedule()
    time_text = str(send_time or current.get("send_time") or DEFAULT_TIME).strip()
    try:
        hour, minute = parse_time(time_text)
    except ValueError as exc:
        raise errors.TarsError(str(exc), step="расписание") from exc
    days_text = str(days or current.get("days") or DEFAULT_DAYS).strip()
    parse_days(days_text)
    enabled_value = current.get("enabled") or 0
    if enabled is not None:
        enabled_value = 1 if enabled else 0
    db.execute(
        "UPDATE mail_schedule SET send_time = ?, days = ?, enabled = ? WHERE id = ?",
        (f"{hour:02d}:{minute:02d}", days_text, enabled_value, current["id"]),
    )
    return get_schedule()


def disable_schedule() -> dict[str, Any]:
    db.execute("UPDATE mail_schedule SET enabled = 0 WHERE id = ?",
               (get_schedule()["id"],))
    return get_schedule()


def parse_time(text: str) -> tuple[int, int]:
    """Разбирает время «ЧЧ:ММ». Другие форматы не принимаются."""
    parts = str(text or "").strip().split(":")
    if len(parts) != 2:
        raise ValueError("Время задаётся как «ЧЧ:ММ», например 09:00.")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError("Время задаётся как «ЧЧ:ММ», например 09:00.") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Время должно быть от 00:00 до 23:59.")
    return hour, minute


def parse_days(text: str) -> set[int]:
    """Дни недели числами 1..7, где 1 — понедельник."""
    days = set()
    for item in str(text or "").replace(" ", "").split(","):
        if not item:
            continue
        if not item.isdigit() or not 1 <= int(item) <= 7:
            raise errors.TarsError(
                "Дни недели задаются числами 1..7 через запятую, где 1 — понедельник.",
                step="расписание",
            )
        days.add(int(item))
    return days or {1, 2, 3, 4, 5}


def is_due(schedule: dict[str, Any], now: datetime | None = None) -> bool:
    """Пора ли считать: сегодня, в окне 6 часов, задача ещё не выполнялась."""
    now = now or _now_fn(MSK)
    if not schedule.get("enabled"):
        return False
    if str(schedule.get("last_run") or "").startswith(now.date().isoformat()):
        return False
    hour, minute = parse_time(str(schedule.get("send_time") or DEFAULT_TIME))
    days = parse_days(str(schedule.get("days") or DEFAULT_DAYS))
    if now.isoweekday() not in days:
        return False
    planned = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return planned <= now <= planned + LATE_WINDOW


def _collect_cards() -> list[dict[str, Any]]:
    """Закупки по всем шаблонам одним списком, без повторов номеров.
    Падение одного шаблона не глушит остальные: подборка важнее повода."""
    cards: list[dict[str, Any]] = []
    try:
        templates = rostender.CLIENT.templates()
    except errors.TarsError as exc:
        errors.log_error(exc, "подборка тендеров")
        return cards
    seen: set[str] = set()
    for template in templates:
        try:
            page = rostender.CLIENT.template_page(str(template["id"]), page=1)
        except errors.TarsError as exc:
            errors.log_error(
                exc, f"шаблон «{template.get('name') or template['id']}»")
            continue
        for card in page:
            number = str(card.get("number") or "")
            if number:
                if number in seen:
                    continue
                seen.add(number)
            cards.append(card)
    return cards


def run_digest(force: bool = False) -> dict[str, Any]:
    """Собирает подборку по шаблонам, пишет в чат и отправляет письмо."""
    ensure_table()
    schedule = get_schedule()
    now = _now_fn(MSK)
    if not force and not is_due(schedule, now):
        return {"ran": False, "reason": "не время рассылки"}
    cards = _collect_cards()
    text = digest_text(cards, now)
    enqueue_docs([str(card.get("number") or "") for card in cards[:10]])
    digest = {"last_run": now.isoformat(timespec="seconds"), "text": text,
              "tenders": [{"number": card["number"], "title": card["title"],
                           "stage": card["stage"],
                           "price": card["price"]["text"],
                           "link": card["link"]} for card in cards[:10]],
              "actions": list(ACTIONS), "error": ""}
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('last_digest', ?)",
        (json.dumps(digest, ensure_ascii=False),),
    )
    _push_to_chat(text)
    db.execute("UPDATE mail_schedule SET last_run = ? WHERE id = ?",
               (now.date().isoformat(), schedule["id"]))
    sent, mail_error = False, ""
    try:
        recipient = mail_recipient()
        if cards and recipient:
            mail.send_message(recipient, "Ежедневная подборка закупок", text)
            sent = True
    except errors.TarsError as exc:
        mail_error = exc.message
        errors.log_error(exc, "письмо подборки")
    return {"ran": True, "text": text, "tenders": len(cards), "sent": sent,
            "mail_error": mail_error}


def mail_recipient() -> str:
    """Адрес получателя подборки: свой адрес Яндекс.Почты."""
    from . import secrets

    return secrets.get_value("YANDEX_EMAIL") or ""


def digest_text(cards: list[dict[str, Any]], now: datetime) -> str:
    """Текст подборки для чата и письма."""
    lines = [f"Подборка закупок на {now.date().isoformat()}:"]
    low = warehouse.low_stock()
    if low:
        lines.append("Внимание, на складе ниже минимума: " + ", ".join(
            f"{row['name']} ({row['quantity']:g} {row['unit']})" for row in low))
    if not cards:
        lines.append("Новых закупок по шаблонам не нашлось. "
                     "Проверьте шаблоны поиска и связь с площадкой.")
    for card in cards[:10]:
        lines.append(f"• №{card['number'] or '—'} {card['title'] or 'без названия'} "
                     f"— {card['stage']}, {card['price']['text']}")
    lines.append("")
    lines.append("Документы по закупкам программа скачает сама: разбор будет "
                 "по прочитанным файлам, а не по памяти.")
    lines.append("Кнопки: «Подробнее», «Добавить в пакет», «Проигнорировать».")
    return "\n".join(lines)


def _docs_done_numbers() -> set[str]:
    """Номера закупок, документы которых уже скачивали."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'docs_done'")
    values = db.loads((row or {}).get("value"), []) if row else []
    if not isinstance(values, list):
        return set()
    return {str(item) for item in values if str(item)}


def _docs_remember(number: str) -> None:
    done = _docs_done_numbers() | {number}
    trimmed = sorted(done)[-1000:]
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('docs_done', ?)",
        (json.dumps(trimmed),),
    )


def _docs_in_base(number: str) -> bool:
    """Документы закупки уже в базе знаний: второй раз не качаем."""
    try:
        row = db.fetch_one(
            "SELECT 1 FROM kb_items WHERE entity_type = 'tender' "
            "AND entity_id = ? LIMIT 1", (int(number),))
    except Exception as exc:  # noqa: BLE001 - база может быть не готова
        errors.log_error(exc, "проверка документов закупки")
        return False
    return bool(row)


def enqueue_docs(numbers: list[str] | tuple[str, ...]) -> int:
    """Документы новых закупок скачиваем сами, без просьбы пользователя.
    Дневного лимита нет: предохранитель только на длину очереди."""
    taken = 0
    for raw in numbers:
        number = str(raw or "").strip()
        if not number.isdigit() or number in _docs_done:
            continue
        if _docs_in_base(number):
            _docs_done.add(number)
            continue
        with _docs_lock:
            if number in _docs_queue or len(_docs_queue) >= DOCS_QUEUE_MAX:
                continue
            _docs_queue.append(number)
        _docs_done.add(number)
        taken += 1
    return taken


def _download_docs(number: str) -> None:
    try:
        rostender.CLIENT.download_docs(number)
    except errors.TarsError as exc:
        errors.log_error(exc, f"документы закупки {number}")
        return
    except Exception as exc:  # noqa: BLE001 - поток не должен молчать
        errors.log_error(exc, f"документы закупки {number}")
        return
    _docs_remember(number)


def _docs_worker() -> None:
    """Качает документы закупок по очереди: одна закупка не глушит остальные."""
    while not _docs_stop.wait(5):
        with _docs_lock:
            if not _docs_queue:
                continue
            number = _docs_queue.pop(0)
        _download_docs(number)


def _push_to_chat(text: str) -> None:
    """Кладёт подборку сообщением в последний открытый чат."""
    row = db.fetch_one("SELECT id FROM chats ORDER BY updated_at DESC LIMIT 1")
    if row is None:
        return
    db.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, 'assistant', ?)",
        (row["id"], text),
    )
    db.execute("UPDATE chats SET updated_at = datetime('now') WHERE id = ?",
               (row["id"],))


def last_digest() -> dict[str, Any]:
    """Последняя подборка из настроек, с кнопками действий."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'last_digest'")
    if row is None:
        return {"text": "", "tenders": [], "actions": list(ACTIONS),
                "labels": ACTION_LABELS}
    digest = json.loads(row["value"] or "{}")
    digest["labels"] = ACTION_LABELS
    digest.setdefault("actions", list(ACTIONS))
    return digest


def record_action(tender_number: str, action: str, title: str = "") -> str:
    """Сохраняет действие пользователя по позиции подборки."""
    value = str(action or "").strip().lower()
    if value not in ACTIONS:
        raise errors.TarsError(
            "Действие только «Подробнее», «Добавить в пакет» или «Проигнорировать».",
            step="подборка",
        )
    ensure_table()
    db.execute(
        f"INSERT INTO {ACTIONS_TABLE} (tender_number, title, action) "
        "VALUES (?, ?, ?)",
        (str(tender_number or ""), str(title or ""), value),
    )
    return (f"Действие «{ACTION_LABELS[value]}» сохранено для закупки "
            f"№{tender_number or '—'}.")


def list_actions(limit: int = 20) -> list[dict[str, Any]]:
    ensure_table()
    rows = db.fetch_all(
        f"SELECT * FROM {ACTIONS_TABLE} ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 100)),),
    )
    for row in rows:
        row["label"] = ACTION_LABELS.get(row.get("action") or "", row.get("action"))
    return rows


def run_due(force: bool = False) -> dict[str, Any]:
    """Запускает подборку, если пришло время."""
    try:
        return run_digest(force=force)
    except Exception as exc:  # noqa: BLE001 - поток не должен молчать
        errors.log_error(exc, "подборка")
        return {"ran": False, "reason": "ошибка"}


WATCH_TABLE = "tender_watches"
WATCH_CHAT_TITLE = "Слежение за закупками"
WATCH_CHAT_KEY = "watch_chat_id"
WATCH_CHAT_DEPTH_KEY = "watch_chat_depth_migrated"
# Чат «Слежение» программа создавала с глубиной «fast», теперь ставит «auto».
WATCH_DEPTH_OLD = "fast"
WATCH_DEPTH_NEW = "auto"
WATCH_FREQUENCY_LABELS = {"hourly": "каждый час", "daily": "раз в день"}
WATCH_MAX_SEEN = 200
WATCH_QUOTA_RESERVE = 20
WATCH_PER_CYCLE_WITHOUT_QUOTA = 3


def ensure_watch_table() -> None:
    """Таблица слежений за закупками: слова, частота, что уже показано."""
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {WATCH_TABLE} ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "name TEXT, query TEXT, template_id TEXT, region TEXT, "
        "frequency TEXT NOT NULL DEFAULT 'daily', "
        "email INTEGER NOT NULL DEFAULT 0, "
        "active INTEGER NOT NULL DEFAULT 1, "
        "last_run_at TEXT, seen TEXT, "
        "new_count INTEGER NOT NULL DEFAULT 0, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )


def parse_frequency(text: str) -> str:
    """Частота проверки слежки: «каждый час» или «раз в день»."""
    value = str(text or "").strip().lower()
    if value in ("час", "часовой", "каждый час", "hourly", "hour"):
        return "hourly"
    if value in ("день", "ежедневно", "раз в день", "daily", "day"):
        return "daily"
    raise errors.TarsError(
        "Частота проверки только «каждый час» или «раз в день».",
        step="слежение",
    )


def frequency_label(value: str) -> str:
    """Частота словами для списка и ответа в чате."""
    return WATCH_FREQUENCY_LABELS.get(parse_frequency(value), "раз в день")


def _seen_numbers(row: dict[str, Any]) -> list[str]:
    """Номера закупок, о которых уже сообщали."""
    values = db.loads(row.get("seen"), [])
    if not isinstance(values, list):
        return []
    return [str(item) for item in values if str(item)]


def _watch_label(row: dict[str, Any]) -> str:
    """Чем ищем: слова или шаблон."""
    words = str(row.get("query") or "").strip()
    if words:
        return words
    return f"шаблон {str(row.get('template_id') or '').strip()}"


def last_run_text(value: str) -> str:
    """Время последней проверки словами."""
    text = str(value or "").strip()
    if not text:
        return "ещё не проверялось"
    return text.replace("T", " ")[:16]


def watch_row(row: dict[str, Any] | None) -> dict[str, Any]:
    """Слежка для маршрута и интерфейса: состояние и счётчики."""
    if not row:
        raise errors.TarsError("Слежение не найдено.", step="слежение")
    frequency = parse_frequency(row.get("frequency"))
    return {
        "id": row["id"],
        "name": row.get("name") or "",
        "query": row.get("query") or "",
        "template_id": row.get("template_id") or "",
        "region": row.get("region") or "",
        "frequency": frequency,
        "frequency_label": WATCH_FREQUENCY_LABELS[frequency],
        "email": bool(row.get("email")),
        "active": bool(row.get("active")),
        "status": "следит" if row.get("active") else "на паузе",
        "last_run_at": row.get("last_run_at") or "",
        "last_run_text": last_run_text(row.get("last_run_at")),
        "seen_count": len(_seen_numbers(row)),
        "new_count": int(row.get("new_count") or 0),
    }


def get_watch(watch_id: int) -> dict[str, Any]:
    """Строка слежки из базы. Нет записи — понятная ошибка."""
    ensure_watch_table()
    row = db.fetch_one(f"SELECT * FROM {WATCH_TABLE} WHERE id = ?", (watch_id,))
    if row is None:
        raise errors.TarsError("Слежение не найдено.", step="слежение")
    return row


def list_watches() -> list[dict[str, Any]]:
    """Все слежки с состоянием и временем последней проверки."""
    ensure_watch_table()
    rows = db.fetch_all(f"SELECT * FROM {WATCH_TABLE} ORDER BY id")
    return [watch_row(row) for row in rows]


def create_watch(name: str = "", query: str = "", template_id: str = "",
                 region: str = "", frequency: str = "",
                 email: Any = None) -> dict[str, Any]:
    """Сохраняет слежку: слова поиска или номер шаблона."""
    ensure_watch_table()
    words = str(query or "").strip()
    template = str(template_id or "").strip()
    if not words and not template:
        raise errors.TarsError(
            "Напишите слова для поиска или укажите номер шаблона. Надёжный путь "
            "это шаблон: поиск по словам работает, только если площадка отвечает "
            "на словесный поиск.", step="слежение"
        )
    title = str(name or "").strip() or words or f"Шаблон {template}"
    watch_id = db.execute(
        f"INSERT INTO {WATCH_TABLE} "
        "(name, query, template_id, region, frequency, email, active, seen, "
        "new_count) VALUES (?, ?, ?, ?, ?, ?, 1, '[]', 0)",
        (title, words, template, str(region or "").strip(),
         parse_frequency(frequency or "daily"), 1 if email else 0),
    )
    return watch_row(db.fetch_one(
        f"SELECT * FROM {WATCH_TABLE} WHERE id = ?", (watch_id,)))


def update_watch(watch_id: int, name: Any = None, query: Any = None,
                 template_id: Any = None, region: Any = None,
                 frequency: Any = None, email: Any = None,
                 active: Any = None) -> dict[str, Any]:
    """Меняет слежку: название, слова, частоту, письмо, паузу."""
    get_watch(watch_id)
    fields: list[str] = []
    params: list[Any] = []
    title = str(name or "").strip()
    if name is not None and title:
        fields.append("name = ?")
        params.append(title)
    words = str(query or "").strip()
    if query is not None and words:
        fields.append("query = ?")
        params.append(words)
    template = str(template_id or "").strip()
    if template_id is not None and template:
        fields.append("template_id = ?")
        params.append(template)
    if region is not None:
        fields.append("region = ?")
        params.append(str(region).strip())
    if frequency is not None and str(frequency).strip():
        fields.append("frequency = ?")
        params.append(parse_frequency(frequency))
    if email is not None:
        fields.append("email = ?")
        params.append(1 if email else 0)
    if active is not None:
        fields.append("active = ?")
        params.append(1 if active else 0)
    if not fields:
        raise errors.TarsError(
            "Нечего менять: передайте название, частоту или состояние слежки.",
            step="слежение",
        )
    params.append(watch_id)
    db.execute(
        f"UPDATE {WATCH_TABLE} SET {', '.join(fields)} WHERE id = ?", tuple(params)
    )
    return watch_row(get_watch(watch_id))


def delete_watch(watch_id: int) -> None:
    """Убирает слежку из списка."""
    get_watch(watch_id)
    db.execute(f"DELETE FROM {WATCH_TABLE} WHERE id = ?", (watch_id,))


def remaining_quota() -> int | None:
    """Остаток дневного лимита из последнего ответа площадки."""
    daily = rostender.CLIENT.daily or {}
    try:
        return int(daily.get("remaining"))
    except (TypeError, ValueError):
        return None


def search_budget(total: int) -> int:
    """Сколько поисков можно сделать в этом цикле, не тратя лимит впустую."""
    remaining = remaining_quota()
    if remaining is None:
        return min(total, WATCH_PER_CYCLE_WITHOUT_QUOTA)
    if remaining <= WATCH_QUOTA_RESERVE:
        return 0
    return min(total, remaining - WATCH_QUOTA_RESERVE)


def watch_due(row: dict[str, Any], now: datetime) -> bool:
    """Пора ли проверять слежку: час или день с последней проверки."""
    if not row.get("active"):
        return False
    last = str(row.get("last_run_at") or "").strip()
    if not last:
        return True
    try:
        moment = datetime.fromisoformat(last)
    except ValueError:
        return True
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=MSK)
    if parse_frequency(row.get("frequency")) == "hourly":
        return now - moment >= timedelta(hours=1)
    return moment.astimezone(MSK).date() < now.date()


def watch_text(row: dict[str, Any], cards: list[dict[str, Any]],
               note: str = "") -> str:
    """Сообщение о новых закупках для чата и письма. note — примечание
    RostenderClient.last_search_note: почему закупки нашлись по шаблону."""
    lines = [f"Новые закупки по слежению «{row.get('name') or _watch_label(row)}» "
             f"({len(cards)}):"]
    for card in cards[:10]:
        price = (card.get("price") or {}).get("text") or "цена не указана"
        lines.append(f"• №{card.get('number') or '—'} "
                     f"{card.get('title') or 'без названия'} — "
                     f"{card.get('stage') or 'этап неизвестен'}, {price}")
    lines.append("")
    if note:
        lines.append(note)
    lines.append("Скажите «разбери закупку №…» — программа проверит условия "
                 "и скажет, проходите ли вы.")
    return "\n".join(lines)


def watch_chat_id() -> int:
    """Чат для сообщений о новых закупках: создаётся один раз."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?",
                       (WATCH_CHAT_KEY,))
    saved = str((row or {}).get("value") or "")
    if saved.isdigit():
        found = db.fetch_one("SELECT id FROM chats WHERE id = ?", (int(saved),))
        if found:
            return int(found["id"])
    row = db.fetch_one(
        "SELECT id FROM chats WHERE title = ? ORDER BY id LIMIT 1",
        (WATCH_CHAT_TITLE,),
    )
    if row:
        chat_id = int(row["id"])
    else:
        chat_id = db.execute(
            "INSERT INTO chats (title, mode, depth) VALUES (?, 'do', 'auto')",
            (WATCH_CHAT_TITLE,),
        )
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        (WATCH_CHAT_KEY, str(chat_id)),
    )
    return chat_id


def ensure_watch_chat_depth() -> None:
    """Одноразовый перевод чата «Слежение» с «fast» на «auto».

    Раньше программа создавала этот чат с глубиной «fast», теперь — с «auto».
    У уже установленных копий в базе остаётся старое значение. Переносим его
    один раз: ставим отметку в настройках и второй раз базу не трогаем.
    Ручной выбор человека после переноса сохраняется: отметка стоит, «fast»
    возврату не подлежит.
    """
    try:
        row = db.fetch_one("SELECT value FROM settings WHERE key = ?",
                           (WATCH_CHAT_DEPTH_KEY,))
        if str((row or {}).get("value") or "") == "1":
            return
        target = db.fetch_one(
            "SELECT id FROM chats WHERE title = ? AND depth = ? "
            "ORDER BY id LIMIT 1",
            (WATCH_CHAT_TITLE, WATCH_DEPTH_OLD),
        )
        if not target:
            db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (WATCH_CHAT_DEPTH_KEY, "1"),
            )
            return
        db.execute(
            "UPDATE chats SET depth = ? WHERE id = ? AND depth = ?",
            (WATCH_DEPTH_NEW, int(target["id"]), WATCH_DEPTH_OLD),
        )
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (WATCH_CHAT_DEPTH_KEY, "1"),
        )
    except Exception as exc:  # noqa: BLE001 - сбой базы не роняет запуск
        errors.log_error(exc, "перенос глубины чата «Слежение»")


def push_watch_to_chat(text: str) -> int:
    """Одно сообщение в чат слежения. Туда попадают все новые закупки."""
    chat_id = watch_chat_id()
    message_id = db.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, 'assistant', ?)",
        (chat_id, text),
    )
    db.execute("UPDATE chats SET updated_at = datetime('now') WHERE id = ?",
               (chat_id,))
    return message_id


def send_watch_mail(text: str) -> tuple[bool, str]:
    """Письмо по слежению: только когда в слежке включена галочка «письмо»."""
    recipient = mail_recipient()
    if not recipient:
        return False, ("Адрес Яндекс.Почты не сохранён. "
                       "Письмо по слежению не ушло.")
    try:
        mail.send_message(recipient, "Новые закупки по слежению", text)
    except errors.TarsError as exc:
        errors.log_error(exc, "письмо по слежению")
        return False, exc.message
    return True, ""


def check_watch(row: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    """Ищет закупки по слежке. Возвращает только новые, в базе их отмечаем.
    Если слежка ищет по словам, а площадка на них не ответила, поиск сам
    переходит на шаблон: причину потом показывает last_search_note."""
    cards = rostender.CLIENT.search(
        template_id=str(row.get("template_id") or ""),
        query=str(row.get("query") or ""),
        region=str(row.get("region") or ""),
        page=1,
    )
    seen = _seen_numbers(row)
    fresh = [card for card in cards
             if card.get("number") and str(card["number"]) not in seen]
    stamp = now.isoformat(timespec="seconds")
    if not fresh:
        db.execute(
            f"UPDATE {WATCH_TABLE} SET last_run_at = ?, new_count = 0 WHERE id = ?",
            (stamp, row["id"]),
        )
        return []
    enqueue_docs([str(card.get("number") or "") for card in fresh])
    for card in fresh:
        seen.append(str(card["number"]))
    del seen[: max(0, len(seen) - WATCH_MAX_SEEN)]
    db.execute(
        f"UPDATE {WATCH_TABLE} SET last_run_at = ?, seen = ?, new_count = ? "
        "WHERE id = ?",
        (stamp, db.dumps(seen), len(fresh), row["id"]),
    )
    return fresh


def run_watch_check(force: bool = False) -> dict[str, Any]:
    """Проверяет слежки по расписанию: новые закупки в чат и письмо."""
    ensure_watch_table()
    now = _now_fn(MSK)
    rows = db.fetch_all(
        f"SELECT * FROM {WATCH_TABLE} WHERE active = 1 "
        "ORDER BY (last_run_at IS NULL) DESC, last_run_at, id"
    )
    budget = search_budget(len(rows))
    checked, new_total = 0, 0
    sent = False
    mail_error = ""
    skipped: list[str] = []
    blocks: list[str] = []
    for row in rows:
        if not force and not watch_due(row, now):
            continue
        if checked >= budget:
            skipped.append(str(row.get("name") or WATCH_TABLE))
            continue
        checked += 1
        try:
            fresh = check_watch(row, now)
        except errors.TarsError as exc:
            errors.log_error(exc, f"слежение «{row.get('name') or ''}»")
            mail_error = exc.message
            continue
        if not fresh:
            continue
        new_total += len(fresh)
        block = watch_text(row, fresh, rostender.CLIENT.last_search_note)
        blocks.append(block)
        if row.get("email"):
            mail_sent, error = send_watch_mail(block)
            sent = sent or mail_sent
            mail_error = mail_error or error
    if blocks:
        push_watch_to_chat("\n\n".join(blocks))
    return {"ran": True, "checked": checked, "new": new_total, "sent": sent,
            "skipped": skipped, "mail_error": mail_error}


def run_watches_due(force: bool = False) -> dict[str, Any]:
    """Точка входа для фонового потока: одна слежка не глушит остальные."""
    try:
        return run_watch_check(force=force)
    except Exception as exc:  # noqa: BLE001 - поток не должен молчать
        errors.log_error(exc, "слежение за закупками")
        return {"ran": False, "reason": "ошибка"}


def letters_enabled() -> bool:
    """Переключатель писем РосТендера: ключ tender_letters."""
    return _letters_toggle_value() == "1"


def set_letters_enabled(enabled: Any) -> bool:
    """Включает или выключает закупки из писем РосТендера."""
    value = "1" if enabled else "0"
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('tender_letters', ?)",
        (value,),
    )
    return value == "1"


def letters_auto_enabled() -> bool:
    """Разбор новых закупок из писем без просьбы: вердикт сам."""
    from . import tender_mail

    return tender_mail.auto_enabled()


def set_letters_auto(enabled: Any) -> bool:
    """Включает или выключает авто-разбор закупок из писем."""
    from . import tender_mail

    return tender_mail.set_auto_enabled(enabled)


def letters_ask_enabled() -> bool:
    """Отправка писем с вопросами заказчикам без просьбы."""
    from . import tender_mail

    return tender_mail.ask_enabled()


def set_letters_ask(enabled: Any) -> bool:
    """Включает или выключает автоотправку писем заказчикам."""
    from . import tender_mail

    return tender_mail.set_ask_enabled(enabled)


def _letters_toggle_value() -> str:
    """Значение переключателя: по умолчанию включено, если почта подключена."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'tender_letters'")
    if row is None or str(row.get("value") or "").strip() == "":
        from . import tender_mail

        return "1" if tender_mail.mail_configured() else "0"
    value = str(row.get("value") or "").strip()
    return "1" if value in ("1", "true", "True", "on", "yes") else "0"


def letters_due() -> bool:
    """Пора ли смотреть письма: раз в сутки с последнего запуска."""
    if not letters_enabled():
        return False
    now = _now_fn(MSK)
    row = db.fetch_one(
        "SELECT value FROM settings WHERE key = 'tender_letters_last'")
    last = str((row or {}).get("value") or "").strip()
    return not last.startswith(now.date().isoformat())


def tender_letters_text(enabled: bool) -> str:
    """Ответ после переключения писем РосТендера."""
    state = "включены" if enabled else "выключены"
    return (f"Закупки из писем РосТендера {state}. Новые закупки находятся "
            "в письмах с сайта rostender.info и попадают в чат "
            "«Слежение за закупками»." if enabled
            else "Закупки из писем РосТендера выключены. Программа не читает "
                 "письма сайта rostender.info.")


def run_tender_letters(force: bool = False) -> dict[str, Any]:
    """Читает письма РосТендера, хранит закупки и сообщает в чат слежения.

    Список закупок лежит в «Настройки → Следить за закупками → Закупки из
    писем». При включённом авто-разборе каждая новая закупка получает вердикт.
    """
    from . import tender_mail

    try:
        if not force and not letters_due():
            return {"ran": False, "reason": "не время писем"}
        fresh = tender_mail.collect_new()
        stamp = _now_fn(MSK).isoformat(timespec="seconds")
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) "
            "VALUES ('tender_letters_last', ?)",
            (stamp,),
        )
        if not fresh:
            return {"ran": True, "new": 0, "text": ""}
        if letters_auto_enabled():
            for row in fresh:
                try:
                    result = tender_mail.analyze_card(row["number"])
                except Exception as exc:  # noqa: BLE001 - один отказ не глушит
                    errors.log_error(
                        exc, f"разбор закупки из письма {row['number']}")
                    continue
                if result.get("verdict") == "уточнить" and letters_ask_enabled():
                    try:
                        tender_mail.ask_clarification(row["number"])
                    except Exception as exc:  # noqa: BLE001 - письмо не глушит
                        errors.log_error(
                            exc, f"письмо заказчику {row['number']}")
        rows = [tender_mail.get_card(row["number"]) for row in fresh]
        text = tender_mail.letters_message(rows)
        push_watch_to_chat(text)
        return {"ran": True, "new": len(rows), "text": text}
    except Exception as exc:  # noqa: BLE001 - поток не должен молчать
        errors.log_error(exc, "письма РосТендера")
        return {"ran": False, "reason": "ошибка"}


def watch_created_text(watch: dict[str, Any]) -> str:
    """Ответ после создания слежки."""
    what = watch["query"] or f"шаблон {watch['template_id']}"
    tail = (" Новые закупки придут сообщением в чат и письмом "
            "на Яндекс.Почту." if watch["email"]
            else " Новые закупки придут сообщением в чат.")
    caveat = (" Поиск по словам работает, если площадка отвечает на словесный "
              "поиск; надёжный путь это шаблон поиска (Профиль → шаблоны "
              "на РосТендере)."
              if watch["query"] and not watch["template_id"] else "")
    return (f"Слежение «{watch['name'] or what}» создано: {what}. "
            f"Проверка {watch['frequency_label']}.{caveat}{tail}")


def watch_state_text(watch: dict[str, Any]) -> str:
    """Состояние слежки для ответа в чате и маршрута."""
    letter = (" Письмо на Яндекс.Почту включено." if watch["email"]
              else " Письмо не отправляем.")
    return (f"Слежение «{watch['name']}»: {watch['status']}. "
            f"Проверка {watch['frequency_label']}.{letter} "
            f"Последняя проверка: {watch['last_run_text']}. "
            f"Новых закупок тогда: {watch['new_count']}.")


def watch_list_text() -> str:
    """Список слежений для ответа в чате."""
    watches = list_watches()
    if not watches:
        return ("Слежений пока нет. Добавьте слова в Настройках, раздел "
                "«Следить за закупках» или введите номер шаблона: "
                "этот путь работает всегда, поиск по словам — если площадка "
                "отвечает. "
                "Скажите «следи за словом кабель».")
    lines = [f"• «{item['name']}» — {item['query'] or 'шаблон ' + item['template_id']}"
             f", {item['frequency_label']}, {item['status']}, "
             f"последняя проверка: {item['last_run_text']}"
             for item in watches]
    return "Слежения:\n" + "\n".join(lines)


def tool_watch_add(args: dict[str, Any]) -> str:
    """Создаёт слежку по просьбе из чата."""
    body = args or {}
    watch = create_watch(
        name=str(body.get("name") or ""),
        query=str(body.get("query") or body.get("words") or ""),
        template_id=str(body.get("template_id") or ""),
        region=str(body.get("region") or ""),
        frequency=str(body.get("frequency") or ""),
        email=body.get("email"),
    )
    return watch_created_text(watch)


def tool_watch_list(args: dict[str, Any]) -> str:
    del args
    return watch_list_text()


def _worker() -> None:
    while not _stop_event.wait(TICK_SECONDS):
        try:
            run_due()
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, "планировщик")
        try:
            run_watches_due()
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, "планировщик слежений")
        try:
            run_tender_letters()
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, "планировщик писем РосТендера")


def start() -> None:
    """Поднимает фоновые потоки: расписание и загрузка документов."""
    global _thread
    _docs_done.clear()
    _docs_done.update(_docs_done_numbers())
    if _thread is None or not _thread.is_alive():
        _stop_event.clear()
        _thread = threading.Thread(target=_worker, name="tars-scheduler",
                                   daemon=True)
        _thread.start()
    if not any(t.name == "tars-docs" and t.is_alive()
               for t in threading.enumerate()):
        _docs_stop.clear()
        threading.Thread(target=_docs_worker, name="tars-docs",
                         daemon=True).start()


def stop() -> None:
    _stop_event.set()
    _docs_stop.set()


def schedule_text(schedule: dict[str, Any]) -> str:
    """Текст расписания для маршрута и чата."""
    days = ", ".join(_day_names(parse_days(str(schedule.get("days") or DEFAULT_DAYS))))
    state = "включена" if schedule.get("enabled") else "выключена"
    return (f"Ежедневная подборка {state}. Время: {schedule['send_time']}. "
            f"Дни: {days}. Результат придёт письмом и появится в чате.")


def tool_schedule_set(args: dict[str, Any]) -> str:
    args = args or {}
    schedule = set_schedule(
        send_time=str(args.get("send_time") or args.get("time") or ""),
        days=str(args.get("days") or ""),
        enabled=args.get("enabled"),
    )
    return schedule_text(schedule)


def tool_schedule_list(args: dict[str, Any]) -> str:
    del args
    schedule = get_schedule()
    lines = [
        f"Подборка {'включена' if schedule.get('enabled') else 'выключена'}.",
        f"Время: {schedule['send_time']}. Дни: "
        f"{', '.join(_day_names(parse_days(str(schedule.get('days') or DEFAULT_DAYS))))}.",
        f"Последний запуск: {schedule.get('last_run') or 'ещё не был'}.",
    ]
    digest = last_digest()
    if digest.get("text"):
        lines.append("")
        lines.append("Последняя подборка:")
        lines.append(digest["text"])
    return "\n".join(lines)


def _day_names(days: set[int]) -> list[str]:
    names = {1: "понедельник", 2: "вторник", 3: "среда", 4: "четверг", 5: "пятница",
             6: "суббота", 7: "воскресенье"}
    return [names[day] for day in sorted(days)]


TOOLS = (
    {
        "name": "mail_schedule_set",
        "description": ("Задаёт время и дни ежедневной подборки закупок и письма "
                        "на Яндекс.Почту. Время «ЧЧ:ММ», дни числами 1..7 через "
                        "запятую, где 1 — понедельник."),
        "parameters": {
            "type": "object",
            "properties": {
                "send_time": {"type": "string", "description": "Время рассылки, например 09:00"},
                "days": {"type": "string", "description": "Дни недели 1..7 через запятую"},
                "enabled": {"type": "boolean", "description": "Включить рассылку"},
            },
        },
        "handler": tool_schedule_set,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "mail_schedule_list",
        "description": "Показывает расписание подборки и последний результат.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_schedule_list,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "watch_add",
        "description": ("Создаёт слежку за закупками: программа сама проверяет "
                        "шаблон или слова каждый час или раз в день и присылает "
                        "новые закупки сообщением в чат, а с галочкой «письмо» — "
                        "письмом на Яндекс.Почту. Надёжный путь это шаблон "
                        "поиска: проверка по словам работает, только если "
                        "площадка отвечает на словесный поиск."),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Название слежки"},
                "query": {"type": "string", "description": "Слова поиска, например кабель"},
                "template_id": {"type": "string", "description": "Номер шаблона поиска"},
                "region": {"type": "string", "description": "Регион, если нужен"},
                "frequency": {"type": "string",
                              "description": "Частота: каждый час или раз в день"},
                "email": {"type": "boolean",
                          "description": "Присылать письмо на Яндекс.Почту"},
            },
        },
        "handler": tool_watch_add,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "watch_list",
        "description": "Показывает слежки за закупками и время последней проверки.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_watch_list,
        "dangerous": False,
        "read_only": True,
    },
)