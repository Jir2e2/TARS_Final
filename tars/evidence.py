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