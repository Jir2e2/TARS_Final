"""Ядро агента: цикл шагов, нативные и фолбэк-вызовы инструментов, «Стоп»."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from . import (
    attachments, clock, config, db, depth_pick, errors, evidence, memory,
    providers, secrets, toolcalls, tools, usage
)

# Сколько старых сообщений чата берём в рассмотрение. Дальше историю
# ограничивает не счёт сообщений, а бюджет окна модели: сессия живёт
# на всё контекстное окно, как в opencode.
HISTORY_ROW_LIMIT = 200
# Какую долю окна модели отдаём истории хода. Остаток — системный промпт,
# схемы инструментов и место под ответ.
HISTORY_WINDOW_SHARE = 0.7
# Предел длинного вывода инструмента в истории: полный документ модель
# перечитывает заново через инструмент чтения, а не тащит его каждый ход.
TOOL_HISTORY_LIMIT = 65000
# Предел длинной реплики в истории: длинное сообщение режем только на
# экстремальных размерах, иначе модель теряет присланный образец и ТЗ.
MESSAGE_HISTORY_LIMIT = 20000000
TRIM_NOTE = (
    "{source} {total} знаков, в истории оставлены первые {shown}, "
    "осталось {rest} знаков, полный текст — инструмент чтения: "
    "read_file (offset, limit), doc_read_file или kb_read"
)
# Потолок шагов хода: 150 шагов сжигали часы и деньги. Мягкий предел ход не
# останавливает, если в списке задач чата остались незакрытые пункты: ход
# продолжается сам, отметкой в чате, а не по просьбе «продолжай».
AGENT_TURN_STEPS = 40
# Жёсткий потолок: во сколько раз мягкий предел. План может быть бесконечным,
# поэтому на жёстком пределе ход собирает отчёт и останавливается: дальше
# деньги сгорают без пользы.
AGENT_HARD_TURNS = 5
# Подмена модели: платформа ответила не той, которую выбрал человек. Один
# повтор на запрошенной модели, дальше ход встаёт: выбор человека сильнее.
SUBSTITUTION_RETRY = 1
SUBSTITUTION_STOP = (
    "Платформа подменила модель {requested} на {returned}, а вы выбрали "
    "{requested}. Работа остановлена: продолжать на подмене нельзя. "
    "Выберите модель в тулбаре или свяжитесь с провайдером."
)

# Потолок шагов исчерпан: один запрос без инструментов собирает короткий
# отчёт по сделанному. Без него задача обрывалась на середине.
WRAP_UP_ASK = "Собери короткий отчёт: что сделано, что осталось, какие файлы готовы"
# Запасной текст: отчёт не собрался (модель молчит или отвечает ошибкой).
# Текст честно называет причину останова и остаток по списку задач чата.
WRAP_UP_LIMIT = (
    "Ход дошёл до предела шагов ({steps}). Сделано: см. шаги выше. "
    "Осталось по списку задач: {left}. "
    "Если нужно довести до конца — скажите «продолжай», программа продолжит "
    "с этого места."
)

STOP_EVENTS: dict[int, threading.Event] = {}
SESSIONS: dict[int, "AgentSession"] = {}

# Слова, по которым понимаем, что вопрос про документы заказчика: агент
# сначала смотрит в базу знаний, а потом отвечает.
KB_TRIGGER_WORDS = (
    "документ", "договор", "реквизит", "паспорт", "сотрудник", "удостовер",
    "сертификат", "моя", "мой", "наши", "наша", "заявка", "кп",
)
# Сколько фрагментов документов подкладываем в сообщение пользователя.
KB_HOOK_LIMIT = 3
# Предел одного фрагмента: ход не должен тащить документ целиком.
KB_SNIPPET_LIMIT = 600
# Короткое слово не ищем отдельно: оно находится в каждом документе.
KB_WORD_MIN = 4
KB_HOOK_NOTE = "Найдено в ваших документах (база знаний):"


def _kb_words(text: str) -> list[str]:
    """Значимые слова запроса для поиска по базе знаний: длинные и уникальные."""
    words: list[str] = []
    for word in re.findall(r"[\w\-]+", str(text or "").lower()):
        if len(word) < KB_WORD_MIN or word.isdigit():
            continue
        if word not in words:
            words.append(word)
    return words[:6]


def knowledge_note(user_text: str, has_files: bool = False) -> str:
    """Блок «Найдено в ваших документах» для сообщения перед ответом.

    Хук тихий: сбой поиска не роняет ход, просто заметки не будет. Сообщения
    без вложений и без слов темы документов хук не трогает.
    """
    text = str(user_text or "")
    lowered = text.lower()
    if not has_files and not any(word in lowered for word in KB_TRIGGER_WORDS):
        return ""
    try:
        rows = _kb_rows(text)
    except Exception as exc:  # noqa: BLE001 - поиск не должен ломать ход
        errors.log_error(exc, "поиск по базе знаний перед ответом")
        return ""
    if not rows:
        return ""
    lines = [KB_HOOK_NOTE]
    for row in rows:
        title = str(row.get("title") or "документ")
        snippet = str(row.get("snippet") or "").strip()
        if len(snippet) > KB_SNIPPET_LIMIT:
            snippet = snippet[:KB_SNIPPET_LIMIT].rstrip() + "…"
        label = str(row.get("entity_label") or "без привязки")
        lines.append(f"- №{row.get('id')} «{title}» ({label}): {snippet}")
    lines.append(
        "Уточните детали инструментом kb_read или doc_read_file, "
        "не отвечайте по памяти."
    )
    return "\n".join(lines)


def _kb_rows(text: str) -> list[dict[str, Any]]:
    """Фрагменты документов: сначала весь запрос, потом по самым длинным словам.

    Полный запрос ищет все слова сразу и в длинной фразе обычно не находит
    ничего. Тогда ищем по значимым словам, начиная с самых длинных: длинное
    слово редкое, поэтому оно находит именно нужный документ, а не весь чат.
    """
    from . import knowledge

    rows = knowledge.search(text, limit=KB_HOOK_LIMIT)
    rows = knowledge._same_tender_only(rows, text)
    if rows:
        return rows[:KB_HOOK_LIMIT]
    words = sorted(_kb_words(text), key=len, reverse=True)
    for word in words:
        rows = knowledge.search(word, limit=KB_HOOK_LIMIT)
        rows = knowledge._same_tender_only(rows, text)
        if rows:
            return rows[:KB_HOOK_LIMIT]
    return []


def _clip(text: str, limit: int, source: str = "вывод инструмента") -> str:
    """Обрезка длинного текста для истории: ход не должен тащить документы."""
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[:limit] + _trim_note(len(value), limit, source)


def _trim_note(total: int, shown: int, source: str = "вывод инструмента") -> str:
    """Точная пометка обрезки: размеры названы, остаток дочитывается инструментом."""
    return "\n[" + TRIM_NOTE.format(
        source=str(source), total=int(total), shown=int(shown),
        rest=int(total) - int(shown)
    ) + "]"


# Утверждение об отправке письма в ответе модели: без успешного mail_send
# в этом ходе агент не имеет права говорить «отправил», даже когда просьбы
# отправить не было, а адреса пришли из контекста или прошлого хода.
SEND_CLAIM_WORDS = (
    "отправил", "отправлено", "отправка выполнена", "сервер принял",
    "письмо ушло", "письмо доставлено",
)
# Ответ SMTP с номером очереди («250 2.0.0 Ok: queued as …») в тексте модели
# без вызова mail_send: номер очереди неоткуда взять, значит ответ придуман.
QUEUE_TOKEN_RE = re.compile(r"queued\s+as|\b\d{3}\s+2\.\d+\.\d+", re.I)
# Утверждение о содержимом ящика без вызова mail_check в этом ходе.
MAILBOX_CLAIM_WORDS = (
    "писем нет", "письма нет", "новых писем",
    "в ящике ничего", "в ящике пусто", "ящик пуст", "почта пуста",
    "не приходило", "не поступало",
)
# Инструменты, результат которого даёт модели данные о ящике.
MAIL_TOOLS = ("mail_check",)


def _claims_send(text: str) -> bool:
    """Ответ модели утверждает, что письмо отправлено."""
    value = str(text or "").lower()
    if not value.strip():
        return False
    if ("не отправл" in value or "не смог" in value
            or "не удалось" in value):
        return False
    if any(word in value for word in SEND_CLAIM_WORDS):
        return True
    return bool(QUEUE_TOKEN_RE.search(value))


def _claims_mailbox(text: str) -> bool:
    """Ответ модели утверждает, что в ящике писем нет или сколько их."""
    value = str(text or "").lower()
    if not value.strip():
        return False
    return any(word in value for word in MAILBOX_CLAIM_WORDS)


def stop_event(chat_id: int) -> threading.Event:
    """Возвращает (и создаёт) событие остановки для чата."""
    if chat_id not in STOP_EVENTS:
        STOP_EVENTS[chat_id] = threading.Event()
    return STOP_EVENTS[chat_id]


def request_stop(chat_id: int) -> None:
    stop_event(chat_id).set()


def clear_stop(chat_id: int) -> None:
    event = STOP_EVENTS.get(chat_id)
    if event is not None:
        event.clear()


# Часы хода: московское время фиксировано (UTC+3), время машины не важно.
# Строку часов собираем заново на каждом шаге: однажды в автоматическом
# чате модель назвала «сейчас 10:23 МСК», хотя было 13:17, и отсчёт
# дедлайна пошёл от замороженного времени.
EVIDENCE_MAX_ROUNDS = 3


def _now_line() -> str:
    """Текущие дата и время для подсказки модели.

    Без этой строки модель гадает день недели и время из головы
    и уверенно ошибается в простых вещах.
    """
    return clock.now_line()

# Инструменты, чей вывод попадает в область показа журнала хода. Список
# файлов и строк там не показываем: пятьдесят путей делают строку «Что
# проверено» нечитаемой, а числа из вывода говорят то же самое короче.
FILE_SCOPE_TOOLS = (
    "ingest_report",
    "kb_ingest_folder",
    "read_file",
    "doc_read_file",
    "kb_read",
    "knowledge_search",
    "grep",
    "glob",
)
# Отчёт о прочтении — машиночитаемая запись каждого проглоченного файла:
# область показывает столько же имён, сколько называет сам отчёт (см.
# ingest_report.FILE_LIST_LIMIT). Отчёт сам короче любого списка файлов,
# поэтому его имена остаются: без них журнал хода не подтверждает ответ,
# который называет проглоченный файл.
FILE_SCOPE_NAMES = 200
# Порядок аргументов в области показа: сначала то, по чему искали или
# читали, потом границы показа (предел, смещение), потом остальные.
SCOPE_ARG_ORDER = (
    "pattern", "query", "path", "file", "name", "id", "number",
    "limit", "offset",
)
# Предел одного значения аргумента и всей области показа: строка «Что
# проверено» читается с экрана, поэтому короткая.
SCOPE_ARG_LIMIT = 40
SCOPE_LIMIT = 160
# Предел причины ошибки в области показа журнала хода: строка «Что
# проверено» должна оставаться короткой.
ERROR_SCOPE_LIMIT = 80

# Счётчики из вывода инструмента: сколько нашлось и сколько показано.
_COUNT_RULES: tuple[tuple[Any, Any], ...] = (
    (re.compile(r"ОТЧЁТ[^\n]*\(файлов:\s*(\d+)\)"),
     "файлов в отчёте: {}"),
    (re.compile(r"файлов внутри:\s*(\d+)"), "файлов внутри: {}"),
    (re.compile(r"Нашлось файлов:\s*(\d+)"), "найдено файлов: {}"),
    (re.compile(r"Нашлось строк:\s*(\d+)"), "найдено строк: {}"),
    (re.compile(r"Нашлось документов:\s*(\d+)"), "найдено документов: {}"),
    (re.compile(r"Просмотрено файлов:\s*(\d+)"), "просмотрено файлов: {}"),
    (re.compile(r"Строк в файле:\s*(\d+)"), "строк в файле: {}"),
    (re.compile(r"показано (\d+) файлов из (\d+)"),
     "показано {} файлов из {}"),
    (re.compile(r"показано (\d+) строк"), "показано строк: {}"),
    (re.compile(r"символы (\d+)-(\d+) из (\d+)"), "символы {}-{} из {}"),
)


def _output_counts(output: str) -> str:
    """Счётчики из вывода инструмента: найденное, показанное, обрезка."""
    text = str(output or "")
    found: list[str] = []
    cut = False
    for pattern, template in _COUNT_RULES:
        match = pattern.search(text)
        if not match or not match.groups():
            continue
        piece = template.format(*match.groups())
        if piece not in found:
            found.append(piece)
        # «показано X из Y» — признак неполного списка.
        cut = cut or len(match.groups()) > 1
    if "обрез" in text.lower():
        cut = True
    if cut:
        found.append("вывод обрезан")
    return ", ".join(found)


def _found_number(counts: str) -> int:
    """Сколько нашлось по счётчикам вывода: «найдено файлов: 246» -> 246."""
    match = re.search(r"найдено [^:]+:\s*(\d+)", str(counts or ""))
    return int(match.group(1)) if match else 0


def _listed_count(output: str) -> int:
    """Сколько записей вывел список: строки без заголовка и без пометок.

    Заголовок вывода называет счётчик («Нашлось файлов: N»), пометки в
    квадратных скобках говорят про обрезку и просмотр, а не про записи.
    """
    rows = 0
    for line in str(output or "").splitlines()[1:]:
        item = line.strip()
        if item and not item.startswith("["):
            rows += 1
    return rows


def _shown_count(counts: str, output: str) -> str:
    """Сколько записей список показал: «показано 246 из 246».

    Список остаётся в выводе инструмента, а область показа называет только
    числа: сколько нашлось и сколько показано. Числа есть у вывода со
    счётчиком «нашлось»: у чтения файла такого счётчика нет, поэтому
    «показано» там молчит. Сам вывод уже назвал числа («показано 300
    файлов из 500») — берём его формулировку.
    """
    found = _found_number(counts)
    listed = _listed_count(output)
    if not listed or not found:
        return ""
    if "показано" in counts:
        return ""
    return f"показано {listed} из {found}"


def _args_summary(args: dict[str, Any]) -> str:
    """Аргументы вызова короткой строкой: шаблон, путь, предел."""
    clean = {
        str(key): str(value)
        for key, value in (args or {}).items()
        if key != "chat_id" and str(value or "").strip()
    }
    keys = [key for key in SCOPE_ARG_ORDER if key in clean]
    keys += sorted(key for key in clean if key not in keys)
    parts: list[str] = []
    for key in keys:
        value = clean[key]
        if len(value) > SCOPE_ARG_LIMIT:
            value = value[:SCOPE_ARG_LIMIT].rstrip() + "…"
        parts.append(f"{key}={value}")
    return ", ".join(parts)[:SCOPE_LIMIT]


def _output_names(args: dict[str, Any], output: str) -> list[str]:
    """Имена файлов из вывода и аргументов: каждое по одному разу."""
    names: list[str] = []
    for item in evidence.file_names(output):
        if item not in names:
            names.append(item)
    # Путь из аргументов называет файл и тогда, когда вывод имён не даёт.
    for key in ("path", "file", "name"):
        value = str(args.get(key) or "").strip()
        found = evidence.file_names(value)
        if found and found[0] not in names:
            names.insert(0, found[0])
    return names


def _clip_scope(scope: str) -> str:
    """Область показа не длиннее предела: строка читается с экрана."""
    value = str(scope or "")
    if len(value) <= SCOPE_LIMIT:
        return value
    return value[:SCOPE_LIMIT].rstrip() + "…"


def _stub_output(text: str) -> bool:
    """Ответ-заглушка повтора вызова: в журнал фактов хода он не идёт."""
    value = str(text or "")
    return value.startswith("[повтор хода]") or value.startswith("[уже пробовали]")


def _merge_scope(previous: str, scope: str) -> str:
    """Области показа одного инструмента за ход: первая не теряется."""
    fresh = str(scope or "")
    if not fresh:
        return str(previous or "")
    known = str(previous or "").split(" | ") if previous else []
    if fresh in known:
        return str(previous or "")
    return " | ".join(known + [fresh])


def _evidence_scope(name: str, arguments: dict[str, Any] | None,
                    output: str = "") -> str:
    """Короткая область показа вызова для строки «Что проверено».

    Служебный chat_id из области показа убираем: он ничего не объясняет.
    Область показа — имя инструмента, его аргументы и точные счётчики
    вывода. Длинных списков в ней нет: пятьдесят путей glob и документов
    поиска делают строку «Что проверено» нечитаемой. Список остаётся в
    самом выводе инструмента, а журнал хода называет числа из него.
    """
    args = {key: value for key, value in (arguments or {}).items()
            if key != "chat_id"}
    if name == "mail_check":
        folder = str(args.get("folder") or "inbox").strip().lower()
        label = "Отправленные" if folder == "sent" else "Входящие"
        parts = [label]
        if args.get("since"):
            parts.append(f"с {args['since']}")
        if args.get("before"):
            parts.append(f"по {args['before']}")
        if args.get("limit"):
            parts.append(f"предел {args['limit']}")
        return ", ".join(parts)
    if name == "mail_send":
        parts = [str(args.get("to") or "адрес не назван")]
        if args.get("cc"):
            parts.append(f"копия {args['cc']}")
        return ", ".join(parts)
    if name == "rostender_tender_card":
        number = str(args.get("number") or "").strip()
        return f"№{number}" if number else "карточка закупки без номера"
    if name == "rostender_search":
        # Поиск называет номер, только когда искали по номеру: область
        # показа по словесному запросу номер закупки не подтверждает.
        query = str(args.get("query") or "").strip()
        if query and query.isdigit():
            return f"№{query}"
        template = str(args.get("template_id") or "").strip()
        if template:
            return f"поиск по шаблону {template}"
        return f"поиск: {query}" if query else "поиск закупок"
    if name in FILE_SCOPE_TOOLS:
        return _file_scope(name, args, str(output or ""))
    return _args_summary(args) or "без параметров"


def _file_scope(name: str, args: dict[str, Any], output: str) -> str:
    """Область показа вывода инструмента: имя, аргументы и счётчики.

    Список файлов, строк и документов в область показа не идёт: показано
    только то, сколько записей вывел инструмент. Отчёт о прочтении — само
    исключение: он ведёт запись каждого проглоченного файла и потому
    называет их имена, список внутри него ограничен самим отчётом
    (ingest_report.FILE_LIST_LIMIT).
    """
    counts = _output_counts(output)
    pieces: list[str] = [_args_summary(args)]
    if name in ("ingest_report", "kb_ingest_folder"):
        names = _output_names(args, output)
        pieces = [counts or "без счётчиков в выводе"]
        shown = ", ".join(names[:FILE_SCOPE_NAMES])
        if shown:
            pieces.append(f"файлы отчёта: {shown}")
        elif counts:
            pieces.append("файлов в выводе не названо")
        if len(names) > FILE_SCOPE_NAMES:
            pieces.append(f"имён показано {FILE_SCOPE_NAMES} из {len(names)}")
        return _clip_scope(f"{name} ({', '.join(pieces)})")
    if counts:
        pieces.append(counts)
    shown = _shown_count(counts, output)
    if shown:
        pieces.append(shown)
    if len(pieces) == 1:
        pieces.append("без счётчиков в выводе")
    return _clip_scope(f"{name} ({', '.join(pieces)})")


def _error_scope(output: str) -> str:
    """Короткая причина упавшего вызова для журнала фактов хода.

    Пометка повтора упавшего вызова («[уже пробовали] …») служебная: после
    неё идёт причина ошибки, и в область показа попадает она. Журнал
    помнит попытку, но область показа с ошибкой факт не подтверждает.
    """
    reason = " ".join(str(output or "").split())
    if reason.startswith("["):
        close = reason.find("]")
        if 0 < close < len(reason) - 1:
            reason = reason[close + 1:].lstrip(" ,:") or reason
    if not reason:
        reason = "без пояснения"
    if len(reason) > ERROR_SCOPE_LIMIT:
        reason = reason[:ERROR_SCOPE_LIMIT].rstrip() + "…"
    return f"{evidence.ERROR_SCOPE_PREFIX} {reason}"


def _call_key(name: str, arguments: dict[str, Any]) -> str:
    """Ключ вызова: имя инструмента и аргументы в устойчивом JSON.

    Порядок ключей в аргументах не важен, поэтому повтор с тем же смыслом
    получает тот же ключ.
    """
    return f"{name}|{json.dumps(arguments or {}, ensure_ascii=False, sort_keys=True)}"


class AgentSession:
    """Один оборот диалога: история, шаги, ожидание подтверждения."""

    def __init__(self, chat_id: int, emit) -> None:
        self.chat_id = chat_id
        self.emit = emit
        self.stop = stop_event(chat_id)
        self.messages: list[dict[str, Any]] = []
        self.steps = 0
        self.chat: dict[str, Any] = {}
        self.waiting: dict[str, Any] | None = None
        self.last_usage: dict[str, int] = {}
        # Упавшие вызовы этого хода: ключ «инструмент|аргументы» — текст ошибки.
        self.failed_calls: dict[str, str] = {}
        # Успешные вызовы этого хода: тот же вызов второй раз отдаёт ссылку
        # на прошлый результат, а не тащит документ заново.
        self.turn_cache: dict[str, int] = {}
        # Группы инструментов, уже открытые в этом чате: использованная
        # группа остаётся видимой до конца чата.
        self.tool_groups: set[str] = set()
        # Последний текст пользователя: по нему определяем тему запроса.
        self.last_user_text: str = ""
        # Вложения этого сообщения: имена файлов из run(). По ним выбираем
        # глубину размышлений, вложение значит разбор документа.
        self.turn_attachments: list[str] | None = None
        # Сообщение человека уже сохранено в начале хода (run): load не дублирует.
        self._user_saved: bool = False
        # Отправка почты в этом ходе уже подтверждена инструментом.
        self._mail_sent: bool = False
        self._mail_reminded: bool = False
        # Ящик в этом ходе уже прочитан инструментом: данные для ответа есть.
        self._mail_checked: bool = False
        self._mailbox_reminded: bool = False
        # Инструменты хода: только ядро и группы по теме.
        self._allowed_tools: list[str] | None = None
        # Схемы устарели: в ходе открылась новая группа инструментов.
        self._schemas_stale = False
        # Журнал фактов этого хода: инструмент (успех) -> область показа.
        # Часы хода лежат в нём под ключом evidence.CLOCK_KEY.
        self.evidence: dict[str, str] = {}
        # Полный вывод успешных вызовов хода: инструмент -> вывод. Нужен
        # шлюзу для зеркальной проверки почты: ответ сверяем с данными
        # вывода mail_check, а область показывает только папку и предел.
        self.outputs: dict[str, str] = {}
        # Сколько раз шлюз реальности возвращал модель в этот же ход.
        self._evidence_rounds = 0
        # Событие о глубине этого хода уже ушло: одно на ход, не на шаг.
        self._depth_sent: bool = False

    def send(self, event: dict[str, Any]) -> None:
        self.emit(event)

    def load(self, user_text: str, prepared: attachments.Prepared | None = None) -> None:
        self.chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (self.chat_id,))
        if self.chat is None:
            raise errors.TarsError("Чат не найден.", step="чат")
        # В базу и на экран — только слова человека. Служебные пометки
        # (выжимки, пути, уточнение ИНН) живут только в контексте хода.
        raw_user_text = user_text
        # Тема запроса для групп инструментов: последняя реплика человека.
        self.last_user_text = user_text
        learned = memory.parse_learn(user_text)
        if learned:
            memory.learn_rule(learned, source="chat")
            self.send({"type": "rule", "text": learned})
        # ИНН из сообщения виден модели сразу; в карточку ничего не пишем.
        inn = memory.extract_inn(user_text)
        if inn:
            user_text = f"{user_text}\nУточнение из сообщения: ИНН {inn}."
        # Молчаливое вложение: файл прикреплён, а пояснения нет. Без
        # инструкции модель не знает, что делать с файлом, и отвечает
        # общими словами вместо разбора содержимого.
        if (prepared is not None and prepared.names
                and len(str(user_text or "").strip()) < 15):
            user_text = (
                f"{user_text}\n\n[Инструкция: пользователь прикрепил файл "
                "без подробного пояснения. Прочитай его, кратко и понятно "
                "объясни человеческим языком, что внутри (суть, суммы, "
                "сроки, реквизиты), и предложи 2-3 конкретных действия, "
                "что можно сделать дальше.]"
            )
        content = prepared.text(user_text) if prepared is not None else user_text
        # Фрагменты документов из базы знаний: агент отвечает по ним, а не
        # по памяти. Хук тихий, сбой поиска ход не ломает.
        note = knowledge_note(user_text, has_files=prepared is not None)
        if note:
            content = f"{note}\n\n{content}"
        # Группы инструментов из прошлой переписки этого чата: «липкие»
        # группы живут до конца чата, а не до конца хода.
        self._remember_history_groups()
        # Сессия сжимается сама: идёт до чтения истории, поэтому модель видит
        # сводку и свежие сообщения, а не весь чат.
        self._auto_compact()
        parts: Any = content
        if prepared is not None and prepared.images:
            parts = [{"type": "text", "text": content}] + prepared.image_parts()
        self.messages = self._history() + [{"role": "user", "content": parts}]
        if not self._user_saved:
            self._save_message(
                "user", raw_user_text, attachments=prepared.names if prepared else None
            )
            self._user_saved = True

    def _remember_history_groups(self) -> None:
        """Открытые группы инструментов из истории чата.

        Инструмент, уже использованный в этом чате, открывает свою группу:
        следующая просьба по той же теме не останется без нужных инструментов.
        """
        try:
            rows = db.fetch_all(
                "SELECT DISTINCT tool_name FROM messages "
                "WHERE chat_id = ? AND role = 'tool'",
                (self.chat_id,),
            )
        except Exception:  # noqa: BLE001 - история не должна ломать ход
            return
        for row in rows:
            group = tools.group_for_tool(str(row.get("tool_name") or ""))
            if group:
                self.tool_groups.add(group)

    def _topic_hint(self) -> str:
        """Тема запроса: последний текст пользователя."""
        return str(self.last_user_text or "")

    def _sticky_tool_names(self) -> list[str]:
        """Имена инструментов «липких» групп этого чата."""
        if not self.tool_groups:
            return []
        names: list[str] = []
        for tool in tools.REGISTRY.list():
            if tools.group_for_tool(tool.name) in self.tool_groups:
                names.append(tool.name)
        return names

    def _note_tool_use(self, name: str) -> None:
        """Запоминает группу инструмента и помечает схемы устаревшими."""
        group = tools.group_for_tool(name)
        if not group or group in self.tool_groups:
            return
        self.tool_groups.add(group)
        self._schemas_stale = True

    def _tool_schemas(self, allowed: list[str] | None = None) -> list[dict[str, Any]]:
        """Схемы инструментов хода: ядро плюс группы по теме и «липкие» группы.

        Любой сбой в определении групп отдаёт полный набор: агент без
        инструментов бесполезен, а лишние схемы только шумят.
        """
        if allowed:
            keep = {str(name) for name in allowed}
            return [
                item for item in tools.REGISTRY.schemas_for(
                    self._topic_hint(), self._sticky_tool_names()
                )
                if item["function"]["name"] in keep
            ]
        return tools.REGISTRY.schemas_for(
            self._topic_hint(), self._sticky_tool_names()
        )

    def _safe_schemas(self, allowed: list[str] | None = None) -> list[dict[str, Any]]:
        """Схемы с предохранителем: при сбое групп отдаём все инструменты."""
        try:
            return self._tool_schemas(allowed)
        except Exception as exc:  # noqa: BLE001 - агент не должен ослепнуть
            errors.log_error(exc, "группы инструментов")
            return tools.REGISTRY.schemas(allowed)

    def _set_agent(self, agent_id: int) -> None:
        db.execute("UPDATE chats SET agent_id = ? WHERE id = ?", (agent_id, self.chat_id))

    def _auto_compact(self) -> None:
        """Сжатие сессии перед ходом: порог контекста, сводка, заметка в чат.

        Сжатие идёт до чтения истории, поэтому модель сразу получает сводку и
        свежие сообщения. Сбой сводки ход не ломает: программа отвечает как
        обычно, только без сжатия.
        """
        # Импорт здесь: routes_chats тянет за собой fastapi-роутер, а ядро
        # агента должно работать и без сервера (тесты, прямой вызов).
        from .server.routes_chats import maybe_auto_compact

        try:
            result = maybe_auto_compact(self.chat_id)
        except Exception:  # noqa: BLE001 - сжатие не должно ломать ход
            return
        if not result:
            return
        before = int(result.get("before") or 0)
        after = int(result.get("after") or 0)
        self._save_message(
            "assistant",
            f"Сессия сжата сама: было {before} сообщений, стало {after}.",
            steps={"auto_compact": True},
        )
        self.send(
            {
                "type": "compact",
                "before": before,
                "after": after,
                "text": f"Сессия сжата сама: было {before}, стало {after}.",
            }
        )

    def send_usage(self) -> None:
        """Отдаёт клиенту токены хода перед «done»: индикатор обновляется сразу."""
        if not self.last_usage:
            return
        model = self.chat.get("model_id") or providers.current_model_id()
        turn = usage.turn_cost(model, self.last_usage)
        self.send(
            {
                "type": "usage",
                "prompt": self.last_usage.get("prompt") or 0,
                "completion": self.last_usage.get("completion") or 0,
                "reasoning": self.last_usage.get("reasoning") or 0,
                "total": self.last_usage.get("total") or 0,
                "cost": turn["cost"],
                "cost_text": turn["cost_text"],
            }
        )

    def _row_to_message(self, row: dict[str, Any]) -> dict[str, Any] | None:
        """Одна строка базы -> сообщение для модели. Роли, кроме user, assistant и
        tool (например, «system»), в запрос не идут. Длинный вывод инструмента
        и реплики сокращаем: полный документ модель читает инструментом заново,
        иначе контекст раздувается и модель путается."""
        if row["role"] == "assistant" and row.get("content"):
            return {
                "role": "assistant",
                "content": _clip(row["content"], MESSAGE_HISTORY_LIMIT, "реплика"),
            }
        if row["role"] == "user":
            return {
                "role": "user",
                "content": _clip(row["content"] or "", MESSAGE_HISTORY_LIMIT,
                                 "реплика"),
            }
        if row["role"] == "tool":
            return {
                "role": "user",
                "content": f"Результат инструмента "
                f"{row.get('tool_name')}: "
                f"{_clip(row.get('tool_result') or '', TOOL_HISTORY_LIMIT,
                         'вывод инструмента')}",
            }
        return None

    def _pinned_summary(self) -> dict[str, Any] | None:
        """Сводка сжатия сессии: единственная строка, которая не стареет."""
        row = db.fetch_one(
            "SELECT role, content, tool_name, tool_args, tool_result FROM messages "
            "WHERE chat_id = ? AND content LIKE 'Сжатие сессии%' "
            "ORDER BY id DESC LIMIT 1",
            (self.chat_id,),
        )
        if row is None:
            return None
        return self._row_to_message(row)

    def _history(self) -> list[dict[str, Any]]:
        """История чата для модели: всё, что влезает в окно модели.

        Берём последние сообщения, пока хватает бюджета окна: сессия живёт
        на всё контекстное окно, как в opencode. Сжатие заменяет старое
        сводкой только у 95% окна.
        """
        rows = db.fetch_all(
            "SELECT role, content, tool_name, tool_args, tool_result FROM messages "
            "WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (self.chat_id, HISTORY_ROW_LIMIT),
        )
        model_id = self.chat.get("model_id") or providers.current_model_id()
        budget = int(usage.context_limit(model_id) * HISTORY_WINDOW_SHARE)
        picked: list[dict[str, Any]] = []
        used = 0
        for row in rows:
            message = self._row_to_message(row)
            if message is None:
                continue
            cost = memory.estimate_tokens(str(message.get("content") or ""))
            if picked and used + cost > budget:
                break
            picked.append(message)
            used += cost
        picked.reverse()
        summary = self._pinned_summary()
        if summary is not None:
            # Сводка идёт первой и ровно один раз: копию из хвоста убираем.
            picked = [item for item in picked if item != summary]
            picked.insert(0, summary)
        return picked

    def _save_message(
        self,
        role: str,
        content: str | None,
        tool_name: str | None = None,
        tool_args: dict[str, Any] | None = None,
        tool_result: str | None = None,
        steps: dict[str, Any] | None = None,
        attachments: list[str] | None = None,
        reasoning: str | None = None,
    ) -> None:
        db.execute(
            "INSERT INTO messages (chat_id, role, content, reasoning, tool_name, "
            "tool_args, tool_result, steps, attachments) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                self.chat_id,
                role,
                content,
                reasoning or None,
                tool_name,
                db.dumps(tool_args) if tool_args is not None else None,
                tool_result,
                db.dumps(steps) if steps is not None else None,
                db.dumps(attachments) if attachments else None,
            ),
        )
        db.execute(
            "UPDATE chats SET updated_at = datetime('now') WHERE id = ?", (self.chat_id,)
        )

    def _auto_attach_org(self, user_text: str, prepared: Any) -> None:
        """Явная просьба «прикрепи в организацию» исполняется программой.

        Модель на такие просьбы уверенно выдумывала успех без вызова
        инструмента. Здесь копирование делает код, а пометка модели
        честно называет уже сделанный факт и путь файла.
        """
        lowered = str(user_text or "").lower()
        if "прикреп" not in lowered or "организац" not in lowered:
            return
        from . import orgcard

        folder = config.DATA_DIR / "uploads" / str(self.chat_id)
        for name in prepared.names or []:
            source = folder / name
            if not source.exists():
                continue
            try:
                result = orgcard.tool_attach_file({"path": str(source)})
            except Exception as exc:  # noqa: BLE001 - пометка честнее тихого сбоя
                errors.log_error(exc, f"прикрепление в организацию {name}")
                prepared.notes.append(
                    f"Вложение: файл {name} в документы организации "
                    f"не прикреплён: {exc}"
                )
                continue
            prepared.notes.append(
                f"Вложение: файл {name} уже прикреплён в документы "
                f"организации программой: {result}"
            )
            self.send({
                "type": "rule",
                "text": f"Прикрепил в документы организации: {name}",
            })

    def run(self, user_text: str, files: Any = None) -> None:
        # Сообщение человека в базу сразу, до подготовки вложений: подготовка
        # скана занимает минуты, и без этого уход с экрана возвращал пустой
        # чат без следа отправленного сообщения.
        self._user_saved = False
        self._mail_sent = False
        self._mail_reminded = False
        self._mail_checked = False
        self._mailbox_reminded = False
        self.evidence = {evidence.CLOCK_KEY: clock.msk_str()}
        self.outputs = {}
        self._evidence_rounds = 0
        self._depth_sent = False
        if db.fetch_one("SELECT id FROM chats WHERE id = ?", (self.chat_id,)) is None:
            raise errors.TarsError("Чат не найден.", step="чат")
        names = None
        if isinstance(files, (str, Path)):
            names = [Path(files).name]
        elif files:
            names = [Path(str(item)).name for item in files if str(item or "").strip()] or None
        self.turn_attachments = names
        self._save_message("user", user_text, attachments=names)
        self._user_saved = True
        if files:
            # Подготовка скана занимает минуты и раньше экран молчал:
            # ни шагов, ни текста. Живая строка до и после подготовки.
            self.send({"type": "rule", "text": "Читаю вложения, подождите немного…"})
        prepared = attachments.prepare(self.chat_id, files)
        if files:
            self.send({"type": "rule", "text": "Вложения прочитаны, работаю с документом…"})
            self._auto_attach_org(user_text, prepared)
        # Новый ход: прошлые вызовы больше не помним.
        self.failed_calls = {}
        self.turn_cache = {}
        self.load(user_text, prepared)
        self._loop()

    def answer(self, value: str) -> None:
        """Продолжает ход после ответа пользователя: текст ответа или ключ."""
        waiting = self.waiting
        if waiting is None:
            self.send({"type": "error", "message": "Нечего отвечать: агент ничего не спрашивал."})
            self.send({"type": "done"})
            return
        self.waiting = None
        text = str(value or "")
        if not text:
            self.send({"type": "error", "message": "Пустой ответ. Напишите текст ответа или вставьте ключ."})
            self.send({"type": "done"})
            return
        if waiting.get("kind") == "secret":
            name = str(waiting.get("secret") or "")
            secrets.set_value(name, text)
            # В сообщение и историю уходит только маска: значение ключа
            # не печатаем и не логируем.
            reply = f"Ключ {name} установлен ({secrets.mask(text)})."
        else:
            reply = f"Ответ пользователя: {text}"
        self.messages.append(
            {
                "role": "tool",
                "tool_call_id": waiting["id"],
                "name": waiting["name"],
                "content": reply,
            }
        )
        self._save_message("tool", reply, waiting["name"], waiting["args"], reply)
        self._loop()

    def _image_turn(self, model: str, mode: str) -> None:
        """Ход на модели картинок: сразу генерация, а не текстовый вызов.

        Модель с выходом image не отвечает текстом и не зовёт инструменты,
        поэтому обычный цикл заканчивался пустым сообщением.
        """
        from . import imagegen

        self.steps += 1
        self.send({"type": "step", "step": self.steps, "mode": mode})
        try:
            item = imagegen.generate(
                self.last_user_text, model=model, chat_id=self.chat_id
            )
        except errors.TarsError as exc:
            message = errors.handle(exc, "картинка")
            self.send({"type": "error", "message": message})
            self.send({"type": "done"})
            return
        text = str(item.get("message") or "Картинка готова.")
        self._save_message("assistant", text, steps={"step": self.steps})
        self.send({"type": "message", "role": "assistant", "content": text})
        self.send({"type": "done"})

    def _loop(self) -> None:
        provider = providers.active_provider()
        if provider is None:
            self.send(
                {
                    "type": "error",
                    "message": "Провайдер модели не настроен. Откройте Настройки.",
                }
            )
            self.send({"type": "done"})
            return
        model = self.chat.get("model_id") or providers.current_model_id()
        mode = self.chat.get("mode") or "do"
        saved_depth = self.chat.get("depth") or "fast"
        # Глубина этого хода. «auto» в настройках чата отдаёт выбор программе:
        # сначала правила, для неясного сообщения — маленькая модель-
        # классификатор. «fast» и «deep» ставит человек, их не трогаем.
        # Событие уходит один раз на ход, до шагов: интерфейс показывает
        # выбранную глубину и причину.
        depth, depth_reason = depth_pick.resolve_turn_depth(
            saved_depth,
            self.last_user_text,
            attachments=self.turn_attachments,
        )
        if not self._depth_sent:
            # Одно событие на ход. Продолжение после вопроса инструмента
            # (answer) снова зовёт _loop, но второй раз глубину не показываем.
            self._depth_sent = True
            self.send(depth_pick.event_payload(
                depth, depth_reason, auto=saved_depth == "auto"
            ))
        from . import imagegen as _imagegen

        if model in _imagegen.image_models():
            self._image_turn(model, mode)
            return
        allowed = None
        self._allowed_tools = allowed
        # Не все инструменты сразу: ядро плюс группы по теме запроса и группы,
        # уже открытые в этом чате.
        schemas = self._safe_schemas(allowed)
        effort = "high" if depth == "deep" else "none"
        # Файлы этого чата по имени: иначе модель не знает, какой файл
        # переделать по просьбе «поправь письмо».
        from . import artifacts as _artifacts

        names = [
            str(item.get("file_name") or item.get("title") or "")
            for item in _artifacts.list_items(chat_id=self.chat_id, limit=8)
        ]
        files_line = ""
        if names:
            files_line = (
                "Файлы этого чата (последние): "
                + ", ".join(f"«{name}»" for name in names if name)
                + ". Чтобы переделать файл, назови его имя и вызови "
                "doc_regenerate: он обновит тот же файл."
            )
        system = memory.build_system_prompt(None, mode, extra=files_line)
        # Строку часов добавляет _live_system на каждом шаге: часы хода
        # должны быть свежими, иначе отсчёт дедлайна идёт от старого времени.
        self._agent_turns(provider, model, mode, schemas, effort, system)

    def _live_system(self, system: str) -> str:
        """Промпт хода со свежей строкой часов."""
        return f"{system}\n\n{_now_line()}"

    def _todo_left(self) -> list[str]:
        """Незакрытые пункты списка задач чата.

        По ним решаем, продолжать ли ход после мягкого предела: план ещё не
        доведён до конца. Сбой базы отдаёт пустой список, ход не ломается.
        """
        try:
            rows = db.fetch_all(
                "SELECT text FROM chat_todos WHERE chat_id = ? AND done = 0 "
                "ORDER BY position, id",
                (self.chat_id,),
            )
        except Exception:  # noqa: BLE001 - список задач не должен ломать ход
            return []
        return [
            str(row.get("text") or "").strip()
            for row in rows
            if str(row.get("text") or "").strip()
        ]

    def _continue_note(self, items: list[str]) -> str:
        """Пометка в чат: ход идёт дальше по плану, а не по просьбе человека."""
        shown = items[:3]
        text = "; ".join(shown)
        if len(items) > len(shown):
            text += f" и ещё {len(items) - len(shown)}"
        return f"Продолжаю по плану. Осталось: {len(items)} — {text}"

    def _left_text(self) -> str:
        """Остаток по списку задач для отчёта: пункты или «нет»."""
        left = self._todo_left()
        if not left:
            return "нет"
        return "; ".join(left[:5])

    def _chat_step(self, provider, model, request, schemas, effort):
        """Один шаг диалога с моделью. None — ход стоит: модель подменили.

        Платформа может ответить не той моделью, которую человек выбрал в
        тулбаре. Тогда программа повторяет вызов один раз на запрошенной
        модели (разовый сбой площадки — не подмена), и если платформа снова
        подменяет — кладёт причину в чат и останавливает ход. Молча принимать
        подмену нельзя: выбор человека сильнее, и продолжать на подмене
        нельзя ни при каких словах. Дальше работа идёт только после того,
        как человек выберет модель заново.
        """
        def call():
            return providers.chat(
                provider,
                model,
                request,
                tools=schemas or None,
                reasoning_effort=effort,
                stream=True,
                on_event=self.send,
                stop=self.stop,
            )

        result = call()
        if not getattr(result, "backup_note", ""):
            return result
        # Подмена: один повтор на запрошенной модели, других вызовов нет.
        retry = call()
        if not getattr(retry, "backup_note", ""):
            # Повтор ответил запрошенной моделью: подмена была разовой.
            return retry
        note = self._substitution_note(model, retry)
        self._save_message("chat", note)
        self.send({"type": "message", "role": "assistant", "content": note})
        self.send({"type": "done"})
        return None

    def _substitution_note(self, model: str, result) -> str:
        """Текст остановки из-за подмены модели: продолжения на подмене нет."""
        returned = str(getattr(result, "returned_model", "") or "").strip() or "другой"
        return SUBSTITUTION_STOP.format(requested=model, returned=returned)

    def _agent_turns(self, provider, model, mode, schemas, effort, system) -> None:
        soft = config.AGENT_MAX_STEPS
        hard = soft * AGENT_HARD_TURNS
        while True:
            if self.stop.is_set():
                self._stop_finish()
                return
            self.steps += 1
            self.send({"type": "step", "step": self.steps, "mode": mode})
            # Жёсткий потолок: дальше деньги сгорают зря, ход встаёт с отчётом.
            if self.steps >= hard:
                self._wrap_up(provider, model, system)
                return
            # Граница мягкого предела. Список задач не закрыт — ход продолжается
            # сам, отметкой в чате. Список пуст или всё закрыто — отчёт и стоп.
            if self.steps >= soft and self.steps % soft == 0:
                left = self._todo_left()
                if left and self.steps < hard:
                    note = self._continue_note(left)
                    # Роль «chat» держит заметку вне истории модели: её видит
                    # человек, а не модель.
                    self._save_message("chat", note)
                    self.send(
                        {"type": "message", "role": "assistant", "content": note}
                    )
                    continue
                self._wrap_up(provider, model, system)
                return
            # В ходе могла открыться новая группа инструментов: схему
            # обновляем, иначе модель не увидит «соседа» по группе.
            if self._schemas_stale:
                schemas = self._safe_schemas(self._allowed_tools)
                self._schemas_stale = False
            request = [{"role": "system", "content": self._live_system(system)}] + self.messages
            try:
                result = self._chat_step(provider, model, request, schemas,
                                         effort)
                if result is None:
                    # Платформа подменила модель: причина ушла в чат, ход стоит.
                    return
                # Токены хода: пишем в базу, чтобы индикатор пережил уход с экрана.
                if result.usage:
                    self.last_usage = dict(result.usage)
                    usage.record(self.chat_id, result.usage, model)
            except errors.TarsError as exc:
                message = errors.handle(exc, f"шаг {self.steps}")
                self.send({"type": "error", "message": message})
                self.send({"type": "done"})
                return
            calls = [
                {"id": call.id, "name": call.name, "arguments": call.arguments}
                for call in result.tool_calls
            ]
            if self.stop.is_set() or result.finish_reason == "stopped":
                self._stop_finish()
                return
            fallback_text = result.text
            if not calls:
                calls = [
                    {"id": f"fallback_{self.steps}_{index}", **item}
                    for index, item in enumerate(toolcalls.extract_json_calls(result.text))
                ]
                if calls:
                    fallback_text = toolcalls.strip_json_calls(result.text)
            self.messages.append(
                {
                    "role": "assistant",
                    "content": fallback_text or "",
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": json.dumps(
                                    call.get("arguments") or {}, ensure_ascii=False
                                ),
                            },
                        }
                        for call in calls
                    ]
                    or None,
                }
            )
            if result.reasoning:
                self.send({"type": "reasoning_full", "text": result.reasoning})
            if calls:
                for call in calls:
                    args = call.get("arguments") or {}
                    # Повтор упавшего вызова: тем же инструментом и теми же
                    # аргументами второй раз не идём — отдаём прошлый ответ
                    # ошибки с пометкой, чтобы модель пошла дальше.
                    previous = self.failed_calls.get(_call_key(call["name"], args))
                    if previous is not None:
                        tool_result = tools.ToolResult(
                            name=call["name"],
                            status="error",
                            output=f"[уже пробовали] {previous}",
                        )
                        self._record_tool(call, tool_result)
                        if self.stop.is_set():
                            self._stop_finish()
                            return
                        continue
                    tool_args = dict(args)
                    # Номер чата знает только программа: модель его не видит
                    # и может прислать любой. Всегда ставим настоящий.
                    tool_args["chat_id"] = self.chat_id
                    call_key = _call_key(call["name"], tool_args)
                    # Тот же вызов второй раз в этом ходе: отдаём ссылку на
                    # прошлый результат. Документ не читаем по кругу.
                    seen_size = self.turn_cache.get(call_key)
                    if seen_size is not None:
                        tool_result = tools.ToolResult(
                            name=call["name"],
                            status="ok",
                            output=f"[повтор хода] Инструмент «{call['name']}» "
                            f"с такими же данными уже вызывали в этом ходе: "
                            f"результат {seen_size} знаков выше. Повторный "
                            "вызов не нужен, а полученные данные используйте "
                            "и пересказывайте в ответе.",
                        )
                        self.send({
                            "type": "tool",
                            "name": call["name"],
                            "args": call.get("arguments") or {},
                            "status": tool_result.status,
                            "output": tool_result.output,
                            "question": tool_result.question,
                        })
                        self._record_tool(call, tool_result)
                        if self.stop.is_set():
                            self._stop_finish()
                            return
                        continue
                    tool_result = tools.REGISTRY.execute(
                        call["name"], tool_args, mode=mode
                    )
                    self._note_tool_use(call["name"])
                    if tool_result.status == "ok":
                        self.turn_cache[call_key] = len(tool_result.output or "")
                    self.send(
                        {
                            "type": "tool",
                            "name": call["name"],
                            "args": call.get("arguments") or {},
                            "status": tool_result.status,
                            "output": tool_result.output,
                            "question": tool_result.question,
                        }
                    )
                    if tool_result.status in ("pending_question", "pending_secret"):
                        # Инструмент спрашивает пользователя: вопрос с кнопками
                        # или ключ. Ход ждёт ответа и продолжается с этого места.
                        kind = ("question"
                                if tool_result.status == "pending_question"
                                else "secret")
                        self.waiting = {
                            "id": call["id"],
                            "name": call["name"],
                            "args": call.get("arguments") or {},
                            "kind": kind,
                            "question": tool_result.question,
                            "options": list(tool_result.options or []),
                            "secret": tool_result.secret,
                        }
                        self._save_message(
                            "assistant", fallback_text, call["name"],
                            call.get("arguments"), steps={"step": self.steps},
                        )
                        self.send({"type": kind, **self.waiting})
                        self.send({"type": "waiting"})
                        return
                    self._record_tool(call, tool_result)
                    self._show_embedded_images(call, tool_result)
                    if self.stop.is_set():
                        self._stop_finish()
                        return
                continue
            # Финальный ответ идёт человеку дословно: ни напоминание про
            # mail_send, ни шлюз фактов его не подменяют. В пересказе
            # входящих писем встречаются слова про отправку и тестовые
            # адреса, поэтому такие остановки только затирали живой ответ
            # шаблоном отказа.
            # Ответ утверждает содержимое ящика, а mail_check в этом ходе
            # не вызывали: утверждать нечего, данных от инструмента нет.
            # «Писем нет» без чтения ящика выглядит как факт, хотя это
            # догадка по памяти прошлого хода.
            if (
                not self._mail_checked
                and not self._mailbox_reminded
                and _claims_mailbox(fallback_text)
            ):
                self._mailbox_reminded = True
                self.messages.append({
                    "role": "user",
                    "content": (
                        "Стоп: в этом ходе ты не вызывал mail_check, поэтому "
                        "данных о содержимом почты у тебя нет. Не пиши, "
                        "сколько писем в ящике, и что в нём писем нет. "
                        "Сейчас вызови mail_check (нужную папку задавай "
                        "folder=\"sent\", период — since и before в формате "
                        "ГГГГ-ММ-ДД) и отвечай только по его выводу: папку, "
                        "период и количество писем называй дословно. "
                        "Инструмент вернул ошибку или неполный список: "
                        "сообщи это и его причину, а не «писем нет»."
                    ),
                })
                continue
            text = fallback_text.strip()
            self._save_message("assistant", text, steps={"step": self.steps},
                               reasoning=result.reasoning or None)
            self.send({"type": "message", "role": "assistant", "content": text,
                       "reasoning": result.reasoning})
            self.send_usage()
            self.send({"type": "done"})
            return

    def _evidence_ledger(self) -> dict[str, Any]:
        """Журнал фактов для шлюза: область показа плюс вывод вызова.

        Область показывает аргументы вызова и счётчики, поэтому ею
        шлюз и проверяет покрытие утверждений. Полный вывод кладём
        рядом: зеркальная проверка почты сверяет ответ с данными
        вывода mail_check, а в область показа эти данные не входят.
        """
        ledger: dict[str, Any] = {}
        for name in self.evidence:
            output = self.outputs.get(name)
            if output:
                ledger[name] = {"scope": self.evidence[name],
                                "output": output}
            else:
                ledger[name] = self.evidence[name]
        return ledger

    def _evidence_stop(self, claims, last: bool = False) -> str:
        """Приказ модели: вызвать инструмент или отказаться от факта.

        Формулировки идут стилем прежних «Стоп»: назван инструмент, назван
        повод, назван выход. На последнем круге добавляем прямой приказ
        отвечать «не проверено: <причина>» там, где инструмента нет.
        """
        lines = [
            "Стоп: часть утверждений не подтверждена инструментами в этом "
            "ходе. Факты из головы в ответ не идут.",
        ]
        for number, claim in enumerate(claims, start=1):
            lines.append(f"{number}) {claim.message_for_model}")
        lines.append(
            "Вызови названный инструмент сейчас и отвечай только по его "
            "выводу."
        )
        if last:
            lines.append(
                "Если проверить инструментом в этом ходе не получается, "
                "честно напиши «не проверено: <причина>» для каждого "
                "неподтверждённого утверждения и назови причину из ответа "
                "инструмента. Выдуманные числа, даты, адреса и статусы не "
                "пиши."
            )
        return "\n".join(lines)

    def _evidence_admit(self, claims) -> str:
        """Строка-признание: часть фактов ответа осталась без проверки."""
        fragments = "; ".join(claim.fragment for claim in claims)
        return (
            "Часть утверждений не подтверждена инструментами в этом ходе: "
            f"{fragments}.\n\n"
        )

    def _wrap_up(self, provider, model, system) -> None:
        """Потолок шагов: один запрос без инструментов за коротким отчётом.

        Запасной текст называет причину останова и остаток по списку задач:
        человек видит, что именно не доведено до конца.
        """
        limit = WRAP_UP_LIMIT.format(steps=self.steps, left=self._left_text())
        try:
            result = providers.chat(
                provider,
                model,
                [{"role": "system", "content": self._live_system(system)}]
                + self.messages
                + [{"role": "user", "content": WRAP_UP_ASK}],
                stream=False,
            )
        except errors.TarsError as exc:
            errors.log_error(exc, "отчёт по шагам")
            report = limit
        else:
            report = (result.text or "").strip() or limit
            note = str(getattr(result, "backup_note", "") or "")
            if note:
                # Отчёт собирает подменённая модель: причина идёт в текст.
                report = f"{note[0].upper()}{note[1:]}, отчёт ниже.\n\n{report}"
        self._save_message("assistant", report, steps={"wrap_up": True})
        self.send({"type": "message", "role": "assistant", "content": report})
        self.send({"type": "done"})

    def _show_embedded_images(self, call: dict[str, Any], result: tools.ToolResult) -> None:
        """Картинки из прочитанного документа прикладываем модели следующим шагом.

        Текстовый результат инструмента картинок не несёт: без этого схемы
        и графики внутри DOCX модель не видела бы вообще. Идёт порциями
        по 4, каждая картинка в исходном размере, пропуски называем.
        """
        if result.status != "ok" or call.get("name") != "doc_read_file":
            return
        args = call.get("arguments") or {}
        raw = str(args.get("path") or args.get("file") or "").strip().strip('"')
        if not raw:
            return
        target = Path(raw)
        if not target.exists():
            return
        shown = getattr(self, "_embedded_shown", None)
        if shown is None:
            shown = set()
            self._embedded_shown = shown
        key = str(target)
        if key in shown:
            return
        shown.add(key)
        images, skipped = attachments.embedded_images(target)
        if not images and not skipped:
            return
        for start in range(0, len(images), 4):
            batch = images[start:start + 4]
            parts = attachments.Prepared(images=batch).image_parts()
            self.messages.append({
                "role": "user",
                "content": (
                    [{"type": "text",
                      "text": f"Изображения из документа «{target.name}» для просмотра:"}]
                    + parts
                ),
            })
        note = f"Приложил изображения из {target.name} на просмотр: {len(images)}"
        if skipped:
            note += f", пропущено по лимиту: {', '.join(skipped[:10])}"
        self.send({"type": "rule", "text": note})

    def _asked_to_send_email(self) -> bool:
        """Просьба человека именно отправить письмо в этом сообщении."""
        text = str(self.last_user_text or "").lower()
        verbs = ("отправ", "пришли", "пришл", "скинь", "пошли", "повтор")
        objects = ("@" in text or "почт" in text or "письм" in text
                   or "адрес" in text)
        return any(verb in text for verb in verbs) and objects

    def _record_tool(self, call: dict[str, Any], result: tools.ToolResult) -> None:
        if call.get("name") == "mail_send" and result.status == "ok":
            self._mail_sent = True
        # Почту в этом ходе читали инструментом: данные для ответа о
        # содержимом ящика есть, и напоминание про mail_check не нужно.
        if call.get("name") in MAIL_TOOLS and result.status == "ok":
            self._mail_checked = True
        # Журнал фактов хода: успешный результат и упавший вызов.
        # Успех подтверждает факт, ошибка — нет, но попытка в журнале
        # остаётся: без неё честное «не проверено» шлюз за подмену вызова
        # не принимает и требует инструмент.
        if result.status == "ok":
            name = str(call.get("name") or "")
            if name and not _stub_output(result.output):
                # Повтор хода отдаёт заглушку: в журнал попадает область
                # показа первого вызова, а не текст-ссылка на прошлый
                # результат. Имена и счётчики берём из вывода инструмента.
                previous = self.evidence.get(name, "")
                # Упавший вызов этим же инструментом в этом же ходе: успех
                # заменяет причину ошибки, иначе в области показа осталась
                # бы неудача вместо результата.
                if evidence.is_error_scope(previous):
                    previous = ""
                self.evidence[name] = _merge_scope(
                    previous,
                    _evidence_scope(name, call.get("arguments"), result.output),
                )
                # Вывод успешного вызова: шлюз сверяет по нему ответ про
                # ящик. Повтор хода заглушку не пишем: в журнале остаётся
                # вывод первого вызова.
                self.outputs[name] = result.output
        elif result.status == "error":
            name = str(call.get("name") or "")
            reason = _error_scope(result.output)
            # Успешный результат этого инструмента ошибка не затирает:
            # факт из успеха сильнее записи о неудаче.
            if name and reason and not self.evidence.get(name):
                self.evidence[name] = reason
        # Пары «инструмент + аргументы» с ошибкой помним до конца хода: повтор
        # такого вызова коротко замыкается в _agent_turns.
        if result.status == "error":
            self.failed_calls.setdefault(
                _call_key(call.get("name") or "", call.get("arguments") or {}),
                result.output,
            )
        self.messages.append(
            {
                "role": "tool",
                "tool_call_id": call.get("id") or f"tool_{self.steps}",
                "name": call["name"],
                "content": result.output,
            }
        )
        self._save_message(
            "tool", result.output, call["name"], call.get("arguments"), result.output,
            steps={"status": result.status, "step": self.steps},
        )

    def _stop_finish(self) -> None:
        self._save_message("assistant", "Генерация остановлена.")
        self.send(
            {
                "type": "message",
                "role": "assistant",
                "content": "Генерация остановлена.",
            }
        )
        self.send({"type": "done"})


def session_for(chat_id: int, emit=None) -> AgentSession:
    session = SESSIONS.get(chat_id)
    if session is None or emit is not None:
        session = AgentSession(chat_id, emit or (lambda event: None))
        SESSIONS[chat_id] = session
    return session


def run_chat(chat_id: int, user_text: str, emit=None, files: Any = None) -> None:
    """Один ход диалога. files — пути вложений; старые вызовы без них работают."""
    clear_stop(chat_id)
    session = session_for(chat_id, emit)
    session.run(user_text, files)


def answer_chat(chat_id: int, value: str, emit=None) -> None:
    """Продолжает ход после ответа пользователя: вопрос или ключ доступа."""
    session = SESSIONS.get(chat_id)
    if session is None:
        if emit:
            emit({"type": "error", "message": "Нет задания, ожидающего ответа."})
            emit({"type": "done"})
        return
    if emit is not None:
        session.emit = emit
    session.answer(value)
