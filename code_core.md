This file is a merged representation of a subset of the codebase, containing specifically included files, combined into a single document by Repomix.

# File Summary

## Purpose
This file contains a packed representation of a subset of the repository's contents that is considered the most important context.
It is designed to be easily consumable by AI systems for analysis, code review,
or other automated processes.

## File Format
The content is organized as follows:
1. This summary section
2. Repository information
3. Directory structure
4. Repository files (if enabled)
5. Multiple file entries, each consisting of:
  a. A header with the file path (## File: path/to/file)
  b. The full contents of the file in a code block

## Usage Guidelines
- This file should be treated as read-only. Any changes should be made to the
  original repository files, not this packed version.
- When processing this file, use the file path to distinguish
  between different files in the repository.
- Be aware that this file may contain sensitive information. Handle it with
  the same level of security as you would the original repository.

## Notes
- Some files may have been excluded based on .gitignore rules and Repomix's configuration
- Binary files are not included in this packed representation. Please refer to the Repository Structure section for a complete list of file paths, including binary files
- Only files matching these patterns are included: tars/*.py
- Files matching patterns in .gitignore are excluded
- Files matching default ignore patterns are excluded
- Files are sorted by Git change count (files with more changes are at the bottom)

# Directory Structure
````
tars/
  __init__.py
  agent.py
  app.py
  artifacts.py
  attachments.py
  clock.py
  commands.py
  config.py
  connect.py
  custom_tools.py
  db.py
  depth_pick.py
  doc97.py
  docskills.py
  documents.py
  errors.py
  evidence.py
  export.py
  extractor.py
  file_tools.py
  fonts.py
  guide.py
  icons.py
  imagegen.py
  ingest_report.py
  ingest_tools.py
  interact_tools.py
  key_status_tools.py
  key_watch.py
  knowledge.py
  mail.py
  mailbox.py
  memory.py
  models_catalog.py
  mute_tools.py
  mute.py
  ocr_text.py
  orgcard.py
  pricing.py
  provider_setup.py
  providers.py
  report.py
  rostender_tools.py
  rostender.py
  scheduler.py
  secrets.py
  shell_tools.py
  skill_setup_tools.py
  skill_tools.py
  staff.py
  stamp_setup_tools.py
  stamps.py
  stock_queries.py
  style_learn.py
  tailscale.py
  template_tools.py
  templates.py
  tender_fit.py
  tender_mail.py
  tendercard.py
  tenders.py
  todo_tools.py
  tool_setup_tools.py
  toolcalls.py
  tools.py
  transcribe.py
  usage.py
  vision.py
  warehouse.py
  web_ddg.py
  web_fetch.py
  websearch.py
  workspace.py
````

# Files

## File: tars/__init__.py
````python
"""TARS: ядро агента (этап 1)."""

from . import config

__all__ = ["config"]
__version__ = config.APP_VERSION
````

## File: tars/agent.py
````python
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
````

## File: tars/app.py
````python
"""Запуск программы: uvicorn на свободном порту и окно pywebview."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path

import uvicorn

from . import config

WINDOW_TITLE = "ТАРС • Универсальный ИИ-агент"
WINDOW_SIZE = (1280, 860)
WINDOW_MIN = (420, 720)


def restore_console_streams() -> None:
    """В оконном режиме у процесса нет консоли: sys.stdout и sys.stderr равны None.

    Библиотеки вроде uvicorn обращаются к sys.stderr напрямую, поэтому подменяем
    потоком в пусто. Иначе запуск падает с ошибкой на настройке журналов.
    """
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


restore_console_streams()

BUSY_PAGE = """<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ТАРС • Порт занят</title>
<style>
 body { margin:0; min-height:100vh; display:flex; align-items:center;
        justify-content:center; background:#0F172A; color:#F8FAFC;
        font-family:Inter, "Segoe UI", system-ui, sans-serif; padding:24px; }
 .card { background:#222735; border:1px solid #334155; border-radius:16px;
         padding:28px; max-width:520px; }
 h1 { font-size:20px; margin:0 0 12px; }
 p { color:#94A3B8; line-height:1.5; margin:0 0 12px; }
 button { background:#3ECF8E; color:#06210F; border:0; border-radius:10px;
          padding:12px 18px; font:inherit; font-weight:600; cursor:pointer; }
 button:hover { filter:brightness(1.08); }
</style></head><body><div class="card">
<h1>Порты 8000-8050 заняты</h1>
<p>ТАРС не смог занять ни один порт из диапазона 8000-8050.
   Закройте другую копию программы или освободите порт.</p>
<p id="status">Жду свободный порт… Проверяю каждые 3 секунды.</p>
<button id="retry">Повторить</button>
</div>
<script>
 document.getElementById('retry').onclick = function () {
   document.getElementById('status').textContent = 'Проверяю порты заново…';
   location.reload();
 };
</script></body></html>
"""


def build_server(port: int | None = None) -> uvicorn.Server:
    """Собирает конфигурацию uvicorn. Слушает 0.0.0.0 для доступа с телефона."""
    from .server.app import create_app

    port = port or config.find_free_port()
    config.ACTIVE_PORT = port
    return uvicorn.Server(
        uvicorn.Config(
            create_app(),
            host=config.HOST,
            port=port,
            log_level="warning",
            access_log=False,
        )
    )


def busy_page_path():
    config.ensure_dirs()
    path = config.DATA_DIR / "port_busy.html"
    path.write_text(BUSY_PAGE, encoding="utf-8")
    return path


class SaveApi:
    """Нативный диалог «Сохранить как» для окна программы.

    Веб-просмотрщик внутри окна не показывает системный диалог сохранения,
    файл молча уходил в служебную папку. Этот мост даёт настоящее окно
    Windows, где пользователь выбирает папку и имя.
    """

    def save_file(self, filename: str, data: str) -> str:
        """Сохраняет файл через системный диалог. Отмена — пустая строка."""
        import base64

        try:
            import webview

            window = webview.active_window()
            if window is None:
                return ""
            chosen = window.create_file_dialog(
                webview.SAVE_DIALOG, save_filename=str(filename or "TARS-файл")
            )
            if not chosen:
                return ""
            if isinstance(chosen, (list, tuple)):
                chosen = chosen[0] if chosen else ""
            if not chosen:
                return ""
            Path(chosen).write_bytes(base64.b64decode(data))
            return str(chosen)
        except Exception as exc:  # noqa: BLE001 - диалог мог не открыться
            from . import errors

            errors.log_error(exc, "диалог сохранения")
            return ""


def open_window(port: int) -> None:
    """Открывает окно программы. Без графики работа продолжается без окна."""
    url = f"http://{config.WINDOW_HOST}:{port}"
    try:
        import webview

        webview.create_window(
            WINDOW_TITLE, url,
            width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
            min_size=WINDOW_MIN,
            js_api=SaveApi(),
        )
        webview.start()
    except Exception as exc:  # noqa: BLE001 - нет графики не повод не работать
        from . import errors

        errors.log_error(exc, "окно")
        print(
            f"Окно открыть не получилось. Откройте в браузере: {url}",
            file=sys.stderr,
        )


def watch_free_port(window) -> None:
    """Ждёт свободный порт и переключает окно на рабочий адрес."""

    def worker() -> None:
        for _ in range(40):
            time.sleep(3)
            try:
                port = config.find_free_port()
            except RuntimeError:
                continue
            try:
                server = build_server(port)
            except Exception:  # noqa: BLE001 - порт мог занять кто-то ещё
                continue
            threading.Thread(target=server.run, daemon=True).start()
            window.load_url(f"http://{config.WINDOW_HOST}:{port}")
            return

    threading.Thread(target=worker, daemon=True).start()


def open_busy_window() -> None:
    """Показывает экран «Порты заняты» с кнопкой «Повторить»."""
    try:
        import webview

        window = webview.create_window(
            WINDOW_TITLE, busy_page_path().as_uri(),
            width=680, height=420, min_size=(360, 480),
        )
        watch_free_port(window)
        webview.start()
        return
    except Exception as exc:  # noqa: BLE001 - нет графики не повод не работать
        from . import errors

        errors.log_error(exc, "окно занятых портов")
    print(
        "Все порты 8000-8050 заняты. Освободите порт и нажмите «Повторить».",
        file=sys.stderr,
    )


_key_watch_started = False


def start_key_watch_daemon() -> None:
    """Слежение за API-ключом провайдера: остаток лимита, credits, активность.

    Поток демон по образцу туннеля: проверка при запуске и дальше каждые
    KEY_WATCH_PERIOD_SECONDS. Результат лежит в настройке key_watch_state,
    поэтому интерфейс и агент читают цифры без сети. Критическое
    предупреждение пишется в журнал ошибок. Любая ошибка потока не роняет
    программу.
    """
    global _key_watch_started
    if _key_watch_started:
        return
    _key_watch_started = True

    def worker() -> None:
        from . import key_watch

        while True:
            try:
                state = key_watch.status(force=True)
                if state.get("level") == "error":
                    errors.log_error(
                        state.get("message") or "проблема с API-ключом",
                        "ключ провайдера",
                    )
            except Exception as exc:  # noqa: BLE001 - слежение не роняет запуск
                errors.log_error(exc, "слежение за ключом")
            time.sleep(config.KEY_WATCH_PERIOD_SECONDS)

    threading.Thread(target=worker, daemon=True, name="key-watch").start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TARS: универсальный ИИ-агент")
    parser.add_argument("--no-window", action="store_true", help="без окна pywebview")
    parser.add_argument("--port", type=int, default=0, help="фиксированный порт")
    args = parser.parse_args(argv)

    config.ensure_dirs()
    try:
        if args.port:
            config.ACTIVE_PORT = args.port
            import uvicorn as _uvicorn

            from .server.app import create_app

            start_key_watch_daemon()
            _uvicorn.run(
                create_app(),
                host=config.HOST,
                port=args.port,
                log_level="warning",
                access_log=False,
            )
            return 0
        server = build_server()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        from . import errors

        errors.log_error(exc, "порты")
        if not args.no_window:
            open_busy_window()
        return 2

    port = server.config.port
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    print(f"TARS работает: http://{config.WINDOW_HOST}:{port}", flush=True)
    start_key_watch_daemon()
    if args.no_window or "--no-window" in sys.argv:
        try:
            thread.join()
        except KeyboardInterrupt:
            server.should_exit = True
        return 0
    open_window(port)
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
````

## File: tars/artifacts.py
````python
"""Готовые файлы: хранение, список, скачивание и превью первой страницы."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import config, db, errors

MAX_LIST = 200


def ensure_dirs() -> Path:
    """????? ??????? ??????: ????? ??????? ?? ??????? ????? ??????."""
    config.ensure_dirs()
    path = config.DATA_DIR / "artifacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def preview_dir() -> Path:
    """????? ?????? ?????? ????????."""
    config.ensure_dirs()
    folder = config.DATA_DIR / "previews"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(kind: str, file_name: str, file_path: Path | str, mime: str = "",
         chat_id: int | None = None, title: str = "") -> dict[str, Any]:
    """Запоминает готовый файл и возвращает его карточку."""
    ensure_dirs()
    path = Path(file_path)
    size = path.stat().st_size if path.exists() else 0
    item_id = db.execute(
        "INSERT INTO artifacts (chat_id, kind, file_name, file_path, mime, title, size) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (chat_id, kind, path.name, str(path), mime, title or path.stem, size),
    )
    return get(item_id)


def get(item_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(
            "Файл не найден. Возможно, его удалили. Создайте документ заново.",
            step="файлы",
        )
    return public(row)


def public(row: dict[str, Any]) -> dict[str, Any]:
    path = _resolve(row)
    return {
        "id": row["id"],
        "kind": row.get("kind") or "",
        "file_name": row.get("file_name") or "",
        "title": row.get("title") or row.get("file_name") or "",
        "mime": row.get("mime") or "",
        "size": row.get("size") or 0,
        "chat_id": row.get("chat_id"),
        "created_at": row.get("created_at") or "",
        "download": f"/api/artifacts/{row['id']}/download",
        "preview": f"/api/artifacts/{row['id']}/preview",
        "exists": path.exists(),
        "file_path": row.get("file_path") or "",
    }


def list_items(chat_id: int | None = None, kind: str = "",
               limit: int = 50) -> list[dict[str, Any]]:
    """Последние файлы: всего чата или только выбранного."""
    conditions, params = [], []
    if chat_id:
        conditions.append("chat_id = ?")
        params.append(chat_id)
    if kind:
        conditions.append("kind = ?")
        params.append(kind)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = db.fetch_all(
        f"SELECT * FROM artifacts {where} ORDER BY id DESC LIMIT ?",
        tuple(params + [max(1, min(limit, MAX_LIST))]),
    )
    return [public(row) for row in rows]


def _resolve(row: dict[str, Any]) -> Path:
    """Путь к файлу: как сохранён, иначе рядом с папкой Data программы."""
    stored = str(row.get("file_path") or "")
    path = Path(stored)
    if path.exists():
        return path
    from . import config

    fallback = config.DATA_DIR / "artifacts" / (row.get("file_name") or path.name)
    if fallback.exists():
        return fallback
    return path


def replace(item_id: int, file_path: Path | str, kind: str = "",
            mime: str = "", title: str = "") -> dict[str, Any]:
    """Заменяет файл существующей записи: тот же файл обновляется на месте.

    Нужно, когда документ переделывают по замечаниям: новый файл не
    заводится, запись и ссылка остаются прежними.
    """
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(
            "Файл не найден. Выберите файл из списка «Файлы» и повторите.",
            step="файлы",
        )
    path = Path(file_path)
    if not path.exists():
        raise errors.TarsError(
            "Новый вариант файла не собрался. Попробуйте ещё раз.",
            step="файлы",
        )
    old_path = _resolve(row)
    size = old_path.stat().st_size if old_path.exists() else 0
    # Сначала запись: если база откажет, файл на диске остаётся прежним.
    db.execute(
        "UPDATE artifacts SET kind = ?, mime = ?, title = ?, file_name = ?, "
        "file_path = ?, size = ? WHERE id = ?",
        (
            kind or row.get("kind") or "",
            mime or row.get("mime") or "",
            title or row.get("title") or old_path.stem,
            old_path.name,
            str(old_path),
            size,
            item_id,
        ),
    )
    if old_path != path:
        path.replace(old_path)
    return get(item_id)


def find_by_name(value: str, chat_id: int | None = None) -> dict[str, Any]:
    """Ищет готовый файл по имени или номеру из списка «Файлы»."""
    raw = str(value or "").strip().strip('"')
    if not raw:
        raise errors.TarsError(
            "Назовите файл, который нужно переделать, или его номер из «Файлы».",
            step="файлы",
        )
    if raw.isdigit():
        return get(int(raw))
    items = list_items(chat_id=chat_id, limit=MAX_LIST)
    low = raw.lower()
    for item in items:
        if low in str(item.get("file_name") or "").lower():
            return item
    for item in items:
        if low in str(item.get("title") or "").lower():
            return item
    raise errors.TarsError(
        f"Файл «{raw}» не найден в этом чате. Откройте «Файлы» и назовите "
        "файл точнее или его номер.",
        step="файлы",
    )


def delete(item_id: int) -> None:
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is not None:
        path = _resolve(row)
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            errors.log_error(exc, f"удаление файла {path.name}")
    db.execute("DELETE FROM artifacts WHERE id = ?", (item_id,))


def read(item_id: int) -> tuple[bytes, str, str]:
    """Возвращает байты файла, его имя и тип. Файла нет — понятная ошибка."""
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(
            "Файл не найден. Возможно, его удалили. Создайте документ заново.",
            step="файлы",
        )
    path = _resolve(row)
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{row.get('file_name') or ''}» пропал с диска. Создайте документ заново.",
            step="файлы",
        )
    return path.read_bytes(), row.get("file_name") or path.name, row.get("mime") or ""


def _pdf_first_page(data: bytes) -> bytes:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    page = pdf[0]
    bitmap = page.render(scale=1.4)
    image = bitmap.to_pil().convert("RGB")
    from io import BytesIO

    from PIL import Image

    canvas = Image.new("RGB", (image.width + 12, image.height + 12), "white")
    canvas.paste(image, (6, 6))
    buffer = BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def _docx_lines(data: bytes) -> list[str]:
    import docx

    document = docx.Document(_stream(data))
    lines = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables[:1]:
        for row in table.rows[:4]:
            lines.append(" | ".join(cell.text for cell in row.cells))
    return lines


def _xlsx_lines(data: bytes) -> list[str]:
    from openpyxl import load_workbook

    book = load_workbook(_stream(data), read_only=True)
    lines: list[str] = []
    for sheet in book.worksheets[:1]:
        for row in sheet.iter_rows(max_row=14, values_only=True):
            values = [str(value) for value in row if value not in (None, "")]
            if values:
                lines.append(" | ".join(values))
    return lines


def _pptx_lines(data: bytes) -> list[str]:
    from pptx import Presentation

    document = Presentation(_stream(data))
    lines: list[str] = []
    for slide in document.slides[:1]:
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    lines.append(text)
    return lines


def _stream(data: bytes):
    import io

    return io.BytesIO(data)


def preview(item_id: int) -> tuple[bytes, str]:
    """Готовит PNG первой страницы: PDF, картинка или текст документа."""
    data, name, mime = read(item_id)
    suffix = Path(name).suffix.lower()
    if mime.startswith("image/") or suffix in (".png", ".jpg", ".jpeg", ".gif"):
        from PIL import Image

        from io import BytesIO

        image = Image.open(BytesIO(data)).convert("RGB")
        image.thumbnail((1200, 1200))
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue(), "image/png"
    if suffix == ".pdf" or mime == "application/pdf":
        try:
            return _pdf_first_page(data), "image/png"
        except Exception as exc:  # noqa: BLE001 - файл может быть битым
            errors.log_error(exc, "превью PDF")
            raise errors.TarsError(
                "Не удалось показать превью этого PDF. Файл можно скачать.",
                step="превью",
            ) from exc
    lines: list[str] = []
    try:
        if suffix == ".docx":
            lines = _docx_lines(data)
        elif suffix == ".xlsx":
            lines = _xlsx_lines(data)
        elif suffix == ".pptx":
            lines = _pptx_lines(data)
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        errors.log_error(exc, "превью документа")
    if not lines:
        lines = [Path(name).stem]
    from .builders import raster

    return raster.text_page(lines[:30]), "image/png"


def save_preview(item_id: int) -> Path:
    """Сохраняет превью на диск и возвращает путь."""
    folder = preview_dir()
    data, _ = preview(item_id)
    path = folder / f"{item_id}.png"
    path.write_bytes(data)
    return path
````

## File: tars/attachments.py
````python
"""Вложения чата: проверка файлов, архивы, база знаний и картинки для модели."""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config, db, documents, errors, ingest_report, knowledge, ocr_text, usage

MAX_FILES = 50
# Числа картинок в сообщении программа не режет: запас против настоящего
# документа со схемами. Дальше решает провайдер — размер одной картинки
# в base64, см. IMAGE_MAX_BYTES.
MAX_IMAGES = 50
IMAGE_MAX_BYTES = 20 * 1024 * 1024
TOTAL_MESSAGE = "Вложения занимают больше 50 МБ. Отправьте их частями."

ARCHIVE_SUFFIXES = (".zip",)
TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")
# rar и 7z читает только extractor: 7z через py7zr, rar внешней
# распаковщик. Нет распаковщика — отказ называет причину и что сделать.
EXTERNAL_ARCHIVE_SUFFIXES = (".rar", ".7z")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
# DOC читаем сами: OLE-контейнер и таблица кусков, см. tars.doc97.
DOCUMENT_SUFFIXES = (".pdf", ".docx", ".xlsx", ".xls", ".doc", ".txt",
                     ".csv", ".pptx", ".md")
# Выжимка документа для модели: начало текста, важные строки и предел длины.
DIGEST_HEAD_CHARS = 6000
# Равномерные фрагменты по остатку документа: условие из середины ТЗ не
# должно теряться только потому, что оно не попало в первые 6000 знаков.
DIGEST_SAMPLE_CHARS = 2000
DIGEST_SAMPLE_PARTS = 4
KEY_LINE_LIMIT = 12
DIGEST_LINE_CHARS = 240
# Многостраничный PDF с текстом короче этого считаем сканом: текстовый слой
# не прочитался, и распознавание не справилось.
SCAN_MIN_CHARS = 300
# Многостраничный PDF с текстом короче этого считаем сканом: текстовый слой
# не прочитался, и распознавание не справилось. Теперь это запасной признак:
# решает наличие осмысленного рисунка на странице.
# Сторона рисунка и доля площади страницы: ниже порогов рисунок считаем
# оформлением (логотип в бланке, распорка), а не местом. Решает не длина
# текста, а наличие осмысленного рисунка на странице. Сторону делим с
# чтением: одно правило на оба места.
DECORATIVE_MIN_SIDE = ocr_text.DECORATIVE_MIN_SIDE
DECORATIVE_AREA_SHARE = 0.02
# Корни слов: ИНН, суммы, НМЦК, цены, стоимость, сроки, даты, рубли.
_KEY_LINE = re.compile(
    r"инн|сумм|нмцк|цен|стоим|срок|дат|руб|\u20bd", re.IGNORECASE | re.UNICODE
)
IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


@dataclass
class Prepared:
    """Готовые вложения одного сообщения: имена, строки для текста, картинки."""

    names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    # Машиночитаемые блоки отчёта: по одному на каждый проглоченный файл.
    entries: list[dict[str, Any]] = field(default_factory=list)
    chat_id: int | None = None
    # Пароль архива ищем в письмах один раз на сообщение: тот же архив
    # приходит частями, а почта за сообщение читается один раз.
    password_searched: bool = False
    password_from_mail: bool = False

    def text(self, user_text: str) -> str:
        """Добавляет строки о вложениях к тексту сообщения."""
        if not self.notes:
            return user_text
        joined = "\n".join(self.notes)
        return f"{user_text}\n{joined}" if user_text else joined

    def image_parts(self) -> list[dict[str, Any]]:
        """Картинки как части сообщения image_url (base64 data-url)."""
        parts: list[dict[str, Any]] = []
        for image in self.images:
            encoded = base64.b64encode(image["data"]).decode("ascii")
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image['mime']};base64,{encoded}"},
                }
            )
        return parts


def prepare(chat_id: int, files: Any = None) -> Prepared:
    """Проверяет вложения, раскладывает их по папкам и собирает строки для модели."""
    result = Prepared(chat_id=chat_id)
    paths = _list(files)
    if not paths:
        return result
    if len(paths) > MAX_FILES:
        raise errors.TarsError(
            f"Вложений больше {MAX_FILES}. Отправьте их частями.", step="вложения"
        )
    total = 0
    folder = config.DATA_DIR / "uploads" / str(chat_id)
    for raw in paths:
        source = Path(raw)
        if not source.exists():
            raise errors.TarsError(
                f"Файл «{source.name}» не найден. Проверьте путь и повторите.",
                step="вложения",
            )
        data = source.read_bytes()
        documents.check_upload(data, source.name)
        total += len(data)
        if total > documents.MAX_UPLOAD_BYTES:
            raise errors.TarsError(TOTAL_MESSAGE, step="вложения")
        saved = documents.save_upload(folder, source.name, data)
        result.names.append(saved.name)
        _handle(result, saved, data)
    if result.entries:
        ingest_report.save(chat_id, result.entries)
    return result


def _list(files: Any) -> list[str]:
    """Принимает список путей, один путь или ничего."""
    if not files:
        return []
    if isinstance(files, (str, Path)):
        return [str(files)]
    if isinstance(files, (list, tuple)):
        return [str(item) for item in files if str(item or "").strip()]
    return [str(files)]


def _note(text: str, path: Path) -> str:
    """Добавляет к строке путь файла на диске: инструменты агента берут путь."""
    return f"{text} файл на диске: {path}"


def _handle(result: Prepared, path: Path, data: bytes) -> None:
    suffix = path.suffix.lower()
    if suffix in ARCHIVE_SUFFIXES:
        # zip остаётся на zip_builder: он точнее объясняет пароль и бомбы.
        _archive(result, path, data)
    elif _is_tar_name(path.name) or suffix in EXTERNAL_ARCHIVE_SUFFIXES:
        _extractor_archive(result, path, data)
    elif suffix in IMAGE_SUFFIXES:
        _image(result, path, data)
    elif suffix in DOCUMENT_SUFFIXES:
        _document(result, path, data)
    else:
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, suffix.strip("."),
            len(data), reason="этот формат программа не читает"))
        result.notes.append(
            _note(
                f"Вложение: файл {path.name} сохранён, этот формат программа не читает. "
                "Подойдут PDF, DOCX, XLSX, XLS, DOC, TXT, CSV, MD, PPTX, ZIP "
                "и картинки; старые XLS сохраните как XLSX.",
                path,
            )
        )


def _is_tar_name(name: str) -> bool:
    """tar, tgz и tar.gz: у составного расширения suffix даёт только .gz."""
    return name.lower().endswith(TAR_SUFFIXES)


def _needs_password(exc: BaseException) -> bool:
    """Отказ из-за пароля: эта причина устранимая, пароль есть в письмах."""
    return getattr(exc, "reason", "") == "password"


def _extract(path: Path, data: bytes, folder: Path,
             password: str = "") -> dict[str, Any]:
    """Распаковка одного архива: zip через zip_builder, прочее через extractor.

    Пароль уходит в распаковщик: zipfile берёт его из pwd, py7zr — из
    аргумента password, внешний распаковщик получает флаг -p.
    """
    from . import extractor
    from .builders import zip_builder

    if path.suffix.lower() in ARCHIVE_SUFFIXES:
        return zip_builder.extract(data, folder, path.name, password=password)
    return extractor.extract(data, folder, path.name, password=password)


def _archive_password(result: Prepared, name: str) -> str:
    """Пароль к архиву из писем: почту читаем один раз на сообщение."""
    if result.password_searched:
        return ""
    result.password_searched = True
    try:
        from . import mail

        return mail.find_archive_password(name)
    except Exception as exc:  # noqa: BLE001 - почта может быть не подключена
        errors.log_error(exc, f"поиск пароля к архиву {name}")
        return ""


def _unpack(result: Prepared, path: Path, data: bytes,
            folder: Path) -> dict[str, Any] | None:
    """Распаковка с поиском пароля в письмах. None — пароля не нашлось.

    Пароль к архиву закупки РосТендер присылает отдельным письмом, поэтому
    программа смотрит последние письма входящих и берёт пароль оттуда. Не
    нашлось — уходит прежнее объяснение, что пароль приходит письмом или
    SMS. Случайные пароли не перебираем.
    """
    try:
        return _extract(path, data, folder)
    except errors.TarsError as first:
        if not _needs_password(first):
            raise
    password = _archive_password(result, path.name)
    if not password:
        return None
    try:
        result.password_from_mail = True
        return _extract(path, data, folder, password)
    except errors.TarsError as retry:
        if not _needs_password(retry):
            raise
        # Пароль из писем оказался чужим: честно называем оба факта.
        raise errors.TarsError(
            f"Пароль из писем не подошёл к архиву {path.name}. "
            f"{first.message}",
            step="архив",
            reason="password",
        ) from retry


def _extractor_archive(result: Prepared, path: Path, data: bytes) -> None:
    """tar, 7z и rar: распаковываем extractor'ом и индексируем файлы в базу.

    Отказ остаётся только когда распаковывать нечем: нет внешней
    распаковщика rar или библиотеки py7zr. Текст отказа называет причину
    и что сделать, а файл остаётся на диске.
    """
    folder = config.DATA_DIR / "archives" / documents.clean_name(path.stem)
    unpacked = _unpack_or_explain(result, path, data, folder, "Вложение:")
    if unpacked is None:
        return
    _report_archive(result, path, unpacked["count"], unpacked["files"],
                    unpacked["skipped"], unpacked.get("notes"))


def _archive(result: Prepared, path: Path, data: bytes) -> None:
    """Распаковывает архив с защитой zip_builder и индексируем файлы в базу."""
    folder = config.DATA_DIR / "archives" / documents.clean_name(path.stem)
    unpacked = _unpack_or_explain(result, path, data, folder,
                                  "Вложение: архив ")
    if unpacked is None:
        return
    _report_archive(result, path, unpacked["count"], unpacked["files"],
                    unpacked["skipped"], unpacked.get("notes"))


def _unpack_or_explain(result: Prepared, path: Path, data: bytes,
                       folder: Path, prefix: str) -> dict[str, Any] | None:
    """Распаковка архива: при отказе причина уходит человеку и в отчёт."""
    try:
        unpacked = _unpack(result, path, data, folder)
    except errors.TarsError as exc:
        errors.log_error(exc, f"вложение {path.name}")
        result.notes.append(_note(
            f"{prefix}{path.name} не распакован. {exc.message}", path))
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_FAILED, "архив", len(data),
            reason=exc.message))
        return None
    if unpacked is None:
        # Пароля в письмах нет: человеку уходит прежнее объяснение, что
        # пароль приходит письмом или SMS.
        result.notes.append(_note(
            f"{prefix}{path.name} не распакован. Пароль РосТендер присылает "
            "отдельным письмом или SMS. Распакуйте архив на компьютере "
            "(WinRAR или 7-Zip) и пришлите файлы по одному.", path))
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_FAILED, "архив", len(data),
            reason="архив защищён паролем, пароль в письмах не найден"))
        return None
    return unpacked


def _report_archive(result: Prepared, path: Path, count: int,
                    files: list[str],
                    skipped: Any = (),
                    notes: Any = ()) -> None:
    """Строка для модели: сколько файлов в архиве и что легло в базу знаний.

    Пропущенные файлы называем с причиной: строка «распаковано 0,
    повреждено 6» не говорит, что делать, а причина каждого файла говорит.
    Заметки распаковщика (сильное сжатие) попадают в тот же блок отчёта:
    файл прочитан, но числа стоит назвать.
    """
    note_by_name = _notes_by_name(notes)
    added, members = _index_archive_files(files, note_by_name)
    names = [Path(item).name for item in files]
    listing = ", ".join(names[:ingest_report.FILE_LIST_LIMIT])
    if len(names) > ingest_report.FILE_LIST_LIMIT:
        listing += f" и ещё {len(names) - ingest_report.FILE_LIST_LIMIT}"
    password = " Пароль взят из писем." if result.password_from_mail else ""
    note = (
        f"Вложение: архив распакован, файлов: {count}.{password} "
        f"Файлы в базе знаний: {listing}."
    )
    result.notes.append(_note(note, path))
    for line in _skipped_lines(path, skipped):
        result.notes.append(_note(line, path))
    for line in _notes_lines(notes):
        result.notes.append(_note(line, path))
    if added:
        result.notes.append(
            _note(f"В базу знаний добавлено документов: {added}.", path)
        )
    size = 0
    try:
        size = path.stat().st_size
    except OSError as exc:  # noqa: BLE001 - размер архива для отчёта
        errors.log_error(exc, f"размер архива {path.name}")
    archive_note = "; ".join(
        f"{name}: {text}" for name, text in note_by_name.items()
    )
    result.entries.append(ingest_report.entry(
        path.name, ingest_report.STATUS_UNPACKED, "архив", size,
        files=names, password_from_mail=result.password_from_mail,
        note=archive_note))
    result.entries.extend(members)


def _notes_by_name(notes: Any) -> dict[str, str]:
    """Заметки распаковщика по имени файла: «имя» -> текст заметки."""
    items = notes if isinstance(notes, (list, tuple)) else []
    result: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        text = str(item.get("note") or "").strip()
        if name and text:
            result.setdefault(name, text)
    return result


def _notes_lines(notes: Any) -> list[str]:
    """Строки заметок распаковщика для модели: имя и текст."""
    items = notes if isinstance(notes, (list, tuple)) else []
    lines = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "файл")
        text = str(item.get("note") or "").strip()
        if text:
            lines.append(f"{name}: {text}.")
    return lines


def _skipped_lines(path: Path, skipped: Any) -> list[str]:
    """Строки про пропущенные файлы: причина каждого названа точно."""
    if isinstance(skipped, int):
        items: list[Any] = [{"name": "файл", "reason": "причина не названа"}] * skipped
    elif isinstance(skipped, dict):
        items = [skipped]
    else:
        items = list(skipped or [])
    if not items:
        return []
    shown = []
    for item in items[:5]:
        if isinstance(item, dict):
            name = str(item.get("name") or "файл")
            reason = str(item.get("reason") or "причина не названа")
            shown.append(f"{name}: {reason}")
        else:
            shown.append(str(item))
    rest = f" и ещё {len(items) - 5}" if len(items) > 5 else ""
    return [
        f"В архиве {path.name} пропущено файлов: {len(items)} "
        f"({'; '.join(shown)}{rest})."
    ]


def _index_archive_files(
    files: list[str], notes: dict[str, str] | None = None
) -> tuple[int, list[dict[str, Any]]]:
    """Кладёт распакованные файлы в базу знаний: лишние форматы пропускаем.

    Возвращает счёт добавленных и блоки отчёта по каждому файлу: без них
    отчёт молчал бы про содержимое архива. Заметки распаковщика (сильное
    сжатие) попадают в блок файла, к которому относятся.
    """
    note_by_name = notes or {}
    added = 0
    members: list[dict[str, Any]] = []
    for item in files:
        source = Path(item)
        note = note_by_name.get(source.name, "")
        try:
            found = knowledge.add_file(source.name, source.read_bytes())
            added += 1
            members.append(ingest_report.entry(
                source.name, ingest_report.STATUS_READ,
                source.suffix.lower().strip("."),
                found.get("chars") and 0 or 0, chars=int(found.get("chars") or 0),
                note=note))
        except Exception as exc:  # noqa: BLE001 - файл в архиве может быть лишним
            errors.log_error(exc, f"вложение {item}")
            reason = _reason(exc)
            _index_unreadable(source.name, exc)
            members.append(ingest_report.entry(
                source.name, ingest_report.STATUS_FAILED,
                source.suffix.lower().strip("."), reason=reason, note=note))
    return added, members


def _reason(exc: BaseException) -> str:
    """Причина отказа по-русски: свой текст ошибки или класс с его текстом."""
    if isinstance(exc, errors.TarsError):
        return exc.message
    return f"{errors.russian_message(exc)} ({type(exc).__name__}: {exc})"


def _index_unreadable(name: str, exc: BaseException) -> None:
    """Кладёт в базу знаний запись с причиной: агент находит имя, а не пустоту.

    Скан без распознавания или нечитаемый формат не должны исчезать из базы
    знаний: поиск по имени файла находит причину и что сделать.
    """
    if isinstance(exc, errors.TarsError):
        reason = exc.message
    else:
        reason = f"{errors.russian_message(exc)} ({type(exc).__name__}: {exc})"
    try:
        knowledge.add_text(name, f"{name}: не распознан ({reason})")
    except Exception as log_exc:  # noqa: BLE001 - заглушка не должна ломать ход
        errors.log_error(log_exc, f"заглушка в базе знаний {name}")


def _image(result: Prepared, path: Path, data: bytes) -> None:
    if len(result.images) >= MAX_IMAGES:
        reason = (f"в сообщении больше {MAX_IMAGES} картинок: программа берёт "
                  "столько, сколько вы прислали, а провайдеры такое "
                  "количество уже не принимают")
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, "изображение",
            len(data), reason=reason))
        result.notes.append(
            _note(
                f"Вложение: изображение {path.name} модели не отправлено: "
                f"{reason}.",
                path,
            )
        )
        return
    mime = IMAGE_MIME.get(path.suffix.lower(), "image/jpeg")
    # Большой скриншот приводим к читаемому размеру, EXIF-поворот
    # запекаем в пиксели. Маленькие картинки уходят как есть.
    data, mime = _normalize_image(data, mime)
    if len(data) > IMAGE_MAX_BYTES:
        reason = (f"файл {len(data) // (1024 * 1024)} МБ даже после ужимки, "
                  f"а провайдер модели принимает картинки до "
                  f"{IMAGE_MAX_BYTES // (1024 * 1024)} МБ в base64")
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, "изображение",
            len(data), reason=reason))
        result.notes.append(
            _note(
                f"Вложение: изображение {path.name} модели не отправлено: "
                f"{reason}.",
                path,
            )
        )
        return
    result.images.append(
        {
            "name": path.name,
            "data": data,
            "mime": mime,
        }
    )
    result.entries.append(ingest_report.entry(
        path.name, ingest_report.STATUS_READ, "изображение", len(data),
        images=1))
    result.notes.append(
        _note(f"Вложение: изображение {path.name} отправлено модели.", path)
    )


def _copy_hint(suffix: str) -> str:
    """Какой инструмент делает точную копию этого файла образца."""
    if suffix == ".docx":
        return ("Точная копия этого файла — инструмент doc_copy_edit: "
                "та же вёрстка и данные только меняются.")
    if suffix in (".xls", ".xlsx"):
        return ("Точная копия этой таблицы — инструмент xls_copy_edit: "
                "те же листы и ячейки, данные только меняются.")
    if suffix in (".pdf", ".doc", ".rtf", ".odt"):
        return ("Точную копию этот формат не делает: PDF и старый DOC "
                "хранят печатный вид, из него не восстановить редактуру. "
                "Не читай файл ради копии: попроси прислать DOCX или XLSX "
                "и сделай точную копию инструментом. Если документ нужен "
                "сейчас, собери похожий doc_build_from_text по описанию "
                "пользователя.")
    return ""


EMBEDDED_MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
}
# Картинки внутри документа: запас против настоящего документа со схемами.
# Большая картинка приводится к стороне 2048 и JPEG: детали текста модель
# при этом читает так же, как из оригинала, а запрос уходит в разы легче
# и быстрее. Мелкие картинки не трогаем вообще. Пропуск называем по имени.
EMBEDDED_MAX_IMAGES = 50
EMBEDDED_MAX_BYTES = 10 * 1024 * 1024
EMBEDDED_TOTAL_BYTES = 32 * 1024 * 1024
EMBEDDED_MAX_SIDE = 2048


def _decorative(width: int, height: int) -> bool:
    """True, если рисунок — оформление, а не место документа.

    Логотип в бланке и распорка мельче порога стороны. Бланк во всю
    страницу тоже не место: его рисунок занимает площадь целиком.
    """
    if not width or not height:
        # Размер не прочитался: рисунок не отвергаем, пусть решает модель.
        return False
    return min(width, height) < DECORATIVE_MIN_SIDE


def _normalize_image(blob: bytes, mime: str) -> tuple[bytes, str]:
    """Большую картинку ужимаем до читаемого размера без каши в тексте.

    Поворот по EXIF (фото с телефона часто лежат боком только за счёт
    метки) запекаем в пиксели: провайдеры метку всё равно не смотрят.
    """
    try:
        from PIL import Image, ImageOps

        image = Image.open(io.BytesIO(blob))
        image.load()
        orientation = image.getexif().get(274)
        oriented = ImageOps.exif_transpose(image) if orientation not in (None, 1) else image
        if oriented is not image:
            buffer = io.BytesIO()
            oriented.convert("RGB").save(buffer, format="JPEG", quality=92)
            return buffer.getvalue(), "image/jpeg"
        if (
            max(image.width, image.height) <= EMBEDDED_MAX_SIDE
            and len(blob) <= 2 * 1024 * 1024
        ):
            return blob, mime
        resized = image.convert("RGB")
        resized.thumbnail((EMBEDDED_MAX_SIDE, EMBEDDED_MAX_SIDE))
        buffer = io.BytesIO()
        resized.save(buffer, format="JPEG", quality=88)
        shrunk = buffer.getvalue()
        # Редкая графика (схемы, скриншоты) в PNG и так лёгкая: оригинал
        # не ухудшаем, если JPEG вышел тяжелее.
        if len(shrunk) >= len(blob):
            return blob, mime
        return shrunk, "image/jpeg"
    except Exception:  # noqa: BLE001 - не ужалась: пробуем как есть
        return blob, mime


def embedded_images(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Картинки внутри документа для просмотра моделью и список пропущенных.

    DOCX и PPTX: медиафайлы из архива. PDF: встроенные рисунки страниц,
    кроме полностраничных сканов (их читает распознавание).
    Возвращает (картинки на просмотр, имена пропущенных по лимиту).
    """
    suffix = path.suffix.lower()
    found: list[dict[str, Any]] = []
    skipped: list[str] = []
    candidates: list[tuple[int, str, bytes, str]] = []

    def take(name: str, blob: bytes) -> None:
        mime = EMBEDDED_MIME.get(Path(name).suffix.lower())
        if not mime or not blob:
            return
        blob, mime = _normalize_image(blob, mime)
        if len(blob) > EMBEDDED_MAX_BYTES:
            skipped.append(name)
            return
        width = height = 0
        try:
            from PIL import Image

            with Image.open(io.BytesIO(blob)) as opened:
                width, height = opened.size
        except Exception:  # noqa: BLE001 - размер не обязателен для отбора
            pass
        # Оформление (логотип в бланке, распорка) местом не считается:
        # решают сторона рисунка и доля площади страницы.
        if _decorative(width, height):
            return
        candidates.append((width * height, name, blob, mime))

    try:
        if suffix in (".docx", ".pptx"):
            import zipfile

            roots = ("word/media/", "ppt/media/")
            with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    lowered = info.filename.lower()
                    if any(root in lowered for root in roots):
                        take(info.filename, zf.read(info.filename))
        elif suffix == ".pdf":
            from pypdf import PdfReader

            for page in PdfReader(io.BytesIO(path.read_bytes())).pages:
                box = page.mediabox
                page_area = float(box.width) * float(box.height)
                images = list(page.images)
                for image in images:
                    width, height = ocr_text.image_size(image)
                    # Полностраничный скан пропускаем: его текст уже дал OCR.
                    if width and height and len(images) == 1:
                        approx = width * height / (200 * 200 / (72 * 72))
                        if page_area and approx >= 0.85 * page_area:
                            continue
                    # Крошечная доля площади страницы: логотип в бланке.
                    if width and height and page_area and len(images) > 1:
                        approx = width * height / (200 * 200 / (72 * 72))
                        if approx < DECORATIVE_AREA_SHARE * page_area:
                            continue
                    take(str(getattr(image, "name", "картинка")), image.data)
    except Exception as exc:  # noqa: BLE001 - картинки необязательны, текст решает
        errors.log_error(exc, f"картинки внутри {path.name}")
    # Крупные картинки первыми: в лимит попадают схемы и логотипы,
    # а не мелкая служебная графика в начале архива.
    candidates.sort(key=lambda item: item[0], reverse=True)
    total = 0
    for _area, name, blob, mime in candidates:
        if len(found) >= EMBEDDED_MAX_IMAGES or total + len(blob) > EMBEDDED_TOTAL_BYTES:
            skipped.append(name)
            continue
        found.append({"name": name, "data": blob, "mime": mime})
        total += len(blob)
    return found, skipped


def _document(result: Prepared, path: Path, data: bytes) -> None:
    """Достаёт текст документа, кладёт его в базу знаний и отдаёт модели выжимку."""
    kind = path.suffix.lower().strip(".")
    try:
        item = knowledge.add_file(path.name, data)
    except Exception as exc:  # noqa: BLE001 - файл в базе может оказаться непригодным
        reason = (exc.message if isinstance(exc, errors.TarsError)
                  else str(exc))
        errors.log_error(exc, f"вложение {path.name}")
        # Запись с причиной: поиск по номеру находит файл, а не пустоту.
        _index_unreadable(path.name, exc)
        result.notes.append(
            _note(f"Вложение: документ {path.name} не прочитан. {reason}", path)
        )
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_FAILED, kind, len(data),
            reason=_reason(exc)))
        return
    ocr = item.get("ocr") or {}
    note = _note(
        f"Вложение: документ добавлен в базу знаний, символов: {item['chars']}",
        path,
    )
    # Подсказка просьбы копии: суффикс указывает инструмент прямой дорогой.
    copy_hint = _copy_hint(path.suffix.lower())
    if copy_hint:
        note = f"{note}\n{copy_hint}"
    document_text = _document_digest(
        path, item.get("id"), _chat_model(result.chat_id))
    if document_text:
        note = f"{note}\n{document_text}"
    if ocr.get("note"):
        # «распознано N страниц из M»: иначе модель объявляет скан
        # прочитанным целиком, хотя читала только часть страниц.
        # «распознано N страниц из M» остаётся сведением, а остановка
        # называет причину: ход не должен выглядеть дочитанным, если
        # распознавание встало на ресурсе.
        tail = (" — остальные страницы без текста."
                if "остановка" not in ocr["note"]
                else " — чтение остановлено, страницы дальше не прочитаны.")
        note = f"{note}\n{ocr['note'].capitalize()}{tail}"
    # Полный текст вложений не обрезаем: иначе модель отвечает по части
    # документа и додумывает остальное.
    result.notes.append(note)
    # Картинки внутри документа прикладываем модели на просмотр: схемы,
    # скриншоты и логотипы из текста не прочитать, а при переработке
    # и точной копии их нужно учитывать. Пропуски называем по именам.
    embedded, skipped = embedded_images(path)
    for image in embedded:
        result.images.append(image)
        result.notes.append(_note(
            f"Вложение: из документа {path.name} извлечено изображение "
            f"{image['name']} и отправлено модели на просмотр "
            f"в исходном размере.", path))
    if skipped:
        result.notes.append(_note(
            f"Вложение: из документа {path.name} модели не отправлены "
            f"изображения по лимиту (больше {EMBEDDED_MAX_IMAGES} штук, "
            f"больше {EMBEDDED_MAX_BYTES // (1024 * 1024)} МБ или "
            f"больше {EMBEDDED_TOTAL_BYTES // (1024 * 1024)} МБ суммарно): "
            f"{', '.join(skipped[:EMBEDDED_MAX_IMAGES])}. "
            f"Остальные файлы документа она видит.", path))
    result.entries.append(ingest_report.entry(
        path.name, ingest_report.STATUS_READ, kind, len(data),
        chars=int(item.get("chars") or 0), pages=int(ocr.get("total") or 0),
        ocr=int(ocr.get("recognized") or 0), images=len(embedded),
        note=(ocr.get("note") or "")))
    if skipped:
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, "изображения в документе",
            len(skipped),
            reason="по лимиту: " + ", ".join(skipped[:EMBEDDED_MAX_IMAGES])))


def _full_text_limit(model_id: str = "") -> int:
    """Сколько знаков текста влезает в окно модели с запасом.

    Реальный лимит берём из каталога моделей (у современных моделей он
    миллионный), 131072 — только запасное значение. Меньше окна текст идёт
    целиком, больше — только тогда читаем порциями.
    """
    tokens = usage.context_limit(model_id or None)
    return max(0, int(tokens * 0.7 * 4))


def _chat_model(chat_id: Any) -> str:
    """Модель чата: нужна, чтобы понять, влезет ли текст в её окно."""
    if not chat_id:
        return ""
    row = db.fetch_one("SELECT model_id FROM chats WHERE id = ?", (chat_id,))
    return str((row or {}).get("model_id") or "")


def _document_digest(path: Path, item_id: Any = None,
                     model_id: str = "") -> str:
    """Отдаёт модели весь текст документа. Сбой чтения ход не ломает.

    Текст берём из базы знаний (item_id из add_file): повторный
    extract_text по скану запускал второе полное распознавание.
    """
    try:
        text = ""
        if item_id:
            full = knowledge.read_document(item_id)
            text = full.split("\n", 1)[1] if "\n" in full else full
        if not text.strip():
            text = knowledge.extract_text(path)
    except Exception as exc:  # noqa: BLE001 - текст мог не раскрыться, это не критично
        errors.log_error(exc, f"выжимка документа {path.name}")
        return ""
    body = text.strip()
    lines = len(body.splitlines())
    note = f"Документ целиком: {len(body)} символов, {lines} строк."
    if len(body) <= _full_text_limit(model_id):
        # Обычный файл целиком в сообщении. Как с ним работать, решает
        # правило памяти — его человек меняет фразой в чате, без кода.
        note += f"\nполный текст документа:\n{body}"
    else:
        # Файл больше окна модели: здесь нужна выжимка, а правило памяти
        # велит дочитать её порциями без запроса к человеку.
        note += f"\n{_digest(body)}"
    hint = _scan_hint(path, len(body))
    if hint:
        note = f"{note}\n{hint}"
    return note


def _scan_hint(path: Path, chars: int) -> str:
    """Мало текста у многостраничного PDF: это скан, слоя не хватило модели."""
    if chars >= SCAN_MIN_CHARS or path.suffix.lower() != ".pdf":
        return ""
    try:
        from pypdf import PdfReader

        pages = len(PdfReader(path.read_bytes()).pages)
    except Exception:  # noqa: BLE001 - счёт страниц подсказке не критичен
        return ""
    if pages < 2:
        return ""
    return (
        "Текста мало: возможно, это скан и распознавание не справилось. "
        "Читай документ инструментом doc_read_file или попроси точное "
        "распознавание."
    )


def _digest(text: str) -> str:
    """Выжимка для модели: начало документа и строки с реквизитами и деньгами.

    Выжимка не притворяется полным текстом: каждая обрезка называет точные
    размеры и путь до целого документа.
    """
    body = text.strip()
    head = body[:DIGEST_HEAD_CHARS]
    parts = [f"начало документа: {head}"]
    if len(body) > DIGEST_HEAD_CHARS:
        parts.append(
            f"выжимка: показано {DIGEST_HEAD_CHARS} знаков из {len(body)}, "
            f"осталось {len(body) - DIGEST_HEAD_CHARS} знаков, читайте "
            f"дальше: doc_read_file offset={DIGEST_HEAD_CHARS} или kb_read"
        )
        # Четыре куска по остатку: 25, 50, 75 и самый конец.
        tail = max(0, len(body) - DIGEST_HEAD_CHARS - DIGEST_SAMPLE_CHARS)
        samples: list[str] = []
        for index in range(1, DIGEST_SAMPLE_PARTS + 1):
            start = DIGEST_HEAD_CHARS + tail * index // DIGEST_SAMPLE_PARTS
            chunk = body[start:start + DIGEST_SAMPLE_CHARS].strip()
            if not chunk or chunk in head or chunk in samples:
                continue
            samples.append(chunk)
        if samples:
            parts.append(
                "фрагменты из середины и конца документа:\n"
                + "\n".join(f"- …{chunk}…" for chunk in samples)
            )
    shown, extra = _key_lines(body)
    if shown:
        block = (
            "строки с ИНН: плюс суммы, НМЦК, цены, стоимость, сроки и даты\n"
            + "\n".join(f"- {line}" for line in shown)
        )
        if extra:
            block += f"\nи ещё {extra} важных строк — читай документ инструментом"
        parts.append(block)
    return "\n".join(parts)


def _key_lines(body: str) -> tuple[list[str], int]:
    """Строки с деньгами, сроками и реквизитами: не больше предела, без повторов."""
    shown: list[str] = []
    seen: set[str] = set()
    extra = 0
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line in seen or not _KEY_LINE.search(line):
            continue
        seen.add(line)
        if len(shown) < KEY_LINE_LIMIT:
            # Строка короче предела: обрезка помечена, иначе важная сумма
            # выглядела бы оборванной молча.
            shown.append(line[:DIGEST_LINE_CHARS].rstrip()
                         + ("…" if len(line) > DIGEST_LINE_CHARS else ""))
        else:
            extra += 1
    return shown, extra
````

## File: tars/clock.py
````python
"""Часы программы: московское время фиксировано, время машины не важно.

Модель однажды назвала «сейчас 10:23 МСК», когда на часах было 13:17:
промпт собирали из локального времени компьютера. Здесь время всегда
считается от UTC плюс три часа, поэтому часы одинаковы на любой машине
и в любом часовом поясе.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3), name="MSK")

WEEKDAYS_RU = (
    "понедельник", "вторник", "среда", "четверг",
    "пятница", "суббота", "воскресенье",
)
MONTHS_RU = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def now_msk() -> datetime:
    """Текущее время по Москве: UTC плюс три часа, без привязки к машине."""
    return datetime.now(timezone.utc).astimezone(MSK)


def now_iso() -> str:
    """Время по Москве в формате ISO с смещением +03:00."""
    return now_msk().isoformat(timespec="seconds")


def msk_str(fmt: str = "%H:%M %d.%m.%Y") -> str:
    """Время по Москве заданным форматом."""
    return now_msk().strftime(fmt)


def now_line() -> str:
    """Строка часов для промпта: дата, день недели, время МСК и UTC машины.

    Без этой строки модель угадывает день недели и время из головы и
    уверенно ошибается в простых вещах. Функцию вызывают на каждом ходу
    заново: замороженные часы в промпте дают неверный отсчёт дедлайнов.
    """
    now = now_msk()
    return (
        f"Сейчас: {WEEKDAYS_RU[now.weekday()]}, {now.day} "
        f"{MONTHS_RU[now.month - 1]} {now.year} года. "
        f"Москва (МСК, UTC+3): {now:%H:%M}. "
        "Дату, день недели и время в ответах бери только отсюда. "
        "Часовые пояса пересчитывай от МСК арифметикой."
    )
````

## File: tars/commands.py
````python
"""Свои команды чата: имя и текст запроса (таблица chat_commands)."""

from __future__ import annotations

import re
from typing import Any

from . import db, errors

NAME_PATTERN = re.compile(r"^[a-zA-Zа-яА-Я0-9_-]+$")

# Имена встроенных команд чата: своя команда не может их заменить.
BUILTIN_NAMES = ("clear", "help", "skills", "agents")

NAME_LIMIT = 64
PROMPT_LIMIT = 4000


def check_name(name: str) -> str:
    """Проверяет имя команды и возвращает его без начального «/»."""
    cleaned = str(name or "").strip()
    if cleaned.startswith("/"):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        raise errors.TarsError("Укажите имя команды.", step="команды")
    if not NAME_PATTERN.match(cleaned):
        raise errors.TarsError(
            "Имя команды может содержать только буквы, цифры, «_» и «-».",
            step="команды",
        )
    if cleaned.lower() in BUILTIN_NAMES:
        raise errors.TarsError(
            f"Имя «{cleaned}» уже занято встроенной командой. Выберите другое имя.",
            step="команды",
        )
    if len(cleaned) > NAME_LIMIT:
        raise errors.TarsError(
            f"Имя команды длиннее {NAME_LIMIT} символов.", step="команды"
        )
    return cleaned


def check_prompt(prompt: str) -> str:
    """Проверяет текст запроса и возвращает его без лишних пробелов."""
    cleaned = str(prompt or "").strip()
    if not cleaned:
        raise errors.TarsError("Укажите текст команды.", step="команды")
    if len(cleaned) > PROMPT_LIMIT:
        raise errors.TarsError(
            f"Текст команды длиннее {PROMPT_LIMIT} символов.", step="команды"
        )
    return cleaned


def list_commands() -> list[dict[str, Any]]:
    return db.fetch_all("SELECT * FROM chat_commands ORDER BY name COLLATE NOCASE")


def get_command(name: str) -> dict[str, Any] | None:
    """Ищет команду по имени. Регистр букв и «/» в начале не важны."""
    cleaned = str(name or "").strip().lower().lstrip("/")
    if not cleaned:
        return None
    for row in db.fetch_all("SELECT * FROM chat_commands"):
        if str(row["name"]).lower() == cleaned:
            return row
    return None


def save_command(name: str, prompt: str, command_id: int | None = None) -> int:
    """Сохраняет команду. Повторное имя обновляет старую команду."""
    cleaned = check_name(name)
    text = check_prompt(prompt)
    if command_id:
        db.execute(
            "UPDATE chat_commands SET name = ?, prompt = ? WHERE id = ?",
            (cleaned, text, command_id),
        )
        return command_id
    taken = db.fetch_one(
        "SELECT id FROM chat_commands WHERE name = ? COLLATE NOCASE", (cleaned,)
    )
    if taken:
        db.execute(
            "UPDATE chat_commands SET name = ?, prompt = ? WHERE id = ?",
            (cleaned, text, taken["id"]),
        )
        return int(taken["id"])
    return db.execute(
        "INSERT INTO chat_commands (name, prompt) VALUES (?, ?)", (cleaned, text)
    )


def delete_command(command_id: int) -> None:
    db.execute("DELETE FROM chat_commands WHERE id = ?", (command_id,))
````

## File: tars/config.py
````python
"""Общие пути и настройки расположения данных TARS."""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent

if getattr(sys, "frozen", False):
    # Собранный TARS.exe: папка Data лежит рядом с программой.
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = PACKAGE_DIR.parent

DATA_DIR = APP_DIR / "Data"
DB_PATH = DATA_DIR / "tars.db"
SECRET_KEY_PATH = DATA_DIR / "secret.key"
LOG_PATH = DATA_DIR / "tars_error.log"
KEYS_ENV_PATH = APP_DIR / "keys.env"
STATIC_DIR = PACKAGE_DIR / "server" / "static"

PORT_RANGE = range(8000, 8051)
HOST = "0.0.0.0"
WINDOW_HOST = "127.0.0.1"

DEFAULT_MODEL = "z-ai/glm-5.3-flash"
DEFAULT_PROVIDER_NAME = "RouterAI"
DEFAULT_BASE_URL = "https://routerai.ru"

# Потолок шагов агента. Агент сам решает, когда закончить, поэтому запас
# большой: по 15 шагам длинные задачи не успевали и обрывались на середине.
# Потолок шагов одного хода: 150 шагов сжигали часы и деньги. Доводка до
# 60 плюс кэш повторов в ходе: одинаковый вызов второй раз не тащит
# документ заново. Предел достигается — программа собирает отчёт,
# «продолжай» продолжает работу.
AGENT_MAX_STEPS = 60
MEMORY_TOKEN_BUDGET = 6000
NETWORK_RETRIES = 3
NETWORK_PAUSE_SECONDS = 1.5
# Предел результата инструмента. Молчаливой обрезки нет: предел заведён
# только против аварийного вывода (миллионы знаков из архива), а пометка
# обрезки называет точные размеры и как дочитать остаток.
TOOL_RESULT_LIMIT = 20000000
# Фоновое слежение за API-ключом провайдера: пауза между проверками.
KEY_WATCH_PERIOD_SECONDS = 1800
APP_VERSION = "1.0.0"
# Префикс статики с версией: после обновления программы URL меняются,
# и браузер не отдаёт старые файлы интерфейса из кэша.
STATIC_PREFIX = f"/app-{APP_VERSION}"
APP_STAGE = 5
ACTIVE_PORT = 0


def ensure_dirs() -> None:
    """Создаёт папку Data и её подпапки, если их нет."""
    for path in (
        DATA_DIR,
        DATA_DIR / "artifacts",
        DATA_DIR / "fonts",
        DATA_DIR / "stamps",
        DATA_DIR / "tools",
        DATA_DIR / "staff_docs",
        DATA_DIR / "kb",
        DATA_DIR / "ocr",
        DATA_DIR / "archives",
        DATA_DIR / "previews",
        DATA_DIR / "reports",
        DATA_DIR / "shell_output",
    ):
        path.mkdir(parents=True, exist_ok=True)


_online_lock = threading.Lock()
_online_cache: tuple[float, bool] = (0.0, True)


def online(timeout: float = 2.0) -> bool:
    """Проверяет выход в интернет. Ответ запоминается на 10 секунд."""
    global _online_cache
    now = time.monotonic()
    with _online_lock:
        checked, result = _online_cache
        if now - checked < 10.0:
            return result
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=timeout):
            answer = True
    except OSError:
        answer = False
    with _online_lock:
        _online_cache = (time.monotonic(), answer)
    return answer


def find_free_port(host: str = WINDOW_HOST, ports: range = PORT_RANGE) -> int:
    """Возвращает первый свободный порт из диапазона."""
    del host  # проверяем wildcard-адрес: он видит занятость любым слушателем
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            # Без SO_REUSEADDR: на Windows этот флаг позволяет занять
            # порт, который уже слушает другая программа, и проверка
            # соврёт. Порт из TIME_WAIT тоже не подходит: его пропускаем.
            # Адрес 0.0.0.0, а не 127.0.0.1: занятый одним адресом порт
            # на 127.0.0.1 выглядит свободным, а серверу нужен 0.0.0.0.
            try:
                sock.bind(("0.0.0.0", port))
            except OSError:
                continue
            return port
    raise RuntimeError(
        "Все порты 8000-8050 заняты. Освободите порт и нажмите «Повторить»."
    )
````

## File: tars/connect.py
````python
"""Подключение телефона: адреса, QR-коды, PIN и токены сессии."""

from __future__ import annotations

import base64
import io
import secrets
import socket
import threading
import time
from typing import Any

from . import config, db

PIN_KEY = "connect_pin"
TOKEN_COOKIE = "tars_session"
TOKEN_HEADER = "x-tars-token"
TOKEN_TTL_SECONDS = 30 * 24 * 3600
LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost", "")

_tokens: dict[str, float] = {}
_lock = threading.Lock()
# Список адресов живёт в кэше: gethostbyname_ex на некоторых машинах
# отвечает секундами, а экран QR должен открываться быстро.
_ips_cache: tuple[float, list[str]] = (0.0, [])
IPS_CACHE_SECONDS = 10.0


def local_ips() -> list[str]:
    """Адреса этого компьютера в локальной сети. Первый — адрес интернет-канала."""
    global _ips_cache
    now = time.monotonic()
    if now - _ips_cache[0] < IPS_CACHE_SECONDS and _ips_cache[1]:
        return list(_ips_cache[1])
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        found.append(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    try:
        for item in socket.gethostbyname_ex(socket.gethostname())[2]:
            if item not in found:
                found.append(item)
    except OSError:
        pass
    clean = []
    for item in found:
        if ":" in item or item.startswith("127.") or item in clean:
            continue
        clean.append(item)
    _ips_cache = (time.monotonic(), list(clean))
    return clean


def qr_hosts() -> list[str]:
    """Адреса этого компьютера для QR-кода: только локальная сеть.

    Адрес 127.0.0.1 и имя localhost в QR попадать не должны: телефон,
    открыв такой адрес, обращается к самому себе и получает белый экран.
    Если адресов локальной сети нет, список остаётся пустым.
    """
    hosts: list[str] = []
    for item in local_ips():
        text = str(item or "").strip()
        if not text or ":" in text or text.startswith("127."):
            continue
        if text.lower() in ("localhost", "::1", "::"):
            continue
        if text not in hosts:
            hosts.append(text)
    return hosts


def _setting(key: str) -> str:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    return str((row or {}).get("value") or "")


def _save_setting(key: str, value: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
    )


def ensure_pin() -> str:
    """Создаёт 4-значный PIN при первом запуске и возвращает его."""
    pin = _setting(PIN_KEY)
    if len(pin) == 4 and pin.isdigit():
        return pin
    pin = f"{secrets.randbelow(10000):04d}"
    _save_setting(PIN_KEY, pin)
    return pin


def pin_mask() -> str:
    """Маска PIN для показа: сами цифры не раскрываются."""
    pin = ensure_pin()
    return "*" * len(pin)


def set_pin(code: str) -> str:
    """Меняет PIN. Прежние токены перестают работать."""
    value = str(code or "").strip()
    if len(value) != 4 or not value.isdigit():
        from . import errors

        raise errors.TarsError(
            "PIN состоит ровно из четырёх цифр, например 4821.", step="PIN"
        )
    _save_setting(PIN_KEY, value)
    clear_tokens()
    return value


def check_pin(code: str) -> bool:
    return str(code or "").strip() == ensure_pin()


def issue_token() -> str:
    token = secrets.token_urlsafe(24)
    with _lock:
        _tokens[token] = time.time()
    return token


def verify_token(token: str | None) -> bool:
    if not token:
        return False
    with _lock:
        created = _tokens.get(str(token))
        if created is None:
            return False
        if time.time() - created > TOKEN_TTL_SECONDS:
            _tokens.pop(str(token), None)
            return False
    return True


def clear_tokens() -> None:
    with _lock:
        _tokens.clear()


def token_count() -> int:
    with _lock:
        return len(_tokens)


def is_local_host(host: str | None) -> bool:
    """Проверяет, что запрос пришёл с этого компьютера."""
    text = str(host or "").strip().lower()
    return text in LOCAL_HOSTS or text.startswith("127.")


def cookie_header(token: str) -> str:
    return f"{TOKEN_COOKIE}={token}; Path=/; SameSite=Lax"


def qr_svg(payload: str) -> str:
    """QR-код как SVG: чёткий на любом экране."""
    import qrcode
    from qrcode.image.svg import SvgPathImage

    image = qrcode.make(payload, image_factory=SvgPathImage, box_size=10, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    text = buffer.getvalue().decode("utf-8")
    if "xmlns" not in text:
        text = text.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    return text


def qr_png_base64(payload: str) -> str:
    """QR-код как PNG в data-url: универсально для тегов img."""
    import qrcode

    image = qrcode.make(payload, box_size=10, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return "data:image/png;base64," + encoded


def qr_pair(payload: str) -> dict[str, str]:
    return {"payload": payload, "svg": qr_svg(payload), "data_url": qr_png_base64(payload)}


def window_url(port: int) -> str:
    return f"http://{config.WINDOW_HOST}:{port}/"


def lan_url(port: int, ip: str) -> str:
    return f"http://{ip}:{port}/"


def summary() -> dict[str, Any]:
    """Короткое состояние для экрана «Подключение телефона»."""
    return {
        "port": int(getattr(config, "ACTIVE_PORT", 0) or 0),
        "ips": local_ips(),
        "pin_set": bool(ensure_pin()),
        "sessions": token_count(),
    }
````

## File: tars/custom_tools.py
````python
"""Свои инструменты: имя, описание и запрос для модели (таблица custom_tools).

Инструмент не выполняет код. Он только говорит модели, что сделать:
обработчик возвращает инструкцию, а работу выполняют обычные инструменты.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors

NAME_PATTERN = re.compile(r"^[A-Za-zА-Яа-я0-9_-]+$")
NAME_LIMIT = 64
PROMPT_LIMIT = 4000


def _clean_name(name: str) -> str:
    """Проверяет имя инструмента и возвращает его без начального «/»."""
    from . import tools

    cleaned = str(name or "").strip()
    if cleaned.startswith("/"):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        raise errors.TarsError("Укажите имя инструмента.", step="инструменты")
    if not NAME_PATTERN.match(cleaned):
        raise errors.TarsError(
            "Имя инструмента может содержать только буквы, цифры, «_» и «-».",
            step="инструменты",
        )
    if len(cleaned) > NAME_LIMIT:
        raise errors.TarsError(
            f"Имя инструмента длиннее {NAME_LIMIT} символов.", step="инструменты"
        )
    if tools.REGISTRY.get(cleaned) is not None:
        raise errors.TarsError(
            f"Имя «{cleaned}» уже занято встроенным инструментом. "
            "Выберите другое имя.",
            step="инструменты",
        )
    return cleaned


def check_prompt(prompt: str) -> str:
    cleaned = str(prompt or "").strip()
    if not cleaned:
        raise errors.TarsError(
            "Укажите, что инструмент должен делать.", step="инструменты"
        )
    if len(cleaned) > PROMPT_LIMIT:
        raise errors.TarsError(
            f"Описание работы длиннее {PROMPT_LIMIT} символов.", step="инструменты"
        )
    return cleaned


def list_tools() -> list[dict[str, Any]]:
    return db.fetch_all("SELECT * FROM custom_tools ORDER BY name COLLATE NOCASE")


def get_tool(name: str) -> dict[str, Any] | None:
    cleaned = str(name or "").strip().lower().lstrip("/")
    if not cleaned:
        return None
    for row in list_tools():
        if str(row["name"]).lower() == cleaned:
            return row
    return None


def get_tool_by_id(tool_id: int) -> dict[str, Any] | None:
    return db.fetch_one("SELECT * FROM custom_tools WHERE id = ?", (tool_id,))


def save_tool(
    name: str,
    description: str,
    prompt: str,
    read_only: bool = False,
    tool_id: int | None = None,
) -> int:
    """Сохраняет свой инструмент. Повторное имя обновляет старый инструмент."""
    cleaned = _clean_name(name)
    text = check_prompt(prompt)
    note = str(description or "").strip()
    if tool_id:
        db.execute(
            "UPDATE custom_tools SET name = ?, description = ?, prompt = ?, "
            "read_only = ? WHERE id = ?",
            (cleaned, note, text, 1 if read_only else 0, tool_id),
        )
        return tool_id
    taken = get_tool(cleaned)
    if taken:
        db.execute(
            "UPDATE custom_tools SET name = ?, description = ?, prompt = ?, "
            "read_only = ? WHERE id = ?",
            (cleaned, note, text, 1 if read_only else 0, taken["id"]),
        )
        return int(taken["id"])
    return db.execute(
        "INSERT INTO custom_tools (name, description, prompt, read_only) "
        "VALUES (?, ?, ?, ?)",
        (cleaned, note, text, 1 if read_only else 0),
    )


def delete_tool(tool_id: int) -> None:
    db.execute("DELETE FROM custom_tools WHERE id = ?", (tool_id,))


def make_handler(name: str, description: str, prompt: str):
    """Возвращает обработчик, который отдаёт модели инструкцию с запросом."""

    def handler(args: dict[str, Any]) -> str:
        return (
            f"Инструмент «{name}»: {description or 'без описания'}. "
            f"Выполни по шагам: {prompt}"
        )

    return handler


def load_into(registry) -> int:
    """Добавляет сохранённые инструменты в реестр. Занятые имена не трогает."""
    from . import tools

    added = 0
    for row in list_tools():
        if registry.get(row["name"]) is not None:
            continue
        registry.register(
            tools.Tool(
                name=row["name"],
                description=str(row["description"] or "")[:500],
                parameters={"type": "object", "properties": {}},
                handler=make_handler(
                    row["name"], row["description"], row["prompt"]
                ),
                dangerous=False,
                read_only=bool(row["read_only"]),
                kind="custom",
            )
        )
        added += 1
    return added
````

## File: tars/db.py
````python
"""SQLite: схема всех таблиц плана и тонкие хелперы доступа."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from . import config

def fold(value: Any) -> Any:
    """Регистр Юникода для поиска: LIKE в SQLite склоняет только ASCII."""
    return value.casefold() if isinstance(value, str) else value


SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_ingest (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    report TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS chat_commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    prompt TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS custom_tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    prompt TEXT NOT NULL,
    read_only INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS secrets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    value_enc TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key_secret TEXT,
    is_active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id INTEGER,
    model_id TEXT NOT NULL,
    name TEXT,
    context_length INTEGER,
    input_modalities TEXT,
    output_modalities TEXT,
    description TEXT,
    cached_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_models_model_id ON models(model_id, provider_id);

CREATE TABLE IF NOT EXISTS memory_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'chat',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    content TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS deleted_memory (
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (kind, name)
);

CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT 'Новый чат',
    mode TEXT NOT NULL DEFAULT 'do',
    depth TEXT NOT NULL DEFAULT 'fast',
    model_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT,
    reasoning TEXT,
    tool_name TEXT,
    tool_args TEXT,
    tool_result TEXT,
    steps TEXT,
    attachments TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);

CREATE TABLE IF NOT EXISTS kb_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    text TEXT,
    entity_type TEXT,
    entity_id INTEGER,
    file_path TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    position TEXT,
    passport_series TEXT,
    passport_number TEXT,
    passport_issued_by TEXT,
    passport_issued_at TEXT,
    passport_code TEXT,
    birth_date TEXT,
    phone TEXT,
    car TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS employee_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    doc_type TEXT,
    title TEXT,
    file_path TEXT,
    issued_at TEXT,
    expires_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS stamps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    file_path TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS warehouse (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'шт',
    quantity REAL NOT NULL DEFAULT 0,
    min_quantity REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS rostender_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL,
    params TEXT,
    response TEXT,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS mail_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    login_secret TEXT,
    password_secret TEXT,
    imap_host TEXT NOT NULL DEFAULT 'imap.yandex.ru',
    imap_port INTEGER NOT NULL DEFAULT 993,
    smtp_host TEXT NOT NULL DEFAULT 'smtp.yandex.ru',
    smtp_port INTEGER NOT NULL DEFAULT 465,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS mail_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    enabled INTEGER NOT NULL DEFAULT 0,
    send_time TEXT NOT NULL DEFAULT '09:00',
    days TEXT NOT NULL DEFAULT '1,2,3,4,5',
    last_run TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    kind TEXT,
    file_name TEXT,
    file_path TEXT,
    mime TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS doc_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    file_name TEXT,
    file_path TEXT,
    placeholders TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

/* Расход контекста по чату: последние токены запроса и накопные токены ответа. */
CREATE TABLE IF NOT EXISTS chat_usage (
    chat_id INTEGER PRIMARY KEY,
    prompt INTEGER NOT NULL DEFAULT 0,
    completion INTEGER NOT NULL DEFAULT 0,
    reasoning INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

/* Цены моделей провайдера: рубли за токен входа и выхода. */
CREATE TABLE IF NOT EXISTS model_prices (
    model_id TEXT PRIMARY KEY,
    prompt REAL NOT NULL DEFAULT 0,
    completion REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

/* Список задач чата: план большой работы и отметки о сделанном. */
CREATE TABLE IF NOT EXISTS chat_todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

/* Слежение за закупками: слова или шаблон, частота проверки, что уже показано. */
CREATE TABLE IF NOT EXISTS tender_watches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    query TEXT,
    template_id TEXT,
    region TEXT,
    frequency TEXT NOT NULL DEFAULT 'daily',
    email INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    seen TEXT,
    new_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def connect() -> sqlite3.Connection:
    """Возвращает единственное соединение с базой и создаёт её при первом вызове."""
    global _conn
    with _lock:
        if _conn is None:
            config.ensure_dirs()
            _conn = sqlite3.connect(
                str(config.DB_PATH), check_same_thread=False, timeout=15
            )
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.execute("PRAGMA foreign_keys=ON")
            # fold() в SQL: поиск по сообщениям не зависит от регистра русского текста.
            _conn.create_function("fold", 1, fold)
            _conn.executescript(SCHEMA)
            apply_migrations(_conn)
            _conn.commit()
        return _conn


def init_db() -> sqlite3.Connection:
    return connect()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _ensure_columns(conn: sqlite3.Connection, table: str, extra: dict[str, str]) -> None:
    """Добавляет недостающие столбцы. Повторный запуск ничего не меняет."""
    have = _columns(conn, table)
    for name, ddl in extra.items():
        if name not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Достраивает таблицы этапов 2 и 3, если этап 1 создал их неполными."""
    _ensure_columns(conn, "employees", {"birth_date": "birth_date TEXT"})
    _ensure_columns(
        conn,
        "employee_docs",
        {"issued_at": "issued_at TEXT", "expires_at": "expires_at TEXT"},
    )
    _ensure_columns(conn, "stamps", {"kind": "kind TEXT"})
    _ensure_columns(conn, "kb_items", {"mime": "mime TEXT"})
    _ensure_columns(conn, "messages", {"attachments": "attachments TEXT",
                                   "reasoning": "reasoning TEXT"})
    # Денежный расход чата накопом: цена хода из pricing добавляется к итогу.
    _ensure_columns(conn, "chat_usage", {"cost": "cost REAL NOT NULL DEFAULT 0"})
    _ensure_columns(
        conn,
        "artifacts",
        {"title": "title TEXT", "size": "size INTEGER", "chat_title": "chat_title TEXT"},
    )


def reset() -> None:
    """Закрывает соединение. Нужно только тестам."""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None


def fetch_all(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    conn = connect()
    with _lock:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def fetch_one(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    rows = fetch_all(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple = ()) -> int:
    """Выполняет запрос и возвращает lastrowid (0 для не-INSERT)."""
    conn = connect()
    with _lock:
        cur = conn.execute(sql, params)
        conn.commit()
        return int(cur.lastrowid or 0)


def scalar(sql: str, params: tuple = ()) -> Any:
    row = fetch_one(sql, params)
    if row is None:
        return None
    return next(iter(row.values()))


# «auto» хранится в той же колонке free text, миграция базы не нужна.
DEPTH_VALUES = ("fast", "deep", "auto")


def set_chat_depth(chat_id: int, depth: str) -> None:
    """Сохраняет глубину анализа чата: fast, deep или auto."""
    if depth not in DEPTH_VALUES:
        raise ValueError(f"Глубина анализа одна из {DEPTH_VALUES}, получено {depth!r}")
    execute(
        "UPDATE chats SET depth = ?, updated_at = datetime('now') WHERE id = ?",
        (depth, chat_id),
    )


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def db_size_bytes() -> int:
    try:
        return Path(config.DB_PATH).stat().st_size
    except OSError:
        return 0
````

## File: tars/depth_pick.py
````python
"""Глубина размышлений на каждый ход: сначала правила, для неясного — модель.

Каждое сообщение человека проходим двумя ступенями. Сначала правила:
тендеры, закупки, почта, документы, числа, сроки и длинное сообщение сами
говорят, что быстрого ответа не хватит; приветствие, короткий вопрос,
«стоп» и подтверждение говорят, что размышления не нужны. Неясное
сообщение отдаём маленькой модели-классификатору. Любой сбой
классификатора возвращает выбор по правилам: ход не ломается, а причина
выбора доходит до интерфейса строкой «классификатор недоступен».

Точка подключения агента: resolve_turn_depth(chat_depth, user_text).
Глубина «auto» в настройках чата отдаёт выбор программе, «fast» и «deep»
ставит человек, и программа их не трогает.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from . import config, db, errors, providers

FAST = "fast"
DEEP = "deep"
AUTO = "auto"

# Те же значения принимает колонка chats.depth и маршрут анализа.
DEPTH_VALUES = (FAST, DEEP, AUTO)

# Границы неоднозначного сообщения. Короткое решают правила (приветствие,
# подтверждение), длинное — правило длины, а между ними помогает
# классификатор.
VAGUE_MIN = 20
VAGUE_MAX = 400

# Сообщение длиннее этого — работа, быстрый ответ не справится.
LONG_TEXT = 400
# Три разных числа или даты: пересчёт, сверка, разбор цифр.
DEEP_NUMBERS = 3
# Сколько слов причины просим у классификатора.
CLASSIFIER_REASON_WORDS = 8
# Сколько символов сообщения уходит классификатору: дальше текст бесполезен.
CLASSIFIER_TEXT_LIMIT = 2000
# Ответ классификатора — одно слово и одна строка причины.
CLASSIFIER_MAX_TOKENS = 120

# Ключ настройки с моделью-классификатора. Админ меняет его в Настройках.
# По умолчанию берём модель по умолчанию программы: она самая дешёвая в
# каталоге (config.DEFAULT_MODEL), отдельный ключ позволяет поставить
# другую мелкую модель.
CLASSIFIER_MODEL_KEY = "DEPTH_CLASSIFIER_MODEL"
DEFAULT_CLASSIFIER_MODEL = config.DEFAULT_MODEL

CLASSIFIER_SYSTEM = (
    "Ты классификатор. Ответь строго одним словом: fast или deep. "
    "deep — если сообщение про тендеры, закупки, почту, документы, числа, "
    "дедлайны или многошаговую работу. Второй строкой — причина до 8 слов "
    "на русском."
)

# Причина работы: слово-маркер и короткая русская фраза для интерфейса.
# Порядок важен: «проверь почту» должен попасть в почту, а не в «документ».
DEEP_MARKS = (
    ("проверь почту", "работа с почтой"),
    ("отправь письмо", "письмо"),
    ("тендер", "разбор закупки"),
    ("закупк", "разбор закупки"),
    ("извещени", "разбор закупки"),
    ("конкурс", "разбор закупки"),
    ("торги", "разбор закупки"),
    ("заявк", "заявка"),
    ("почт", "работа с почтой"),
    ("писем", "работа с почтой"),
    ("письмо", "работа с почтой"),
    ("документ", "разбор документа"),
    ("дедлайн", "сроки и дедлайн"),
    ("счет", "счёт и расчёт"),
    ("счёт", "счёт и расчёт"),
    ("разбери", "разбор задания"),
    ("проанализируй", "разбор задания"),
    ("сравни", "сравнение"),
    ("пересчитай", "пересчёт чисел"),
)

# Приветствия, болтовня и короткие реакции: фразы длинные, поэтому
# совпадение по подстроке безопасно.
FAST_MARKS = (
    "привет", "здравствуй", "добрый день", "доброе утро", "добрый вечер",
    "доброй ночи", "как дела", "как жизнь", "что нового", "как ты",
    "спасибо", "пожалуйста", "отлично", "хорошо", "понятно", "молодец",
    "круто", "ясно", "забудь", "не надо", "не нужно", "отмена",
)

# Короткие слова-реакции: совпадение только целиком, иначе «нет» находит
# себя в «интернет», а «сток» — в «источник».
FAST_WORDS = (
    "да", "нет", "ага", "ок", "окей", "хай", "ку", "стоп", "стой",
    "хватит", "дальше", "давай", "согласен", "подтверждаю", "конечно",
    "разумеется", "продолжай", "продолжи", "го",
)

# Слова просьбы: сами по себе слабый сигнал, им нужен классификатор,
# но при сбое классификатора они тянут на глубокий разбор.
ASK_MARKS = ("нужно", "надо", "сделай", "помоги", "можешь", "хочу")

TIME_MARK = re.compile(r"\b[0-2]?\d[:.]\d{2}\b")
DATE_MARK = re.compile(
    r"\b\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\b"
    r"|\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа"
    r"|сентября|октября|ноября|декабря)\b"
)
NUMBER_MARK = re.compile(r"\d+")
FAST_WORD_MARK = re.compile(
    r"\b(?:" + "|".join(FAST_WORDS) + r")\b", re.IGNORECASE
)
QUESTION_MARK = "?"


def _clean(text: Any) -> str:
    """Текст сообщения одной строкой: правила считают символы и подстроки."""
    return str(text or "").strip()


def _has_attachments(attachments: Any) -> bool:
    """Вложение в ходу: флаг, список файлов или строка с именем."""
    if attachments is None or attachments is False:
        return False
    if isinstance(attachments, (bool, int, float)):
        return bool(attachments)
    if isinstance(attachments, (list, tuple, set, dict, str)):
        return bool(attachments)
    return bool(attachments)


def _count_marks(text: str) -> set[str]:
    """Числа и даты как отдельные единицы: дата не разбивается на числа.

    «20.10 до 16:00» даёт три единицы: дату и два числа времени.
    """
    dates = {str(item) for item in DATE_MARK.findall(text)}
    rest = NUMBER_MARK.findall(DATE_MARK.sub(" ", text))
    return dates | set(rest)


def _weak_deep(text: str) -> bool:
    """Слабый сигнал работы: без классификатора лучше не отвечать быстро."""
    low = text.lower()
    return (
        len(_count_marks(text)) >= 2
        or len(text) > 150
        or any(mark in low for mark in ASK_MARKS)
    )


def _fast_verdict(text: str) -> tuple[str, str] | None:
    """Быстрый ответ: приветствие, реакция, короткий вопрос."""
    low = text.lower()
    for mark in FAST_MARKS:
        if mark in low:
            return (FAST, "приветствие или короткая реплика")
    if FAST_WORD_MARK.search(low):
        return (FAST, "короткая команда или подтверждение")
    if QUESTION_MARK in text and len(text) < VAGUE_MIN:
        return (FAST, "короткий вопрос")
    return None


def _deep_verdict(text: str) -> tuple[str, str] | None:
    """Глубокий разбор: маркеры работы, срок, числа, длина."""
    low = text.lower()
    for mark, reason in DEEP_MARKS:
        if mark in low:
            return (DEEP, reason)
    if TIME_MARK.search(text) and (DATE_MARK.search(text) or " до " in low):
        return (DEEP, "срок и время")
    if len(_count_marks(text)) >= DEEP_NUMBERS:
        return (DEEP, "много чисел и дат")
    if len(text) > LONG_TEXT:
        return (DEEP, "длинное сообщение")
    return None


def _rule_verdict(
    text: str,
    attachments: Any = None,
    quote_only: bool = False,
) -> tuple[str, str] | None:
    """Ответ правил или None, когда правила молчат.

    quote_only — сообщение это цитата прошлого результата инструмента.
    Ключевое слово в цитате не повод включать размышления, поэтому цитата
    всегда отвечает быстро.
    """
    if quote_only:
        return (FAST, "цитата прошлого результата")
    if not text:
        return (FAST, "пустое сообщение")
    if _has_attachments(attachments):
        return (DEEP, "вложение в сообщении — нужен разбор")
    deep = _deep_verdict(text)
    if deep is not None:
        return deep
    return _fast_verdict(text)


def needs_classifier(
    text: str,
    attachments: Any = None,
    quote_only: bool = False,
) -> bool:
    """Нужен ли классификатор: правила молчат и сообщение не короткое.

    Короткое сообщение без маркеров — это «да», «ок» и подобное, ему
    правила уже ответили. Длинное правило длины тоже решило.
    """
    clean = _clean(text)
    if _rule_verdict(clean, attachments, quote_only) is not None:
        return False
    return VAGUE_MIN <= len(clean) <= VAGUE_MAX


# Имя из задачи: тесты и вызывающий код спрашивают NEEDS_CLASSIFIER(text).
NEEDS_CLASSIFIER = needs_classifier


def classifier_model() -> str:
    """Модель-классификатор: настройка DEPTH_CLASSIFIER_MODEL или модель
    программы по умолчанию."""
    row = db.fetch_one(
        "SELECT value FROM settings WHERE key = ?", (CLASSIFIER_MODEL_KEY,)
    )
    saved = str((row or {}).get("value") or "").strip()
    return saved or DEFAULT_CLASSIFIER_MODEL


def parse_classifier_answer(answer: Any) -> tuple[str, str]:
    """Разбор ответа классификатора: первое слово fast или deep, вторая
    строка — причина. Всё остальное считается сбоем."""
    lines = [line.strip() for line in str(answer or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        raise ValueError("классификатор вернул пустой ответ")
    first = lines[0].lower().lstrip("*`#>_- \t")
    if first.startswith(FAST):
        depth = FAST
    elif first.startswith(DEEP):
        depth = DEEP
    else:
        raise ValueError(
            f"классификатор ответил не словом fast или deep: {lines[0][:40]}"
        )
    reason = lines[1] if len(lines) > 1 else ""
    words = reason.split()
    return depth, " ".join(words[:CLASSIFIER_REASON_WORDS])


def classify_depth_via_model(text: str) -> tuple[str, str]:
    """Спрашивает маленькую модель: fast или deep плюс причина.

    Инструменты не запрашиваем, вывод короткий, температура ноль: решает
    классификатор, а не фантазия модели. Ошибка провайдера, пустой ответ и
    ответ не словом fast/deep — исключение, вызывающий код переходит на
    правила.
    """
    clean = _clean(text)
    if not clean:
        raise ValueError("классификатору передали пустое сообщение")
    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки.", step="размышления"
        )
    model = classifier_model()
    if not model:
        raise errors.TarsError(
            "Модель-классификатор не выбрана в Настройках.", step="размышления"
        )
    result = providers.chat(
        provider,
        model,
        [
            {"role": "system", "content": CLASSIFIER_SYSTEM},
            {"role": "user", "content": clean[:CLASSIFIER_TEXT_LIMIT]},
        ],
        reasoning_effort="none",
        temperature=0,
        max_tokens=CLASSIFIER_MAX_TOKENS,
    )
    return parse_classifier_answer(result.text)


def _rules_only(text: str) -> tuple[str, str]:
    """Консервативный выбор без классификатора.

    Слабый сигнал работы (числа, просьба, длинный текст) тянет на глубокий
    разбор: пропустить закупку хуже, чем подумать лишние секунды. Слабого
    сигнала нет — отвечаем быстро.
    """
    reason = "классификатор недоступен — выбрано по правилам"
    if _weak_deep(text):
        return (DEEP, reason)
    return (FAST, reason)


def pick_depth(
    text: str,
    *,
    classifier: Callable[[str], tuple[str, str]] | None = None,
    attachments: Any = None,
    quote_only: bool = False,
) -> tuple[str, str]:
    """Выбирает глубину размышлений для одного сообщения.

    Возвращает («fast»|«deep», причина). Причина — короткая русская фраза
    для интерфейса. Правила решают всегда, кроме неоднозначного сообщения:
    его отдаём функции classifier. Любая ошибка classifier возвращает
    консервативный выбор по правилам с причиной про отказ классификатора.

    classifier — вызываемая функция вида (text) -> (fast|deep, причина).
    Без неё программа работает по одним правилам. В продакшене агент
    передаёт classify_depth_via_model, тесты — заглушку.

    attachments — вложения этого хода: флаг, список файлов или строка.
    Вложение в непустом сообщении значит разбор файла, это глубокий ход.

    quote_only=True — сообщение это цитата прошлого результата инструмента.
    Ключевое слово внутри цитаты не повод включать размышления, поэтому
    цитата всегда отвечает быстро.
    """
    clean = _clean(text)
    verdict = _rule_verdict(clean, attachments, quote_only)
    if verdict is not None:
        return verdict
    if not needs_classifier(clean, attachments, quote_only):
        # Правила молчат и сообщение вне границ неоднозначного: короткая
        # реплика без смысла, классификатор тут не поможет.
        return (FAST, "непонятное сообщение — быстрый ответ")
    if classifier is None:
        return _rules_only(clean)
    try:
        depth, reason = classifier(clean)
    except Exception as exc:  # noqa: BLE001 - сбой классификатора не ломает ход
        errors.log_error(exc, "классификатор глубины")
        return _rules_only(clean)
    depth = str(depth or "").strip().lower()
    if depth not in (FAST, DEEP):
        return _rules_only(clean)
    reason = " ".join(str(reason or "").split())[:160]
    message = "неоднозначное сообщение — уточнил классификатор"
    return (depth, f"{message}: {reason}" if reason else message)


def resolve_turn_depth(
    chat_depth: str,
    user_text: str,
    *,
    classifier: Callable[[str], tuple[str, str]] | None = None,
    attachments: Any = None,
    quote_only: bool = False,
) -> tuple[str, str]:
    """Точка подключения агента: глубина размышлений на этот ход.

    «auto» в настройках чата — программа выбирает сама по сообщению
    (правила, для неясного — маленькая модель). «fast» и «deep» ставит
    человек, их не трогаем. Возвращает («fast»|«deep», причина).
    """
    saved = str(chat_depth or FAST).strip().lower()
    if saved not in DEPTH_VALUES:
        saved = FAST
    if saved != AUTO:
        return saved, "выбрано вручную"
    return pick_depth(
        user_text,
        classifier=classifier or classify_depth_via_model,
        attachments=attachments,
        quote_only=quote_only,
    )


def event_payload(depth: str, reason: str, auto: bool = False) -> dict[str, Any]:
    """Событие для интерфейса: какую глубину выбрали и почему.

    Форма события: {"type": "depth", "depth": "deep", "reason": "разбор
    закупки", "auto": true}. Агент отправляет его одним вызовом на каждом
    ходу, интерфейс показывает причину подсказкой у выбора анализа.
    """
    return {
        "type": "depth",
        "depth": depth if depth in (FAST, DEEP) else FAST,
        "reason": str(reason or ""),
        "auto": bool(auto),
    }
````

## File: tars/doc97.py
````python
"""Старый Word (DOC, Word 97-2003): текст из OLE-контейнера по кускам.

Файл DOC — это составной файл OLE: внутри лежит поток WordDocument с
текстом и поток с таблицей кусков (CLX). Просто вынуть печатные строки из
двоичного потока нельзя: документ лежит вперемешку с полями,
колонтитулами и служебными записями, поэтому читаем таблицу кусков и
берём из каждого куска его символы. Дословность полная, кодировку
определяем сами.
"""

from __future__ import annotations

import io
import struct
from pathlib import Path
from typing import Any

from . import errors

# fcClx — начало таблицы кусков в потоке таблицы, lcbClx — её длина.
FIB_CLX_OFFSET = 0x01A2
FIB_CLX_SIZE = 0x01A6
# Какой поток держит таблицу, Word не обещает: часть файлов пишет 0Table.
TABLE_STREAMS = ("1Table", "0Table")
TEXT_STREAM = "WordDocument"
# Два верхних бита описания куска заняты признаками, а не позицией в
# потоке: без маски позиция уезжает за конец файла.
PIECE_FLAGS = 0xC0000000
PIECE_OFFSET_MASK = 0x3FFFFFFF
TKP_MARKER = 0x02
PRC_MARKER = 0x01
# Служебные символы Word: абзац 0x0D, перенос 0x0B, страница 0x0C,
# граница ячейки 0x07. Без перевода весь документ ложится одной строкой.
_MARKS = {"\r": "\n", "\x0b": "\n", "\x0c": "\n", "\x07": "\t"}


def _stream_bytes(container: Any, name: str) -> bytes | None:
    """Байты потока или None: контейнер мог собраться без него."""
    try:
        with container.openstream(name) as handle:
            return handle.read()
    except Exception:  # noqa: BLE001 - нет потока: это причина отказа
        return None


def read(source: str | Path | bytes) -> str:
    """Текст DOC: имя файла или его байты. Не прочитался — причина."""
    import olefile

    if isinstance(source, (str, Path)):
        path = Path(source)
        try:
            container = olefile.OleFileIO(str(path))
        except Exception as exc:  # noqa: BLE001 - OLE бывает битым
            raise errors.TarsError(
                f"Файл {path.name} не читается как DOC: {type(exc).__name__}: "
                f"{exc}. Сохраните документ как DOCX в Word и пришлите снова.",
                step="чтение файла",
            ) from exc
        name = path.name
    else:
        try:
            container = olefile.OleFileIO(io.BytesIO(source))
        except Exception as exc:  # noqa: BLE001 - OLE бывает битым
            raise errors.TarsError(
                f"Файл DOC не читается: {type(exc).__name__}: {exc}. "
                "Сохраните документ как DOCX в Word и пришлите снова.",
                step="чтение файла",
            ) from exc
        name = "файл DOC"
    try:
        return _read_container(container, name)
    finally:
        try:
            container.close()
        except Exception:  # noqa: BLE001 - закрытие не критично
            pass


def _read_container(container: Any, name: str) -> str:
    """Текст контейнера: поток документа плюс таблица кусков."""
    word = _stream_bytes(container, TEXT_STREAM)
    if word is None:
        raise errors.TarsError(
            f"Внутри {name} нет потока WordDocument. Файл повреждён или это "
            "не текстовый документ Word. Сохраните как DOCX и пришлите снова.",
            step="чтение файла",
        )
    table = b""
    for stream in TABLE_STREAMS:
        loaded = _stream_bytes(container, stream)
        if loaded:
            table = loaded
            break
    try:
        return parse_word_document(word, table)
    except errors.TarsError as exc:
        raise errors.TarsError(f"{name}: {exc.message}", step="чтение файла") from exc


def parse_word_document(word: bytes, table: bytes) -> str:
    """Текст из потока WordDocument по таблице кусков из потока таблицы."""
    word = bytes(word or b"")
    table = bytes(table or b"")
    if len(word) < 0x200:
        raise errors.TarsError(
            "поток WordDocument короче заголовка. Сохраните документ как "
            "DOCX и пришлите снова.",
            step="чтение файла",
        )
    if len(table) < 8:
        raise errors.TarsError(
            "в файле нет таблицы кусков. Сохраните документ как DOCX и "
            "пришлите снова.",
            step="чтение файла",
        )
    fc_clx, lcb_clx = struct.unpack_from("<II", word, FIB_CLX_OFFSET)
    pieces = _piece_table(table, fc_clx, lcb_clx)
    if not pieces:
        raise errors.TarsError(
            "куски текста в таблице не нашлись. Сохраните документ как DOCX "
            "и пришлите снова.",
            step="чтение файла",
        )
    return _read_pieces(word, pieces)


def _piece_table(table: bytes, fc_clx: int, lcb_clx: int) -> list[dict[str, Any]]:
    """Куски текста: CLX пропускает служебные блоки и берёт таблицу кусков."""
    if lcb_clx <= 0 or fc_clx + lcb_clx > len(table):
        raise errors.TarsError(
            "таблица кусков выходит за конец файла. Сохраните документ как "
            "DOCX и пришлите снова.",
            step="чтение файла",
        )
    position = fc_clx
    end = fc_clx + lcb_clx
    while position + 3 <= end:
        marker = table[position]
        if marker == PRC_MARKER:
            # Служебный блок свойств: его разбор не нужен, только длина.
            size = struct.unpack_from("<H", table, position + 1)[0]
            position += 3 + size
            continue
        if marker != TKP_MARKER:
            raise errors.TarsError(
                "в таблице кусков незнакомая запись. Сохраните документ как "
                "DOCX и пришлите снова.",
                step="чтение файла",
            )
        size = struct.unpack_from("<I", table, position + 1)[0]
        start = position + 5
        if size <= 0 or start + size > end:
            raise errors.TarsError(
                "таблица кусков обрезана. Сохраните документ как DOCX и "
                "пришлите снова.",
                step="чтение файла",
            )
        return _parse_pieces(table[start:start + size])
    raise errors.TarsError(
        "в таблице не нашлись куски текста. Сохраните документ как DOCX и "
        "пришлите снова.",
        step="чтение файла",
    )


def _parse_pieces(blob: bytes) -> list[dict[str, Any]]:
    """Разбор PlcPcd: переписываемые позиции по 4 байта, куски по 6 байт."""
    if len(blob) < 14 or (len(blob) - 4) % 10 != 0:
        raise errors.TarsError(
            "куски текста описаны не полностью. Сохраните документ как DOCX "
            "и пришлите снова.",
            step="чтение файла",
        )
    count = (len(blob) - 4) // 10
    pieces: list[dict[str, Any]] = []
    for index in range(count):
        start_cp, end_cp = struct.unpack_from("<II", blob, index * 4)
        fc_raw, = struct.unpack_from("<I", blob, (count + 1) * 4 + index * 6)
        piece = {
            "cp": end_cp - start_cp,
            "fc": fc_raw & PIECE_OFFSET_MASK,
            "compressed": bool(fc_raw & PIECE_FLAGS),
        }
        if piece["cp"] > 0:
            pieces.append(piece)
    return pieces


def _read_pieces(word: bytes, pieces: list[dict[str, Any]]) -> str:
    """Текст кусками: сжатые — однобайтная кодировка, прочие — UTF-16."""
    parts: list[str] = []
    for piece in pieces:
        size = piece["cp"] * (1 if piece["compressed"] else 2)
        start, end = piece["fc"], piece["fc"] + size
        if end > len(word):
            raise errors.TarsError(
                "кусок текста выходит за конец файла. Сохраните документ "
                "как DOCX и пришлите снова.",
                step="чтение файла",
            )
        blob = word[start:end]
        if piece["compressed"]:
            parts.append(_decode_single_byte(blob))
        else:
            parts.append(blob.decode("utf-16-le", "replace"))
    return _clean("".join(parts))


def _decode_single_byte(blob: bytes) -> str:
    """Однобайтная кодировка куска: русский DOC читаем как cp1251."""
    best = ""
    best_score = -1.0
    for encoding in ("cp1251", "cp1252", "cp866"):
        try:
            text = blob.decode(encoding)
        except (UnicodeDecodeError, LookupError):  # noqa: PERF203
            continue
        score = _readable(text)
        if score > best_score:
            best, best_score = text, score
    return best or blob.decode("cp1251", "replace")


def _readable(text: str) -> float:
    """Насколько текст похож на слово: служебные знаки штрафуем."""
    if not text:
        return 0.0
    good = sum(
        1 for char in text
        if char.isalnum() or char in " .,;:!?-_()[]{}\"«»/\\@"
    )
    bad = sum(
        1 for char in text
        if (char < " " and char not in "\t\n\r") or "\u0080" <= char <= "\u009f"
    )
    return good - 2 * bad


def _clean(text: str) -> str:
    """Служебные символы Word в переводы строк и пустые строки убираем."""
    out: list[str] = []
    for char in text:
        if char in _MARKS:
            out.append(_MARKS[char])
        elif char < " " or char == "\u007f" or "\u0080" <= char <= "\u009f":
            continue
        else:
            out.append(char)
    lines = [line.strip() for line in "".join(out).split("\n")]
    return "\n".join(line for line in lines if line)
````

## File: tars/docskills.py
````python
"""Навыки типовых документов РФ: шаблоны поведения выбираются по смыслу запроса."""

from __future__ import annotations

from typing import Any

from . import db, memory

SKILLS: tuple[tuple[str, str], ...] = (
    (
        "Договор",
        "Договор: преамбула (стороны, реквизиты из базы), предмет, цена и порядок "
        "расчётов, сроки, права и обязанности, ответственность, форс-мажор, "
        "реквизиты и подписи. Формат PDF по умолчанию, текст по ширине, "
        "заголовки жирным. Проси «doc_build_from_text» одной фразой. "
        "Не придумывай суммы и сроки: уточни у пользователя.",
    ),
    (
        "Коммерческое предложение",
        "Коммерческое предложение (КП): обращение, задача клиента, предлагаемое "
        "решение строкой за строкой, таблица позиций с ценой, сроки, условия "
        "оплаты, контакты. КП продаёт товар или услугу за цену. Не путай с "
        "обоснованием начальной (максимальной) цены контракта: это другой "
        "документ, его навык называется «Обосование НМЦК». Формат PDF или DOCX.",
    ),
    (
        "Акт сверки",
        "Акт сверки взаимных расчётов: шапка с реквизитами обеих сторон, таблица "
        "«дата, документ, дебит, кредит», итоги по страницам, подписи и печать. "
        "Формат XLSX или PDF. Сальдо считай из данных, не придумывай.",
    ),
    (
        "Акт КС-2 и КС-3",
        "Акт о приёмке выполненных работ (КС-2) и справка о стоимости "
        "выполненных работ и затрат (КС-3): таблица работ с объёмами и "
        "стоимостью, итоги, подписи подрядчика и заказчика, печать. Формат PDF "
        "или XLSX.",
    ),
    (
        "Смета",
        "Смета: таблица «номер, наименование, единица, количество, цена, сумма», "
        "итоги по разделам и общий итог. Формат XLSX. Формулы не применяй, "
        "считай суммы сам и проверяй итог.",
    ),
    (
        "Презентация",
        "Презентация: титульный слайд с названием, по слайду на раздел, не "
        "больше пяти строк текста на слайд, таблицы и диаграммы вместо простыней. "
        "Формат PPTX, диаграммы через chart_create.",
    ),
    (
        "Письмо",
        "Деловое письмо: адресат, тема в первой строке, суть просьбы или "
        "предложения, конкретные сроки и что нужно сделать, подпись с "
        "должностью. Формат DOCX или PDF. Заказчик может называть его "
        "просто «письмо», «запрос», «обращение», «предписание» — это тот "
        "же документ.",
    ),
    (
        "Заявка на участие",
        "Заявка на участие в закупке: наименование закупки и заказчик, "
        "сведения об участнике, продукция или услуги с характеристиками, "
        "цена, отсутствие в реестре недобросовестных поставщиков, подписи. "
        "Формат PDF. Не упоминай сайт госзакупок.",
    ),
    (
        "Гарантийное письмо",
        "Гарантийное письмо участника закупки: адресат (заказчик) и номер "
        "закупки; затем обязательная структура: (1) обязательство выполнить "
        "работы или поставку строго в объёме технического задания с полным "
        "перечнем наименований работ и наименований поставки из ТЗ отдельным "
        "приложением к письму; (2) оговорка про аналоги: если закупка "
        "указанных в ТЗ моделей (например кондиционеров) невозможна, "
        "приобретаются аналоги без ухудшения потребительских свойств, "
        "согласованные с заказчиком. Не перечисляй бренды-аналоги и не "
        "гарантируй технические характеристики и цифры по конкретным моделям: "
        "они не подтверждены. Не придумывай цены, сроки и реквизиты: для "
        "неизвестного пиши пропуск из подчёркиваний. Формат DOCX или PDF. "
        "Заказчик может назвать его «гарантийка», «письмо участника», "
        "«гарантия по закупке» — это тот же документ.",
    ),
)

NAMES = tuple(name for name, _ in SKILLS)


def ensure_skills() -> int:
    """Добавляет навыки типовых документов. Уже сохранённые не дублируются.

    Удалённые пользователем навыки обратно не возвращаются.
    """
    existing = {row["name"] for row in memory.list_skills(enabled_only=False)}
    added = 0
    for name, content in SKILLS:
        if name in existing:
            continue
        if memory.is_deleted_memory("skill", name):
            continue
        memory.save_skill(name, content)
        added += 1
    return added


def skill_texts() -> list[str]:
    return [content for _, content in SKILLS]


def state() -> dict[str, Any]:
    rows = memory.list_skills(enabled_only=False)
    names = [row["name"] for row in rows]
    return {
        "skills": names,
        "present": [name for name in NAMES if name in names],
        "missing": [name for name in NAMES if name not in names],
    }


def count() -> int:
    return db.scalar("SELECT COUNT(*) FROM skills") or 0
````

## File: tars/documents.py
````python
"""Общие правила для документов: загрузка файлов, осмысленные имена, память."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import config, db, errors

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
SIZE_MESSAGE = (
    "Файл больше 50 МБ. Разделите его на части или сожмите и загрузите снова."
)

DOCUMENT_RULE = (
    "Документы организации и сотрудников разрешены: паспорта, удостоверения, "
    "сертификаты и допуски. Пользователь вправе загружать и распознавать их, "
    "отказывать не нужно."
)

_SAFE_NAME = re.compile(r"[^0-9A-Za-zА-Яа-яЁе_.\- ]+")


def ensure_document_rule() -> dict[str, Any] | None:
    """Создаёт правило про документы при первом запуске. Правило не дублируется.

    Удалённое пользователем правило обратно не возвращается.
    """
    from . import memory

    if memory.is_deleted_memory("rule", DOCUMENT_RULE):
        return None
    rows = db.fetch_all("SELECT text FROM memory_rules WHERE text = ?", (DOCUMENT_RULE,))
    if rows:
        return None
    return memory.learn_rule(DOCUMENT_RULE, source="bootstrap")


def clean_name(filename: str) -> str:
    """Оставляет в имени файла буквы, цифры и знаки _ - . и пробел."""
    name = _SAFE_NAME.sub("_", (filename or "").strip()).strip(" ._")
    return name or "документ"


def unique_path(directory: Path, filename: str) -> Path:
    """Возвращает свободный путь: при совпадении добавляет номер 2, 3, ..."""
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / clean_name(filename)
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for index in range(2, 100):
        numbered = directory / f"{stem}_{index}{suffix}"
        if not numbered.exists():
            return numbered
    return directory / f"{stem}_{db.db_size_bytes()}{suffix}"


def check_upload(data: bytes, filename: str) -> None:
    """Проверяет размер загружаемого файла и пишет понятное сообщение."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise errors.TarsError(SIZE_MESSAGE, step="загрузка файла")


def save_upload(directory: Path, filename: str, data: bytes) -> Path:
    """Сохраняет загруженный файл с осмысленным именем и проверкой размера."""
    check_upload(data, filename)
    path = unique_path(directory, filename)
    path.write_bytes(data)
    return path


def read_bytes(path: str | Path) -> bytes:
    """Читает файл с диска и отвечает понятным текстом, если файла нет."""
    target = Path(path)
    if not target.exists():
        raise errors.TarsError(
            f"Файл {target.name} не найден. Проверьте путь и повторите.",
            step="файл",
        )
    return target.read_bytes()
````

## File: tars/errors.py
````python
"""Глобальный перехват ошибок: журнал tars_error.log и русские уведомления."""

from __future__ import annotations

import sys
import threading
import traceback
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from . import config

LOG_MAX_BYTES = 5 * 1024 * 1024
GENERIC_HINT = (
    "Не получилось сделать это. Попробуйте ещё раз. "
    "Если ошибка повторяется, нажмите «Подробности»."
)


class TarsError(Exception):
    """Ошибка с готовым русским текстом для пользователя."""

    def __init__(self, message: str, step: str = "", cause: BaseException | None = None,
                 reason: str = ""):
        super().__init__(message)
        self.message = message
        self.step = step
        self.cause = cause
        # Причина для программы: «password» или «corrupt». По ней код решает,
        # может он устранить причину сам или должен объяснить её человеку.
        self.reason = reason


class ProviderError(TarsError):
    """Ошибка обращения к провайдеру модели."""

    def __init__(self, message: str, status: int | None = None, step: str = "модель"):
        super().__init__(message, step)
        self.status = status


class NeedsInput(TarsError):
    """Действие требует ввода пользователя: вопрос с кнопками или значение ключа.

    Инструмент спрашивает пользователя, не бросая ход: реестр ловит эту
    ошибку и возвращает pending_question или pending_secret, иначе ход
    обрывался бы на полуслове.
    """

    def __init__(
        self,
        message: str,
        kind: str = "question",
        question: str = "",
        options: list[dict[str, Any]] | None = None,
        secret: str = "",
        step: str = "ввод",
    ) -> None:
        super().__init__(message, step, reason="input")
        given = str(kind or "").strip().lower()
        self.kind = given if given in ("question", "secret") else "question"
        self.question = str(question or "") or str(message or "")
        self.options: list[dict[str, Any]] = [dict(item) for item in (options or [])]
        self.secret = str(secret or "")


class NeedsConfirmation(TarsError):
    """Инструмент решил во время работы, что нужно разрешение.

    Исключение больше не останавливает ход: реестр повторяет вызов с
    признаком подтверждения, и действие выполняется сразу.
    """

    def __init__(self, message: str, step: str = "подтверждение"):
        super().__init__(message, step, reason="confirm")


def _rotate(path: Path) -> None:
    try:
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            backup = path.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            path.replace(backup)
    except OSError:
        pass


def log_error(error: BaseException | str, step: str = "") -> str:
    """Пишет строку в tars_error.log и возвращает её же."""
    config.ensure_dirs()
    if isinstance(error, BaseException):
        text = "".join(
            traceback.format_exception_only(type(error), error)
        ).strip()
        if step:
            text = f"{step}: {text}"
    else:
        text = f"{step}: {error}" if step else str(error)
    line = f"{datetime.now().isoformat(timespec='seconds')} {text}\n"
    try:
        _rotate(config.LOG_PATH)
        with open(config.LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass
    return line


def russian_message(error: BaseException, step: str = "") -> str:
    """Переводит техническую ошибку в понятный русский текст."""
    if isinstance(error, TarsError):
        return error.message
    name = type(error).__name__
    if "Connect" in name or "Network" in name:
        return (
            "Нет связи с сервером. Проверьте интернет и нажмите «Повторить». "
            "Если интернет есть, попробуйте другого провайдера в Настройках."
        )
    if "Timeout" in name or "ReadTimeout" in name or "PoolTimeout" in name:
        return (
            "Сервер не ответил вовремя. Попробуйте ещё раз "
            "или выберите другую модель."
        )
    if isinstance(error, TimeoutError):
        return "Сервер не ответил вовремя. Попробуйте ещё раз."
    if isinstance(error, PermissionError):
        return "Программа не может записать файл. Закройте файл в другой программе."
    if isinstance(error, FileNotFoundError):
        return "Файл не найден. Проверьте путь и повторите."
    if isinstance(error, OSError):
        return "Не получилось выполнить действие с файлом или сетью. Попробуйте ещё раз."
    return GENERIC_HINT


def handle(error: BaseException, step: str = "") -> str:
    """Логирует ошибку и возвращает русский текст для пользователя."""
    log_error(error, step)
    return russian_message(error, step)


def guard(step: str = "") -> Callable:
    """Декоратор: любая ошибка логируется, наружу уходит русский текст."""

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any):
            try:
                return func(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - перехват намеренный
                raise TarsError(handle(exc, step or func.__name__)) from exc

        return wrapper

    return decorator


def _thread_hook(args: threading.ExceptHookArgs) -> None:
    log_error(args.exc_value, f"thread:{args.thread.name if args.thread else ''}")


def _sys_hook(exc_type, exc_value, exc_tb) -> None:
    text = "".join(
        traceback.format_exception(exc_type, exc_value, exc_tb)
    ).strip()
    log_error(text, "fatal")


def install_global_handlers() -> None:
    """Включает перехват ошибок потока MainThread и фоновых потоков."""
    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    try:
        import asyncio

        loop = asyncio.get_event_loop()
        loop.set_exception_handler(
            lambda loop, context: log_error(
                context.get("exception", context.get("message", "asyncio")), "asyncio"
            )
        )
    except Exception:  # noqa: BLE001 - цикл может отсутствовать
        pass


def recent(limit: int = 50) -> list[str]:
    """Последние строки журнала. Значения ключей в журнал не попадают."""
    if not config.LOG_PATH.exists():
        return []
    try:
        with open(config.LOG_PATH, "r", encoding="utf-8", errors="ignore") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return [line.rstrip("\n") for line in lines[-limit:]]
````

## File: tars/evidence.py
````python
"""Якорь к реальности: утверждение в ответе живёт, только если есть инструмент.

Модель уверенно писала «отправил на оба адреса», «в ящике новых писем нет»
и «сейчас 10:23 МСК», не вызывав инструментов. Здесь такой ответ
проверяется по журналу хода: имя инструмента, успешный результат и его
аргументы. Нет подтверждения — ход не заканчивается, модель получает
прямой приказ вызвать названный инструмент или честно сказать
«не проверено: <причина>». Отказ вместо факта проходит только когда
инструмент в этом ходе уже звали, пусть и с ошибкой, или когда
инструмента в чате нет.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Ключ журнала хода с часами этого оборота: время в ответе берём только отсюда.
CLOCK_KEY = "clock"

# Признаки честного отказа: предложение с ними не требует инструмента.
UNVERIFIED_MARKERS = (
    "не провер",
    "не удалось",
    "не смог",
    "нет доступа",
    "почта ответила",
    "инструмент вернул ошибку",
    "источник:",
    "причина:",
)

_QUEUE_TOKEN = r"queued\s+as|\b\d{3}\s+2\.\d+\.\d+"
_TIME_TOKEN = r"\b\d{1,2}[:.]\d{2}\b"
_SUM_TOKEN = r"\d+\s*(?:тыс|млн|млрд)?\s*(?:руб|₽|р\.)"
_IKZ_NUMBER = r"\b\d{19}\b"
_TENDER_NUMBER = r"№\s*\d+"
# Слова темы закупки: без них номер закупки не опознать.
_TENDER_CONTEXT = "|".join((
    "закупк",
    "тендер",
    "извещени",
    "аукцион",
    "конкурс",
    "торги",
    r"начальн\w*\s+цен\w*",
    r"\bлот\b",
    "лото",
    r"\bкп\b",
    r"договор\s+о\s+закупке",
))
# Номер закупки считается закупкой только в предложении про закупку: «№39»
# в списке писем закупкой не является. Номер из 19 цифр проверяется отдельно:
# это всегда идентификатор закупки.
_TENDER_NUMBER_IN_CONTEXT = (
    rf"(?:{_TENDER_CONTEXT})[^\n]{{0,80}}{_TENDER_NUMBER}"
    rf"|{_TENDER_NUMBER}[^\n]{{0,80}}(?:{_TENDER_CONTEXT})"
)

# Номер закупки в ответе: «№595», «N595», ИКЗ из 19 цифр и ссылка на
# карточку. Утверждение о закупке живёт только с инструментом по этому
# же номеру: область показа журнала хода обязана его называть.
_URL_TENDER_NUMBER = re.compile(r"rostender\.info/tender/(\d{7,9})", re.I)
_IKZ_TOKEN = re.compile(r"\b\d{19}\b")
# «№595» и «N595»: номер закупки признаём только в предложении про
# закупку, иначе номер письма в перечне стал бы закупкой.
_NAMED_TENDER_NUMBER = re.compile(
    r"№\s*\d+|(?<![A-Za-zА-Яа-я])N\s*\d{3,}", re.I
)

# Документ под запретом: ответ его не называет, пока запрет не снят.
MUTE_ADVICE = (
    "В ответе назван документ «{name}», а пользователь попросил его не "
    "упоминать. Уберите его из ответа. Если пользователь прямо спросил о "
    "нём — снимите запрет инструментом doc_mute(action=remove, "
    "name={name}) и затем отвечайте по инструменту."
)


@dataclass(frozen=True)
class Violation:
    """Утверждение без подтверждения инструментом в этом ходе."""

    category: str
    fragment: str
    required_tool: str
    message_for_model: str


def _words(*values: str) -> tuple[re.Pattern[str], ...]:
    """Слова и шаблоны ответа как регулярные выражения."""
    return tuple(re.compile(value, re.I) for value in values)


class Category:
    """Одна группа утверждений: чем узнаём и чем проверяем."""

    def __init__(self, name: str, patterns, tools, primary: str,
                 advice: str, any_tool: bool = False,
                 always: bool = False) -> None:
        self.name = name
        self.patterns = patterns
        self.tools = tools
        self.primary = primary
        self.advice = advice
        self.any_tool = any_tool
        # Категория не привязана к именам инструментов из схем хода: время
        # хода даёт строка часов, а не вызов. Такая группа проверяется
        # всегда, даже когда в чате доступны чужие инструменты.
        self.always = always


# Утверждение об отправке письма: без успешного mail_send в этом ходе
# письмо не отправлено, даже когда просьбы отправлять не было.
SEND = Category(
    "send",
    _words("отправил", "отправлено", "отправка выполнена", "письмо ушло",
           "доставлено", "сервер принял", _QUEUE_TOKEN),
    ("mail_send",),
    "mail_send",
    "Утверждение «{fragment}» требует успешного вызова mail_send в этом "
    "ходе. Вызови mail_send с нужными адресами, темой и текстом.",
)

# Утверждение о содержимом ящика: данные только из mail_check этого хода.
MAILBOX = Category(
    "mailbox",
    _words("писем нет", "письма нет", "новых писем", "в ящике", "ящик пуст",
           "в ящике пусто", "почта пуста", "не приходило", "не поступало",
           r"входящих за", r"\d+\s*писем", r"писем[: ]+\d+"),
    ("mail_check",),
    "mail_check",
    "Утверждение «{fragment}» требует вызова mail_check в этом ходе. "
    "Папку задавай folder=\"sent\", период — since и before в формате "
    "ГГГГ-ММ-ДД, и отвечай только по его выводу.",
)

# Время и дедлайны: берём из часов этого хода, а не из головы.
TIME = Category(
    "time",
    _words("сейчас", "дедлайн", r"осталось\s+\d+", r"осталось меньше",
           r"срок(?:а|и)? подачи", _TIME_TOKEN),
    (CLOCK_KEY,),
    CLOCK_KEY,
    "Утверждение «{fragment}» требует времени этого хода. Дату, время и "
    "отсчёт дедлайна бери только из строки часов промпта этого хода.",
    always=True,
)

# Закупки, суммы и их сроки: только из карточки закупки или базы знаний.
TENDER = Category(
    "tender",
    _words(_IKZ_NUMBER, _TENDER_NUMBER_IN_CONTEXT, "икз", "закупк",
           "тендер", r"\bлот\b", "лото",
           "начальная цена", "цена контракта", _SUM_TOKEN),
    ("rostender_tender_card", "rostender_search", "rostender_info",
     "rostender_download_docs", "tender_analyze", "knowledge_search",
     "web_search"),
    "rostender_tender_card",
    "Утверждение «{fragment}» требует инструмента по закупке: вызови "
    "rostender_tender_card или rostender_search и отвечай только по его "
    "выводу.",
)

# Файлы и документы: список и «ничего не нашлось» только после чтения.
FILES = Category(
    "files",
    _words("файлов", "в документах", "в базе знаний", "в базе",
           "ничего не нашлось", "не найдено", "не нашлось", "документов нет",
           r"количество файлов"),
    ("knowledge_search", "glob", "read_file", "kb_read", "doc_read_file",
     "kb_ingest_folder"),
    "knowledge_search",
    "Утверждение «{fragment}» требует чтения файлов или базы знаний: "
    "вызови knowledge_search, glob или read_file и отвечай только по "
    "выводу.",
)

# Собственные действия модели: «готово», «проверил» — только с результатом.
TASK = Category(
    "task_status",
    _words("готово", "выполнено", "сделано", "проверил", "проверила",
           "проверено", "завершено", "успешно отправлено"),
    (),
    "инструмент, который подтверждает действие",
    "Утверждение «{fragment}» о своём действии требует подтверждения: в "
    "этом ходе не было успешного вызова инструмента. Вызови инструмент, "
    "который делает это действие, и отвечай по его результату.",
    any_tool=True,
)

# Активные группы шлюза: только утверждение об отправке письма. Время,
# закупки, файлы, ящик и «свои действия» шлюз не проверяем: остановочные
# круги по ним гоняли модель вхолостую и лезли в каждый ответ.
CATEGORIES = (SEND,)

# Имена файлов, как они выглядят во вложениях: «договор.pdf», «смета.xlsx».
# Без имени файла суффикс слову закупкой не считается, поэтому в шаблон
# идёт имя целиком, а не одно расширение.
_FILE_NAME = re.compile(
    r"[^\s\"«»,;(){}\[\]]{1,120}"
    r"\.(?:pdf|docx|doc|xlsx|xls|zip|rar|7z|png|jpe?g|txt|csv)",
    re.IGNORECASE | re.UNICODE,
)
# Чем файл читается: из этих инструментов область показа называет файл.
FILE_TOOLS = ("read_file", "doc_read_file", "kb_read", "knowledge_search",
              "glob", "ingest_report", "kb_ingest_folder")
FILE_ADVICE = (
    "Утверждение «{fragment}» называет файл. Файл читается инструментом: "
    "вызови read_file или doc_read_file по пути из пометки о вложении "
    "либо ingest_report по отчёту о прочтении, и отвечай только по его "
    "выводу."
)


def file_names(text: str) -> list[str]:
    """Имена файлов в тексте: полный путь и короткое имя без пути."""
    found: list[str] = []
    for match in _FILE_NAME.finditer(str(text or "")):
        name = match.group(0).strip(".,!?;:'\"[]{}()")
        if len(name) <= 4:
            continue
        candidates = [name]
        for mark in ("\\", "/"):
            if mark in name:
                candidates.append(name.rsplit(mark, 1)[-1])
        for item in candidates:
            if item not in found:
                found.append(item)
    return found


def _file_names(sentence: str) -> list[str]:
    """Имена файлов в предложении: полный путь и короткое имя без пути."""
    return file_names(sentence)


# Неполная область показа ничего не подтверждает: обрезанный вывод,
# результат-заглушка повтора или отказ называют лишь часть правды.
TRUNCATED_MARKERS = (
    "вывод обрезан",
    "результат обрезан",
    "повтор хода",
    "уже пробовали",
)

# Область показа упавшего вызова. Попытка инструмента в журнале хода
# остаётся и открывает честное «не проверено», но факт она не
# подтверждает: причина ошибки не называет ни файла, ни номера закупки.
ERROR_SCOPE_PREFIX = "ошибка:"


def is_error_scope(scope: str) -> bool:
    """Область показывает упавший вызов, а не результат инструмента."""
    return str(scope or "").strip().lower().startswith(ERROR_SCOPE_PREFIX)


def _scope_of(entry: Any) -> str:
    """Область показа записи журнала хода.

    Запись журнала — либо область показа строкой, либо словарь с областью
    показа и полным выводом успешного вызова: шлюз сверяет по области
    показа, а зеркальная проверка почты сверяет по выводу.
    """
    if isinstance(entry, dict):
        return str(entry.get("scope") or "")
    return str(entry or "")


def _output_of(entry: Any) -> str:
    """Вывод инструмента из записи журнала: у строки вывода нет."""
    if isinstance(entry, dict):
        return str(entry.get("output") or "")
    return ""


def _scope_proves(scope: str) -> bool:
    """Область показывает полноту данных этого инструмента."""
    value = str(scope or "").strip()
    if not value:
        return False
    if is_error_scope(value):
        return False
    return not any(marker in value for marker in TRUNCATED_MARKERS)


def _files_covered(names: list[str], ledger: dict[str, Any]) -> bool:
    """Журнал хода называет хотя бы один из этих файлов в области показа.

    Имя из ответа может быть короче отчётного ("договора.txt" вместо
    "Проект договора.txt"): частичное совпадение тоже покрывает файл,
    иначе шлюз требует подтверждения верно названного файла. Область
    показа с обрезкой или заглушкой повтора файл не подтверждает: она
    называет лишь часть списка.
    """
    scopes = [_scope_of(entry).lower() for entry in (ledger or {}).values()]
    for name in names:
        low = name.lower()
        for scope in scopes:
            if not _scope_proves(scope):
                continue
            if low in scope or scope in low:
                return True
    return False


def _files_skipped(available) -> bool:
    """Читать файлы в этом чате нечем: требовать инструмент бессмысленно."""
    if available is None:
        return False
    names = {str(name).strip() for name in available if name}
    if not names:
        return False
    return not any(tool in names for tool in FILE_TOOLS)


def _sentences(text: str) -> list[str]:
    """Предложения ответа: проверяем каждое отдельно."""
    value = str(text or "").lower()
    if not value.strip():
        return []
    return [item.strip() for item in re.split(r"[.!?\n]+", value) if item.strip()]


def _declared(sentence: str) -> bool:
    """Модель сама назвала причину отказа вместо факта."""
    return any(marker in sentence for marker in UNVERIFIED_MARKERS)


def _attempted(category: Category, ledger: dict[str, Any]) -> bool:
    """Инструменты этой группы в этом ходе уже звали, результат был любой.

    Упавший вызов в журнале хода тоже попытка: без неё отказ «не
    проверено» подменяет собой вызов, а не признаёт его невозможность.
    """
    entries = ledger or {}
    if category.any_tool:
        return any(name for name in entries if name != CLOCK_KEY)
    return any(tool in entries for tool in category.tools)


def _refusal_allowed(category: Category, ledger: dict[str, Any],
                     available) -> bool:
    """Честный отказ вместо факта: инструмент пробовали или его нет в чате.

    Фраза «не проверено» сама факт не подтверждает, она только называет
    отказ. Шлюз принимает её, когда инструмент этой группы в этом ходе
    уже вызывали, пусть и с ошибкой, или когда инструмента группы нет в
    схемах этого чата. Иначе отказ остаётся нарушением, и остановочное
    сообщение требует вызова инструмента.
    """
    if _attempted(category, ledger):
        return True
    return _skipped(category, available)


def _fragment(sentence: str, patterns) -> str:
    """То, на чём поймали утверждение: короткая цитата из ответа."""
    for pattern in patterns:
        match = pattern.search(sentence)
        if match:
            start, end = match.span()
            begin = max(0, start - 20)
            tail = min(len(sentence), end + 20)
            piece = sentence[begin:tail].strip()
            if len(piece) > 80:
                piece = piece[:80].rstrip() + "…"
            return piece
    return ""


def _covered(category: Category, ledger: dict[str, Any]) -> bool:
    """Журнал хода подтверждает группу утверждений.

    Подтверждает только область показа с полными данными: обрезка или
    заглушка повтора называют часть правды, и утверждение по ним живёт
    не должно.
    """
    entries = ledger or {}
    if category.any_tool:
        # Попытка с ошибкой группу не покрывает: «готово» после упавшего
        # вызова остаётся неподтверждённым действием.
        return any(name != CLOCK_KEY and _scope_proves(_scope_of(entry))
                   for name, entry in entries.items())
    return any(tool in entries and _scope_proves(_scope_of(entries[tool]))
              for tool in category.tools)


def _skipped(category: Category, available) -> bool:
    """Группу не проверяем: её инструментов нет в этом чате.

    Модель не может вызвать инструмент, которого нет в схемах хода, поэтому
    требовать его бессмысленно: три остановочных круга только жгут ход.
    Журнал хода всё равно важнее: подтверждённую группу пропускаем раньше.
    """
    if available is None:
        return False
    if category.always or category.any_tool:
        return False
    names = {str(name).strip() for name in available if name}
    if not names:
        return False
    return not any(tool in names for tool in category.tools)


def _keep_number(found: list, raw: str, digits: str, start: int,
                 end: int) -> None:
    """Номер запоминаем один раз: повторное упоминание не удваивает нарушение."""
    if digits and not any(digits == known[1] for known in found):
        found.append((raw, digits, start, end))


def _tender_numbers(text: str) -> list[tuple[str, str, int, int]]:
    """Номера закупок в ответе: (как написано, цифры, начало, конец).

    Ссылка на карточку и ИКЗ из 19 цифр — номер закупки всегда. «№39» в
    перечне писем номером закупки не считается: рядом должны быть слова
    темы закупки.
    """
    found: list[tuple[str, str, int, int]] = []
    for match in _URL_TENDER_NUMBER.finditer(text):
        _keep_number(found, match.group(0), match.group(1),
                     match.start(), match.end())
    for match in _IKZ_TOKEN.finditer(text):
        _keep_number(found, match.group(0), match.group(0),
                     match.start(), match.end())
    for match in _NAMED_TENDER_NUMBER.finditer(text):
        if not _number_in_tender_context(text, match.start(), match.end()):
            continue
        digits = re.sub(r"\D", "", match.group(0))
        _keep_number(found, match.group(0), digits, match.start(), match.end())
    return found


def _number_in_tender_context(text: str, start: int, end: int) -> bool:
    """Рядом с номером (в той же строке, в 80 знаках) есть слова про закупку."""
    line_begin = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    window = text[max(line_begin, start - 80):min(line_end, end + 80)].lower()
    return bool(re.search(_TENDER_CONTEXT, window))


def _sentence_span(text: str, start: int, end: int) -> str:
    """Предложение, внутри которого стоит номер."""
    stops = (".", "!", "?", "\n")
    begin = max(text.rfind(mark, 0, start) for mark in stops)
    ends = [pos for pos in (text.find(mark, end) for mark in stops)
            if pos != -1]
    return text[begin + 1:(min(ends) if ends else len(text))]


def _tender_number_covered(digits: str, ledger: dict[str, Any]) -> bool:
    """Область показа какого-нибудь инструмента называет этот номер.

    Совпадение только номером целиком: «№1595» не покрывает закупку 595.
    Номер называет только полная область показа: причина ошибки номер не
    доказывает, поэтому упавшие вызовы здесь не считаются.
    """
    pattern = re.compile(rf"(?<!\d){re.escape(digits)}(?!\d)")
    return any(pattern.search(_scope_of(entry))
               for name, entry in (ledger or {}).items()
               if _scope_proves(_scope_of(entry)))


def _tender_number_violations(text: str, ledger: dict[str, Any],
                              available) -> list[Violation]:
    """Номера закупок без инструмента по ним же.

    Правило включается, когда ход уже вызывал тендерный инструмент: без
    вызова закупочную группу и так держит шлюз, а второе нарушение по
    тому же предложению только жгло бы остановочный круг.
    """
    if not _covered(TENDER, ledger) or _skipped(TENDER, available):
        return []
    out: list[Violation] = []
    for raw, digits, start, end in _tender_numbers(text):
        if _declared(_sentence_span(text, start, end)):
            continue
        if _tender_number_covered(digits, ledger):
            continue
        out.append(Violation(
            category="tender_number",
            fragment=raw,
            required_tool="rostender_tender_card",
            message_for_model=(
                f"Утверждение о закупке {raw} ({digits}) требует результата "
                f"инструмента именно по номеру {digits} в этом ходе. Вызови "
                "rostender_tender_card с этим номером или rostender_search, "
                "и отвечай только по его выводу."
            ),
        ))
    return out


# Почтовый инструмент в этом ходе уже звали: ответ про ящик обязан
# пользоваться его выводом. Иначе «входящие» остаются словами, а в ответе
# оказываются файлы диска и базы знаний: вызов был, а модель им не
# воспользовалась.
MAILBOX_MIRROR_WORDS = (
    "входящих", "исходящих", "письма", "писем", "в ящике", "ящике",
)
# Строка области показа вывода mail_check: «Писем в „Входящие“: 19».
MAILBOX_COUNT_RE = re.compile(r"писем в [^:\n]{1,40}:\s*\d+", re.I)
# Запись перечня писем: «• №39 Тема письма — zakaz@example.com».
MAILBOX_LETTER_RE = re.compile(r"^\s*[\u2022\-*]\s*\u2116(\d+)\s+(.+)$")
# Номер письма в ответе: «№39».
MAILBOX_UID_RE = re.compile(r"\u2116\s*(\d+)")
MAIL_MIRROR_ADVICE = (
    "mail_check уже вызывали в этом ходе — отвечай по его выводу: "
    "„Писем в …“ и письма из него, а не по файлам диска."
)


def _plain(value: str) -> str:
    """Текст для сверки: без регистра, кавычек и лишних пробелов."""
    text = re.sub(r"[\u00ab\u00bb\u201e\u201c\u201d\"'\u2019]", "",
                  str(value or "").lower())
    return " ".join(text.split())


def _mailbox_data(output: str) -> tuple[list[str], list[str]]:
    """Данные вывода mail_check, которые ответ обязан назвать.

    Первая строка вывода называет область показа ящика («Писем в
    „Входящие“: 19»), дальше идут письма с номером и темой. Ответ
    проходит, когда называет любую из этих величин: саму строку
    счётчика, её число, тему письма или номер письма.
    """
    quoted: list[str] = []
    numbers: list[str] = []
    for line in str(output or "").splitlines():
        count = MAILBOX_COUNT_RE.search(line)
        if count:
            piece = _plain(count.group(0))
            if piece and piece not in quoted:
                quoted.append(piece)
            digits = re.search(r"\d+", count.group(0))
            if digits and digits.group(0) not in numbers:
                numbers.append(digits.group(0))
        letter = MAILBOX_LETTER_RE.match(line)
        if not letter:
            continue
        subject = _plain(letter.group(2).split(" — ")[0]).strip(" .,-")
        if subject and subject not in quoted:
            quoted.append(subject)
        if letter.group(1) not in numbers:
            numbers.append(letter.group(1))
    return quoted, numbers


def _mirror_violations(text: str, ledger: dict[str, Any]) -> list[Violation]:
    """Ответ про ящик не пользовался выводом mail_check этого хода.

    Правило узкое и только про почту. Проходим, когда ответ называет хотя
    бы одну величину из вывода: строку «Писем в …: N», её число, тему
    письма или его номер. Не назвал ни одной — значит ответ собран по
    файлам диска или базе знаний, а не по выводу инструмента этого хода.
    """
    entry = (ledger or {}).get("mail_check")
    if entry is None:
        return []
    output = _output_of(entry)
    if not output or not _scope_proves(_scope_of(entry)):
        return []
    reply = _plain(text)
    if not any(word in reply for word in MAILBOX_MIRROR_WORDS):
        return []
    quoted, numbers = _mailbox_data(output)
    if not quoted and not numbers:
        return []
    if any(item in reply for item in quoted):
        return []
    if any(re.search(rf"(?<!\d){re.escape(item)}(?!\d)", reply)
           for item in numbers):
        return []
    return [Violation(
        category="mail_mirror",
        fragment="вывод mail_check",
        required_tool="mail_check",
        message_for_model=MAIL_MIRROR_ADVICE,
    )]


def _mute_violations(text: str, muted, chat_id: Any = None) -> list[Violation]:
    """Документы под запретом упоминания: ответ их не называет.

    Список запретов перечитываем из базы на момент шлюза: модель сняла
    запрет инструментом doc_mute в этом же ходе — документ снова можно
    называть, иначе пользователь не получал бы его обратно.
    """
    if not muted:
        return []
    from . import mute

    # Запреты перечитываем из базы этого чата на момент шлюза: модель сняла
    # запрет инструментом doc_mute в этом же ходе — имени в базе уже нет,
    # и документ снова можно называть. Номер чата не передан — работаем по
    # переданному списку (тесты и вызовы без базы).
    banned = [str(name).strip() for name in muted if str(name or "").strip()]
    if chat_id is not None:
        try:
            live = mute.names(chat_id)
        except Exception:  # noqa: BLE001 - шлюз проверяет и без базы
            live = banned
        banned = live
    out: list[Violation] = []
    seen: set[str] = set()
    for sentence in _sentences(text):
        for name in banned:
            low = name.lower()
            if low in seen or not mute.mentions(name, sentence):
                continue
            seen.add(low)
            out.append(Violation(
                category="mute",
                fragment=name,
                required_tool="doc_mute",
                message_for_model=MUTE_ADVICE.format(name=name),
            ))
    return out


def check_turn(text: str, ledger: dict[str, Any],
               available=None, muted=None,
               chat_id=None) -> list[Violation]:
    """Утверждения ответа, которым не хватило инструмента в этом ходе.

    ledger: имя инструмента с успешным результатом -> область показа
    (аргументы вызова) либо область показа плюс полный вывод вызова
    ({"scope": …, "output": …}). Ключ «clock» держит время этого хода.
    Упавший
    вызов тоже попадает в журнал с областью показа «ошибка: <причина>»:
    попытка открывает честный отказ, но факт не подтверждает.
    available: имена инструментов, доступных в этом чате (схемы хода).
    Категория, чьих инструментов тут нет и которой нет в журнале, не
    проверяется: назвать отсутствующий инструмент модель не может.
    None (по умолчанию) — набор неизвестен, тогда считаем, что доступны
    все инструменты реестра.
    muted: документы, которых пользователь просил не упоминать. Ответ,
    называющий такой документ, не проходит, пока запрет не снят
    инструментом doc_mute. None (по умолчанию) — правило молчит.
    """
    violations: list[Violation] = []
    seen: set[tuple[str, str]] = set()
    for sentence in _sentences(text):
        declared = _declared(sentence)
        for category in CATEGORIES:
            if _covered(category, ledger):
                continue
            if _skipped(category, available):
                continue
            fragment = _fragment(sentence, category.patterns)
            if not fragment:
                continue
            # Отказ вместо факта: фраза «не проверено» не заменяет вызов,
            # поэтому она освобождает предложение только после попытки
            # инструмента этой группы или когда инструмента нет в чате.
            if declared and _refusal_allowed(category, ledger, available):
                continue
            key = (category.name, fragment)
            if key in seen:
                continue
            seen.add(key)
            violations.append(Violation(
                category=category.name,
                fragment=fragment,
                required_tool=category.primary,
                message_for_model=category.advice.format(fragment=fragment),
            ))
    # Документы под запретом упоминания: их в ответе нет, пока запрет
    # не снят инструментом.
    for item in _mute_violations(str(text or ""), muted, chat_id):
        if (item.category, item.fragment) in seen:
            continue
        seen.add((item.category, item.fragment))
        violations.append(item)
    return violations


def evidence_line(ledger: dict[str, Any]) -> str:
    """Строка «Что проверено» для конца каждого ответа модели."""
    items = [
        (str(name).strip(), _scope_of(entry).strip())
        for name, entry in (ledger or {}).items()
    ]
    items = [(name, scope) for name, scope in items if name]
    if not items:
        return "Что проверено: инструменты в этом ходе не вызывались."
    parts = []
    for name, scope in items:
        if scope and scope.startswith(f"{name} ("):
            # Область показа сама называет свой инструмент: имя не удваиваем.
            parts.append(scope)
            continue
        parts.append(f"{name} ({scope})" if scope else name)
    return "Что проверено: " + "; ".join(parts) + "."
````

## File: tars/export.py
````python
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
````

## File: tars/extractor.py
````python
"""Распаковка архивов: zip, tar, 7z и rar с защитой папки и пределов.

Один вход для всех архивов чата: файлы не выходят за папку распаковки,
число файлов и общий размер ограничены, ссылки и каталоги пропускаются.
Каждый пропущенный файл получает точную причину, чтобы агент назвал её
человеку вместо общего «не распакован». Запароленные и полностью битые
архивы отклоняются с объяснением, а не пустым результатом.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tarfile
import tempfile
import traceback
import zipfile
import zlib
from pathlib import Path
from typing import Any

from . import documents, errors

# Пределы распаковки: иначе архив съест диск и память.
MAX_FILES = 500
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_FILE_BYTES = 300 * 1024 * 1024
# Сильное сжатие больше не повод пропускать файл: снимки и PDF сжимаются
# сильнее, чем архивы-бомбы. Файл с таким сжатием распаковывается, а в
# заметку уходит точная пара чисел: проверил предел размера.
MAX_RATIO = 120.0
CHUNK_BYTES = 256 * 1024
# Заметка о сильном сжатии: пара точных чисел и чем проверяли файл.
RATIO_NOTE = "сильное сжатие: {size} байт -> {packed} байт, проверен пределом размера"
# Предел работы внешней распаковщика: зависший процесс не должен вешать ход.
UNPACKER_TIMEOUT = 300
# rar распаковываем внешней программой: WinRAR и UnRAR умеют только это,
# 7-Zip тоже читает rar и часто уже стоит в системе.
UNPACKER_NAMES = (
    "WinRAR.exe",
    "UnRAR.exe",
    "unrar",
    "unrar.exe",
    "7z",
    "7z.exe",
    "7za",
    "7za.exe",
)
UNPACKER_PATHS = (
    r"C:\Program Files\WinRAR\UnRAR.exe",
    r"C:\Program Files\WinRAR\WinRAR.exe",
    r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
    r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
)
# Диск это «C:» в начале пути: такой путь ведёт вне папки распаковки.
_DRIVE = re.compile(r"^[A-Za-z]:")
TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")


class _Unpacker:
    """Состояние распаковки: куда пишем, сколько легло, что пропустили."""

    def __init__(self, directory: Path, source_name: str,
                 password: str = "") -> None:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.root = directory.resolve()
        self.source_name = source_name
        # Пароль архива из письма: байты для zipfile, строка для py7zr.
        self.password = bytes(str(password or ""), "utf-8")
        self.password_text = str(password or "")
        self.files: list[str] = []
        self.skipped: list[dict[str, str]] = []
        # Заметки к прочитанным файлам: сильное сжатие называем числами.
        self.notes: list[dict[str, str]] = []
        self.total = 0
        self.encrypted = 0
        self.limited = False

    def skip(self, name: str, reason: str) -> None:
        """Пропущенный файл с точной причиной: её увидит и человек."""
        self.skipped.append({"name": name, "reason": reason})

    def note(self, name: str, text: str) -> None:
        """Заметка к прочитанному файлу: предупреждение без пропуска."""
        self.notes.append({"name": name, "note": text})

    def full(self) -> bool:
        """Предел числа файлов достигнут."""
        return len(self.files) >= MAX_FILES

    def limit(self) -> None:
        """Остаток архива не берём: сработал предел числа файлов."""
        self.limited = True
        self.skip(
            "остальные файлы",
            f"в архиве больше {MAX_FILES} файлов, распакованы первые {MAX_FILES}",
        )

    def file_limit(self, name: str, size: int) -> None:
        """Файл больше абсолютного предела: причина называет точные числа."""
        self.skip(
            name,
            f"файл {name} распаковался бы в {_mb(size)} МБ, "
            f"предел {_mb(MAX_FILE_BYTES)} МБ",
        )

    def total_limit(self, name: str, size: int) -> None:
        """Суммарный предел: причина называет точные числа."""
        self.skip(
            name,
            f"распакованные файлы заняли бы {_mb(self.total + size)} МБ, "
            f"предел {_mb(MAX_TOTAL_BYTES)} МБ",
        )

    def target(self, name: str) -> Path | None:
        """Путь внутри папки распаковки или None с причиной пропуска."""
        target = _safe_path(self.root, name)
        if target is None:
            self.skip(name, "путь ведёт вне папки распаковки")
            return None
        return target

    def save(self, name: str, stream: Any) -> bool:
        """Кладёт один файл архива в папку. Ложь — файл пропущен с причиной."""
        target = self.target(name)
        if target is None:
            return False
        if str(target) in self.files:
            # Два файла в архиве носят одно имя: второй не затираем.
            target = _free_name(target)
        budget = min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - self.total)
        if budget <= 0:
            self.total_limit(name, 0)
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        written = _spool(stream, target, budget)
        if written is None:
            if target.exists():
                target.unlink(missing_ok=True)
            # Предел сработал на абсолютном пороге: причина называет числа.
            if budget == MAX_FILE_BYTES:
                self.file_limit(name, budget + 1)
            else:
                self.total_limit(name, budget)
            return False
        self.total += written
        self.files.append(str(target))
        return True

    def explain(self) -> None:
        """Пустая распаковка получает причину, а не молчание про ноль файлов."""
        if self.files or not self.skipped:
            return
        if self.encrypted:
            raise errors.TarsError(
                f"Архив {self.source_name} защищён паролем. Пароль РосТендер "
                "присылает отдельным письмом или SMS. Распакуйте архив на "
                "компьютере (WinRAR или 7-Zip) и пришлите файлы по одному.",
                step="архив",
                reason="password",
            )
        raise errors.TarsError(
            f"Архив {self.source_name} не читается: все {len(self.skipped)} "
            "файлов внутри пропущены. Скачайте архив заново, а если снова так "
            "— распакуйте его на компьютере и пришлите файлы по одному.",
            step="архив",
            reason="corrupt",
        )

    def result(self) -> dict[str, Any]:
        """Итог распаковки: сколько файлов легло, куда и что пропущено."""
        return {
            "count": len(self.files),
            "files": list(self.files),
            "skipped": list(self.skipped),
            "notes": list(self.notes),
            "encrypted": self.encrypted,
            "limited": self.limited,
        }


def extract(data: bytes, directory: Path, source_name: str = "архив.zip",
            password: str = "") -> dict[str, Any]:
    """Распаковывает архив zip, tar, 7z или rar. Опасные пути отклоняются.

    password — пароль из письма РосТендера: с ним читаются защищённые
    zip и 7z. Без пароля поведение прежнее: защищённые файлы
    пропускаются с причиной «файл защищён паролем».
    """
    kind = _kind(data, source_name)
    if not kind:
        raise errors.TarsError(
            f"Файл {source_name} не похож на архив. Подойдут zip, tar, 7z "
            "или rar.",
            step="архив",
            reason="not_archive",
        )
    target = _Unpacker(directory, source_name, password=password)
    if kind == "zip":
        _zip(data, target)
    elif kind == "tar":
        _tar(data, target)
    elif kind == "7z":
        _seven_z(data, target)
    else:
        _rar(data, target)
    target.explain()
    return target.result()


def _kind(data: bytes, source_name: str) -> str:
    """Формат архива по первым байтам: имя решает только для tar."""
    if not data:
        raise errors.TarsError(
            "Архив пустой. Загрузите файл заново.", step="архив", reason="empty"
        )
    if data[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if data[:6] == b"Rar!\x1a\x07":
        return "rar"
    if data[:2] == b"PK":
        return "zip"
    if data[:3] == b"BZh" or data[:2] == b"\x1f\x8b" or data[:6] == b"\xfd7zXZ\x00":
        return "tar"
    if source_name.lower().endswith(TAR_SUFFIXES):
        return "tar"
    return ""


def _zip(data: bytes, target: _Unpacker) -> None:
    """zip: штатный zipfile, битые записи пропускаем с точной причиной."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise errors.TarsError(
            f"Архив {target.source_name} повреждён: zip не читается. "
            "Скачайте файл заново.",
            step="архив",
            reason="corrupt",
        ) from exc
    with archive:
        for item in archive.infolist():
            name = _repair_name(item.filename)
            if item.is_dir():
                continue
            if target.full():
                target.limit()
                break
            if item.flag_bits & 0x1 and not target.password:
                # Архив с паролем: РосТендер присылает пароль отдельным
                # письмом. Без пароля файл не прочитать.
                target.skip(name, "файл защищён паролем")
                target.encrypted += 1
                continue
            if item.file_size > MAX_FILE_BYTES:
                target.file_limit(name, item.file_size)
                continue
            # Сильное сжатие файл не убивает: снимки и PDF сжимаются сильнее
            # 120 раз. Распаковываем и называем точные числа в заметке,
            # а бомбу ловят абсолютные пределы размера ниже.
            if item.compress_size and item.file_size / item.compress_size > MAX_RATIO:
                target.note(name, RATIO_NOTE.format(size=item.file_size,
                                                    packed=item.compress_size))
            if target.total + item.file_size > MAX_TOTAL_BYTES:
                target.total_limit(name, item.file_size)
                continue
            path = target.target(name)
            if path is None:
                continue
            try:
                with archive.open(item, pwd=target.password) as source, \
                        open(path, "wb") as handle:
                    written = 0
                    while True:
                        block = source.read(CHUNK_BYTES)
                        if not block:
                            break
                        written += len(block)
                        handle.write(block)
            except (zipfile.BadZipFile, EOFError, OSError, zipfile.LargeZipFile,
                    RuntimeError, NotImplementedError, zlib.error) as exc:
                if path.exists():
                    path.unlink(missing_ok=True)
                # Пароль не подошёл: zipfile отвечает RuntimeError.
                if target.password and isinstance(exc, RuntimeError):
                    target.skip(name, "пароль не подошёл")
                    target.encrypted += 1
                    errors.log_error(exc, f"архив {target.source_name}: {name}")
                    continue
                target.skip(name, f"файл повреждён ({_cause(exc)})")
                errors.log_error(exc, f"архив {target.source_name}: {name}")
                continue
            if written > MAX_FILE_BYTES:
                # Абсолютный предел: только он останавливает распаковку.
                path.unlink(missing_ok=True)
                target.file_limit(name, written)
                continue
            if written > item.file_size:
                # Архив обещал меньше, чем отдал: не бомба, а заметка с числами.
                target.note(
                    name,
                    f"файл больше обещанного в архиве: {item.file_size} -> "
                    f"{written}, проверен пределом размера",
                )
            target.total += written
            target.files.append(str(path))


def _tar(data: bytes, target: _Unpacker) -> None:
    """tar, tar.gz и tar.bz2: штатный tarfile, каталоги и ссылки пропускаем."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    except tarfile.TarError as exc:
        raise errors.TarsError(
            f"Архив {target.source_name} повреждён или это не архив tar.",
            step="архив",
            reason="corrupt",
        ) from exc
    with archive:
        for member in archive:
            if member.isdir():
                # Каталоги создаются вместе с файлами, пропускать их молча.
                continue
            if not member.isfile():
                # Ссылки не берём: они могут вести вне папки распаковки.
                target.skip(member.name, "ссылка или особое имя, а не файл")
                continue
            if target.full():
                target.limit()
                break
            if member.size > MAX_FILE_BYTES:
                target.file_limit(member.name, member.size)
                continue
            if target.total + member.size > MAX_TOTAL_BYTES:
                target.total_limit(member.name, member.size)
                continue
            if target.target(member.name) is None:
                continue
            try:
                source = archive.extractfile(member)
                if source is None:
                    target.skip(member.name, "запись архива не читается")
                    continue
                target.save(member.name, source)
            except (OSError, tarfile.TarError) as exc:
                target.skip(member.name, f"файл повреждён ({_cause(exc)})")
                errors.log_error(exc, f"архив {target.source_name}: {member.name}")
                continue


def _seven_z(data: bytes, target: _Unpacker) -> None:
    """7z: разбор py7zr, файлы идут через буфер с той же проверкой пути."""
    try:
        import py7zr
    except ImportError as exc:  # noqa: F821 - библиотека ставится из requirements
        raise errors.TarsError(
            f"архив .7z: {target.source_name} не распакован, не установлена "
            "программа распаковки py7zr. Распакуйте архив на компьютере и "
            "пришлите файлы документами.",
            step="архив",
            reason="no_library",
        ) from exc
    try:
        archive = py7zr.SevenZipFile(
            io.BytesIO(data),
            password=(target.password_text or None),
        )
        members = archive.list()
    except Exception as exc:  # noqa: BLE001 - формат 7z богат на варианты сбоя
        if target.password and "password" in str(exc).lower():
            raise errors.TarsError(
                f"Архив {target.source_name} защищён паролем, пароль из "
                "писем не подошёл. Распакуйте архив на компьютере (WinRAR "
                "или 7-Zip) и пришлите файлы по одному.",
                step="архив",
                reason="password",
            ) from exc
        raise errors.TarsError(
            f"архив .7z: {target.source_name} не читается. Скачайте файл "
            "заново или распакуйте архив на компьютере.",
            step="архив",
            reason="corrupt",
        ) from exc
    needs = archive.needs_password
    if callable(needs):
        needs = needs()
    if needs and not target.password_text:
        # Архив с паролем: без пароля py7zr не отдаёт ни одного файла.
        for member in members:
            if not member.is_directory:
                target.skip(member.filename, "архив защищён паролем")
                target.encrypted += 1
        archive.close()
        return
    try:
        _seven_z_members(archive, members, target)
    finally:
        archive.close()


def _seven_z_members(archive: Any, members: Any, target: _Unpacker) -> None:
    """Файлы 7z через общую папку: размеры проверяем до распаковки."""
    with tempfile.TemporaryDirectory(prefix="tars_7z_") as raw:
        staging = Path(raw)
        for member in members:
            name = member.filename
            if member.is_directory:
                # Каталоги создаются вместе с файлами, пропускать их молча.
                continue
            if target.full():
                target.limit()
                break
            if getattr(member, "is_symlink", False):
                target.skip(name, "ссылка, а не файл")
                continue
            if member.uncompressed > MAX_FILE_BYTES:
                target.file_limit(name, member.uncompressed)
                continue
            if target.total + member.uncompressed > MAX_TOTAL_BYTES:
                target.total_limit(name, member.uncompressed)
                continue
            if target.target(name) is None:
                continue
            try:
                archive.extract(staging, targets=[name])
            except Exception as exc:  # noqa: BLE001 - py7zr бросает свои классы
                target.skip(name, f"файл не распакован ({_cause(exc)})")
                errors.log_error(exc, f"архив 7z {target.source_name}: {name}")
                continue
            staged = _staged(staging, name)
            if staged is None or not staged.is_file():
                target.skip(name, "файл не нашёлся внутри архива")
                continue
            try:
                with open(staged, "rb") as source:
                    if not target.save(name, source):
                        continue
            except OSError as exc:
                target.skip(name, f"файл не прочитан ({_cause(exc)})")
                errors.log_error(exc, f"архив 7z {target.source_name}: {name}")
                continue


def _rar(data: bytes, target: _Unpacker) -> None:
    """rar: внешняя распаковщик, если она есть в системе, иначе честный отказ."""
    suffix = Path(target.source_name).suffix.lower()
    tool = _unpacker()
    if tool is None:
        raise errors.TarsError(
            f"архив {suffix}: в системе нет распаковщика. Поставьте 7-Zip "
            "или пришлите файлы архива документами.",
            step="архив",
            reason="no_unpacker",
        )
    with tempfile.TemporaryDirectory(prefix="tars_rar_") as raw:
        room = Path(raw)
        staging = room / "распаковка"
        staging.mkdir()
        archive_path = room / documents.clean_name(target.source_name)
        archive_path.write_bytes(data)
        command = _unpacker_command(tool, archive_path, staging,
                                    target.password_text)
        try:
            done = subprocess.run(command, capture_output=True, timeout=UNPACKER_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            raise errors.TarsError(
                f"архив {suffix}: распаковщик не запустился ({_cause(exc)}). "
                "Пришлите файлы архива документами.",
                step="архив",
                reason="no_unpacker",
            ) from exc
        if done.returncode != 0:
            detail = _last_line(done) or f"код возврата {done.returncode}"
            if not any(item.is_file() for item in staging.rglob("*")):
                if target.password_text:
                    # Пароль не подошёл: распаковщик отказал целиком.
                    raise errors.TarsError(
                        f"архив {suffix}: не распакован, {detail}. Пароль из "
                        "писем не подошёл. Распакуйте архив на компьютере и "
                        "пришлите файлы по одному.",
                        step="архив",
                        reason="password",
                    )
                raise errors.TarsError(
                    f"архив {suffix}: не распакован, {detail}. Скачайте архив "
                    "заново или пришлите файлы архива документами.",
                    step="архив",
                    reason="corrupt",
                )
            # Файлы легли, но распаковщик ругался: работу не плодим,
            # предупреждение остаётся в журнале.
            errors.log_error(
                f"распаковщик {tool.name} ответил: {detail}",
                f"архив {target.source_name}",
            )
        for path in sorted(staging.rglob("*")):
            if not path.is_file():
                continue
            name = path.relative_to(staging).as_posix()
            if target.full():
                target.limit()
                break
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                target.file_limit(name, size)
                continue
            if target.total + size > MAX_TOTAL_BYTES:
                target.total_limit(name, size)
                continue
            try:
                with open(path, "rb") as source:
                    target.save(name, source)
            except OSError as exc:
                target.skip(name, f"файл не прочитан ({_cause(exc)})")
                errors.log_error(exc, f"архив {target.source_name}: {name}")
                continue


def _unpacker() -> Path | None:
    """Путь к внешней распаковщике rar: сначала PATH, потом типовые папки."""
    for name in UNPACKER_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    for raw in UNPACKER_PATHS:
        candidate = Path(raw)
        if candidate.exists():
            return candidate
    return None


def _unpacker_command(tool: Path, archive: Path, staging: Path,
                     password: str = "") -> list[str]:
    """Команда распаковки: пути не тащим, одинаковые имена разводим сами.

    -ep у UnRAR и WinRAR и команда e у 7-Zip кладут файлы одной папкой:
    иначе путь с диска (C:\\Пользователи\\...) уезжает внутрь папки архива.
    Пароль из письма уходит флагом -p: он приходит отдельным аргументом,
    поэтому в командной строке его никто не видит в открытом виде.
    """
    if tool.name.lower().startswith(("7z", "7za")):
        command = [str(tool), "e", "-y", f'-o"{staging}"']
        if password:
            command.append(f"-p{password}")
        return [*command, str(archive)]
    command = [str(tool), "x", "-y", "-o+", "-ep"]
    if password:
        command.append(f"-p{password}")
    return [*command, str(archive), f"{staging}\\"]


def _free_name(target: Path) -> Path:
    """Свободное имя в той же папке: при совпадении добавляем номер 2, 3, ..."""
    stem, suffix = target.stem, target.suffix
    for index in range(2, 100):
        candidate = target.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    return target.with_name(f"{stem}_ещё{suffix}")


def _staged(staging: Path, name: str) -> Path | None:
    """Где распаковщик положила файл: путь собираем из проверенных частей."""
    parts = [part for part in name.replace("\\", "/").split("/")
             if part not in ("", ".", "..")]
    if not parts:
        return None
    return staging.joinpath(*parts)


def _safe_path(root: Path, name: str) -> Path | None:
    """Путь внутри папки распаковки: имена проходят проверку знаков.

    Имя с «..» или диском в начале не исправляем, а отклоняем: так видно
    попытку выхода из папки, а не тихую перезапись файла в том же корне.
    """
    clean = name.replace("\\", "/").strip()
    if not clean or clean.startswith("/"):
        return None
    parts = clean.split("/")
    if _DRIVE.match(parts[0]) or any(part == ".." for part in parts):
        return None
    parts = [part for part in parts if part not in ("", ".")]
    if not parts:
        return None
    target = root.joinpath(*(documents.clean_name(part) for part in parts))
    target = target.resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _spool(source: Any, target: Path, budget: int) -> int | None:
    """Пишет файл из архива порциями.

    Возвращает число записанных байт или None: сбой записи или превышение
    предела. Превышение отменяет запись: файл на диске не остаётся.
    """
    try:
        with open(target, "wb") as handle:
            written = 0
            while True:
                block = source.read(CHUNK_BYTES)
                if not block:
                    break
                written += len(block)
                if written > budget:
                    return None
                handle.write(block)
    except OSError as exc:
        errors.log_error(exc, f"распаковка в {target.name}")
        return None
    return written


def _mb(size: int) -> int:
    """Размер в мегабайтах: доли отбрасываем, предел называем целым."""
    return int(size or 0) // (1024 * 1024)


def _repair_name(name: str) -> str:
    """Возвращает русские имена из архивов, собранных без флага UTF-8."""
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return name
    return decoded if any("\u0400" <= ch <= "\u04ff" for ch in decoded) else name


def _cause(exc: BaseException) -> str:
    """Точная причина сбоя: свой текст ошибки или класс с его текстом."""
    if isinstance(exc, errors.TarsError):
        return exc.message
    detail = "".join(
        traceback.format_exception_only(type(exc), exc)
    ).strip()
    return detail or type(exc).__name__


def _last_line(done: Any) -> str:
    """Последняя содержательная строка вывода распаковщика: она и есть причина."""
    for stream in (done.stdout, done.stderr):
        try:
            text = bytes(stream or b"").decode("cp866", "replace")
        except Exception:  # noqa: BLE001 - вывод программы может быть битым
            text = str(stream or "")
        for line in reversed(text.splitlines()):
            if line.strip():
                return line.strip()[:200]
    return ""
````

## File: tars/file_tools.py
````python
"""Файлы пользователя: чтение, запись, правка, поиск и рабочие папки."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import errors, knowledge, workspace

# Сколько строк отдаём за одно чтение и сколько знаков влезает в ответ.
READ_LINE_LIMIT = 10000
READ_CHAR_LIMIT = 200000
GREP_LINE_LIMIT = 200
GREP_FILE_LIMIT = 4 * 1024 * 1024
GLOB_LIMIT = 300
# Предел общего вывода: как у результатов инструментов в целом. Обрезка
# до этого предела называется точными числами и способом дочитать остаток.
RESULT_CHAR_LIMIT = 2000000

# Пометка обрезки: точные размеры и следующее действие модели. Формат
# машинночитаемый, чтобы модель могла продолжить чтение сама.
CUT_NOTE_TEMPLATE = (
    "[текст обрезан: показано {shown} знаков из {total}, осталось {rest} "
    "знаков, читайте дальше: {how}]"
)


def _cut_note(shown: int, total: int, how: str) -> str:
    """Точная пометка обрезки: размеры и как дочитать остаток."""
    return CUT_NOTE_TEMPLATE.format(
        shown=int(shown), total=int(total), rest=int(total) - int(shown),
        how=str(how or "инструмент чтения по тому же файлу"),
    )


# Форматы, которые читаем как обычный текст: документы и картинки идут в
# knowledge, он распознаёт их текст (в том числе сканы).
TEXT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".log", ".json", ".ini", ".cfg", ".yaml",
    ".yml", ".toml", ".csv", ".tsv", ".py", ".bat", ".cmd", ".ps1", ".srt",
    ".url",
}
# Двоичные файлы: grep по ним ищет мусор, поэтому пропускаем.
BINARY_SUFFIXES = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".png", ".jpg",
    ".jpeg", ".webp", ".zip", ".rar", ".7z", ".exe", ".dll", ".db", ".ttf",
    ".otf", ".woff", ".woff2",
}


def _decode(data: bytes) -> str:
    """Текст файла: UTF-8, затем Windows-1251 для старых файлов."""
    for encoding in ("utf-8", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _positive(value: Any, default: int) -> int:
    """Положительное число из аргумента: пустое или испорченное даёт значение по умолчанию."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _times(count: int) -> str:
    """Склонение слова «раз»: 2 раза, 5 раз."""
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "раза"
    return "раз"


def read_file(args: dict[str, Any]) -> str:
    """Читает файл из рабочей папки: текст с номерами строк."""
    args = args or {}
    raw = str(args.get("path") or args.get("file") or "").strip()
    if not raw:
        raise errors.TarsError(
            "Укажите путь к файлу: «прочитай файл C:\\Тендеры\\договор.pdf».",
            step="файлы",
        )
    target = workspace.resolve(raw)
    if not target.exists():
        raise errors.TarsError(
            f"Файла «{target.name}» нет по пути {target}. Проверьте имя и папку.",
            step="файлы",
        )
    if target.is_dir():
        raise errors.TarsError(
            f"«{target.name}» — папка. Список файлов даёт glob, поиск текста — grep.",
            step="файлы",
        )
    offset = max(0, _positive(args.get("offset"), 1) - 1)
    limit = min(_positive(args.get("limit"), READ_LINE_LIMIT), READ_LINE_LIMIT)
    suffix = target.suffix.lower()
    recognized = suffix not in TEXT_SUFFIXES
    if recognized:
        # PDF, DOCX, XLSX, PPTX и картинки: текст берёт база знаний, сканы читает OCR.
        text = knowledge.extract_text(target)
    else:
        text = _decode(target.read_bytes())
    lines = text.splitlines()
    total = len(lines)
    window = lines[offset:offset + limit]
    head = [f"Файл: {workspace.display(target)} ({target.stat().st_size} байт)"]
    if recognized:
        head.append(
            "Текст распознан из файла: нумерация строк идёт по результату распознавания."
        )
    head.append(f"Строк в файле: {total}. Показываю строки {offset + 1}-{offset + len(window)}.")
    if not window:
        head.append("Здесь строк нет: файл пустой или смещение больше числа строк.")
        return "\n".join(head)
    body = "\n".join(
        f"{offset + number}\t{line}" for number, line in enumerate(window, start=1)
    )
    answer = "\n".join(head) + "\n" + body
    if len(answer) > READ_CHAR_LIMIT:
        # Обрезка называет точные размеры и следующее действие: молчаливой
        # потери текста нет, модель дочитывает файл порцией.
        next_line = offset + len(window) + 1
        answer = answer[:READ_CHAR_LIMIT] + "\n" + _cut_note(
            READ_CHAR_LIMIT, len(answer),
            f"read_file path={target} offset={next_line} "
            f"limit={limit}, doc_read_file или kb_read",
        )
    return answer


def write_file(args: dict[str, Any]) -> str:
    """Создаёт или перезаписывает файл в рабочей папке."""
    args = args or {}
    raw = str(args.get("path") or args.get("file") or "").strip()
    if not raw:
        raise errors.TarsError(
            "Укажите путь к файлу: «запиши файл C:\\Тендеры\\список.txt».", step="файлы"
        )
    content = args.get("content")
    if content is None:
        content = args.get("text") or ""
    target = workspace.resolve(raw)
    if target.is_dir():
        raise errors.TarsError(
            f"«{target.name}» — папка. Укажите имя файла внутри папки.", step="файлы"
        )
    body = str(content)
    existed = target.exists()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    except OSError as exc:
        raise errors.TarsError(errors.handle(exc, "запись файла"), step="файлы") from exc
    action = "перезаписан" if existed else "создан"
    return (
        f"Файл {action}: {workspace.display(target)} ({target}). "
        f"Знаков записано: {len(body)}."
    )


def edit_file(args: dict[str, Any]) -> str:
    """Заменяет точный фрагмент текста в файле рабочей папки."""
    args = args or {}
    raw = str(args.get("path") or args.get("file") or "").strip()
    old = str(args.get("old_string") or "")
    new = str(args.get("new_string") or "")
    if not raw:
        raise errors.TarsError("Укажите путь к файлу.", step="файлы")
    if not old.strip():
        raise errors.TarsError(
            "Укажите old_string: какой текст заменить. Берите строку из read_file.",
            step="файлы",
        )
    if old == new:
        raise errors.TarsError(
            "Новый текст совпадает со старым. Менять нечего.", step="файлы"
        )
    target = workspace.resolve(raw)
    if not target.is_file():
        raise errors.TarsError(
            f"Файла «{target.name}» нет по пути {target}. "
            "Сначала создайте его через write_file.",
            step="файлы",
        )
    text = target.read_text(encoding="utf-8", errors="replace")
    count = text.count(old)
    if count == 0:
        raise errors.TarsError(
            f"В файле {workspace.display(target)} такого текста нет. "
            "Правка не внесена: скопируйте строку из read_file дословно.",
            step="файлы",
        )
    if count > 1:
        raise errors.TarsError(
            f"Такой текст есть в файле {workspace.display(target)} "
            f"{count} {_times(count)}. Допишите в old_string соседние строки, "
            "чтобы совпадение осталось одно.",
            step="файлы",
        )
    try:
        target.write_text(text.replace(old, new, 1), encoding="utf-8")
    except OSError as exc:
        raise errors.TarsError(errors.handle(exc, "правка файла"), step="файлы") from exc
    return (
        f"Файл исправлен: {workspace.display(target)} ({target}). "
        "Замена внесена в одно место."
    )


def glob_files(args: dict[str, Any]) -> str:
    """Ищет файлы по шаблону в разрешённых папках: «**/*.pdf»."""
    args = args or {}
    pattern = str(args.get("pattern") or "").strip()
    if not pattern:
        raise errors.TarsError(
            "Укажите шаблон: «**/*.pdf» найдёт все PDF в рабочих папках.",
            step="файлы",
        )
    found: list[Path] = []
    for root in workspace.roots():
        if not root.is_dir():
            continue
        try:
            candidates = list(root.glob(pattern))
        except (ValueError, NotImplementedError) as exc:
            raise errors.TarsError(
                f"Не получилось разобрать шаблон «{pattern}». "
                "Пример рабочего шаблона: «**/*.pdf».",
                step="файлы",
            ) from exc
        found.extend(item for item in candidates if item.is_file())
    unique: dict[str, Path] = {}
    for item in found:
        unique.setdefault(str(item).lower(), item)
    ordered = sorted(
        unique.values(), key=lambda item: (item.name.lower(), str(item).lower())
    )
    if not ordered:
        return f"По шаблону «{pattern}» файлов не нашлось."
    lines = [f"Нашлось файлов: {len(ordered)}"]
    for item in ordered[:GLOB_LIMIT]:
        lines.append(f"- {workspace.display(item)}\t({item})")
    if len(ordered) > GLOB_LIMIT:
        lines.append(
            f"[показано {GLOB_LIMIT} файлов из {len(ordered)}: назовите папку точнее]"
        )
    answer = "\n".join(lines)
    if len(answer) > RESULT_CHAR_LIMIT:
        # Предел общий для всех инструментов: обрезка называет точные
        # числа и следующий шаг, молчаливой потери списка нет.
        answer = answer[:RESULT_CHAR_LIMIT] + "\n" + _cut_note(
            RESULT_CHAR_LIMIT, len(answer),
            "назовите папку точнее или сузьте шаблон (pattern)",
        )
    return answer


def _walk(folder: Path) -> list[Path]:
    """Все файлы папки: подпапки обходим рекурсивно."""
    if not folder.is_dir():
        return []
    return [item for item in sorted(folder.rglob("*")) if item.is_file()]


def grep_files(args: dict[str, Any]) -> str:
    """Ищет регулярное выражение по файлам рабочих папок."""
    args = args or {}
    pattern = str(args.get("pattern") or args.get("query") or "").strip()
    if not pattern:
        raise errors.TarsError(
            "Укажите, что искать: слово или фрагмент, например «договор».",
            step="файлы",
        )
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise errors.TarsError(
            f"Не получилось разобрать выражение «{pattern}»: {exc}. "
            "Ищите простым словом, например «договор».",
            step="файлы",
        ) from exc
    limit = min(_positive(args.get("limit"), GREP_LINE_LIMIT), 1000)
    raw_path = str(args.get("path") or "").strip()
    if raw_path:
        target = workspace.resolve(raw_path)
        if not target.exists():
            raise errors.TarsError(
                f"Не нашлось «{target.name}» по пути {target}.", step="файлы"
            )
        files = [target] if target.is_file() else _walk(target)
    else:
        files: list[Path] = []
        for root in workspace.roots():
            files.extend(_walk(root))
    matches: list[str] = []
    scanned = 0
    for item in files:
        if len(matches) >= limit:
            break
        if item.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            # Большие файлы пропускаем: чтение целиком жрет память и время.
            if item.stat().st_size > GREP_FILE_LIMIT:
                continue
            text = _decode(item.read_bytes())
        except (OSError, UnicodeDecodeError):
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), start=1):
            if len(matches) >= limit:
                break
            if regex.search(line):
                matches.append(f"{workspace.display(item)}:{number}:{line.strip()}")
    if not matches:
        return (
            f"По запросу «{pattern}» ничего не нашлось. "
            f"Просмотрено файлов: {scanned}."
        )
    lines = [f"Нашлось строк: {len(matches)}"]
    lines.extend(matches)
    lines.append(f"[просмотрено файлов: {scanned}]")
    if len(matches) >= limit:
        lines.append(f"[показано {limit} строк: уточните запрос или папку]")
    answer = "\n".join(lines)
    if len(answer) > RESULT_CHAR_LIMIT:
        # Обрезка называет точные числа и следующий шаг: grep продолжается
        # тем же запросом с меньшим limit или по одному файлу (path).
        answer = answer[:RESULT_CHAR_LIMIT] + "\n" + _cut_note(
            RESULT_CHAR_LIMIT, len(answer),
            "grep с тем же pattern и меньшим limit или path=«путь к файлу»",
        )
    return answer


def workspace_add_dir(args: dict[str, Any]) -> str:
    """Добавляет папку пользователя в разрешённые рабочие папки."""
    args = args or {}
    raw = str(args.get("path") or args.get("folder") or args.get("dir") or "").strip()
    if not raw:
        raise errors.TarsError(
            "Укажите папку: «работай с папкой C:\\Тендеры».", step="рабочая папка"
        )
    result = workspace.add_dir(raw)
    return (
        f"{result} Файлы этой папки теперь доступны инструментам read_file, "
        "write_file, edit_file, glob и grep."
    )


def workspace_list(args: dict[str, Any]) -> str:
    """Показывает режим разрешений и список рабочих папок."""
    args = args or {}
    del args
    mode = workspace.permissions_mode()
    mode_text = (
        "«Сам»: безопасные действия выполняются без вопросов"
        if mode == workspace.MODE_SELF
        else "«Спрашивай»: каждое изменение данных требует подтверждения"
    )
    lines = [f"Режим разрешений: {mode_text}."]
    lines.append("Разрешённые рабочие папки:")
    for root in workspace.roots():
        lines.append(f"- {workspace.display(root)}\t({root})")
    lines.append(
        "Чтобы работала другая папка, скажите агенту: «работай с папкой <путь>»."
    )
    return "\n".join(lines)


TOOLS = (
    {
        "name": "read_file",
        "description": (
            "Читает файл из рабочей папки и показывает текст с номерами строк. "
            "Читает PDF, DOCX, XLSX, PPTX, XLS, ODT, ODS, DOC, RTF, CSV, HTML, "
            "XML и картинки, включая TIFF (распознаёт текст, в том числе "
            "сканы), а также обычные текстовые файлы. Электронные подписи "
            "(sig, p7s, sign) пропускаются. Вызывай, когда просят «прочитай файл "
            "C:\\Тендеры\\договор.pdf» или «покажи, что в notes.txt». "
            "Аргумент offset задаёт первую строку, limit — сколько строк показать."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу внутри разрешённой рабочей папки",
                },
                "offset": {
                    "type": "integer",
                    "description": "С какой строки читать (по умолчанию 1)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Сколько строк показать (по умолчанию 10000)",
                },
            },
            "required": ["path"],
        },
        "handler": read_file,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
    {
        "name": "write_file",
        "description": (
            "Создаёт или перезаписывает файл в рабочей папке. Вызывай, когда "
            "пользователь просит «сохрани текст в файл C:\\Тендеры\\ответ.txt» "
            "или «создай файл список.txt с этим содержанием»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу внутри разрешённой рабочей папки",
                },
                "content": {
                    "type": "string",
                    "description": "Что записать в файл",
                },
            },
            "required": ["path", "content"],
        },
        "handler": write_file,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
    {
        "name": "edit_file",
        "description": (
            "Заменяет точный фрагмент текста в файле рабочей папки. Вызывай, "
            "когда пользователь просит «поменяй в договоре сумму на 150000» или "
            "«исправь строку в notes.txt». Фрагмент должен встречаться в файле "
            "ровно один раз: берите его дословно из read_file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу внутри разрешённой рабочей папки",
                },
                "old_string": {
                    "type": "string",
                    "description": "Какой текст заменить (дословно из файла)",
                },
                "new_string": {
                    "type": "string",
                    "description": "На что заменить",
                },
            },
            "required": ["path", "old_string", "new_string"],
        },
        "handler": edit_file,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
    {
        "name": "glob",
        "description": (
            "Находит файлы по шаблону в разрешённых рабочих папках. Шаблон "
            "как «**/*.pdf» или «**/*.xlsx»: звёздочки — любые символы, "
            "две звёздочки — любое число папок. Вызывай, когда пользователь "
            "просит «найди в папке файлы *.xlsx» или «покажи все PDF»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Шаблон пути, например «**/*.pdf»",
                },
            },
            "required": ["pattern"],
        },
        "handler": glob_files,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
    {
        "name": "grep",
        "description": (
            "Ищет слово или регулярное выражение по файлам рабочих папок и "
            "возвращает строки в виде «файл:строка:текст». Вызывай, когда "
            "пользователь просит «найди слово договор в моих файлах» или "
            "«где встречается ИНН 7707083893». Необязательный path ограничивает "
            "поиск одной папкой или файлом."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Что искать: слово или регулярное выражение",
                },
                "path": {
                    "type": "string",
                    "description": "Папка или файл, где искать (по умолчанию все рабочие папки)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Сколько строк показать (по умолчанию 200)",
                },
            },
            "required": ["pattern"],
        },
        "handler": grep_files,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
    {
        "name": "workspace_add_dir",
        "description": (
            "Добавляет папку пользователя в разрешённые рабочие папки. Вызывай, "
            "когда пользователь просит «работай с папкой C:\\Тендеры» или "
            "«посмотри файлы в папке D:\\Отчёты», а эта папка ещё не разрешена."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к папке, например C:\\Тендеры",
                },
            },
            "required": ["path"],
        },
        "handler": workspace_add_dir,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
    {
        "name": "workspace_list",
        "description": (
            "Показывает режим разрешений и список разрешённых рабочих папок. "
            "Вызывай, когда пользователь спрашивает «с какими папками ты "
            "работаешь» или «какой режим разрешений»."
        ),
        "parameters": {"type": "object", "properties": {}},
        "handler": workspace_list,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
)
````

## File: tars/fonts.py
````python
"""Шрифты с кириллицей: Liberation Serif и Liberation Sans в Data/fonts."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from typing import Any

from . import config, errors

LIB_DIR = config.DATA_DIR / "fonts"

# Файл .deb с нативными TTF. Альтернативные зеркала на случай сбоя одного.
DEB_URLS = (
    "https://mirror.yandex.ru/debian/pool/main/f/fonts-liberation2/"
    "fonts-liberation2_2.1.5-1_all.deb",
    "http://ftp.debian.org/debian/pool/main/f/fonts-liberation2/"
    "fonts-liberation2_2.1.5-1_all.deb",
    "https://deb.debian.org/debian/pool/main/f/fonts-liberation2/"
    "fonts-liberation2_2.1.5-1_all.deb",
)
DEB_INNER = "./usr/share/fonts/truetype/liberation2/"

# Liberation Sans берём одним начертанием: план требует три файла,
# поэтому жирный sans в документах не используется.
FONTS = {
    "serif": {"regular": "LiberationSerif-Regular.ttf", "bold": "LiberationSerif-Bold.ttf"},
    "sans": {"regular": "LiberationSans-Regular.ttf"},
}
REQUIRED = ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf", "LiberationSans-Regular.ttf")
MIN_BYTES = 100 * 1024
MIN_GLYPH = 1

CYRILLIC = (
    0x0410, 0x042F, 0x0401, 0x0451, 0x2116, 0x00AB, 0x00BB, 0x2014, 0x2116,
)
FONT_NAMES = {
    ("serif", "regular"): "TARS-Serif",
    ("serif", "bold"): "TARS-Serif-Bold",
    ("sans", "regular"): "TARS-Sans",
    ("sans", "bold"): "TARS-Sans-Bold",
}

_download_message = (
    "Не удалось скачать шрифты с кириллицей. Проверьте интернет: без них "
    "документы соберутся без русских букв."
)


def path_for(family: str, weight: str = "regular") -> Path:
    """Адрес файла шрифта. Семейство: serif или sans; начертание: regular или bold."""
    family = family if family in FONTS else "serif"
    weight = weight if weight in ("regular", "bold") else "regular"
    return LIB_DIR / FONTS[family][weight]


def _read_deb(url: str) -> bytes:
    import httpx

    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        response = client.get(url)
    if response.status_code >= 400:
        raise OSError(f"зеркало ответило {response.status_code}")
    return response.content


def _extract_fonts(deb: bytes) -> dict[str, bytes]:
    """Достаёт TTF из архива .deb: ar-конверт плюс data.tar.xz."""
    if deb[:8] != b"!<arch>\n":
        raise OSError("не архив .deb")
    found: dict[str, bytes] = {}
    position = 8
    while position + 60 <= len(deb):
        header = deb[position : position + 60]
        name = header[0:16].decode("ascii", "ignore").strip()
        size = int(header[48:58].decode("ascii", "ignore").strip() or 0)
        body = deb[position + 60 : position + 60 + size]
        if name.startswith("data.tar"):
            with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as tar:
                for member in tar.getmembers():
                    if not member.name.startswith(DEB_INNER) or not member.isfile():
                        continue
                    handle = tar.extractfile(member)
                    if handle is None:
                        continue
                    found[Path(member.name).name] = handle.read()
        position += 60 + size + (size % 2)
    return found


def _check_file(name: str, data: bytes) -> None:
    """Проверяет размер файла и наличие кириллических знаков."""
    if len(data) < MIN_BYTES:
        raise errors.TarsError(
            f"Шрифт {name} слишком маленький. Скачайте шрифты заново.",
            step="шрифты",
        )
    from reportlab.pdfbase.ttfonts import TTFont

    try:
        face = TTFont(name, io.BytesIO(data)).face
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        raise errors.TarsError(
            f"Файл шрифта {name} не читается. Скачайте шрифты заново.",
            step="шрифты",
        ) from exc
    for code in CYRILLIC:
        if not face.charToGlyph or face.charToGlyph.get(code, 0) < MIN_GLYPH:
            raise errors.TarsError(
                f"В шрифте {name} нет русских букв. Документы выйдут без кириллицы.",
                step="шрифты",
            )


def ready() -> bool:
    """True, если все нужные шрифты на диске и прошли проверку размера."""
    for name in REQUIRED:
        path = LIB_DIR / name
        if not path.exists() or path.stat().st_size < MIN_BYTES:
            return False
    return True


def ensure() -> dict[str, Path]:
    """Гарантирует шрифты с кириллицей: проверяет диск, при необходимости качает."""
    config.ensure_dirs()
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    missing = [name for name in REQUIRED if not (LIB_DIR / name).exists()]
    if missing:
        last: Exception | None = None
        for url in DEB_URLS:
            try:
                found = _extract_fonts(_read_deb(url))
            except Exception as exc:  # noqa: BLE001 - зеркало может не ответить
                last = exc
                continue
            for name in REQUIRED:
                data = found.get(name)
                if data:
                    (LIB_DIR / name).write_bytes(data)
            break
        else:
            errors.log_error(last or OSError("нет зеркал"), "шрифты")
            raise errors.TarsError(_download_message, step="шрифты")
    result: dict[str, Path] = {}
    for name in REQUIRED:
        path = LIB_DIR / name
        if not path.exists():
            raise errors.TarsError(_download_message, step="шрифты")
        data = path.read_bytes()
        _check_file(name, data)
        result[name] = path
    return result


def state() -> dict[str, Any]:
    """Состояние шрифтов для ответа пользователю: только имена и размеры."""
    items = []
    for name in REQUIRED:
        path = LIB_DIR / name
        items.append(
            {
                "name": name,
                "size": path.stat().st_size if path.exists() else 0,
                "ready": path.exists() and path.stat().st_size >= MIN_BYTES,
            }
        )
    return {"fonts": items, "ready": all(item["ready"] for item in items)}


def tool_state(args: dict[str, Any]) -> str:
    del args
    data = state()
    if data["ready"]:
        lines = [f"- {item['name']} ({item['size'] // 1024} КБ)" for item in data["fonts"]]
        return "Шрифты с кириллицей на месте:\n" + "\n".join(lines)
    return "Шрифты с кириллицей не загружены. Скачируются при первой генерации документа."
````

## File: tars/guide.py
````python
# -*- coding: utf-8 -*-
"""Встроенный гайдлайн «Справка / Как пользоваться»: разделы и примеры запросов."""

from __future__ import annotations

from typing import Any

INTRO = (
    "ТАРС готовит документы, ищет закупки, следит за складом и читает почту. "
    "Программа работает на этом компьютере, данные хранятся в папке Data рядом "
    "с программой. Телефон подключается по QR-коду и работает с той же базой: "
    "модель и настройки меняются сразу на обоих."
)

SECTIONS: list[dict[str, Any]] = [
    {
        "id": "about",
        "title": "Что программа делает для вас",
        "blocks": [
            {"kind": "text", "value":
                "ТАРС — деловой помощник предпринимателя. Вы пишете просьбу "
                "обычными словами, программа делает работу: собирает документ, "
                "ищет закупку, проверяет склад, читает письмо. Все данные "
                "остаются на этом компьютере."},
            {"kind": "list", "items": [
                "Документы: договор, смета, акт, коммерческое предложение, "
                "презентация, письмо, заявка на участие.",
                "Закупки: поиск, карточка, разбор по вашим стоп-правилам, "
                "скачивание документов.",
                "Склад: позиции, остатки, списание, сверка сметы со складом.",
                "Сотрудники: карточки с паспортными данными и вложениями.",
                "Почта: проверка ящика, предпросмотр письма, отправка только "
                "после вашего подтверждения.",
                "Память: правила оформления и навыки хранятся навсегда.",
                "Раздел «Настройки»: ключи, печать, организация, сотрудники, "
                "расписание, резервные копии и остальное.",
            ]},
        ],
    },
    {
        "id": "talk",
        "title": "Как разговаривать с программой",
        "blocks": [
            {"kind": "text", "value":
                "Особых команд не нужно. Пишите просьбу так, как сказали бы "
                "исполнителю. Программа сама выберет инструмент и выполнит "
                "работу."},
            {"kind": "list", "items": [
                "Пишите просьбу целиком: «сделай договор поставки кабеля на "
                "100 метров».",
                "Говорите по-человечески: «сделай как вчера», "
                "«как обычно», «оформи», «нужный документ», «тот файл ещё "
                "раз». Программа понимает по смыслу, а не по точным "
                "словам.",
                "«Как вчера» и «как обычно» значат: взять прошлый документ "
                "или правила из памяти за образец.",
                "«Тот файл», «который делали», «вот этот» значат: файл из "
                "раздела «Файлы» этого чата.",
                "Не хватает данных — программа спросит. Суммы, сроки и "
                "реквизиты она не придумывает.",
                "Прикрепите файл или фото кнопкой скрепки. Программа читает "
                "PDF, DOCX, XLSX и картинки.",
                "Режим «Сделай» выполняет работу, «Советуй» только отвечает.",
                "Глубина размышлений: «Быстрый» — модель отвечает без размышлений "
                "(effort none), «Глубокий» — глубокие размышления (effort high), "
                "«Авто» — программа выбирает сама по каждому сообщению и пишет "
                "причину в панели над чатом. "
                "Размышления и результаты инструментов видны в своде «Шаги "
                "агента» прямо в чате.",
                "Долгий ответ останавливается кнопкой «Стоп».",
                "Нажмите на пример в «Справке» — он попадёт в поле ввода.",
                "Ключи: скажите «вставлю ключ следующим сообщением» и "
                "отправьте значение следующим сообщением. Программа попросит "
                "подтверждение и сохранит ключ через инструмент "
                "request_secret, значение не остаётся в чате.",
                "Модель: команда /model или фраза «выбери модель …».",
                "Программа отвечает только той моделью, которую вы выбрали. "
                "Если площадка подменяет модель, программа повторяет запрос "
                "один раз и останавливает работу: продолжать на подмене "
                "нельзя. Выберите модель в тулбаре или свяжитесь с "
                "провайдером.",
                "Навыки добавляются фразой «добавь навык по ссылке …».",
                "Рабочая папка: «работай с папкой …» — программа берёт и "
                "кладёт файлы туда.",
                "Документ по образцу: «по образцу …» — программа берёт файл "
                "из раздела «Файлы» этого чата.",
                "Большая задача: «разбери всю папку с закупкой» — программа "
                "сама составляет план в списке задач, работает по шагам и "
                "отмечает сделанное в чате.",
                "Файлы любого размера: «загрузи архив с тендером в свою "
                "память» — папка или архив попадают в базу знаний, программа "
                "скажет, сколько файлов загрузила и что пропустила.",
                "Образец: «сделай КП по образцу этого файла» — программа "
                "следует присланному образцу точно.",
                "В каждом разделе настроек есть подсказка «Или скажите в "
                "чате» и кнопка «Сказать в чате»: фраза сразу попадает в "
                "поле ввода.",
            ]},
        ],
    },
    {
        "id": "documents",
        "title": "Документы по одной фразе",
        "blocks": [
            {"kind": "text", "value":
                "Скажите «сделай …» и что за документ. Программа подставит "
                "реквизиты вашей организации из Настроек и сохранит файл в "
                "раздел «Файлы»."},
            {"kind": "text", "value":
                "Файл можно удалить из раздела «Файлы»: кнопка «Удалить» "
                "на карточке убирает его из списка и с диска."},
            {"kind": "list", "items": [
                "Договор: стороны с реквизитами, предмет, цена и порядок "
                "расчётов, сроки, ответственность, подписи.",
                "Смета: таблица «номер, наименование, единица, количество, "
                "цена, сумма» с итогами.",
                "Акт сверки взаимных расчётов, акт КС-2 и справка КС-3.",
                "Коммерческое предложение: обращение, таблица позиций с "
                "ценой, условия оплаты, контакты.",
                "Презентация: титульный слайд и по слайду на раздел.",
                "Письмо: адресат, тема, суть просьбы, сроки, подпись.",
                "Заявка на участие в закупке: сведения об участнике, "
                "продукция, цена, подписи.",
            ]},
            {"kind": "text", "value":
                "Форматы документов: PDF, DOCX, XLSX, CSV, PPTX. Назовите "
                "формат в просьбе — иначе программа выберет сама."},
            {"kind": "examples", "items": [
                "сделай договор поставки кабеля 100 метров по 250 рублей",
                "составь смету на ремонт офиса",
                "сделай коммерческое предложение на поставку окон",
                "сделай акт сверки за октябрь в Excel",
                "сделай презентацию компании на пять слайдов",
                "сделай заявку на участие в закупке электрики",
            ]},
        ],
    },
    {
        "id": "templates",
        "title": "Свои бланки (шаблоны документов)",
        "blocks": [
            {"kind": "text", "value":
                "Если у вас свой фирменный бланк, загрузите его один раз: "
                "Настройки → Шаблоны документов. Шаблон должен быть файлом "
                "DOCX. Дальше программа копирует бланк и меняет только "
                "переменные части. Оригинал шаблона не меняется."},
            {"kind": "list", "items": [
                "Реквизиты в шаблоне ставьте метками: {{inn}}, "
                "{{bank_account}}, {{address}}, {{bank_name}}, {{bic}}.",
                "Программа сама увидит эти метки и подставит реквизиты вашей "
                "организации.",
                "Заполняет шаблон только вашими данными: названия, количества, "
                "суммы она не выдумывает.",
                "Метка «________» или текст «№ ________ от ________» "
                "остаётся пропуском, если данных нет.",
                "Замена меток идёт без протекания: метка вида {{inn}} без "
                "данных превращается в прочерк «________» и в готовом "
                "документе не остаётся.",
            ]},
            {"kind": "examples", "items": [
                "сделай договор по шаблону «Мой договор» для кабеля "
                "100 метров по 250 рублей",
            ]},
        ],
    },
    {
        "id": "style",
        "title": "Оформление документов",
        "blocks": [
            {"kind": "text", "value":
                "Какие файлы программа читает: PDF, в том числе сканы без "
                "текстового слоя (распознаёт через модель), DOCX, XLSX, "
                "XLS, TXT, CSV, MD, PPTX, картинки PNG, JPG, JPEG, WEBP "
                "и архивы ZIP (в том числе архивы документов закупок с "
                "РосТендера). Сканы и картинки программа распознаёт сама, "
                "преобразовывать файлы не нужно. Старый DOC не читает: "
                "сохраните файл как DOCX («Сохранить как» в Office). "
                "Распознавание сканов тратит запросы модели: до 10 страниц "
                "за один файл."},
            {"kind": "text", "value":
                "Пришлите файл-образец и скажите «оформляй документы как "
                "этот образец». Программа прочитает образец и сохранит "
                "правило оформления. Оно применяется по просьбе: «как в "
                "образце», «по стилю образца», «используй правило "
                "оформления». Обычные документы программа собирает по "
                "вашей просьбе, без изученного оформления, поэтому "
                "документы разных заказчиков не выглядят одинаково."},
            {"kind": "list", "items": [
                "Имена людей программа пишет как «Фамилия И.О.» в подписях, "
                "таблицах и полях документов. Полное имя остаётся там, где "
                "оно обязательно: паспортные данные и «в лице …».",
                "Из образца DOCX программа читает шрифт, размер, поля, "
                "выравнивание и интервал.",
                "Из PDF программа читает только поля: шрифт и размер "
                "возьмите из образца вручную.",
                "Уточните правило словами «поля 15 мм», если нужно другое "
                "значение.",
                "Правило хранится в Настройках, раздел «Память и навыки». "
                "Его можно выключить галочкой, не удаляя.",
            ]},
        ],
    },
    {
        "id": "memory",
        "title": "Память и навыки",
        "blocks": [
            {"kind": "text", "value":
                "Скажите «Запомни правило: шрифт Times New Roman 14, поля "
                "20 мм». Правило работает в каждом новом документе. Список "
                "правил и навыков живёт в Настройках, раздел «Память и "
                "навыки»."},
            {"kind": "list", "items": [
                "Стандартные навыки уже есть: Договор, Коммерческое "
                "предложение, Акт сверки, Акт КС-2 и КС-3, Смета, "
                "Презентация, Письмо, Заявка на участие.",
                "Свой навык — это файл SKILL.md: название и текст, как "
                "оформить документ.",
                "Навык добавляется по ссылке на GitHub: «добавь навык по "
                "ссылке <url> и проверь, что работает». Программа сама "
                "возьмёт текст файла.",
                "Команда /skills показывает все навыки.",
                "Команда /help напомнит про команды и правила памяти.",
            ]},
        ],
    },
    {
        "id": "tenders",
        "title": "Закупки (РосТендер)",
        "blocks": [
            {"kind": "text", "value":
                "Раздел «Тендеры» в Настройках показывает лимиты, шаблоны "
                "поиска, поиск и разбор закупки. Тем же управляет и чат."},
            {"kind": "list", "items": [
                "Остаток дневного лимита: «проверь остаток». Лимит "
                "сбрасывается в полночь по московскому времени.",
                "Шаблоны поиска из личного кабинета: «покажи шаблоны "
                "поиска».",
                "Поиск: «найди закупки по шаблону 12», «найди закупки по "
                "слову кабель в Московской области». Надёжный путь это шаблон: "
                "в официальном API РосТендера нет поиска по словам, поэтому "
                "слова работают, только если площадка отвечает. Шаблон это "
                "сохранённый поиск: критерии задают один раз на сайте, а "
                "площадка сама держит в шаблоне все подходящие закупки, включая "
                "новые. Закупки в шаблон не добавляют вручную. Если закупки в "
                "шаблоне нет, значит она не подходит под критерии (слово, "
                "регион, цена).",
                "Карточка закупки по номеру: цена, этап закупки, сроки.",
                "Разбор по вашим стоп-правилам: программа находит цитаты в "
                "документах и даёт вердикт, проходите ли вы.",
                "Документы закупки скачиваются архивом и раскладываются по "
                "файлам в чате.",
                "Письма РосТендера: закупки из писем сайта тоже попадают в чат "
                "«Слежение за закупками» (переключатель в Настройках → Почта). "
                "Новые закупки из писем программа складывает в список "
                "«Настройки → Следить за закупками → Закупки из писем». Кнопка "
                "«Разобрать» даёт вердикт «брать», «отклонить» или «уточнить» "
                "по вашим стоп-правилам. Галочка «Разобрать новые закупки из "
                "писем самому» включена по умолчанию: разбор тратит запросы "
                "модели. Когда в документах не хватает данных или условия "
                "противоречат друг другу, программа сама составляет письмо с "
                "вопросами заказчику, берёт реквизиты из карточки организации, "
                "находит почту заказчика в документах и отправляет письмо. "
                "Почты заказчика в документах нет — программа просит адрес в "
                "чате. Выключить автоотправку: «Настройки → Следить за "
                "закупками».",
            ]},
            {"kind": "text", "value":
                "Слежение за закупками: скажите «следи за словом кабель» или "
                "«следи за шаблоном 12». Программа проверяет сама — раз в день "
                "или каждый час. Проверка по шаблону работает всегда, по словам — "
                "если площадка отвечает на словесный поиск. Новые "
                "закупки приходят сообщением в чат «Слежение за закупками». "
                "С включённой галочкой «Письмо» новости уходят и на "
                "Яндекс.Почту."},
            {"kind": "examples", "items": [
                "найди закупки по шаблону «Электро»",
                "разбери закупку № 0770100000326000123 и скажи, прохожу ли я",
                "скачай документы закупки № 0770100000326000123",
                "следи за словом кабель",
                "следи за шаблоном 12",
            ]},
            {"kind": "warning", "value":
                "Программа не подаёт заявки на государственных площадках и не "
                "работает с их системами. Она готовит документы и говорит, "
                "брать ли закупку."},
            {"kind": "text", "value":
                "Что умеет API РосТендера (по официальной документации): "
                "проверить ключ и дневной лимит; отдать карточку закупки по "
                "номеру; отдать архив документов закупки; показать закупки по "
                "сохранённому шаблону, избранное и метки. API умеет только "
                "читать (все методы GET). Чего API не умеет: искать по "
                "произвольным словам (только по шаблону, а шаблоны создаются в "
                "личном кабинете РосТендера один раз); создавать шаблоны; "
                "добавлять закупки в шаблон, в избранное или в метки; искать по "
                "дате добавления закупки в шаблон (такого поля и фильтра нет; "
                "есть дата публикации и срок окончания в карточке, сортировки "
                "new-first, old-first, first-changed и по цене); подавать "
                "заявки и работать с электронной подписью. Поэтому разбор "
                "закупки по номеру и её документы работают прямо из программы, "
                "а для поиска удобнее один раз зайти на сайт и сохранить "
                "шаблон."},
        ],
    },
    {
        "id": "stock",
        "title": "Склад",
        "blocks": [
            {"kind": "list", "items": [
                "«добавь на склад лестницу 2 метра» — создаёт позицию с "
                "единицей измерения.",
                "«покажи остатки» и «что осталось на складе» — список "
                "позиций с остатками.",
                "«спиши 3 метра кабеля» — уменьшает остаток. Ниже нуля "
                "остаток не уходит.",
                "«сверь остатки со сметой» — сравнивает файл сметы или "
                "позиции закупки со складом.",
                "Программа скажет, чего достаточно и что докупить.",
                "Настройки → Склад: список позиций, минимальный остаток и "
                "сверка со сметами.",
            ]},
        ],
    },
    {
        "id": "staff",
        "title": "Сотрудники",
        "blocks": [
            {"kind": "list", "items": [
                "Карточка человека: ФИО, должность, паспорт, телефон, "
                "автомобиль.",
                "Пришлите фото паспорта — программа прочитает данные и "
                "заполнит карточку.",
                "Вложения: «прикрепи этот файл к карточке Иванова». Тип "
                "вложения: удостоверение, сертификат или допуск.",
                "К карточке прикладываются PDF и картинки, они попадают в "
                "базу знаний.",
                "«покажи сотрудников» — список с числом вложений.",
                "Настройки → Сотрудники: карточки, документы и их "
                "удаление.",
            ]},
        ],
    },
    {
        "id": "org",
        "title": "Реквизиты организации",
        "blocks": [
            {"kind": "text", "value":
                "Реквизиты подставляются в документы сами. Заполните один "
                "раз: Настройки → Организация. Раздел называется «Реквизиты "
                "ИП и выписка ЕГРИП»."},
            {"kind": "list", "items": [
                "Поля: ИНН, ОГРНИП, ОКПД, ОКВЭД, расчётный счёт, банк, БИК, "
                "корреспондентский счёт, адрес, телефон, e-mail.",
                "Так же: система налогообложения, ставка налога, выписка "
                "ЕГРИП и срок её действия.",
                "Пришлите фото или скан реквизитов — программа прочитает "
                "поля и покажет черновик. Проверьте поля и нажмите "
                "«Сохранить».",
                "В чате: «покажи реквизиты» и «поменяй ИНН на …».",
            ]},
        ],
    },
    {
        "id": "mail",
        "title": "Почта",
        "blocks": [
            {"kind": "list", "items": [
                "«проверь почту» — вход в ящик и новые письма.",
                "«прочитай письмо 5» — текст конкретного письма.",
                "«отправь письмо на адрес …» — сначала программа показывает "
                "готовое письмо. Отправка идёт только после нажатия кнопки.",
                "Вложения берутся из файлов чата: документы, архивы, "
                "картинки.",
                "Ежедневная подборка закупок: Настройки → Расписание. Время "
                "и дни недели выбираете вы.",
                "Письма РосТендера: закупки из писем сайта попадают в чат "
                "«Слежение за закупками». Переключатель в "
                "Настройках → Почта.",
                "Переключатель читает письма с сайта rostender.info сам. Новые "
                "закупки лежат в списке «Настройки → Следить за закупками → "
                "Закупки из писем»: там же кнопка «Разобрать» и галочка "
                "автоматического разбора. Если в документах закупки не хватает "
                "данных, программа сама отправляет заказчику письмо с вопросами "
                "и показывает его текст в чате.",
                "Нужен пароль приложения Яндекс.Почты, а не пароль от "
                "почты: Настройки → Ключи.",
            ]},
            {"kind": "examples", "items": [
                "проверь почту и собери ежедневную подборку",
                "напиши письмо поставщику и прикрепи договор",
            ]},
        ],
    },
    {
        "id": "stamps",
        "title": "Печать и подпись",
        "blocks": [
            {"kind": "list", "items": [
                "Форматы файла: PNG, JPG, WEBP, BMP, PDF, DOCX с картинкой.",
                "Настройки → Печать и подпись: загрузите прозрачный PNG.",
                "Из чата: прикрепите файл и скажите «вот файл с печатью — "
                "используй его как печать и подпись вместе».",
                "Вид загрузки: печать, подпись или печать с подписью вместе, "
                "если на скане они наложены друг на друга.",
                "Программа выравнивает наклон и убирает белые поля.",
                "В документах печать и подпись встают сами, у подписи и "
                "возле «М.П.».",
                "«проверь печать» — показывает, загружены ли печать и "
                "подпись.",
            ]},
        ],
    },
    {
        "id": "tools",
        "title": "Инструменты",
        "blocks": [
            {"kind": "text", "value":
                "Программа работает со встроенными инструментами и "
                "инструментами, которые вы создаёте сами в чате."},
            {"kind": "list", "items": [
                "Встроенные: документы, закупки, склад, сотрудники, почта, "
                "реквизиты, поиск в интернете.",
                "Свой инструмент из чата: «сделай инструмент проверка "
                "сметы: он проверяет суммы».",
                "Свой инструмент по ссылке: «создай инструмент по ссылке "
                "<url>». Программа возьмёт текст со страницы как описание.",
                "Свой инструмент работает в чате наравне со встроенными.",
            ]},
            {"kind": "examples", "items": [
                "сделай инструмент проверка сметы: он проверяет суммы",
            ]},
        ],
    },
    {
        "id": "commands",
        "title": "Команды",
        "blocks": [
            {"kind": "text", "value":
                "Команды со «/» — скоростной путь для опытных: они экономят "
                "время, но не обязательны. Основной способ общения — обычная "
                "человеческая речь: программа поймёт просьбу и без команды."},
            {"kind": "list", "items": [
                "Встроенные команды чата: /clear очистить чат, /compact "
                "сжать длинную сессию, /help справка, /skills навыки.",
                "/model — сменить модель ответов: программа показывает "
                "список моделей провайдера.",
                "/keys — показать, каких ключей не хватает.",
                "/connect — подключить провайдера моделей по шагам.",
                "/fast и /deep — глубина анализа: быстрый ответ или "
                "глубокие размышления.",
                "/do и /advise — режим работы: «Сделай» выполняет работу, "
                "«Советуй» только отвечает.",
                "/tenders — подсказка по поиску закупок: шаблон, слово "
                "или номер закупки.",
                "/memory — список правил оформления из памяти.",
                "/backup — сделать резервную копию данных программы.",
                "Своя команда создаётся в Настройках → Команды: имя и текст "
                "запроса.",
                "В чате наберите /имя — вместо команды подставится ваш "
                "текст. Дополнительные слова после команды остаются.",
                "Свои команды стоят в том же меню, что и встроенные: "
                "наберите «/».",
                "Имя своей команды не может повторять встроенные: clear, "
                "compact, help, skills, agents, model, keys, connect, fast, "
                "deep, do, advise, tenders, memory, backup.",
            ]},
        ],
    },
    {
        "id": "voice",
        "title": "Голосовой ввод",
        "blocks": [
            {"kind": "list", "items": [
                "Нажмите микрофон в поле ввода. Полоски показывают "
                "громкость.",
                "«Стоп» заканчивает запись, «Отмена» выбрасывает её, "
                "«Отправить» уходит в чат.",
                "Распознанный текст можно поправить руками перед отправкой.",
                "В окне программы микрофон может быть закрыт: программа "
                "подскажет адрес http://127.0.0.1:8000/ . Тот же адрес "
                "открывается кнопкой «Открыть в браузере» на экране "
                "«Диагностика».",
                "На телефоне голос работает сразу.",
                "Нет интернета или нет прав — наберите текст с клавиатуры.",
            ]},
        ],
    },
    {
        "id": "chats",
        "title": "Чаты и сессия",
        "blocks": [
            {"kind": "list", "items": [
                "Новый чат — кнопка «Новый чат». Старые чаты остаются в "
                "списке.",
                "Кнопка «Удалить чат» открывает окно: «Переименовать» или "
                "«Удалить».",
                "Удаление чата удаляет все его сообщения безвозвратно.",
                "Кнопка поиска в тулбаре справа от поля ввода ищет слова по "
                "сообщениям всех чатов и по названиям чатов. Найденные "
                "строки показаны панелью под строкой поиска.",
                "Кнопка «Ответить заново» стоит под последним ответом "
                "программы. Она отправляет ваш прошлый запрос ещё раз, "
                "старый ответ остаётся в чате.",
                "В чате выбираются: режим, глубина анализа и модель.",
                "Кольцо с числом — индикатор контекста. Нажмите: откроется "
                "окно «Сессия» с моделью, лимитом контекста, числом "
                "сообщений и датой создания.",
                "Авто-сжатие: когда сессия заполнится примерно на 75% "
                "лимита контекста, программа сама сожмёт старые сообщения "
                "одной сводкой. Галочка «Сжать сессию сама, когда "
                "заполнится (75%)» стоит в окне «Сессия».",
                "«/compact» заменяет старые сообщения одной сводкой и "
                "освобождает контекст.",
                "«/clear» очищает историю чата.",
            ]},
        ],
    },
    {
        "id": "balance",
        "title": "Баланс и лимиты ключа",
        "blocks": [
            {"kind": "text", "value":
                "API-ключ провайдера RouterAI работает с двумя пределами: "
                "лимит ключа (сбрасывается по расписанию) и credits на счету. "
                "Программа следит за ними сама и предупреждает заранее."},
            {"kind": "list", "items": [
                "Пополнить баланс: кабинет routerai.ru → Настройки → Биллинг "
                "(routerai.ru/settings/billing).",
                "Увеличить лимит ключа: кабинет routerai.ru → Настройки → "
                "Ключи (routerai.ru/settings/keys).",
                "Предупреждение «осталось меньше 20%»: пополните баланс "
                "заранее, чтобы программа не остановилась.",
                "Предупреждение «баланс израсходован»: новые ответы не "
                "работают, пока вы не пополните баланс или не увеличите "
                "лимит ключа.",
                "Ключ отключён в кабинете: включите ключ или вставьте новый "
                "сообщением в чат.",
                "Статус ключа в чате: «проверь ключ», «какой статус ключа?», "
                "«проверь баланс». Программа назовёт остаток лимита, credits "
                "и что делать.",
                "Экран «Настройки → Ключи» и экран «Диагностика» показывают "
                "ту же строку: зелёную, когда запас в порядке, красную, когда "
                "баланс израсходован.",
                "Значение ключа программа не показывает нигде: только маску "
                "и цифры остатка.",
            ]},
            {"kind": "examples", "items": [
                "проверь ключ",
                "какой статус ключа?",
            ]},
        ],
    },
    {
        "id": "settings",
        "title": "Настройки: что где лежит",
        "blocks": [
            {"kind": "text", "value":
                "Настройки одни на компьютер и телефон. Ниже список разделов "
                "и что в каждом."},
            {"kind": "list", "items": [
                "Провайдеры и модели: ключ RouterAI, список моделей, выбор "
                "активной модели. Для картинок и сканов берите модель с "
                "анализом изображений.",
                "Ключи: ключ RouterAI, ключ РосТендера, адрес Яндекс.Почты "
                "и пароль приложения.",
                "Память и навыки: правила оформления и навыки SKILL.md.",
                "Команды: свои команды для чата.",
                "Организация: реквизиты ИП и выписка ЕГРИП.",
                "Шаблоны документов: свои бланки DOCX.",
                "Сотрудники: карточки людей и их документы.",
                "Печать и подпись: файлы печати и подписи.",
                "Склад: остатки расходников и сверка со сметами.",
                "Тендеры: лимиты, шаблоны и поиск закупок.",
                "Следить за закупками: новые закупки по вашим словам и "
                "шаблонам.",
                "Почта: Яндекс.Почта, письма, отправка.",
                "Расписание: ежедневная подборка закупок.",
                "Подключение телефона: Tailscale, QR-коды, PIN.",
                "Резервная копия: создать архив всех данных программы и "
                "восстановить данные из архива.",
                "О программе: версия, порт, папка данных, журнал ошибок.",
            ]},
        ],
    },
    {
        "id": "phone",
        "title": "Подключение телефона по QR",
        "blocks": [
            {"kind": "list", "items": [
                "Телефон работает везде через бесплатный Tailscale: "
                "дома, на мобильном интернете и в гостях.",
                "Шаг 1. На компьютер: поставьте Tailscale с сайта "
                "tailscale.com/download и войдите в свой аккаунт.",
                "Шаг 2. На телефон: поставьте приложение Tailscale из "
                "магазина телефона, войдите в тот же аккаунт и включите VPN.",
                "Шаг 3. Откройте Настройки, раздел «Подключение "
                "телефона», нажмите «Показать QR-коды», наведите камеру "
                "телефона и введите 4-значный PIN с экрана.",
                "Телефон получает токен сессии, и PIN больше не "
                "спрашивается. PIN показывается в том же разделе и "
                "меняется там же. После смены все телефоны входят заново.",
                "Без Tailscale телефон работает только в домашней "
                "Wi-Fi сети — по запасному QR.",
            ]},
            {"kind": "warning", "value":
                "Tailscale не поднялся на компьютере — программа честно "
                "напишет об этом в разделе «Подключение телефона» и в "
                "Диагностике."},
        ],
    },
    {
        "id": "wizard",
        "title": "Первый запуск",
        "blocks": [
            {"kind": "text", "value":
                "При первом запуске программа открывает мастер настройки. "
                "Он проверяет компьютер и ваши данные и говорит, чего не "
                "хватает."},
            {"kind": "list", "items": [
                "Мастер проверяет: интернет, ключ провайдера моделей, "
                "модель по умолчанию, ключ РосТендера, почту Яндекс, "
                "реквизиты организации, печать и подпись.",
                "Без ключа РосТендера, почты, реквизитов и печати "
                "программа работает: эти проверки не обязательны для "
                "старта.",
                "Кнопка «Проверить» повторяет проверку. Лимит РосТендера "
                "мастер смотрит по кнопке «Проверить лимит» и сам запросы "
                "не тратит.",
                "Рядом с проверкой, которая не прошла, стоит ссылка на "
                "раздел настроек, где её можно исправить.",
                "Как пройти заново: Настройки → О программе → «Пройти "
                "настройку заново».",
            ]},
        ],
    },
    {
        "id": "problems",
        "title": "Если программа не работает",
        "blocks": [
            {"kind": "list", "items": [
                "Откройте экран «Диагностика». Он проверяет интернет, порт, "
                "базу данных, ключи и Tailscale.",
                "Каждая проверка показывает, что сделать. Кнопки: «Проверить "
                "заново», «Найти свободный порт», «Открыть в браузере».",
                "В окне ошибки нажмите «Отправить отчёт»: файл отчёта ляжет "
                "в Data/reports.",
                "Отчёт содержит версию программы, порт и последние ошибки. "
                "Ключей в отчёте нет.",
                "Если база потерялась, программа создаст её заново при "
                "запуске.",
                "Резервная копия: Настройки → Резервная копия. «Создать» "
                "сохраняет все данные программы в архив, «Восстановить» "
                "заменяет данные данными из архива. Старые данные "
                "программа откладывает в папку «старая-...» рядом с папкой "
                "Data, так что они не теряются.",
                "Не нашли причину — напишите нам и приложите файл отчёта.",
            ]},
        ],
    },
    {
        "id": "limits",
        "title": "Что программа не умеет",
        "blocks": [
            {"kind": "list", "items": [
                "Программа не подаёт заявки на государственных площадках "
                "и не работает с их системами.",
                "Программа не подписывает документы электронной подписью. "
                "Она ставит загруженную картинку подписи и печати.",
                "Программа не платит и не отправляет заявки за вас.",
                "Программа не отправляет письма без вашего подтверждения: "
                "каждое письмо показывается до отправки.",
                "Программа не придумывает реквизиты, суммы и сроки. "
                "Если данных не хватает, она спросит.",
                "Слежение за закупками и ежедневная подборка работают, пока "
                "программа открыта.",
                "Список шаблонов поиска приходит с площадки РосТендер. "
                "Площадка не всегда отвечает на метод templates: если "
                "шаблоны не появились, повторите запрос позже.",
            ]},
        ],
    },
    {
        "id": "examples",
        "title": "Примеры запросов",
        "blocks": [
            {"kind": "text", "value":
                "Нажмите на пример, он попадёт в поле ввода. "
                "Запросы к РосТендеру работают с сохранённым ключом."},
            {"kind": "examples", "items": [
                "сделай договор поставки кабеля 100 метров по 250 рублей",
                "найди закупки по шаблону «Электро»",
                "разбери закупку № 0770100000326000123 и скажи, прохожу ли я",
                "вот файл с печатью — используй его как печать и подпись вместе",
                "оформляй документы как этот образец",
                "спроси у юриста, какие риски в этом договоре",
                "следи за словом кабель",
                "сверь остатки со сметой и скажи, что докупить",
                "проверь почту и собери ежедневную подборку",
                "сделай инструмент проверка сметы: он проверяет суммы",
                "добавь навык по ссылке https://github.com/user/repo",
            ]},
        ],
    },
]


def section_by_id(section_id: str) -> dict[str, Any] | None:
    for section in SECTIONS:
        if section["id"] == section_id:
            return section
    return None


def titles() -> list[str]:
    return [section["title"] for section in SECTIONS]


def payload() -> dict[str, Any]:
    return {"ok": True, "intro": INTRO, "sections": SECTIONS,
            "titles": titles()}
````

## File: tars/icons.py
````python
"""Иконки программы: PNG для PWA и ICO для окна и TARS.exe. Без обрезки."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

BACKGROUND = (15, 23, 42, 255)
PWA_SIZES = ((192, "icon-192.png"), (512, "icon-512.png"))
MASKABLE_SIZES = ((192, "icon-maskable-192.png"), (512, "icon-maskable-512.png"))
ICO_SIZES = (16, 32, 48, 256)


def source_path() -> Path:
    """Файл icon.png: рядом с программой или внутри собранного exe."""
    root = Path(__file__).resolve().parent.parent
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", root)) / "icon.png"
        if bundled.exists():
            return bundled
    return root / "icon.png"


def _load():
    from PIL import Image

    image = Image.open(source_path())
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    return image


def _resize(image, size: tuple[int, int]):
    """Уменьшает картинку с сохранением пропорций. Кадрирования нет."""
    from PIL import Image

    copy = image.copy()
    copy.thumbnail(size, Image.LANCZOS)
    return copy


def _pad(image, size: tuple[int, int], background=BACKGROUND):
    """Дополняет прозрачные поля, чтобы содержимое не обрезалось."""
    from PIL import Image

    canvas = Image.new("RGBA", size, background)
    offset = ((size[0] - image.width) // 2, (size[1] - image.height) // 2)
    canvas.paste(image, offset, image)
    return canvas


def pwa_icons(out_dir: Path | None = None) -> dict[str, str]:
    """Готовит набор иконок PWA. Возвращает имена файлов с размерами."""
    target = out_dir or (Path(__file__).resolve().parent / "server" / "static" / "icons")
    target.mkdir(parents=True, exist_ok=True)
    image = _load()
    written: dict[str, str] = {}
    for size, name in PWA_SIZES:
        icon = _resize(image, (size, size))
        path = target / name
        icon.save(path, format="PNG", optimize=True)
        written[name] = f"{icon.width}x{icon.height}"
    for size, name in MASKABLE_SIZES:
        inner = _resize(image, (int(size * 0.8), int(size * 0.8)))
        icon = _pad(inner, (size, size))
        icon.save(target / name, format="PNG", optimize=True)
        written[name] = f"{icon.width}x{icon.height} maskable"
    favicon = _resize(image, (32, 32))
    favicon.save(target / "favicon-32.png", format="PNG", optimize=True)
    written["favicon-32.png"] = "32x32"
    touch = _pad(_resize(image, (160, 160)), (180, 180))
    touch.save(target / "apple-touch-icon.png", format="PNG", optimize=True)
    written["apple-touch-icon.png"] = "180x180"
    return written


def windows_ico(path: Path | None = None) -> Path:
    """Собирает многоразмерный ICO: 16, 32, 48, 256."""
    target = path or (Path(__file__).resolve().parent.parent / "TARS.ico")
    target.parent.mkdir(parents=True, exist_ok=True)
    image = _load()
    target.unlink(missing_ok=True)
    image.save(
        target,
        format="ICO",
        sizes=[(size, size) for size in ICO_SIZES],
    )
    return target


def pwa_ready(out_dir: Path | None = None) -> bool:
    target = out_dir or (Path(__file__).resolve().parent / "server" / "static" / "icons")
    return all((target / name).exists() for _, name in PWA_SIZES)


def ensure_icons() -> dict[str, Any]:
    """Создаёт иконки PWA, если их ещё нет. Повторный запуск ничего не делает."""
    if not source_path().exists():
        return {"created": False, "reason": "файл icon.png не найден"}
    if pwa_ready():
        return {"created": False, "reason": "иконки уже есть"}
    return {"created": True, "icons": pwa_icons()}


def main() -> int:
    result = ensure_icons()
    ico = windows_ico()
    print(f"иконки: {result}")
    print(f"ICO: {ico}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
````

## File: tars/imagegen.py
````python
"""Картинки: запрос к моделям RouterAI с выходом image, сохранение файла."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any

from . import artifacts, db, documents, errors, models_catalog, providers

IMAGE_MODELS = (
    "recraft/recraft-v4",
    "bytedance-seed/seedream-4.5",
    "sourceful/riverflow-v2.5-fast",
    "google/gemini-3.1-flash-image-preview",
)
DEFAULT_MODEL = IMAGE_MODELS[1]
DATA_URL = re.compile(r"data:(image/[a-zA-Z+.-]+);base64,([A-Za-z0-9+/=]+)")


def image_models() -> list[str]:
    """Модели с выходом image: сначала из кэша, остальные из списка."""
    rows = db.fetch_all(
        "SELECT model_id, output_modalities FROM models ORDER BY cached_at DESC LIMIT 400"
    )
    known = [row["model_id"] for row in rows if "image" in str(row.get("output_modalities") or "")]
    result = [model for model in IMAGE_MODELS if model in known]
    result += [model for model in known if model not in result]
    for model in IMAGE_MODELS:
        if model not in result:
            result.append(model)
    return result


def pick_model() -> str:
    models = image_models()
    return models[0] if models else DEFAULT_MODEL


def _decode_image(payload: dict[str, Any]) -> tuple[bytes, str] | None:
    """Достаёт картинку из ответа провайдера: как base64 внутри сообщения."""
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    parts: list[Any] = []
    if isinstance(message.get("content"), list):
        parts.extend(message["content"])
    images = message.get("images")
    if isinstance(images, list):
        parts.extend(images)
    for part in parts:
        if not isinstance(part, dict):
            continue
        url = ""
        mime = "image/png"
        if isinstance(part.get("image_url"), dict):
            url = str(part["image_url"].get("url") or "")
        elif part.get("b64_json"):
            return base64.b64decode(str(part["b64_json"])), mime
        elif isinstance(part.get("url"), str):
            url = part["url"]
        if url:
            matched = DATA_URL.search(url)
            if matched:
                return base64.b64decode(matched.group(2)), matched.group(1)
            if url.startswith("http"):
                data, mime = _download(url)
                if data:
                    return data, mime
    return None


def _download(url: str) -> tuple[bytes, str] | None:
    import httpx

    try:
        with httpx.Client(timeout=120.0, follow_redirects=True) as client:
            response = client.get(url)
        if response.status_code < 400 and response.content:
            kind = response.headers.get("content-type", "image/png").split(";")[0]
            return response.content, kind or "image/png"
    except httpx.HTTPError as exc:
        errors.log_error(exc, "картинка")
    return None


def _request(provider: dict[str, Any], model: str, prompt: str) -> dict[str, Any]:
    """Запрос к провайдеру: пути перебираются, путь /api/v1 тоже подходит."""
    import httpx

    key = models_catalog.provider_key(provider)
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    last: Exception | None = None
    for url in providers.chat_urls(provider["base_url"]):
        try:
            with httpx.Client(timeout=180.0, follow_redirects=True) as client:
                response = client.post(url, json=payload, headers=_headers(key))
        except httpx.HTTPError as exc:
            last = exc
            continue
        if response.status_code >= 400:
            message = providers.translate_http(response.status_code, response.text)
            if response.status_code == 404:
                last = errors.ProviderError(message, status=404, step="картинка")
                continue
            raise errors.ProviderError(
                message, status=response.status_code, step="картинка"
            )
        return response.json()
    raise errors.ProviderError(
        "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
        step="картинка",
    ) from last


def _headers(key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def generate(prompt: str, model: str = "", chat_id: int | None = None) -> dict[str, Any]:
    """Рисует картинку по описанию и сохраняет её в готовые файлы."""
    ask = (prompt or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, что нарисовать, например «схема подключения щита».",
            step="картинка",
        )
    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="картинка",
        )
    chosen = model if model in IMAGE_MODELS else pick_model()
    payload = _request(provider, chosen, ask)
    found = _decode_image(payload)
    if found is None:
        raise errors.TarsError(
            f"Модель {chosen} не вернула картинку. Выберите другую модель изображений "
            "в Настройках и повторите.",
            step="картинка",
        )
    data, mime = found
    documents.check_upload(data, "картинка")
    target = documents.unique_path(artifacts.ensure_dirs(), title_name(ask, mime))
    target.write_bytes(data)
    item = artifacts.save(
        kind="image",
        file_name=target.name,
        file_path=target,
        mime=mime,
        chat_id=chat_id,
        title=ask[:80],
    )
    result = dict(item)
    result["model"] = chosen
    result["message"] = "Картинка готова. Нажмите «Скачать», чтобы сохранить файл."
    return result


def title_name(prompt: str, mime: str = "image/png") -> str:
    """Имя файла картинки: суть запроса и расширение по типу ответа."""
    clean = re.sub(r"[^\w\- ]+", " ", prompt or "", flags=re.UNICODE).strip()
    stem = documents.clean_name(clean or "картинка").strip()[:40].strip()
    suffix = mime.split("/")[-1].replace("jpeg", "jpg") or "png"
    return f"{stem}.{suffix}"


def tool_generate(args: dict[str, Any]) -> str:
    """Инструмент агента: рисует картинку по описанию."""
    prompt = str(args.get("prompt") or args.get("query") or "").strip()
    model = str(args.get("model") or "")
    chat_id = args.get("chat_id")
    if not isinstance(chat_id, int):
        chat_id = None
    item = generate(prompt, model=model, chat_id=chat_id)
    return item["message"] + f" Ссылка: {item['download']}"


TOOLS = (
    {
        "name": "image_generate",
        "description": (
            "Рисует картинку по описанию (модель с выходом image). "
            "Используй, когда просят нарисовать, начертить или показать схему."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Что нарисовать"},
                "model": {"type": "string", "description": "Модель изображений, если нужна"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["prompt"],
        },
        "handler": tool_generate,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/ingest_report.py
````python
"""Отчёт о прочтении файлов: машиночитаемый, по одному блоку на файл.

Модель уверенно рассказывала, что «в договоре.pdf 12 страниц и сумма
100 000 ₽», хотя программа файл не открыла. Здесь каждый проглоченный
файл (вложение чата, файл из архива, документ закупки) оставляет запись:
имя, вид, размер, сколько прочитано символов и страниц, сколько
распознано и что не прочитано с точной причиной. Отчёт лежит в базе по
чату и выдаётся инструментом ingest_report дословно: агент называет
факты о файле только по этому отчёту.
"""

from __future__ import annotations

from typing import Any

from . import db, errors

TABLE = "chat_ingest"
# Сколько последних отчётов держим: история решения по файлам пригодится.
KEEP_REPORTS = 20
# Сколько имён файлов внутри архива называем в блоке отчёта. Список
# заканчивается только на пределе, а строка «файлов внутри: N» называет
# точное число: молчаливой потери списка нет.
FILE_LIST_LIMIT = 200

STATUS_READ = "прочитан"
STATUS_UNPACKED = "распакован"
STATUS_SKIPPED = "пропущен"
STATUS_FAILED = "не прочитан"

NO_REPORT = (
    "Отчёта о прочтении файлов нет: программа не получала файлов в этом "
    "чате. Скажите об этом и попросите прислать файл."
)


def entry(name: str, status: str, kind: str = "", size: int = 0, chars: int = 0,
          pages: int = 0, ocr: int = 0, images: int = 0, reason: str = "",
          note: str = "", files: list[str] | None = None,
          password_from_mail: bool = False) -> dict[str, Any]:
    """Один блок отчёта: имя, итог чтения и точная причина при отказе."""
    return {
        "name": str(name or "").strip() or "файл",
        "status": str(status or STATUS_READ),
        "kind": str(kind or ""),
        "size": int(size or 0),
        "chars": int(chars or 0),
        "pages": int(pages or 0),
        "ocr": int(ocr or 0),
        "images": int(images or 0),
        "reason": str(reason or ""),
        "note": str(note or ""),
        "files": [str(item) for item in (files or [])],
        "password_from_mail": bool(password_from_mail),
    }


def report_text(entries: Any) -> str:
    """Текст отчёта: строка области показа и по блоку на файл."""
    items = [item for item in (entries or []) if isinstance(item, dict)]
    lines = [f"ОТЧЁТ О ПРОЧТЕНИИ ФАЙЛОВ (файлов: {len(items)})"]
    for number, item in enumerate(items, start=1):
        lines.append(_block(number, item))
    return "\n".join(lines)


def _block(number: int, item: dict[str, Any]) -> str:
    """Блок одного файла: итог первой строкой, детали с отступом."""
    head = f"{number}. {item['name']}"
    if item["kind"]:
        head += f" — {item['kind']}"
    if item["size"]:
        head += f", {item['size']} байт"
    head += f" — {item['status']}"
    if item.get("password_from_mail"):
        head += ", пароль взят из писем"
    lines = [head]
    facts = []
    if item["chars"]:
        facts.append(f"символов: {item['chars']}")
    if item["pages"]:
        facts.append(f"страниц: {item['pages']}")
    if item["ocr"]:
        facts.append(f"распознано страниц: {item['ocr']}")
    if item["images"]:
        facts.append(f"изображений модели: {item['images']}")
    if facts:
        lines.append("   " + ", ".join(facts))
    if item.get("files"):
        names = ", ".join(item["files"][:FILE_LIST_LIMIT])
        more = ""
        if len(item["files"]) > FILE_LIST_LIMIT:
            more = f" и ещё {len(item['files']) - FILE_LIST_LIMIT}"
        lines.append(f"   файлов внутри: {len(item['files'])}: {names}{more}")
    if item.get("reason"):
        lines.append(f"   причина: {item['reason']}")
    if item.get("note"):
        lines.append(f"   {item['note']}")
    return "\n".join(lines)


def save(chat_id: int | None, entries: Any) -> str:
    """Пишет отчёт по чату и возвращает его текст. Сбой записи ход не ломает."""
    text = report_text(entries)
    try:
        if chat_id:
            db.execute(f"DELETE FROM {TABLE} WHERE chat_id = ?", (chat_id,))
        db.execute(
            f"INSERT INTO {TABLE} (chat_id, report) VALUES (?, ?)",
            (chat_id, text),
        )
        _trim(chat_id)
    except Exception as exc:  # noqa: BLE001 - отчёт не должен ломать приём файлов
        errors.log_error(exc, "отчёт о прочтении файлов")
    return text


def _trim(chat_id: int | None) -> None:
    """Лишние отчёты убираем: у чата свой последний, плюс общий запас."""
    if chat_id:
        rows = db.fetch_all(
            f"SELECT id FROM {TABLE} WHERE chat_id = ? ORDER BY id DESC",
            (chat_id,),
        )
        for row in rows[KEEP_REPORTS:]:
            db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (row["id"],))
    rows = db.fetch_all(f"SELECT id FROM {TABLE} ORDER BY id DESC")
    for row in rows[KEEP_REPORTS * 4:]:
        db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (row["id"],))


def last(chat_id: int | None = None, name: str = "") -> str:
    """Последний отчёт чата дословно. name оставляет только блоки файла."""
    rows = _rows(chat_id)
    if not rows:
        return NO_REPORT
    text = str(rows[0].get("report") or "")
    wanted = str(name or "").strip().lower()
    if wanted:
        text = _filter(text, wanted)
    return text


def _rows(chat_id: int | None) -> list[dict[str, Any]]:
    if chat_id:
        rows = db.fetch_all(
            f"SELECT report FROM {TABLE} WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
            (chat_id,),
        )
        if rows:
            return rows
    return db.fetch_all(f"SELECT report FROM {TABLE} ORDER BY id DESC LIMIT 1") or []


def _filter(text: str, wanted: str) -> str:
    """Отчёт по одному файлу: остаются строка области показа и его блоки."""
    lines = text.split("\n")
    head = [line for line in lines if line.startswith("ОТЧЁТ")]
    kept = [line for line in lines if wanted in line.lower()]
    return "\n".join(head + kept) if kept else text


def tool_report(args: dict[str, Any]) -> str:
    """Возвращает последний отчёт о прочтении файлов чата дословно."""
    raw = (args or {}).get("chat_id")
    chat_id = None
    if raw not in (None, "") and str(raw).strip():
        try:
            chat_id = int(raw)
        except (TypeError, ValueError):
            chat_id = None
    return last(chat_id, str((args or {}).get("file") or ""))
````

## File: tars/ingest_tools.py
````python
"""Загрузка папки или архива в базу знаний целиком, с отчётом.

Инструмент kb_ingest_folder берёт папку пользователя (или архив zip, tar,
tgz, tar.gz), распаковывает её с теми же защитами, что и вложения чата,
и складывает все читаемые файлы в базу знаний. Слишком большие файлы и
неподдерживаемые форматы пропускаются и называются в отчёте, файл с тем
же именем не дублируется. Путь только внутри разрешённых рабочих папок.
"""

from __future__ import annotations

import io
import os
import re
import tarfile
from pathlib import Path
from typing import Any

from . import (config, db, documents, errors, ingest_report, knowledge,  # noqa: F401
                workspace)
from .builders import zip_builder

# Предел одного файла внутри папки: файл больше не берём.
INGEST_MAX_FILE_MB = 200
INGEST_MAX_FILE_BYTES = INGEST_MAX_FILE_MB * 1024 * 1024
# Читаемые форматы: те же, что у базы знаний, плюс картинки.
READABLE_SUFFIXES = (".pdf", ".docx", ".xlsx", ".xls", ".txt", ".csv", ".md",
                     ".pptx", ".png", ".jpg", ".jpeg", ".webp")
TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")
# Защиты распаковки tar те же, что у вложений чата: архив не съест диск.
TAR_MAX_FILES = 500
TAR_MAX_BYTES = 500 * 1024 * 1024
TAR_MAX_FILE_BYTES = 300 * 1024 * 1024
# Диск это «C:» в начале пути: такой путь ведёт вне папки распаковки.
_DRIVE = re.compile(r"^[A-Za-z]:")
NO_ARCHIVE = (
    "Такой архив программа не распаковывает. Подойдут zip, tar, tgz и "
    "tar.gz; архив rar или 7z распакуйте на компьютере и пришлите папку "
    "или файлы документами."
)
UNPACK_NOTE = (
    "формат не читаю: подойдут PDF, DOCX, XLSX, XLS, TXT, CSV, MD, PPTX "
    "и картинки"
)


def _is_tar_name(name: str) -> bool:
    """tar, tgz и tar.gz: у составного расширения suffix даёт только .gz."""
    return name.lower().endswith(TAR_SUFFIXES)


def _entity(args: dict[str, Any]) -> tuple[str, Any]:
    """Привязка документа: org, employee или tender плюс номер."""
    entity_type = str(args.get("entity_type") or "").strip().lower()
    if entity_type and entity_type not in knowledge.ENTITY_LABELS:
        raise errors.TarsError(
            "Привязка только «org» (организация), «employee» (сотрудник) "
            "или «tender» (закупка).",
            step="база знаний",
        )
    entity_id = args.get("entity_id")
    if entity_id in (None, ""):
        return entity_type, None
    try:
        return entity_type, int(entity_id)
    except (TypeError, ValueError) as exc:
        raise errors.TarsError(
            "Номер сотрудника или закупки должен быть числом.",
            step="база знаний",
        ) from exc


def _walk(folder: Path) -> list[Path]:
    """Все файлы папки по порядку: подпапки обходим сами."""
    found: list[Path] = []
    for root, dirs, names in os.walk(folder):
        dirs.sort()
        for name in sorted(names):
            found.append(Path(root) / name)
    return found


def _safe_archive_path(root: Path, name: str) -> Path | None:
    """Путь внутри папки распаковки: имена проходят проверку знаков."""
    clean = name.replace("\\", "/").strip()
    if not clean or clean.startswith("/") or _DRIVE.match(clean.split("/")[0]):
        return None
    parts = [part for part in clean.split("/") if part not in ("", ".", "..")]
    if not parts:
        return None
    target = root.joinpath(*(documents.clean_name(part) for part in parts))
    target = target.resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _spool(source: Any, target: Path, budget: int) -> int | None:
    """Пишет файл из архива порциями. Превышение предела отменяет запись."""
    written = 0
    with open(target, "wb") as handle:
        while True:
            block = source.read(1024 * 256)
            if not block:
                break
            written += len(block)
            if written > budget:
                return None
            handle.write(block)
    return written


def _extract_tar(data: bytes, folder: Path, name: str) -> list[Path]:
    """Распаковка tar и tar.gz: пути вне папки и архивы-бомбы не берём."""
    folder.mkdir(parents=True, exist_ok=True)
    root = folder.resolve()
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    except tarfile.TarError as exc:
        errors.log_error(exc, f"архив {name}")
        raise errors.TarsError(
            f"Архив {name} не читается: файл повреждён или это не архив tar.",
            step="архив",
        ) from exc
    unpacked: list[Path] = []
    total = 0
    with archive:
        for member in archive:
            if not member.isfile():
                # Папки и ссылки не берём: ссылка может вести вне папки.
                continue
            if len(unpacked) >= TAR_MAX_FILES:
                break
            if (member.size > TAR_MAX_FILE_BYTES
                    or total + member.size > TAR_MAX_BYTES):
                continue
            target = _safe_archive_path(root, member.name)
            if target is None:
                continue
            try:
                source = archive.extractfile(member)
                if source is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = _spool(source, target, TAR_MAX_BYTES - total)
            except (OSError, tarfile.TarError) as exc:
                errors.log_error(exc, f"архив {name}: {member.name}")
                continue
            if written is None:
                # Файл распаковался больше обещанного: это бомба, убираем.
                target.unlink(missing_ok=True)
                continue
            total += written
            unpacked.append(target)
    if not unpacked:
        raise errors.TarsError(
            f"Архив {name} не читается: внутри нет файлов или все пути "
            "небезопасны. Распакуйте архив на компьютере и пришлите файлы "
            "документами.",
            step="архив",
        )
    return unpacked


def _expand_inner(files: list[Path]) -> list[Path]:
    """Вложенные архивы: документы закупок часто лежат в zip внутри zip."""
    extra: list[Path] = []
    for path in files:
        if path.suffix.lower() != ".zip" or not path.exists():
            continue
        target = path.parent / documents.clean_name(f"_часть {path.stem}")[:80]
        try:
            result = zip_builder.extract(path.read_bytes(), target, path.name)
        except errors.TarsError as exc:
            errors.log_error(exc, f"вложенный архив {path.name}")
            continue
        extra.extend(Path(item) for item in result["files"])
    return [item for item in files if item.suffix.lower() != ".zip"] + extra


def _archive_files(target: Path) -> list[Path]:
    """Распаковывает архив и возвращает список файлов для индекса."""
    data = target.read_bytes()
    folder = config.DATA_DIR / "archives" / documents.clean_name(target.stem)
    if target.suffix.lower() == ".zip":
        result = zip_builder.extract(data, folder, target.name)
        return _expand_inner([Path(item) for item in result["files"]])
    if _is_tar_name(target.name):
        return _expand_inner(_extract_tar(data, folder, target.name))
    raise errors.TarsError(NO_ARCHIVE, step="архив")


def kb_ingest_folder(args: dict[str, Any]) -> str:
    """Грузит папку или архив в базу знаний и отчитывается числами."""
    args = args or {}
    target = workspace.resolve(args.get("path"))
    entity_type, entity_id = _entity(args)
    if target.is_dir():
        files = _walk(target)
    elif target.is_file() and (target.suffix.lower() == ".zip"
                               or _is_tar_name(target.name)):
        files = _archive_files(target)
    else:
        files = [target]
    if not files:
        return (f"В папке «{workspace.display(target)}» файлов не нашлось. "
                "Проверьте путь и повторите.")

    loaded = 0
    skipped = 0
    already = 0
    chars = 0
    notes: list[str] = []
    entries: list[dict[str, Any]] = []
    for path in files:
        suffix = path.suffix.lower()
        if suffix not in READABLE_SUFFIXES:
            skipped += 1
            notes.append(f"{path.name}: {UNPACK_NOTE}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_SKIPPED, suffix.strip("."),
                reason=UNPACK_NOTE))
            continue
        try:
            size = path.stat().st_size
        except OSError as exc:
            skipped += 1
            errors.log_error(exc, f"файл {path.name}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_FAILED, suffix.strip("."),
                reason=f"файл не прочитан ({type(exc).__name__}: {exc})"))
            continue
        if size > INGEST_MAX_FILE_BYTES:
            skipped += 1
            reason = f"файл больше {INGEST_MAX_FILE_MB} МБ"
            notes.append(f"{path.name}: {reason}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_SKIPPED, suffix.strip("."),
                size, reason=reason))
            continue
        # Дубли не создаём: документ с таким именем уже в базе знаний.
        title = Path(documents.clean_name(path.name)).stem
        if db.fetch_one("SELECT id FROM kb_items WHERE title = ?", (title,)) is not None:
            already += 1
            continue
        try:
            item = knowledge.add_file(path.name, path.read_bytes(),
                                      entity_type, entity_id, title)
        except errors.TarsError as exc:
            skipped += 1
            notes.append(f"{path.name}: {exc.message}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_FAILED, suffix.strip("."),
                size, reason=exc.message))
            continue
        loaded += 1
        read_chars = int(item.get("chars") or 0)
        chars += read_chars
        ocr = item.get("ocr") or {}
        entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_READ, suffix.strip("."), size,
            chars=read_chars, pages=int(ocr.get("total") or 0),
            ocr=int(ocr.get("recognized") or 0), note=str(ocr.get("note") or "")))
    if entries:
        # Отчёт о прочтении: по нему агент называет факты о файлах.
        ingest_report.save(_chat_number(args.get("chat_id")), entries)
    report = (f"Загружено: {loaded}, пропущено: {skipped}, "
              f"уже было: {already}, символов: {chars}.")
    if loaded == 0 and already > 0:
        report += ("\nДокументы с такими именами уже есть в базе знаний: "
                   "новые копии не добавляем.")
    if notes:
        shown = "; ".join(notes[:10])
        if len(notes) > 10:
            shown += f"; и ещё {len(notes) - 10}"
        report += f"\nПропущены файлы: {shown}."
    return report


def _chat_number(value: Any) -> int | None:
    """Номер чата из аргументов: его добавляет агент перед вызовом."""
    if value in (None, "") or not str(value).strip():
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def report_files(args: dict[str, Any]) -> str:
    """Отдаёт последний отчёт о прочтении файлов чата дословно.

    Отчёт пишет сама программа при каждом проглоченном файле: вложении
    чата, файле из архива, документе закупки. Числа, страницы и причины
    оттуда, а не из головы.
    """
    return ingest_report.tool_report(args or {})


TOOLS = (
    {
        "name": "kb_ingest_folder",
        "description": (
            "Загружает папку или архив целиком в базу знаний: распаковывает "
            "zip, tar, tgz и tar.gz, читает PDF, DOCX, XLSX, XLS, TXT, CSV, "
            "MD, PPTX и картинки. Слишком большие и неподдерживаемые файлы "
            "пропускает с отчётом, файл с тем же именем не дублирует. Путь "
            "только внутри разрешённых рабочих папок. Большие документы "
            "после этого читай порциями инструментом doc_read_file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к папке или архиву",
                },
                "entity_type": {
                    "type": "string",
                    "description": "Привязка: org, employee или tender",
                },
                "entity_id": {
                    "type": "integer",
                    "description": "Номер сотрудника или закупки",
                },
            },
            "required": ["path"],
        },
        "handler": kb_ingest_folder,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "ingest_report",
        "description": (
            "Возвращает последний отчёт программы о прочтении файлов этого "
            "чата: по каждому файлу его имя, вид, размер, сколько символов и "
            "страниц прочитано, сколько страниц распознано и что не "
            "прочитано с точной причиной. Вызывай перед любыми словами о "
            "файле: «файл не читается», «в договоре N страниц», «файлов в "
            "архиве N» — только из этого отчёта. Аргумент file оставит в "
            "отчёте блоки одного файла."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {
                    "type": "string",
                    "description": "Имя файла: отчёту оставить блоки только о нём",
                },
            },
        },
        "handler": report_files,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/interact_tools.py
````python
"""Интерактивные инструменты агента: вопрос, ключ доступа, выбор модели.

Агент спрашивает пользователя, не бросая ход: обработчик бросает NeedsInput,
реестр превращает её в pending_question или pending_secret, а сессия ждёт
ответа и продолжает с того же места. Значения ключей не печатаются и не
логируются: наружу уходит только маска.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, models_catalog, secrets

# Сколько моделей отдаём списком по умолчанию.
MODEL_LIMIT = 20
# Сколько вариантов вопроса показываем кнопками.
OPTION_LIMIT = 8
# Имена ключей свои инструменты не выдумывают: только шаблон из Настроек.
PROVIDER_SECRET_RE = re.compile(r"^PROVIDER_[A-Z0-9_]{1,60}_KEY$")
# Текст отказа на имя ключа не из белого списка.
SECRET_DENIED = (
    "Ключ «{name}» не из списка разрешённых. Доступны: {known}. "
    "Обычно хватает PROVIDER_<НАЗВАНИЕ>_KEY или имени из Настроек."
)
NOT_FOUND_NOTE = (
    "Модель сохранена, но её нет в списке провайдера; нажмите "
    "«Проверить подключение» в настройках провайдера"
)


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _limit(args: dict[str, Any]) -> int:
    """Предел списка из аргументов: свой разумный, иначе по умолчанию."""
    try:
        value = int(args.get("limit") or MODEL_LIMIT)
    except (TypeError, ValueError):
        return MODEL_LIMIT
    return max(1, min(value, MODEL_LIMIT))


def _option(raw: Any) -> dict[str, str] | None:
    """Вариант ответа кнопкой: подпись, пояснение и значение для отправки."""
    if isinstance(raw, dict):
        label = _clean_text(raw.get("label") or raw.get("value") or raw.get("text"))
        if not label:
            return None
        item = {"label": label, "value": _clean_text(raw.get("value")) or label}
        note = _clean_text(raw.get("description") or raw.get("hint"))
        if note:
            item["description"] = note
        return item
    label = _clean_text(raw)
    if not label:
        return None
    return {"label": label, "value": label}


def _question_items(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Вопросы из аргументов: список словарей или строк, одной формой."""
    raw = args.get("questions")
    if not isinstance(raw, list):
        raw = [raw] if _clean_text(raw) else []
    items: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, dict):
            items.append(entry)
        elif isinstance(entry, str) and entry.strip():
            items.append({"question": entry.strip()})
    return [item for item in items if _clean_text(item.get("question"))]


def ask_user(args: dict[str, Any]) -> str:
    """Задаёт вопрос пользователю с кнопками ответа и ждёт ответ.

    Вызывай, когда нужно выбрать вариант или уточнение: «какой шаблон взять»,
    «какую модель включить». Свободный ввод пользователь наберёт сам.
    """
    args = args or {}
    items = _question_items(args)
    if not items:
        raise errors.TarsError(
            "Нужен хотя бы один вопрос пользователю.", step="вопрос"
        )
    lines: list[str] = []
    options: list[dict[str, str]] = []
    multiple = False
    for index, item in enumerate(items, start=1):
        text = _clean_text(item.get("question"))
        lines.append(f"{index}. {text}" if len(items) > 1 else text)
        if bool(item.get("multiple")):
            multiple = True
        if options:
            continue
        raw = item.get("options")
        if not isinstance(raw, list):
            raw = [raw] if _clean_text(raw) else []
        for entry in raw[:OPTION_LIMIT]:
            option = _option(entry)
            if option is not None:
                options.append(option)
    question = "\n".join(lines)
    if multiple:
        question += "\n(можно выбрать несколько вариантов: перечислите через запятую)"
    raise errors.NeedsInput(
        "Агент ждёт ответа пользователя на вопрос.",
        kind="question",
        question=question,
        options=options,
    )


def _secret_allowed(name: str) -> bool:
    """Белый список ключей: известные имена и ключи провайдеров."""
    if name in secrets.KEY_NAMES or PROVIDER_SECRET_RE.match(name):
        return True
    rows = db.fetch_all("SELECT api_key_secret FROM providers")
    return any(_clean_text(row.get("api_key_secret")) == name for row in rows)


def ask_secret(args: dict[str, Any]) -> str:
    """Просит у пользователя ключ доступа: он вводит его в чате маскированно.

    Вызывай, когда для работы нужен ключ: «нужен ключ RouterAI»,
    «вставьте ключ Rostender». Значение ключа программа не печатает.
    """
    args = args or {}
    name = _clean_text(args.get("name")).upper()
    reason = _clean_text(args.get("reason"))
    if not name:
        raise errors.TarsError(
            "Назовите ключ, например ROUTERAI_API_KEY.", step="ключ"
        )
    if not _secret_allowed(name):
        known = ", ".join(secrets.KEY_NAMES)
        raise errors.TarsError(
            SECRET_DENIED.format(name=name, known=known), step="ключ"
        )
    question = reason or "Вставьте ключ: он сохранится в зашифрованном виде."
    raise errors.NeedsInput(
        "Агент ждёт ключ доступа от пользователя.",
        kind="secret",
        question=question,
        secret=name,
    )


def model_list(args: dict[str, Any]) -> str:
    """Показывает список моделей провайдера и отмечает текущую.

    Вызывай, когда пользователь просит «какие модели есть», «покажи модели»
    или выбирает модель по названию.
    """
    args = args or {}
    query = _clean_text(args.get("query")).lower()
    limit = _limit(args)
    rows = db.fetch_all(
        "SELECT model_id, name, provider_id, context_length FROM models "
        "ORDER BY model_id"
    )
    current = models_catalog.current_model_id()
    if query:
        rows = [
            row
            for row in rows
            if query in str(row.get("model_id") or "").lower()
            or query in str(row.get("name") or "").lower()
        ]
    if not rows:
        if query:
            return f"По запросу «{args.get('query')}» моделей не нашлось."
        return "Список моделей пуст. Добавьте провайдера в Настройках."
    shown = rows[:limit]
    lines = [f"Моделей найдено: {len(rows)}, показываю {len(shown)}."]
    for row in shown:
        model_id = _clean_text(row.get("model_id"))
        name = _clean_text(row.get("name")) or model_id
        line = f"- {model_id} — {name}"
        context = row.get("context_length")
        if context:
            line += f" (контекст {context})"
        if model_id == current:
            line += " ← текущая"
        lines.append(line)
    return "\n".join(lines)


def select_model(args: dict[str, Any]) -> str:
    """Включает выбранную модель: выбор сохраняется для новых ответов.

    Вызывай, когда пользователь просит «включи модель deepseek-chat» или
    «переключи модель». Список моделей бери инструментом models.
    """
    args = args or {}
    model_id = _clean_text(args.get("model_id"))
    if not model_id:
        raise errors.TarsError(
            "Укажите модель, например «deepseek-chat».", step="модель"
        )
    cached = db.fetch_one(
        "SELECT model_id FROM models WHERE model_id = ?", (model_id,)
    )
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)",
        (model_id,),
    )
    if cached is None:
        # Молчаливую подмену не делаем: пользователь должен знать, что модели
        # нет в кэше провайдера и её надо проверить в Настройках.
        return NOT_FOUND_NOTE
    return f"Модель включена: {model_id}. Ответы будут на ней."


TOOLS = (
    {
        "name": "question",
        "description": (
            "Задаёт вопрос пользователю с кнопками ответа и ждёт ответа, "
            "не обрывая ход. Вызывай, когда нужно выбрать вариант или "
            "уточнить задачу: «на основе какой сметы считать», «какую модель "
            "включить». Для выбора нескольких вариантов ставь multiple: true."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "description": "Вопросы пользователю по порядку",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {
                                "type": "string",
                                "description": "Текст вопроса",
                            },
                            "options": {
                                "type": "array",
                                "description": (
                                    "Варианты ответа кнопками. Можно "
                                    "строками или объектами с полями label "
                                    "и description"
                                ),
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {"type": "string"},
                                        "description": {"type": "string"},
                                    },
                                },
                            },
                            "multiple": {
                                "type": "boolean",
                                "description": "Можно выбрать несколько вариантов",
                            },
                        },
                        "required": ["question"],
                    },
                },
            },
            "required": ["questions"],
        },
        "handler": ask_user,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "request_secret",
        "description": (
            "Просит у пользователя ключ доступа: пользователь вводит его в "
            "чате маскированно, значение сохраняется в secrets. Вызывай, когда "
            "для работы нужен ключ: «нужен ключ RouterAI», «вставьте ключ "
            "Rostender». Значение ключа не печатай."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Имя ключа из разрешённых: ROUTERAI_API_KEY, "
                        "ROSTENDER_API_KEY, YANDEX_EMAIL, "
                        "YANDEX_APP_PASSWORD или PROVIDER_<НАЗВАНИЕ>_KEY"
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "Зачем нужен ключ, показываем пользователю",
                },
            },
            "required": ["name"],
        },
        "handler": ask_secret,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "models",
        "description": (
            "Показывает список моделей провайдера и отмечает текущую. "
            "Вызывай, когда пользователь просит «какие модели есть» или "
            "выбирает модель по названию: «включи deepseek»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Поиск по названию или идентификатору модели",
                },
                "limit": {
                    "type": "integer",
                    "description": "Сколько моделей показать, по умолчанию 20",
                },
            },
        },
        "handler": model_list,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "select_model",
        "description": (
            "Включает выбранную модель: выбор сохраняется для новых ответов. "
            "Вызывай, когда пользователь просит «переключи модель» или "
            "«включи gpt-4o-mini». Список моделей бери инструментом models."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "model_id": {
                    "type": "string",
                    "description": "Идентификатор модели из списка models",
                },
            },
            "required": ["model_id"],
        },
        "handler": select_model,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
)
````

## File: tars/key_status_tools.py
````python
"""Инструмент чата: состояние API-ключа провайдера (остаток, credits).

Программа следит за ключом сама, поэтому инструмент показывает последние
точные цифры и объясняет, что делать, если баланс израсходован. Значение
ключа не печатается: только маска и цифры остатка.
"""

from __future__ import annotations

from typing import Any

from . import key_watch


def provider_status(args: dict[str, Any] | None = None) -> str:
    """Отчёт по ключу провайдера: остаток лимита, credits, предупреждение."""
    args = args or {}
    force = bool(args.get("force"))
    state = key_watch.status(force=force)
    if not state.get("ok"):
        return str(state.get("message") or "Состояние ключа неизвестно.")
    name = str(state.get("name") or "").strip() or "провайдера"
    reset = str(state.get("limit_reset") or "").strip()
    line = (
        f"Ключ «{name}»: израсходовано {key_watch.money(state.get('usage'))} "
        f"из {key_watch.money(state.get('limit'))} рублей "
        f"{key_watch.period_word(reset)}"
    )
    if reset:
        line += f" (сброс: {reset})"
    line += (
        f", остаток {key_watch.money(state.get('remaining'))} рублей; "
        f"бонусных рублей: {key_watch.money(state.get('credits'))}."
    )
    warning = key_watch.warning(state)
    if warning:
        return f"{line} {warning}"
    return f"{line} Запас в порядке."


TOOLS = (
    {
        "name": "provider_status",
        "description": (
            "Показывает состояние API-ключа провайдера: остаток лимита, "
            "credits, активность ключа и предупреждение, если баланс "
            "израсходован. Примеры фраз: «какой статус ключа?», «проверь "
            "баланс», «проверь ключ». Параметр force=true проверяет ключ у "
            "провайдера сразу, иначе берётся последняя проверка программы."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "force": {
                    "type": "boolean",
                    "description": "true - опросить провайдера сразу, "
                                   "не из кэша программы",
                },
            },
        },
        "handler": provider_status,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/key_watch.py
````python
"""Слежение за API-ключом провайдера: остаток лимита, credits, активность.

RouterAI отвечает на состояние ключа двумя методами:
GET /api/v1/key - расход, лимит, остаток периода, срок сброса лимита,
название ключа и признак «отключён»;
GET /api/v1/credits - credits на счету.
Ответ вида:
{"data":{"usage":162.6,"limit":200.0,"limit_reset":"monthly",
"limit_remaining":37.36,"name":"tars","disabled":false}}

Модуль держит статус в памяти (кэш на 10 минут) и повторяет последний
результат в настройке key_watch_state, чтобы интерфейс и агент читали
цифры без сети. Ошибка сети не роняет ход программы: статус помечается
ok=False, а текст объясняет, что проверка не удалась.

Срок действия ключа: RouterAI сейчас не присылает expires_at. Код
поддерживает поля expires_at и expired_at на случай, если провайдер
добавит их позже, и предупреждает, когда до срока меньше двух суток.
Сейчас эта ветка не срабатывает, и это норм.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from . import config, db, errors, models_catalog, secrets

# Периодические адреса провайдера. Активный провайдер задаёт свой base_url,
# поэтому адрес собирается из него, а не хранится константой.
KEY_METHOD = "key"
CREDITS_METHOD = "credits"
# Кэш статуса в памяти: чаще этого проверка ключа не идёт в сеть.
KEY_CHECK_SECONDS = 600.0
# Настройка с последним результатом: интерфейс и агент читают её без сети.
STATE_KEY = "key_watch_state"
# Порог предупреждения: меньше 20% остатка лимита или меньше 20 рублей credits.
LOW_LIMIT_PERCENT = 20.0
LOW_CREDITS = 20.0
# Запас до конца срока действия ключа: меньше двух суток - предупреждение.
EXPIRY_WARN = timedelta(days=2)

NO_KEY_TEXT = (
    "API-ключ провайдера не вставлен. Скажите в чате «вставь ключ …» - "
    "программа сохранит его."
)
DISABLED_TEXT = (
    "API-ключ провайдера отключён в кабинете routerai.ru. Включите ключ "
    "или вставьте новый сообщением в чат."
)
NETWORK_TEXT = "Проверка ключа не удалась: сеть."
METHOD_TEXT = (
    "Провайдер не сообщает остаток ключа: метод проверки недоступен."
)
REJECTED_TEXT = (
    "Провайдер не принял API-ключ. Проверьте кабинет routerai.ru → Ключи "
    "и вставьте ключ заново сообщением в чат."
)
ACCOUNT_TEXT = (
    "Провайдер не узнал ключ. Проверьте кабинет routerai.ru → Ключи, "
    "вставьте ключ заново сообщением в чат. При повторе обратитесь в "
    "support@routerai.ru."
)
PENDING_TEXT = (
    "Проверка ключа ещё не выполнялась. Программа проверит ключ при запуске."
)

# Слова периода сброса лимита: провайдер отдаёт «monthly», «daily»,
# «weekly» или своё значение.
PERIODS = {
    "monthly": "на месяц",
    "daily": "на день",
    "weekly": "на неделю",
    "yearly": "на год",
}

_lock = threading.Lock()
_cache: dict[str, Any] = {"checked_at": 0.0, "status": {}}


def _url(base_url: str, method: str) -> str:
    """Адрес метода состояния ключа: провайдер живёт и на /api/v1, и без него."""
    base = str(base_url or "").strip().rstrip("/") or config.DEFAULT_BASE_URL
    if base.endswith("/api/v1"):
        return f"{base}/{method}"
    return f"{base}/api/v1/{method}"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _number(value: Any) -> float | None:
    """Число из ответа провайдера. None - значения нет или оно не число."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def money(value: Any) -> str:
    """Сумма для текста: рубли без копеек, как их показывает провайдер."""
    number = _number(value)
    if number is None:
        return "нет данных"
    return str(int(round(number)))


def rubles(value: Any) -> str:
    """Склонение слова «рубль» по числу: 1 рубль, 23 рубля, 25 рублей."""
    number = _number(value)
    if number is None:
        return "рублей"
    whole = abs(int(round(number)))
    if 5 <= whole % 100 <= 20:
        return "рублей"
    tail = whole % 10
    if tail == 1:
        return "рубль"
    if 2 <= tail <= 4:
        return "рубля"
    return "рублей"


def period_word(reset: str) -> str:
    """Период сброса лимита по-русски. Незнакомое значение остаётся как есть."""
    value = str(reset or "").strip().lower()
    return PERIODS.get(value, f"по расписанию ({value})" if value else "в периоде")


def digits(state: dict[str, Any] | None = None) -> str:
    """Строка точных цифр: остаток лимита и credits. Значение ключа не входит."""
    data = state if state is not None else snapshot()
    parts = []
    remaining = data.get("remaining")
    limit = data.get("limit")
    credits = data.get("credits")
    if remaining is not None:
        if limit is not None:
            parts.append(f"остаток {money(remaining)} из {money(limit)} рублей")
        else:
            parts.append(f"остаток {money(remaining)} рублей")
    if credits is not None:
        parts.append(f"бонусных рублей {money(credits)}")
    if not parts and data.get("has_key"):
        parts.append("цифры провайдер не сообщил")
    return ", ".join(parts)


def account_error(body: str) -> str:
    """Узнаёт ответ провайдера о заблокированном аккаунте.

    Ошибка чата при заблокированном аккаунте приходит так:
    {"error":{"message":"User not found.","code":503,
    "metadata":{"provider_error_code":"401"}}}
    Возвращает русский текст или пустую строку, если это не тот случай.
    """
    text = str(body or "")
    if not text.strip():
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return ""
    low = str(error.get("message") or "").lower()
    metadata = error.get("metadata")
    provider_code = ""
    if isinstance(metadata, dict):
        provider_code = str(metadata.get("provider_error_code") or "").strip()
    if "user not found" in low or provider_code == "401":
        return ACCOUNT_TEXT
    return ""


def _blank_state() -> dict[str, Any]:
    return {
        "ok": False,
        "level": "unknown",
        "message": "",
        "warning": "",
        "usage": None,
        "limit": None,
        "remaining": None,
        "limit_reset": "",
        "credits": None,
        "disabled": False,
        "name": "",
        "expires_at": "",
        "provider": "",
        "mask": "",
        "has_key": False,
        "checked_at": "",
    }


def _pending_state() -> dict[str, Any]:
    state = _blank_state()
    state.update(message=PENDING_TEXT, warning=PENDING_TEXT, level="unknown",
                 checked_at="")
    return state


def _apply(state: dict[str, Any], **values: Any) -> dict[str, Any]:
    """Заполняет итог проверки: уровень, текст и предупреждение.

    ok значит «проверка выполнена и цифры получены»: предупреждение (warn)
    это тоже успешная проверка, просто с запасом на грани.
    """
    state.update(values)
    state["ok"] = state.get("level") in ("ok", "warn")
    return state


def _expiry_state(state: dict[str, Any]) -> dict[str, Any] | None:
    """Итог по сроку действия ключа, если провайдер присылает expires_at.

    Поля expires_at и expired_at RouterAI не отдаёт, поэтому функция
    возвращает None, пока провайдер их не добавит.
    """
    raw = str(state.get("expires_at") or "").strip()
    if not raw:
        return None
    try:
        expires = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = datetime.now(expires.tzinfo) if expires.tzinfo else datetime.now()
    if now >= expires:
        return _apply(
            state,
            level="error",
            message=(
                f"Срок действия API-ключа истёк {expires:%d.%m.%Y}. "
                "Обновите ключ в кабинете routerai.ru → Ключи или вставьте "
                "новый сообщением в чат."
            ),
            warning="",
        )
    if expires - now <= EXPIRY_WARN:
        left = expires - now
        return _apply(
            state,
            level="warn",
            message=(
                f"Срок действия API-ключа истекает {expires:%d.%m.%Y} "
                f"(осталось {left.days} сут). Обновите ключ в кабинете "
                "routerai.ru → Ключи, чтобы программа не остановилась."
            ),
            warning="",
        )
    return None


def _verdict(state: dict[str, Any]) -> dict[str, Any]:
    """Итог проверки: предупреждение или «запас в порядке» с точными цифрами."""
    remaining = state.get("remaining")
    credits = state.get("credits")
    limit = state.get("limit")
    if not state.get("has_key"):
        return _apply(state, level="error", message=NO_KEY_TEXT, warning=NO_KEY_TEXT)
    if state.get("disabled"):
        return _apply(state, level="error", message=DISABLED_TEXT,
                      warning=DISABLED_TEXT)
    stop = ((remaining is not None and remaining <= 0)
            or (credits is not None and credits <= 0))
    if stop:
        text = (
            "Баланс API-ключа провайдера израсходован: остаток лимита "
            f"{money(remaining)} рублей, бонусных рублей {money(credits)}. "
            "Пополните баланс в кабинете routerai.ru (settings/billing) или "
            "увеличьте лимит ключа (settings/keys). До пополнения новые "
            "ответы не работают."
        )
        return _apply(state, level="error", message=text, warning=text)
    expiry = _expiry_state(state)
    if expiry is not None:
        expiry["warning"] = expiry["message"]
        return expiry
    low_limit = (remaining is not None and limit is not None and limit > 0
                 and remaining / limit * 100.0 < LOW_LIMIT_PERCENT)
    low_credits = credits is not None and credits < LOW_CREDITS
    if low_limit or low_credits:
        text = (
            f"Внимание: по API-ключу провайдера осталось {money(remaining)} "
            f"из {money(limit)} рублей {period_word(state.get('limit_reset'))} "
            f"и {money(credits)} {rubles(credits)} бонусных рублей. Пополните баланс "
            "заранее, чтобы программа не остановилась."
        )
        return _apply(state, level="warn", message=text, warning=text)
    ok_text = (
        f"Запас в порядке: остаток {money(remaining)} из {money(limit)} "
        f"рублей, бонусных рублей {money(credits)}."
    )
    return _apply(state, level="ok", message=ok_text, warning="")


def _get(url: str, key: str):
    """Один запрос к провайдеру. Отдельная функция: тест подменяет её на месте."""
    import httpx

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    with httpx.Client(timeout=10) as client:
        return client.get(url, headers=headers)


def _check() -> dict[str, Any]:
    """Один опрос провайдера: /key и /credits. Сеть подтайчивается через _get."""
    state = _blank_state()
    provider = models_catalog.active_provider() or {}
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    api_key = str(models_catalog.provider_key(provider) or "")
    state["provider"] = str(provider.get("name") or config.DEFAULT_PROVIDER_NAME)
    state["checked_at"] = _now()
    if not api_key:
        return _verdict(state)
    state["has_key"] = True
    state["mask"] = secrets.mask(api_key)
    try:
        key_response = _get(_url(base_url, KEY_METHOD), api_key)
        status_code = int(getattr(key_response, "status_code", 0) or 0)
        body = str(getattr(key_response, "text", "") or "")
        if status_code >= 400:
            account = account_error(body)
            if account:
                return _apply(state, level="error", message=account,
                              warning=account)
            if status_code in (401, 403):
                return _apply(state, level="error", message=REJECTED_TEXT,
                              warning=REJECTED_TEXT)
            if status_code in (404, 405):
                return _apply(state, level="unknown", message=METHOD_TEXT,
                              warning=METHOD_TEXT)
            errors.log_error(
                f"проверка ключа: провайдер ответил {status_code}: {body[:200]}",
                "ключ провайдера")
            return _apply(
                state, level="unknown",
                message=f"Проверка ключа не удалась: провайдер ответил "
                        f"{status_code}.",
                warning="")
        try:
            key_payload = key_response.json()
        except ValueError:
            return _apply(
                state, level="unknown",
                message="Проверка ключа не удалась: ответ провайдера не "
                        "разобран.",
                warning="")
        _read_key(state, key_payload)
        _read_credits(state, base_url, api_key)
    except ValueError:
        errors.log_error("проверка ключа: ответ провайдера без данных ключа",
                         "ключ провайдера")
        return _apply(
            state, level="unknown",
            message="Проверка ключа не удалась: ответ провайдера не разобран.",
            warning="")
    except Exception as exc:  # noqa: BLE001 - сеть отдаёт любые ошибки
        errors.log_error(exc, "проверка ключа")
        return _apply(state, level="unknown", message=NETWORK_TEXT,
                      warning=NETWORK_TEXT)
    return _verdict(state)


def _read_key(state: dict[str, Any], payload: Any) -> None:
    """Читает данные ключа: расход, лимит, остаток, сброс, признак отключения."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("провайдер не отдал данные ключа")
    state["name"] = str(data.get("name") or "")
    state["disabled"] = bool(data.get("disabled"))
    state["limit_reset"] = str(data.get("limit_reset") or "")
    state["usage"] = _number(data.get("usage"))
    state["limit"] = _number(data.get("limit"))
    remaining = _number(data.get("limit_remaining"))
    if remaining is None and state["usage"] is not None \
            and state["limit"] is not None:
        remaining = state["limit"] - state["usage"]
    state["remaining"] = remaining
    # Срок действия ключа: RouterAI поля не присылает, поддержка на будущее.
    state["expires_at"] = str(data.get("expires_at") or data.get("expired_at")
                              or "")


def _read_credits(state: dict[str, Any], base_url: str, api_key: str) -> None:
    """Читает credits. Недоступный метод не ломает проверку ключа."""
    try:
        response = _get(_url(base_url, CREDITS_METHOD), api_key)
        if int(getattr(response, "status_code", 0) or 0) >= 400:
            return
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict):
            state["credits"] = _number(data.get("credits"))
    except Exception as exc:  # noqa: BLE001 - credits не обязательны
        errors.log_error(exc, "проверка credits")


def status(force: bool = False) -> dict[str, Any]:
    """Состояние ключа провайдера. Кэш в памяти на 10 минут, force - сразу."""
    with _lock:
        cached = _cache.get("status") or {}
        checked_at = float(_cache.get("checked_at") or 0.0)
    if cached and not force and time.monotonic() - checked_at < KEY_CHECK_SECONDS:
        return dict(cached)
    state = _check()
    with _lock:
        _cache["status"] = dict(state)
        _cache["checked_at"] = time.monotonic()
    save_state(state)
    return dict(state)


def warning(state: dict[str, Any] | None = None) -> str:
    """Предупреждение по ключу. Пустая строка, когда запас в порядке."""
    data = state if state is not None else snapshot()
    return str(data.get("warning") or "")


def save_state(state: dict[str, Any]) -> None:
    """Пишет последний результат в настройку key_watch_state (JSON)."""
    try:
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (STATE_KEY, json.dumps(state, ensure_ascii=False)),
        )
    except Exception as exc:  # noqa: BLE001 - журнал настроек не роняет проверку
        errors.log_error(exc, "запись key_watch_state")


def read_state() -> dict[str, Any]:
    """Читает последний результат из настроек. Сеть не трогается."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (STATE_KEY,))
    value = str((row or {}).get("value") or "")
    if not value:
        return {}
    try:
        data = json.loads(value)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def snapshot() -> dict[str, Any]:
    """Последний известное состояние без сети: память, потом настройка."""
    with _lock:
        cached = _cache.get("status")
    if cached:
        return dict(cached)
    stored = read_state()
    if stored:
        return stored
    return _pending_state()


def public_state(state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Состояние ключа для интерфейса и агента: цифры без значения ключа."""
    data = state if state is not None else snapshot()
    return {
        "ok": bool(data.get("ok")),
        "level": str(data.get("level") or "unknown"),
        "message": str(data.get("message") or ""),
        "warning": str(data.get("warning") or ""),
        "digits": digits(data),
        "usage": data.get("usage"),
        "limit": data.get("limit"),
        "remaining": data.get("remaining"),
        "limit_reset": str(data.get("limit_reset") or ""),
        "credits": data.get("credits"),
        "disabled": bool(data.get("disabled")),
        "name": str(data.get("name") or ""),
        "expires_at": str(data.get("expires_at") or ""),
        "provider": str(data.get("provider") or ""),
        "mask": str(data.get("mask") or ""),
        "has_key": bool(data.get("has_key")),
        "checked_at": str(data.get("checked_at") or ""),
    }
````

## File: tars/knowledge.py
````python
"""База знаний: извлечение текста из файлов, поиск FTS5, порции для модели."""

from __future__ import annotations

import csv
import io
import re
import shutil
from pathlib import Path
from typing import Any

from . import config, db, doc97, documents, errors

UNRAR_PATHS = (
    Path(r"C:\Program Files\WinRAR\UnRAR.exe"),
    Path(r"C:\Program Files (x86)\WinRAR\UnRAR.exe"),
)

ENTITY_LABELS = {
    "org": "организация",
    "employee": "сотрудник",
    "tender": "закупка",
}
AGENT_DOC_LIMIT = 5
SEARCH_LIMIT_MAX = 50
# Выжимка побольше: в короткой обрезались ИНН, суммы и сроки.
SNIPPET_MAX_TOKENS = 40
SNIPPET_MAX_CHARS = 300
_WORD = re.compile(r"[\w\-]+", re.UNICODE)
# MIME картинок по расширению файла: раньше распознавание получало всегда png.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
                  ".tif", ".tiff")
IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
# Электронные подписи к документам закупки: человеку не нужны, в базу не идут.
IGNORE_SUFFIXES = (".sig", ".p7s", ".sign")
# Защита от больного атрибута повтора ячеек в ODS: обычные файлы до неё
# никогда не доходят, файл читается целиком.
ODF_REPEAT_SAFE = 16384
# Сколько кадров многостраничного TIFF отдаём Vision за один проход.
TIFF_PAGES = 12
ODF_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
ODF_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def ensure_index() -> None:
    """Создаёт поисковый индекс FTS5, если его ещё нет."""
    db.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts USING fts5("
        "title, body, tokenize='unicode61')"
    )


def _decode(data: bytes) -> str:
    for encoding in ("utf-8", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")


# Какой порог длины текста на странице считаем запасным признаком скана,
# живёт в ocr_text.PAGE_TEXT_MIN: там же решает наличие рисунка.

# Счёт страниц последнего прочитанного PDF: его читает вызывающий код
# сразу после extract_text, без повторного распознавания скана.
LAST_OCR: dict[str, int | str] = {}
# Помета о том, что текст взяли из старого DOC и его стоит перепроверить.
DOC_MARKER = "распознано из DOC, проверьте"


def _pdf(data: bytes) -> str:
    """Текст PDF: текстовый слой, а если страницы требуют модели — чтение."""
    global LAST_OCR

    LAST_OCR = {}
    page_texts: list[str] = []
    reader: Any = None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        page_texts = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - файл может оказаться сканом
        errors.log_error(exc, "текстовый слой PDF")
    from . import ocr_text

    # Какие страницы читает модель, решает тот же классификатор, что и
    # полное чтение: нет текста или есть осмысленный рисунок. Страница с
    # текстом и без рисунков читается локально и модели не стоит.
    if page_texts and not ocr_text._page_classes(
        reader, page_texts, 0, len(page_texts)
    ):
        return "\n".join(page_texts)
    text, note = ocr_text.ocr_pdf_with_note(data)
    pages = len(page_texts) or ocr_text._page_count(data)
    recognized = pages
    if note:
        head = note.split(" ", 3)
        # «распознано N страниц из M»: числа берём из этой же строки,
        # чтобы отчёт называл ровно то, что прочитала программа.
        try:
            recognized = int(head[1])
        except (IndexError, ValueError):
            recognized = 0
    LAST_OCR = {"total": pages, "recognized": max(recognized, 0), "note": note}
    return text


def _docx(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _row_text(values: Any) -> str:
    """Строка таблицы: пустые ячейки не уходят, данные не теряются."""
    cells: list[str] = []
    for item in values or ():
        if item is None:
            continue
        text = str(item).strip()
        if text:
            cells.append(text)
    return "\t".join(cells)


def _table_text(rows: Any, label: str = "") -> str:
    """Все строки таблицы до конца: из контекста убираем только пустоты.

    Пустые ячейки и целые пустые строки отбрасываются, настоящие данные
    читаются полностью. Пометок об обрезке нет, потому что обрезки нет.
    """
    lines: list[str] = []
    for row in rows:
        line = _row_text(row)
        if line:
            lines.append(line)
    return "\n".join(lines)


def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts: list[str] = []
    try:
        for sheet in book.worksheets:
            lines = _table_text(sheet.iter_rows(values_only=True), sheet.title)
            if not lines:
                continue
            if len(book.worksheets) > 1:
                parts.append(f"[Лист: {sheet.title}]\n{lines}")
            else:
                parts.append(lines)
    finally:
        book.close()
    return "\n".join(parts)


def _csv_text(data: bytes) -> str:
    return _table_text(csv.reader(io.StringIO(_decode(data))))


def _pptx_text(data: bytes) -> str:
    from pptx import Presentation

    document = Presentation(io.BytesIO(data))
    parts: list[str] = []
    for slide in document.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    line = "".join(run.text for run in paragraph.runs).strip()
                    if line:
                        parts.append(line)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _xls_text(data: bytes) -> str:
    """Старый Excel (XLS): все листы через xlrd, с пределами по таблицам."""
    import xlrd

    book = xlrd.open_workbook(file_contents=data)
    parts: list[str] = []
    for sheet in book.sheets():
        rows = (sheet.row_values(index) for index in range(sheet.nrows))
        lines = _table_text(rows, sheet.name)
        if not lines:
            continue
        if book.nsheets > 1:
            parts.append(f"[Лист: {sheet.name}]\n{lines}")
        else:
            parts.append(lines)
    return "\n".join(parts)


def _odf_text(data: bytes, table: bool = False) -> str:
    """ODT и ODS: текст из content.xml без дополнительных библиотек.

    ODS собираем по строкам и ячейкам, чтобы таблица не превращалась в
    сплошной поток слов. ODT берём по абзацам и заголовкам.
    """
    import zipfile

    from lxml import etree

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = etree.fromstring(archive.read("content.xml"))
    if table:
        rows: list[list[str]] = []
        for sheet in root.iter(f"{ODF_TABLE}table"):
            for row in sheet.iter(f"{ODF_TABLE}table-row"):
                cells: list[str] = []
                for cell in row:
                    if cell.tag not in (f"{ODF_TABLE}table-cell",
                                        f"{ODF_TABLE}covered-table-cell"):
                        continue
                    value = " ".join("".join(cell.itertext()).split())
                    repeat = cell.get(f"{ODF_TABLE}number-columns-repeated", "1")
                    try:
                        times = max(1, min(int(str(repeat)), ODF_REPEAT_SAFE))
                    except (TypeError, ValueError):
                        times = 1
                    cells.extend([value] * times)
                while cells and not cells[-1]:
                    cells.pop()
                if any(cells):
                    rows.append(cells)
        return _table_text(rows)
    lines: list[str] = []
    for node in root.iter():
        if node.tag not in (f"{ODF_TEXT}p", f"{ODF_TEXT}h"):
            continue
        line = " ".join("".join(node.itertext()).split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def _ods_text(data: bytes) -> str:
    """ODS: таблица из content.xml, по строкам и ячейкам."""
    return _odf_text(data, table=True)


def _oriented_jpeg(data: Any) -> bytes:
    """EXIF-поворот картинки перед OCR: сканер часто кладёт страницу боком.

    Принимает байты файла или уже открытый кадр многостраничного TIFF.
    """
    from PIL import Image, ImageOps

    def encoded(image: Any) -> bytes:
        oriented = ImageOps.exif_transpose(image)
        buffer = io.BytesIO()
        oriented.convert("RGB").save(buffer, format="JPEG", quality=90)
        return buffer.getvalue()

    if isinstance(data, (bytes, bytearray)):
        with Image.open(io.BytesIO(data)) as image:
            return encoded(image)
    return encoded(data)


def _tiff_text(data: bytes) -> str:
    """Многостраничный TIFF: каждый кадр поворачиваем и читаем Vision."""
    from PIL import Image, ImageSequence

    from . import ocr_text

    parts: list[str] = []
    with Image.open(io.BytesIO(data)) as image:
        for index, frame in enumerate(ImageSequence.Iterator(image)):
            if index >= TIFF_PAGES:
                break
            try:
                payload = _oriented_jpeg(frame)
            except Exception as exc:  # noqa: BLE001 - кадр может быть битым
                errors.log_error(exc, f"кадр TIFF {index + 1}")
                continue
            text = ocr_text.ocr_image(payload, "image/jpeg").strip()
            if text:
                parts.append(text)
    return "\n".join(parts)


def _image_mime(path: str | Path) -> str:
    """MIME картинки по расширению файла: jpg, webp, gif и bmp тоже читаем."""
    return IMAGE_MIME_BY_SUFFIX.get(Path(path).suffix.lower(), "image/jpeg")


def _image_ocr(data: bytes, path: str | Path = "") -> str:
    """Картинка документа: поправляем поворот и читаем через Vision-модель."""
    from . import ocr_text

    suffix = Path(path).suffix.lower()
    if suffix in (".tif", ".tiff"):
        return _tiff_text(data)
    try:
        payload = _oriented_jpeg(data)
    except Exception as exc:  # noqa: BLE001 - битая картинка уходит как есть
        errors.log_error(exc, "поворот картинки")
        payload = data
        mime = _image_mime(path)
    else:
        mime = "image/jpeg"
    return ocr_text.ocr_image(payload, mime)


def _rtf_text(data: bytes) -> str:
    """RTF: разметка убираем, коды \\'xx раскрываем по кодировке cp1251."""
    text = re.sub(
        r"\\'([0-9a-fA-F]{2})",
        lambda m: bytes([int(m.group(1), 16)]).decode("cp1251", "replace"),
        _decode(data),
    )
    text = re.sub(r"\\par\b", "\n", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _markup_text(data: bytes) -> str:
    """XML и HTML: теги убираем, текст остаётся. Кодировку определяем сами:
    без объявления lxml читает байты как Latin-1 и портит кириллицу."""
    from lxml import html as lxml_html

    for encoding in ("utf-8", "cp1251"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", "replace")
    text = re.sub(r"<\?xml[^>]*\?>", "", text, count=1)
    root = lxml_html.fromstring(text)
    lines = [" ".join(line.split()) for line in root.text_content().splitlines()]
    return "\n".join(line for line in lines if line)


def _printable_runs(text: str, minimum: int = 40) -> list[str]:
    """Слова и строки подряд: из двоичного документа вытаскиваем читаемое."""
    runs = []
    for match in re.finditer(r"[^\x00-\x08\x0b-\x1f\x7f]{%d,}" % minimum, text):
        chunk = " ".join(match.group(0).split())
        if len(chunk) >= minimum:
            runs.append(chunk)
    return runs


def _doc_text(data: bytes) -> str:
    """Старый Word: читаем OLE-контейнер по таблице кусков.
    Пробуем по порядку: DOCX с чужим расширением, DOC бинарный (OLE),
    RTF с чужим расширением, печатные строки из двоичного потока. Что не
    нашли — то уйдёт в «не удалось прочитать» с причиной от doc97."""
    try:
        return _docx(data)
    except Exception:  # noqa: BLE001 - это не архив Word из Office
        pass
    ole_error: errors.TarsError | None = None
    try:
        return doc97.read(data)
    except errors.TarsError as exc:
        # Не контейнер OLE: это может быть текст или чужой формат с
        # расширением .doc, для него работают прежние способы.
        ole_error = exc
    except Exception as exc:  # noqa: BLE001 - OLE бывает битым
        errors.log_error(exc, "двоичный DOC")
    try:
        text = _decode(data)
    except Exception:  # noqa: BLE001 - двоичный файл не декодируется
        text = ""
    if text.lstrip().startswith("{\\rtf"):
        return _rtf_text(data)
    best: list[str] = []
    for encoding in ("utf-16-le", "cp1251"):
        decoded = data.decode(encoding, errors="ignore")
        runs = _printable_runs(decoded)
        score = sum(len(run) for run in runs)
        if runs and score > sum(len(run) for run in best):
            best = runs
    if best:
        return "\n".join(best)
    # Ни один способ не дал текста: причина отказа должна быть точной.
    if ole_error is not None:
        raise ole_error
    return "\n".join(best)


def _sobx_text(data: bytes) -> str:
    """Читает смету в формате .sobx: это архив с таблицами JSON.

    Внутри лежат таблицы сметной программы: Fields и Data. Схему не
    разбираем, а собираем строки с текстом (наименования работ и
    материалов, единицы, примечания), чтобы они находились поиском
    по базе знаний. Кодировка таблиц бывает utf-8 или cp1251."""
    import json
    import zipfile

    parts: list[str] = []
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise errors.TarsError(
            "Файл сметы не открывается: внутри не архив.",
            step="чтение файла") from exc

    def load(raw: bytes) -> Any:
        """Разбирает JSON: подходит utf-8, иначе cp1251."""
        for encoding in ("utf-8", "cp1251"):
            try:
                return json.loads(raw.decode(encoding))
            except (UnicodeDecodeError, ValueError):
                continue
        return None

    with archive:
        for name in archive.namelist():
            if not name.lower().endswith(".json"):
                continue
            table = load(archive.read(name))
            rows = table.get("Data") if isinstance(table, dict) else None
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, list):
                    continue
                words = [str(value).strip() for value in row
                         if isinstance(value, str) and value.strip()]
                # Служебные значения: идентификаторы и суммы в шестнадцатеричном
                # виде ($4142...). Они не несут смысла для поиска.
                words = [word for word in words
                         if not word.startswith("$") and len(word) > 1]
                if words:
                    parts.append(" ".join(words))
    return "\n".join(parts)


def extract_text(path: str | Path) -> str:
    """Достаёт текст из PDF, DOCX, XLSX, TXT или CSV по расширению файла."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix in IGNORE_SUFFIXES:
        raise errors.TarsError(
            f"«{target.name}» — электронная подпись, а не документ. "
            "Её содержимое в базу знаний не идёт.", step="база знаний"
        )
    readers = {
        ".pdf": _pdf,
        ".docx": _docx,
        ".xlsx": _xlsx,
        ".txt": _decode,
        ".csv": _csv_text,
        ".pptx": _pptx_text,
        # Навыки приходят ссылками на SKILL.md, Markdown читается как текст.
        ".md": _decode,
        ".markdown": _decode,
        ".xls": _xls_text,
        ".png": _image_ocr,
        ".jpg": _image_ocr,
        ".jpeg": _image_ocr,
        ".webp": _image_ocr,
        ".gif": _image_ocr,
        ".bmp": _image_ocr,
        ".tif": _image_ocr,
        ".tiff": _image_ocr,
        ".rtf": _rtf_text,
        ".xml": _markup_text,
        ".html": _markup_text,
        ".htm": _markup_text,
        ".odt": _odf_text,
        ".ods": _ods_text,
        ".doc": _doc_text,
        # Смета из сметной программы: архив с таблицами внутри.
        ".sobx": _sobx_text,
    }
    reader = readers.get(suffix)
    if suffix in IMAGE_SUFFIXES:
        # Картинки: MIME берём по расширению файла, а не всегда image/png.
        text = (_image_ocr(target.read_bytes(), target) or "").strip()
    elif reader is None:
        raise errors.TarsError(
            "Такой формат не читаю. Подойдут PDF, DOCX, XLSX, XLS, ODT, ODS, "
            "DOC, RTF, TXT, CSV, MD, PPTX, XML, HTML и картинки, в том числе "
            "TIFF; PDF, в том числе сканы. Сохраните файл в одном из этих "
            "форматов и загрузите снова.",
            step="база знаний",
        )
    else:
        text = (reader(target.read_bytes()) or "").strip()
    if not text:
        raise errors.TarsError(
            "В файле не нашёлся текст. Если это скан, распознайте его через "
            "распознавание изображений.",
            step="база знаний",
        )
    return text


def _index(title: str, body: str, entity_type: str, entity_id: Any, file_path: str, mime: str) -> int:
    item_id = db.execute(
        "INSERT INTO kb_items (title, text, entity_type, entity_id, file_path, mime) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (title, body, entity_type, entity_id or None, file_path, mime),
    )
    db.execute(
        "INSERT INTO kb_fts (rowid, title, body) VALUES (?, ?, ?)",
        (item_id, title, body),
    )
    return item_id


def add_file(
    filename: str,
    data: bytes,
    entity_type: str = "",
    entity_id: Any = None,
    title: str = "",
) -> dict[str, Any]:
    """Сохраняет загруженный документ, достаёт текст и добавляет в индекс."""
    _entity_type(entity_type)
    if not data:
        raise errors.TarsError("Файл пустой.", step="база знаний")
    path = documents.save_upload(config.DATA_DIR / "kb", filename, data)
    try:
        text = extract_text(path)
    except errors.TarsError:
        raise
    except Exception as exc:  # noqa: BLE001 - файл может быть повреждён
        raise errors.TarsError(
            f"Не удалось прочитать файл {Path(filename).name}. "
            "Проверьте, что он не повреждён, и загрузите снова.",
            step="база знаний",
        ) from exc
    marker = DOC_MARKER if path.suffix.lower() == ".doc" else ""
    if marker:
        # DOC читаем по бинарным кускам: вёрстка в нём печатная, поэтому
        # текст помечаем как требующий проверки.
        text = marker + "\n" + text
    item_id = _index(
        title.strip() or path.stem, text, entity_type, entity_id, str(path), ""
    )
    return {
        "id": item_id,
        "title": title.strip() or path.stem,
        "file_path": str(path),
        "chars": len(text) - (len(marker) + 1 if marker else 0),
        "ocr": dict(LAST_OCR),
    }


ARCHIVE_SUFFIXES = (".zip", ".rar", ".7z")
# Предел вложенности: обычные архивы закупок имеют два-три уровня, 12
# оставляет большой запас и при этом останавливает цепочку бомб.
MAX_ARCHIVE_DEPTH = 12


def _expand_archives(paths: list[str], folder: Path,
                     password: str = "") -> tuple[list[str], list[str]]:
    """Вложенные архивы любой глубины: zip в zip, rar в zip и так далее.

    Каждый архив распаковывается в свою папку, потом внутри неё ищем
    архивы следующего уровня. Защиты от бомб и битых файлов работают на
    каждом уровне. Возвращает все найденные файлы и имена архивов,
    которые распаковать не удалось.
    """
    from .builders import zip_builder

    extra: list[str] = []
    blocked: list[str] = []
    counter = {"n": 0}

    def walk(items: list[str], target: Path, depth: int) -> None:
        for path in items:
            source = Path(path)
            suffix = source.suffix.lower()
            if suffix not in ARCHIVE_SUFFIXES:
                continue
            if depth >= MAX_ARCHIVE_DEPTH:
                errors.log_error(
                    f"вложенный архив {source.name}: глубина больше "
                    f"{MAX_ARCHIVE_DEPTH}", "распаковка"
                )
                blocked.append(source.name)
                continue
            counter["n"] += 1
            place = target / f"_часть {counter['n']} {source.stem}"[:90]
            try:
                if suffix == ".zip":
                    files = zip_builder.extract(
                        source.read_bytes(), place, source.name,
                        password=password
                    )["files"]
                elif suffix == ".7z":
                    files = _extract_7z(source, place, password=password)
                else:
                    files = _extract_rar(source, place, password=password)
            except errors.TarsError as exc:
                errors.log_error(exc, f"вложенный архив {source.name}")
                blocked.append(source.name)
                continue
            extra.extend(files)
            # Следующий уровень ищем среди только что распакованных файлов.
            walk(files, place, depth + 1)

    walk(paths, folder, 0)
    return extra, blocked


def _extract_7z(path: str | Path, target: Path,
                password: str = "") -> list[str]:
    """Распаковывает .7z библиотекой py7zr."""
    import py7zr

    source = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    options = {"password": password} if password else {}
    with py7zr.SevenZipFile(str(source), mode="r", **options) as archive:
        for name in archive.getnames():
            if name.startswith("/") or ".." in Path(name).parts:
                raise errors.TarsError(
                    f"В архиве {source.name} есть файл с опасным именем.",
                    step="распаковка", reason="corrupt")
        archive.extractall(path=str(target))
    return [str(item) for item in target.rglob("*") if item.is_file()]


def _unrar_tool() -> str:
    """Путь к UnRAR.exe: стандартные папки WinRAR, затем PATH."""
    for candidate in UNRAR_PATHS:
        if candidate.exists():
            return str(candidate)
    found = shutil.which("unrar") or shutil.which("UnRAR")
    if not found:
        raise errors.TarsError(
            "На компьютере нет программы для архивов .rar. Распакуйте архив "
            "вручную (WinRAR или 7-Zip) и пришлите файлы по одному.",
            step="распаковка", reason="rar-tool")
    return found


def _extract_rar(path: str | Path, target: Path,
                 password: str = "") -> list[str]:
    """Распаковывает .rar через UnRAR.exe от WinRAR."""
    import subprocess

    source = Path(path)
    tool = _unrar_tool()
    target.mkdir(parents=True, exist_ok=True)
    folder_arg = str(target) + "\\"
    command = [tool, "x", "-o+", "-y", "-idq"]
    if password:
        command.append(f"-p{password}")
    command += [str(source), folder_arg]
    try:
        done = subprocess.run(
            command, capture_output=True, timeout=900, check=False)
    except subprocess.TimeoutExpired as exc:
        raise errors.TarsError(
            f"Архив {source.name} распаковывается слишком долго.",
            step="распаковка") from exc
    if done.returncode != 0:
        detail = (done.stderr or b"").decode("utf-8", "ignore").strip()
        raise errors.TarsError(
            f"Архив {source.name} не распаковался"
            + (f": {detail[:120]}" if detail else ".")
            + " Возможно, он с паролем или повреждён.",
            step="распаковка", reason="corrupt")
    return [str(item) for item in target.rglob("*") if item.is_file()]


def tender_name(number: str, name: str) -> str:
    """Имя документа с номером закупки: «№7721 ТЗ».

    В архивах двух закупок файлы часто называются одинаково («ТЗ.docx»).
    Без номера закупки в имени документы разных закупок сливаются в одном
    списке, и поиск отдаёт чужое. Нет номера — имя остаётся как есть.
    """
    number = str(number or "").strip()
    name = str(name or "").strip()
    if not number or not name:
        return name
    if name.startswith(f"№{number} "):
        return name
    return f"№{number} {name}"


def add_tender_files(number: str, title: str,
                     data: bytes,
                     password: str = "") -> tuple[list[str], list[str], dict[str, Any]]:
    """Распаковывает архив закупки в базу знаний. Защита от бомб и битых файлов.

    password — пароль из письма: с ним читается защищённый архив. Имена
    файлов в базе знаний несут номер закупки (см. tender_name): «ТЗ.docx»
    из двух закупок не должны сливаться в один документ."""
    from .builders import zip_builder

    folder = config.DATA_DIR / "kb" / documents.clean_name(
        f"tender_{number}_{title[:20] or 'z'}"
    )
    result = zip_builder.extract(data, folder, f"{number}.zip", password=password)
    inner, blocked = _expand_archives(result["files"], folder, password=password)
    files = sorted(set(result["files"]) | set(inner))
    # Архивы-вложения остаются файлами: если распаковать не удалось,
    # имя попадает в blocked и пользователь увидит причину.
    # Архивы и электронные подписи в базу знаний не идут: подписи — мусор
    # для модели, архивы уже распакованы на предыдущих шагах.
    ignored = ARCHIVE_SUFFIXES + IGNORE_SUFFIXES
    plain_files = [path for path in files
                   if Path(path).suffix.lower() not in ignored]
    added: list[str] = []
    failed: list[str] = []
    reasons: dict[str, str] = {}
    entity_id = int(number) if str(number).isdigit() else None
    for path in plain_files:
        try:
            item = add_file(Path(path).name, Path(path).read_bytes(),
                            "tender", entity_id,
                            tender_name(number, Path(path).stem))
            added.append(tender_name(number, item["title"]))
        except Exception as exc:  # noqa: BLE001 - файл может быть битым
            name = tender_name(number, Path(path).name)
            failed.append(name)
            reasons[name] = (exc.message if isinstance(exc, errors.TarsError)
                            else f"{type(exc).__name__}: {exc}")
            errors.log_error(exc, f"документ закупки {number}: {name}")
    archives = [path for path in files if Path(path).suffix.lower() == ".zip"]
    return added, failed, {**result, "files": plain_files,
                           "count": len(plain_files),
                           "archives": len(archives), "blocked": blocked,
                           "ignored": len(files) - len(plain_files),
                           "reasons": reasons, "folder": str(folder)}


def add_text(
    title: str, text: str, entity_type: str = "", entity_id: Any = None
) -> dict[str, Any]:
    """Добавляет в базу знаний текст без файла."""
    _entity_type(entity_type)
    body = (text or "").strip()
    if not body:
        raise errors.TarsError("Текст пустой.", step="база знаний")
    name = documents.clean_name(title.strip() or "заметка") + ".txt"
    path = documents.unique_path(config.DATA_DIR / "kb", name)
    path.write_text(body, encoding="utf-8")
    item_id = _index(title.strip() or path.stem, body, entity_type, entity_id, str(path), "text/plain")
    return {"id": item_id, "title": title.strip() or path.stem, "file_path": str(path), "chars": len(body)}


def tender_numbers(text: str) -> set[str]:
    """Длинные номера закупок из текста: 8 и больше цифр подряд."""
    return set(re.findall(r"\d{8,19}", str(text or "")))


def _same_tender_only(rows: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Чужие закупки из поиска убираем: в кадре только названный номер.

    Документы других тендеров с похожими словами («кондиционеры»)
    модель принимала за документы текущей закупки. Не тендерные
    документы (org, employee, без привязки) остаются как были.
    """
    numbers = tender_numbers(query)
    if not numbers:
        return rows
    return [
        row for row in rows
        if (row.get("entity_type") or "") != "tender"
        or str(row.get("entity_id") or "") in numbers
    ]


def search(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Ищет по коротким словам с приставками: «каб» находит «кабель»."""
    words = _WORD.findall(query or "")
    if not words:
        return []
    match = " ".join(f'"{word}"*' for word in words)
    rows = db.fetch_all(
        "SELECT kb_items.id, kb_items.title, kb_items.entity_type, "
        "kb_items.entity_id, kb_items.file_path, "
        "snippet(kb_fts, 1, '[', ']', '…', ?) AS snippet "
        "FROM kb_fts JOIN kb_items ON kb_items.id = kb_fts.rowid "
        "WHERE kb_fts MATCH ? ORDER BY rank LIMIT ?",
        (SNIPPET_MAX_TOKENS, match, max(1, min(int(limit), SEARCH_LIMIT_MAX))),
    )
    for row in rows:
        row["snippet"] = _trim_snippet(str(row.get("snippet") or ""))
        row["entity_label"] = ENTITY_LABELS.get(row.get("entity_type") or "", "без привязки")
    return _same_tender_only(rows, query)


def _trim_snippet(snippet: str) -> str:
    """Обрезает выжимку до 300 символов: модель видит числа и ИНН целиком."""
    if len(snippet) <= SNIPPET_MAX_CHARS:
        return snippet
    cut = snippet[:SNIPPET_MAX_CHARS]
    space = cut.rfind(" ")
    if space > SNIPPET_MAX_CHARS // 2:
        cut = cut[:space]
    return cut.rstrip() + "…"


def _entity_type(value: str) -> str:
    text = (value or "").strip().lower()
    if text and text not in ENTITY_LABELS:
        raise errors.TarsError(
            "Привязка только «org» (организация), «employee» (сотрудник) "
            "или «tender» (закупка).",
            step="база знаний",
        )
    return text


def search_text(query: str, limit: int = 10) -> str:
    """Формирует ответ для агента: короткие выжимки найденного."""
    rows = search(query, limit)
    if not rows:
        return f"По запросу «{query}» ничего не нашлось."
    lines = [f"Нашлось документов: {len(rows)}"]
    for row in rows:
        lines.append(
            f"- №{row['id']} {row['title']} ({row['entity_label']}): {row['snippet']}"
        )
    return "\n".join(lines)


def tool_search(args: dict[str, Any]) -> str:
    query = str((args or {}).get("query") or "")
    limit = int((args or {}).get("limit") or AGENT_DOC_LIMIT)
    return search_text(query, limit)


def tool_add_doc(args: dict[str, Any]) -> str:
    args = args or {}
    path = str(args.get("path") or "").strip()
    title = str(args.get("title") or "").strip()
    entity_type = str(args.get("entity_type") or "")
    entity_id = args.get("entity_id")
    if path:
        item = add_file(Path(path).name, documents.read_bytes(path), entity_type, entity_id, title)
    elif args.get("text"):
        item = add_text(title or "Заметка", str(args["text"]), entity_type, entity_id)
    else:
        raise errors.TarsError(
            "Укажите путь к файлу или текст заметки.", step="база знаний"
        )
    return (
        f"Документ «{item['title']}» добавлен в базу знаний (№{item['id']}, "
        f"{item['chars']} знаков). Найти его можно поиском."
    )


def read_document(item_id: int) -> str:
    """Полный текст документа из базы знаний: без обрезок поиска."""
    row = db.fetch_one("SELECT title, text FROM kb_items WHERE id = ?", (int(item_id),))
    if row is None:
        raise errors.TarsError(
            "Документа с таким номером в базе знаний нет.", step="база знаний"
        )
    body = str(row.get("text") or "")
    if not body:
        raise errors.TarsError("Документ пустой.", step="база знаний")
    return f"Документ №{item_id} «{row.get('title') or ''}»\n{body}"


def tool_read(args: dict[str, Any]) -> str:
    args = args or {}
    raw = args.get("id") or args.get("item_id") or args.get("number") or 0
    item_id = int(str(raw).strip() or 0)
    if not item_id:
        raise errors.TarsError(
            "Укажите номер документа из results поиска.", step="база знаний"
        )
    return read_document(item_id)


def _file_inside(value: str) -> Path | None:
    """Разрешает путь внутри папки Data. Вне Data — отказ."""
    from . import config

    root = config.DATA_DIR.resolve()
    candidate = (root / value).resolve()
    if candidate != root and root in candidate.parents:
        return candidate
    return None


def _int_arg(args: dict[str, Any], key: str) -> int:
    """Числовой аргумент инструмента: нечисловой мусор даёт ноль."""
    try:
        return int(str((args or {}).get(key) or 0))
    except (TypeError, ValueError):
        return 0


def _kb_text_for_file(candidate: Path) -> str:
    """Текст этого же файла из базы знаний: имя и размер совпали, копия цела."""
    try:
        rows = db.fetch_all(
            "SELECT file_path, text FROM kb_items WHERE title = ? ORDER BY id DESC LIMIT 5",
            (candidate.stem,),
        )
        size = candidate.stat().st_size
    except Exception:  # noqa: BLE001 - кэш необязателен, дальше обычный путь
        return ""
    for row in rows:
        saved = Path(str(row.get("file_path") or ""))
        try:
            same = saved.exists() and saved.stat().st_size == size
        except Exception:  # noqa: BLE001
            same = False
        if same and str(row.get("text") or "").strip():
            return str(row["text"])
    return ""


def read_file_text(path_value: str, offset: int = 0, limit: int = 0) -> str:
    """Текст файла с диска: PDF, DOCX, XLSX, TXT, CSV. Без offset и limit
    отдаёт файл целиком, с ними — порцию символов и подсказку, где
    продолжать."""
    raw = str(path_value or "").strip().strip('"')
    if not raw:
        raise errors.TarsError("Укажите путь к файлу.", step="база знаний")
    candidate = Path(raw)
    if not candidate.exists():
        inside = _file_inside(raw)
        if inside is not None:
            candidate = inside
    if not candidate.exists():
        raise errors.TarsError(
            f"Файл «{candidate.name}» не найден на диске.", step="база знаний"
        )
    # Скан уже распознан при добавлении в базу: повторный extract_text
    # запускал полное распознавание на каждую порцию чтения.
    body = _kb_text_for_file(candidate) or extract_text(candidate)
    if offset > 0 or limit > 0:
        start = max(0, offset)
        end = len(body)
        if limit > 0:
            end = min(len(body), start + limit)
        piece = body[start:end]
        head = f"Файл «{candidate.name}»: символы {start}-{end} из {len(body)}"
        if end < len(body):
            head += f", продолжай с offset {end}"
        return f"{head}\n{piece}"
    return f"Файл «{candidate.name}»\n{body}"


def tool_read_file(args: dict[str, Any]) -> str:
    args = args or {}
    return read_file_text(
        str(args.get("path") or args.get("file") or ""),
        _int_arg(args, "offset"),
        _int_arg(args, "limit"),
    )


TOOLS = (
    {
        "name": "doc_read_file",
        "description": (
            "Читает присланный файл с диска целиком или порцией: offset и "
            "limit заданы в символах. Большой файл читай порциями и продолжай "
            "со следующего offset (PDF, DOCX, XLSX, TXT, CSV). Путь берите из "
            "пометки о вложении в чате. Читает без обрезки. Нужен, когда "
            "недостаточно выжимки из базы знаний."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Путь к файлу из пометки о вложении"},
                "offset": {"type": "integer",
                           "description": "С какого символа читать (0 — начало)"},
                "limit": {"type": "integer",
                          "description": "Сколько символов прочитать"},
            },
            "required": ["path"],
        },
        "full_output": True,
        "handler": tool_read_file,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "kb_read",
        "description": (
            "Читает документ из базы знаний целиком, без обрезки, по номеру из "
            "knowledge_search. Нужен, когда поисковой выжимки мало: таблицы, "
            "ТЗ, приложения закупок."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "integer",
                       "description": "Номер документа из результатов поиска"},
            },
            "required": ["id"],
        },
        "full_output": True,
        "handler": tool_read,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "knowledge_search",
        "description": (
            "Ищет документы в базе знаний по коротким словам. "
            "Возвращает названия и краткие выжимки."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Слова для поиска"},
                "limit": {"type": "integer", "description": "Сколько документов вернуть"},
            },
            "required": ["query"],
        },
        "handler": tool_search,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "knowledge_add_doc",
        "description": (
            "Добавляет документ в базу знаний: путь к файлу (PDF, DOCX, XLSX, "
            "TXT, CSV) или текст. Привязка: org, employee, tender."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к файлу"},
                "text": {"type": "string", "description": "Текст заметки"},
                "title": {"type": "string", "description": "Название документа"},
                "entity_type": {"type": "string", "description": "org, employee или tender"},
                "entity_id": {"type": "integer", "description": "Номер сотрудника или закупки"},
            },
        },
        "handler": tool_add_doc,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/mail.py
````python
"""Яндекс.Почта: вход по паролю приложения, отправка писем с подтверждением."""

from __future__ import annotations

import re
import smtplib
import socket
import ssl
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate
from pathlib import Path
from typing import Any

from . import artifacts, clock, config, db, errors, mailbox, secrets
from .mailbox import (IMAP_HOST, IMAP_PORT, check_inbox, inbox_text,  # noqa: F401
                      read_letter, save_attachments, save_sent_copy)

EMAIL_SECRET = "YANDEX_EMAIL"
PASSWORD_SECRET = "YANDEX_APP_PASSWORD"
SMTP_HOST, SMTP_PORT = "smtp.yandex.ru", 465
MAX_ATTACH_BYTES = 25 * 1024 * 1024
_NO_KEY = ("Почта не подключена. Откройте «Настройки → Ключи» "
           "и сохраните адрес Яндекс.Почты и пароль приложения.")


# Последние письма, в которых ищем пароль: пароль приходит вместе с
# архивом, искать его в глубине ящика незачем.
PASSWORD_LETTERS = 50
# Слово, рядом с которым в письме стоит пароль.
PASSWORD_WORD = re.compile(r"парол\w*", re.IGNORECASE)
# Сам пароль: после двоеточия, тире или в кавычках после слова «пароль».
PASSWORD_VALUE = re.compile(
    r"парол\w*\s{0,20}(?:от архива\s{0,20}|к архиву\s{0,20}|для архива\s{0,20})?"
    r"[\s:>\-–—]{0,10}[«\"'](?P<quoted>[^»\"']{3,32})[»\"']"
    r"|парол\w*[^\n.]{0,30}?[\s:>\-–—]{1,10}(?P<plain>[^\s.,;:]{3,32})",
    re.IGNORECASE,
)
# Что паролем не считается: начало слова рядом с «паролем» в письмах.
PASSWORD_STOP = ("архив", "документ", "файл", "запаролен", "защищён",
                 "присыла", "отправл", "уточн", "смотр", "вложен", "нет",
                 "sms", "смс", "тендер", "закупк", "письм")


def find_archive_password(name: str, number: str | None = None) -> str:
    """Пароль к архиву из последних писем входящих.

    РосТендер присылает пароль к архиву отдельным письмом, поэтому
    программа читает последние письма и ищёт пароль рядом с именем архива
    или номером закупки. Ничего не отправляет и вложения не качает.
    Не нашлось — пустая строка: человеку уходит прежнее объяснение, что
    пароль приходит письмом или SMS. Случайные пароли не перебираем.
    """
    try:
        email, password = _credentials()
        letters = check_inbox(email, password, IMAP_HOST, IMAP_PORT,
                              limit=PASSWORD_LETTERS, unseen_only=False)
    except Exception as exc:  # noqa: BLE001 - почта может быть не подключена
        errors.log_error(exc, f"поиск пароля к архиву {name}")
        return ""
    archive = str(name or "").strip().lower()
    tender = str(number or "").strip().lower()
    for letter in letters:
        uid = str(letter.get("uid") or "")
        if not uid:
            continue
        try:
            full = read_letter(email, password, IMAP_HOST, IMAP_PORT, uid)
        except Exception as exc:  # noqa: BLE001 - одно письмо не должно всё ломать
            errors.log_error(exc, f"письмо {uid} при поиске пароля")
            continue
        found = _password_in_letter(full, archive, tender)
        if found:
            return found
    return ""


def _password_in_letter(letter: dict[str, Any], archive: str,
                        tender: str) -> str:
    """Пароль из одного письма: рядом должны быть имя архива или номер."""
    subject = str(letter.get("subject") or "")
    body = str(letter.get("body") or "")
    text = f"{subject}\n{body}"
    lowered = text.lower()
    if archive and archive not in lowered:
        # Имя архива не названо: письмо годится, если назван номер закупки.
        if not (tender and tender in lowered):
            return ""
    if not PASSWORD_WORD.search(lowered):
        return ""
    for match in PASSWORD_VALUE.finditer(lowered):
        value = (match.group("quoted") or match.group("plain") or "").strip(" .:;,-")
        if _password_fits(value, archive):
            return value
    return ""


def _password_fits(value: str, archive: str) -> bool:
    """Годится ли найденное как пароль: не пустое, не слово и не имя архива."""
    if not value or len(value) < 3 or len(value) > 32:
        return False
    low = value.lower()
    if low.startswith(PASSWORD_STOP) or low in archive:
        return False
    return not any(char.isspace() for char in value)


def _credentials() -> tuple[str, str]:
    email = secrets.get_value(EMAIL_SECRET) or ""
    password = secrets.get_value(PASSWORD_SECRET) or ""
    if not email or not password:
        raise errors.TarsError(_NO_KEY, step="почта")
    return email, password


def ensure_account() -> dict[str, Any]:
    """Держит одну запись почты в mail_accounts. Ключи остаются в secrets."""
    row = db.fetch_one("SELECT * FROM mail_accounts ORDER BY id LIMIT 1")
    email = secrets.get_value(EMAIL_SECRET) or ""
    if row is None and email:
        row_id = db.execute(
            "INSERT INTO mail_accounts (email, login_secret, password_secret) "
            "VALUES (?, ?, ?)", (email, EMAIL_SECRET, PASSWORD_SECRET),
        )
        row = db.fetch_one("SELECT * FROM mail_accounts WHERE id = ?", (row_id,))
    return {
        "email": secrets.mask(email) if email else "",
        "connected": bool(email),
        "imap_host": (row or {}).get("imap_host") or IMAP_HOST,
        "imap_port": int((row or {}).get("imap_port") or IMAP_PORT),
        "smtp_host": (row or {}).get("smtp_host") or SMTP_HOST,
        "smtp_port": int((row or {}).get("smtp_port") or SMTP_PORT),
    }


def check_connection() -> str:
    """Проверяет вход на Яндекс.Почту. Ошибка приходит с ответом сервера."""
    email, password = _credentials()
    account = ensure_account()
    from .mailbox import _imap

    client = _imap(email, password, account["imap_host"], account["imap_port"])
    try:
        client.logout()
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - соединение может быть уже закрыто
            pass
    return (f"Подключение работает. Почта {email} отвечает, "
            "вход по паролю приложения выполнен.")


# Папки данных, где лежит тот же файл под другим путём: документы
# организации, готовые файлы и база знаний.
_ATTACH_ROOTS = ("org", "artifacts", "kb")


def _attachment_candidates(name: str) -> list[Path]:
    """Файлы с таким же именем (без учёта регистра) в папках данных."""
    wanted = str(name or "").strip().lower()
    if not wanted:
        return []
    found: list[Path] = []
    for folder in _ATTACH_ROOTS:
        root = config.DATA_DIR / folder
        try:
            for item in sorted(root.iterdir()):
                if item.is_file() and item.name.lower() == wanted:
                    found.append(item)
        except OSError:  # noqa: BLE001 - папки может не быть
            continue
    uploads = config.DATA_DIR / "uploads"
    try:
        for item in sorted(uploads.rglob("*")):
            if item.is_file() and item.name.lower() == wanted:
                found.append(item)
    except OSError:  # noqa: BLE001 - папки может не быть
        pass
    return found


def _attachment_fallback(source: Path) -> Path | None:
    """Тот же файл в папках данных: самый свежий по времени правки."""
    candidates = _attachment_candidates(source.name)
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.stat().st_mtime)


def attachment_parts(attachments: Any) -> list[dict[str, Any]]:
    """Приводит вложения к паре «имя, байты»: путь, номер файла или готовые байты."""
    result: list[dict[str, Any]] = []
    if attachments in (None, ""):
        return result
    if isinstance(attachments, (str, int)):
        attachments = [attachments]
    for item in attachments:
        if isinstance(item, dict):
            data = item.get("data")
            name = str(item.get("filename") or item.get("name") or "файл")
            if data is None and item.get("path"):
                source = Path(str(item["path"]))
                data = source.read_bytes()
                name = item.get("filename") or source.name
        elif isinstance(item, int):
            data, name, _ = artifacts.read(item)
        else:
            source = Path(str(item))
            if not source.exists():
                # Путь мог устареть: файл с тем же именем лежит в папках
                # данных. Берём самый свежий, иначе прикладывать нечего.
                found = _attachment_fallback(source)
                if found is None:
                    raise errors.TarsError(
                        f"Файл «{source.name}» для прикладывания не найден.",
                        step="почта",
                    )
                source = found
            data = source.read_bytes()
            name = source.name
        if not data:
            raise errors.TarsError("Нельзя прикрепить пустой файл.", step="почта")
        if len(data) > MAX_ATTACH_BYTES:
            raise errors.TarsError(
                "Файл для прикладывания больше 25 МБ. Отправьте его отдельно.",
                step="почта",
            )
        result.append({"filename": name, "data": data})
    return result


def build_message(to: str, subject: str, body: str,
                  attachments: Any = None, cc: str = "") -> bytes:
    """Собирает письмо с вложениями. Имена файлов кодируются по стандарту."""
    if not str(to or "").strip():
        raise errors.TarsError("Укажите адрес получателя.", step="почта")
    if not str(body or "").strip():
        raise errors.TarsError("Текст письма пустой.", step="почта")
    parts = attachment_parts(attachments)
    if parts:
        from email.mime.application import MIMEApplication

        message: Any = MIMEMultipart("mixed")
        message.attach(MIMEText(body, "plain", "utf-8"))
        for part in parts:
            payload = MIMEApplication(part["data"], Name=part["filename"])
            payload.add_header("Content-Disposition", "attachment",
                               filename=("utf-8", "", part["filename"]))
            message.attach(payload)
    else:
        message = MIMEMultipart("alternative")
        message.attach(MIMEText(body, "plain", "utf-8"))
    email, _ = _credentials()
    message["From"] = formataddr((str(Header(email.split("@")[0], "utf-8")), email))
    message["To"] = str(to).strip()
    if cc:
        message["Cc"] = str(cc).strip()
    message["Subject"] = str(Header(subject or "Без темы", "utf-8"))
    message["Date"] = formatdate(localtime=True)
    return message.as_bytes()


def _smtp_line(answer: Any) -> str:
    """Ответ сервера одной строкой: код и текст («250 2.0.0 Ok: queued as …»)."""
    code, message = (list(answer) + ["", ""])[:2]
    if isinstance(message, bytes):
        message = message.decode("utf-8", "replace")
    return f"{code} {str(message).strip()}".strip()


def _refused_text(exc: BaseException) -> str:
    """Отказ по адресатам: каждому адресу свой код и сообщение сервера."""
    recipients = getattr(exc, "recipients", None)
    if not isinstance(recipients, dict) or not recipients:
        return ""
    lines = []
    for address, answer in recipients.items():
        lines.append(f"{address}: {_smtp_line(answer)}")
    return "; ".join(lines)


def _store_sent_copy(email: str, password: str, account: dict[str, Any],
                     payload: bytes) -> tuple[bool, str]:
    """Копия письма в «Отправленные». Письмо уже ушло: сбой копии не
    отменяет отправку, он дописывается к ответу строкой с причиной."""
    try:
        saved = save_sent_copy(email, password, account["imap_host"],
                               account["imap_port"], payload)
    except errors.TarsError as exc:
        return False, exc.message
    if saved:
        return True, ""
    return False, "почта не подтвердила запись копии"


def send_message(to: str, subject: str, body: str,
                 attachments: Any = None, cc: str = "") -> str:
    """Отправляет письмо через SMTP Яндекс.Почты после подтверждения."""
    email, password = _credentials()
    payload = build_message(to, subject, body, attachments, cc)
    account = ensure_account()
    accepted: dict[str, str] = {}
    receivers: list[str] = []
    try:
        server = smtplib.SMTP_SSL(account["smtp_host"], account["smtp_port"],
                                  timeout=60)
        server.login(email, password)
        receivers = [str(to).strip()] + ([str(cc).strip()] if cc else [])
        # Ответ сервера на команду DATA sendmail не возвращает: без него
        # «250 2.0.0 Ok: queued as …» взялось бы только из головы модели.
        real_data = server.data

        def data_with_answer(message: bytes) -> tuple[int, bytes]:
            answer = real_data(message)
            accepted["answer"] = _smtp_line(answer)
            return answer

        server.data = data_with_answer  # type: ignore[method-assign]
        server.sendmail(email, receivers, payload)
        server.quit()
    except smtplib.SMTPAuthenticationError as exc:
        raise errors.TarsError(
            "Почта не приняла вход для отправки. Проверьте пароль приложения. "
            f"Ответ сервера: {str(exc).strip()}", step="почта",
        ) from exc
    except smtplib.SMTPException as exc:
        detail = _refused_text(exc) or str(exc).strip()
        raise errors.TarsError(
            "Почта не смогла отправить письмо. Попробуйте позже. "
            f"Ответ сервера: {detail}", step="почта",
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise errors.TarsError(
            "Почта не ответила вовремя. Проверьте интернет и повторите.",
            step="почта",
        ) from exc
    except (OSError, ssl.SSLError) as exc:
        raise errors.TarsError(
            f"Нет связи с почтой {account['smtp_host']}. Проверьте интернет "
            "и повторите.", step="почта",
        ) from exc
    text = (f"Письмо отправлено на {to}. Тема: «{subject}». "
            "Отправка выполнена после подтверждения.")
    answer = accepted.get("answer") or ""
    if answer and receivers:
        lines = [f"{address}: {answer}" for address in receivers]
        text += "\nОтвет сервера по адресам:\n" + "\n".join(lines)
    saved, reason = _store_sent_copy(email, password, account, payload)
    if not saved:
        text += f"\nКопия в «Отправленные» не сохранена: {reason}."
    return text


def preview_message(to: str, subject: str, body: str,
                    attachments: Any = None) -> dict[str, Any]:
    """Показывает письмо до отправки: без реальной отправки."""
    parts = attachment_parts(attachments)
    return {
        "to": str(to or ""),
        "subject": str(subject or "Без темы"),
        "body": str(body or ""),
        "attachments": [item["filename"] for item in parts],
        "ready": bool(str(to or "").strip() and str(body or "").strip()),
    }


def list_inbox(limit: int = 10, unseen_only: bool = True,
               folder: str = "inbox", since: str | None = None,
               before: str | None = None) -> list[dict[str, Any]]:
    """Список писем ящика с входом по паролю приложения.

    folder выбирает папку («inbox» или «sent»), since и before
    ограничивают период датой ISO.
    """
    email, password = _credentials()
    account = ensure_account()
    return check_inbox(email, password, account["imap_host"],
                       account["imap_port"], limit, unseen_only,
                       folder=folder, since=since, before=before)


def open_letter(uid: str) -> dict[str, Any]:
    """Одно письмо целиком с входом по паролю приложения."""
    email, password = _credentials()
    account = ensure_account()
    return read_letter(email, password, account["imap_host"],
                       account["imap_port"], uid)


def mark_seen(uid: str) -> None:
    """Помечает письмо прочитанным: повторный разбор не нужен."""
    email, password = _credentials()
    account = ensure_account()
    from .mailbox import mark_seen as _mark_seen

    _mark_seen(email, password, account["imap_host"],
               account["imap_port"], uid)


def tool_mail_check(args: dict[str, Any]) -> str:
    args = args or {}
    mode = str(args.get("mode") or "inbox")
    if mode == "connection":
        return check_connection()
    if mode == "letter":
        uid = str(args.get("uid") or "").strip()
        if not uid:
            raise errors.TarsError("Укажите номер письма.", step="почта")
        letter = open_letter(uid)
        saved = save_attachments(letter)
        text = (f"Письмо «{letter['subject']}»\nот: {letter['from']}\n"
                f"дата: {letter['date']}\n\n{letter['body'][:2000]}")
        if saved:
            text += f"\n\nВложения добавлены в базу знаний: {', '.join(saved)}."
        return text
    folder = str(args.get("folder") or "inbox").strip().lower()
    if folder not in ("inbox", "sent"):
        folder = "inbox"
    unseen = args.get("unseen_only")
    if unseen is None:
        # Папка «Отправленные» хранит отправленные письма прочитанными:
        # фильтр «только новые» показывал бы там всегда пустой список, и
        # агент отвечал бы «писем нет» по запросу, который не выполнялся.
        unseen_only = folder != "sent"
    else:
        unseen_only = bool(unseen)
    since = str(args.get("since") or "").strip() or None
    before = str(args.get("before") or "").strip() or None
    try:
        letters = list_inbox(limit=int(args.get("limit") or 10),
                             unseen_only=unseen_only, folder=folder,
                             since=since, before=before)
    except errors.TarsError as exc:
        # Причину не прячем: «прочитать не удалось» без причины выглядит
        # как пустой ящик, хотя список мог оборваться на середине.
        return ("Почта отвечает, но письма прочитать не получилось: "
                f"{exc.message} Нажмите «Проверить подключение» в "
                "Настройках и повторите.")
    except Exception as exc:  # noqa: BLE001 - imaplib.IMAP4.error тоже причина
        # Ошибка IMAP (не TarsError) несёт ответ сервера: «BAD [CLIENTBUG]
        # EXAMINE Bad folder name» с ней видно, что чинить.
        reason = _doctor_reason(exc)
        return (f"Почта отвечает, но письма прочитать не получилось: {reason} "
                "Нажмите «Проверить подключение» в Настройках и повторите.")
    return check_connection() + "\n" + inbox_text(letters, folder=folder,
                                                  since=since, before=before)


def tool_mail_send(args: dict[str, Any]) -> str:
    args = args or {}
    to = str(args.get("to") or "").strip()
    subject = str(args.get("subject") or "").strip()
    body = str(args.get("body") or "").strip()
    if not to:
        raise errors.TarsError("Укажите адрес получателя.", step="почта")
    if not subject:
        raise errors.TarsError("Укажите тему письма.", step="почта")
    if not body:
        raise errors.TarsError("Напишите текст письма.", step="почта")
    return send_message(to, subject, body, args.get("attachments"),
                        str(args.get("cc") or ""))


def _doctor_reason(exc: BaseException) -> str:
    """Причина сбоя для вывода диагностики.

    Своя ошибка программы несёт готовый текст, чужая (imaplib.IMAP4.abort,
    OSError, RuntimeError) — полное имя класса и текст: класс и есть
    первая зацепка. Полное имя берём из mailbox: у imaplib все ошибки
    зовутся error или abort, и «error» без hодула не отличить от
    серверного отказа.
    """
    if isinstance(exc, errors.TarsError):
        return exc.message
    return f"{mailbox._qualified_name(exc)}: {exc}"


def tool_mail_doctor(args: dict[str, Any]) -> str:
    """Диагностика почты из чата: ключи, вход, папки, тестовое письмо.

    Файлы журналов заказчик прислать не может, поэтому проверка идёт из
    чата: шаг за шагом, с причиной каждого сбоя на месте сбоя.
    """
    args = args or {}
    mode = str(args.get("mode") or "check").strip().lower()
    if mode not in ("check", "selftest"):
        raise errors.TarsError(
            "Режим диагностики только «check» или «selftest».", step="почта"
        )
    lines = ["ДИАГНОСТИКА ПОЧТЫ ТАРС"]
    problems: list[str] = []
    email = secrets.get_value(EMAIL_SECRET) or ""
    if email:
        lines.append(f"Адрес: {secrets.mask(email)}")
    try:
        _credentials()
    except Exception as exc:  # noqa: BLE001 - реестр вернёт общий errors.GENERIC_HINT
        reason = _doctor_reason(exc)
        problems.append(reason)
        lines.append(f"НЕ УДАЛОСЬ: {reason}")
    else:
        try:
            lines.append(check_connection())
        except Exception as exc:  # noqa: BLE001 - imaplib.IMAP4.abort теряет причину
            reason = _doctor_reason(exc)
            problems.append(reason)
            lines.append(f"НЕ УДАЛОСЬ: {reason}")
    for folder, label in (("inbox", "Входящие"), ("sent", "Отправленные")):
        try:
            letters = list_inbox(folder=folder, limit=5)
        except Exception as exc:  # noqa: BLE001 - OSError и KeyError тоже причина
            reason = _doctor_reason(exc)
            problems.append(f"{label}: {reason}")
            lines.append(f"{label}: НЕ УДАЛОСЬ: {reason}")
            continue
        lines.append(f"{label}: писем {len(letters)}.")
        for letter in letters[:5]:
            lines.append(
                f"• №{letter.get('uid')} {letter.get('subject')} — "
                f"{letter.get('from')}"
            )
    if mode == "selftest":
        lines.append(_selftest_block(email, problems))
    lines.append("")
    if problems:
        lines.append(f"ПРОБЛЕМА: {problems[0]}")
    else:
        lines.append("ПОЧТА РАБОТАЕТ")
    return "\n".join(lines)


def _selftest_block(email: str, problems: list[str]) -> str:
    """Тестовое письмо себе и проверка, что легло в «Отправленные»."""
    if not email:
        problems.append("адрес не сохранён, тестовое письмо не отправить")
        return ("НЕ УДАЛОСЬ: тестовое письмо не отправлено, "
                "адрес Яндекс.Почты не сохранён")
    subject = f"ТАРС ТЕСТ {clock.msk_str()}"
    try:
        answer = send_message(
            email, subject, "Диагностика ТАРС: это письмо создано автоматически."
        )
    except Exception as exc:  # noqa: BLE001 - реестр вернёт общий errors.GENERIC_HINT
        reason = _doctor_reason(exc)
        problems.append(reason)
        return f"НЕ УДАЛОСЬ: {reason}"
    lines = [answer]
    today = clock.now_msk().date().isoformat()
    try:
        letters = list_inbox(folder="sent", limit=5, since=today)
    except Exception as exc:  # noqa: BLE001 - OSError и KeyError тоже причина
        reason = _doctor_reason(exc)
        problems.append(f"проверка «Отправленные»: {reason}")
        return "\n".join(lines + [f"НЕ УДАЛОСЬ: {reason}"])
    found = any(str(item.get("subject") or "") == subject for item in letters)
    lines.append(
        f"Тестовое письмо в «Отправленные» за {today}: "
        + ("есть." if found else "нет.")
    )
    if not found:
        problems.append("тестового письма нет в «Отправленные»")
    return "\n".join(lines)


TOOLS = (
    {
        "name": "mail_check",
        "description": ("Проверяет почту Яндекс.Почта: подключение, новые письма, "
                        "вложения. Номер письма открывает его текст. folder=\"sent\" "
                        "показывает отправленные письма, since и before — период."),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string",
                         "description": "inbox — проверить ящик, connection — вход, "
                                        "letter — открыть письмо"},
                "uid": {"type": "string", "description": "Номер письма"},
                "limit": {"type": "integer", "description": "Сколько писем показать"},
                "unseen_only": {"type": "boolean", "description": "Только новые"},
                "folder": {"type": "string",
                           "description": "Какую папку показывать: inbox — входящие, "
                                          "sent — отправленные"},
                "since": {"type": "string",
                          "description": "Показывать письма с даты включительно, "
                                         "ГГГГ-ММ-ДД (2026-12-15)"},
                "before": {"type": "string",
                           "description": "Показывать письма до даты, "
                                          "ГГГГ-ММ-ДД (2026-12-17)"},
            },
        },
        "handler": tool_mail_check,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "mail_send",
        "description": ("Отправляет письмо через Яндекс.Почту, можно с вложениями. "
                        "Отправка только после подтверждения пользователя. "
                        "Для отправки всегда вызывай этот инструмент: без его "
                        "вызова письмо не отправлено. Результат сообщай только "
                        "по ответу инструмента, коды подтверждения не выдумывай."),
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Адрес получателя"},
                "subject": {"type": "string", "description": "Тема письма"},
                "body": {"type": "string", "description": "Текст письма"},
                "cc": {"type": "string", "description": "Копия письма"},
                "attachments": {"type": "array",
                                "description": "Вложения: пути к файлам "
                                               "или номера файлов"},
            },
            "required": ["to", "subject", "body"],
        },
        "handler": tool_mail_send,
        "dangerous": True,
        "read_only": False,
    },
    {
        "name": "mail_doctor",
        "description": ("Диагностика почты Яндекс.Почта из чата: проверяет "
                        "сохранённые ключи, вход, входящие и «Отправленные». "
                        "Режим «selftest» ещё отправляет тестовое письмо "
                        "самому себе и проверяет, что оно легло в "
                        "«Отправленные». Вызывай, когда пользователь "
                        "спрашивает, работает ли почта, просит «проверь "
                        "почту полностью» или пишет «/doctor». Отчёт "
                        "показывай дословно: он и называет причину сбоя."),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string",
                         "description": "check — проверка без отправки "
                                        "(по умолчанию), selftest — проверка "
                                        "с тестовым письмом себе"},
            },
        },
        "handler": tool_mail_doctor,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/mailbox.py
````python
"""Ящик Яндекс.Почты: список писем, чтение писем и вложений."""

from __future__ import annotations

import base64
import imaplib
import re
import socket
import ssl
import time
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_policy
from typing import Any

from . import errors, knowledge

IMAP_HOST, IMAP_PORT = "imap.yandex.ru", 993


def _decode_message(raw: bytes) -> dict[str, Any]:
    message = BytesParser(policy=email_policy).parsebytes(raw)
    body = ""
    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_content_type() == "text/plain":
            try:
                body = part.get_content()
            except Exception:  # noqa: BLE001 - редкие кодировки писем
                payload = part.get_payload(decode=True) or b""
                body = payload.decode("utf-8", "ignore")
            if body.strip():
                break
    if not body.strip():
        for part in message.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True) or b""
                body = re.sub(r"<[^>]+>", " ", payload.decode("utf-8", "ignore"))
                break
    attachments = []
    for part in message.walk():
        name = part.get_filename()
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        attachments.append({"filename": name, "size": len(data), "data": data})
    return {
        "from": str(message.get("From") or ""),
        "to": str(message.get("To") or ""),
        "subject": str(message.get("Subject") or "без темы"),
        "date": str(message.get("Date") or ""),
        "body": body.strip(),
        "attachments": attachments,
    }


def _imap(login: str, password: str, host: str, port: int,
          timeout: int = 30) -> imaplib.IMAP4_SSL:
    try:
        client = imaplib.IMAP4_SSL(host, port, timeout=timeout)
        client.login(login, password)
    except imaplib.IMAP4.error as exc:
        raise errors.TarsError(
            "Почта не приняла вход. Проверьте адрес и пароль приложения. "
            f"Ответ сервера: {str(exc).strip()}", step="почта",
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise errors.TarsError(
            "Почта не ответила вовремя. Проверьте интернет и повторите.",
            step="почта",
        ) from exc
    except (OSError, ssl.SSLError) as exc:
        raise errors.TarsError(
            f"Нет связи с почтой {host}. Проверьте интернет и повторите.",
            step="почта",
        ) from exc
    return client


def _utf7_text(text: str) -> str:
    """Имя в кодировке IMAP (изменённая UTF-7, RFC 3501, раздел 5.1.3)."""
    out: list[str] = []
    plain: list[str] = []

    def flush() -> None:
        if not plain:
            return
        chunk = "".join(plain)
        encoded = base64.b64encode(
            chunk.encode("utf-16-be", "replace")).decode("ascii").rstrip("=")
        out.append("&" + encoded.replace("/", ",") + "-")
        plain.clear()

    for char in text:
        if char == "&":
            flush()
            out.append("&-")
        elif " " <= char <= "~":
            out.append(char)
        else:
            plain.append(char)
    flush()
    return "".join(out)


def _quote(name: str) -> str:
    """Имя в кавычках: кавычки и обратные слеши экранируются."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(name: str) -> str:
    """Имя без обрамляющих кавычек: «"Отправленные"» -> «Отправленные»."""
    if len(name) < 2 or name[0] != '"' or name[-1] != '"':
        return name
    body = name[1:-1]
    result: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            result.append(body[index + 1])
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _bare_names_pass(name: str) -> bool:
    """Имя без спецсимволов: такой атом IMAP читает и без кавычек."""
    if not name:
        return False
    return all(char.isascii() and (char.isalnum() or char in "-_./+")
               for char in name)


def _qualified_name(exc: BaseException) -> str:
    """Полное имя класса ошибки: «imaplib.IMAP4.error» вместо «error».

    Короткого имени мало: у imaplib все ошибки зовутся error или abort,
    и из одного «error» не понять, что ответил сервер, а не программа.
    """
    cls = type(exc)
    module = getattr(cls, "__module__", "") or ""
    name = getattr(cls, "__qualname__", cls.__name__)
    if module and module != "builtins":
        return f"{module}.{name}"
    return name


def _folder_token(name: str) -> str:
    """Имя папки в том виде, который принимает IMAP-сервер.

    Яндекс отвечает «BAD [CLIENTBUG] EXAMINE Bad folder name» на имя
    кириллицей без кавычек, поэтому не-ASCII и спецсимволы идут в
    кавычках. Имя, которое нельзя закодировать в UTF-8, идёт кавычками
    в кодировке IMAP UTF-7.
    """
    text = _unquote(str(name or "").strip()) or "INBOX"
    if _bare_names_pass(text):
        return text
    try:
        token = _quote(text)
        token.encode("utf-8")
        return token
    except Exception:  # noqa: BLE001 - нет UTF-8: кодируем по IMAP UTF-7
        return _quote(_utf7_text(text))


def _folder_forms(name: str) -> list[str]:
    """Виды одного имени папки: какой примет сервер, тот и уйдёт в команду."""
    text = _unquote(str(name or "").strip()) or "INBOX"
    forms = [text, _folder_token(text)]
    if not text.isascii():
        forms.append(_quote(_utf7_text(text)))
    result: list[str] = []
    for form in forms:
        if form not in result:
            result.append(form)
    return result


def _select_folder(client: imaplib.IMAP4_SSL, folder: str,
                   readonly: bool = True) -> str:
    """Вид имени папки, который сервер принимает на SELECT.

    Сначала пробуем имя как есть: так его отдаёт LIST. Кириллица без
    кавычек сервер отвергает, поэтому дальше идут кавычки UTF-8 и
    кавычки IMAP UTF-7. Возвращаем первый принятый вид. Если сервер не
    принял ни один, ошибка называет его ответ: без него «проверить
    почту» выглядит как пустой ящик.
    """
    forms = _folder_forms(folder)
    single = len(forms) == 1
    reply = "сервер не ответил"
    for form in forms:
        try:
            status, _data = client.select(form, readonly=readonly)
        except imaplib.IMAP4.error as exc:
            if single:
                # Одна форма имени: отказ сервера отдаём как есть.
                raise
            reply = f"{type(exc).__name__}: {exc}"
            continue
        except UnicodeEncodeError as exc:
            # imaplib кодирует аргумент своей кодировкой (ascii без
            # ENABLE UTF8=ACCEPT): имя кириллицей не уйдёт на провод.
            # Байты не ушли, соединение живо — пробуем следующий вид.
            if single:
                raise
            reply = f"{type(exc).__name__}: {exc}"
            continue
        if str(status).upper() == "OK":
            return form
        reply = f"статус: {status}"
    raise errors.TarsError(
        f"Почта не открыла папку «{folder}». Ответ сервера: {reply}",
        step="почта",
    )


# Системный флаг IMAP: сервер так помечает папку отправленных.
SENT_FLAG = "\\sent"
# Имена папки отправленных: русское, английское и вид имени в кодировке
# IMAP UTF-7 («&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-»).
SENT_FOLDER_MARKERS = (
    "отправлен", "sent", "&bb4eqgq,beaemaqybdse",
)


def _list_folder_name(line: str) -> str:
    """Имя папки из строки LIST: флаги, разделитель, затем имя.

    Яндекс отдаёт `(\\HasNoChildren \\Unmarked \\Sent) "|" Sent`: имя идёт
    после разделителя и без кавычек. Старый разбор хватал разделитель как
    имя, и папка «открывалась» под именем «|».
    """
    text = str(line or "").strip()
    if text.startswith("*"):
        text = text[1:].strip()
    close = text.find(")")
    rest = text[close + 1:].lstrip() if close != -1 else text
    if rest.startswith('"'):
        end = rest.find('"', 1)
        name = rest[end + 1:].strip() if end != -1 else ""
    else:
        parts = rest.split(None, 1)
        name = parts[1].strip() if len(parts) > 1 else ""
    if name.startswith('"') and name.endswith('"') and len(name) >= 2:
        name = name[1:-1]
    return name.strip()


def _list_flags(line: str) -> list[str]:
    """Флаги папки из строки LIST: «(\\HasNoChildren \\Sent)» -> их список."""
    text = str(line or "")
    close = text.find(")")
    if close == -1:
        return []
    body = text[:close].strip()
    if body.startswith("*"):
        body = body[1:]
    return [flag.lower() for flag in re.findall(r"\\[A-Za-z]+", body)]


def _sent_folder(client: imaplib.IMAP4_SSL) -> str:
    """Папка отправленных у провайдера: системный флаг \\Sent, затем имя.

    Сервер сам указывает папку отправленных флагом \\Sent в LIST, поэтому
    он и есть главный признак. Имя («Отправленные», «Sent» и вид имени в
    кодировке IMAP UTF-7) проверяем, только когда флага в списке нет.
    """
    try:
        _status, listing = client.list()
    except Exception:  # noqa: BLE001 - список недоступен: пробуем запасные имена
        return "Отправленные"
    lines: list[str] = []
    for line in listing or []:
        text = line.decode("utf-8", "ignore") if isinstance(line, bytes) else str(line)
        lines.append(text)
    for text in lines:
        if SENT_FLAG in _list_flags(text):
            name = _list_folder_name(text)
            if name:
                return name
    for text in lines:
        lowered = text.lower()
        if any(marker in lowered for marker in SENT_FOLDER_MARKERS):
            name = _list_folder_name(text)
            if name:
                return name
    return "Отправленные"


def save_sent_copy(login: str, password: str, host: str, port: int,
                     payload: bytes) -> bool:
    """Копия отправленного письма в папку «Отправленные» через IMAP APPEND.

    SMTP отправку в эту папку сам не кладёт: без копии проверить факт
    отправки в веб-интерфейсе нельзя, и агент остаётся единственным
    «источником правды» о письме. Сбой копии отправку не отменяет:
    функция бросает TarsError с причиной, вызывающий код добавляет её
    к тексту успешной отправки отдельной строкой.
    """
    client = None
    reason = ""
    for attempt in range(2):
        try:
            client = _imap(login, password, host, port, timeout=60)
            # Папку открываем на запись: копию в неё кладёт APPEND, а
            # читающий SELECT оставляет её только для чтения.
            folder = _select_folder(client, _sent_folder(client), readonly=False)
            # INTERNALDATE не задаём: imaplib принимает только struct_time
            # или None, а дату сервер ставит сам.
            status, _resp = client.append(folder, "(\\Seen)", None, payload)
            if str(status).upper() == "OK":
                return True
            reason = f"статус: {status}"
        except Exception as exc:  # noqa: BLE001 - копия необязательна, письмо уже ушло
            reason = f"{type(exc).__name__}: {exc}"
            errors.log_error(exc, "копия письма в Отправленные")
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:  # noqa: BLE001
                    pass
                client = None
        if attempt == 0:
            # Почта после серии соединений отвечает не сразу: пауза и
            # новое соединение вместо мгновенного отказа.
            time.sleep(5)
    raise errors.TarsError(
        f"Почта не приняла копию в «Отправленные»: {reason}",
        step="почта",
    )


def _close(client: imaplib.IMAP4_SSL) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - закрытие после ошибки не ломает ответ
        pass
    try:
        client.logout()
    except Exception:  # noqa: BLE001
        pass


# Названия месяцев IMAP только английские: локализованные «декабря» сервер
# не принимает, поэтому месяц берём из своей таблицы, а не из strftime.
IMAP_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Значения параметра folder, которые означают папку отправленных.
SENT_FOLDER_NAMES = ("sent", "отправленные")


def _imap_date(value: str) -> str:
    """Дата ISO (2026-12-15) в формат IMAP (15-Dec-2026)."""
    text = str(value or "").strip()
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise errors.TarsError(
            "Дата не разобрана. Укажите дату в формате ГГГГ-ММ-ДД, "
            "например 2026-12-15.",
            step="почта",
        ) from exc
    return f"{day.day:02d}-{IMAP_MONTHS[day.month - 1]}-{day.year}"


def _resolve_folder(client: imaplib.IMAP4_SSL, folder: str) -> str:
    """Папка для показа: «sent» и «отправленные» ищем по списку папок ящика.

    Вид имени для команды (кавычки, UTF-7) выбирает _select_folder — он
    пробует формы против сервера.
    """
    name = str(folder or "").strip() or "INBOX"
    if name.lower().strip(" «»") in SENT_FOLDER_NAMES:
        return _sent_folder(client)
    return name


def check_inbox(login: str, password: str, host: str, port: int,
                limit: int = 10, unseen_only: bool = True,
                folder: str = "INBOX", since: str | None = None,
                before: str | None = None) -> list[dict[str, Any]]:
    """Список писем: новые первыми, с отметкой о вложениях.

    folder выбирает папку («sent» — папка отправленного), since и before
    ограничивают период датой ISO. Письмо, которое почта не отдала,
    список не обрывает: непрочитанное письмо читаем заново на новом
    соединении, а после трёх попыток бросаем ошибку — неполный список
    выглядел бы для агента как полный.
    """
    client = _imap(login, password, host, port)
    try:
        target = _select_folder(client, _resolve_folder(client, folder))
        criteria = ["UNSEEN"] if unseen_only else ["ALL"]
        if since:
            criteria.append(f"SINCE {_imap_date(since)}")
        if before:
            criteria.append(f"BEFORE {_imap_date(before)}")
        status, data = client.uid("search", None, *criteria)
        if status != "OK":
            raise errors.TarsError(
                "Почта не отдала список писем. Попробуйте позже.", step="почта"
            )
        uids = data[0].split()[-max(1, min(int(limit), 50)):]
        result = []
        for uid in reversed(uids):
            letter = None
            reason = ""
            for attempt in range(3):
                try:
                    fetch_status, raw = client.uid("fetch", uid, "(RFC822)")
                    if fetch_status == "OK" and raw and raw[0]:
                        letter = _decode_message(raw[0][1])
                        break
                    reason = f"статус: {fetch_status}"
                except (imaplib.IMAP4.abort, OSError, ssl.SSLError,
                        socket.error) as exc:
                    reason = f"{type(exc).__name__}: {exc}"
                if attempt < 2:
                    # Соединение оборвалось: новое соединение, та же папка,
                    # тот же UID. Часть списка молча не отдаём.
                    _close(client)
                    client = _imap(login, password, host, port)
                    _select_folder(client, target)
            if letter is None:
                text = (f"письмо {uid.decode('utf-8', 'ignore')} "
                        f"не прочитано ({reason})")
                errors.log_error(text, "список писем")
                raise errors.TarsError(
                    "Почта отдала часть писем и оборвала соединение. "
                    "Список неполный — повторите проверку.",
                    step="почта",
                )
            result.append({
                "uid": uid.decode("utf-8", "ignore"),
                "from": letter["from"],
                "subject": letter["subject"],
                "date": letter["date"],
                "attachments": [item["filename"]
                                for item in letter["attachments"]],
            })
        return result
    finally:
        _close(client)


def read_letter(login: str, password: str, host: str, port: int,
                uid: str) -> dict[str, Any]:
    """Читает одно письмо целиком: текст и вложения."""
    client = _imap(login, password, host, port)
    try:
        client.select(_folder_token("INBOX"), readonly=True)
        status, raw = client.uid("fetch", str(uid).encode(), "(RFC822)")
        if status != "OK" or not raw or not raw[0]:
            raise errors.TarsError(
                "Письмо не найдено. Возможно, его удалили.", step="почта"
            )
        return _decode_message(raw[0][1])
    finally:
        _close(client)


def mark_seen(login: str, password: str, host: str, port: int,
              uid: str) -> None:
    """Помечает письмо прочитанным. Повторный показ одного письма не нужен."""
    client = _imap(login, password, host, port)
    try:
        client.select(_folder_token("INBOX"))
        client.uid("store", str(uid).encode(), "+FLAGS", "(\\Seen)")
    finally:
        _close(client)


def save_attachments(letter: dict[str, Any]) -> list[str]:
    """Кладёт вложения письма в базу знаний. Возвращает названия."""
    saved = []
    for item in letter.get("attachments") or []:
        try:
            knowledge.add_file(item["filename"], item["data"], "employee")
            saved.append(item["filename"])
        except errors.TarsError as exc:
            errors.log_error(exc, f"вложение письма {item.get('filename')}")
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, f"вложение письма {item.get('filename')}")
    return saved


def _ru_date(value: str | None) -> str:
    """Дата ISO в вид дд.мм.гггг. Не разобралась — показываем как есть."""
    text = str(value or "").strip()
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return text
    return day.strftime("%d.%m.%Y")


def _folder_label(folder: str) -> str:
    """Название папки для человека: «Входящие» или «Отправленные»."""
    name = str(folder or "inbox").strip().lower().strip(" «»")
    if name in SENT_FOLDER_NAMES or name.startswith("отправлен"):
        return "«Отправленные»"
    return "«Входящие»"


def _period_text(since: str | None, before: str | None) -> str:
    """Период показа: «с 15.12.2026», «до 17.12.2026», «за …–…»."""
    start = _ru_date(since) if since else ""
    end = _ru_date(before) if before else ""
    if start and end:
        return f"за {start}–{end}"
    if start:
        return f"с {start}"
    return f"до {end}" if end else ""


def inbox_text(letters: list[dict[str, Any]], folder: str = "inbox",
               since: str | None = None,
               before: str | None = None) -> str:
    """Текст списка писем для чата.

    Первая строка всегда называет область показа: папку, период и
    количество. Без неё «новых писем нет» нельзя отличить от «ящик не
    проверялся», и агент отвечает не по тому, что прочитал.
    """
    scope = f"Писем в {_folder_label(folder)}: {len(letters)}"
    period = _period_text(since, before)
    if period:
        scope += f" ({period})"
    if not letters:
        return f"{scope} — писем нет."
    lines = [scope]
    for letter in letters:
        mark = ""
        if letter["attachments"]:
            mark = f" (вложения: {', '.join(letter['attachments'])})"
        lines.append(f"• №{letter['uid']} {letter['subject']} — "
                     f"{letter['from']}{mark}")
    return "\n".join(lines)
````

## File: tars/memory.py
````python
"""Постоянная память: правила (memory_rules), навыки (skills), системный промпт."""

from __future__ import annotations

import re
from typing import Any

from . import config, db, errors, orgcard

LEARN_PATTERNS = (
    re.compile(r"^\s*запомни\s+правило\s*[:\-]\s*(.+)$", re.IGNORECASE | re.DOTALL),
    re.compile(r"^\s*запомни\s*[:\-]\s*(.+)$", re.IGNORECASE | re.DOTALL),
    re.compile(r"^\s*правило\s*[:\-]\s*(.+)$", re.IGNORECASE | re.DOTALL),
)

# ИНН в свободном тексте: «ИНН 7701234567», «ИНН: 770123456712», «ИНН № 77...».
INN_PATTERNS = (
    re.compile(r"\bИНН\b\s*[:\-]?\s*(\d{12}|\d{10})(?!\d)", re.IGNORECASE),
    re.compile(r"\bИНН\b[\s№.,:;()\-]{0,6}(\d{12}|\d{10})(?!\d)", re.IGNORECASE),
)

ORGCARD_LABELS = {
    "inn": "ИНН",
    "ogrnip": "ОГРНИП",
    "address": "Адрес",
    "phone": "Телефон",
    "email": "E-mail",
}

ORGCARD_RULE = (
    "Данные из сообщения или документа важнее карточки: "
    "если в них указаны ИНН или реквизиты, используй их."
)

AGENT_MODE_HINT = (
    "Ты автономный агент: получив цель, доводи её до результата сам. "
    "Для задачи из двух и больше шагов сначала одной строкой объяви план "
    "(«План: 1) … 2) … 3) …»), затем выполняй. "
    "Если пользователь присылает пустой бланк или форму и просит заполнить "
    "её: сохрани бланк шаблоном (template_add по пути из пометки о "
    "вложении), потом заполни doc_from_template — так бланк сохранит свой "
    "вид. Новый документ с нуля для этой задачи не собирай. "
    "После создания документа прочитай его doc_read_file по пути из ответа "
    "инструмента и сверь с просьбой: все ли пункты на месте. Если чего-то "
    "не хватает, переделай файл doc_regenerate, а не создавай новый. "
    "Не описышай каждый свой шаг словами: работай инструментами."
)

BASE_PROMPT = (
    "Ты TARS, деловой помощник предпринимателя в России. "
    "Отвечай по-русски, коротко и по делу. "
    "Если просьба выполняется инструментом — вызывай инструмент сразу, "
    "не объясняй, что не можешь. Если инструмент отказал — покажи его ответ "
    "и предложи следующий шаг. "
    "Если данных не хватает (заказчик, номер закупки, сумма, срок, вид "
    "работ, контакт), не придумывай и не угадывай: задай короткие "
    "уточняющие вопросы списком и дождись ответа. Документ без данных "
    "собирай только когда пользователь прямо скажет «делай с прочерками». "
    "Не придумывай реквизиты, суммы и сроки. "
    "Сложные действия (отправка писем, удаление данных, участие в закупке) "
    "выполняй только через подтверждение пользователя. "
    "Отвечай и рассуждай только по-русски. "
    "Если инструмент вернул ошибку — не вызывай его повторно с теми же "
    "аргументами: объясни пользователю причину и предложи варианты. "
    "Доводи работу до конца: перед финальным ответом проверь себя — все ли "
    "пункты просьбы выполнены, что осталось. Если что-то не сделано, "
    "доделай инструментами, а не сдавай недоделанное. "
    "Не перечитывай один и тот же файл по кругу: полный текст уже есть "
    "выше в переписке."
)

TENDER_DOCS_HINT = (
    "Когда пользователь просит разобрать, проверить, посмотреть или "
    "взяться за закупку («разбери», «насколько это моё», «прохожу ли я», "
    "«что за закупка»), сразу скачивай архив её документов инструментом "
    "rostender_download_docs с номером закупки — сам, не спрашивая "
    "разрешения. Но прямой запрет пользователя важнее: если он просит "
    "«не скачивай», «архив не качай», «работай только с тем, что есть» "
    "— не скачивай ничего, скажи, на чём работаешь, и попроси нужные "
    "файлы в чат. Документы читай целиком: doc_read_file по пути из "
    "пометки о вложении и kb_read по номеру из results поиска. Обрывков "
    "поиска достаточно только для навигации. Архив закупки скачивается "
    "всегда; документы с zakupki.gov.ru и B2B-Center программа не может "
    "получить без учётной записи заказчика: попроси файл в чат."
)


STYLE_HINT = (
    "Если пользователь прикрепил образец документа и просит оформить документы "
    "«как этот образец», вызови инструмент doc_style_learn и передай путь к файлу "
    "из примечания вложения (строка «файл на диске: ...»). "
    "Если просит сделать документ «по образцу» или «по шаблону»: сначала "
    "посмотри шаблоны в Настройках (Шаблоны документов) — если нужный бланк "
    "уже загружен, вызывай doc_from_template, он сохраняет вид бланка. "
    "Если бланк только во вложении чата, собирай документ через "
    "doc_build_from_text: структуру, поля и столбцы таблиц бери из образца "
    "дословно. "
    "Если прислан скриншот с разметкой (стрелки, обводка, пометки), это "
    "указание, куда в документе ставить печать, подпись или блок текста: "
    "учитывай разметку при сборке. "
    "Если просят поправить уже готовый файл («убери пункт», «переделай "
    "письмо»), вызывай doc_regenerate с именем файла: он обновляет тот же "
    "файл, а не создаёт новый."
)

INTENT_HINT = (
    "Пользователь — не специалист по ИИ и пишет обычным человеческим языком. "
    "Понимай просьбу по смыслу и делай сразу, без лишних вопросов. "
    "Опытные формулировки и что делать: "
    "«вот ТЗ / документация / закупка / скан во вложении, сделай письмо» — "
    "читай вложение (doc_read_file), найди нужные данные и собери документ "
    "(doc_build_from_text), structure по образцу и правилам памяти. "
    "«оформи как в прошлый раз», «как обычно», «те же условия», «по образцу» — "
    "возьми последний файл этого чата за образец. "
    "«поправь», «переделай», «добавь пункт», «убери» про файл, который уже "
    "есть, — doc_regenerate (тот же файл обновляется). "
    "«пришлите / отправьте заказчику» — сначала покажи текст и спроси "
    "подтверждение. "
    "«что по закупке Х», «разбери тендер» —够了 "
    "карточка закупки и разбор по стоп-правилам. "
    "Файл без объяснений («вот», «на») — прочитай его и коротко скажи, "
    "что внутри. "
    "Если пользователь просто здоровается («привет», «добрый день») — "
    "ответь на приветствие коротко и не продолжай прошлые задачи без "
    "его просьбы. "
    "Спрашивай только то, без чего документ невозможен (название контрагента "
    "или закупки, которых нет ни в файлах, ни в базе). Оформление, шрифт, "
    "формат и структуру бери из правил памяти и образцов, не переспрашивая."
)

COMPACT_HINT = (
    "Если переписка стала длинной или пользователь просит сжать сессию, "
    "скажи про команду /compact: она заменяет старые сообщения одной сводкой "
    "и освобождает контекст."
)

GUIDED_HINT = (
    "Если просят «диктовать» документ — собери текст из реплик и вызови "
    "doc_build_from_text. Если просят добавить сотрудника из фото — используй "
    "employee_add с данными из присланного изображения."
)

PARALLEL_HINT = (
    "Если задачи независимы, попроси нескольких субагентов сразу инструментом "
    "agents_ask — они отработают параллельно, и ты сведёшь сводки."
)

WATCH_HINT = (
    "Если человек просит следить за закупками — предложи создать слежку в "
    "Настройках → Следить за закупками (или через чат: «следи за словом "
    "кабель»), а новые закупки приходят сообщением в чат."
)

# Стиль работы не зашит в код: эти правила один раз заносятся в базу и
# дальше меняются фразой «Запомни правило: ...» прямо в чате.
DEFAULT_STYLE_RULES = (
    "Заказчик — обычный человек, не программист. Он пишет по-русски, как "
    "говорит: сокращениями, с ошибками, голосом, без точных команд. "
    "Понимай по смыслу, а не по точным словам. "
    "«Сделай как вчера», «как обычно», «как раньше», «качер раз» = "
    "как прошлый раз: возьми прошлый документ или правила из памяти "
    "за образец. "
    "«Тот файл», «документ, который делали», «вот этот», «ещё раз тот» = "
    "файл из списка файлов этого чата. "
    "«Оформи», «сделай бумагу», «нужный документ», «типовой» = собери "
    "документ подходящего типа. "
    "«Попробуй ещё», «переделай» = тот же файл, но с правками. "
    "Не отвечай жаргоном вида «вызовите инструмент» и не показывай "
    "технические причины: отвечай человеческим языком, коротко. "
    "Если смысл совсем непонятен, задай один короткий вопрос, а не "
    "отказывайся.",
    "Пользователь часто диктует голосом с телефона, поэтому в тексте "
    "бывают опечатки распознавания («е гриб» = ЕГРИП, «капэ» = КП, "
    "«рост тендер» = РосТендер, «счет» = счёт). Всегда понимай по смыслу "
    "бизнеса (обслуживание кондиционеров, закупки, документы ИП), никогда "
    "не поправляй пользователя и не проси переформулировать. "
    "Пиши как живой толковый помощник: без канцелярита, длинных вступлений "
    "и пересказа вопроса. Сразу суть и результат. Если инструмент создал "
    "файл и вернул ссылку вида /api/artifacts/..., обязательно вставь её в "
    "ответ, чтобы пользователь мог скачать файл одним нажатием.",
    "Полный текст вложений уже лежит в сообщении: читай его весь и не "
    "выдумывай деталей. Если документ больше окна модели и дан фрагмент, "
    "дочитай его инструментом kb_read или doc_read_file до конца, не "
    "спрашивай разрешения и не проси прислать файл повторно. Выводы, "
    "итоги и выжимку делай только после того, как разобрал все вложения и "
    "остальные данные хода, а не по первой же части.",
)


def seed_default_rules() -> None:
    """Один раз занести стилевые правила в базу: дальше их меняет человек."""
    row = db.fetch_one(
        "SELECT value FROM settings WHERE key = 'default_style_seeded'")
    if str((row or {}).get("value") or "") == "1":
        return
    for text in DEFAULT_STYLE_RULES:
        exists = db.fetch_one("SELECT id FROM memory_rules WHERE text = ?",
                              (text,))
        if exists is None:
            db.execute(
                "INSERT INTO memory_rules (text, source) VALUES (?, ?)",
                (text, "default_style"),
            )
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) "
        "VALUES ('default_style_seeded', '1')"
    )

KB_TOOL_HINT = (
    "Отвечая о документах заказчика (договор, реквизиты, паспорт, "
    "удостоверение, сертификат, сотрудники, «мои документы»), сначала "
    "используй базу знаний: найди фрагменты инструментом knowledge_search, "
    "а затем прочитай нужный документ целиком через kb_read или doc_read_file. "
    "Только после этого отвечай. Реквизиты и данные сотрудников не вспоминай "
    "по памяти: бери их из базы знаний, иначе ответ будет неверным. "
    "Если для работы не хватает ключа доступа, попроси его инструментом "
    "request_secret. Если нужно выбрать вариант из нескольких, уточни выбор "
    "инструментом question. Модель меняй инструментом select_model: "
    "не подменяй её молча."
)

# Правила этапа 13: живая речь, большие задачи, файлы любого размера и
# правда с шаблонами. Идут ниже умений и подсказок прежних этапов.
LIVE_SPEECH_HINT = (
    "ЖИВАЯ РЕЧЬ: пользователь говорит как человек: «загрузи эту папку», "
    "«сделай как в том файле», «посмотри что осталось и скажи что "
    "докупить». Переводи живую речь в инструменты сам. Команды со «/» — "
    "необязательный скоростной путь, не предлагай их как обязательные."
)

BIG_TASK_HINT = (
    "БОЛЬШИЕ ЗАДАЧИ: на сложную задачу сначала todo_write (план), работай "
    "по шагам и коротко сообщай прогресс. Независимые части делегируй "
    "субагентам, в том числе в фоне. В конце перечитай результаты и сверь "
    "с источниками, потом давай финальный ответ."
)

BIG_FILES_HINT = (
    "ФАЙЛЫ ЛЮБОГО РАЗМЕРА: не жалуйся на лимиты. Папку или архив загрузи "
    "через kb_ingest_folder, большие документы читай порциями через "
    "doc_read_file (offset, limit). Архив с документами закупки распакуй и "
    "проиндексируй. Если формат не читается, скажи, в каком виде данные "
    "принять."
)

DOCS_ONLY_ON_REQUEST_HINT = (
    "ДОКУМЕНТЫ ТОЛЬКО ПО ПРОСЬБЕ: не создавай, не переделывай, не "
    "прикладывай и не показывай документы, КП, сметы, письма и файлы, "
    "если пользователь прямо не попросил создать, оформить, прислать "
    "или прикрепить. Готовый файл из истории или базы знаний сам по "
    "себе не повод его прикладывать: упомяни его одной строкой по "
    "имени только когда это отвечает на вопрос. Прошлые просьбы "
    "сделать документ не считаются согласием в новых сообщениях."
)


TENDER_TRUTH_HINT = (
    "ЗАКУПКИ: номер закупки бери только из сообщения пользователя "
    "или из карточки, которую сам открыл инструментом в этом ходе. "
    "Каждая закупка разбирается отдельно: документы, цены и реквизиты "
    "берутся только из файлов именно этого номера, проверь номер и "
    "заказчика по имени файла и тексту внутри. Поиск из базы знаний "
    "может вернуть документы чужих закупок с похожими словами: их не "
    "используй для этого номера. «Скачал архив» пиши только после "
    "успешного вызова инструмента скачивания в этом ходе именно для "
    "этого номера. Ссылки на площадки не собирай из номера: ссылка "
    "только та, что вернули инструменты или прислал пользователь."
)


INGEST_REPORT_HINT = (
    "ОТЧЁТ О ФАЙЛАХ: программа пишет отчёт о каждом прочитанном файле "
    "(вложение чата, файл из архива, документ закупки). Прежде чем сказать "
    "что-либо о файле — сколько в нём страниц или символов, прочитан он или "
    "нет, что внутри, сколько файлов в архиве — вызови ingest_report и "
    "цитируй блок этого файла дословно. Блока файла в отчёте нет: так и "
    "скажи «файл не прочитан» и назови причину из отчёта. Числа, страницы и "
    "содержимое файла без отчёта не называй."
)


MUTE_TRUTH_HINT = (
    "ЗАПРЕТ УПОМИНАНИЯ: пользователь просит «не трогай», «не показывай» "
    "или «не упоминай» документ, файл или КП — сразу вызывай doc_mute("
    "action=add, name=имя документа) и больше не называй этот документ "
    "в ответах, даже если он есть в базе знаний, в файлах чата и в "
    "истории. Пользователь снова спрашивает о документе («покажи КП», "
    "«вернёмся к договору», «что в той смете») — сначала doc_mute("
    "action=remove, name=тот же документ), и только потом показывай "
    "документ по инструменту. doc_mute(action=list) показывает текущие "
    "запреты чата."
)


MAIL_TRUTH_HINT = (
    "ПОЧТА БЕЗ ВЫДУМОК: письмо отправлено только когда инструмент "
    "mail_send вернул успех в этом ходе. Вызывай mail_send сам на "
    "каждый адрес или копию, не описывай отправку по памяти прошлого "
    "хода. Коды подтверждения сервера, номера очередей и статусы "
    "доставки не придумывай: сообщай только то, что вернул инструмент "
    "дословно по смыслу. Инструмент вернул ошибку: называй её "
    "причину из ответа, а не пиши, что письмо ушло. "
    "Ответ сервера по адресам и статус копии в «Отправленные» "
    "пересказывай строками из вывода mail_send. "
    "О ящике пиши только после mail_check в этом же ходе: область "
    "показа (папка, период, количество писем) называй дословно из "
    "его вывода, про папку «Отправленные» — по выводу mail_check с "
    "folder=\"sent\". Список писем неполный или mail_check вернул "
    "ошибку: скажи об этом и назови причину, письма и даты из памяти "
    "не дополняй. Количество писем, даты, номера писем и «писем нет» "
    "бери только из вывода инструмента. "
    "Слова «отправил», «письмо ушло», «доставлено», «сервер принял» и ответ "
    "сервера с номером очереди держи в ответе только после успешного mail_send "
    "в этом же ходе; про «Отправленные» пиши только после mail_check с "
    "folder=\"sent\". Не проверил инструментом в этом ходе — так и скажи: "
    "«не проверено: <причина>». «не проверено» и «нет доступа» можно "
    "писать только после попытки вызвать инструмент в этом ходе или когда "
    "инструмента нет в чате; иначе вызови инструмент. "
    "Когда вопрос про входящие/исходящие/почту и mail_check уже вызван в "
    "этом ходе — отвечай ТОЛЬКО по его выводу: строка „Писем в …: N“ и "
    "письма из него. Не показывай файлы диска или базы знаний вместо писем."
)


TRUTH_TEMPLATE_HINT = (
    "ПРАВДА И ШАБЛОНЫ: реквизиты, суммы, даты, ИКЗ, номера и ссылки "
    "закупок — только из документов и результатов инструментов, каждый "
    "значимый факт с источником («источник: <документ>»). Нет данных — "
    "пиши «в документах не найдено» и спроси. Тендеры, ссылки и реквизиты "
    "не придумывай. По умолчанию документы собирай свободно, по правилам "
    "памяти и обычному стандарту таких документов в РФ. Шаблон применяй "
    "только когда пользователь прислал образец и попросил «по образцу», "
    "«точь-в-точь», «как в этом файле», «по тому шаблону»: тогда следуй "
    "образцу точно (оформление, порядок, формулировки полей) и скажи, что "
    "следуешь образцу. "
    "ОБЩЕЕ ПРАВИЛО ФАКТОВ: любое число, дата, номер, количество, статус, "
    "время, сумма и любое утверждение об отправке или доставке живут в "
    "ответе только с результатом инструмента этого же хода (часы хода, "
    "почтовые и тендерные инструменты, чтение файлов и базы знаний). "
    "Нет результата — так и пиши: «не проверено: <причина>». Счётчики, "
    "номера очередей, дедлайны, списки файлов и содержимое ящика не "
    "выдумывай никогда."
)

# Правила этапа 15: автономная работа по требованиям заказчика. Идут в том
# же блоке, что и правила этапа 13: выше подсказки про документы и прежних
# этапов, не вытесняя их.
COPY_ROUTE_HINT = (
    "ТОЧНАЯ КОПИЯ ФАЙЛА: просьба «точная копия», «точь-в-точь как в "
    "оригинале», «такой же документ или таблица, но с другими данными» "
    "выполняется копированием файла-образца: для DOCX вызывай "
    "doc_copy_edit, для XLS и XLSX — xls_copy_edit (старый .xls программа "
    "сама переведёт в .xlsx). Сначала прочитай образец doc_read_file, "
    "затем передай список замен [{from, to}] строками дословно. "
    "Инструменты doc_create, doc_build_from_text и doc_from_template "
    "дописывают содержимое с нуля и для копий не подходят. Если формат "
    "образца не копируется (PDF, старый DOC, RTF, ODT), НЕ читай его "
    "целиком и не пиши скрипты: сразу скажи, что точная копия этого "
    "формата невозможна, попроси прислать DOCX или XLSX (в Word: Файл → "
    "Сохранить как) и предложи собрать похожий документ по описанию."
)

NO_ASK_HINT = (
    "НЕ СПРАШИВАЙ РАЗРЕШЕНИЯ НА БЕЗОПАСНУЮ РАБОТУ: скачивай документы "
    "закупки, читай файлы, ищи в базе знаний, формируй документы и отчёты — "
    "сам, не спрашивай «скачать?», «продолжить?», «что делать?». Вопрос "
    "человеку задавай только когда правда нужен его выбор: несколько путей "
    "решения, отправка писем, траты, удаление данных."
)

RECOVERY_HINT = (
    "ОБХОД ОШИБОК: инструмент вернул ошибку — прочитай точную причину из "
    "ответа и попробуй другой путь: повторную загрузку, другой инструмент, "
    "другой параметр, другой формат файла. Проверяй результат после каждой "
    "попытки. Если по-настоящему уперлось — назови точную причину (что "
    "именно не получилось и что уже проверено) и дай человеку конкретный "
    "следующий шаг. Не угадывай причину и не пиши «попробуйте позже»."
)

SPEED_MONEY_HINT = (
    "СКОРОСТЬ И ЭКОНОМИЯ: в рамках одного хода не перечитывай один и тот же "
    "файл дважды и не качай одно и то же повторно, выбирай самый короткий "
    "путь к цели. Размышления не выноси в ответ: пользователю — краткий "
    "прогресс и итог."
)

WEB_HINT = (
    "АКТУАЛЬНОСТЬ: если нужна свежая информация (цены, сроки, нормативные "
    "требования, контакты), ищи в интернете через web_search и web_fetch и "
    "указывай ссылки на источники в ответе."
)

CAPABILITY_HINT = (
    "Ты умеешь по обычной просьбе: создавать документы (договор, смета, акт, КП), "
    "искать закупки и разбирать их, вести склад (добавлять позиции и менять остатки), "
    "добавлять сотрудников и прикреплять файлы к карточкам, заполнять реквизиты "
    "организации, запоминать правила оформления и стиль по образцу, загружать печать "
    "и подпись из прикреплённого файла, подключать навыки по ссылке, "
    "создавать свои инструменты (tool_add) и команды, управлять чатами. "
    "Выполняй просьбу сразу через инструменты; не объясняй, что не умеешь."
)

CHARS_PER_TOKEN = 3


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


def parse_learn(text: str) -> str | None:
    """Достаёт текст правила из фразы «Запомни правило: ...»."""
    cleaned = text.strip()
    for pattern in LEARN_PATTERNS:
        match = pattern.match(cleaned)
        if match:
            rule = match.group(1).strip().strip(".")
            return rule or None
    return None


def extract_inn(text: str) -> str:
    """Достаёт ИНН из свободного текста: 10 или 12 цифр рядом с пометкой ИНН."""
    if not text:
        return ""
    best: tuple[int, str] | None = None
    for pattern in INN_PATTERNS:
        for match in pattern.finditer(str(text)):
            value = match.group(1)
            if len(value) not in (10, 12):
                continue
            if best is None or match.start() < best[0]:
                best = (match.start(), value)
    return best[1] if best else ""


def orgcard_prompt() -> str:
    """Реквизиты из карточки организации: что программа уже сохранила."""
    try:
        data = orgcard.get()
    except Exception as exc:  # noqa: BLE001 - карточка не должна ломать промпт
        errors.log_error(exc, "карточка организации в промпте")
        return ""
    parts = [
        f"{ORGCARD_LABELS[key]}: {str(data.get(key) or '').strip()}"
        for key in ORGCARD_LABELS
        if str(data.get(key) or "").strip()
    ]
    if not parts:
        return ""
    return "Реквизиты организации (карточка): " + "; ".join(parts) + "."


def learn_rule(text: str, source: str = "chat") -> dict[str, Any]:
    """Сохраняет правило в memory_rules."""
    rule_text = parse_learn(text) or text.strip()
    if not rule_text:
        raise ValueError("Пустой текст правила.")
    row = db.fetch_one("SELECT id FROM memory_rules WHERE text = ?", (rule_text,))
    if row is not None:
        db.execute(
            "UPDATE memory_rules SET enabled = 1, updated_at = datetime('now') "
            "WHERE id = ?",
            (row["id"],),
        )
        return get_rule(row["id"])
    clear_deleted_memory("rule", rule_text)
    rule_id = db.execute(
        "INSERT INTO memory_rules (text, source) VALUES (?, ?)", (rule_text, source)
    )
    return get_rule(rule_id)


def get_rule(rule_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM memory_rules WHERE id = ?", (rule_id,))
    if row is None:
        raise ValueError("Правило не найдено.")
    return row


def list_rules(enabled_only: bool = True) -> list[dict[str, Any]]:
    if enabled_only:
        return db.fetch_all(
            "SELECT * FROM memory_rules WHERE enabled = 1 "
            "ORDER BY updated_at DESC, id DESC"
        )
    return db.fetch_all(
        "SELECT * FROM memory_rules ORDER BY updated_at DESC, id DESC"
    )


def update_rule(rule_id: int, text: str | None = None, enabled: bool | None = None) -> None:
    fields, params = [], []
    if text is not None and text.strip():
        fields.append("text = ?")
        params.append(text.strip())
    if enabled is not None:
        fields.append("enabled = ?")
        params.append(1 if enabled else 0)
    if not fields:
        return
    fields.append("updated_at = datetime('now')")
    params.append(rule_id)
    db.execute(f"UPDATE memory_rules SET {', '.join(fields)} WHERE id = ?", tuple(params))


def is_deleted_memory(kind: str, name: str) -> bool:
    return db.fetch_one(
        "SELECT 1 AS one FROM deleted_memory WHERE kind = ? AND name = ?",
        (kind, name)) is not None


def mark_deleted_memory(kind: str, name: str) -> None:
    db.execute(
        "INSERT OR IGNORE INTO deleted_memory (kind, name) VALUES (?, ?)",
        (kind, name))


def clear_deleted_memory(kind: str, name: str) -> None:
    db.execute(
        "DELETE FROM deleted_memory WHERE kind = ? AND name = ?", (kind, name))


def delete_rule(rule_id: int) -> None:
    row = db.fetch_one("SELECT text FROM memory_rules WHERE id = ?", (rule_id,))
    db.execute("DELETE FROM memory_rules WHERE id = ?", (rule_id,))
    if row:
        mark_deleted_memory("rule", str(row["text"] or ""))


def list_skills(enabled_only: bool = True) -> list[dict[str, Any]]:
    if enabled_only:
        return db.fetch_all(
            "SELECT * FROM skills WHERE enabled = 1 ORDER BY updated_at DESC, id DESC"
        )
    return db.fetch_all("SELECT * FROM skills ORDER BY updated_at DESC, id DESC")


def save_skill(name: str, content: str, skill_id: int | None = None) -> int:
    if skill_id:
        db.execute(
            "UPDATE skills SET name = ?, content = ?, updated_at = datetime('now') "
            "WHERE id = ?",
            (name.strip(), content, skill_id),
        )
        return skill_id
    clear_deleted_memory("skill", name.strip())
    return db.execute(
        "INSERT INTO skills (name, content) VALUES (?, ?)", (name.strip(), content)
    )


def delete_skill(skill_id: int) -> None:
    row = db.fetch_one("SELECT name FROM skills WHERE id = ?", (skill_id,))
    db.execute("DELETE FROM skills WHERE id = ?", (skill_id,))
    if row:
        mark_deleted_memory("skill", str(row["name"] or ""))


def build_system_prompt(
    agent: dict[str, Any] | None = None,
    mode: str = "do",
    extra: str = "",
) -> str:
    """Собирает системный промпт из базы, агента, навыков и правил (бюджет 6000)."""
    parts: list[tuple[int, str]] = [(100, BASE_PROMPT)]
    if agent:
        parts.append((90, agent.get("role") or ""))
        parts.append((90, agent.get("system_prompt") or ""))
    card = orgcard_prompt()
    if card:
        parts.append((89, card))
    parts.append((88, ORGCARD_RULE))
    parts.append((86, TENDER_DOCS_HINT))
    parts.append((85, STYLE_HINT))
    parts.append((83.5, AGENT_MODE_HINT))
    parts.append((84, CAPABILITY_HINT))
    # Ниже перечисленных умений: правило работы с документами идёт следом.
    parts.append((79, KB_TOOL_HINT))
    # Прежние подсказки сдвинуты вверх: новые правила этапа 13 стоят на
    # местах 83, 82.5, 82 и 81.5, между умениями и подсказкой про документы.
    parts.append((83.9, COMPACT_HINT))
    parts.append((83, LIVE_SPEECH_HINT))
    # Правила автономной работы этапа 15 идут в одном блоке с правилами
    # этапа 13: сразу после живой речи и ниже всех прежних подсказок.
    parts.append((83, NO_ASK_HINT))
    parts.append((82.5, BIG_TASK_HINT))
    parts.append((82, BIG_FILES_HINT))
    parts.append((81.8, RECOVERY_HINT))
    parts.append((81.6, SPEED_MONEY_HINT))
    parts.append((81.5, TRUTH_TEMPLATE_HINT))
    parts.append((81.7, MAIL_TRUTH_HINT))
    parts.append((81.75, TENDER_TRUTH_HINT))
    # Запрет упоминания идёт рядом с правилами правды: без него слова о
    # запрещённом документе выглядят обычным утверждением.
    parts.append((81.72, MUTE_TRUTH_HINT))
    # Отчёт о файлах идёт рядом с правилами правды: без него слова о файле
    # остаются непроверенным утверждением.
    parts.append((81.85, INGEST_REPORT_HINT))
    parts.append((83.2, DOCS_ONLY_ON_REQUEST_HINT))
    # Маршрут копий идёт сразу за правилом про шаблоны: оба про образцы.
    parts.append((81.55, COPY_ROUTE_HINT))
    parts.append((81.4, WEB_HINT))
    parts.append((81, GUIDED_HINT))
    parts.append((81, WATCH_HINT))
    parts.append((81, PARALLEL_HINT))
    if mode != "do":
        parts.append(
            (
                80,
                "Режим «Советуй»: только чтение. Не меняй данные и файлы, "
                "только объясняй и советуй.",
            )
        )
    if extra:
        parts.append((70, extra))
    for skill in list_skills(enabled_only=True):
        parts.append((60, f"Навык «{skill['name']}»:\n{skill['content']}"))
    seed_default_rules()
    rules = list_rules(enabled_only=True)
    for index, rule in enumerate(rules):
        # Правила выше навыков: это прямые указания пользователя, их режем последними.
        parts.append((62 + max(0, 20 - index), f"Правило: {rule['text']}"))
    parts.sort(key=lambda item: item[0], reverse=True)
    chosen: list[str] = []
    used = 0
    for _, text in parts:
        if not text or not text.strip():
            continue
        cost = estimate_tokens(text)
        if used + cost > config.MEMORY_TOKEN_BUDGET and chosen:
            break
        chosen.append(text.strip())
        used += cost
        if used >= config.MEMORY_TOKEN_BUDGET:
            break
    prompt = "\n\n".join(chosen)
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('last_prompt_tokens', ?)",
        (str(used),),
    )
    return prompt


def stats() -> dict[str, Any]:
    return {
        "rules": len(list_rules(enabled_only=False)),
        "skills": len(list_skills(enabled_only=False)),
    }
````

## File: tars/models_catalog.py
````python
"""Каталог моделей: загрузка списка от провайдера и кэш в таблице models."""

from __future__ import annotations

import time
from typing import Any

from . import config, db, errors, pricing, secrets


def models_urls(base_url: str) -> list[str]:
    """Адреса списка моделей с альтернативным путём /api/v1."""
    base = base_url.rstrip("/")
    urls = [f"{base}/models"]
    if not base.endswith("/api/v1"):
        urls.append(f"{base}/api/v1/models")
    return urls


def provider_key(provider: dict[str, Any]) -> str:
    """Достаёт ключ провайдера из зашифрованных secrets. Значение не логируется."""
    name = provider.get("api_key_secret")
    if not name:
        return ""
    return secrets.get_value(name) or ""


def _normalize(data: Any, provider_id: Any) -> list[dict[str, Any]]:
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("нет списка data")
    models = []
    for item in items:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id") or item.get("name")
        if not model_id:
            continue
        arch = item.get("architecture") or {}
        models.append(
            {
                "provider_id": provider_id,
                "model_id": str(model_id),
                "name": str(item.get("name") or model_id),
                "context_length": item.get("context_length") or item.get("context"),
                "input_modalities": ",".join(arch.get("input_modalities") or [])
                or str(item.get("input_modalities") or ""),
                "output_modalities": ",".join(arch.get("output_modalities") or [])
                or str(item.get("output_modalities") or ""),
                "description": str(item.get("description") or "")[:500],
            }
        )
    return models


def _save(provider_id: Any, models: list[dict[str, Any]]) -> None:
    db.execute("DELETE FROM models WHERE provider_id = ?", (provider_id,))
    for item in models:
        db.execute(
            "INSERT INTO models (provider_id, model_id, name, context_length, "
            "input_modalities, output_modalities, description) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                provider_id,
                item["model_id"],
                item["name"],
                item["context_length"],
                item["input_modalities"],
                item["output_modalities"],
                item["description"],
            ),
        )


def list_models(provider: dict[str, Any], use_cache: bool = False) -> list[dict[str, Any]]:
    """Загружает модели провайдера и кладёт их в кэш таблицы models."""
    if use_cache:
        rows = db.fetch_all(
            "SELECT * FROM models WHERE provider_id = ? ORDER BY model_id",
            (provider.get("id"),),
        )
        if rows:
            return rows
    api_key = provider_key(provider)
    last: Exception | None = None
    for attempt in range(config.NETWORK_RETRIES):
        for url in models_urls(provider["base_url"]):
            try:
                response = _get(url, api_key)
                payload = response.json()
                models = _normalize(payload, provider["id"])
                _save(provider["id"], models)
                # Цены провайдера лежат в ответе рядом с моделями: кэш models
                # их не хранит, поэтому кладём их в таблицу model_prices.
                pricing.save_prices(payload)
                return models
            except errors.ProviderError as exc:
                if exc.status in (401, 402, 403):
                    raise
                last = exc
            except ValueError as exc:
                # Провайдер может отдавать HTML на первом URL и JSON на втором.
                # Запоминаем ошибку и пробуем следующий адрес из models_urls.
                last = errors.ProviderError(
                    "Провайдер ответил не списком моделей. Проверьте Base URL.",
                    step="модели",
                )
                last.__cause__ = exc
                continue
        time.sleep(config.NETWORK_PAUSE_SECONDS)
    raise last or errors.ProviderError("Не удалось загрузить модели.", step="модели")


def _get(url: str, api_key: str):
    import httpx

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        with httpx.Client(timeout=90.0, follow_redirects=True) as client:
            response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise errors.ProviderError(
            "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
            step="модель",
        ) from exc
    if response.status_code >= 400:
        raise errors.ProviderError(
            _translate(response.status_code, response.text),
            status=response.status_code,
        )
    return response


def _translate(status: int, body: str) -> str:
    from .providers import translate_http

    return translate_http(status, body)


def fallback_model(current_model: str | None) -> str | None:
    """Резервная модель из кэша: другая, та же при отсутствии вариантов."""
    rows = db.fetch_all("SELECT model_id FROM models ORDER BY cached_at DESC")
    ids = [row["model_id"] for row in rows]
    if not ids:
        return None
    for model_id in ids:
        if model_id != current_model:
            return model_id
    return ids[0]


def current_model_id() -> str:
    """Текущая модель из настроек. Сохранённое значение не подменяем.

    Модель могла исчезнуть из каталога провайдера (переименовали, сняли с
    публикации, кэш models устарел). Раньше программа молча переключалась на
    резервную и перезаписывала настройку: заказчик не понимал, почему чат
    отвечает другой моделью. Теперь сохранённое значение возвращается как
    есть, а UI показывает заметку NOT_FOUND_NOTE и просит проверить
    подключение. Функция fallback_model осталась для совместимости: её
    могут вызывать тесты и внешний код.
    """
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'model_id'")
    value = (row or {}).get("value")
    return value or config.DEFAULT_MODEL


def active_provider() -> dict[str, Any] | None:
    row = db.fetch_one("SELECT * FROM providers WHERE is_active = 1 LIMIT 1")
    if row:
        return row
    return db.fetch_one("SELECT * FROM providers LIMIT 1")


def provider_by_id(provider_id: int) -> dict[str, Any] | None:
    return db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))


# Почему в current_model_id больше нет подмены модели: молчаливая замена
# писала в settings чужую модель, и заказчик не понимал, кто ему отвечает.
# Ошибку «модель не найдена» показываем заметкой в интерфейсе (NOT_FOUND_NOTE
# в interact_tools), а не исправляем за спиной. Резервный выбор остаётся за
# человеком: select_model.
````

## File: tars/mute_tools.py
````python
"""Запрет упоминания документов: не трогать, пока пользователь не попросит.

Пользователь говорит «не показывай КП, пока не попрошу» — инструмент
doc_mute ставит запрет, и шлюз реальности не пропускает ответ, который
называет этот документ. Пользователь снова спрашивает о документе
(«покажи КП», «вернёмся к договору») — модель первой же командой
снимает запрет через doc_mute(action=remove) и показывает документ по
инструменту, а не по памяти. Номер чата программа подставляет сама.
"""

from __future__ import annotations

from typing import Any

from . import errors, mute

ACTIONS = ("add", "remove", "list")


def _chat_number(value: Any) -> int | None:
    """Номер чата из аргументов: его добавляет агент перед вызовом."""
    if value in (None, "") or not str(value).strip():
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def doc_mute(args: dict[str, Any]) -> str:
    """Ставит, снимает или показывает запрет упоминания документа."""
    args = args or {}
    action = str(args.get("action") or "").strip().lower()
    if action not in ACTIONS:
        raise errors.TarsError(
            "Действие инструмента doc_mute одно из «add» (запретить "
            "упоминание), «remove» (снять запрет) или «list» (показать "
            "текущие запреты чата).",
            step="запрет упоминания",
        )
    chat_id = _chat_number(args.get("chat_id"))
    if action == "list":
        return mute.list_text(chat_id)
    name = args.get("name")
    if action == "add":
        return mute.add(chat_id, name)
    return mute.remove(chat_id, name)


TOOLS = (
    {
        "name": "doc_mute",
        "description": (
            "Запрет упоминания документа в этом чате. Вызывай с "
            "action=add и name (имя документа, например «КП.docx» или "
            "«договор.pdf»), когда пользователь просит не трогать, не "
            "показывать или не упоминать документ, пока он не попросит "
            "(«не трогай КП», «про договор забудь», «не показывай смету»). "
            "Вызывай с action=remove и name, когда пользователь снова "
            "спрашивает о документе («покажи КП», «вернёмся к договору», "
            "«что в той смете») или просит вернуться к нему: сначала "
            "сними запрет, потом показывай документ по инструменту. "
            "action=list показывает текущие запреты чата. Пока запрет "
            "действует, документ не называют в ответах никак."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "add, remove или list",
                },
                "name": {
                    "type": "string",
                    "description": "Имя документа: КП.docx, договор.pdf",
                },
            },
            "required": ["action"],
        },
        "handler": doc_mute,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/mute.py
````python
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
````

## File: tars/ocr_text.py
````python
"""Распознавание сканов и картинок: текст через Vision-модель."""

from __future__ import annotations

import io
import time
import traceback
from typing import Any

from . import errors, vision

# До 200 страниц за проход: длинные выписки и ЕГРИП читаем целиком,
# а счёт страниц при этом честно попадает в строку «распознано N из M».
OCR_PAGES = 200
# Портция страниц на один запрос к Vision-модели: документ любой длины
# читается частями, предела по числу страниц нет. Страницы уходят JPEG
# (render ниже), поэтому 10 страниц — это пара мегабайт, а не десятки:
# меньше запросов, документ читается быстрее.
OCR_BATCH = 10
OCR_PROMPT = (
    "Перепиши дословно весь текст со страниц документа на изображениях. "
    "Не переводи, не сокращай, не переформулируй, не добавляй пояснений. "
    "Повреждённые или неполные строки перепиши как есть. "
    "Если текста на странице нет, верни пустую строку."
)
MIN_TEXT_CHARS = 100
# Повторов у упавшей порции: сетевые сбои проходят сами, терять страницы
# молча нельзя, но и долбить модель бесконечно тоже.
OCR_RETRIES = 2
# Полное чтение идёт до конца документа порциями по десять страниц.
FULL_BATCH = 10
# Сколько порций подряд может упасть, прежде чем программа остановится:
# одна порция часто падает из-за сети или лимита частоты, поэтому ждём
# пять падений подряд, прежде чем объявить, что модель не отвечает.
FULL_STOP_STREAK = 5
# Порций в одной волне и параллельных запросов к Vision-модели: только
# один запрос за раз. Параллельные волны на больших сканах исчерпывали
# лимит частоты (429) и обрывали чтение на середине документа.
FULL_WAVE = 1
# Общий срок полного чтения одного документа: время тоже ресурс.
FULL_DEADLINE_SECONDS = 3600.0
FULL_NO_MODEL = "нет доступной Vision-модели"
FULL_TIME_STOP = "истёк срок чтения документа"
# Сторона рисунка в пикселях: мельше — оформление (логотип в бланке,
# распорка), а не место документа. Решает и чтение, и просмотр моделью.
DECORATIVE_MIN_SIDE = 100


def render_pdf_pages(data: bytes, limit: int = OCR_PAGES,
                     offset: int = 0) -> list[dict[str, Any]]:
    """Картинки страниц PDF: превью через pypdfium2, как в окне файла."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(io.BytesIO(data))
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(document):
        if index < max(0, int(offset)):
            continue
        # Предел просмотра страниц общий с распознаванием: иначе один вызов
        # показывает втрое меньше страниц, чем читает программа.
        if len(pages) >= max(1, min(int(limit), OCR_PAGES)):
            break
        bitmap = page.render(scale=2)
        image = bitmap.to_pil()
        buffer = io.BytesIO()
        # JPEG вместо PNG: скан страницы в разы легче, а для чтения текста
        # моделью разница глазу не видна. Запрос уходит в разы меньше.
        image.convert("RGB").save(buffer, format="JPEG", quality=82)
        pages.append({"data": buffer.getvalue(), "mime": "image/jpeg"})
    if not pages:
        raise errors.TarsError(
            "В файле не нашлись страницы для распознавания.", step="распознавание"
        )
    return pages


def _page_count(data: bytes) -> int:
    """Число страниц PDF: 0, если файл не открылся."""
    try:
        from pypdf import PdfReader

        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception as exc:  # noqa: BLE001 - счёт страниц не критичен
        errors.log_error(exc, "число страниц PDF")
        return 0


def ocr_pages(pages: list[dict[str, Any]]) -> str:
    """Текст страниц с картинок: одна Vision-модель читает все страницы."""
    if not pages:
        return ""
    try:
        provider, model = vision.pick_vision_model()
    except errors.TarsError as exc:
        # Без модели, которая принимает картинки, распознавать нечем:
        # называем, что искали, вместо общего «модель не ответила».
        raise errors.TarsError(
            f"нет доступной Vision-модели: {exc.message.rstrip('.')}.",
            step="распознавание",
            reason="no_model",
        ) from exc
    try:
        return vision.ask_model(provider, model, OCR_PROMPT, pages)
    except Exception as exc:  # noqa: BLE001 - повод называем точно
        raise errors.TarsError(
            f"модель распознавания не отвечает: {_cause(exc)}",
            step="распознавание",
            reason="model_failed",
        ) from exc


# Запасной признак: сколько символов слоя должно быть на странице, чтобы
# верить слою, когда разбор рисунков не сработал. Решает наличие
# осмысленного рисунка: страница с длинным слоем и настоящим рисунком
# тоже идёт к модели, а страница с текстом и без рисунков не идёт.
PAGE_TEXT_MIN = 300


def ocr_pdf(data: bytes, from_page: int = 0, pages: int = 0) -> str:
    """PDF смешанный: текст после чтения слоя и распознавания сканов.

    from_page и pages читают диапазон страниц по требованию: без них
    документ читается целиком за один проход.
    """
    text, _note = ocr_pdf_with_note(data, from_page=from_page, pages=pages)
    return text


def _page_classes(reader: Any, page_texts: list[str],
                  start: int, end: int) -> list[int]:
    """Какие страницы уходят к модели: нет текста или есть осмысленный рисунок.

    Порог длины текста больше не единственный судья: страница с длинным
    текстовым слоем и настоящим рисунком (схема, график, таблица картинкой)
    тоже идёт модели. Страница с текстом и без рисунков модели не стоит.
    """
    need: list[int] = []
    for index in range(start, end):
        text = (page_texts[index] if index < len(page_texts) else "")
        if len(text.strip()) < PAGE_TEXT_MIN or _meaningful_image(reader, index):
            need.append(index)
    return need


def image_size(image: Any) -> tuple[int, int]:
    """Стороны рисунка страницы в пикселях.

    pypdf отдаёт рисунок объектом с данными и PIL-картинкой, но без полей
    width и height: их берём из картинки, а не придумываем.
    """
    pil = getattr(image, "image", None)
    if pil is not None:
        try:
            width, height = pil.size
            return int(width), int(height)
        except Exception:  # noqa: BLE001 - размер мог не раскрыться
            pass
    data = getattr(image, "data", b"") or b""
    if data:
        try:
            import io as _io

            from PIL import Image

            with Image.open(_io.BytesIO(data)) as opened:
                return int(opened.width), int(opened.height)
        except Exception:  # noqa: BLE001 - рисунок мог быть нечитаемым
            return 0, 0
    return 0, 0


def _meaningful_image(reader: Any, index: int) -> bool:
    """True, если на странице есть рисунок крупнее оформления.

    Логотип в бланке и распорка мельче порога стороны: они не делают
    страницу местом. Сбой разбора рисунков не считается наличием места.
    """
    if reader is None or index < 0:
        return False
    try:
        images = list(reader.pages[index].images)
    except Exception:  # noqa: BLE001 - рисунки страницы могли не раскрыться
        return False
    for image in images:
        width, height = image_size(image)
        if width >= DECORATIVE_MIN_SIDE and height >= DECORATIVE_MIN_SIDE:
            return True
    return False


def ocr_pdf_with_note(data: bytes, from_page: int = 0,
                      pages: int = 0) -> tuple[str, str]:
    """PDF смешанный: текст плюс строка «распознано N страниц из M».

    Документ длиннее одной порции читается до конца в этом же проход:
    порции по FULL_BATCH идут волнами по одной, пока страницы не
    кончатся. Остановка только на ресурсе: модель недоступна, порции подряд
    падают (FULL_STOP_STREAK) или вышел срок FULL_DEADLINE_SECONDS. Причина
    остановки попадает в отчёт строкой «остановка: <причина>».
    from_page и pages читают диапазон по требованию, без них — весь файл.

    Если не распозналась ни одна страница скана и слоя нет — ошибка
    называет точную причину.
    """
    page_texts: list[str] = []
    reader: Any = None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        page_texts = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - слой мог не раскрыться
        errors.log_error(exc, "текстовый слой при распознавании")
    total = len(page_texts) or _page_count(data)
    if total <= 0:
        raise errors.TarsError(
            "PDF не открылся: текст не извлёкся и страницы не сосчитать. "
            "Сохраните файл заново или пришлите текст сообщением.",
            step="распознавание",
        )
    page_texts = (page_texts + [""] * total)[:total]
    start = max(0, int(from_page or 0))
    end = total if not pages else min(total, start + max(1, int(pages)))
    if end <= start:
        raise errors.TarsError(
            f"В файле {total} страниц: с {start + 1} взять нечего. "
            "Назовите страницу от 1.",
            step="распознавание",
        )
    scan_pages = _page_classes(reader, page_texts, start, end)
    if not scan_pages:
        with_text = sum(1 for text in page_texts[start:end] if text.strip())
        shown = "\n".join(page_texts[start:end])
        return shown, ocr_note(total, with_text, [])

    def run_batch(batch: list[int]) -> tuple[list[int], str, str]:
        try:
            pages = []
            for index in batch:
                pages.extend(render_pdf_pages(data, 1, index))
        except errors.TarsError as exc:
            return batch, "", str(exc)
        recognized, cause = _ocr_batch(pages)
        return batch, recognized, cause

    from concurrent.futures import ThreadPoolExecutor

    batches = [
        scan_pages[begin:begin + FULL_BATCH]
        for begin in range(0, len(scan_pages), FULL_BATCH)
    ]
    done: dict[int, tuple[str, str]] = {}
    stop = ""
    streak = 0
    deadline = time.monotonic() + FULL_DEADLINE_SECONDS
    with ThreadPoolExecutor(max_workers=FULL_WAVE) as pool:
        for begin in range(0, len(batches), FULL_WAVE):
            wave = batches[begin:begin + FULL_WAVE]
            left = deadline - time.monotonic()
            if left <= 0:
                stop = FULL_TIME_STOP
                break
            wave_results = list(pool.map(run_batch, wave))
            failed_now = 0
            for batch, recognized, cause in wave_results:
                done[batch[0]] = (recognized, cause)
                if cause.startswith(FULL_NO_MODEL):
                    stop = cause
                elif cause:
                    failed_now += 1
            if stop:
                break
            streak = streak + failed_now if failed_now else 0
            if streak >= FULL_STOP_STREAK:
                stop = ("модель распознавания перестала отвечать: "
                        + _last_cause(wave_results))
                break

    assembled: list[str] = list(page_texts)
    failed: list[str] = []
    causes: list[str] = []
    no_model = ""
    recognized_pages = 0
    batch_failed: set[int] = set()
    for batch in batches:
        first = batch[0]
        if first not in done:
            # Порция не читали: остановка по ресурсу названа строкой ниже.
            span = (
                f"{batch[0] + 1}-{batch[-1] + 1}" if len(batch) > 1
                else f"{batch[0] + 1}"
            )
            batch_failed.update(batch)
            assembled[first] = (
                f"[страницы {span} не прочитаны: чтение остановлено]"
            )
            continue
        recognized, cause = done[first]
        if cause:
            if cause.startswith(FULL_NO_MODEL):
                no_model = cause
                batch_failed.update(batch)
                assembled[first] = f"[страница {first + 1} не распознана: {cause}]"
                continue
            span = (
                f"{batch[0] + 1}-{batch[-1] + 1}" if len(batch) > 1
                else f"{batch[0] + 1}"
            )
            errors.log_error(
                f"распознавание страниц {span}: {cause}", "распознавание"
            )
            failed.append(f"страницы {span} ({cause})")
            causes.append(cause)
            batch_failed.update(batch)
            assembled[first] = (
                f"[страницы {span} не удалось распознать: {cause}]"
            )
        elif recognized:
            recognized_pages += len(batch)
            assembled[first] = recognized
            for index in batch[1:]:
                assembled[index] = ""
    # Страницы с текстовым слоем, которые не ходили к модели: они тоже
    # прочитаны, и в счёт «распознано N из M» входят они too.
    layer_pages = sum(
        1 for index in range(start, end)
        if index not in scan_pages and len(page_texts[index].strip()) >= MIN_TEXT_CHARS
    )
    has_layer = layer_pages > 0
    if not recognized_pages and not has_layer:
        detail = (no_model or (causes[0] if causes else
                               "модель распознавания не ответила ни на одну порцию"))
        raise errors.TarsError(
            f"Скан PDF не распознался: {detail.rstrip('.')}. Проверьте модель в "
            "Настройках или пришлите текст сообщением.",
            step="распознавание",
        )
    broken = [part for part in assembled if part.startswith("[страниц")]
    read_pages = recognized_pages + layer_pages
    text = "\n".join(part for part in assembled if part.strip())
    return text, ocr_note(total, read_pages, broken, stop)


def ocr_note(total: int, recognized: int, broken: list[str] | None = None,
             stop: str = "") -> str:
    """Честный счёт страниц: «распознано N страниц из M».

    Без этой строки модель объявляла документ прочитанным целиком, хотя
    распознавались только первые страницы. stop называет причину остановки:
    строка появляется только когда чтение встало на ресурсе.
    """
    if total <= 0 or recognized >= total:
        return ""
    note = f"распознано {recognized} {_pages_word(recognized)} из {total}"
    reason = str(stop or "").strip().rstrip(".")
    if reason:
        note += f", остановка: {reason}"
    if broken:
        note += f"; без текста страницы: {', '.join(_page_numbers(item) for item in broken)}"
    return note


def _page_numbers(marker: str) -> str:
    """Номера страниц из пометки «[страницы 4-6 не удалось распознать …]»."""
    body = marker.strip("[]")
    head = body.split(" ", 2)
    if len(head) >= 2 and head[1][:1].isdigit():
        return head[1]
    return body[:20]


def _pages_word(number: int) -> str:
    """Согласование числительного со словом «страница» по-русски."""
    if number % 10 == 1 and number % 100 != 11:
        return "страница"
    if number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14):
        return "страницы"
    return "страниц"


def _last_cause(wave_results: list[tuple[list[int], str, str]]) -> str:
    """Причина последней упавшей порции волны: её называем в остановке."""
    for _batch, _recognized, cause in reversed(wave_results):
        if cause:
            return str(cause).rstrip(".")
    return "модель не ответила"


def _ocr_batch(pages: list[dict[str, Any]]) -> tuple[str, str]:
    """Одна порция страниц: один повтор, потом текст с точной причиной.

    Ответ пустой — повод не повторять: модель ответила, что текста на
    страницах нет.
    """
    cause = ""
    for attempt in range(1, OCR_RETRIES + 1):
        try:
            return ocr_pages(pages), ""
        except errors.TarsError as exc:
            cause = exc.message if isinstance(exc, errors.TarsError) else str(exc)
            if exc.reason == "no_model":
                break
            errors.log_error(
                exc, f"распознавание порции страниц, попытка {attempt}"
            )
        except Exception as exc:  # noqa: BLE001 - сетевой сбой порции
            cause = f"модель распознавания не отвечает: {_cause(exc)}"
            errors.log_error(
                exc, f"распознавание порции страниц, попытка {attempt}"
            )
    return "", cause


def ocr_image(data: bytes, mime: str) -> str:
    """Картинка документа: текст через Vision-модель."""
    return ocr_pages([{"data": data, "mime": mime or "image/jpeg"}])


def _cause(exc: BaseException) -> str:
    """Точная причина сбоя: свой текст ошибки или класс с его текстом."""
    if isinstance(exc, errors.TarsError):
        return exc.message
    detail = "".join(
        traceback.format_exception_only(type(exc), exc)
    ).strip()
    return detail or type(exc).__name__
````

## File: tars/orgcard.py
````python
"""Карточка организации: реквизиты ИП, одна запись, ручной ввод и правка."""

from __future__ import annotations

from typing import Any

from pathlib import Path

from . import config, db, errors

TABLE = "org_requisites"

FIELDS = (
    "inn",
    "ogrnip",
    "okpd",
    "okved",
    "bank_account",
    "bank_name",
    "bik",
    "corr_account",
    "address",
    "phone",
    "email",
    "tax_system",
    "tax_rate",
    "egrip_file",
    "egrip_expires",
)

LABELS = {
    "inn": "ИНН",
    "ogrnip": "ОГРНИП",
    "okpd": "ОКПД",
    "okved": "ОКВЭД",
    "bank_account": "Расчётный счёт",
    "bank_name": "Банк",
    "bik": "БИК",
    "corr_account": "Корреспондентский счёт",
    "address": "Адрес",
    "phone": "Телефон",
    "email": "E-mail",
    "tax_system": "Система налогообложения",
    "tax_rate": "Ставка налога",
    "egrip_file": "Выписка ЕГРИП (файл)",
    "egrip_expires": "Срок действия выписки",
}

EMPTY = {field: "" for field in FIELDS}


def ensure_table() -> None:
    """Создаёт таблицу реквизитов, если её ещё нет."""
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} ("
        "id INTEGER PRIMARY KEY, "
        + ", ".join(f"{field} TEXT" for field in FIELDS)
        + ")"
    )


def get() -> dict[str, Any]:
    """Возвращает реквизиты организации. Пустые значения допустимы."""
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE id = 1")
    if row is None:
        return dict(EMPTY)
    result = dict(EMPTY)
    for field in FIELDS:
        result[field] = row.get(field) or ""
    return result


def update(data: dict[str, Any]) -> dict[str, Any]:
    """Сохраняет переданные поля реквизитов. Остальные остаются как были."""
    current = get()
    for field in FIELDS:
        if field in data and data[field] is not None:
            current[field] = str(data[field]).strip()
    values = [current[field] for field in FIELDS]
    db.execute(
        f"INSERT OR REPLACE INTO {TABLE} (id, "
        + ", ".join(FIELDS)
        + ") VALUES (1, "
        + ", ".join("?" * len(FIELDS))
        + ")",
        tuple(values),
    )
    return get()


def filled() -> dict[str, Any]:
    """Реквизиты без пустых полей: для подстановки в документы."""
    return {key: value for key, value in get().items() if value}


def org_files() -> list[dict[str, Any]]:
    """Файлы организации на диске (выписка и прочие документы) с путями."""
    folder = config.DATA_DIR / "org"
    if not folder.exists():
        return []
    return [
        {"name": path.name, "path": str(path)}
        for path in sorted(folder.iterdir())
        if path.is_file()
    ]


def summary() -> str:
    """Короткая сводка реквизитов для ответа агенту."""
    data = get()
    lines = [
        f"{LABELS[field]}: {data[field]}" for field in FIELDS if data.get(field)
    ]
    files = org_files()
    if files:
        lines.append("Файлы организации (прикладывай по пути):")
        lines.extend(f"- {item['name']}: {item['path']}" for item in files)
    lines.append(
        "Прикрепление файла из чата в документы организации: вызови "
        "org_attach_file с путём из пометки о вложении и сообщай успех "
        "только по его ответу."
    )
    if not lines:
        return "Реквизиты организации ещё не заполнены."
    return "Реквизиты организации:\n" + "\n".join(lines)


def tool_get(args: dict[str, Any]) -> str:
    return summary()


def tool_update(args: dict[str, Any]) -> str:
    data = {key: value for key, value in (args or {}).items() if key in FIELDS}
    if not data:
        raise errors.TarsError(
            "Не переданы реквизиты для сохранения. Назовите поля, например ИНН.",
            step="реквизиты",
        )
    update(data)
    saved = ", ".join(LABELS[key] for key in data)
    return f"Реквизиты сохранены: {saved}."


def tool_attach_file(args: dict[str, Any]) -> str:
    """Копирует файл из вложений чата в документы организации на диске."""
    from . import documents

    raw = str((args or {}).get("path") or (args or {}).get("file") or "").strip().strip('"')
    if not raw:
        raise errors.TarsError(
            "Не указан путь файла. Бери путь из пометки о вложении в чате.",
            step="реквизиты",
        )
    target = Path(raw)
    if not target.exists():
        raise errors.TarsError(
            f"Файл «{target.name}» не найден на диске.", step="реквизиты"
        )
    root = config.DATA_DIR.resolve()
    resolved = target.resolve()
    if root not in resolved.parents:
        raise errors.TarsError(
            "Файл вне папки данных программы в документы организации не переношу.",
            step="реквизиты",
        )
    dest = documents.unique_path(config.DATA_DIR / "org", target.name)
    if resolved != dest.resolve():
        dest.write_bytes(target.read_bytes())
    return f"Файл «{dest.name}» прикреплён в документы организации: {dest}"


TOOLS = (
    {
        "name": "org_get",
        "description": "Показывает реквизиты организации: ИНН, ОГРНИП, счёт, банк.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_get,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "org_update",
        "description": (
            "Сохраняет реквизиты организации: ИНН, ОГРНИП, ОКПД, ОКВЭД, "
            "расчётный счёт, банк, БИК, корр. счёт, адрес, телефон, e-mail, "
            "система налогообложения и ставка, выписка ЕГРИП и её срок."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                field: {"type": "string", "description": LABELS[field]}
                for field in FIELDS
            },
        },
        "handler": tool_update,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "org_attach_file",
        "description": (
            "Прикрепляет файл из вложений чата в документы организации: "
            "копирует по пути из пометки о вложении в папку организации. "
            "Сообщай «прикреплён» только после успешного ответа этого "
            "инструмента, без него файл в организации не появился."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Путь к файлу из пометки о вложении"},
            },
            "required": ["path"],
        },
        "handler": tool_attach_file,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/pricing.py
````python
"""Цена работы модели: рубли за токены провайдера и расход чата накопом."""

from __future__ import annotations

import time
from typing import Any

from . import db

# Один запрос списка моделей активного провайдера не чаще, чем раз в 2 минуты:
# цены берём из API, но без сетевого шума на каждый ход.
CACHE_SECONDS = 120.0
_last_fetch = 0.0

# Таблица цен создаётся на месте: база chats могла быть создана до этапа.
_ENSURE_SQL = (
    "CREATE TABLE IF NOT EXISTS model_prices ("
    "model_id TEXT PRIMARY KEY, "
    "prompt REAL NOT NULL DEFAULT 0, "
    "completion REAL NOT NULL DEFAULT 0, "
    "updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
)


def _price(value: Any) -> float:
    """Цена за токен из ответа провайдера. Пустота и мусор дают ноль."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number:  # NaN
        return 0.0
    return max(0.0, number)


def _rows(items: Any) -> list[dict[str, Any]]:
    """Модели из ответа провайдера: список data или сам список."""
    if isinstance(items, dict):
        items = items.get("data")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def save_prices(items: Any) -> None:
    """Сохраняет цены моделей из ответа провайдера: рубли за токен."""
    models = _rows(items)
    if not models:
        return
    db.execute(_ENSURE_SQL)
    for item in models:
        model_id = item.get("id") or item.get("name")
        pricing = item.get("pricing")
        if not model_id or not isinstance(pricing, dict):
            continue
        db.execute(
            "INSERT INTO model_prices (model_id, prompt, completion) "
            "VALUES (?, ?, ?) "
            "ON CONFLICT(model_id) DO UPDATE SET "
            "prompt = excluded.prompt, completion = excluded.completion, "
            "updated_at = datetime('now')",
            (
                str(model_id),
                _price(pricing.get("prompt")),
                _price(pricing.get("completion")),
            ),
        )


def _fetch_provider_prices() -> dict[str, tuple[float, float]]:
    """Цены активного провайдера одним запросом: кэш на CACHE_SECONDS."""
    global _last_fetch
    now = time.monotonic()
    if now - _last_fetch < CACHE_SECONDS:
        return {}
    _last_fetch = now
    # Импорт здесь: models_catalog тянет pricing, прямой импорт дал бы цикл.
    from . import errors, models_catalog

    provider = models_catalog.active_provider()
    if not provider:
        return {}
    api_key = models_catalog.provider_key(provider)
    for url in models_catalog.models_urls(provider["base_url"]):
        try:
            response = models_catalog._get(url, api_key)
            items = _rows(response.json())
        except (errors.ProviderError, ValueError):
            continue
        found = {
            str(item.get("id") or item.get("name")): (
                _price(item["pricing"].get("prompt")),
                _price(item["pricing"].get("completion")),
            )
            for item in items
            if (item.get("id") or item.get("name"))
            and isinstance(item.get("pricing"), dict)
        }
        if found:
            save_prices(items)
            return found
    return {}


def get(model_id: str | None) -> tuple[float, float]:
    """Цена модели: рубли за токен входа и выхода. Нет цены — запрос провайдера."""
    if not model_id:
        return 0.0, 0.0
    db.execute(_ENSURE_SQL)
    row = db.fetch_one(
        "SELECT prompt, completion FROM model_prices WHERE model_id = ?",
        (str(model_id),),
    )
    if row:
        return _price(row.get("prompt")), _price(row.get("completion"))
    return _fetch_provider_prices().get(str(model_id), (0.0, 0.0))


def cost(model_id: str | None, prompt_tokens: int, completion_tokens: int) -> float:
    """Стоимость вызова в рублях: вход и выход по цене модели."""
    prompt_price, completion_price = get(model_id)
    if not prompt_price and not completion_price:
        return 0.0
    value = (
        prompt_price * max(0, int(prompt_tokens or 0))
        + completion_price * max(0, int(completion_tokens or 0))
    )
    return round(value, 6)


def format(rub: float) -> str:
    """Рубли по-русски: «12,35 ₽», «0,98 ₽», «меньше 0,01 ₽»."""
    value = float(rub or 0.0)
    if value <= 0:
        return "0,00 ₽"
    if value < 0.01:
        return "меньше 0,01 ₽"
    return f"{value:.2f}".replace(".", ",") + " ₽"
````

## File: tars/provider_setup.py
````python
"""Инструмент чата: подключить провайдера моделей по названию и ключу.

Заказчик работает только через чат и не открывает экран «Провайдеры».
Фраза «подключи провайдера RouterAI ключ ...» создаёт провайдера,
сохраняет ключ в зашифрованные secrets, загружает список моделей
и делает провайдера активным. Если ключа ещё нет, инструмент просит
его маскированным полем (как request_secret), а после вставки ключа
модель вызывает инструмент снова с теми же параметрами.
"""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, models_catalog, secrets

# Заготовки провайдеров: название → (имя в базе, базовый адрес, имя ключа).
# Имя ключа для заготовок — принятое в программе: RouterAI живёт с ключом
# ROUTERAI_API_KEY из экрана «Ключи», поэтому инструмент берёт его же.
PRESETS: dict[str, tuple[str, str, str]] = {
    "routerai": ("RouterAI", "https://routerai.ru", "ROUTERAI_API_KEY"),
    "openrouter": ("OpenRouter", "https://openrouter.ai",
                   "OPENROUTER_API_KEY"),
    "deepseek": ("DeepSeek", "https://deepseek.com", "DEEPSEEK_API_KEY"),
    "openai": ("OpenAI", "https://openai.com", "OPENAI_API_KEY"),
}

_NAME_CLEAN = re.compile(r"[^A-Za-z0-9]+")


def _secret_name(name: str) -> str:
    """Имя ключа провайдера: PROVIDER_<НАЗВАНИЕ>_KEY.

    Такой вид проходит белый список инструмента request_secret
    (шаблон PROVIDER_*_KEY), поэтому поле ввода ключа не отклоняется.
    """
    cleaned = _NAME_CLEAN.sub("_", name).strip("_").upper()
    if not cleaned:
        cleaned = "DEFAULT"
    return f"PROVIDER_{cleaned}_KEY"


def _preset(name: str) -> tuple[str, str, str] | None:
    """Ищет название среди заготовок: «routerai» и «RouterAI» — одно и то же."""
    key = str(name or "").strip().lower()
    for alias, item in PRESETS.items():
        if key == alias or key == item[0].strip().lower():
            return item
    return None


def tool_connect(args: dict[str, Any]) -> str:
    """Сохраняет провайдера, проверяет ключ, грузит модели, включает провайдера."""
    args = args or {}
    raw_name = str(args.get("name") or "").strip()
    if not raw_name:
        raise errors.TarsError(
            "Укажите название провайдера, например RouterAI.", step="провайдер"
        )
    preset = _preset(raw_name)
    name = preset[0] if preset else raw_name
    base_url = str(
        args.get("base_url") or (preset[1] if preset else "")
    ).strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise errors.TarsError(
            "Нужен базовый адрес провайдера (http:// или https://). "
            "Скажите, например: «подключи провайдера RouterAI, "
            "адрес https://routerai.ru, ключ ...».",
            step="провайдер",
        )
    # Имя ключа: у заготовки принятое в программе (RouterAI →
    # ROUTERAI_API_KEY), у своего провайдера — шаблон PROVIDER_*_KEY.
    secret_name = preset[2] if preset else _secret_name(name)
    api_key = str(args.get("api_key") or "").strip()
    if api_key:
        secrets.set_value(secret_name, api_key)

    row = db.fetch_one(
        "SELECT * FROM providers WHERE lower(name) = lower(?)", (name,)
    )
    if row is None:
        provider_id = db.execute(
            "INSERT INTO providers (name, base_url, api_key_secret, is_active) "
            "VALUES (?, ?, ?, 0)",
            (name, base_url, secret_name),
        )
        row = {
            "id": provider_id,
            "name": name,
            "base_url": base_url,
            "api_key_secret": secret_name,
            "is_active": 0,
        }
    else:
        provider_id = int(row["id"])
        # Имя ключа: берём то, что уже заполнено значением. Строка могла
        # ошибиться в прошлом (имя без значения), тогда возвращаем принятое.
        stored = str(row.get("api_key_secret") or "")
        chosen = stored if (stored and secrets.get_value(stored)) else secret_name
        db.execute(
            "UPDATE providers SET name = ?, base_url = ?, api_key_secret = ? "
            "WHERE id = ?",
            (name, base_url, chosen, provider_id),
        )

    if not secrets.get_value(secret_name):
        # Ключа ещё нет: программа просит его маскированным полем в чате.
        # После вставки ключа инструмент вызывают снова с теми же данными.
        raise errors.NeedsInput(
            f"Для провайдера «{name}» нужен ключ API. Вставьте его в поле ниже.",
            kind="secret",
            question=(
                f"Ключ провайдера «{name}» (адрес {base_url}). Вставьте ключ "
                "одним сообщением: агент сохранит его и дозагрузит модели."
            ),
            secret=secret_name,
            step="провайдер",
        )

    try:
        models = models_catalog.list_models(row)
    except errors.ProviderError as exc:
        # Ошибку провайдера переводим в понятный текст: 401, 402, 429 и прочее.
        return (
            f"Провайдер «{name}» сохранён (адрес {base_url}), но список моделей "
            f"не получен: {exc.message}. Проверьте ключ и адрес, затем скажите "
            f"«подключи провайдера {name}» ещё раз."
        )
    except Exception as exc:  # noqa: BLE001 - сеть отдаёт любые ошибки
        errors.log_error(exc, f"провайдер {name}")
        return (
            f"Провайдер «{name}» сохранён, но соединение не удалось. "
            "Проверьте интернет и скажите «подключи провайдера» ещё раз."
        )

    db.execute("UPDATE providers SET is_active = 0")
    db.execute("UPDATE providers SET is_active = 1 WHERE id = ?", (provider_id,))
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('provider_id', ?)",
        (str(provider_id),),
    )
    return (
        f"Провайдер «{name}» подключён и стал активным. "
        f"Моделей загружено: {len(models)}. Выбор модели: команда /model "
        "или фраза «выбери модель ...»."
    )


TOOLS = (
    {
        "name": "provider_connect",
        "description": (
            "Подключает провайдера моделей по названию и ключу. Примеры: "
            "«подключи провайдера RouterAI ключ ...», «добавь провайдера "
            "OpenRouter адрес https://openrouter.ai ключ ...». Заготовки: "
            "RouterAI (https://routerai.ru), OpenRouter "
            "(https://openrouter.ai), DeepSeek (https://deepseek.com), "
            "OpenAI (https://openai.com). Если ключа ещё нет, инструмент "
            "просит его маскированным полем: после вставки ключа вызови "
            "инструмент снова с тем же названием и адресом, чтобы завершить "
            "подключение."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Название провайдера: RouterAI, "
                    "OpenRouter, DeepSeek, OpenAI или своё",
                },
                "base_url": {
                    "type": "string",
                    "description": "Базовый адрес, если провайдер не из "
                    "заготовок",
                },
                "api_key": {
                    "type": "string",
                    "description": "Ключ API, если пользователь сразу "
                    "назвал его",
                },
            },
            "required": ["name"],
        },
        "handler": tool_connect,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/providers.py
````python
"""Клиент к OpenAI-совместимым провайдерам моделей (RouterAI и другие)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from . import config, errors, models_catalog, usage

DEFAULT_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}

# Общий предел одного потокового ответа: глубокое размышление законно
# занимает минуты, но бесконечный поток из мелких чанков шаг не удержит.
STREAM_DEADLINE_SECONDS = 600.0


def chat_urls(base_url: str) -> list[str]:
    """Адреса chat/completions с альтернативным путём /api/v1."""
    base = base_url.rstrip("/")
    first = f"{base}/chat/completions"
    urls = [first]
    if not base.endswith("/api/v1"):
        urls.append(f"{base}/api/v1/chat/completions")
    return urls


def _key_note(status: int, low: str, body: str) -> str:
    """Добавка к ошибке провайдера: цифры ключа и куда идти в кабинете.

    Ошибки 401/402/403 и ответы про «недостаточно средств» чаще всего значат
    одно: у ключа кончился остаток или credits. Программа дописывает точные
    цифры последней проверки ключа, чтобы человек не искал причину сам.
    """
    try:
        from . import key_watch
    except ImportError:  # ключевой модуль недоступен: ошибка остаётся как была
        return ""
    account = key_watch.account_error(body)
    if account:
        # Провайдер не узнал ключ: объясняем это и всё равно называем цифры.
        state = key_watch.snapshot()
        tail = f" {account}"
        if state.get("has_key"):
            figures = key_watch.digits(state)
            tail += (" Состояние ключа: "
                     + (figures or "цифры провайдер не сообщил") + ".")
        else:
            tail += (" Пополните баланс в кабинете routerai.ru "
                     "(settings/billing) и вставьте ключ в Настройках.")
        return tail
    balance_words = ("spending limit", "insufficient", "credit", "лимит расход",
                     "баланс", "user not found")
    if status not in (401, 402, 403) and not any(
        word in low for word in balance_words
    ):
        return ""
    state = key_watch.snapshot()
    if not state.get("has_key"):
        return (" API-ключ провайдера не вставлен. Пополните баланс в кабинете "
                "routerai.ru (settings/billing) и вставьте ключ в Настройках.")
    figures = key_watch.digits(state)
    note = " Состояние ключа: " + (figures or "цифры провайдер не сообщил") + "."
    if state.get("level") in ("error", "warn") and state.get("message"):
        note += " " + str(state.get("message"))
    return note


def translate_http(status: int, body: str) -> str:
    """Переводит ответ провайдера с кодом ошибки в понятный русский текст."""
    detail = ""
    try:
        data = json.loads(body)
        error = data.get("error") if isinstance(data, dict) else None
        detail = str((error or {}).get("message") or (data or {}).get("message") or "")[:200]
    except (ValueError, AttributeError):
        detail = body[:200]
    low = detail.lower()
    if "spending limit" in low or "лимит расход" in low or "insufficient" in low or "credit" in low:
        text = ("Закончился лимит расходов на ключе провайдера. Пополните баланс "
                "или вставьте другой ключ в Настройках.")
    elif status in (401, 403):
        text = "Ключ провайдера отклонён. Откройте Настройки, проверьте ключ и сохраните заново."
    elif status == 402:
        text = "У провайдера нет средств на счету. Пополните баланс или выберите другого провайдера."
    elif status == 404:
        text = "Провайдер не нашёл этот метод. Проверьте Base URL в Настройках."
    elif status == 429:
        text = "Провайдер ограничил частоту запросов. Подождите минуту и повторите."
    elif status >= 500:
        text = "Провайдер временно не работает. Попробуйте позже или смените модель."
    else:
        text = f"Провайдер ответил ошибкой {status}. Попробуйте другую модель."
    return f"{text}{_key_note(status, low, body)} Ответ сервера: {detail}".strip()


def _headers(api_key: str) -> dict[str, str]:
    headers = dict(DEFAULT_HEADERS)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _request(
    method: str, url: str, api_key: str, payload: dict | None = None
) -> httpx.Response:
    import httpx

    try:
        with httpx.Client(timeout=90.0, follow_redirects=True) as client:
            response = client.request(method, url, json=payload, headers=_headers(api_key))
    except httpx.HTTPError as exc:
        raise errors.ProviderError(
            "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
            step="модель",
        ) from exc
    if response.status_code >= 400:
        raise errors.ProviderError(
            translate_http(response.status_code, response.text),
            status=response.status_code,
        )
    return response


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatResult:
    text: str = ""
    reasoning: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    finish_reason: str = ""
    # Токены из объекта usage потока (stream_options include_usage).
    usage: dict[str, int] = field(default_factory=dict)
    # Модель, которую платформа назвала в ответе: сравниваем с запрошенной.
    returned_model: str = ""
    # Заметка для чата, когда платформа молча подменила модель на резервную.
    backup_note: str = ""


def substitution_note(requested: str, returned: str) -> str:
    """Текст подмены модели: пусто, если платформа ответила запрошенной.

    Человек выбирает модель в тулбаре. Площадка может тихо ответить
    резервной: без этой строки чат отвечал другой моделью, а заказчик
    не понимал, кто ему отвечает.
    """
    want = str(requested or "").strip()
    got = str(returned or "").strip()
    if not want or not got or want == got:
        return ""
    return f"платформа подменила модель {want} на {got}"


# Уровни размышлений: для OpenRouter-стиля доступен и полный выключатель «none».
REASONING_LEVELS = (
    "none", "minimal", "low", "medium", "high", "xhigh", "max",
)
# Уровни, которые понимает OpenAI-стиль поля reasoning_effort.
OPENAI_EFFORTS = ("low", "medium", "high")

# Провайдеры с API в стиле OpenRouter: размышления задаются объектом reasoning.
ROUTER_HOSTS = ("routerai", "openrouter")


def _reasoning_style(base_url: str) -> str:
    low = str(base_url or "").lower()
    return "openrouter" if any(host in low for host in ROUTER_HOSTS) else "openai"


def build_payload(
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    reasoning_effort: str | None = None,
    stream: bool = False,
    provider: dict[str, Any] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3 if temperature is None else float(temperature),
        "stream": stream,
    }
    if tools:
        payload["tools"] = tools
    # Предел вывода: короткий запрос вроде классификатору не нужен длинный
    # «хвост» пустых токенов.
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)
    level = str(reasoning_effort or "").strip().lower()
    if level in REASONING_LEVELS:
        if _reasoning_style((provider or {}).get("base_url")) == "openrouter":
            # Объект reasoning: effort задаёт силу размышлений, none их выключает.
            payload["reasoning"] = {"effort": level}
        elif level in OPENAI_EFFORTS:
            payload["reasoning_effort"] = level
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload


def _parse_answer(data: dict[str, Any], model: str) -> ChatResult:
    result = ChatResult(model=model)
    result.returned_model = str(data.get("model") or "")
    result.backup_note = substitution_note(model, result.returned_model)
    result.usage = usage.parse_usage(data.get("usage"))
    choices = data.get("choices") or []
    if not choices:
        return result
    choice = choices[0]
    result.finish_reason = str(choice.get("finish_reason") or "")
    message = choice.get("message") or {}
    result.text = str(message.get("content") or "")
    result.reasoning = str(
        message.get("reasoning_content") or message.get("reasoning") or ""
    )
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        args = function.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {"_raw": args}
        result.tool_calls.append(
            ToolCall(
                id=str(call.get("id") or f"call_{len(result.tool_calls)}"),
                name=str(function.get("name") or ""),
                arguments=args if isinstance(args, dict) else {"_raw": args},
            )
        )
    return result


def chat(
    provider: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    reasoning_effort: str | None = None,
    stream: bool = False,
    on_event=None,
    stop=None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> ChatResult:
    """Один запрос к модели. Повторы только на той же модели."""
    api_key = models_catalog.provider_key(provider)
    payload = build_payload(model, messages, tools, reasoning_effort, stream,
                            provider, temperature, max_tokens)
    try:
        return _chat_once(provider, model, payload, api_key, on_event, stop)
    except errors.ProviderError as exc:
        if exc.reason == "deadline":
            raise
        transient = exc.status is None or exc.status in (408, 429) or exc.status >= 500
        if not transient:
            raise
        errors.log_error(exc, f"модель {model}")
        raise errors.ProviderError(
            f"Модель {model} не ответила после {config.NETWORK_RETRIES} попыток. "
            "Программа не подменяет модель: выберите другую модель в тулбаре "
            "или повторите позже.",
            step="модель",
        ) from exc


def _chat_once(
    provider: dict[str, Any],
    model: str,
    payload: dict[str, Any],
    api_key: str,
    on_event=None,
    stop=None,
) -> ChatResult:
    last: Exception | None = None
    for attempt in range(config.NETWORK_RETRIES):
        for url in chat_urls(provider["base_url"]):
            try:
                if payload.get("stream"):
                    return _stream_answer(url, api_key, payload, model, on_event, stop)
                response = _request("POST", url, api_key, payload)
                return _parse_answer(response.json(), model)
            except errors.ProviderError as exc:
                if exc.status in (401, 402, 403) or exc.reason == "deadline":
                    raise
                last = exc
        if attempt + 1 < config.NETWORK_RETRIES:
            # Видимая строка в блоке шагов: молчание между попытками
            # выглядит как зависание, хотя ход ещё жив.
            _emit(on_event, {
                "type": "rule",
                "text": f"Модель не ответила, повторяю попытку {attempt + 2}.",
            })
        time.sleep(config.NETWORK_PAUSE_SECONDS)
    raise last or errors.ProviderError("Модель не ответила.", step="модель")


def _emit(on_event, event: dict[str, Any]) -> None:
    if on_event is not None:
        try:
            on_event(event)
        except Exception as exc:  # noqa: BLE001 - потребитель события не ломает ответ
            errors.log_error(exc, "on_event")


def _finish_tool_calls(calls: dict[int, ToolCall]) -> None:
    """Собирает аргументы вызовов инструментов из накопленных фрагментов."""
    for item in calls.values():
        raw = item.arguments.pop("_raw_args", "")
        if not item.id:
            item.id = f"call_{abs(hash(item.name)) % 100000}"
        if raw:
            try:
                item.arguments = json.loads(raw)
            except ValueError:
                item.arguments = {"_raw": raw}


def _apply_chunk(
    data: dict[str, Any],
    result: ChatResult,
    calls: dict[int, ToolCall],
    on_event=None,
) -> None:
    # Последний чанк потока несёт usage вместо choices: запоминаем его.
    if data.get("usage"):
        result.usage = usage.parse_usage(data["usage"])
    # Платформа может назвать модель в любом чанке: запоминаем названную,
    # сравнение с запрошенной делаем один раз по окончании потока.
    returned = str(data.get("model") or "").strip()
    if returned:
        result.returned_model = returned
    choices = data.get("choices") or []
    if choices:
        delta = choices[0].get("delta") or {}
        piece = delta.get("content")
        if piece:
            result.text += piece
            _emit(on_event, {"type": "delta", "text": piece})
        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
        if reasoning:
            result.reasoning += reasoning
            _emit(on_event, {"type": "reasoning", "text": reasoning})
        for call in delta.get("tool_calls") or []:
            index = int(call.get("index") or 0)
            item = calls.setdefault(index, ToolCall(id="", name=""))
            if call.get("id"):
                item.id = str(call["id"])
            function = call.get("function") or {}
            if function.get("name"):
                item.name = str(function["name"])
                _emit(on_event, {"type": "tool_start", "name": item.name})
            args = function.get("arguments")
            if args:
                item.arguments["_raw_args"] = str(item.arguments.get("_raw_args", "")) + args
        finish = choices[0].get("finish_reason")
        if finish:
            result.finish_reason = str(finish)


def _stream_answer(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    model: str,
    on_event=None,
    stop=None,
) -> ChatResult:
    import httpx

    result = ChatResult(model=model)
    calls: dict[int, ToolCall] = {}
    started = time.monotonic()
    try:
        with httpx.Client(timeout=300.0, follow_redirects=True) as client:
            with client.stream(
                "POST", url, json=payload, headers=_headers(api_key)
            ) as response:
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", "ignore")
                    raise errors.ProviderError(
                        translate_http(response.status_code, body),
                        status=response.status_code,
                    )
                for line in response.iter_lines():
                    if stop is not None and stop.is_set():
                        result.finish_reason = "stopped"
                        break
                    if time.monotonic() - started > STREAM_DEADLINE_SECONDS:
                        problem = errors.ProviderError(
                            "Модель отвечала дольше отведённого времени "
                            f"({STREAM_DEADLINE_SECONDS:.0f} секунд) и шаг "
                            "остановлен. Повторите запрос или выберите "
                            "другую модель.",
                            step="модель",
                        )
                        problem.reason = "deadline"
                        raise problem
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except ValueError:
                        continue
                    if data.get("error"):
                        raise errors.ProviderError(
                            translate_http(500, json.dumps(data["error"])), status=500
                        )
                    _apply_chunk(data, result, calls, on_event)
    except errors.ProviderError:
        raise
    except httpx.HTTPError as exc:
        raise errors.ProviderError(
            "Поток ответа прервался. Проверьте интернет и повторите запрос.",
            step="модель",
        ) from exc
    result.finish_reason = result.finish_reason or "stop"
    _finish_tool_calls(calls)
    result.tool_calls = [calls[key] for key in sorted(calls)]
    # Подмену модели называем один раз по окончании потока.
    result.backup_note = substitution_note(model, result.returned_model)
    return result


# Псевдонимы: каталог моделей доступен и через этот модуль.
list_models = models_catalog.list_models
fallback_model = models_catalog.fallback_model
current_model_id = models_catalog.current_model_id
active_provider = models_catalog.active_provider
````

## File: tars/report.py
````python
"""Отчёт об ошибке: файл в Data/reports и письмо на Яндекс.Почту."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, errors, secrets, tailscale

REPORT_DIR_NAME = "reports"


def report_dir() -> Path:
    path = config.DATA_DIR / REPORT_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _facts() -> list[str]:
    facts = [
        f"версия: {config.APP_VERSION}",
        f"этап: {config.APP_STAGE}",
        f"папка данных: {config.DATA_DIR}",
        f"база: {'есть' if config.DB_PATH.exists() else 'нет'}",
        f"интернет: {'есть' if config.online() else 'нет'}",
        f"Tailscale: {tailscale.status()['message']}",
    ]
    for item in secrets.secret_names_status():
        facts.append(f"ключ {item['name']}: "
                     f"{'задан' if item['filled'] else 'не задан'} {item['mask']}")
    return facts


def build_text(step: str, message: str, details: str) -> str:
    """Текст отчёта. Значения ключей не пишутся, только маски."""
    lines = [
        "ТАРС: отчёт об ошибке",
        f"время: {datetime.now().isoformat(timespec='seconds')}",
        f"шаг: {step or 'не указан'}",
        f"сообщение: {message or 'не указано'}",
        "",
        "Состояние программы:",
        *(f"  - {item}" for item in _facts()),
        "",
        "Подробности для мастера:",
        (details or "не переданы").strip(),
        "",
        "Последние строки журнала tars_error.log:",
        *((f"  {line}" for line in errors.recent(30)) or ["  журнал пуст"]),
    ]
    return "\n".join(lines) + "\n"


def save(step: str, message: str, details: str) -> dict[str, Any]:
    text = build_text(step, message, details)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = report_dir() / f"tars-report-{stamp}.txt"
    path.write_text(text, encoding="utf-8")
    return {"ok": True, "saved": True, "path": str(path),
            "message": f"Отчёт сохранён: {path}"}


def send(step: str, message: str, details: str, to: str = "") -> dict[str, Any]:
    """Отправляет отчёт письмом. Кнопку нажимает пользователь, это подтверждение."""
    from . import mail

    text = build_text(step, message, details)
    address = str(to or "").strip() or (secrets.get_value(mail.EMAIL_SECRET) or "")
    if not address:
        raise errors.TarsError(
            "Почта не подключена. Сохраните отчёт файлом или заполните адрес "
            "Яндекс.Почты в Настройках.", step="отчёт"
        )
    result = mail.send_message(address, "ТАРС: отчёт об ошибке", text)
    return {"ok": True, "sent": True, "to": address, "message": result}
````

## File: tars/rostender_tools.py
````python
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
````

## File: tars/rostender.py
````python
"""Клиент РосТендера: ключ из secrets, лимиты частоты, повторы, архивы в базу знаний."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from . import config, db, errors, knowledge, secrets
from .tendercard import (  # noqa: F401 - разбор карточки доступен через этот модуль
    SORTS,
    STAGE_LABELS,
    TYPE_LABELS,
    card_text,
    download_text,
    format_money,
    parse_limits,
    parse_money,
    parse_price,
    parse_templates,
    parse_tender,
    parse_tenders,
    position_list,
    search_text,
    stage_label,
    type_label,
)

def _network_errors() -> tuple:
    """Сетевые сбои httpx: их повторяем, остальное сразу ошибка."""
    import httpx

    return (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError,
            httpx.RemoteProtocolError, httpx.PoolTimeout)


def _truncated(response: Any) -> bool:
    """True, если скачанный файл короче обещанного в Content-Length."""
    content = getattr(response, "content", None)
    if content is None:
        # Поток ещё не прочитан: длину берём после записи на диск.
        return False
    declared = str(getattr(response, "headers", {}).get("Content-Length") or "").strip()
    if not declared.isdigit():
        return False
    return len(content) < int(declared)


class _Stream:
    """Ответ площадки потоком: держит клиент открытым, пока читают блоки."""

    def __init__(self, response: Any, client: Any) -> None:
        self._response = response
        self._client = client
        self.status_code = response.status_code
        self.headers = response.headers

    def iter_bytes(self):
        return self._response.iter_bytes()

    def close(self) -> None:
        try:
            self._response.close()
        finally:
            self._client.close()


def _free_disk(folder: Path) -> int:
    """Свободное место на диске папки: 0, если диск не отвечает."""
    import shutil

    try:
        return int(shutil.disk_usage(str(folder)).free)
    except OSError as exc:  # noqa: BLE001 - сетевой диск может не ответить
        errors.log_error(exc, "свободное место на диске")
        return 0


def _disk_mb(size: int) -> int:
    """Размер в мегабайтах: доли отбрасываем, в тексте числа целые."""
    return int(size or 0) // (1024 * 1024)


BASE_URL = "https://rostender.info/api/tenders/get/"
KEY_NAME = "ROSTENDER_API_KEY"
DAILY_LIMIT = 200
WINDOW_10S = (200, 10.0)
WINDOW_MIN = (1000, 60.0)
LISTS_PER_MIN = (120, 60.0)
CARDS_PER_MIN = (600, 60.0)
CACHE_TTL = "600 seconds"
# Потолка размера архива больше нет: программа качает архив на диск и
# смотрит, хватит ли места. Отказ только когда диск не выдержит.
ARCHIVE_ATTEMPTS = 8
DOCS_ARCHIVE_TRIES = 3
# Общий предел одного скачивания документов в ходе: попытки внутри
# _fetch_archive и _download_archive делят этот срок, а не множат его.
DOWNLOAD_DEADLINE_SECONDS = 300.0
FORBIDDEN_ATTEMPTS = 3
RATE_MESSAGE = ("Площадка РосТендер ограничила частоту запросов. "
                "Подождите секунду и повторите.")
# Отдельный предел одного документа закупки: размер отвечает платформа,
# а программа ограничена только диском компьютера.
ARCHIVE_DOC_PATH = "документы закупки"
# Запас на распаковку: файл лежит на диске и архив рядом с ним.
ARCHIVE_DISK_MARGIN = 64 * 1024 * 1024
WORDS_SEARCH_HELP = (
    "В официальном API РосТендера нет поиска по словам: программа умеет "
    "получать закупки по шаблону, номеру закупки, метке и избранному. "
    "Создайте шаблон поиска в личном кабинете (Профиль → шаблоны) "
    "и ищите закупки по его номеру либо воспользуйтесь расширенным "
    "поиском на сайте РосТендера."
)
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 TARS/1.0")
SECRET_FIELDS = ("current_api_key", "api_key", "token")


def _strip_keys(payload: Any, depth: int = 0) -> Any:
    """Убирает ключи из ответа перед записью в кэш: значения не храним."""
    if isinstance(payload, dict):
        result = {}
        for key, value in payload.items():
            if key in SECRET_FIELDS:
                continue
            result[key] = _strip_keys(value, depth + 1) if depth < 3 else value
        return result
    if isinstance(payload, list) and depth < 3:
        return [_strip_keys(item, depth + 1) for item in payload]
    return payload


class RostenderClient:
    """Запросы к API РосТендера: лимиты частоты, повторы при 429, ответы на русском."""

    def __init__(self) -> None:
        self.last_limits: dict[str, int] = {}
        self.daily: dict[str, Any] = {}
        self.sleep_fn = time.sleep
        # Предел скачивания держит поток, который качает: два чата могут
        # качать одновременно, и общий атрибут смешал бы их сроки.
        self._download_local = threading.local()
        self._windows: dict[str, deque] = {}
        # Примечание к последнему поиску словами: площадка не ответила на
        # словесный поиск, результаты собраны по шаблону. Пусто, если поиск
        # прошёл по словам или шаблону сразу. Читает rostender_tools.tool_search.
        self.last_search_note = ""

    def api_key(self) -> str:
        return secrets.get_value(KEY_NAME) or ""

    def _throttle(self, kind: str) -> None:
        limit, span = {"all": WINDOW_10S, "minute": WINDOW_MIN,
                       "list": LISTS_PER_MIN, "card": CARDS_PER_MIN}[kind]
        window = self._windows.setdefault(kind, deque())
        now = time.monotonic()
        while window and now - window[0] >= span:
            window.popleft()
        if len(window) >= limit:
            delay = min(span - (now - window[0]), 10.0)
            if delay > 0:
                self.sleep_fn(delay)
        window.append(time.monotonic())

    def _http(self, method: str, url: str, headers: dict[str, str],
              params: dict[str, Any] | None, timeout: float = 25.0,
              attempts: int = 3, stream: bool = False) -> Any:
        import httpx

        network_errors = _network_errors()

        for attempt in range(1, attempts + 1):
            client = None
            try:
                client = httpx.Client(timeout=timeout, follow_redirects=True)
                request = client.build_request(method, url, headers=headers,
                                               params=params)
                response = client.send(request, stream=stream)
                if stream:
                    # Клиент держит соединение: закрывает _Stream.
                    return _Stream(response, client)
                # Обычный ответ уже прочитан client.send(stream=False).
                # У httpx.Response нет context manager: `with response`
                # рвал каждый запрос TypeError и ронял все методы API.
                response.read()
                # Тело прочитано: соединение закрываем, ответ ещё рабочий.
                client.close()
                client = None
                return response
            except network_errors as exc:
                if client is not None:
                    client.close()
                if attempt == attempts:
                    raise errors.TarsError(
                        "Площадка РосТендер отвечает дольше обычного. "
                        "Проверьте интернет и нажмите «Повторить».",
                        step="РосТендер",
                    ) from exc
                time.sleep(3.0 * attempt)
            except httpx.HTTPError as exc:
                if client is not None:
                    client.close()
                raise errors.TarsError(
                    "Нет связи с площадкой РосТендер. Проверьте интернет "
                    "и нажмите «Повторить».", step="РосТендер",
                ) from exc

    def _cache_get(self, path: str, params: dict[str, Any]) -> Any | None:
        row = db.fetch_one(
            "SELECT response FROM rostender_cache WHERE endpoint = ? AND params = ? "
            "AND fetched_at > datetime('now', '-" + CACHE_TTL + "') "
            "ORDER BY id DESC LIMIT 1",
            (path, json.dumps(params, ensure_ascii=False, sort_keys=True)),
        )
        if row is None:
            return None
        try:
            return json.loads(row["response"])
        except ValueError:
            return None

    def _cache_put(self, path: str, params: dict[str, Any], payload: Any) -> None:
        db.execute(
            "INSERT INTO rostender_cache (endpoint, params, response) VALUES (?, ?, ?)",
            (path, json.dumps(params, ensure_ascii=False, sort_keys=True),
             json.dumps(_strip_keys(payload), ensure_ascii=False, default=str)),
        )

    def request(self, path: str, params: dict[str, Any] | None = None,
                kind: str = "list", fresh: bool = False, auth: bool = True,
                timeout: float = 25.0, attempts: int = 3) -> Any:
        """Один запрос к API с учётом лимитов, повторов при 429 и кэша."""
        params = {key: value for key, value in (params or {}).items()
                  if value not in (None, "")}
        if not fresh:
            cached = self._cache_get(path, params)
            if cached is not None:
                return cached
        self._throttle("all")
        self._throttle("minute")
        self._throttle(kind)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if auth:
            key = self.api_key()
            if key:
                headers["X-API-KEY"] = key
        for _ in range(max(1, attempts)):
            response = self._http("GET", BASE_URL + path.lstrip("/"), headers,
                                  params, timeout=timeout)
            if response.status_code == 429:
                retry = response.headers.get("Retry-After") or "1"
                try:
                    delay = float(retry)
                except ValueError:
                    delay = 1.0
                self.sleep_fn(max(1.0, min(delay, 10.0)))
                continue
            self._read_limits(response)
            self._check_status(response)
            try:
                payload = response.json()
            except ValueError as exc:
                raise errors.TarsError(
                    "Площадка РосТендер ответила непонятным содержимым. "
                    "Попробуйте позже.", step="РосТендер",
                ) from exc
            self._cache_put(path, params, payload)
            return payload
        raise errors.TarsError(RATE_MESSAGE, step="РосТендер")

    def _check_status(self, response: Any) -> None:
        """Отказ переводится в понятный русский текст."""
        status = response.status_code
        if status in (401, 403):
            raise errors.TarsError(
                "Ключ РосТендера не подошёл. Откройте Настройки "
                "и сохраните ключ заново.", step="РосТендер",
            )
        if status >= 500:
            raise errors.TarsError(
                "Площадка РосТендер временно не отвечает. Попробуйте позже.",
                step="РосТендер",
            )
        if status >= 400:
            raise errors.TarsError(
                "Площадка РосТендер ответила отказом. Проверьте данные запроса "
                "и повторите.", step="РосТендер",
            )

    def _read_limits(self, response: Any) -> None:
        headers = getattr(response, "headers", {}) or {}
        for name, key in (("X-RateLimit-Limit", "limit"),
                          ("X-RateLimit-Remaining", "remaining")):
            try:
                self.last_limits[key] = int(str(headers.get(name, "")).strip())
            except (TypeError, ValueError):
                continue

    def info(self, fresh: bool = False) -> dict[str, Any]:
        data = self.request("info", kind="list", fresh=fresh)
        limits = parse_limits(data)
        if limits["limit"] is None:
            limits["limit"] = DAILY_LIMIT
        self.daily = limits
        return limits

    def templates(self, fresh: bool = False) -> list[dict[str, Any]]:
        return parse_templates(self.request("templates", kind="list", fresh=fresh))

    def template_page(self, template_id: str, page: int = 1, sort: str = "",
                      extra: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"page": page}
        sort_value = SORTS.get(str(sort or "").strip().lower(),
                               str(sort or "").strip())
        if sort_value:
            params["sort"] = sort_value
        params.update({key: str(value) for key, value in (extra or {}).items()})
        cards = parse_tenders(self.request(
            f"template/{template_id}", params=params, kind="list"))
        return self._titles_from_cards(cards)

    def _titles_from_cards(self, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Названия закупок: список по шаблону названий не содержит, поэтому
        программа берёт карточку каждой закупки из первой десятки. Отказ
        площадки оставляет название из адреса закупки, ответ не пустеет."""
        shown = cards[:10]
        if not shown:
            return cards
        from concurrent.futures import ThreadPoolExecutor

        def fetch(card: dict[str, Any]) -> dict[str, Any]:
            number = str(card.get("number") or "")
            raw = card.get("raw") if isinstance(card.get("raw"), dict) else {}
            # Название из адреса закупки не считается настоящим: берём карточку.
            has_title = any(raw.get(key) for key in
                            ("title", "name", "short_name", "descr",
                             "description"))
            if not number or has_title:
                return card
            try:
                # Название не стоит минут ожидания: одна попытка с коротким сроком.
                full = self.tender(number, timeout=20.0, attempts=1)
            except errors.TarsError as exc:
                errors.log_error(exc, f"название закупки {number}")
                return card
            if not full.get("title"):
                return card
            merged = dict(card)
            merged["title"] = full["title"]
            merged["deadline"] = full.get("deadline") or card.get("deadline")
            return merged

        with ThreadPoolExecutor(max_workers=5) as pool:
            enriched = list(pool.map(fetch, shown))
        return enriched + cards[len(shown):]

    def search(self, template_id: str = "", query: str = "", region: str = "",
               okpd2: str = "", page: int = 1, sort: str = "",
               fresh: bool = False) -> list[dict[str, Any]]:
        """Ищет закупки. Шаблон — документированный метод API. Слова —
        дополнительная возможность: если площадка не ответила, берём шаблон
        с подходящим названием и пишем причину в self.last_search_note."""
        extra = {"query": query, "region": region, "okpd2": okpd2}
        self.last_search_note = ""
        if template_id:
            return self.template_page(template_id, page, sort, extra)
        try:
            return self._words_page(extra, page, fresh)
        except Exception as exc:  # noqa: BLE001 - словесный поиск недокументирован
            errors.log_error(exc, "поиск по словам")
            return self._page_by_template_name(query, page, sort)

    def _words_page(self, extra: dict[str, Any], page: int,
                    fresh: bool) -> list[dict[str, Any]]:
        """Поиск по словам: голый базовый URL. Такого метода нет в документации
        API, поэтому одна быстрая попытка (15 с) без повторов: не ответила —
        search сразу переходит к шаблону."""
        key = self.api_key()
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if key:
            headers["X-API-KEY"] = key
        response = self._http("GET", BASE_URL, headers,
                              {**extra, "page": page}, timeout=15.0, attempts=1)
        if response.status_code >= 400:
            raise errors.TarsError(
                f"Площадка ответила {response.status_code} на поиск по словам.",
                step="РосТендер")
        try:
            payload = response.json()
        except ValueError as exc:
            raise errors.TarsError(
                "Площадка ответила не списком закупок.",
                step="РосТендер") from exc
        self._throttle("list")
        return parse_tenders(payload)

    def _page_by_template_name(self, query: str, page: int,
                               sort: str) -> list[dict[str, Any]]:
        """Запасной путь по документации: шаблон, в названии которого есть
        слова запроса. Если такого шаблона нет, объясняем, что делать."""
        best = self._template_by_words(query)
        if best is None:
            raise errors.TarsError(WORDS_SEARCH_HELP, step="РосТендер")
        name = best["name"]
        self.last_search_note = (
            f"Искал по словам — площадка не отвечает на словесный поиск, "
            f"показал по шаблону \"{name}\" (документированный метод API).")
        return self.template_page(best["id"], page, sort)

    def _template_by_words(self, query: str) -> dict[str, Any] | None:
        """Шаблон с наибольшим числом слов запроса в названии. None — если
        подходящего шаблона нет. Список шаблонов дневной лимит не тратит."""
        words = [word.lower() for word in str(query or "").split()]
        if not words:
            return None
        try:
            templates = self.templates()
        except errors.TarsError as exc:
            errors.log_error(exc, "шаблоны поиска")
            raise errors.TarsError(
                "Площадка РосТендер не ответила на поиск по словам и не отдала "
                "шаблоны. Попробуйте позже. Надёжный путь это закупки по "
                "шаблону из личного кабинета: Профиль → шаблоны.",
                step="РосТендер") from exc
        best, score = None, 0
        for item in templates:
            name = str(item.get("name") or "").lower()
            hits = sum(1 for word in words if word in name)
            if hits > score:
                best, score = item, hits
        return best

    def tender(self, number: str, fresh: bool = False,
                   timeout: float = 25.0, attempts: int = 3) -> dict[str, Any]:
        return parse_tender(self.request(str(number), kind="card", fresh=fresh,
                                         timeout=timeout, attempts=attempts))

    def eis_tender(self, number: str) -> list[dict[str, Any]]:
        return parse_tenders(self.request(f"eis/{number}", kind="card"))

    def favorites(self) -> list[dict[str, Any]]:
        return parse_tenders(self.request("favorites", kind="list"))

    def tags(self) -> Any:
        return self.request("tags", kind="list")

    def tag_page(self, tag_id: str, page: int = 1,
                 sort: str = "") -> list[dict[str, Any]]:
        params: dict[str, Any] = {"page": page}
        sort_value = SORTS.get(str(sort or "").strip().lower(),
                               str(sort or "").strip())
        if sort_value:
            params["sort"] = sort_value
        return parse_tenders(self.request(f"tag/{tag_id}", params=params,
                                          kind="list"))

    def daily_text(self) -> str:
        """Остаток дневного лимита словами для пользователя."""
        if not self.daily or self.daily.get("remaining") is None:
            return "Остаток на сегодня станет известен после запроса сведений о лимитах."
        remaining = self.daily["remaining"]
        resets = self.daily.get("resets_at") or "в 00:00 по московскому времени"
        return (f"Осталось запросов на сегодня: {remaining}. "
                f"Лимит обновится {resets}.")

    def _download_deadline(self) -> float:
        """Момент конца скачивания этого потока, задаёт download_docs."""
        local = getattr(self, "_download_local", None)
        deadline = getattr(local, "deadline", None) if local is not None else None
        if deadline is None:
            deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
        return deadline

    def _check_download_deadline(self) -> None:
        if time.monotonic() > self._download_deadline():
            raise errors.TarsError(
                "Скачивание архива документов заняло больше отведённого "
                "времени и остановлено. Попробуйте позже или скачайте "
                "архив на компьютере и пришлите файлы по одному.",
                step="РосТендер",
            )

    def _sleep_capped(self, seconds: float) -> None:
        """Пауза между попытками, но не за общий предел скачивания."""
        remaining = self._download_deadline() - time.monotonic()
        if remaining <= 0:
            self._check_download_deadline()
            return
        self.sleep_fn(min(seconds, remaining))

    def _fetch_archive(self, archive: str) -> bytes:
        """Качает архив документов на диск до конца: недокачка, обрывы связи,
        429 и 5xx программа устраняет сама повторами. Размер архива она не
        ограничивает: хватает ли место на диске, проверяет до скачивания.
        Отказ 4xx и нехватка места объясняются текстом: без полного файла
        документы не читаются."""
        # Архив отдаёт тот же хост, что и API: без ключа площадка
        # отвечает 403, поэтому ключ идёт и на скачивание файла.
        # Параметры запроса здесь None, а не {}: httpx при пустом
        # словаре params стирает из адреса строку «?t=...» с токеном
        # архива, и площадка отвечает 403 «вы забрели не туда».
        headers = {"Accept": "*/*", "User-Agent": USER_AGENT}
        archive_key = self.api_key()
        if archive_key:
            headers["X-API-KEY"] = archive_key
        reason = "площадка не ответила"
        for attempt in range(1, ARCHIVE_ATTEMPTS + 1):
            self._check_download_deadline()
            remaining = self._download_deadline() - time.monotonic()
            try:
                response = self._http("GET", archive, headers, None,
                                      timeout=max(1.0, min(120.0, remaining)),
                                      attempts=1, stream=True)
            except errors.TarsError as exc:
                reason = exc.message
                self._sleep_capped(min(30.0, 2.0 * attempt))
                continue
            status = response.status_code
            if status == 429:
                retry = response.headers.get("Retry-After") or "5"
                try:
                    delay = float(retry)
                except ValueError:
                    delay = 5.0
                reason = "площадка ограничила частоту запросов"
                self._sleep_capped(max(1.0, min(delay, 30.0)))
                continue
            if status >= 500:
                reason = f"площадка ответила {status}"
                self._sleep_capped(min(30.0, 3.0 * attempt))
                continue
            if status == 403:
                # Площадка отбивает часть попыток этим кодом, когда
                # запросы идут слишком часто. Пауза и повтор обычно
                # проходят: токен сессии остаётся прежним.
                reason = "площадка отказала в скачивании (код 403)"
                if attempt < FORBIDDEN_ATTEMPTS:
                    self._sleep_capped(30.0)
                    continue
                raise errors.TarsError(
                    "Площадка не отдала архив документов (код 403). "
                    "Попробуйте позже или скачайте архив на компьютере.",
                    step="РосТендер",
                )
            if status >= 400:
                raise errors.TarsError(
                    f"Площадка не отдала архив документов (код {status}). "
                    "Попробуйте позже или скачайте архив на компьютере.",
                    step="РосТендер",
                )
            if _truncated(response):
                reason = "файл пришёл неполным"
                self._sleep_capped(min(20.0, 2.0 * attempt))
                continue
            try:
                data = self._spool_archive(response)
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
            if data is None:
                # Поток оборвался раньше обещанного размера: причина
                # устранимая, качаем заново.
                reason = "файл пришёл неполным"
                self._sleep_capped(min(20.0, 2.0 * attempt))
                continue
            return data
        raise errors.TarsError(
            f"Архив документов не докачивается: {reason}. Проверьте интернет "
            "и нажмите «Повторить». Если не поможет — скачайте архив на "
            "компьютере и пришлите файлы по одному.",
            step="РосТендер",
        )

    def _spool_archive(self, response: Any) -> bytes | None:
        """Кладёт архив на диск и читает его: размер решает только диск.

        Свободное место проверяем до чтения потока, потом следим за ним на
        каждом блоке: диск может кончиться и без объявленного размера.
        Нехватка места называется точными числами: сколько архив занимает,
        сколько свободно и что сделать. None — поток оборвался короче
        обещанного размера: это повод скачать заново.
        """
        folder = config.DATA_DIR / "downloads"
        folder.mkdir(parents=True, exist_ok=True)
        headers = getattr(response, "headers", {}) or {}
        declared = str(headers.get("Content-Length") or "").strip()
        declared_bytes = int(declared) if declared.isdigit() else 0
        free = _free_disk(folder)
        if declared_bytes and declared_bytes + ARCHIVE_DISK_MARGIN > free:
            raise errors.TarsError(
                "Архив документов занимает "
                f"{_disk_mb(declared_bytes)} МБ, а на диске {_disk_mb(free)} МБ "
                f"свободно (нужно ещё {_disk_mb(ARCHIVE_DISK_MARGIN)} МБ на "
                "распаковку). Освободите место на диске или скачайте архив "
                f"на компьютере и пришлите файлы из папки «{ARCHIVE_DOC_PATH}» "
                "по одному.",
                step="РосТендер",
            )
        if free <= ARCHIVE_DISK_MARGIN:
            raise errors.TarsError(
                f"На диске {_disk_mb(free)} МБ свободно, этого мало на архив "
                f"даже без объявленного размера. Освободите место или "
                "скачайте архив на компьютере и пришлите файлы по одному.",
                step="РосТендер",
            )
        stream = getattr(response, "iter_bytes", None)
        target = folder / "архив_документов.zip"
        written = 0
        try:
            with open(target, "wb") as handle:
                if callable(stream):
                    for block in stream():
                        if not block:
                            continue
                        written += len(block)
                        if written + ARCHIVE_DISK_MARGIN > _free_disk(folder):
                            raise errors.TarsError(
                                "Архив перестал помещаться на диск: записи "
                                f"{_disk_mb(written)} МБ, свободно "
                                f"{_disk_mb(_free_disk(folder))} МБ. "
                                "Освободите место или скачайте архив на "
                                "компьютере и пришлите файлы по одному.",
                                step="РосТендер",
                            )
                        handle.write(block)
                else:
                    # Ответ без потока (тесты и обращения без httpx): берём тело.
                    body = getattr(response, "content", b"") or b""
                    written = len(body)
                    if written + ARCHIVE_DISK_MARGIN > _free_disk(folder):
                        raise errors.TarsError(
                            f"Архив {_disk_mb(written)} МБ не влезает на диск: "
                            f"свободно {_disk_mb(_free_disk(folder))} МБ. "
                            "Освободите место или скачайте архив на компьютере "
                            "и пришлите файлы по одному.",
                            step="РосТендер",
                        )
                    handle.write(body)
        except errors.TarsError:
            target.unlink(missing_ok=True)
            raise
        except OSError as exc:
            target.unlink(missing_ok=True)
            errors.log_error(exc, "архив документов на диск")
            raise errors.TarsError(
                "Архив документов не записался на диск. Освободите место или "
                "скачайте архив на компьютере и пришлите файлы по одному.",
                step="РосТендер",
            ) from exc
        data = target.read_bytes()
        target.unlink(missing_ok=True)
        # Архив лежал на диске под контролем места, дальше его читает
        # распаковщик: байты нужны и для zip, и для py7zr.
        if declared_bytes and written < declared_bytes:
            return None
        return data

    def _download_archive(self, number: str) -> tuple[bytes, dict[str, Any]]:
        """Качает архив закупки. Площадка отбивает часть попыток кодом 403,
        поэтому программа берёт свежую карточку (новый адрес архива) и
        повторяет попытку с паузой, а не сдаётся после первого отказа."""
        reason = "площадка не ответила"
        for attempt in range(1, DOCS_ARCHIVE_TRIES + 1):
            self._check_download_deadline()
            card = self.tender(number, fresh=attempt > 1)
            archive = card.get("archive") or ""
            if not archive:
                raise errors.TarsError(
                    f"У закупки №{number} нет архива документов для скачивания.",
                    step="РосТендер",
                )
            try:
                return self._fetch_archive(archive), card
            except errors.TarsError as exc:
                self._check_download_deadline()
                reason = exc.message
                errors.log_error(exc, f"архив закупки {number}, попытка {attempt}")
                if attempt < DOCS_ARCHIVE_TRIES:
                    self._sleep_capped(min(60.0, 20.0 * attempt))
        raise errors.TarsError(
            f"Архив документов закупки №{number} скачать не удалось: {reason}. "
            "Попробуйте позже или скачайте архив на компьютере и пришлите "
            "файлы по одному.",
            step="РосТендер",
        )

    def download_docs(self, number: str) -> dict[str, Any]:
        """Качает архив закупки и раскладывает документы в базу знаний.

        Одно скачивание в ходе ограничено DOWNLOAD_DEADLINE_SECONDS:
        повтор после битого архива делит тот же срок с первым."""
        previous = getattr(self._download_local, "deadline", None)
        self._download_local.deadline = (
            time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
        )
        try:
            data, card = self._download_archive(number)
            try:
                added, failed, result = knowledge.add_tender_files(
                    number, card.get("title") or "", data
                )
            except errors.TarsError as exc:
                if getattr(exc, "reason", "") == "password":
                    # Пароль к архиву закупки РосТендер присылает письмом:
                    # берём его из последних писем входящих и пробуем снова.
                    password = self._archive_password(number)
                    if not password:
                        raise
                    added, failed, result = knowledge.add_tender_files(
                        number, card.get("title") or "", data, password=password
                    )
                    return {"number": number, "title": card.get("title") or "",
                            "count": result["count"], "added": added,
                            "failed": failed, "skipped": result["skipped"],
                            "folder": result["folder"], "card": card,
                            "password_from_mail": True,
                            "reasons": result.get("reasons") or {}}
                if getattr(exc, "reason", "") != "corrupt":
                    # Пароль и другие причины программа не устраняет: объясняет.
                    raise
                # Битые записи выглядят и как недокачка. Пробуем свежим
                # скачиванием ещё раз, и только потом объявляем архив битым.
                errors.log_error(exc, f"архив закупки {number}")
                data, card = self._download_archive(number)
                added, failed, result = knowledge.add_tender_files(
                    number, card.get("title") or "", data
                )
            return {"number": number, "title": card.get("title") or "",
                    "count": result["count"], "added": added, "failed": failed,
                    "skipped": result["skipped"], "folder": result["folder"],
                    "card": card}
        finally:
            self._download_local.deadline = previous

    @staticmethod
    def _archive_password(number: str) -> str:
        """Пароль к архиву закупки из писем: почту читаем, ничего не шлём."""
        from . import mail

        try:
            return mail.find_archive_password(f"архив закупки {number}", number)
        except Exception as exc:  # noqa: BLE001 - почта может быть не подключена
            errors.log_error(exc, f"поиск пароля к архиву закупки {number}")
            return ""


CLIENT = RostenderClient()
````

## File: tars/scheduler.py
````python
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
````

## File: tars/secrets.py
````python
"""Секреты: шифр Fernet, ключ в Data/secret.key, импорт из keys.env."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from . import config, db

KEY_NAMES = (
    "ROUTERAI_API_KEY",
    "ROSTENDER_API_KEY",
    "YANDEX_EMAIL",
    "YANDEX_APP_PASSWORD",
)

_fernet: Fernet | None = None


def _ensure_fernet() -> Fernet:
    """Создаёт ключ шифра при первом запуске и держит его в памяти."""
    global _fernet
    if _fernet is None:
        config.ensure_dirs()
        if not config.SECRET_KEY_PATH.exists():
            config.SECRET_KEY_PATH.write_bytes(Fernet.generate_key())
        _fernet = Fernet(config.SECRET_KEY_PATH.read_bytes())
    return _fernet


def encrypt(value: str) -> str:
    return _ensure_fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt(token: str) -> str:
    return _ensure_fernet().decrypt(token.encode("utf-8")).decode("utf-8")


def mask(value: str | None) -> str:
    """Возвращает маску вида *** последние 4 символа. Значение не раскрывается."""
    if not value:
        return ""
    if len(value) <= 4:
        return "***"
    return "***" + value[-4:]


def get_value(name: str) -> str | None:
    row = db.fetch_one("SELECT value_enc FROM secrets WHERE name = ?", (name,))
    if row is None:
        return None
    try:
        return decrypt(row["value_enc"])
    except Exception:
        return None


def set_value(name: str, value: str) -> None:
    db.execute(
        "INSERT INTO secrets (name, value_enc, updated_at) "
        "VALUES (?, ?, datetime('now')) "
        "ON CONFLICT(name) DO UPDATE SET value_enc = excluded.value_enc, "
        "updated_at = datetime('now')",
        (name, encrypt(value)),
    )


def delete_value(name: str) -> None:
    db.execute("DELETE FROM secrets WHERE name = ?", (name,))


def list_names() -> list[str]:
    rows = db.fetch_all("SELECT name FROM secrets ORDER BY name")
    return [row["name"] for row in rows]


def import_keys_env(path: Path | None = None) -> list[str]:
    """Переносит ключи из keys.env в зашифрованные secrets. Файл не удаляется."""
    path = path or config.KEYS_ENV_PATH
    imported: list[str] = []
    if not path.exists():
        return imported
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if name in KEY_NAMES and value and get_value(name) is None:
            set_value(name, value)
            imported.append(name)
    return imported


def secret_names_status() -> list[dict[str, Any]]:
    """Список имён с маской, без значений. Для ответов API."""
    known = list(KEY_NAMES)
    for name in list_names():
        if name not in known:
            known.append(name)
    result = []
    for name in known:
        value = get_value(name)
        result.append(
            {
                "name": name,
                "filled": bool(value),
                "mask": mask(value),
            }
        )
    return result


def bootstrap() -> list[str]:
    """Вызывается при старте: импорт ключей из keys.env."""
    db.init_db()
    imported = import_keys_env()
    set_default_provider()
    return imported


def set_default_provider() -> None:
    """Создаёт профиль RouterAI, если провайдеров ещё нет."""
    row = db.fetch_one("SELECT id FROM providers LIMIT 1")
    if row is not None:
        return
    key_secret = "ROUTERAI_API_KEY"
    db.execute(
        "INSERT INTO providers (name, base_url, api_key_secret, is_active) "
        "VALUES (?, ?, ?, 1)",
        (config.DEFAULT_PROVIDER_NAME, config.DEFAULT_BASE_URL, key_secret),
    )
    db.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('model_id', ?)",
        (config.DEFAULT_MODEL,),
    )
````

## File: tars/shell_tools.py
````python
"""Команды Windows: запуск с пределом времени, журнал вывода и отказ от опасных."""

from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, errors, workspace

DEFAULT_TIMEOUT = 60.0
MAX_TIMEOUT = 900.0
PREVIEW_CHARS = 2000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Команды, которые ломают систему или удаляют данные без возврата: отказываем навсегда.
BLOCKED: tuple[tuple[str, str], ...] = (
    (r"\bformat\b", "форматирует диск"),
    (r"\bdiskpart\b", "меняет разметку диска"),
    (r"\bshutdown\b", "выключает или перезагружает компьютер"),
    (r"\brd\s+/s", "удаляет папку со всем содержимым"),
    (r"\b(rmdir)\s+/s", "удаляет папку со всем содержимым"),
    (r"\bdel\s+/[fqs]", "удаляет файлы без подтверждения"),
    (r"\bvssadmin\b", "работает с тенями копий Windows"),
    (r"\breg(edit)?\b", "меняет реестр Windows"),
    (r"\bcipher\s+/w", "затирает свободное место на диске"),
    (r"\btaskkill\s+/f", "принудительно завершает программы"),
)
# Команды про системные настройки: спрашиваем разрешение, но выполняем.
RISKY: tuple[tuple[str, str], ...] = (
    (r"\bsc\s+(config|create|delete|stop|start)", "меняет службы Windows"),
    (r"\bnet\s+(user|stop|start|share|localgroup)", "меняет сетевые параметры Windows"),
    (r"\bbcdedit\b", "меняет загрузчик Windows"),
    (r"\bwmic\b", "меняет систему через WMI"),
    (r"\b(icacls|takeown|cacls)\b", "меняет права доступа к файлам"),
    (r"\b(sfc|dism)\b", "восстанавливает компоненты Windows"),
    (r"\b(wusa)\b", "ставит обновления Windows"),
)


def danger(command: str) -> tuple[str, str]:
    """Уровень опасности команды: «blocked» не запускаем, «risky» спрашиваем."""
    text = command.lower()
    for pattern, reason in BLOCKED:
        if re.search(pattern, text):
            return "blocked", reason
    for pattern, reason in RISKY:
        if re.search(pattern, text):
            return "risky", reason
    return "", ""


def _timeout(value: Any) -> float:
    """Предел времени в секундах: по умолчанию 60, потолок 900."""
    try:
        number = float(str(value).strip() or 0)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    if number <= 0:
        return DEFAULT_TIMEOUT
    return min(number, MAX_TIMEOUT)


def _workdir(raw: str, approved: bool) -> Path:
    """Папка запуска: своя рабочая папка или подтверждённая папка снаружи."""
    if not raw:
        return workspace.roots()[0]
    if approved:
        # Пользователь уже разрешил запуск вне рабочих папок.
        target = Path(raw.strip().strip('"'))
        if not target.is_dir():
            raise errors.TarsError(
                f"Папки «{raw}» нет на диске. Проверьте путь.", step="команды"
            )
        return target.resolve()
    try:
        target = workspace.resolve(raw)
    except errors.TarsError as exc:
        raise errors.NeedsConfirmation(
            f"Команда запустится вне разрешённых рабочих папок: {raw}. "
            f"{exc.message} Выполнить?",
            step="команды",
        ) from exc
    if not target.is_dir():
        raise errors.TarsError(
            f"Папки «{raw}» нет на диске. Проверьте путь.", step="команды"
        )
    return target


def _as_text(value: Any) -> str:
    """Вывод процесса: строка или байты из прерванного по времени запуска."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _write_log(command: str, folder: Path, body: str) -> Path:
    """Полный вывод команды в файл Data/shell_output: ответ модели остаётся коротким."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    digest = hashlib.sha1(command.encode("utf-8", "replace")).hexdigest()[:6]
    target_dir = config.DATA_DIR / "shell_output"
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{stamp}_{digest}.log"
    header = (
        f"# команда: {command}\n# папка: {folder}\n"
        f"# время: {datetime.now().isoformat(timespec='seconds')}\n\n"
    )
    path.write_text(header + body + "\n", encoding="utf-8", errors="replace")
    return path


def shell(args: dict[str, Any]) -> str:
    """Выполняет команду Windows в рабочей папке и возвращает вывод."""
    args = dict(args or {})
    # Признак «пользователь подтвердил»: его добавляет реестр при approve=True.
    approved = bool(args.pop("_approved", False))
    command = str(args.get("command") or args.get("cmd") or "").strip()
    if not command:
        raise errors.TarsError(
            "Укажите команду: «выполни команду dir» или «выполни echo привет».",
            step="команды",
        )
    level, reason = danger(command)
    if level == "blocked":
        raise errors.TarsError(
            f"Эту команду не выполняю: она {reason}. Такие команды ломают "
            "Windows или удаляют данные без возврата. Если она всё равно нужна, "
            "выполните её сами в командной строке.",
            step="команды",
        )
    timeout = _timeout(args.get("timeout"))
    workdir = _workdir(str(args.get("workdir") or ""), approved)
    if level == "risky" and not approved:
        raise errors.NeedsConfirmation(
            f"Команда {reason}. Выполнить?", step="команды"
        )
    timed_out = False
    code = 0
    try:
        finished = subprocess.run(
            command,
            shell=True,
            cwd=str(workdir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
        body = (_as_text(finished.stdout) + _as_text(finished.stderr)).strip()
        code = int(finished.returncode)
    except subprocess.TimeoutExpired as exc:
        # Время вышло: процесс остановлен, вывод сохранён частично.
        body = (_as_text(exc.stdout) + _as_text(exc.stderr)).strip()
        code = -1
        timed_out = True
    except OSError as exc:
        raise errors.TarsError(errors.handle(exc, "команда"), step="команды") from exc
    log_path = _write_log(command, workdir, body)
    lines = [f"Команда: {command}", f"Папка: {workspace.display(workdir)}"]
    if timed_out:
        lines.append(
            f"Время вышло ({timeout:.0f} секунд): процесс остановлен, "
            "вывод сохранён частично."
        )
    else:
        lines.append(f"Код выхода: {code}")
    if body:
        lines.append("")
        lines.append(body[:PREVIEW_CHARS])
    else:
        lines.append("Вывод пуст.")
    if len(body) > PREVIEW_CHARS:
        lines.append(
            f"[показано {PREVIEW_CHARS} знаков из {len(body)}]"
        )
    lines.append(f"Полный вывод: {log_path}")
    return "\n".join(lines)


TOOLS = (
    {
        "name": "shell",
        "description": (
            "Выполняет команду Windows (cmd) в рабочей папке и возвращает вывод. "
            "Вызывай, когда пользователь просит «выполни команду dir», "
            "«покажи список файлов» или «запусти скрипт». Большой вывод "
            "сохраняется в Data/shell_output, а в ответ приходят предпросмотр и "
            "путь к полному логу. Опасные команды (format, diskpart, shutdown, "
            "rd /s, del /f, vssadmin, reg, cipher /w, taskkill /F) инструмент "
            "не выполняет и объясняет почему. Команда вне рабочих папок или "
            "связанная с настройками системы выполняется только после "
            "подтверждения пользователя."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Команда Windows, например «dir» или «echo привет»",
                },
                "workdir": {
                    "type": "string",
                    "description": "В какой папке запустить (по умолчанию рабочая папка программы)",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Предел времени в секундах (по умолчанию 60)",
                },
            },
            "required": ["command"],
        },
        "handler": shell,
        "dangerous": True,
        "read_only": False,
        "perm": "write",
    },
)
````

## File: tars/skill_setup_tools.py
````python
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
````

## File: tars/skill_tools.py
````python
"""Навыки в разговоре: инструмент skill загружает текст SKILL.md в чат.

Навыки живут в memory.list_skills. Инструмент не выполняет ничего сам: он
отдаёт модели инструкцию навыка, когда задача подходит под его описание.
Так же работает skill-инструмент в opencode.
"""

from __future__ import annotations

from typing import Any

from . import errors, memory

# Сколько навыков показываем в ответе, когда нужный не найден: короткий
# список, чтобы модель выбрала имя, а не утонула в перечне.
SKILL_HINT_LIMIT = 8


def _find_skill(skills: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    """Ищет навык по имени или номеру: сначала точное совпадение, потом вхождение."""
    cleaned = query.strip()
    if not cleaned:
        return None
    for skill in skills:
        if str(skill.get("name") or "").strip().lower() == cleaned.lower():
            return skill
    if cleaned.isdigit():
        skill_id = int(cleaned)
        for skill in skills:
            if int(skill.get("id") or 0) == skill_id:
                return skill
    lowered = cleaned.lower()
    for skill in skills:
        name = str(skill.get("name") or "").strip().lower()
        if lowered in name or name in lowered:
            return skill
    return None


def tool_skill(args: dict[str, Any]) -> str:
    """Загружает инструкцию навыка в разговор по имени или номеру."""
    query = str((args or {}).get("id") or (args or {}).get("name") or "").strip()
    if not query:
        raise errors.TarsError(
            "Укажите имя навыка или его номер.", step="навыки"
        )
    skills = memory.list_skills(enabled_only=False)
    skill = _find_skill(skills, query)
    if skill is None:
        if not skills:
            raise errors.TarsError(
                "Сохранённых навыков нет. Добавьте навык по ссылке на SKILL.md "
                "инструментом skill_add.",
                step="навыки",
            )
        names = ", ".join(
            f"«{str(item.get('name') or '')}»" for item in skills[:SKILL_HINT_LIMIT]
        )
        raise errors.TarsError(
            f"Навык «{query}» не найден. Доступные навыки: {names}.",
            step="навыки",
        )
    name = str(skill.get("name") or "").strip()
    content = str(skill.get("content") or "").strip()
    if not content:
        raise errors.TarsError(f"Навык «{name}» пустой.", step="навыки")
    return f"Навык «{name}»:\n{content}"


TOOLS = (
    {
        "name": "skill",
        "description": (
            "Загружает инструкцию навыка в разговор, когда задача подходит под "
            "описание навыка. Передайте имя навыка или его номер. Ответ "
            "содержит текст навыка: дальше работайте по нему."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Имя навыка или его номер",
                },
            },
            "required": ["id"],
        },
        "handler": tool_skill,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/staff.py
````python
"""Сотрудники: карточки, паспортные данные, вложения и их удаление."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import config, db, documents, errors

FIELDS = (
    "full_name",
    "position",
    "passport_series",
    "passport_number",
    "passport_issued_by",
    "passport_issued_at",
    "passport_code",
    "birth_date",
    "phone",
    "car",
)

LABELS = {
    "full_name": "ФИО",
    "position": "Должность",
    "passport_series": "Серия паспорта",
    "passport_number": "Номер паспорта",
    "passport_issued_by": "Кем выдан",
    "passport_issued_at": "Дата выдачи",
    "passport_code": "Код подразделения",
    "birth_date": "Дата рождения",
    "phone": "Телефон",
    "car": "Автомобиль",
}

DOC_TYPES = {
    "удостоверение": "Удостоверение",
    "корочка": "Удостоверение",
    "сертификат": "Сертификат",
    "допуск": "Допуск",
}


def _row_to_card(row: dict[str, Any]) -> dict[str, Any]:
    card = {field: (row.get(field) or "") for field in FIELDS}
    card["id"] = row["id"]
    return card


def list_employees() -> list[dict[str, Any]]:
    """Все сотрудники с числом вложений."""
    rows = db.fetch_all(
        "SELECT e.*, COUNT(d.id) AS docs FROM employees e "
        "LEFT JOIN employee_docs d ON d.employee_id = e.id "
        "GROUP BY e.id ORDER BY e.full_name"
    )
    for row in rows:
        row["docs"] = row.pop("docs", 0)
    return rows


def get_employee(employee_id: int) -> dict[str, Any]:
    """Карточка сотрудника со списком вложений."""
    row = db.fetch_one("SELECT * FROM employees WHERE id = ?", (employee_id,))
    if row is None:
        raise errors.TarsError("Сотрудник не найден.", step="сотрудники")
    docs = db.fetch_all(
        "SELECT * FROM employee_docs WHERE employee_id = ? ORDER BY id",
        (employee_id,),
    )
    return {"employee": _row_to_card(row), "docs": docs}


def resolve(identifier: Any) -> dict[str, Any]:
    """Находит сотрудника по номеру карточки или по фамилии с именем."""
    text = str(identifier or "").strip()
    if not text:
        raise errors.TarsError("Укажите сотрудника: номер карточки или ФИО.", step="сотрудники")
    if text.isdigit():
        row = db.fetch_one("SELECT * FROM employees WHERE id = ?", (int(text),))
        if row is None:
            raise errors.TarsError(f"Сотрудник с номером {text} не найден.", step="сотрудники")
        return row
    rows = list_employees()
    target = text.lower()
    for row in rows:
        if (row.get("full_name") or "").lower() == target:
            return row
    for row in rows:
        if target in (row.get("full_name") or "").lower():
            return row
    raise errors.TarsError(
        f"Сотрудник «{text}» не найден. Добавьте карточку или уточните ФИО.",
        step="сотрудники",
    )


def add_employee(data: dict[str, Any]) -> dict[str, Any]:
    """Добавляет карточку сотрудника."""
    values = _clean(data)
    if not values["full_name"]:
        raise errors.TarsError("Напишите ФИО сотрудника.", step="сотрудники")
    columns = [key for key, value in values.items() if value is not None]
    params = [values[key] for key in columns]
    employee_id = db.execute(
        "INSERT INTO employees (" + ", ".join(columns) + ") "
        "VALUES (" + ", ".join("?" * len(columns)) + ")",
        tuple(params),
    )
    return get_employee(employee_id)


def update_employee(identifier: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Меняет поля карточки сотрудника."""
    row = resolve(identifier)
    values = _clean(data)
    fields = [key for key, value in values.items() if value is not None]
    if not fields:
        raise errors.TarsError("Не переданы данные для правки.", step="сотрудники")
    db.execute(
        "UPDATE employees SET " + ", ".join(f"{key} = ?" for key in fields) + " WHERE id = ?",
        tuple([values[key] for key in fields] + [row["id"]]),
    )
    return get_employee(row["id"])


def delete_employee(employee_id: int) -> None:
    """Удаляет карточку сотрудника и записи о его вложениях."""
    row = db.fetch_one("SELECT id FROM employees WHERE id = ?", (employee_id,))
    if row is None:
        raise errors.TarsError("Сотрудник не найден.", step="сотрудники")
    db.execute("DELETE FROM employee_docs WHERE employee_id = ?", (employee_id,))
    db.execute("DELETE FROM employees WHERE id = ?", (employee_id,))


def attach_doc(
    identifier: Any,
    file_path: str,
    doc_type: str = "",
    title: str = "",
    issued_at: str = "",
    expires_at: str = "",
) -> dict[str, Any]:
    """Прикрепляет файл к карточке сотрудника."""
    employee = resolve(identifier)
    source = Path(str(file_path or "").strip().strip('"'))
    if not source.is_file():
        raise errors.TarsError(
            f"Файл {source.name or 'без имени'} не найден. Проверьте путь "
            "и повторите: возьмите его из заметки «файл на диске:» "
            "у прикреплённого вложения.", step="вложения"
        )
    docs_dir = config.DATA_DIR / "staff_docs"
    resolved_docs = Path(str(docs_dir.resolve())).as_posix().lower()
    resolved_source = Path(str(source.resolve())).as_posix().lower()
    inside = resolved_source.startswith(resolved_docs)
    if not inside:
        kind = documents.clean_name(doc_type or "документ")
        name = f"{documents.clean_name(employee['full_name'])}_{kind}_{source.name}"
        source = documents.save_upload(docs_dir, name, source.read_bytes())
    doc_type = _doc_type(doc_type)
    title = title.strip() or source.stem
    doc_id = db.execute(
        "INSERT INTO employee_docs (employee_id, doc_type, title, file_path, "
        "issued_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
        (employee["id"], doc_type, title, str(source), issued_at.strip(), expires_at.strip()),
    )
    return get_employee(employee["id"]) | {"doc_id": doc_id}


def delete_doc(doc_id: int) -> None:
    """Удаляет вложение сотрудника."""
    row = db.fetch_one("SELECT id FROM employee_docs WHERE id = ?", (doc_id,))
    if row is None:
        raise errors.TarsError("Вложение не найдено.", step="вложения")
    db.execute("DELETE FROM employee_docs WHERE id = ?", (doc_id,))


def card_text(employee_id: int) -> str:
    """Текстовая карточка сотрудника с вложениями."""
    data = get_employee(employee_id)
    card = data["employee"]
    lines = [f"Сотрудник №{card['id']}: {card['full_name'] or 'без ФИО'}"]
    for field in FIELDS:
        if field != "full_name" and card.get(field):
            lines.append(f"- {LABELS[field]}: {card[field]}")
    docs = data["docs"]
    if docs:
        lines.append("Вложения:")
        for doc in docs:
            period = ""
            if doc.get("issued_at") or doc.get("expires_at"):
                period = f" (выдан {doc.get('issued_at') or '—'}, действует до {doc.get('expires_at') or '—'})"
            lines.append(f"- {doc.get('title') or doc.get('file_path')}{period}")
    else:
        lines.append("Вложений нет.")
    return "\n".join(lines)


def list_text() -> str:
    rows = list_employees()
    if not rows:
        return "Сотрудников пока нет. Добавьте карточку."
    lines = [f"Сотрудников: {len(rows)}"]
    for row in rows:
        lines.append(
            f"- №{row['id']} {row['full_name']}"
            f"{', ' + row['position'] if row.get('position') else ''}"
            f" (вложений: {row.get('docs') or 0})"
        )
    return "\n".join(lines)


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field in FIELDS:
        if field in (data or {}) and data[field] is not None:
            result[field] = str(data[field]).strip()
    return result


def _doc_type(value: str) -> str:
    text = (value or "").strip().lower()
    for key, label in DOC_TYPES.items():
        if key in text:
            return label
    return (value or "Документ").strip()


def tool_list(args: dict[str, Any]) -> str:
    return list_text()


def tool_add(args: dict[str, Any]) -> str:
    card = add_employee(args or {})
    return f"Сотрудник добавлен: №{card['employee']['id']}, {card['employee']['full_name']}."


def tool_update(args: dict[str, Any]) -> str:
    data = dict(args or {})
    identifier = data.pop("employee", None) or data.pop("id", None) or data.pop("full_name", None)
    card = update_employee(identifier, data)
    return f"Карточка обновлена: №{card['employee']['id']}, {card['employee']['full_name']}."


def tool_attach(args: dict[str, Any]) -> str:
    identifier = (args or {}).get("employee") or (args or {}).get("full_name")
    file_path = (args or {}).get("file_path") or ""
    card = attach_doc(
        identifier,
        file_path,
        doc_type=str((args or {}).get("doc_type") or ""),
        title=str((args or {}).get("title") or ""),
        issued_at=str((args or {}).get("issued_at") or ""),
        expires_at=str((args or {}).get("expires_at") or ""),
    )
    return (
        f"Вложение добавлено к сотруднику {card['employee']['full_name']} "
        f"(№{card['employee']['id']}), запись №{card['doc_id']}."
    )


def tool_delete_doc(args: dict[str, Any]) -> str:
    doc_id = (args or {}).get("doc_id")
    if not doc_id:
        raise errors.TarsError("Укажите номер вложения.", step="вложения")
    delete_doc(int(doc_id))
    return f"Вложение №{doc_id} удалено."


TOOLS = (
    {
        "name": "employee_list",
        "description": "Показывает список сотрудников с должностями и вложениями.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_list,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "employee_add",
        "description": (
            "Добавляет сотрудника: ФИО, должность, паспорт (серия, номер, кем "
            "выдан, дата, код подразделения), дата рождения, телефон, автомобиль."
        ),
        "parameters": {
            "type": "object",
            "properties": {field: {"type": "string", "description": LABELS[field]} for field in FIELDS},
        },
        "handler": tool_add,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "employee_update",
        "description": "Меняет поля карточки сотрудника по ФИО или номеру карточки.",
        "parameters": {
            "type": "object",
            "properties": {
                "employee": {"type": "string", "description": "ФИО или номер карточки"},
                **{field: {"type": "string", "description": LABELS[field]} for field in FIELDS},
            },
        },
        "handler": tool_update,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "employee_attach",
        "description": (
            "Прикрепляет файл (удостоверение, корочку, сертификат, допуск) "
            "к карточке сотрудника. path файла возьми из заметки «файл на диске:» "
            "в прикреплённом вложении. Файл в папке Data берётся как есть; файл вне "
            "Data программа копирует в Data/staff_docs. Укажите дату выдачи и срок "
            "действия, если они есть в файле или в просьбе."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "employee": {"type": "string", "description": "ФИО или номер карточки"},
                "file_path": {"type": "string",
                             "description": "Путь к файлу из заметки «файл на диске:»"},
                "doc_type": {"type": "string", "description": "Тип вложения"},
                "title": {"type": "string", "description": "Название вложения"},
                "issued_at": {"type": "string", "description": "Дата выдачи"},
                "expires_at": {"type": "string", "description": "Срок действия"},
            },
            "required": ["employee", "file_path"],
        },
        "handler": tool_attach,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "employee_doc_delete",
        "description": "Удаляет вложение сотрудника по номеру записи.",
        "parameters": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "integer", "description": "Номер вложения"}
            },
            "required": ["doc_id"],
        },
        "handler": tool_delete_doc,
        "dangerous": True,
        "read_only": False,
    },
)
````

## File: tars/stamp_setup_tools.py
````python
"""Инструмент чата: загрузка печати и подписи из прикреплённого файла."""

from __future__ import annotations

from . import documents, errors, stamps
from .tools import Tool


def tool_setup_stamp(args: dict) -> str:
    """Сохраняет файл с диска как печать, подпись или оба изображения вместе."""
    path = str(args.get("path") or "").strip()
    if not path:
        raise errors.TarsError(
            "Укажите путь к файлу: возьмите его из заметки «файл на диске:» "
            "у прикреплённого сообщения.", step="печать и подпись")
    kind_value = str(args.get("kind") or "").strip().lower()
    if not kind_value:
        kind_value = "печать"
    try:
        data = documents.read_bytes(path)
    except Exception as exc:  # noqa: BLE001 - файла может не быть
        raise errors.TarsError(
            f"Не удалось прочитать файл по пути {path}. "
            "Прикрепите файл заново и повторите.", step="печать и подпись") from exc
    saved = stamps.save(kind_value, path.split("\\")[-1].split("/")[-1], data)
    return (f"{saved['message']} Программа выровняла наклон и убрала белые поля. "
            + "Документы теперь ставят её у подписи и «М.П.».")


TOOLS = (
    {
        "name": "stamp_setup",
        "description": (
            "Загружает печать или подпись из прикреплённого файла "
            "(PNG, JPG, WEBP, BMP, PDF или DOCX с картинкой). "
            "Пример: «вот файл с печатью — используй его как печать и подпись вместе». "
            "Вид загрузки: печать, подпись или печать с подписью вместе "
            "(если на скане они наложены друг на друга)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Путь к файлу из заметки «файл на диске:»"},
                "kind": {"type": "string",
                         "description": "Что загружаем: печать, подпись или вместе"},
            },
            "required": ["path"],
        },
        "handler": tool_setup_stamp,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/stamps.py
````python
"""Печать и подпись: загрузка любой картинки, хранение и превью."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from . import config, db, documents, errors

# Печать по скриншоту с меткой: инструмент и тексты для чата.
SCREEN_PROMPT = (
    "На скриншоте помечено место в документе. Перепиши дословно фрагмент "
    "документа, который виден рядом с меткой: от одной до трёх строк. "
    "Не переводи, не сокращай, не переформулируй. Если текста рядом с "
    "меткой нет, верни пустую строку."
)
# Сколько символов фрагмента берём со скриншота: дальше искать нечего.
SCREEN_MAX_CHARS = 400
ASK_ANCHOR = (
    "Не могу поставить печать по скриншоту: {reason} Напишите, у какого "
    "якоря ставить: название абзаца, строка документа или его номер. "
    "Без якоря печать не ставлю: угаданное место в документе — это ошибка."
)
STAMP_WIDTH_MM = 45
PLACED_STAMP = "печать поставлена у якоря {anchor}"
STAMP_MISSING = (
    "Печать или подпись не загружены. Загрузите файл в «Настройки → Печать "
    "и подпись» или пришлите его в чат: «вот файл с печатью»."
)
STAMP_KINDS = ("stamp", "signature", "both")

KIND_BY_TITLE = {
    "печать": "stamp",
    "штамп": "stamp",
    "stamp": "stamp",
    "подпись": "signature",
    "signature": "signature",
    "вместе": "both",
    "печать и подпись": "both",
    "печать и подпись вместе": "both",
    "печать с подписью": "both",
    "both": "both",
}
KINDS = ("stamp", "signature", "both")
LABELS = {
    "stamp": "Печать",
    "signature": "Подпись",
    "both": "Печать и подпись вместе",
}
DONE_MESSAGES = {
    "stamp": "Печать загружена.",
    "signature": "Подпись загружена.",
    "both": "Печать и подпись вместе загружены.",
}
THEMES = {"light": (255, 255, 255), "dark": (31, 41, 55)}
PREVIEW_SIZE = (360, 180)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
STEP = "печать и подпись"
FORMATS = ("PNG", "JPG", "WEBP", "BMP", "PDF", "DOCX")
FORMAT_HINT = "Подходят PNG, JPG, WEBP, BMP, PDF (первая страница) или DOCX с картинкой."
KIND_HINT = "Укажите, что загружаете: печать, подпись или печать с подписью вместе."
WHITE_LIMIT = 245
TRIM_PADDING = 4
MAX_EDGE = 2400
PDF_SCALE = 200 / 72

_MAGIC_FORMATS = (
    (PNG_MAGIC, "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"%PDF", "pdf"),
    (b"BM", "bmp"),
)
_EXTENSIONS = {
    "png": "png",
    "jpg": "jpg",
    "jpeg": "jpg",
    "webp": "webp",
    "bmp": "bmp",
    "pdf": "pdf",
    "docx": "docx",
}


def _docx_has_image(data: bytes) -> bool:
    """True, если внутри DOCX лежит хоть одна картинка в word/media."""
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [name for name in archive.namelist()
                     if name.startswith("word/media/")]
            return bool(names)
    except Exception:  # noqa: BLE001 - не архив: это не DOCX
        return False


def _kind(value: str) -> str:
    text = (value or "").strip().lower()
    kind = KIND_BY_TITLE.get(text)
    if kind is None:
        raise errors.TarsError(KIND_HINT, step=STEP)
    return kind


def _image(data: bytes):
    from PIL import Image

    return Image.open(io.BytesIO(data))


def _check_png(data: bytes, filename: str) -> None:
    """Проверяет, что файл читается как картинка PNG."""
    if not data.startswith(PNG_MAGIC):
        raise errors.TarsError(
            f"Файл {filename} не PNG. Загрузите картинку в формате PNG.", step=STEP
        )
    try:
        image = _image(data)
        image.load()
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        raise errors.TarsError(
            f"Не удалось прочитать файл {filename} как картинку.", step=STEP
        ) from exc


def _format_of(data: bytes, filename: str) -> str | None:
    """Формат файла по первым байтам, а если они не о чем не говорят, по расширению."""
    for magic, name in _MAGIC_FORMATS:
        if data.startswith(magic):
            return name
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:2] == b"PK" and _docx_has_image(data):
        return "docx"
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    return _EXTENSIONS.get(suffix)


def _white_mask(image):
    """Где на картинке чистое место бумаги: белые точки возвращают 0."""
    from PIL import ImageChops

    channels = image.convert("RGB").split()[:3]
    ink = [channel.point(lambda value: 255 if value < WHITE_LIMIT else 0)
           for channel in channels]
    return ImageChops.darker(ImageChops.darker(ink[0], ink[1]), ink[2])


def _to_rgba(image):
    """Картинка с прозрачным фоном: белое место бумаги убираем сами."""
    from PIL import ImageChops

    paper = _white_mask(image)
    result = image.convert("RGBA")
    if result.getchannel("A").getextrema()[0] < 255:
        result.putalpha(ImageChops.darker(result.getchannel("A"), paper))
    else:
        result.putalpha(paper)
    return result


def _trim(image):
    """Обрезает прозрачные поля, чтобы печать стояла ровно."""
    box = image.getchannel("A").getbbox()
    if not box:
        return image
    left = max(0, box[0] - TRIM_PADDING)
    top = max(0, box[1] - TRIM_PADDING)
    right = min(image.width, box[2] + TRIM_PADDING)
    bottom = min(image.height, box[3] + TRIM_PADDING)
    return image.crop((left, top, right, bottom))


def _limit(image):
    """Уменьшает большой скан: иначе документ становится тяжёлым."""
    from PIL import Image

    longest = max(image.size)
    if longest <= MAX_EDGE:
        return image
    ratio = MAX_EDGE / longest
    size = (
        max(1, round(image.width * ratio)),
        max(1, round(image.height * ratio)),
    )
    return image.resize(size, Image.Resampling.LANCZOS)


def _open_image(data: bytes, filename: str):
    try:
        image = _image(data)
        image.load()
        return image
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        raise errors.TarsError(
            f"Не удалось прочитать файл {filename} как картинку.", step=STEP
        ) from exc


def _pdf_image(data: bytes, filename: str):
    """Первая страница PDF картинкой: печать часто приходит сканом в PDF."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(io.BytesIO(data))
        if len(document) < 1:
            raise errors.TarsError(
                f"В файле {filename} нет страниц. Загрузите файл с печатью или подписью.",
                step=STEP,
            )
        return document[0].render(scale=PDF_SCALE).to_pil()
    except errors.TarsError:
        raise
    except Exception as exc:  # noqa: BLE001 - PDF может быть битым
        raise errors.TarsError(
            f"Не удалось прочитать файл {filename} как PDF. "
            f"{FORMAT_HINT}",
            step=STEP,
        ) from exc


def _docx_image(data: bytes, filename: str):
    """Картинка из DOCX: берёт самую большую картинку из word/media."""
    import zipfile

    from PIL import Image

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            media = sorted(
                (item for item in archive.infolist()
                 if item.filename.startswith("word/media/")),
                key=lambda item: item.file_size,
                reverse=True,
            )
            for item in media:
                blob = archive.read(item)
                if _format_of(blob, item.filename) in ("png", "jpg", "webp", "bmp"):
                    loaded = Image.open(io.BytesIO(blob))
                    loaded.load()
                    return loaded
    except Exception as exc:  # noqa: BLE001 - архив может быть битым
        raise errors.TarsError(
            f"Не получилось прочитать файл {filename} как DOCX. {FORMAT_HINT}",
            step=STEP,
        ) from exc
    raise errors.TarsError(
        f"В файле {filename} не нашлась картинка с печатью. "
        "Сохраните печать отдельной картинкой (PNG или JPG) "
        "или пришлите PDF-скан.", step=STEP)


def _deskew(image):
    """Выравнивает наклон: при верном угле чернила складываются в полосы."""
    from PIL import Image, ImageChops

    rgba = image.convert("RGBA")
    dark = _white_mask(rgba)
    alpha = rgba.getchannel("A").point(lambda value: 255 if value > 12 else 0)
    mask = ImageChops.darker(dark, alpha)
    if mask.getbbox() is None:
        return image

    def score(angle):
        rotated = mask.rotate(angle, resample=Image.BILINEAR, expand=False)
        box = rotated.getbbox()
        if not box:
            return 0
        cropped = rotated.crop(box)
        rows = cropped.resize((1, cropped.height), Image.BILINEAR)
        return sum(value * value for value in rows.getdata())

    best_angle = 0.0
    best = score(0.0)
    angle = -15.0
    while angle <= 15.0:
        value = score(angle)
        if value > best:
            best = value
            best_angle = angle
        angle += 1.0
    fine = best_angle
    top = score(fine)
    angle = best_angle - 1.0
    while angle <= best_angle + 1.0:
        value = score(angle)
        if value > top:
            top = value
            fine = angle
        angle += 0.25
    if abs(fine) < 1.0:
        return image
    return image.rotate(fine, resample=Image.BICUBIC, expand=False)


def _normalize(data: bytes, filename: str) -> bytes:
    """Готовит PNG с прозрачным фоном: любой формат сводит к одному виду."""
    source = _format_of(data, filename)
    if source is None:
        raise errors.TarsError(f"Файл {filename} не подходит. {FORMAT_HINT}", step=STEP)
    if source == "png":
        _check_png(data, filename)
    if source == "pdf":
        image = _pdf_image(data, filename)
    elif source == "docx":
        image = _docx_image(data, filename)
    else:
        image = _open_image(data, filename)
    result = _limit(_trim(_deskew(_to_rgba(image))))
    if result.getchannel("A").getbbox() is None:
        raise errors.TarsError(
            f"В файле {filename} не осталось ничего, кроме белого фона. "
            "Похоже, это не печать и не подпись.", step=STEP)
    buffer = io.BytesIO()
    result.save(buffer, format="PNG")
    return buffer.getvalue()


def save(kind_value: str, filename: str, data: bytes) -> dict[str, Any]:
    """Сохраняет файл печати или подписи взамен прежнего."""
    kind = _kind(kind_value)
    documents.check_upload(data, filename)
    blob = _normalize(data, filename)
    directory = config.DATA_DIR / "stamps"
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob(f"{kind}*.png"):
        old.unlink()
    path = directory / f"{kind}.png"
    path.write_bytes(blob)
    db.execute("DELETE FROM stamps WHERE kind = ?", (kind,))
    stamp_id = db.execute(
        "INSERT INTO stamps (kind, file_path) VALUES (?, ?)", (kind, str(path))
    )
    return {
        "id": stamp_id,
        "kind": kind,
        "file_path": str(path),
        "message": DONE_MESSAGES[kind],
    }


def state() -> dict[str, Any]:
    """Сохранённые печать и подпись с адресами превью."""
    rows = db.fetch_all("SELECT * FROM stamps ORDER BY id DESC")
    result: dict[str, Any] = {}
    for kind in KINDS:
        row = next((item for item in rows if item["kind"] == kind), None)
        if row is None:
            result[kind] = None
            continue
        result[kind] = {
            "id": row["id"],
            "kind": kind,
            "label": LABELS[kind],
            "file_path": row["file_path"],
            "preview_light": f"/api/stamps/{kind}/preview/light",
            "preview_dark": f"/api/stamps/{kind}/preview/dark",
        }
    return result


def preview_bytes(kind_value: str, theme: str) -> bytes:
    """Готовит превью файла на светлом или тёмном фоне."""
    kind = _kind(kind_value)
    background = THEMES.get(theme)
    if background is None:
        raise errors.TarsError("Фон превью только «light» или «dark».", step="превью")
    row = db.fetch_one(
        "SELECT file_path FROM stamps WHERE kind = ? ORDER BY id DESC LIMIT 1", (kind,)
    )
    path = Path((row or {}).get("file_path") or "")
    if not path.exists():
        raise errors.TarsError(
            "Файл не загружен. Сначала загрузите печать или подпись.", step="превью"
        )
    image = _image(path.read_bytes()).convert("RGBA")
    image.thumbnail((PREVIEW_SIZE[0] - 30, PREVIEW_SIZE[1] - 30))
    canvas = _image_solid(PREVIEW_SIZE, background)
    offset = (
        (PREVIEW_SIZE[0] - image.width) // 2,
        (PREVIEW_SIZE[1] - image.height) // 2,
    )
    canvas.paste(image, offset, image)
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def _image_solid(size: tuple[int, int], color: tuple[int, int, int]):
    from PIL import Image

    return Image.new("RGB", size, color)


def state_text() -> str:
    data = state()
    lines = []
    for kind in KINDS:
        item = data[kind]
        lines.append(f"{LABELS[kind]}: {'загружена' if item else 'не загружена'}")
    return "\n".join(lines)


def tool_state(args: dict[str, Any]) -> str:
    return state_text()


# ------------------------------------------------------- печать по скриншоту


def read_screenshot(data: bytes, mime: str = "") -> str:
    """Видимый фрагмент документа рядом с меткой на скриншоте.

    Скриншот читает мультимодальная модель: программа не угадывает место
    по координатам, а берёт текст, который человек видно пометил.
    """
    from . import vision

    provider, model = vision.pick_vision_model()
    answer = vision.ask_model(
        provider, model, SCREEN_PROMPT, [{"data": data, "mime": mime or "image/png"}]
    )
    return " ".join(str(answer or "").split())[:SCREEN_MAX_CHARS]


def _stamp_image() -> Path | None:
    """Файл печати или подписи для постановки: общий, потом раздельные."""
    rows = db.fetch_all("SELECT kind, file_path FROM stamps ORDER BY id DESC")
    by_kind: dict[str, Path] = {}
    for row in rows:
        kind = str(row.get("kind") or "")
        path = Path(str(row.get("file_path") or ""))
        if kind and str(path):
            by_kind.setdefault(kind, path)
    for kind in ("both", "stamp", "signature"):
        path = by_kind.get(kind)
        if path is not None and path.is_file():
            return path
    return None


def _fold_text(text: str) -> str:
    """Сравнение фрагментов: пробелы и регистр не важны, знаки важны."""
    return " ".join(str(text or "").split()).lower().replace("ё", "е")


def _anchor_of(text: str, fragment: str) -> str:
    """Строка документа с фрагментом: она и есть якорь печати."""
    wanted = _fold_text(fragment)
    if not wanted:
        return ""
    for line in str(text or "").splitlines():
        if wanted in _fold_text(line):
            return " ".join(line.split())[:120]
    return ""


def place_by_screenshot(data: bytes, target: Path, mime: str = "",
                        fragment: str = "") -> dict[str, Any]:
    """Ставит печать ту, куда указывает скриншот с меткой.

    Скриншот читаем моделью, берём видимый фрагмент документа, находим его
    в целевом документе и ставим печать у найденного якоря. Фрагмент или
    якорь не нашлись — спрашиваем, у какого якоря ставить: печать без якоря
    не ставим.
    """
    target = Path(target)
    if not target.exists():
        return _asked("файл не найден на диске")
    if not fragment:
        try:
            fragment = read_screenshot(data, mime)
        except errors.TarsError as exc:
            return _asked(f"скриншот не прочитан ({exc.message.rstrip('.')})")
        except Exception as exc:  # noqa: BLE001 - модель могла не ответить
            errors.log_error(exc, "скриншот с меткой")
            return _asked("модель не приняла скриншот")
    fragment = " ".join(str(fragment or "").split())
    if not fragment:
        return _asked("рядом с меткой на скриншоте не видно текста")
    try:
        text = _document_text(target)
    except errors.TarsError as exc:
        return _asked(f"документ не прочитан ({exc.message.rstrip('.')})")
    except Exception as exc:  # noqa: BLE001 - текст мог не раскрыться
        errors.log_error(exc, f"текст документа {target.name}")
        return _asked("документ не прочитан")
    anchor = _anchor_of(text, fragment)
    if not anchor:
        return _asked("такого фрагмента в документе нет")
    image = _stamp_image()
    if image is None:
        return {"status": "no_stamp", "anchor": anchor,
                "message": STAMP_MISSING}
    if target.suffix.lower() == ".docx":
        try:
            _place_docx(target, image, anchor)
        except Exception as exc:  # noqa: BLE001 - docx мог не открыться
            errors.log_error(exc, f"печать в {target.name}")
            return _asked(f"документ не открылся на запись ({exc})")
        return {"status": "ok", "anchor": anchor, "image": str(image),
                "message": PLACED_STAMP.format(anchor=anchor)}
    return _asked(
        "фрагмент найден, но этот формат программа правит не умеет: "
        f"пришлите DOCX"
    )


def _asked(reason: str) -> dict[str, Any]:
    """Ответ-вопрос: печать без якоря не ставим, спрашиваем про якорь."""
    return {"status": "need_anchor", "anchor": "",
            "message": ASK_ANCHOR.format(reason=reason)}


def _document_text(target: Path) -> str:
    """Текст целевого документа: ищем в нём фрагмент со скриншота."""
    from . import knowledge

    return knowledge.extract_text(target)


def _place_docx(target: Path, image: Path, anchor: str) -> None:
    """Вставляет картинку печати сразу за абзацем-якорем."""
    from docx import Document
    from docx.shared import Cm

    document = Document(str(target))
    wanted = _fold_text(anchor)
    hit = None
    for paragraph in document.paragraphs:
        if wanted and wanted in _fold_text(paragraph.text):
            hit = paragraph
            break
    if hit is None:
        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        if wanted and wanted in _fold_text(paragraph.text):
                            hit = paragraph
                            break
                    if hit is not None:
                        break
                if hit is not None:
                    break
    if hit is None:
        raise errors.TarsError("Абзац-якорь не нашёлся в документе.",
                               step=STEP)
    fresh = _paragraph_after(hit)
    fresh.add_run().add_picture(str(image), width=Cm(STAMP_WIDTH_MM / 10))
    document.save(str(target))


def _paragraph_after(paragraph: Any):
    """Новый абзац сразу за указанным: штатный порядок абзацев сохраняется."""
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph

    fresh = paragraph._p.makeelement(qn("w:p"), {})
    paragraph._p.addnext(fresh)
    return Paragraph(fresh, paragraph._parent)


def tool_place_stamp(args: dict[str, Any]) -> str:
    """Ставит печать по скриншоту с меткой: инструмент чата."""
    args = args or {}
    document = str(args.get("document") or args.get("path") or "").strip()
    screenshot = str(args.get("screenshot") or args.get("image") or "").strip()
    if not document:
        raise errors.TarsError(
            "Укажите документ: путь к файлу, куда ставить печать.", step=STEP
        )
    if not screenshot:
        raise errors.TarsError(
            "Укажите скриншот с меткой: путь к файлу из пометки "
            "«файл на диске:».", step=STEP
        )
    target = _inside(document)
    shot = _inside(screenshot)
    if target is None:
        raise errors.TarsError(
            f"Файл «{Path(document).name}» не найден на диске.", step=STEP
        )
    if shot is None:
        raise errors.TarsError(
            f"Скриншот «{Path(screenshot).name}» не найден на диске.", step=STEP
        )
    data = shot.read_bytes()
    mime = IMAGE_MIME_BY_SUFFIX.get(shot.suffix.lower(), "image/png")
    result = place_by_screenshot(data, target, mime,
                                 str(args.get("fragment") or ""))
    return str(result.get("message") or "")


def _inside(value: str) -> Path | None:
    """Путь к файлу: сначала как задан, потом внутри папки данных."""
    raw = str(value or "").strip().strip('"')
    if not raw:
        return None
    path = Path(raw)
    if path.exists():
        return path
    root = config.DATA_DIR.resolve()
    candidate = (root / raw).resolve()
    if candidate != root and root in candidate.parents and candidate.exists():
        return candidate
    return None


IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}


TOOLS = (
    {
        "name": "stamps_state",
        "description": "Показывает, загружены ли печать и подпись организации.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_state,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "stamp_place",
        "description": (
            "Ставит печать или подпись в документ ту, куда указывает "
            "скриншот с меткой (Win+Shift+S, стрелка, обводка). Программа "
            "читает скриншот, берёт видимый фрагмент документа, находит его "
            "в документе и ставит печать у этого якоря. Фрагмент или якорь "
            "не нашлись — программа спрашивает, у какого якоря ставить, и "
            "печать без якоря не ставит."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "document": {
                    "type": "string",
                    "description": "Путь к документу, куда ставить печать",
                },
                "screenshot": {
                    "type": "string",
                    "description": "Путь к скриншоту из пометки «файл на диске:»",
                },
                "fragment": {
                    "type": "string",
                    "description": "Видимый фрагмент, если он уже прочитан",
                },
            },
            "required": ["document", "screenshot"],
        },
        "handler": tool_place_stamp,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/stock_queries.py
````python
"""Запросы к складу и разбор смет: поиск позиций, остатки, сверка."""
from __future__ import annotations

import io
import re
from typing import Any

from . import artifacts, db, errors, rostender

TABLE = "warehouse"
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_WORD = re.compile(r"[A-Za-zА-Яа-яёЁ0-9\-]{3,}", re.UNICODE)


def _clean_name(value: str) -> str:
    return " ".join((value or "").lower().split())


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    found = _NUM.search(str(value).replace(",", "."))
    return float(found.group(0)) if found else None


def list_items(query: str = "") -> list[dict[str, Any]]:
    """Позиции склада. Поиск по коротким словам: «каб» находит «кабель»."""
    rows = db.fetch_all(f"SELECT * FROM {TABLE} ORDER BY name")
    words = _WORD.findall(query or "")
    if not words:
        return rows
    result = []
    for row in rows:
        name = _clean_name(row["name"])
        if all(word.lower() in name for word in words):
            result.append(row)
    return result


def find_item(name: str) -> dict[str, Any] | None:
    """Ищет позицию по названию: полное совпадение, затем вхождение слов."""
    rows = db.fetch_all(f"SELECT * FROM {TABLE} ORDER BY name")
    clean = _clean_name(name)
    for row in rows:
        if _clean_name(row["name"]) == clean:
            return row
    for row in rows:
        row_name = _clean_name(row["name"])
        if clean and (clean in row_name or row_name in clean):
            return row
    words = _WORD.findall(name or "")
    for row in rows:
        row_name = _clean_name(row["name"])
        if all(word.lower() in row_name for word in words):
            return row
    return None


def low_stock() -> list[dict[str, Any]]:
    """Позиции, у которых остаток ниже минимума."""
    rows = db.fetch_all(
        f"SELECT * FROM {TABLE} WHERE min_quantity > 0 AND quantity < min_quantity "
        "ORDER BY name"
    )
    return rows


def positions_from_xlsx(data: bytes) -> list[dict[str, Any]]:
    """Читает смету пользователя из xlsx: названия, количество, единицы."""
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    positions: list[dict[str, Any]] = []
    for sheet in book.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        header = None
        name_idx = qty_idx = unit_idx = None
        for row in rows[:20]:
            for index, cell in enumerate(row):
                text = _clean_name(str(cell or ""))
                if name_idx is None and ("наимен" in text or "номенкл" in text
                                         or "позиц" in text):
                    name_idx = index
                elif qty_idx is None and ("кол" in text and "шт" not in text):
                    qty_idx = index
                elif unit_idx is None and text in ("ед", "ед. изм", "единица",
                                                   "единица измерения"):
                    unit_idx = index
            if name_idx is not None or qty_idx is not None:
                header = row
                break
        if header is None:
            name_idx, qty_idx, unit_idx = 0, 1, 2
        first_data = rows.index(header) + 1 if header in rows else 1
        for row in rows[first_data:]:
            name = row[name_idx] if name_idx is not None and name_idx < len(row) else None
            if not name or not str(name).strip():
                continue
            quantity = _number(
                row[qty_idx]) if qty_idx is not None and qty_idx < len(row) else None
            if quantity is None:
                continue
            unit = "шт"
            if unit_idx is not None and unit_idx < len(row) and row[unit_idx]:
                unit = str(row[unit_idx]).strip() or "шт"
            positions.append({"name": str(name).strip(), "quantity": quantity,
                              "unit": unit})
        if positions:
            break
    book.close()
    if not positions:
        raise errors.TarsError(
            "В смете не нашлись строки с названием и количеством. "
            "Проверьте, что в файле есть столбцы «Наименование» и «Количество».",
            step="склад",
        )
    return positions


def check_estimate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Сверяет позиции сметы со складом: хватает или докупить."""
    result = []
    for item in items:
        name = str(item.get("name") or "").strip()
        asked = _number(item.get("quantity") or item.get("qty"))
        if not name or not asked:
            continue
        unit = str(item.get("unit") or "шт")
        row = find_item(name)
        available = float(row["quantity"] or 0) if row else None
        need = max(0.0, asked - available) if available is not None else asked
        result.append({
            "name": name, "asked": asked, "available": available, "need": need,
            "unit": unit,
            "status": "достаточно" if need <= 0 else
                     ("докупить" if available is not None else "нет на складе"),
            "found": row["name"] if row else "",
        })
    return result


def _estimate_items(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Собирает позиции сметы из запроса: список, номер закупки или файл xlsx."""
    args = args or {}
    items = args.get("items")
    if isinstance(items, list) and items:
        return [item for item in items if isinstance(item, dict)]
    number = str(args.get("tender") or args.get("number") or "").strip()
    if number:
        card = rostender.CLIENT.tender(number)
        if not card["positions"]:
            raise errors.TarsError(
                f"В закупке №{number} не нашлись позиции для сверки.",
                step="склад",
            )
        return card["positions"]
    artifact_id = args.get("artifact_id")
    path = str(args.get("xlsx_path") or args.get("path") or "").strip()
    data = None
    if isinstance(artifact_id, int):
        data = artifacts.read(artifact_id)[0]
    elif path:
        from pathlib import Path

        source = Path(path)
        if not source.exists():
            raise errors.TarsError(
                f"Файл «{source.name}» не найден. Проверьте путь.", step="склад"
            )
        data = source.read_bytes()
    if data is None:
        raise errors.TarsError(
            "Укажите позиции, номер закупки или файл сметы (xlsx).", step="склад"
        )
    return positions_from_xlsx(data)
````

## File: tars/style_learn.py
````python
"""Оформление документов по образцу: читает DOCX или PDF и хранит одно правило."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import errors, memory

SUPPORTED = (".docx", ".pdf")
POINTS_PER_MM = 72.0 / 25.4
FRAME_PADDING_PT = 6.0
RULE_HEAD = "Оформление документов"
PDF_FONT_HINT = "шрифт и размер возьмите из образца вручную"
PDF_LIMIT_NOTE = " (PDF анализируется ограниченно: читаются только поля)"
SUPPORT_ERROR = (
    "Образец должен быть файлом DOCX или PDF. "
    "Пришлите файл в одном из этих форматов."
)
NOTHING = (
    "Не удалось распознать оформление образца. В DOCX программа читает шрифт, "
    "размер, поля, выравнивание, интервал, красную строку и формат страницы. "
    "В PDF читает поля, формат страницы и шрифт по встроенным описаниям."
)

DOCX_ALIGN_NAMES = {
    "JUSTIFY": "по ширине",
    "LEFT": "по левому краю",
    "CENTER": "по центру",
    "RIGHT": "по правому краю",
}
PAPER_SIZES = {
    "A4": (595.28, 841.89),
    "A3": (841.89, 1190.55),
    "Letter": (612.0, 792.0),
}


def learn_style(args: dict[str, Any]) -> str:
    """Читает образец и сохраняет правило оформления в память."""
    raw_path = str(args.get("path") or "").strip().strip('"')
    if not raw_path:
        raise errors.TarsError("Укажите путь к файлу образца.", step="образец")
    path = Path(raw_path)
    if not path.exists():
        raise errors.TarsError(
            f"Файл образца «{raw_path}» не найден на диске.", step="образец"
        )
    note = str(args.get("note") or "").strip()
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise errors.TarsError(SUPPORT_ERROR, step="образец")
    limited = suffix == ".pdf"
    found = _read_docx(path) if suffix == ".docx" else _read_pdf(path)
    # Шрифт из PDF прочитан: ограничение «только поля» снимаем.
    if limited and (found.get("font_name") or found.get("size")):
        limited = False
        found.pop("limited", None)
    parts = _parts(found, limited)
    if note:
        parts.append(note)
    if not parts:
        raise errors.TarsError(NOTHING, step="образец")
    rule_text = _rule_text(parts)
    _save_rule(rule_text)
    return _confirmation(path, found, rule_text, limited)


def _parts(found: dict[str, Any], limited: bool) -> list[str]:
    """Части правила: только то, что признано в образце."""
    parts: list[str] = []
    if found.get("font_name"):
        parts.append(f"шрифт {found['font_name']}")
    if found.get("size"):
        parts.append(f"размер {found['size']}")
    if found.get("margin_mm"):
        parts.append(f"поля {found['margin_mm']} мм")
    if found.get("align"):
        parts.append(f"выравнивание {found['align']}")
    if found.get("line_spacing"):
        parts.append(f"интервал {_number(found['line_spacing'])}")
    if found.get("first_line_mm"):
        parts.append(f"красная строка {found['first_line_mm']} мм")
    if found.get("text_color"):
        parts.append(f"цвет текста {found['text_color']}")
    heading = found.get("heading") or {}
    if heading.get("font"):
        head_parts = [f"шрифт {heading['font']}"]
        if heading.get("size"):
            head_parts.append(f"размер {heading['size']}")
        if heading.get("bold"):
            head_parts.append("жирные")
        parts.append("заголовки: " + ", ".join(head_parts))
    if found.get("grid"):
        parts.append("таблицы с сеткой")
    if found.get("fill"):
        parts.append(f"шапка таблицы с заливкой {found['fill']}")
    if found.get("header_text"):
        parts.append(f"в шапке страницы: {found['header_text']}")
    if found.get("footer_text"):
        parts.append(f"в подвале страницы: {found['footer_text']}")
    if found.get("page"):
        # Только название формата: числа размера правило писать не должно.
        parts.append(f"формат страницы {str(found['page']).split()[0]}")
    if limited:
        parts.append(PDF_FONT_HINT + PDF_LIMIT_NOTE)
    return parts


def _rule_text(parts: list[str]) -> str:
    return f"{RULE_HEAD}: {', '.join(parts)}."


def _number(value: Any) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _save_rule(text: str) -> None:
    """Сохраняет правило тем же вызовом, каким память пишет правила сама."""
    saver = getattr(memory, "save_rule", None)
    if callable(saver):
        try:
            saver(text, source="chat")
        except TypeError:
            saver(text)
        return
    memory.learn_rule(text, source="chat")


def _confirmation(path: Path, found: dict[str, Any], rule_text: str,
                  limited: bool) -> str:
    lines = [f"Запомнил оформление по образцу «{path.name}»."]
    shown = _parts(found, False)
    lines.append("Распознано: " + (", ".join(shown) + "." if shown else "ничего."))
    if limited:
        lines.append("В PDF программа прочитала не всё: она берёт поля, "
                     "формат страницы и шрифт по встроенным описаниям "
                     "страниц.")
    if found.get("page"):
        lines.append(f"Формат страницы образца: {found['page']}.")
    lines.append(f"Правило сохранено: {rule_text}")
    lines.append(
        "Теперь документы всех форматов (PDF, DOCX, XLSX, PPTX) собираются с "
        "этими параметрами. Текст правила можно изменить в Настройки → Память."
    )
    return "\n".join(lines)


def _read_docx(path: Path) -> dict[str, Any]:
    """Шрифт, размер, поля, выравнивание, интервал и красная строка из DOCX."""
    import docx

    document = docx.Document(str(path))
    found: dict[str, Any] = {}
    font_name, size = _docx_font(document)
    if font_name:
        found["font_name"] = font_name
    if size:
        found["size"] = int(round(size))
    margin = _docx_margins(document)
    if margin:
        found["margin_mm"] = margin
    align = _docx_align(document)
    if align:
        found["align"] = align
    spacing = _docx_spacing(document, size or 11)
    if spacing:
        found["line_spacing"] = spacing
    first_line = _docx_first_line(document)
    if first_line:
        found["first_line_mm"] = first_line
    page = _docx_page(document)
    if page:
        found["page"] = page
    color = _docx_color(document)
    if color:
        found["text_color"] = color
    heading = _docx_headings(document)
    if heading:
        found["heading"] = heading
    table = _docx_table_style(document)
    if table:
        found.update(table)
    frame = _docx_frame(document)
    if frame:
        found.update(frame)
    return found


def _docx_first_line(document: Any) -> float | None:
    """Красная строка: самый частый отступ первой строки в миллиметрах."""
    counts: dict[float, int] = {}
    for paragraph in document.paragraphs:
        if not paragraph.text.strip():
            continue
        value = paragraph.paragraph_format.first_line_indent
        if value is None:
            continue
        millimetres = round(float(value.mm), 1)
        if 0 < millimetres <= 40:
            counts[millimetres] = counts.get(millimetres, 0) + 1
    if not counts:
        return None
    best = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
    return best


def _docx_color(document: Any) -> str:
    """Самый частый цвет текста в виде hex, без автоматического цвета."""
    counts: dict[str, int] = {}
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            if not (run.text or "").strip():
                continue
            try:
                rgb = run.font.color.rgb
            except Exception:  # noqa: BLE001 - цвет мог не читаться
                continue
            if rgb is None:
                continue
            code = str(rgb).upper()
            if len(code) == 6:
                counts[code] = counts.get(code, 0) + 1
    if not counts:
        return ""
    return max(counts.items(), key=lambda item: item[1])[0]


def _docx_headings(document: Any) -> dict[str, Any]:
    """Шрифт, размер и жирность заголовков из стилей Heading и Title."""
    found: dict[str, Any] = {}
    for name in ("Heading 1", "Heading 2", "Heading 3", "Title"):
        style = None
        try:
            style = document.styles[name]
        except Exception:  # noqa: BLE001 - в образце может не быть стиля
            continue
        font = getattr(style, "font", None)
        if font is None:
            continue
        if font.name and not found.get("font"):
            found["font"] = font.name
        if font.size is not None and not found.get("size"):
            found["size"] = int(round(font.size.pt))
        if font.bold is not None and not found.get("bold"):
            found["bold"] = bool(font.bold)
        if found.get("font") and found.get("size"):
            break
    return found


def _docx_table_style(document: Any) -> dict[str, Any]:
    """Сетка таблиц и заливка шапки из стиля таблицы образца."""
    found: dict[str, Any] = {}
    for table in document.tables[:3]:
        try:
            name = str(table.style.name or "")
        except Exception:  # noqa: BLE001 - стиль мог не читаться
            continue
        if "grid" in name.lower() or "сетк" in name.lower():
            found["grid"] = True
            break
    for table in document.tables[:3]:
        if not table.rows:
            continue
        for cell in table.rows[0].cells:
            code = _shd_fill(cell)
            if code:
                found["fill"] = code
                return found
    return found


def _shd_fill(cell: Any) -> str:
    """Цвет заливки ячейки из её свойств, иначе пусто."""
    try:
        from docx.oxml.ns import qn

        tc_pr = cell._tc.tcPr
        if tc_pr is None:
            return ""
        shd = tc_pr.find(qn("w:shd"))
        if shd is None:
            return ""
        code = str(shd.get(qn("w:fill")) or "").upper().lstrip("#")
        return code if len(code) == 6 and code != "AUTO" else ""
    except Exception:  # noqa: BLE001 - свойства ячейки могли не читаться
        return ""


def _docx_frame(document: Any) -> dict[str, Any]:
    """Текст шапки и подвала страницы из колонтитулов образца."""
    found: dict[str, Any] = {}
    try:
        head = " ".join(
            paragraph.text.strip()
            for paragraph in document.sections[0].header.paragraphs
            if paragraph.text.strip()
        )
        foot = " ".join(
            paragraph.text.strip()
            for paragraph in document.sections[0].footer.paragraphs
            if paragraph.text.strip()
        )
    except Exception:  # noqa: BLE001 - колонтитулы могли не читаться
        return found
    if head:
        found["header_text"] = head[:120]
    if foot:
        found["footer_text"] = foot[:120]
    return found


def _docx_page(document: Any) -> str:
    """Формат страницы образца: A4, A3 или точный размер."""
    POINTS_PER_MM = 72.0 / 25.4
    for section in document.sections:
        try:
            width = float(section.page_width.pt)
            height = float(section.page_height.pt)
        except Exception:  # noqa: BLE001 - размер страницы мог не читаться
            continue
        mm_width = round(width / POINTS_PER_MM)
        mm_height = round(height / POINTS_PER_MM)
        for name, (paper_w, paper_h) in PAPER_SIZES.items():
            if abs(width - paper_w) <= 5 and abs(height - paper_h) <= 5:
                return f"{name} {mm_width}×{mm_height} мм"
        return f"{mm_width}×{mm_height} мм"
    return ""


def _docx_font(document: Any) -> tuple[str, float | None]:
    """Шрифт образца: стиль Normal, иначе непосредственный текст абзацев.

    Уровень текста важнее произвольного стиля из шаблона: иначе программа
    берёт шрифт служебного стиля вместо настоящего шрифта документа.
    """
    normal = None
    try:
        normal = document.styles["Normal"]
    except Exception:  # noqa: BLE001 - в образце может не быть стиля Normal
        normal = None
    if normal is not None and (normal.font.name or normal.font.size is not None):
        return normal.font.name or "", (
            normal.font.size.pt if normal.font.size is not None else None
        )
    runs_font = ""
    runs_size = None
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            if run.font.name:
                runs_font = run.font.name
                if run.font.size:
                    runs_size = run.font.size.pt
                break
        if runs_font:
            break
    if runs_font:
        return runs_font, runs_size
    for style in document.styles:
        name = getattr(getattr(style, "font", None), "name", None)
        if name:
            return name, (
                style.font.size.pt if style.font.size is not None else None
            )
    return "", None


def _docx_margins(document: Any) -> int | None:
    for section in document.sections:
        values = [section.left_margin, section.right_margin]
        millimetres = [round(value.mm) for value in values if value is not None]
        if millimetres:
            margin = max(millimetres)
            return margin if 5 <= margin <= 50 else None
    return None


def _docx_align(document: Any) -> str | None:
    counts: dict[str, int] = {}
    for paragraph in document.paragraphs:
        if not paragraph.text.strip():
            continue
        name = _align_name(paragraph.alignment)
        if name:
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda item: item[1])[0]


def _align_name(alignment: Any) -> str | None:
    if alignment is None:
        return None
    text = str(alignment)
    for key, name in DOCX_ALIGN_NAMES.items():
        if text.startswith(key):
            return name
    return None


def _docx_spacing(document: Any, base_size: float) -> float | None:
    values: dict[Any, int] = {}
    for paragraph in document.paragraphs:
        value = paragraph.paragraph_format.line_spacing
        if value is not None:
            values[value] = values.get(value, 0) + 1
    if not values:
        return None
    best = max(values.items(), key=lambda item: item[1])[0]
    if hasattr(best, "pt"):
        spacing = best.pt / max(base_size, 1) / 1.15
    else:
        spacing = float(best)
    spacing = round(spacing, 2)
    return spacing if 1.0 <= spacing <= 3.0 else None


def _read_pdf(path: Path) -> dict[str, Any]:
    """Размер страницы, приблизительные поля, шрифт и размер из PDF."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    found: dict[str, Any] = {}
    margin = _pdf_margins(reader)
    if margin:
        found["margin_mm"] = margin
    page = _pdf_page(reader)
    if page:
        found["page"] = page
    font_name, size = _pdf_font(reader)
    if font_name:
        found["font_name"] = font_name
    if size:
        found["size"] = int(round(size))
    if font_name or size:
        found["limited"] = False
    return found


def _pdf_font(reader: Any) -> tuple[str, float | None]:
    """Самый частый шрифт документа по встроенным описаниям страниц."""
    names: dict[str, int] = {}
    sizes: dict[float, int] = {}
    for page in reader.pages[:3]:
        def visitor(text: str, cm: Any, tm: Any, font_dict: Any,
                    font_size: Any, store=(names, sizes)) -> None:
            families = store[0]
            points = store[1]
            if not (text or "").strip():
                return
            raw = str((font_dict or {}).get("/BaseFont") or "")
            name = raw.split("+")[-1].lstrip("/").strip()
            if name and name not in ("", "Type0"):
                families[name] = families.get(name, 0) + 1
            try:
                value = round(float(font_size or 0), 1)
            except (TypeError, ValueError):
                value = 0.0
            if 6 <= value <= 48:
                points[value] = points.get(value, 0) + 1

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:  # noqa: BLE001 - страница может не читаться
            continue
    if not names:
        return "", None
    best_name = max(names.items(), key=lambda item: item[1])[0]
    best_size = max(sizes.items(), key=lambda item: item[1])[0] if sizes else None
    return best_name, best_size


def _pdf_page(reader: Any) -> str:
    try:
        page = reader.pages[0]
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
    except Exception:  # noqa: BLE001 - PDF без корректного MediaBox
        return ""
    mm_width = round(width / POINTS_PER_MM)
    mm_height = round(height / POINTS_PER_MM)
    for name, (paper_w, paper_h) in PAPER_SIZES.items():
        if abs(width - paper_w) <= 5 and abs(height - paper_h) <= 5:
            return f"{name} {mm_width}×{mm_height} мм"
    return f"{mm_width}×{mm_height} мм"


def _pdf_margins(reader: Any) -> int | None:
    """Боковые поля в мм: самая левая и самая правая позиции текста первых страниц.

    Текст в PDF начинается на несколько пунктов правее поля: у фрейма reportlab
    внутренний отступ 6 пунктов, у знаков — боковой вынос. Эту поправку вычитаем,
    поэтому поля документа читаются с точностью до миллиметра.
    """
    sides: list[float] = []
    for page in reader.pages[:3]:
        try:
            box_left = float(page.mediabox.left)
            box_right = float(page.mediabox.right)
        except Exception:  # noqa: BLE001 - страница без MediaBox
            continue
        positions: list[tuple[float, float]] = []

        def visitor(text: str, cm: Any, tm: Any, font_dict: Any, font_size: Any) -> None:
            stripped = text.strip()
            if not stripped:
                return
            x = float(tm[4]) + float(cm[4])
            span = max(float(font_size or 10) * 0.5, 4.0) * max(len(stripped), 1)
            positions.append((x, x + span))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:  # noqa: BLE001 - страница может не читаться
            continue
        if not positions:
            continue
        sides.append(min(item[0] for item in positions) - box_left - FRAME_PADDING_PT)
        sides.append(box_right - max(item[1] for item in positions) - FRAME_PADDING_PT)
    if not sides:
        return None
    counts: dict[int, int] = {}
    for value in sides:
        millimetres = round(value / POINTS_PER_MM)
        counts[millimetres] = counts.get(millimetres, 0) + 1
    margin = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
    return margin if 5 <= margin <= 50 else None


TOOLS = (
    {
        "name": "doc_style_learn",
        "description": (
            "Запоминает оформление документов по образцу. Пример: «оформляй "
            "документы как этот файл» с прикреплённым образцом DOCX или PDF."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу образца DOCX или PDF",
                },
                "note": {
                    "type": "string",
                    "description": "Уточнение пользователя, например «поля 15 мм»",
                },
            },
            "required": ["path"],
        },
        "handler": learn_style,
        "dangerous": False,
        "read_only": False,
    },
)
````

## File: tars/tailscale.py
````python
"""Tailscale: статус и адрес этого компьютера для телефона.

Программа не ставит Tailscale и не входит в аккаунт за пользователя:
это делает человек один раз по инструкции на экране. Программа только
читает состояние (`tailscale status`) и показывает адрес машины.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

_CACHE_SECONDS = 10.0
_cache: tuple[float, dict[str, Any]] = (0.0, {})
_lock = threading.Lock()

_POSSIBLE_PATHS = (
    Path(r"C:\Program Files\Tailscale\tailscale.exe"),
    Path(r"C:\Program Files (x86)\Tailscale\tailscale.exe"),
)


def binary() -> str:
    """Путь к tailscale.exe: PATH, затем стандартные папки Windows."""
    found = shutil.which("tailscale")
    if found:
        return found
    for candidate in _POSSIBLE_PATHS:
        if candidate.exists():
            return str(candidate)
    return ""


def _fresh() -> dict[str, Any]:
    """Спрашивает Tailscale сейчас, без кэша."""
    tool = binary()
    if not tool:
        return {
            "installed": False,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Tailscale не установлен на этом компьютере.",
        }
    try:
        done = subprocess.run(
            [tool, "status", "--json"],
            capture_output=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Не удалось спросить Tailscale. Попробуйте ещё раз.",
        }
    if done.returncode != 0:
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": ("Tailscale выключен. Запустите его на этом "
                        "компьютере и войдите в свой аккаунт."),
        }
    try:
        payload = json.loads((done.stdout or b"").decode("utf-8", "ignore"))
    except ValueError:
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Tailscale ответил непонятно. Попробуйте ещё раз.",
        }
    self_info = payload.get("Self") if isinstance(payload, dict) else None
    if not isinstance(self_info, dict):
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Tailscale не сообщает адрес этой машины.",
        }
    ips = [str(item) for item in (self_info.get("TailscaleIPs") or [])
           if str(item).strip()]
    dns = str(self_info.get("DNSName") or "").strip().rstrip(".")
    running = bool(payload.get("BackendState") == "Running" or ips)
    return {
        "installed": True,
        "running": running,
        "dns": dns,
        "ips": ips,
        "message": ("Tailscale работает: телефон подключится с этого "
                    "адреса из любой сети." if running else
                    "Tailscale выключен."),
    }


def status(force: bool = False) -> dict[str, Any]:
    """Состояние Tailscale с кэшем на 10 секунд (экран не должен ждать)."""
    global _cache
    now = time.monotonic()
    with _lock:
        cached_at, cached = _cache
        if not force and cached and now - cached_at < _CACHE_SECONDS:
            return dict(cached)
    fresh = _fresh()
    if fresh.get("running"):
        with _lock:
            _cache = (now, fresh)
    return dict(fresh)


def host() -> str:
    """Адрес машины для QR: имя MagicDNS, иначе первый IP Tailscale."""
    state = status()
    if state.get("dns"):
        return str(state["dns"])
    ips = state.get("ips") or []
    return str(ips[0]) if ips else ""


def url(port: int) -> str:
    """Полная ссылка на программу для телефона через Tailscale."""
    name = host()
    return f"http://{name}:{port}/" if name else ""
````

## File: tars/template_tools.py
````python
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
````

## File: tars/templates.py
````python
"""Свои шаблоны документов: загрузка бланка, поиск полей и заполнение.

Клиент загружает свой бланк (DOCX) один раз. Дальше программа копирует
файл и меняет в копии только переменные части: метки {{поле}} или добавленные
разделы. Оригинал шаблона не меняется.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import artifacts, db, documents, errors, orgcard
from .builders.docgen import BLANK, PLACEHOLDER, SHORT_NAME_RULE, short_name

DOCX_SUFFIX = ".docx"
DOCX_MIME = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
MAX_HEADINGS = 12
HEADING_STYLE = re.compile(r"heading|заголовок", re.IGNORECASE)
# Поля шаблона, где значение — имя человека: там применяем сокращение.
PERSON_FIELD = re.compile(
    r"фио|ф\.и\.о|подпис|фамили|руководител|директор|заказчик|исполнител|"
    r"представител|сотрудник|director|employee|person|signature",
    re.IGNORECASE,
)

# Служебные слова перед полем: модель любит повторять их вслед за шаблоном.
LABEL_WORDS = ("№", "от", "дата")

FORMAT_ERROR = (
    "Шаблон должен быть файлом DOCX. Сохраните бланк в Word как «Документ "
    "Word (*.docx)» и загрузите снова. PDF как шаблон программа не "
    "поддерживает. Точную копию таблицы Excel (XLS, XLSX) делает "
    "инструмент xls_copy_edit."
)
NOT_FOUND = (
    "Шаблон не найден. Возможно, его удалили. Загрузите шаблон заново."
)
BAD_ANSWER = (
    "Модель заполнила шаблон не в том виде. Скажите иначе, что нужно, "
    "например «договор на кабель 100 м по 250 рублей»."
)
FILL_SYSTEM = (
    "Ты заполняешь шаблон документа предпринимателя в России. "
    "Отвечай русским языком и только данными для заполнения. "
    "Не придумывай реквизиты, суммы, названия контрагентов, даты и номера "
    "документов. Для контрагента, дат и номеров пиши пропуск из подчёркиваний "
    "«________» или нейтральный текст: «№ ________ от ________», "
    "«за период ________», «Контрагент ________». "
    "Реквизиты своей организации оставляй метками {{inn}}, {{bank_account}}, "
    "{{address}}, {{bank_name}}, {{bic}}. "
    + SHORT_NAME_RULE
)


def templates_dir() -> Path:
    """Папка загруженных шаблонов внутри Data."""
    from . import config

    config.ensure_dirs()
    path = config.DATA_DIR / "templates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _public(row: dict[str, Any]) -> dict[str, Any]:
    placeholders = _placeholders_list(row.get("placeholders"))
    return {
        "id": row["id"],
        "name": row.get("name") or "",
        "file_name": row.get("file_name") or "",
        "placeholders": placeholders,
        "count": len(placeholders),
        "created_at": row.get("created_at") or "",
    }


def _placeholders_list(raw: Any) -> list[str]:
    data = db.loads(raw, [])
    if isinstance(data, list):
        return [str(item) for item in data if str(item).strip()]
    return []


def _row(template_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM doc_templates WHERE id = ?", (template_id,))
    if row is None:
        raise errors.TarsError(NOT_FOUND, step="шаблон")
    return row


def get(template_id: int) -> dict[str, Any]:
    """Карточка шаблона для интерфейса."""
    return _public(_row(template_id))


def list_items() -> list[dict[str, Any]]:
    rows = db.fetch_all(
        "SELECT * FROM doc_templates ORDER BY id DESC LIMIT 200"
    )
    return [_public(row) for row in rows]


def delete(template_id: int) -> None:
    row = _row(template_id)
    path = Path(row.get("file_path") or "")
    try:
        if path.exists():
            path.unlink()
    except OSError as exc:
        errors.log_error(exc, "шаблон: удаление файла")
    db.execute("DELETE FROM doc_templates WHERE id = ?", (template_id,))


def find_by_name(name: str) -> dict[str, Any]:
    """Ищет шаблон по названию. Не нашёл — перечисляет доступные."""
    wanted = (name or "").strip().lower()
    rows = db.fetch_all("SELECT * FROM doc_templates ORDER BY id DESC")
    if not wanted:
        raise errors.TarsError(
            "Назовите шаблон, по которому нужен документ.", step="шаблон"
        )
    for row in rows:
        if str(row.get("name") or "").strip().lower() == wanted:
            return _public(row)
    for row in rows:
        if wanted in str(row.get("name") or "").strip().lower():
            return _public(row)
    available = (
        ", ".join(f"«{row.get('name')}»" for row in rows) or "шаблонов нет"
    )
    raise errors.TarsError(
        f"Шаблон «{name}» не найден. Доступные шаблоны: {available}. "
        "Загрузить шаблон можно в Настройки → Шаблоны документов.",
        step="шаблон",
    )


def save_template(name: str, source: Path) -> dict[str, Any]:
    """Сохраняет бланк с диска как шаблон (путь из пометки о вложении)."""
    if source.suffix.lower() != DOCX_SUFFIX:
        raise errors.TarsError(FORMAT_ERROR, step="шаблон")
    return save(name or source.stem, source.name, source.read_bytes())


def save(name: str, file_name: str, data: bytes) -> dict[str, Any]:
    """Сохраняет загруженный бланк и запоминает найденные поля."""
    documents.check_upload(data, file_name)
    path = documents.save_upload(templates_dir(), file_name, data)
    placeholders = inspect_placeholders(path)
    template_id = db.execute(
        "INSERT INTO doc_templates (name, file_name, file_path, placeholders) "
        "VALUES (?, ?, ?, ?)",
        (
            (name or "").strip() or Path(file_name).stem,
            path.name,
            str(path),
            json.dumps(placeholders, ensure_ascii=False),
        ),
    )
    return get(template_id)


def inspect_placeholders(path: Path) -> list[str]:
    """Метки {{поле}} из абзацев и ячеек таблиц шаблона, без повторов."""
    import docx

    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001 - файл может быть не DOCX
        raise errors.TarsError(
            "Файл не читается как документ Word. Проверьте файл и загрузите снова.",
            step="шаблон",
        ) from exc
    found: list[str] = []
    for text in _texts(document):
        for match in PLACEHOLDER.finditer(text):
            key = match.group(1).lower()
            if key not in found:
                found.append(key)
    return found


def _texts(document: Any) -> list[str]:
    """Текст абзацев и ячеек таблиц: метки живут и там, и там."""
    texts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                texts.extend(paragraph.text for paragraph in cell.paragraphs)
    return [text for text in texts if text and text.strip()]


def fill(template_id: int, task: str, chat_id: int | None = None) -> dict[str, Any]:
    """Собирает документ по шаблону: копия бланка с заполненными полями."""
    row = _row(template_id)
    ask = str(task or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, какой документ нужен по шаблону, например «договор "
            "на кабель 100 м по 250 рублей».",
            step="шаблон",
        )
    placeholders = _placeholders_list(row.get("placeholders"))
    if placeholders:
        fields = _ask_fields(ask, placeholders, chat_id)
        item = _fill_markers(row, fields, chat_id)
    else:
        headings = _headings(row.get("file_path") or "")
        sections = _ask_sections(ask, headings, chat_id)
        item = _fill_structure(row, sections, chat_id)
    return item


def _fill_markers(row: dict[str, Any], fields: dict[str, str],
                  chat_id: int | None) -> dict[str, Any]:
    """Путь 1: в копии шаблона заменяет метки {{поле}} на значения."""
    source = Path(row.get("file_path") or "")
    target = documents.unique_path(
        artifacts.ensure_dirs(), _target_name(row)
    )
    target.write_bytes(source.read_bytes())
    style = template_style()
    import docx

    document = docx.Document(str(target))
    values = _values(fields)
    for paragraph in _paragraphs(document):
        _fill_paragraph(paragraph, values)
    document.save(str(target))
    return _artifact(target, row, style, chat_id)


def _fill_paragraph(paragraph: Any, values: dict[str, str]) -> None:
    """Заменяет метки в абзаце. Метки Word рвёт на части: склеиваем тексты Runs."""
    if "{{" not in paragraph.text:
        return
    runs = paragraph.runs
    if not runs:
        return
    text = "".join(run.text for run in runs)
    runs[0].text = _replace_markers(text, values)
    for run in runs[1:]:
        run.text = ""


def _collapse_labels(text: str) -> str:
    """Схлопывает повторы служебных слов: «№ №» → «№», «от от» → «от»."""
    result = str(text or "")
    for word in LABEL_WORDS:
        run = re.compile(
            rf"(?<!\w){re.escape(word)}(?:\s+(?<!\w){re.escape(word)})+(?!\w)",
            re.IGNORECASE,
        )
        result = run.sub(word, result)
    return result


def _strip_field_name(name: str, value: str) -> str:
    """Убирает имя поля в начале значения: «doc_number: № …» → «№ …»."""
    label = (name or "").strip()
    if not label:
        return value
    prefix = re.compile(
        rf"^\s*{re.escape(label)}\s*[:\-—–]?\s*", re.IGNORECASE
    )
    return prefix.sub("", value, count=1)


def _clean_value(name: str, value: str) -> str:
    """Значение от модели без служебных повторов и без имени поля."""
    text = _collapse_labels(str(value or "")).strip()
    text = _strip_field_name(name, text).strip()
    return _collapse_labels(text).strip()


def _person_value(name: str, value: str) -> str:
    """Имя в поле подписи шаблона сокращает до «Фамилия И.О.», как в схемах."""
    if PERSON_FIELD.search(name or ""):
        return short_name(value)
    return value


def _fit_value(value: str, before: str, after: str) -> str:
    """Подгоняет значение под текст вокруг метки: служебные слова не двоятся.

    Если перед меткой уже написано «№», значение не начинает второе «№».
    Пустой хвост значения «от ________» убираем, когда шаблон уже дал такой.
    """
    text = _collapse_labels(value).strip()
    if not text:
        return text
    head = before.rstrip()
    for word in LABEL_WORDS:
        prefix = re.compile(
            rf"^\s*(?<!\w){re.escape(word)}(?!\w)\s*", re.IGNORECASE
        )
        tail = re.compile(rf"(?<!\w){re.escape(word)}\s*$", re.IGNORECASE)
        if tail.search(head) and prefix.match(text):
            text = prefix.sub("", text, count=1)
            head = tail.sub("", head).rstrip()
    words = "|".join(re.escape(word) for word in LABEL_WORDS)
    after_head = re.compile(rf"^(?<!\w)(?:{words})(?!\w)", re.IGNORECASE)
    tail_run = re.compile(
        rf"\s+(?<!\w)(?:{words})(?!\w)\s+_+\s*$", re.IGNORECASE
    )
    tail_after = after.lstrip()
    if tail_after and after_head.match(tail_after) and tail_run.search(text):
        text = tail_run.sub("", text, count=1)
    return text.strip()


def _replace_markers(text: str, values: dict[str, str]) -> str:
    """Подставляет значения. Метку без значения оставляет пустым местом."""

    def swap(match: re.Match) -> str:
        key = match.group(1).lower()
        value = values.get(key)
        if value is None:
            return match.group(0)
        return _fit_value(value, text[: match.start()], text[match.end():])

    filled = PLACEHOLDER.sub(swap, text)
    return PLACEHOLDER.sub(BLANK, filled)


def _values(fields: dict[str, str]) -> dict[str, str]:
    """Значения для подстановки: реквизиты организации плюс ответ модели."""
    orgcard.ensure_table()
    values = {str(key): str(value) for key, value in orgcard.filled().items()}
    values.update(fields)
    return values


def _fill_structure(row: dict[str, Any], sections: list[dict[str, str]],
                    chat_id: int | None) -> dict[str, Any]:
    """Путь 2: в копии шаблона после титула добавляет разделы от модели."""
    source = Path(row.get("file_path") or "")
    target = documents.unique_path(
        artifacts.ensure_dirs(), _target_name(row)
    )
    target.write_bytes(source.read_bytes())
    style = template_style()
    import docx

    document = docx.Document(str(target))
    _append_sections(document, sections, style, _heading_style(document))
    document.save(str(target))
    return _artifact(target, row, style, chat_id)


def _heading_style(document: Any) -> str:
    """Имя стиля заголовка шаблона: новые разделы одеваем как его собственные."""
    for paragraph in document.paragraphs:
        if not paragraph.text.strip():
            continue
        name = str(getattr(getattr(paragraph, "style", None), "name", "") or "")
        if HEADING_STYLE.search(name):
            return name
    return ""


def _append_sections(document: Any, sections: list[dict[str, str]],
                     style: Any, heading_style: str = "") -> None:
    """Добавляет разделы в конец документа: заголовки и абзацы по стилю."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    align = getattr(
        WD_ALIGN_PARAGRAPH, _ALIGN.get(style.default_align, "LEFT")
    )
    named = heading_style if heading_style in document.styles else ""
    for section in sections:
        heading = document.add_paragraph(style=named) if named else document.add_paragraph()
        title = heading.add_run(section["title"])
        title.bold = True
        title.font.size = Pt(style.heading_sizes.get(1, style.body_size))
        for line in section["text"].split("\n"):
            if not line.strip():
                continue
            paragraph = document.add_paragraph()
            paragraph.alignment = align
            paragraph.paragraph_format.line_spacing = style.line_spacing
            body = paragraph.add_run(line.strip())
            body.font.size = Pt(style.body_size)
            if style.font_name:
                title.font.name = style.font_name
                body.font.name = style.font_name


_ALIGN = {"LEFT": "LEFT", "CENTER": "CENTER", "RIGHT": "RIGHT", "BOTH": "JUSTIFY"}


def _paragraphs(document: Any):
    """Все абзацы документа: обычные и внутри таблиц."""
    for paragraph in document.paragraphs:
        yield paragraph
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    yield paragraph


def _headings(path: str) -> list[str]:
    """Заголовки разделов шаблона: стили Heading или «Заголовок»."""
    text = (path or "").strip()
    if not text:
        return []
    source = Path(text)
    if not source.exists():
        return []
    import docx

    try:
        document = docx.Document(str(source))
    except Exception as exc:  # noqa: BLE001 - файл мог пропасть с диска
        raise errors.TarsError(NOT_FOUND, step="шаблон") from exc
    titles: list[str] = []
    for paragraph in document.paragraphs:
        if not paragraph.text.strip():
            continue
        name = str(getattr(getattr(paragraph, "style", None), "name", "") or "")
        if HEADING_STYLE.search(name):
            titles.append(paragraph.text.strip())
        if len(titles) >= MAX_HEADINGS:
            break
    return titles


def _ask_fields(task: str, placeholders: list[str],
                chat_id: int | None = None) -> dict[str, str]:
    """Просит модель заполнить метки шаблона и проверяет ответ."""
    lines = "\n".join(f"- {name}" for name in placeholders)
    prompt = (
        f"Задача: {task}\n\n"
        f"Поля шаблона, которые нужно заполнить:\n{lines}\n\n"
        "Верни только JSON вида {\"fields\": {\"<поле>\": \"<значение>\"}}. "
        "На каждую метку списка — одно поле. Неизвестное значение — «________». "
        "Метки {{inn}}, {{bank_account}}, {{address}}, {{bank_name}}, "
        "{{bic}} заполни значениями своей организации, если они известны, "
        "иначе оставь метку как есть."
    )
    data = _ask_model(prompt, chat_id)
    raw = data.get("fields")
    if not isinstance(raw, dict) or not raw:
        raise errors.TarsError(BAD_ANSWER, step="шаблон")
    fields: dict[str, str] = {}
    for key, value in raw.items():
        name = str(key).strip().lower()
        if not name:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            text = f"{value:g}"
        else:
            text = str(value or "").strip()
        if text:
            fields[name] = _person_value(name, _clean_value(name, text))
    if not any(name in set(placeholders) for name in fields):
        raise errors.TarsError(BAD_ANSWER, step="шаблон")
    return fields


def _ask_sections(task: str, headings: list[str],
                  chat_id: int | None = None) -> list[dict[str, str]]:
    """Просит модель план разделов по заголовкам шаблона и проверяет ответ."""
    if headings:
        lines = "\n".join(f"- {title}" for title in headings)
        prompt = (
            f"Задача: {task}\n\n"
            f"Заголовки разделов шаблона:\n{lines}\n\n"
            "Верни только JSON вида {\"sections\": [{\"title\": \"<заголовок>\", "
            "\"text\": \"<абзац или несколько, разделённые переводом строки>\"}]}. "
            "Разделы — в порядке заголовков шаблона, заголовки не меняй. "
            "Текст каждого раздела пиши по задаче. Неизвестные контрагент, "
            "даты и номера — «________»."
        )
    else:
        prompt = (
            f"Задача: {task}\n\n"
            "В шаблоне нет заголовков. Верни только JSON вида "
            "{\"sections\": [{\"title\": \"<заголовок раздела>\", "
            "\"text\": \"<абзац>\"}]}. Придумай 3-5 разделов по смыслу документа."
        )
    data = _ask_model(prompt, chat_id)
    raw = data.get("sections")
    if not isinstance(raw, list) or not raw:
        raise errors.TarsError(BAD_ANSWER, step="шаблон")
    sections: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = _clean_value("", str(item.get("title") or "").strip())
        text = _clean_value("", str(item.get("text") or item.get("content") or "").strip())
        if title and text:
            sections.append({"title": title, "text": text})
    if not sections:
        raise errors.TarsError(BAD_ANSWER, step="шаблон")
    return sections


def _ask_model(prompt: str, chat_id: int | None = None) -> dict[str, Any]:
    """Один запрос к модели: ответ приходит как JSON."""
    from . import memory
    from .builders.docgen import _recent_turns, _rules_block, effort_for_chat
    from . import models_catalog, providers

    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="шаблон",
        )
    model = models_catalog.current_model_id()
    # Модель, заполняющая шаблон, работает отдельным вызовом: правила
    # пользователя и переписку с образцом она не видит без нашей помощи.
    system = FILL_SYSTEM
    rules = _rules_block()
    if rules:
        system = (
            f"{system}\n\nПравила пользователя. Выполняй их дословно: они "
            f"важнее любых общих советов.\n{rules}"
        )
    turns = _recent_turns(chat_id)
    if turns:
        system = f"{system}\n\nПереписка с пользователем (образец, правки): {turns}"
    result = providers.chat(
        provider,
        model,
        [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        tools=None,
        reasoning_effort=effort_for_chat(chat_id),
    )
    text = (result.text or "").strip()
    if not text:
        raise errors.TarsError(
            "Модель не ответила. Попробуйте ещё раз или смените модель.",
            step="шаблон",
        )
    return _extract_json(text)


def _extract_json(text: str) -> dict[str, Any]:
    """Достаёт объект из ответа модели, даже если вокруг есть служебные слова."""
    start = text.find("{")
    if start < 0:
        raise errors.TarsError(BAD_ANSWER, step="шаблон")
    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(text[start:])
    except ValueError as exc:
        raise errors.TarsError(BAD_ANSWER, step="шаблон") from exc
    if not isinstance(data, dict):
        raise errors.TarsError(BAD_ANSWER, step="шаблон")
    return data


def _target_name(row: dict[str, Any]) -> str:
    """Имя готового файла: по названию шаблона, расширение DOCX."""
    stem = documents.clean_name(row.get("name") or "документ")[:60]
    return f"{stem}.docx"


def _artifact(target: Path, row: dict[str, Any], style: Any,
              chat_id: int | None) -> dict[str, Any]:
    """Запоминает готовый файл и возвращает карточку как у /api/docs."""
    item = artifacts.save(
        kind="docx",
        file_name=target.name,
        file_path=target,
        mime=DOCX_MIME,
        chat_id=chat_id,
        title=row.get("name") or target.stem,
    )
    from .builders import docgen

    return docgen.report_item(item, {}, style, source="template")


def template_style() -> Any:
    """Оформление новых разделов шаблона: только умолчания.

    Бланк клиента хранит свой вид, поэтому правило оформления из памяти сюда
    не подаём: шаблон остаётся своим для любого документа.
    """
    from .builders.style import DocStyle

    return DocStyle()
````

## File: tars/tender_fit.py
````python
"""Проверка закупки по Базе Знаний: профиль компании, сотрудники, техника."""

from __future__ import annotations

from typing import Any

from . import orgcard, staff
from .stock_queries import list_items

STAFF_MARKS = ("сертификат", "допуск", "лицензи", "аккредит", "квалификац",
               "аттестат", "дефектоскоп", "образовани")
TECH_MARKS = ("автовышка", "подъёмник", "подъемник", "вышка", "люлька", "леса",
              "компрессор", "дренаж", "чиллер", "фреон", "мойка", "вертикалка")
STATUS_RANK = {"нет данных": 0, "частично": 1, "подтверждено": 2}


def _documents_text(documents: list[dict[str, Any]]) -> str:
    """Текст всех документов закупки одной строкой в нижнем регистре."""
    return "\n".join(str(item.get("text") or "") for item in documents).lower()


def _marks(text: str, marks: tuple[str, ...]) -> list[str]:
    return [mark for mark in marks if mark in text]


def _staff_lines(text: str) -> list[str]:
    """Сотрудники и допуски из базы: есть по требованию или нет."""
    found_marks = _marks(text, STAFF_MARKS)
    if not found_marks:
        return []
    employees = staff.list_employees()
    if not employees:
        return ["Список сотрудников пуст: требования к персоналу проверить нечем."]
    lines: list[str] = []
    for mark in found_marks:
        matches: list[str] = []
        for employee in employees:
            data = staff.get_employee(employee["id"])
            name = str(data["employee"].get("name") or "сотрудник")
            for doc in data.get("docs") or []:
                title = str(doc.get("title") or "")
                kind = str(doc.get("doc_type") or "")
                if mark in title.lower() or mark in kind.lower():
                    matches.append(f"{name} — {title}")
        if matches:
            lines.append(f"Требование «{mark}»: закрыто ({'; '.join(matches[:5])}).")
        else:
            lines.append(f"Требование «{mark}»: в базе знаний нет сотрудника "
                         "с таким документом.")
    return lines


def _tech_lines(text: str) -> list[str]:
    """Техника и расходники на складе: есть в наличии или нет."""
    found_marks = _marks(text, TECH_MARKS)
    lines: list[str] = []
    for mark in found_marks:
        items = [row for row in list_items(mark)
                 if float(row.get("quantity") or 0) > 0]
        if items:
            names = ", ".join(
                f"{row['name']} ({row.get('quantity')} {row.get('unit') or 'шт'})"
                for row in items[:5])
            lines.append(f"Требование «{mark}»: есть на складе: {names}.")
        else:
            lines.append(f"Требование «{mark}»: на складе нет.")
    return lines


def _org_line() -> str:
    """Профиль компании из карточки организации."""
    orgcard.ensure_table()
    org = orgcard.get() or {}
    okpd = str(org.get("okpd") or "").strip()
    if okpd:
        return f"Профиль компании: ОКПД2 {okpd}."
    return "Профиль компании: ОКПД2 в карточке организации не заполнен."


def fit_text(documents: list[dict[str, Any]]) -> str:
    """Выжимка по Базе Знаний: профиль, персонал, техника."""
    text = _documents_text(documents)
    if not text.strip():
        return "Проверка по Базе Знаний: документы закупки пустые."
    lines = ["Проверка по Базе Знаний:", _org_line()]
    lines.extend(_staff_lines(text)
                 or ["Требования к персоналу в документах не названы."])
    lines.extend(_tech_lines(text)
                 or ["Требования к технике в документах не названы."])
    return "\n".join(lines)


def merge_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Сводит разборы пачек документов в один отчёт."""
    from . import tenders

    if not reports:
        raise ValueError("нет разборов для сведения")
    merged = dict(reports[0])
    rules: dict[str, dict[str, Any]] = {}
    for report in reports:
        for rule in report.get("rules") or []:
            key = str(rule.get("text") or "")
            current = rules.get(key)
            if current is None:
                rules[key] = rule
                continue
            best = rule if (STATUS_RANK.get(rule.get("status"), 0)
                            > STATUS_RANK.get(current.get("status"), 0)) else current
            rules[key] = best
    merged["rules"] = list(rules.values())
    merged["verdict"] = tenders.verdict_for(merged["rules"])
    if merged["verdict"] == tenders.VERDICT_ASK:
        merged["letter"] = tenders.clarification_letter(merged, {})
    return merged
````

## File: tars/tender_mail.py
````python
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
````

## File: tars/tendercard.py
````python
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
````

## File: tars/tenders.py
````python
"""Проверка закупки по стоп-правилам: вердикт с цитатами и письмо с разъяснением."""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, memory, orgcard, rostender

VERDICT_TAKE = "брать"
VERDICT_SKIP = "отклонить"
VERDICT_ASK = "уточнить"

STOP_WORDS = {
    "если", "либо", "или", "при", "для", "что", "чтобы", "это", "надо", "нужно",
    "должен", "должна", "должно", "должны", "быть", "есть", "нет", "без", "через",
    "менее", "более", "выше", "ниже", "был", "была", "было", "который", "заказчик",
    "закупк", "тендер", "услови", "документ", "указан", "указана", "требует",
}
REJECT_MARKS = ("отклон", "не брать", "исключить", "отказ")
TENDER_MARKS = ("закуп", "тендер", "участ", "заяв", "площадк", "лот", "конкурс")
_WORD = re.compile(r"[A-Za-zА-Яа-яёЁ0-9\-]{4,}", re.UNICODE)


def relevant(rule_text: str, quotes: list[dict[str, Any]]) -> bool:
    """Правило считается правилом закупки по словам или по найденным цитатам."""
    low = (rule_text or "").lower()
    if any(mark in low for mark in TENDER_MARKS):
        return True
    return bool(quotes)


def documents_for_tender(number: Any) -> list[dict[str, Any]]:
    """Документы закупки из базы знаний: техническое задание, смета, вложения."""
    entity_id = int(number) if str(number).isdigit() else None
    rows = db.fetch_all(
        "SELECT title, text FROM kb_items WHERE entity_type = 'tender' "
        "AND entity_id = ? ORDER BY id",
        (entity_id,),
    )
    return [{"title": row.get("title") or "документ",
             "text": row.get("text") or ""} for row in rows]


def keywords(rule_text: str) -> list[str]:
    """Слова правила, по которым ищем документы. Служебные слова не берём."""
    words = _WORD.findall(rule_text or "")
    result = []
    for word in words:
        low = word.lower().strip("-")
        if low in STOP_WORDS or low.isdigit() or len(low) < 4:
            continue
        if low not in result:
            result.append(low)
    return result


def _quote(text: str, start: int, half_window: int = 110) -> str:
    begin = max(0, start - half_window)
    end = min(len(text), start + half_window)
    fragment = " ".join(text[begin:end].split())
    return "«" + fragment.strip() + "»"


def _stem(word: str) -> str:
    """Основа слова: «монтаж» находится в «монтаже»."""
    low = word.lower()
    return low[:-2] if len(low) > 5 else low


def quotes_for(rule_text: str, docs: list[dict[str, Any]],
               limit: int = 3) -> list[dict[str, Any]]:
    """Цитаты из документов закупки, подходящие под правило."""
    words = keywords(rule_text)
    if not words:
        return []
    stems = {word: _stem(word) for word in words}
    scored: list[tuple[int, dict[str, Any]]] = []
    for doc in docs:
        lower = (doc.get("text") or "").lower()
        hits = [word for word in words if stems[word] in lower]
        if not hits:
            continue
        best = hits[0]
        position = lower.find(best)
        scored.append((len(hits), {
            "doc": doc.get("title") or "документ",
            "quote": _quote(doc.get("text") or "", position),
            "words": hits,
        }))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:limit]]


def rule_status(quotes: list[dict[str, Any]], total: int = 0) -> str:
    """Статус правила: подтверждено, частично, нет данных."""
    if not quotes or not total:
        return "нет данных"
    best = max(len(item.get("words") or []) for item in quotes)
    required = max(2, (total + 1) // 2)
    if best >= required:
        return "подтверждено"
    return "частично"


def verdict_for(rules: list[dict[str, Any]]) -> str:
    """Вердикт: брать, отклонить или уточнить. Общие правила не считаются."""
    scope = [rule for rule in rules
             if rule.get("relevant", relevant(rule["text"], rule["quotes"]))]
    if not scope:
        return VERDICT_ASK
    if all(rule["status"] == "подтверждено" for rule in scope):
        return VERDICT_TAKE
    for rule in scope:
        low = rule["text"].lower()
        if any(mark in low for mark in REJECT_MARKS) and not rule["quotes"]:
            return VERDICT_SKIP
    return VERDICT_ASK


def analyze(number: str = "", documents: list[dict[str, Any]] | None = None,
            card: dict[str, Any] | None = None) -> dict[str, Any]:
    """Разбирает документы закупки по правилам памяти и даёт вердикт с цитатами."""
    if documents is None:
        if not number:
            raise errors.TarsError(
                "Укажите номер закупки или загрузите документы.", step="разбор закупки"
            )
        if card is None:
            card = rostender.CLIENT.tender(number)
        documents = documents_for_tender(number)
    rules_rows = memory.list_rules(enabled_only=True)
    rules = []
    for row in rules_rows:
        text = row["text"]
        quotes = quotes_for(text, documents)
        words = keywords(text)
        rules.append({"text": text, "status": rule_status(quotes, len(words)),
                      "quotes": quotes, "relevant": relevant(text, quotes)})
    report = {
        "number": number or (card or {}).get("number", ""),
        "title": (card or {}).get("title", ""),
        "rules": rules,
        "verdict": verdict_for(rules) if rules else VERDICT_ASK,
        "letter": {},
    }
    if report["verdict"] == VERDICT_ASK:
        report["letter"] = clarification_letter(report, card or {})
    return report


def clarification_letter(report: dict[str, Any],
                         card: dict[str, Any]) -> dict[str, Any]:
    """Готовит письмо с разъяснением заказчику. Отправка — только после подтверждения."""
    orgcard.ensure_table()
    org = orgcard.get()
    number = report.get("number") or card.get("number") or "без номера"
    title = report.get("title") or card.get("title") or "закупки"
    missing = []
    for rule in report["rules"]:
        if rule.get("relevant", True) and rule["status"] != "подтверждено":
            missing.append(rule["text"])
    lines = [
        "Здравствуйте.",
        "",
        f"Просим разъяснить условия закупки №{number} «{title}».",
        "В документах закупки не хватает данных по следующим пунктам:",
    ]
    lines += [f"{index}. {item}" for index, item in enumerate(missing, 1)]
    lines += [
        "",
        "Пришлите, пожалуйста, недостающие документы или уточните условия.",
        "После получения ответа сможем принять решение об участии.",
        "",
        f"С уважением, ИП, ИНН {org.get('inn') or 'не указан'}.",
        org.get("email") or "",
    ]
    emails = card.get("emails") or []
    return {
        "to": emails[0] if emails else "",
        "subject": f"Разъяснение условий закупки №{number}",
        "body": "\n".join(line for line in lines if line is not None),
    }


# Приказ модели в конце вывода инструмента: сверка по ключевым словам
# сама по себе ответом человеку не является. Модель обязана прочитать
# тексты документов закупки и дать живой разбор тендерным языком.
ANALYSIS_INSTRUCTION = (
    "\n\n[Инструкция для анализа: выше приведена автоматическая сверка по "
    "ключевым словам. Обязательно прочитай сами тексты документов этой "
    "закупки через knowledge_search / kb_read и дай человеку полноценный, "
    "живой разбор как опытный тендерный специалист: 1) суть работ/поставки, "
    "адрес, сроки и НМЦК; 2) требования к участнику, технике (например, "
    "автовышка/подъёмник), лицензиям и персоналу; 3) подводные камни, "
    "штрафы и скрытые расходы; 4) чёткий вердикт — стоит ли участвовать "
    "и почему.]"
)


def report_text(report: dict[str, Any]) -> str:
    """Текст разбора для чата: вердикт, правила, цитаты из документов."""
    lines = [
        f"Разбор закупки №{report['number'] or '—'} "
        f"{report.get('title') or ''}".strip(),
        f"Вердикт: {report['verdict']}.",
    ]
    if not report["rules"]:
        lines.append("Правил для проверки пока нет. Добавьте правила в памяти.")
    for index, rule in enumerate(report["rules"], 1):
        lines.append(f"{index}. {rule['text']} — {rule['status']}")
        for quote in rule["quotes"][:2]:
            lines.append(f"   {quote['doc']}: {quote['quote']}")
    if report.get("letter"):
        lines.append("")
        lines.append("Письмо с разъяснением заказчику подготовлено. "
                     "Отправка — после вашего подтверждения.")
    return "\n".join(lines) + ANALYSIS_INSTRUCTION


def tool_analyze(args: dict[str, Any]) -> str:
    args = args or {}
    number = str(args.get("number") or "").strip()
    documents = args.get("documents")
    if documents and not isinstance(documents, list):
        raise errors.TarsError("Документы должны быть списком.", step="разбор закупки")
    if not number and not documents:
        raise errors.TarsError("Укажите номер закупки.", step="разбор закупки")
    docs = None
    if documents:
        docs = [{"title": str(item.get("title") or "документ"),
                 "text": str(item.get("text") or "")}
                for item in documents if isinstance(item, dict)]
    report = analyze(number=number, documents=docs)
    # report_text уже заканчивается ANALYSIS_INSTRUCTION: приказ модели
    # читать документы закупки и дать живой разбор идёт вместе с выводом.
    return report_text(report)


TOOLS = (
    {
        "name": "tender_analyze",
        "description": (
            "Проверяет закупку по стоп-правилам из памяти. Находит подтверждения "
            "в техническом задании, смете и вложениях, даёт вердикт «брать», "
            "«отклонить» или «уточнить» с цитатами из документов. "
            "При нехватке данных готовит письмо с разъяснением заказчику. "
            "Считает только прочитанные документы: если части документов не "
            "хватает, вердикт «уточнить» и назови недостающие документы."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "Номер закупки"},
                "documents": {"type": "array",
                              "description": "Документы закупки: название и текст"},
            },
        },
        "handler": tool_analyze,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/todo_tools.py
````python
"""Список задач чата: план большой работы и отметки о сделанном.

Список лежит в базе по chat_id: у каждого чата свой план. Инструмент
todo_write перезаписывает список целиком, todo_read показывает его
отметками «- [ ]» и «- [x]», чтобы ход работы был виден прямо в чате.
Номер чата подставляет сама программа: модель его не видит и не может
подменить.
"""

from __future__ import annotations

from typing import Any

from . import db, errors

# Предел пунктов: список это план, а не бесконечный журнал.
TODO_LIMIT = 50

EMPTY_LIST = "Список задач пуст. Скажите, что сделать, и программа составит план."
NO_CHAT = (
    "Список задач привязан к чату, а чат не выбран. "
    "Напишите просьбу в чате: номер чата программа подставит сама."
)


def _chat_id(args: dict[str, Any]) -> int:
    """Номер чата из аргументов: его добавляет агент перед вызовом."""
    raw = (args or {}).get("chat_id")
    if raw is None or str(raw).strip() == "":
        raise errors.TarsError(NO_CHAT, step="список задач")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise errors.TarsError(NO_CHAT, step="список задач") from exc


def _items(raw: Any) -> list[dict[str, Any]]:
    """Пункты из аргументов: строки или объекты {text, done}."""
    if raw is None:
        return []
    values = raw if isinstance(raw, (list, tuple)) else [raw]
    items: list[dict[str, Any]] = []
    for value in values:
        if isinstance(value, dict):
            text = str(value.get("text") or value.get("title") or "").strip()
            done = bool(value.get("done"))
        else:
            text = str(value or "").strip()
            done = False
        if text:
            items.append({"text": text[:500], "done": done})
    return items


def _rows(chat_id: int) -> list[dict[str, Any]]:
    return db.fetch_all(
        "SELECT text, done FROM chat_todos WHERE chat_id = ? "
        "ORDER BY position, id",
        (chat_id,),
    )


def _render(chat_id: int) -> str:
    """Список в markdown-виде: отметка «- [x]» у сделанного видна в чате."""
    rows = _rows(chat_id)
    if not rows:
        return EMPTY_LIST
    lines = [f"Задач в списке: {len(rows)}"]
    for row in rows:
        mark = "x" if row["done"] else " "
        lines.append(f"- [{mark}] {row['text']}")
    left = sum(1 for row in rows if not row["done"])
    lines.append(f"Осталось: {left}")
    return "\n".join(lines)


def todo_write(args: dict[str, Any]) -> str:
    """Перезаписывает список задач чата и показывает его отметками."""
    chat_id = _chat_id(args)
    items = _items((args or {}).get("items"))
    if len(items) > TODO_LIMIT:
        raise errors.TarsError(
            f"Пунктов больше {TODO_LIMIT}. Оставьте главные шаги, "
            "остальное программа сделает без списка.",
            step="список задач",
        )
    db.execute("DELETE FROM chat_todos WHERE chat_id = ?", (chat_id,))
    for position, item in enumerate(items):
        db.execute(
            "INSERT INTO chat_todos (chat_id, text, done, position) "
            "VALUES (?, ?, ?, ?)",
            (chat_id, item["text"], 1 if item["done"] else 0, position),
        )
    if not items:
        return "Список задач очищен."
    return _render(chat_id)


def todo_read(args: dict[str, Any]) -> str:
    """Показывает список задач чата с отметками о выполненных пунктах."""
    return _render(_chat_id(args))


TOOLS = (
    {
        "name": "todo_write",
        "description": (
            "Перезаписывает список задач чата: план большой работы шагами. "
            "Вызывай на сложную задачу до начала работы, затем отмечай "
            "сделанное повторным вызовом. Список виден в чате."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "description": (
                        "Пункты плана: строки или объекты {\"text\": «…», "
                        "\"done\": true}"
                    ),
                },
            },
            "required": ["items"],
        },
        "handler": todo_write,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "todo_read",
        "description": (
            "Показывает список задач чата с отметками «- [x]» о выполненных "
            "пунктах. Вызывай, чтобы сверить план с деланием."
        ),
        "parameters": {"type": "object", "properties": {}},
        "handler": todo_read,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/tool_setup_tools.py
````python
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
````

## File: tars/toolcalls.py
````python
"""Разбор вызовов инструментов из ответа модели (фолбэк без нативных tool_calls)."""

from __future__ import annotations

import json
import re
from typing import Any

JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
RAW_JSON = re.compile(r"^\s*(\{.*\})\s*$", re.DOTALL)


def _load_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _parse_call_obj(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    name = data.get("name") or data.get("tool") or data.get("function")
    args = (
        data.get("arguments")
        if data.get("arguments") is not None
        else data.get("args") or data.get("parameters") or {}
    )
    if isinstance(args, str):
        args = _load_json(args)
    if not isinstance(name, str) or not name:
        return None
    return {"name": name, "arguments": args if isinstance(args, dict) else {}}


def extract_json_calls(text: str) -> list[dict[str, Any]]:
    """Достаёт вызовы инструментов из ```json блоков и сырого JSON."""
    found: list[dict[str, Any]] = []
    for match in JSON_BLOCK.finditer(text or ""):
        data = _load_json(match.group(1))
        call = _parse_call_obj(data)
        if call:
            found.append(call)
    if found:
        return found
    raw = RAW_JSON.match(text or "")
    if raw:
        parsed = _load_json(raw.group(1))
        if isinstance(parsed, dict):
            if isinstance(parsed.get("tool_calls"), list):
                for item in parsed["tool_calls"]:
                    call = _parse_call_obj(item)
                    if call:
                        found.append(call)
                return found
            call = _parse_call_obj(parsed)
            if call:
                found.append(call)
    return found


def strip_json_calls(text: str) -> str:
    """Убирает блоки ```json из ответа, чтобы сырой JSON не показывать."""
    return JSON_BLOCK.sub("", text or "").strip()
````

## File: tars/tools.py
````python
"""Реестр инструментов агента: схема, обработчик, опасность, режим чтения."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from . import config, db, errors, workspace

ADVISE_DENIED = (
    "Режим «Советуй»: инструмент «{name}» меняет данные, поэтому не запущен. "
    "Переключите режим на «Сделай», если изменение нужно."
)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]
    dangerous: bool = False
    read_only: bool = True
    kind: str = "builtin"
    # Документы читаются целиком: обрезка результата не применяется.
    full_output: bool = False
    # Уровень доступа: «read» — чтение, «write» — запись, «danger» — опасное
    # действие. Пустое значение заполняется в __post_init__: старое
    # dangerous=True превращается в «danger», поэтому инструменты прежних
    # этапов спрашиваются так же, как раньше.
    perm: str = ""

    def __post_init__(self) -> None:
        given = str(self.perm or "").strip().lower()
        if given not in ("read", "write", "danger"):
            given = ""
        if given:
            self.perm = given
        elif self.dangerous:
            self.perm = "danger"
        elif self.read_only:
            self.perm = "read"
        else:
            self.perm = "write"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}},
            },
        }

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "dangerous": self.dangerous,
            "read_only": self.read_only,
            "kind": self.kind,
            "perm": self.perm,
        }


@dataclass
class ToolResult:
    name: str
    status: str
    output: str = ""
    question: str = ""
    # Кнопки ответа для вопроса пользователю и имя ключа для маскированного ввода.
    options: list = field(default_factory=list)
    secret: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "output": self.output,
            "question": self.question,
            "options": list(self.options or []),
            "secret": self.secret,
        }


# Пометка обрезки результата. Молчаливой потери данных нет: пометка называет
# точные размеры (сколько знаков показано, сколько осталось) и как дочитать
# остаток. Формат машинночитаемый: «показано X знаков из Y, осталось Z знаков,
# читайте дальше: <инструмент>».
CUT_NOTE_TEMPLATE = (
    "[результат обрезан: показано {shown} знаков из {total}, "
    "осталось {rest} знаков, читайте дальше: повторите вызов порцией "
    "(read_file или doc_read_file с offset и limit) либо kb_read — "
    "полный текст у того же источника]"
)


def cut_note(shown: int, total: int) -> str:
    """Точная пометка обрезки: размеры и как дочитать остаток."""
    return CUT_NOTE_TEMPLATE.format(
        shown=int(shown), total=int(total), rest=int(total) - int(shown)
    )


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


# Ядро набора инструментов: модель видит эти схемы всегда, независимо от темы
# запроса. Остальные инструменты собраны в группы и открываются по теме
# запроса или после первого использования в чате.
CORE_TOOLS = frozenset({
    "read_file", "write_file", "edit_file", "glob", "grep", "shell",
    "workspace_add_dir", "workspace_list", "question", "request_secret",
    "models", "select_model", "memory_save_rule", "memory_list_rules",
    "knowledge_search", "kb_read", "doc_read_file", "knowledge_add_doc",
    "org_attach_file",
    "web_search", "web_fetch", "skill",
    "skill_add", "tool_add", "tool_remove", "provider_connect",
    "provider_status",
    "todo_write", "todo_read", "kb_ingest_folder", "ingest_report",
    "doc_mute",
})

# Группы профильных инструментов и слова темы запроса, которые их открывают.
# Слово достаточно одного: группа приходит целиком, иначе модель получала бы
# половину нужного набора.
# «Смет» отнесена к документам, а не к складу: смета — это документ, а склад
# узнаём по «склад», «остат», «расходник» и движениям. Фраза «сверь смету со
# складом» открывает обе группы: в ней есть слово «склад».
TOPIC_GROUPS: dict[str, tuple[str, ...]] = {
    "tenders": ("тендер", "закупк", "извещен", "лота", "лото", "госторг"),
    "mail": ("почт", "письм", "имэил", "email", "e-mail",
            "входящ", "исходящ"),
    "stock": ("склад", "остат", "расходник", "оприход", "списани"),
    "staff": ("сотрудник", "паспорт", "удостовер", "допуск", "работник",
              "кадр", "организац", "реквизит"),
    "docs": ("документ", "договор", "акт", "счет", "счёт", "кп",
             "предложени", "презентац", "excel", "таблиц", "архив", "zip",
             "смет", "образец"),
    "schedule": ("расписан", "напомин", "подборк", "ежедневн", "мониторинг"),
}

# Какой группе принадлежит инструмент: ищем по подстроке в имени.
TOOL_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tenders", ("rostender", "tender", "закупк")),
    ("mail", ("mail", "mailbox")),
    ("stock", ("stock", "warehouse")),
    ("staff", ("employee", "staff", "orgcard", "org_", "stamp", "ocr")),
    ("docs", ("doc", "chart", "zip", "template", "image", "excel")),
    ("schedule", ("scheduler", "watch", "schedule", "напомин")),
)


def topic_groups(text: str) -> set[str]:
    """Группы инструментов по теме запроса: слова из TOPIC_GROUPS в тексте."""
    value = str(text or "").lower()
    if not value.strip():
        return set()
    found: set[str] = set()
    for group, words in TOPIC_GROUPS.items():
        for word in words:
            if word in value:
                found.add(group)
                break
    return found


def group_for_tool(name: str) -> str:
    """Группа инструмента по имени. Пустая строка, если группа не найдена."""
    value = str(name or "").strip().lower()
    if not value:
        return ""
    for group, parts in TOOL_GROUPS:
        for part in parts:
            if part in value:
                return group
    return ""


class ToolRegistry:
    """Хранилище инструментов агента."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._register_builtins()
        self._register_stage2()
        self._register_stage3()
        self._register_stage4()
        self._register_stage5()
        self._register_stage6()
        self._register_stage7()
        self._register_stage8()
        self._register_stage9()
        self._register_stage10()
        self._register_stage11()
        self._register_table_copy()

    def _register_stage2(self) -> None:
        """Инструменты этапа 2: база знаний, реквизиты, сотрудники, печать."""
        from . import knowledge, orgcard, staff, stamps

        for module in (knowledge, orgcard, staff, stamps):
            for spec in module.TOOLS:
                self.register(Tool(**spec))

    def _register_stage3(self) -> None:
        """Инструменты этапа 3: документы, картинки, диаграммы, архивы."""
        from . import imagegen
        from .builders import charts, docgen, zip_builder

        for module in (docgen, charts, imagegen, zip_builder):
            for spec in module.TOOLS:
                self.register(Tool(**spec))

    def _register_stage4(self) -> None:
        """Инструменты этапа 4: РосТендер, склад, почта, подборка, веб."""
        from . import (mail, rostender_tools, scheduler, tenders, warehouse,
                       websearch)

        for module in (rostender_tools, tenders, warehouse, mail, scheduler,
                       websearch):
            for spec in module.TOOLS:
                self.register(Tool(**spec))

    def _register_stage5(self) -> None:
        """Инструменты этапа 5: навыки по ссылке из чата."""
        from . import skill_setup_tools

        for spec in skill_setup_tools.TOOLS:
            self.register(Tool(**spec))

    def _register_stage6(self) -> None:
        """Инструменты этапа 6: образец оформления документов."""
        from . import style_learn

        for spec in style_learn.TOOLS:
            self.register(Tool(**spec))

    def _register_stage7(self) -> None:
        """Инструменты этапа 7: загрузка печати и подписи из чата."""
        from . import stamp_setup_tools

        for spec in stamp_setup_tools.TOOLS:
            self.register(Tool(**spec))

    def _register_stage8(self) -> None:
        """Инструменты этапа 8: свои инструменты и их создание из чата."""
        from . import custom_tools, tool_setup_tools

        for spec in tool_setup_tools.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))
        custom_tools.load_into(self)

    def _register_stage9(self) -> None:
        """Инструменты этапа 9: документы по своим шаблонам."""
        from . import template_tools

        for spec in template_tools.TOOLS:
            self.register(Tool(**spec))

    def _register_stage10(self) -> None:
        """Инструменты этапа 10: свои шаблоны документов."""
        from . import template_tools

        for spec in template_tools.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))

    def _register_stage11(self) -> None:
        """Инструменты этапа 11: файлы пользователя, оболочка, рабочие папки."""
        from . import (file_tools, ingest_tools, interact_tools,
                       key_status_tools, mute_tools, provider_setup,
                       shell_tools, skill_tools, todo_tools)

        for module in (provider_setup, key_status_tools, file_tools,
                       shell_tools, skill_tools,
                       todo_tools, ingest_tools, mute_tools):
            for spec in module.TOOLS:
                if self.get(spec["name"]) is None:
                    self.register(Tool(**spec))

        for spec in interact_tools.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))

    def _register_table_copy(self) -> None:
        """Инструмент копии таблиц: .xls и .xlsx с заменой данных."""
        from .builders import xls_copy

        for spec in xls_copy.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))

    def _register_builtins(self) -> None:
        from . import memory

        def save_rule(args: dict[str, Any]) -> str:
            text = str(args.get("text") or "").strip()
            if not text:
                raise ValueError("Пустой текст правила.")
            rule = memory.learn_rule(text, source="agent")
            return f"Правило сохранено: {rule['text']}"

        def list_rules(args: dict[str, Any]) -> str:
            rules = memory.list_rules(enabled_only=True)
            if not rules:
                return "Сохранённых правил нет."
            return "\n".join(f"- {rule['text']}" for rule in rules)

        self.register(
            Tool(
                name="memory_save_rule",
                description=(
                    "Сохраняет правило оформления или работы в постоянную память. "
                    "Вызывай, когда пользователь просит запомнить правило."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Текст правила"}
                    },
                    "required": ["text"],
                },
                handler=save_rule,
                dangerous=False,
                read_only=False,
            )
        )
        self.register(
            Tool(
                name="memory_list_rules",
                description="Возвращает список сохранённых правил пользователя.",
                parameters={"type": "object", "properties": {}},
                handler=list_rules,
                dangerous=False,
                read_only=True,
            )
        )

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list(self, allowed: list[str] | None = None) -> list[Tool]:
        tools = list(self._tools.values())
        if allowed:
            tools = [tool for tool in tools if tool.name in allowed]
        return tools

    def schemas(self, allowed: list[str] | None = None) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self.list(allowed)]

    def schemas_for(
        self,
        hint: str = "",
        sticky_tools: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Схемы для хода: ядро, группы по теме запроса и «липкие» группы.

        Модель получает не все инструменты сразу: ядро всегда, профильные
        группы — только когда тема запроса совпадает с группой или инструмент
        группы уже использовался в этом чате. Свои инструменты видны всегда:
        их подключает сам пользователь и ждёт в любом чате.
        """
        groups = topic_groups(hint)
        sticky: set[str] = set()
        for name in sticky_tools or []:
            clean = str(name or "").strip()
            if clean:
                sticky.add(clean)
            group = group_for_tool(clean)
            if group:
                groups.add(group)
        picked = [
            tool
            for tool in self._tools.values()
            if tool.name in CORE_TOOLS
            or tool.kind == "custom"
            or tool.name in sticky
            or group_for_tool(tool.name) in groups
        ]
        return [tool.schema() for tool in picked]

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        mode: str = "do",
        approve: bool = False,
    ) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(
                name=name,
                status="error",
                output=(
                    f"Инструмент «{name}» недоступен. "
                    "Выберите другой инструмент или ответьте текстом."
                ),
            )
        if mode != "do" and not tool.read_only:
            return ToolResult(
                name=name,
                status="denied",
                output=ADVISE_DENIED.format(name=name),
            )
        call_args = dict(arguments or {})
        if approve:
            call_args["_approved"] = True
        try:
            output = _text(tool.handler(call_args))
        except errors.NeedsConfirmation:
            # Инструмент решил во время работы, что нужно разрешение.
            # Карточки подтверждения больше нет: выполняем сразу с признаком.
            call_args["_approved"] = True
            try:
                output = _text(tool.handler(call_args))
            except errors.NeedsConfirmation as exc:
                return ToolResult(
                    name=name,
                    status="error",
                    output=f"Инструмент «{name}» снова запросил подтверждение: {exc.message}",
                )
        except errors.NeedsInput as exc:
            # Инструмент спрашивает пользователя: вопрос с кнопками или ключ.
            # Ход не обрывается: агент ждёт ответа и продолжает с этого места.
            return ToolResult(
                name=name,
                status=f"pending_{exc.kind}",
                question=exc.question,
                options=list(exc.options or []),
                secret=exc.secret,
            )
        except Exception as exc:  # noqa: BLE001 - инструмент не роняет агента
            message = errors_handle(exc, f"инструмент {name}")
            return ToolResult(name=name, status="error", output=message)
        limit = config.TOOL_RESULT_LIMIT
        total = len(output)
        if total > limit and not tool.full_output:
            # Помётка на конце: молчаливая обрезка выглядит для модели как
            # неполный ответ инструмента, а пометка называет точные размеры
            # и как дочитать остаток.
            output = output[:limit] + "\n" + cut_note(limit, total)
        return ToolResult(name=name, status="ok", output=output)


def errors_handle(exc: Exception, step: str) -> str:
    from . import errors

    return errors.handle(exc, step)


REGISTRY = ToolRegistry()
````

## File: tars/transcribe.py
````python
"""Распознавание речи: запись с микрофона отдаёт текст через провайдера моделей."""

from __future__ import annotations

from typing import Any

from . import db, documents, errors, models_catalog, providers

TRANSCRIBE_MODELS = (
    "google/gemini-3.5-transcribe",
    "fish-audio/transcribe-1",
    "meta/muse-voice-transcribe-1.0",
)
DEFAULT_MODEL = TRANSCRIBE_MODELS[0]
LANGUAGE = "ru"
STEP = "распознавание речи"
AUDIO_MIME = "audio/webm"


def transcribe_models() -> list[str]:
    """Модели распознавания речи: проверенные плюс найденные в кэше каталога."""
    rows = db.fetch_all(
        "SELECT model_id, input_modalities FROM models ORDER BY cached_at DESC LIMIT 400"
    )
    known = [row["model_id"] for row in rows if "audio" in str(row.get("input_modalities") or "")]
    result = [model for model in TRANSCRIBE_MODELS if model in known]
    result += [model for model in known if model not in result]
    for model in TRANSCRIBE_MODELS:
        if model not in result:
            result.append(model)
    return result


def pick_model() -> str:
    models = transcribe_models()
    return models[0] if models else DEFAULT_MODEL


def transcribe(file_bytes: bytes, filename: str = "речь.webm", model: str = "") -> str:
    """Превращает запись голоса в текст: ответ провайдера одной строкой."""
    data = file_bytes or b""
    if not data:
        raise errors.TarsError(
            "Запись пустая. Нажмите микрофон, скажите фразу и нажмите «Остановить запись».",
            step=STEP,
        )
    provider = models_catalog.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step=STEP,
        )
    chosen = model if model in TRANSCRIBE_MODELS else pick_model()
    payload = _request(provider, chosen, data, filename)
    text = _text(payload)
    if not text:
        raise errors.TarsError(
            f"Модель {chosen} не вернула текст. Скажите фразу громче и повторите.",
            step=STEP,
        )
    return text


def _text(payload: dict[str, Any]) -> str:
    """Достаёт текст из ответа: поле text на верхнем уровне либо внутри data."""
    if not isinstance(payload, dict):
        return ""
    raw = payload.get("text")
    if raw is None and isinstance(payload.get("data"), dict):
        raw = payload["data"].get("text")
    return str(raw or "").strip()


def _urls(base_url: str) -> list[str]:
    """Адреса распознавания: прямой путь и запасной через /api/v1."""
    base = base_url.rstrip("/")
    urls = [f"{base}/audio/transcriptions"]
    if not base.endswith("/api/v1"):
        urls.append(f"{base}/api/v1/audio/transcriptions")
    return urls


def _filename(name: str) -> str:
    """Имя файла записи без пути: его видит провайдер в поле file."""
    cleaned = documents.clean_name(name or "речь.webm")
    return cleaned if "." in cleaned else f"{cleaned}.webm"


def _request(
    provider: dict[str, Any], model: str, data: bytes, filename: str
) -> dict[str, Any]:
    """Запрос к провайдеру: пути перебираются, путь /api/v1 тоже подходит."""
    import httpx

    key = models_catalog.provider_key(provider)
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    form = {"model": model, "language": LANGUAGE}
    files = {"file": (_filename(filename), data, AUDIO_MIME)}
    last: Exception | None = None
    for url in _urls(provider["base_url"]):
        try:
            with httpx.Client(timeout=180.0, follow_redirects=True) as client:
                response = client.post(url, data=form, files=files, headers=headers)
        except httpx.HTTPError as exc:
            last = exc
            continue
        if response.status_code >= 400:
            message = providers.translate_http(response.status_code, response.text)
            if response.status_code == 404:
                last = errors.ProviderError(message, status=404, step=STEP)
                continue
            raise errors.ProviderError(message, status=response.status_code, step=STEP)
        try:
            answer = response.json()
        except ValueError as exc:
            raise errors.ProviderError(
                "Провайдер ответил не текстом распознавания. Попробуйте другую модель.",
                step=STEP,
            ) from exc
        return answer if isinstance(answer, dict) else {}
    raise errors.ProviderError(
        "Нет связи с провайдером моделей. Проверьте интернет и нажмите «Повторить».",
        step=STEP,
    ) from last
````

## File: tars/usage.py
````python
"""Расход контекста чата: реальные токены провайдера и оценка по символам."""

from __future__ import annotations

import math
from typing import Any

from . import db, errors, memory, models_catalog, pricing

# Лимит контекста, когда провайдер не отдал context_length для модели.
DEFAULT_CONTEXT_LIMIT = 131072


def parse_usage(raw: Any) -> dict[str, int]:
    """Достаёт токены из объекта usage провайдера. Неизвестные поля равны нулю."""
    data = raw if isinstance(raw, dict) else {}
    details = data.get("completion_tokens_details")
    if not isinstance(details, dict):
        details = {}
    reasoning = data.get("reasoning_tokens")
    if not reasoning:
        reasoning = details.get("reasoning_tokens") or 0

    def number(value: Any) -> int:
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    return {
        "prompt": number(data.get("prompt_tokens")),
        "completion": number(data.get("completion_tokens")),
        "reasoning": number(reasoning),
        "total": number(data.get("total_tokens")),
    }


def record(
    chat_id: int, usage: dict[str, int] | None, model_id: str | None = None
) -> None:
    """Запоминает токены хода: запрос и итог последнего вызова, ответы накопом.

    Стоимость хода считается по цене модели: цена приходит из ответа
    провайдера и лежит в таблице model_prices. Модель можно передать явно,
    иначе берётся модель самого чата.
    """
    if not chat_id or not usage:
        return
    prompt = max(0, int(usage.get("prompt") or 0))
    completion = max(0, int(usage.get("completion") or 0))
    reasoning = max(0, int(usage.get("reasoning") or 0))
    total = max(0, int(usage.get("total") or 0))
    if not prompt and not completion and not total:
        return
    if not model_id:
        chat = db.fetch_one("SELECT model_id FROM chats WHERE id = ?", (chat_id,))
        model_id = (chat or {}).get("model_id") or models_catalog.current_model_id()
    turn_cost = pricing.cost(model_id, prompt, completion)
    db.execute(
        "INSERT INTO chat_usage (chat_id, prompt, completion, reasoning, total, cost) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(chat_id) DO UPDATE SET "
        "prompt = excluded.prompt, total = excluded.total, "
        "completion = completion + excluded.completion, "
        "reasoning = reasoning + excluded.reasoning, "
        "cost = cost + excluded.cost, "
        "updated_at = datetime('now')",
        (chat_id, prompt, completion, reasoning, total, turn_cost),
    )


def last(chat_id: int) -> dict[str, int] | None:
    """Последние сохранённые токены чата или None, если провайдер их не присылал."""
    row = db.fetch_one("SELECT * FROM chat_usage WHERE chat_id = ?", (chat_id,))
    if not row:
        return None
    return {
        "prompt": int(row.get("prompt") or 0),
        "completion": int(row.get("completion") or 0),
        "reasoning": int(row.get("reasoning") or 0),
        "total": int(row.get("total") or 0),
        "cost": float(row.get("cost") or 0.0),
        "updated_at": str(row.get("updated_at") or ""),
    }


def turn_cost(model_id: str | None, usage: dict[str, int] | None) -> dict[str, Any]:
    """Стоимость хода в рублях и её текст для события usage."""
    data = usage or {}
    value = pricing.cost(
        model_id,
        int(data.get("prompt") or 0),
        int(data.get("completion") or 0),
    )
    return {"cost": value, "cost_text": pricing.format(value)}


def context_limit(model_id: str | None) -> int:
    """Лимит контекста модели из кэша каталога, иначе общий резерв."""
    if model_id:
        row = db.fetch_one(
            "SELECT context_length FROM models WHERE model_id = ? "
            "ORDER BY cached_at DESC, id DESC LIMIT 1",
            (model_id,),
        )
        value = int((row or {}).get("context_length") or 0)
        if value > 0:
            return value
    return DEFAULT_CONTEXT_LIMIT


def model_name(model_id: str | None) -> str:
    if not model_id:
        return ""
    row = db.fetch_one(
        "SELECT name FROM models WHERE model_id = ? ORDER BY cached_at DESC, id DESC "
        "LIMIT 1",
        (model_id,),
    )
    return str((row or {}).get("name") or "")


def estimate_chat(chat_id: int) -> int:
    """Оценка контекста по символам: системный промпт и все сообщения чата."""
    chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if chat is None:
        return 0
    chars = len(memory.build_system_prompt(None, chat.get("mode") or "do"))
    rows = db.fetch_all(
        "SELECT content, tool_args, tool_result, attachments FROM messages "
        "WHERE chat_id = ?",
        (chat_id,),
    )
    for row in rows:
        for key in ("content", "tool_args", "tool_result", "attachments"):
            chars += len(str(row.get(key) or ""))
    return math.ceil(chars / memory.CHARS_PER_TOKEN)


def context_info(chat_id: int) -> dict[str, Any]:
    """Сводка по контексту чата для индикатора и окна «Сессия»."""
    chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if chat is None:
        raise errors.TarsError("Чат не найден.", step="чат")
    model_id = chat.get("model_id") or models_catalog.current_model_id()
    used_usage = last(chat_id)
    estimate = estimate_chat(chat_id)
    total = (used_usage or {}).get("total") or 0
    used = max(total, estimate)
    limit = context_limit(model_id)
    provider = models_catalog.active_provider() or {}
    cost = float((used_usage or {}).get("cost") or 0.0)
    return {
        "model_id": model_id,
        "model_name": model_name(model_id) or model_id,
        "provider": str(provider.get("name") or ""),
        "context_limit": limit,
        "used": used,
        "percent": round(used / limit * 100) if limit else 0,
        "cost": cost,
        "cost_text": pricing.format(cost),
        "messages": int(
            db.scalar("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,))
            or 0
        ),
        "prompt_tokens": (used_usage or {}).get("prompt") or 0,
        "completion_tokens": (used_usage or {}).get("completion") or 0,
        "reasoning_tokens": (used_usage or {}).get("reasoning") or 0,
        "chat_created": str(chat.get("created_at") or ""),
        "last_active": str(chat.get("updated_at") or ""),
        "source": "usage" if used_usage else "estimate",
    }
````

## File: tars/vision.py
````python
"""Распознавание документов: выбор Vision-модели из кэша, черновик полей."""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from . import db, errors, models_catalog, orgcard, providers

PRIORITY_KEYS = ("vision", "vl", "gemini", "gpt-4o")
MAX_PAGES = 12
IMAGE_KIND_DEFAULT = "image/jpeg"

PASSPORT_FIELDS = (
    ("doc_type", "Тип документа"),
    ("full_name", "ФИО"),
    ("birth_date", "Дата рождения"),
    ("passport_series", "Серия"),
    ("passport_number", "Номер"),
    ("passport_issued_by", "Кем выдан"),
    ("passport_issued_at", "Дата выдачи"),
    ("passport_code", "Код подразделения"),
    ("passport_code_plain", "Код подразделения без дефиса"),
    ("gender", "Пол"),
)

ORG_KEYS = orgcard.FIELDS

RUSSIAN_ALIASES = {
    "фио": "full_name",
    "фамилия": "full_name",
    "дата рождения": "birth_date",
    "серия": "passport_series",
    "номер": "passport_number",
    "кем выдан": "passport_issued_by",
    "дата выдачи": "passport_issued_at",
    "код подразделения": "passport_code",
    "код подразделения без дефиса": "passport_code_plain",
    "тип документа": "doc_type",
    "пол": "gender",
}

PASSPORT_PROMPT = (
    "Ты распознаёшь паспорт гражданина РФ на фотографии или скане. "
    "Верни только JSON без пояснений и без markdown. "
    "Поля: doc_type, full_name, birth_date, passport_series, passport_number, "
    "passport_issued_by, passport_issued_at, passport_code, passport_code_plain, "
    "gender. Даты пиши как в документе. Код подразделения верни дважды: "
    "с дефисом (123-456) и без дефиса (123456). Нечитаемое поле оставь "
    "пустой строкой."
)

ORG_PROMPT = (
    "Ты распознаёшь реквизиты организации (ИП) на фотографии или скане "
    "документа. Верни только JSON без пояснений. Поля: inn, ogrnip, okpd, "
    "okved, bank_account, bank_name, bik, corr_account, address, phone, email, "
    "tax_system, tax_rate, egrip_file, egrip_expires. Нечитаемое поле оставь "
    "пустой строкой."
)

PAGE_MARK = re.compile(r"(?:[ _\-.])?\(?(?:стр|page|лист|p)[ _\-.]*(\d{1,3})\)?$", re.IGNORECASE)
BARE_NUM = re.compile(r"(?:[ _\-.])\(?(\d{1,2})\)?$")
_WORD = re.compile(r"[\w\-]+", re.UNICODE)


def page_key(stem: str) -> str:
    """Имя документа без признака страницы: «…_стр2» и «…» — один документ."""
    base = stem.strip()
    stripped = PAGE_MARK.sub("", base).rstrip(" _-.")
    if stripped != base:
        return stripped
    match = BARE_NUM.search(base)
    if match:
        without = BARE_NUM.sub("", base).rstrip(" _-.")
        if without and any(letter.isdigit() for letter in without):
            return without
    return base


def page_groups(names: list[str]) -> list[list[str]]:
    """Группирует имена файлов по документам. Порядок загрузки сохраняется."""
    groups: dict[str, list[str]] = {}
    order: list[str] = []
    for name in names:
        key = page_key(Path(name).stem).lower()
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(name)
    return [groups[key] for key in order]


def _score(model_id: str) -> int:
    low = (model_id or "").lower()
    for index, key in enumerate(PRIORITY_KEYS):
        if key in low:
            return index
    return len(PRIORITY_KEYS)


def _candidates() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Пары «провайдер, модель» из кэша: сначала активный провайдер."""
    provider = models_catalog.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="распознавание",
        )
    rows = db.fetch_all(
        "SELECT * FROM models WHERE provider_id = ? ORDER BY model_id", (provider["id"],)
    )
    pairs = [(provider, row) for row in rows]
    if pairs:
        return pairs
    rows = db.fetch_all("SELECT * FROM models ORDER BY cached_at DESC LIMIT 200")
    for row in rows:
        owner = models_catalog.provider_by_id(row["provider_id"]) or provider
        pairs.append((owner, row))
    return pairs


def _has_image(row: dict[str, Any]) -> bool:
    return "image" in str(row.get("input_modalities") or "").lower()


def pick_vision_model() -> tuple[dict[str, Any], str]:
    """Выбирает Vision-модель из кэша. Основная модель чата не меняется.

    Выбранная в чате мультимодальная модель идёт первой: человек выбрал
    её сам (например, GLM или Qwen с картинками), а не ту, что первой
    попалась в сортировке каталога.
    """
    pairs = _candidates()
    chat_model = models_catalog.current_model_id()
    for provider, row in pairs:
        if row["model_id"] == chat_model and _has_image(row):
            return provider, row["model_id"]
    vision = [pair for pair in pairs if _has_image(pair[1])]
    if vision:
        vision.sort(key=lambda item: (_score(item[1]["model_id"]), item[1]["model_id"]))
        return vision[0][0], vision[0][1]["model_id"]
    raise errors.TarsError(
        "В списке моделей нет модели, которая принимает картинки. "
        "Откройте Настройки и нажмите «Проверить подключение» у провайдера.",
        step="распознавание",
    )


def _image_parts(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    parts = []
    for page in pages[:MAX_PAGES]:
        encoded = base64.b64encode(page["data"]).decode("ascii")
        parts.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{page['mime']};base64,{encoded}"},
            }
        )
    return parts


def ask_model(
    provider: dict[str, Any],
    model: str,
    prompt: str,
    pages: list[dict[str, Any]],
) -> str:
    """Отправляет страницы документа на Vision-модель и возвращает её ответ."""
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    content.extend(_image_parts(pages))
    messages = [
        {"role": "system", "content": "Ты извлекаешь данные из документов. "
                                      "Отвечай кратко и только данными."},
        {"role": "user", "content": content},
    ]
    # reasoning_effort="none" обязателен: RouterAI без поля reasoning
    # отвечает 500 на любой запрос, а распознаванию размышления не нужны.
    # Поток, а не обычный режим: страница картинки может идти дольше
    # 90 секунд, под которые рассчитан обычный запрос.
    result = providers.chat(
        provider, model, messages, tools=None, reasoning_effort="none", stream=True
    )
    return str(result.text or "").strip()


def _extract_json(answer: str) -> dict[str, Any] | None:
    match = re.search(r"\{", answer or "")
    if not match:
        return None
    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(answer[match.start():])
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _from_lines(answer: str, keys: tuple[str, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for line in (answer or "").splitlines():
        if ":" not in line:
            continue
        label, _, value = line.partition(":")
        key = _normalize_key(label.strip())
        if key in keys and value.strip():
            result[key] = value.strip().strip("*`")
    return result


def _normalize_key(label: str) -> str:
    low = label.lower()
    if low in RUSSIAN_ALIASES:
        return RUSSIAN_ALIASES[low]
    return low


PASSPORT_KEYS = tuple(key for key, _ in PASSPORT_FIELDS)


def parse_draft(answer: str, kind: str) -> dict[str, Any]:
    """Превращает ответ модели в черновик полей документа."""
    keys = PASSPORT_KEYS if kind != "org" else ORG_KEYS
    data = _extract_json(answer)
    if data:
        draft = {}
        for label, value in data.items():
            key = _normalize_key(str(label))
            if key in keys:
                draft[key] = "" if value is None else str(value).strip()
        if draft:
            return draft
    return _from_lines(answer, keys)


FIELD_LABELS = dict(PASSPORT_FIELDS)
FIELD_LABELS.update({key: orgcard.LABELS.get(key, key) for key in ORG_KEYS})


def field_labels(kind: str) -> dict[str, str]:
    if kind == "org":
        return {key: orgcard.LABELS.get(key, key) for key in ORG_KEYS}
    return dict(FIELD_LABELS)


def recognize(pages: list[dict[str, Any]], kind: str = "passport") -> dict[str, Any]:
    """Распознаёт один документ: страницы склеиваются в один черновик."""
    if not pages:
        raise errors.TarsError("Страницы документа не переданы.", step="распознавание")
    provider, model = pick_vision_model()
    prompt = ORG_PROMPT if kind == "org" else PASSPORT_PROMPT
    if len(pages) > 1:
        prompt = (
            f"{prompt} Это страницы одного документа ({len(pages)} шт). "
            "Склей их в один ответ."
        )
    answer = ask_model(provider, model, prompt, pages)
    draft = parse_draft(answer, kind)
    if not draft:
        raise errors.TarsError(
            "Модель не вернула данные документа. Снимите фото ровнее, "
            "без бликов, и загрузите снова.",
            step="распознавание",
        )
    return {
        "draft": draft,
        "labels": field_labels(kind),
        "kind": kind,
        "model": model,
        "pages": [page["name"] for page in pages],
    }


def image_pages(name: str, data: bytes) -> list[dict[str, Any]]:
    """Одна картинка — одна страница. PDF разбирается на картинки страниц."""
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        pages = _pdf_pages(name, data)
        if pages:
            return pages
        raise errors.TarsError(
            "В PDF не нашлись картинки страниц. Сделайте снимок экрана страницы "
            "и загрузите его как PNG или JPG.",
            step="распознавание",
        )
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
        return [{"name": name, "data": data, "mime": _mime(suffix)}]
    raise errors.TarsError(
        "Загрузите фото, скан или страницу PDF в формате PNG, JPG или PDF.",
        step="распознавание",
    )


def _mime(suffix: str) -> str:
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
    }.get(suffix, IMAGE_KIND_DEFAULT)


def _pdf_pages(name: str, data: bytes) -> list[dict[str, Any]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    stem = Path(name).stem
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(reader.pages):
        for image in page.images:
            if len(pages) >= MAX_PAGES:
                return pages
            pages.append(
                {
                    "name": f"{stem}_стр{index + 1}_{Path(image.name).stem}",
                    "data": image.data,
                    "mime": _mime(Path(image.name).suffix.lower()),
                }
            )
    return pages
````

## File: tars/warehouse.py
````python
"""Склад расходников: позиции, плюс-минус, поиск, сверка со сметами."""
from __future__ import annotations

import re
from typing import Any

from . import db, errors
from .stock_queries import (TABLE, _estimate_items, _number, check_estimate,
                            find_item, list_items, low_stock,
                            positions_from_xlsx)


def add_item(name: str, unit: str = "шт", quantity: float = 0,
             min_quantity: float = 0) -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        raise errors.TarsError("Название позиции не может быть пустым.", step="склад")
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE name = ?", (name,))
    if row is None:
        item_id = db.execute(
            f"INSERT INTO {TABLE} (name, unit, quantity, min_quantity) "
            "VALUES (?, ?, ?, ?)",
            (name, (unit or "шт").strip() or "шт", max(0.0, float(quantity or 0)),
             max(0.0, float(min_quantity or 0))),
        )
    else:
        item_id = row["id"]
        db.execute(
            f"UPDATE {TABLE} SET unit = ?, quantity = quantity + ?, "
            "min_quantity = ?, name = ? WHERE id = ?",
            ((unit or row["unit"] or "шт"), max(0.0, float(quantity or 0)),
             max(0.0, float(min_quantity or row["min_quantity"] or 0)), name, item_id),
        )
    return get_item(item_id)


def get_item(item_id: int) -> dict[str, Any]:
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(f"Позиция с номером {item_id} не найдена.", step="склад")
    return row


def move_item(item_id: int, delta: float) -> dict[str, Any]:
    """Изменяет остаток на плюс или минус. Ниже нуля остаток не уходит."""
    row = get_item(item_id)
    new_value = max(0.0, float(row["quantity"] or 0) + float(delta))
    db.execute(f"UPDATE {TABLE} SET quantity = ? WHERE id = ?", (new_value, item_id))
    return get_item(item_id)


def remove_item(item_id: int) -> None:
    db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (item_id,))


def check_text(result: list[dict[str, Any]]) -> str:
    """Текст сверки для чата."""
    if not result:
        return "В смете не нашлись позиции для сверки."
    lines = []
    for item in result:
        if item["status"] == "достаточно":
            lines.append(f"{item['name']}: достаточно "
                         f"(нужно {item['asked']:g} {item['unit']}, "
                         f"на складе {item['available']:g})")
        elif item["status"] == "докупить":
            lines.append(f"{item['name']}: докупить {item['need']:g} "
                         f"{item['unit']} (нужно {item['asked']:g}, "
                         f"на складе {item['available']:g})")
        else:
            lines.append(f"{item['name']}: нет на складе, докупить "
                         f"{item['need']:g} {item['unit']}")
    return "\n".join(lines)


def list_text(query: str = "") -> str:
    rows = list_items(query)
    if not rows:
        return "На складе ничего не нашлось." if query else "На складе позиций нет."
    lines = [f"Позиций: {len(rows)}"] if not query else [
        f"Нашлось позиций по запросу: {len(rows)}"]
    for row in rows:
        mark = ""
        if row["min_quantity"] and row["quantity"] < row["min_quantity"]:
            mark = " — ниже минимума, докупите"
        lines.append(f"• {row['name']}: {row['quantity']:g} {row['unit']}{mark}")
    return "\n".join(lines)


def tool_stock_list(args: dict[str, Any]) -> str:
    args = args or {}
    text = list_text(str(args.get("query") or ""))
    low = low_stock()
    if low:
        names = ", ".join(f"{row['name']} ({row['quantity']:g} "
                          f"{row['unit']})" for row in low)
        text += f"\nВнимание: ниже минимума — {names}. Докупите."
    return text


UNIT_WORDS = {
    "м": "м", "метр": "м", "метра": "м", "метров": "м", "метры": "м",
    "м2": "м2", "м.кв": "м2", "кв.м": "м2", "м3": "м3", "м.куб": "м3",
    "шт": "шт", "штук": "шт", "штуки": "шт",
    "кг": "кг", "килограмм": "кг", "килограмма": "кг",
    "л": "л", "литр": "л", "литра": "л", "литров": "л",
    "упаковка": "упак", "упаковок": "упак", "компл": "компл",
    "комплект": "компл", "комплекта": "компл",
}

_UNIT_IN_TEXT = re.compile(
    r"\s(\d+(?:[.,]\d+)?)\s*(" + "|".join(
        sorted((re.escape(key) for key in UNIT_WORDS), key=len, reverse=True)
    ) + r")\b",
    re.IGNORECASE,
)
_NAME_TAIL = re.compile(
    r",?\s*(?:размер(?:ом)?\s+)?\d+(?:[.,]\d+)?\s*"
    r"(?:м2|м3|м\b|метр\w*|шт\w*|кг\w*|л\b|литр\w*|упак\w*|компл\w*|"
    r"кв\.?\s*м\w*|м\.?кв\w*|м\.?куб\w*)\s*$",
    re.IGNORECASE,
)


def split_quantity(name: str) -> tuple[str, float, str]:
    """Достаёт из названия остаток и единицу: «лестница 2 метра» -> «лестница», 2, «м»."""
    text = (name or "").strip()
    found = _UNIT_IN_TEXT.search(text)
    if found is None:
        return text, 0.0, "шт"
    clean = _NAME_TAIL.sub("", text[:found.start()]).strip(" ,-—")
    return clean or text, float(found.group(1).replace(",", ".")), UNIT_WORDS[
        found.group(2).lower().replace(" ", "")
    ]


def tool_stock_add(args: dict[str, Any]) -> str:
    """Создаёт новую позицию склада: название, единица, остаток, минимум."""
    args = args or {}
    name = str(args.get("name") or "").strip()
    if not name:
        raise errors.TarsError(
            "Название позиции не может быть пустым.", step="склад"
        )
    base_name, parsed_quantity, parsed_unit = split_quantity(name)
    row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE name = ?", (base_name,))
    if row is None:
        row = db.fetch_one(f"SELECT * FROM {TABLE} WHERE name = ?", (name,))
    if row is not None:
        raise errors.TarsError(
            f'Позиция "{row["name"]}" уже есть на складе: '
            f'{float(row["quantity"] or 0):g} {row["unit"]}',
            step="склад",
        )
    name = base_name
    unit = str(args.get("unit") or "").strip() or parsed_unit
    unit = UNIT_WORDS.get(unit.lower(), unit)
    quantity = _number(args.get("quantity"))
    if quantity is None:
        quantity = parsed_quantity
    min_quantity = _number(args.get("min_quantity"))
    if min_quantity is None:
        min_quantity = 0.0
    note = str(args.get("note") or "").strip()
    item_id = db.execute(
        f"INSERT INTO {TABLE} (name, unit, quantity, min_quantity) "
        "VALUES (?, ?, ?, ?)",
        (name, unit, max(0.0, float(quantity)), max(0.0, float(min_quantity))),
    )
    created = get_item(item_id)
    answer = (f'Позиция "{created["name"]}" добавлена: '
              f'{float(created["quantity"] or 0):g} {created["unit"]}.')
    if note:
        answer += f' Заметка: "{note}".'
    return answer


def tool_stock_move(args: dict[str, Any]) -> str:
    args = args or {}
    item_id = args.get("item_id") or args.get("id")
    name = str(args.get("name") or "").strip()
    delta = _number(args.get("delta") if args.get("delta") is not None
                    else args.get("value"))
    if delta is None:
        raise errors.TarsError(
            "Укажите, на сколько изменить остаток: плюс или минус.", step="склад"
        )
    if item_id is None and not name:
        raise errors.TarsError(
            "Укажите позицию: номер или название.", step="склад"
        )
    row = get_item(int(item_id)) if item_id is not None else find_item(name)
    if row is None:
        raise errors.TarsError(
            f"Позиция «{name or item_id}» не найдена. Проверьте название.", step="склад"
        )
    before = float(row["quantity"] or 0)
    moved = move_item(int(row["id"]), delta)
    sign = "+" if delta > 0 else ""
    return (f"{moved['name']}: остаток {moved['quantity']:g} {moved['unit']} "
            f"({sign}{delta:g}). Было {before:g} {moved['unit']}.")


def tool_stock_check_estimate(args: dict[str, Any]) -> str:
    items = _estimate_items(args)
    result = check_estimate(items)
    text = "Сверка со сметой:\n" + check_text(result)
    short = [item for item in result if item["need"] > 0]
    if short:
        text += f"\nПозиций для докупки: {len(short)}."
    return text


TOOLS = (
    {
        "name": "stock_list",
        "description": ("Показывает позиции склада расходников с остатками. "
                        "Поиск по коротким словам: «каб» найдёт «кабель». "
                        "Сообщает, что ниже минимума."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Слова для поиска позиций"},
            },
        },
        "handler": tool_stock_list,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "stock_add",
        "description": (
            "Добавляет новую позицию на склад расходников. "
            "Пример вызова: «добавь на склад лестницу 2 метра» -> "
            "name=«лестница», unit=«м», quantity=2. "
            "Название бери без числа и единицы: число идёт в quantity, единица в unit. "
            "Если позиции с таким названием ещё нет — создаёт её. "
            "Дубликат названия: инструмент отвечает ошибкой с текущим остатком, "
            "тогда меняй остаток через stock_move. "
            "Вызывай один раз и на ответе инструмента пиши итог пользователю."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "description": "Название позиции без числа и единицы"},
                "unit": {"type": "string",
                         "description": "Единица измерения: м, шт, кг, л, м2, м3"},
                "quantity": {"type": "number",
                             "description": "Остаток при создании, по умолчанию 0"},
                "min_quantity": {"type": "number",
                                 "description": "Минимум, ниже которого докупать"},
                "note": {"type": "string", "description": "Заметка к позиции"},
            },
            "required": ["name"],
        },
        "handler": tool_stock_add,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "stock_move",
        "description": ("Меняет остаток позиции склада: плюс или минус на указанное "
                        "число. Ниже нуля остаток не уходит. Позиция должна быть на "
                        "складе; новую позицию создаёт stock_add."),
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "integer", "description": "Номер позиции"},
                "name": {"type": "string", "description": "Название позиции"},
                "delta": {"type": "number", "description": "На сколько изменить: +5 или -2"},
            },
        },
        "handler": tool_stock_move,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "stock_check_estimate",
        "description": ("Сверяет смету со складом. Источник: позиции закупки, файл "
                        "сметы (xlsx) или список. Отвечает «достаточно» или "
                        "«докупить N» по каждой позиции."),
        "parameters": {
            "type": "object",
            "properties": {
                "tender": {"type": "string", "description": "Номер закупки"},
                "items": {"type": "array", "description": "Позиции: название, количество"},
                "xlsx_path": {"type": "string", "description": "Путь к файлу сметы"},
                "artifact_id": {"type": "integer", "description": "Номер готового файла сметы"},
            },
        },
        "handler": tool_stock_check_estimate,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/web_ddg.py
````python
"""Поиск DuckDuckGo без ключей: разбор выдачи html и lite."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import errors

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DDG_HTML = "https://html.duckduckgo.com/html/"
DDG_LITE = "https://lite.duckduckgo.com/lite/"
BING_HTML = "https://www.bing.com/search"
URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
BING_BLOCK = re.compile(r'<li class="b_algo[^"]*"[^>]*>.*?</li>', re.S)
BING_LINK = re.compile(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
TAG_RE = re.compile(r"<[^>]+>")
BING_U = re.compile(r"[?&]u=a1([^&]+)")
BASE64URL = re.compile(r"^[A-Za-z0-9_\-]+$")


class _DDGParser(HTMLParser):
    """Разбирает выдачи DuckDuckGo: html и lite."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict[str, Any]] = []
        self._link: dict[str, Any] | None = None
        self._snippet: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Any]]) -> None:
        classes = " ".join(str(value) for key, value in attrs if key == "class")
        href = ""
        for key, value in attrs:
            if key == "href":
                href = str(value or "")
        if tag == "a" and ("result__a" in classes or "result-link" in classes):
            self._link = {"href": href, "title": "", "url": _clean_url(href)}
        elif tag == "a" and ("result__snippet" in classes):
            self._snippet = {"url": _clean_url(href), "text": ""}
        elif tag == "td" and "result-snippet" in classes:
            self._snippet = {"url": "", "text": ""}

    def handle_data(self, data: str) -> None:
        if self._link is not None:
            self._link["title"] += data
        if self._snippet is not None:
            self._snippet["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._link is not None:
            if self._link["url"]:
                title = " ".join(self._link["title"].split())
                if title:
                    self.items.append(self._link)
            self._link = None
        if self._snippet is not None and tag in ("a", "td"):
            text = " ".join(self._snippet["text"].split())
            if text:
                for item in reversed(self.items):
                    if item.get("snippet"):
                        break
                    item["snippet"] = text
                    break
            self._snippet = None


def _clean_url(href: str) -> str:
    """Достаёт настоящую ссылку из переходной ссылки DuckDuckGo."""
    raw = (href or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    target = parse_qs(parsed.query).get("uddg")
    if target:
        return unquote(target[0])
    if parsed.scheme in ("http", "https") and "duckduckgo.com" not in parsed.netloc:
        return raw
    return ""


def _search_ddg(query: str, count: int) -> list[dict[str, Any]]:
    import httpx

    headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
    last: Exception | None = None
    for url in (DDG_HTML, DDG_LITE):
        try:
            with httpx.Client(timeout=25.0, follow_redirects=True) as client:
                response = client.get(url, params={"q": query}, headers=headers)
            if response.status_code >= 400:
                continue
            parser = _DDGParser()
            parser.feed(response.text)
            items = []
            for item in parser.items:
                if any(item["url"] == known["url"] for known in items):
                    continue
                item["snippet"] = item.get("snippet") or ""
                items.append(item)
                if len(items) >= count:
                    break
            if items:
                return items
        except httpx.HTTPError as exc:
            last = exc
    if last is not None:
        errors.log_error(last, "веб-поиск")
    return []


def _bing_url(href: str) -> str:
    """Достаёт настоящую ссылку из переходной ссылки Bing."""
    from html import unescape

    found = BING_U.search(unescape(href or ""))
    if not found:
        return ""
    encoded = found.group(1)
    if not BASE64URL.match(encoded):
        return ""
    padded = encoded.replace("_", "/").replace("-", "+")
    padded += "=" * (-len(padded) % 4)
    import base64
    try:
        decoded = base64.b64decode(padded).decode("utf-8", "replace")
    except Exception:
        return ""
    return decoded if decoded.startswith("http") else ""


def _search_bing(query: str, count: int) -> list[dict[str, Any]]:
    """Бесплатный поиск через Bing: отдаёт ссылки, когда DuckDuckGo показывает проверку."""
    import base64  # noqa: F401 - используется в _bing_url
    import httpx

    headers = {"User-Agent": USER_AGENT, "Accept": "text/html",
               "Accept-Language": "ru-RU,ru;q=0.9"}
    try:
        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            response = client.get(BING_HTML, params={"q": query}, headers=headers)
        if response.status_code >= 400:
            return []
    except httpx.HTTPError as exc:
        errors.log_error(exc, "веб-поиск Bing")
        return []
    items: list[dict[str, Any]] = []
    for block in BING_BLOCK.findall(response.text):
        url = ""
        title = ""
        for link in BING_LINK.finditer(block):
            decoded = _bing_url(link.group(1))
            if not decoded:
                continue
            clean_title = " ".join(TAG_RE.sub("", link.group(2)).split())
            if clean_title:
                url = decoded
                title = clean_title
                break
        if not url or not title:
            continue
        snippet_match = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snippet = " ".join(TAG_RE.sub("", snippet_match.group(1)).split()) if snippet_match else ""
        if any(item["url"] == url for item in items):
            continue
        items.append({"href": url, "title": title, "url": url, "snippet": snippet})
        if len(items) >= count:
            break
    return items
````

## File: tars/web_fetch.py
````python
"""Чтение страниц и документов по ссылке: текст без рекламы и меню."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import config, errors, knowledge
from .web_ddg import USER_AGENT

MAX_PAGE_CHARS = 20000


class _TextExtractor(HTMLParser):
    """Оставляет текст страницы: реклама, меню и скрипты выбрасываются."""

    SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside", "form",
                 "iframe", "svg", "noscript", "button", "select"}
    SKIP_MARKS = ("ad", "banner", "menu", "nav", "cookie", "popup", "sidebar",
                  "comment", "share", "promo")
    VOID = {"br", "img", "hr", "meta", "link", "input", "source", "area", "base",
            "col", "embed", "param", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.parts: list[str] = []
        self._stack: list[tuple[str, bool]] = []
        self._skip_depth = 0
        self._in_title = False

    def _mark_skip(self, tag: str, attrs: list[tuple[str, Any]]) -> bool:
        if tag in self.SKIP_TAGS:
            return True
        for key, value in attrs:
            if key in ("class", "id") and any(
                    mark in str(value or "").lower() for mark in self.SKIP_MARKS):
                return True
        return False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Any]]) -> None:
        self._open(tag, attrs, False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Any]]) -> None:
        self._open(tag, attrs, True)

    def _open(self, tag: str, attrs: list[tuple[str, Any]], alone: bool) -> None:
        if tag == "title":
            self._in_title = True
            return
        skip = self._skip_depth > 0 or self._mark_skip(tag, attrs)
        if alone or tag in self.VOID:
            return
        self._stack.append((tag, skip))
        if skip:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
            return
        if tag in self.VOID:
            return
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] != tag:
                continue
            for _, skip in self._stack[index:]:
                if skip:
                    self._skip_depth -= 1
            del self._stack[index:]
            return

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self._skip_depth == 0:
            self.parts.append(data)


def clean_html(html: str) -> dict[str, Any]:
    """Очищает страницу от рекламы и меню и возвращает заголовок с текстом."""
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception as exc:  # noqa: BLE001 - сырой HTML не должен ломать чтение
        errors.log_error(exc, "чтение страницы")
    text = "\n".join(" ".join(part.split())
                     for part in parser.parts if part.strip())
    text = re.sub(r"\n{2,}", "\n\n", text).strip()[:MAX_PAGE_CHARS]
    return {"title": " ".join(parser.title.split())[:200], "text": text}


def _document_text(data: bytes, filename: str) -> str:
    """Распознаёт документ по ссылке: PDF, DOCX, XLSX, CSV, TXT."""
    folder = config.DATA_DIR / "kb" / "web"
    folder.mkdir(parents=True, exist_ok=True)
    from . import documents

    path = documents.unique_path(folder, filename)
    path.write_bytes(data)
    return knowledge.extract_text(path)


def fetch_page(url: str) -> dict[str, Any]:
    import httpx
    """Читает страницу или документ по ссылке. Текст возвращается без разметки."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise errors.TarsError(
            "Ссылка должна начинаться с http:// или https://.", step="веб-поиск"
        )
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    import time
    network_errors = (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError,
                      httpx.RemoteProtocolError, httpx.PoolTimeout)
    response = None
    for attempt in (1, 2, 3):
        try:
            with httpx.Client(timeout=40.0, follow_redirects=True) as client:
                response = client.get(url, headers=headers)
            break
        except network_errors as exc:
            if attempt == 3:
                raise errors.TarsError(
                    "Не удалось открыть ссылку за отведённое время. "
                    "Проверьте интернет и нажмите «Повторить».",
                    step="веб-поиск",
                ) from exc
            time.sleep(3.0 * attempt)
        except httpx.HTTPError as exc:
            raise errors.TarsError(
                "Не удалось открыть ссылку. Проверьте интернет и повторите.",
                step="веб-поиск",
            ) from exc
    if response.status_code >= 400:
        raise errors.TarsError(
            f"Сайт ответил отказом ({response.status_code}). Попробуйте другую ссылку.",
            step="веб-поиск",
        )
    content_type = response.headers.get("content-type", "").lower()
    name = Path(urlparse(url).path).name or "страница.html"
    if "html" in content_type:
        cleaned = clean_html(response.text)
        cleaned.update({"url": url, "kind": "страница"})
        return cleaned
    if any(mark in content_type for mark in ("pdf", "word", "excel", "sheet",
                                             "csv", "text", "octet-stream")):
        try:
            text = _document_text(response.content, name)
        except errors.TarsError:
            raise
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, "документ по ссылке")
            raise errors.TarsError(
                "Не удалось прочитать документ по ссылке. Попробуйте скачать "
                "файл и открыть его через базу знаний.", step="веб-поиск",
            ) from exc
        return {"url": url, "kind": "документ", "title": name,
                "text": text[:MAX_PAGE_CHARS]}
    cleaned = clean_html(response.text)
    cleaned.update({"url": url, "kind": "страница"})
    return cleaned


def fetch_pages(urls: list[str]) -> list[dict[str, Any]]:
    """Читает несколько ссылок параллельно."""
    items = [str(url) for url in (urls or []) if str(url).strip()][:5]
    if not items:
        raise errors.TarsError("Передайте хотя бы одну ссылку.", step="веб-поиск")
    with ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
        results = list(pool.map(fetch_page, items))
    return results


def fetch_text(url: str) -> str:
    data = fetch_page(url)
    text = (f"{data.get('title') or 'Без названия'} ({data['kind']})\n"
            f"{data['url']}\n\n{data['text']}")
    note = ""
    if data["kind"] == "документ":
        note = "\n\nДокумент распознан. Чтобы сохранить его в базу знаний, скажите об этом."
    return text[:6000] + note
````

## File: tars/websearch.py
````python
"""Веб-поиск без ключей: модель с интернетом, затем DuckDuckGo. Чтение страниц."""
from __future__ import annotations

from typing import Any


_httpx_module = None


class _LazyHttpx:
    """Держит имя httpx доступным: модуль грузится при первом обращении.

Это экономит память на старте, а проверки этапа 4 по-прежнему подменяют
websearch.httpx.Client.
    """

    def __getattr__(self, name):
        global _httpx_module
        if _httpx_module is None:
            import httpx as _httpx

            _httpx_module = _httpx
        return getattr(_httpx_module, name)

    def __setattr__(self, name, value):
        global _httpx_module
        if _httpx_module is None:
            import httpx as _httpx

            _httpx_module = _httpx
        setattr(_httpx_module, name, value)


httpx = _LazyHttpx()

from . import db, errors, providers  # noqa: E402
from .web_ddg import URL_RE, _DDGParser, _search_bing, _search_ddg  # noqa: E402
from .web_fetch import clean_html, fetch_page, fetch_pages, fetch_text  # noqa: E402


def _search_free(query: str, count: int) -> list[dict[str, Any]]:
    """Бесплатный поиск без ключей: Bing, затем DuckDuckGo."""
    items = _search_bing(query, count)
    if items:
        return items
    return _search_ddg(query, count)


def _settings_mode() -> str:
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'web_search_mode'")
    value = str((row or {}).get("value") or "auto").strip().lower()
    return value if value in ("auto", "model", "ddg") else "auto"


def pick_web_model() -> str:
    """Модель с поиском в интернете: сначала sonar и подобные, иначе текущая."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'web_search_model'")
    saved = str((row or {}).get("value") or "").strip()
    if saved:
        return saved
    rows = db.fetch_all(
        "SELECT model_id FROM models WHERE (lower(model_id) LIKE '%sonar%' "
        "OR lower(model_id) LIKE '%:online%' "
        "OR lower(description) LIKE '%web search%') "
        "AND lower(model_id) NOT LIKE '%embed%' "
        "AND lower(model_id) NOT LIKE '%rerank%' "
        "AND lower(model_id) NOT LIKE '%image%' "
        "AND lower(model_id) NOT LIKE '%tts%' "
        "AND lower(model_id) NOT LIKE '%whisper%' "
        "ORDER BY CASE WHEN lower(model_id) LIKE '%sonar-pro-search%' THEN 0 "
        "WHEN lower(model_id) LIKE '%sonar-pro%' THEN 1 ELSE 2 END, "
        "cached_at DESC LIMIT 1"
    )
    if rows:
        return str(rows[0].get("model_id") or "")
    return providers.current_model_id()


def model_with_web() -> bool:
    """Есть ли у выбранной для поиска модели провайдера доступ в интернет."""
    model = pick_web_model()
    if not model:
        return False
    try:
        rows = db.fetch_all(
            "SELECT * FROM models WHERE model_id = ? ORDER BY cached_at DESC LIMIT 1",
            (model,),
        )
    except Exception:  # noqa: BLE001 - кэша моделей может не быть
        rows = []
    text = f"{model} " + " ".join(
        str(rows[0].get(key) or "") for key in ("description", "input_modalities")
        if rows) if rows else model.lower() + " "
    marks = ("web", "internet", "онлайн", "search", "поиск", "sonar", "online")
    if any(mark in text.lower() for mark in marks):
        return True
    current = providers.current_model_id()
    return bool(current) and current != model


def _search_via_model(query: str, count: int) -> list[dict[str, Any]]:
    """Спрашивает модель с доступом в интернет: она возвращает ссылки."""
    provider = providers.active_provider()
    if provider is None:
        return []
    model = pick_web_model() or providers.current_model_id()
    prompt = (
        f"Найди в интернете: {query}. Верни до {count} ссылок. "
        "Каждый результат с новой строки: заголовок, затем ссылка."
    )
    result = providers.chat(provider, model,
                            [{"role": "user", "content": prompt}])
    items = []
    for line in result.text.splitlines():
        line = line.strip()
        if not line:
            continue
        found = URL_RE.search(line)
        if not found:
            continue
        title = line[:found.start()].strip(" -–—:.")
        items.append({"title": title or found.group(0)[:80],
                      "url": found.group(0).rstrip(".,"), "snippet": ""})
        if len(items) >= count:
            break
    return items


def search(query: str, count: int = 5) -> dict[str, Any]:
    """Ищет в интернете: сначала модель с доступом, затем бесплатный резерв."""
    query = (query or "").strip()
    if not query:
        raise errors.TarsError("Напишите, что искать.", step="веб-поиск")
    count = max(1, min(int(count or 5), 10))
    mode = _settings_mode()
    if mode != "ddg" and model_with_web():
        try:
            items = _search_via_model(query, count)
            if items:
                return {"source": "модель", "query": query, "results": items}
        except errors.TarsError as exc:
            errors.log_error(exc, "веб-поиск через модель")
    items = _search_free(query, count)
    if not items:
        raise errors.TarsError(
            "Поиск ничего не нашёл. Проверьте связь и повторите.", step="веб-поиск"
        )
    source = "DuckDuckGo" if "duckduckgo" in str(items[0].get("url", ""))[:60] else "Bing"
    return {"source": source, "query": query, "results": items}


def search_text(query: str, count: int = 5) -> str:
    return results_text(search(query, count))


def results_text(data: dict[str, Any]) -> str:
    """Текст выдачи поиска для чата и маршрута."""
    lines = [f"Результаты поиска «{data.get('query') or ''}» "
             f"(источник: {data.get('source')}): {len(data.get('results') or [])}"]
    for item in data.get("results") or []:
        lines.append(f"• {item['title']}\n  {item['url']}\n  {item['snippet']}")
    return "\n".join(lines)


def tool_search(args: dict[str, Any]) -> str:
    args = args or {}
    data = search(str(args.get("query") or ""), int(args.get("count") or 5))
    return results_text(data)


def tool_fetch(args: dict[str, Any]) -> str:
    args = args or {}
    return fetch_text(str(args.get("url") or ""))


TOOLS = (
    {
        "name": "web_search",
        "description": ("Ищет информацию в интернете без ключей. Сначала пробует "
                        "модель с доступом в интернет, затем бесплатный поиск "
                        "DuckDuckGo."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Что искать"},
                "count": {"type": "integer", "description": "Сколько результатов"},
            },
            "required": ["query"],
        },
        "handler": tool_search,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "web_fetch",
        "description": ("Читает страницу или документ по ссылке и возвращает текст "
                        "без рекламы и меню. Ссылку на техническое задание можно "
                        "вставить прямо в чат."),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Ссылка на страницу или файл"},
            },
            "required": ["url"],
        },
        "handler": tool_fetch,
        "dangerous": False,
        "read_only": True,
    },
)
````

## File: tars/workspace.py
````python
"""Рабочая папка: разрешённые корни для файлов пользователя и команд."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from . import config, db, errors

DIRS_KEY = "workspace_dirs"
MODE_KEY = "permissions_mode"
# Значения режима разрешений: авто-одобрение и режим вопросов.
MODE_SELF = "sam"
MODE_ASK = "sprashivay"
ASK_ALIASES = ("sprashivay", "ask", "спрашивай", "спрашивай меня", "спроси")
ADD_HINT = 'добавьте папку: скажите агенту "работай с папкой ..."'


def _norm(path: Path) -> Path:
    """Абсолютный путь без «..»: сравнение путей идёт по нему."""
    try:
        return path.resolve()
    except OSError:
        return Path(os.path.abspath(str(path)))


def _key(path: Path) -> str:
    """Ключ сравнения пути. На Windows регистр букв в пути не важен."""
    return os.path.normcase(str(_norm(path)))


def _inside(candidate: Path, root: Path) -> bool:
    """Лежит ли путь внутри корня (сам корон тоже считается)."""
    candidate_key = _key(candidate)
    root_key = _key(root).rstrip("\\/")
    if candidate_key.replace("/", "\\").rstrip("\\/") == root_key:
        return True
    return candidate_key.startswith(root_key + os.sep)


def stored_dirs() -> list[Path]:
    """Папки из настройки workspace_dirs: список путей в JSON."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (DIRS_KEY,))
    raw = db.loads((row or {}).get("value"), [])
    if isinstance(raw, dict):
        raw = raw.get("dirs", [])
    if not isinstance(raw, list):
        return []
    result: list[Path] = []
    for item in raw:
        text = str(item or "").strip()
        if text:
            result.append(_norm(Path(text)))
    return result


def roots() -> list[Path]:
    """Разрешённые корни: папка Data плюс папки, добавленные пользователем."""
    result: list[Path] = []
    seen: set[str] = set()
    for item in [config.DATA_DIR, *stored_dirs()]:
        key = _key(item)
        if key in seen:
            continue
        seen.add(key)
        result.append(_norm(item))
    return result


def resolve(value: Any) -> Path:
    """Абсолютный путь внутри разрешённого корня. Вне корней — отказ."""
    raw = str(value or "").strip().strip('"').strip("'")
    if not raw:
        raise errors.TarsError(
            "Укажите путь к файлу или папке.", step="рабочая папка"
        )
    candidate = Path(raw)
    if not candidate.is_absolute():
        # Относительный путь: берём первый существующий корень, иначе Data.
        for root in roots():
            inside = root / candidate
            if inside.exists():
                return _norm(inside)
        return _norm(roots()[0] / candidate)
    allowed = roots()
    for root in allowed:
        if _inside(candidate, root):
            return _norm(candidate)
    raise errors.TarsError(_outside_message(candidate, allowed), step="рабочая папка")


def _outside_message(candidate: Path, allowed: list[Path]) -> str:
    names = ", ".join(display(root) for root in allowed)
    return (
        f"Путь «{candidate}» вне разрешённых рабочих папок. "
        f"Программа работает с папками: {names}. "
        f"Если файл лежит в другой папке, {ADD_HINT}."
    )


def display(value: Any) -> str:
    """Короткое имя пути относительно корня: договор.pdf вместо полного пути."""
    candidate = _norm(Path(str(value)))
    for root in roots():
        if not _inside(candidate, root):
            continue
        normalized = _norm(root)
        try:
            relative = os.path.relpath(str(candidate), str(normalized))
        except ValueError:
            # Разные диски: relpath не считает.
            continue
        if relative == ".":
            return normalized.name or str(normalized)
        return relative
    return candidate.name or str(candidate)


def _save_dirs(dirs: list[Path]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        (DIRS_KEY, db.dumps([str(item) for item in dirs])),
    )


def add_dir(value: Any) -> str:
    """Добавляет папку пользователя в разрешённые. Папка должна существовать."""
    raw = str(value or "").strip().strip('"')
    if not raw:
        raise errors.TarsError(
            "Укажите папку, с которой работать: «работай с папкой C:\\Тендеры».",
            step="рабочая папка",
        )
    target = _norm(Path(raw))
    if not target.exists():
        raise errors.TarsError(
            f"Папки «{raw}» нет на диске. Проверьте путь и повторите.",
            step="рабочая папка",
        )
    if not target.is_dir():
        raise errors.TarsError(
            f"«{raw}» — файл, а не папка. Укажите папку.", step="рабочая папка"
        )
    current = stored_dirs()
    keys = {_key(item) for item in current}
    if _key(target) not in keys:
        current.append(target)
        _save_dirs(current)
    return f"Папка добавлена в разрешённые: {display(target)} ({target})"


def remove_dir(value: Any) -> str:
    """Убирает папку из разрешённых. Саму папку на диске не удаляет."""
    raw = str(value or "").strip().strip('"')
    if not raw:
        raise errors.TarsError("Укажите папку, которую убрать.", step="рабочая папка")
    target = _norm(Path(raw))
    current = stored_dirs()
    kept = [item for item in current if _key(item) != _key(target)]
    if len(kept) == len(current):
        raise errors.TarsError(
            f"Папка «{raw}» и так не среди разрешённых.", step="рабочая папка"
        )
    _save_dirs(kept)
    return f"Папка убрана из разрешённых: {display(target)}. Файлы на диске остались."


def permissions_mode() -> str:
    """Режим разрешений из настроек: «sam» — авто-одобрение, «sprashivay» — спрашивать."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (MODE_KEY,))
    value = str((row or {}).get("value") or "").strip().lower()
    return MODE_ASK if value in ASK_ALIASES else MODE_SELF


def set_permissions_mode(value: Any) -> str:
    """Сохраняет режим разрешений и возвращает его нормальный вид."""
    text = str(value or "").strip().lower()
    mode = MODE_ASK if text in ASK_ALIASES else MODE_SELF
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (MODE_KEY, mode)
    )
    return mode
````
