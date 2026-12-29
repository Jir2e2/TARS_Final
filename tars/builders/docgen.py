"""Единая точка сборки документа: схема, реквизиты, правила, файл."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .. import artifacts, db, documents, errors, fonts, memory, orgcard, stamps
from . import schema, style
from .style import DocStyle

PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}", re.IGNORECASE)

# Незаполненная метка превращается в аккуратный пропуск, а не в {{inn}} в тексте.
BLANK = "_" * 8
SIGNATURE_BLANK = "_" * 16
SIGNATURE_MARK = re.compile(r"подпись|м\.п\.|signature", re.IGNORECASE)

# Сокращение имён в полях подписи: тройка слов кириллицей с заглавной буквы.
NAME_WORD = re.compile(r"[А-ЯЁ][а-яё]+")
SURNAME_SUFFIX = ("ов", "ев", "ёв", "ин", "ын", "ская", "ской", "ко", "ук", "их", "ых")
# В этих строках полное имя обязательно: паспортные данные и «в лице …».
NAME_GUARD = re.compile(r"в\s+лице|паспорт", re.IGNORECASE)


# Просьбы, после которых правило оформления из памяти применимо к документу.
STYLE_ASKS = (
    "как в образце",
    "как в примере",
    "по стилю",
    "оформление как",
    "используй правило оформления",
    "по шаблону оформления",
    # Пользователь назвал шрифт, размер, выравнивание или поля: это тоже
    # просьба об оформлении, правила памяти применяем.
    "шрифт",
    "размер шрифта",
    "кегль",
    "выравнивание",
    "поля",
    "times new roman",
    "arial",
    "как в прошлый раз",
    "как раньше",
    "так же как",
)
# Настройка «оформление из памяти на все документы»: ключ в таблице settings.
STYLE_ALL_KEY = "style_all_docs"

# Сколько последних реплик чата попадает в промпт модели, пишущей документ.
CONTEXT_TURNS = 6
# Предел одной реплики из чата и всей переписки в промпте документа: этот
# вызов делается один раз за документ, поэтому объём здесь дешевле повторов
# истории. Образец и правки должны доехать целиком.
CONTEXT_MSG_CHARS = 8000
CONTEXT_TOTAL_CHARS = 24000
# Сколько правил пользователя отдаём модели, пишущей документ.
RULES_LIMIT = 12
# Предел текста прикреплённого файла в промпте документа.
ATTACHMENT_FILE_CHARS = 20000
# Путь вложения в пометке, которую attachments добавляет к сообщению чата.
ATTACHMENT_PATH = re.compile(r"файл на диске:\s*(\S+)", re.IGNORECASE)
# Форматы картинок из чата: с ними модель видит разметку на скриншоте.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".webp": "image/webp"}
# Подсказка про разметку на скриншоте: модель ориентируется по ней.
SCREENSHOT_RULE = (
    "Если среди материалов есть скриншот с разметкой (стрелки, обводка, "
    "надписи от руки), это указание пользователя: куда в документе ставить "
    "печать, подпись, логотип и какой текст или блок куда идёт. "
    "Ориентируйся по разметке, а не по общему виду."
)


def _setting_value(key: str, default: str = "0") -> str:
    """Значение настройки из таблицы settings: своё или значение по умолчанию."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    value = str((row or {}).get("value") or "").strip()
    return value or default


def effort_for_chat(chat_id: int | None) -> str:
    """Уровень размышлений по режиму чата: «Быстрый» не думает, «Глубокий» думает.

    Документы пишет отдельный вызов модели. Б mode режима он тоже должен
    работать по-настоящему, а не думать вхолостую в быстром режиме.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return "none"
    row = db.fetch_one("SELECT depth FROM chats WHERE id = ?", (chat_id,))
    depth = str((row or {}).get("depth") or "fast")
    return "high" if depth == "deep" else "none"


def style_all_docs() -> bool:
    """Настройка применения правила оформления ко всем документам."""
    return _setting_value(STYLE_ALL_KEY, "0") == "1"


def style_asked(ask: str) -> bool:
    """True, если просьба содержит фразу о применении правила оформления."""
    low = str(ask or "").lower()
    return any(key in low for key in STYLE_ASKS)


def style_for(chat_id: int | None = None, ask: str = "") -> DocStyle:
    """Оформление документа: правила памяти только по просьбе или по настройке.

    Правило из памяти не применяется к каждому документу подряд: клиент просит
    «как в образце» или включает настройку style_all_docs. Иначе документ
    собирают так, как описала схема.
    """
    del chat_id
    if not (style_asked(ask) or style_all_docs()):
        return style.apply_rules([])
    # Память отдаёт правила от новых к старым. Применяем наоборот: свежее
    # правило важнее старого, иначе последний изученный образец проигрывает
    # самому первому.
    rules = list(memory.list_rules(enabled_only=True))
    rules.reverse()
    return style.apply_rules(rules)


def _replace(text: str, values: dict[str, str]) -> str:
    """Подставляет реквизиты организации в текст документа.

    Метку без данных оставляет на месте: ниже её заменит пустое место.
    """

    def swap(match: re.Match) -> str:
        key = match.group(1).lower()
        return values.get(key, match.group(0))

    return PLACEHOLDER.sub(swap, text)


def _leftover(text: str, signature: bool = False) -> str:
    """Метку без данных превращает в пустое место для ручного заполнения."""
    blank = SIGNATURE_BLANK if signature else BLANK
    return PLACEHOLDER.sub(blank, text)


def _is_signature(item: dict[str, Any]) -> bool:
    """True для строк подписи: там пропуск длиннее, чтобы хватило места руке."""
    if item.get("type") == "signature":
        return True
    return any(
        SIGNATURE_MARK.search(str(item.get(key) or ""))
        for key in ("text", "label", "role", "date", "line", "caption")
    )


def apply_requisites(schema_doc: dict[str, Any], values: dict[str, str]) -> dict[str, Any]:
    """Заменяет {{inn}} и подобные метки на реквизиты организации.

    Метку, которой нет в реквизитах, документ не показывает: вместо неё
    остаётся пустое место для заполнения от руки.
    """
    result = dict(schema_doc)
    elements = []
    for element in schema_doc.get("elements") or []:
        item = dict(element)
        signature = _is_signature(element)
        for key in ("text", "label", "role", "date", "line", "caption"):
            if isinstance(item.get(key), str):
                item[key] = _leftover(_replace(item[key], values), signature)
        for key in ("items",):
            if item.get(key):
                item[key] = [
                    _leftover(_replace(str(value), values), signature)
                    for value in item[key]
                ]
        if item.get("headers"):
            item["headers"] = [
                _leftover(_replace(str(value), values), signature)
                for value in item["headers"]
            ]
        if item.get("rows"):
            item["rows"] = [
                [_leftover(_replace(str(value), values), signature) for value in row]
                for row in item["rows"]
            ]
        elements.append(item)
    result["elements"] = elements
    result["title"] = _leftover(_replace(str(result.get("title") or ""), values))
    return result


def _is_name_word(token: str) -> bool:
    """Слово кириллицей с заглавной буквы: похоже на часть имени человека."""
    return bool(NAME_WORD.fullmatch(token))


def _surname_place(words: list[str]) -> int:
    """Номер слова-фамилии: по типичному окончанию, иначе первое слово."""
    for index, word in enumerate(words):
        if word.endswith(SURNAME_SUFFIX):
            return index
    return 0


def _shorten_name(words: list[str]) -> str:
    """Тройка «Фамилия Имя Отчество» в любом порядке → «Фамилия И.О.»."""
    place = _surname_place(words)
    rest = [word for index, word in enumerate(words) if index != place]
    initials = " ".join(f"{word[0]}." for word in rest)
    return f"{words[place]} {initials}"


def short_name(value: str) -> str:
    """Имя в поле подписи: полное имя сокращает до «Фамилия И.О.».

    Меняем только тройки слов кириллицей с заглавной буквы. Лишние слова
    вокруг остаются на месте. Значения с цифрами, кавычками и другими
    знаками, двухсловные значения и строки «в лице …» остаются как есть:
    там полное имя нужно или смысл неясен.
    """
    text = value if isinstance(value, str) else ""
    if not text.strip() or NAME_GUARD.search(text):
        return text
    words = text.split()
    result: list[str] = []
    changed = False
    index = 0
    while index < len(words):
        if not _is_name_word(words[index]):
            result.append(words[index])
            index += 1
            continue
        start = index
        while index + 1 < len(words) and _is_name_word(words[index + 1]):
            index += 1
        run = words[start : index + 1]
        if len(run) == 3:
            result.append(_shorten_name(run))
            changed = True
        else:
            result.extend(run)
        index += 1
    return " ".join(result) if changed else text


def shorten_signatures(schema_doc: dict[str, Any]) -> dict[str, Any]:
    """Имена в полях подписи пишет сокращённо, остальной текст не трогает."""
    result = dict(schema_doc)
    elements = []
    for element in schema_doc.get("elements") or []:
        if element.get("type") != "signature":
            elements.append(element)
            continue
        item = dict(element)
        for key in ("name", "role"):
            if isinstance(item.get(key), str):
                item[key] = short_name(item[key])
        elements.append(item)
    result["elements"] = elements
    return result


GENERIC_TITLES = frozenset({
    "документ", "новый документ", "без названия", "document", "untitled",
})


def ensure_title(schema_doc: dict[str, Any]) -> dict[str, Any]:
    """Ставит заголовок документа первым элементом, если модель его не назвала.

    Служебные названия вида «Документ» в тело не попадают: пользователь
    их не просил, а корневой title всё равно служит именем файла.
    """
    elements = list(schema_doc.get("elements") or [])
    cleaned = [
        element for element in elements
        if not (
            element.get("type") == "title"
            and str(element.get("text") or "").strip().lower() in GENERIC_TITLES
        )
    ]
    if any(element.get("type") == "title" for element in cleaned):
        result = dict(schema_doc)
        result["elements"] = cleaned
        return result
    root_title = str(schema_doc.get("title") or "").strip()
    if root_title.lower() in GENERIC_TITLES:
        result = dict(schema_doc)
        result["elements"] = cleaned
        return result
    result = dict(schema_doc)
    result["elements"] = [{"type": "title", "text": schema_doc["title"]}] + cleaned
    return result


def ensure_signature_field(schema_doc: dict[str, Any]) -> dict[str, Any]:
    result = dict(schema_doc)
    if result.get("signature") == "auto" and not result.get("elements"):
        return result
    if result.get("signature") != "auto":
        return result
    if schema.has_signature_field(schema_doc):
        return result
    elements = list(schema_doc.get("elements") or [])
    elements.append({"type": "signature", "label": "М.П.", "auto": True})
    result["elements"] = elements
    return result


def format_for(schema_doc: dict[str, Any]) -> str:
    """Формат берётся из format либо из kind, чтобы схема работала с любым полем."""
    return str(schema_doc.get("format") or schema_doc.get("kind") or "pdf").strip().lower()


def file_name(schema_doc: dict[str, Any]) -> str:
    """Имя файла из заголовка документа."""
    stem = documents.clean_name(schema_doc.get("title") or "документ")[:60]
    # Заголовок не должен тащить формат второй раз: «файл.xlsx.xlsx».
    suffix = f".{format_for(schema_doc)}"
    if stem.lower().endswith(suffix):
        stem = stem[: -len(suffix)]
    return f"{stem}{suffix}"


def _builder_for(fmt: str):
    if fmt == "pdf":
        from . import pdf_builder as builder
    elif fmt == "docx":
        from . import docx_builder as builder
    elif fmt == "csv":
        from . import xlsx_builder as builder
    elif fmt == "xlsx":
        from . import xlsx_builder as builder
    elif fmt == "pptx":
        from . import pptx_builder as builder
    else:
        raise errors.TarsError(
            f"Неизвестный формат «{fmt}». Доступно: {', '.join(schema.FORMATS)}.",
            step="документ",
        )
    return builder


def build(schema_doc: dict[str, Any], chat_id: int | None = None,
          source: str = "schema", ask: str = "") -> dict[str, Any]:
    """Собирает файл по проверенной схеме и запоминает его как готовый файл."""
    checked = schema.validate(schema_doc)
    doc_style = style_for(chat_id, ask)
    checked = ensure_signature_field(checked)
    checked = ensure_title(checked)
    orgcard.ensure_table()
    # Подстановка идёт всегда: с пустой карточкой организации метки
    # становятся пустыми местами, а не сырыми {{...}} в документе.
    requisites = {
        str(key): str(value) for key, value in orgcard.filled().items()
    }
    checked = apply_requisites(checked, requisites)
    # Имена в полях подписи сокращаем до «Фамилия И.О.» до отдачи построителям.
    checked = shorten_signatures(checked)
    fmt = format_for(checked)
    builder = _builder_for(fmt)
    name = file_name(checked)
    target = documents.unique_path(config_dir(), name)
    builder.build(checked, target, doc_style) if fmt != "csv" else builder.build_csv(
        checked, target, doc_style
    )
    item = artifacts.save(
        kind=fmt,
        file_name=target.name,
        file_path=target,
        mime=schema.MIME.get(fmt, "application/octet-stream"),
        chat_id=chat_id,
        title=checked["title"],
    )
    return report_item(item, checked, doc_style, source)


def config_dir():
    from .. import config

    return config.DATA_DIR / "artifacts"


def report_item(item: dict[str, Any], checked: dict[str, Any], doc_style: DocStyle,
                source: str) -> dict[str, Any]:
    """Ответ пользователю: карточка файла, без служебного JSON."""
    del checked, doc_style
    item = dict(item)
    item["source"] = source
    item["message"] = (
        f"Документ «{item['title']}» готов. Нажмите «Скачать», чтобы сохранить файл."
    )
    return item


def _chat_of(args: dict[str, Any]) -> int | None:
    """Настоящий номер чата из аргументов: 0 и строки означают «неизвестно»."""
    value = args.get("chat_id")
    if isinstance(value, int) and value > 0:
        return value
    return None


def _result_line(item: dict[str, Any]) -> str:
    """Ответ инструмента: карточка файла, путь на диске для поверки."""
    return (
        f"{item['message']} Ссылка: {item['download']} "
        f"файл на диске: {item['file_path']}"
    )


def _pairs(raw: Any) -> list[tuple[str, str]]:
    """Пары замен из ответа модели: только текст и без повторов."""
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        old = str(item.get("from") or "").strip()
        new = str(item.get("to") or "").strip()
        if not old or not new or old == new or old in seen:
            continue
        seen.add(old)
        pairs.append((old, new))
    return pairs


def _replace_in_paragraph(paragraph: Any, pairs: list[tuple[str, str]]) -> int:
    """Замена текста в абзаце целиком: верстка абзаца остаётся на месте."""
    full = paragraph.text
    if not full:
        return 0
    changed = 0
    for old, new in pairs:
        if old in full:
            full = full.replace(old, new)
            changed += 1
    if not changed:
        return 0
    if not paragraph.runs:
        paragraph.add_run(full)
        return changed
    paragraph.runs[0].text = full
    for run in paragraph.runs[1:]:
        run.text = ""
    return changed


def _replace_everywhere(document: Any, pairs: list[tuple[str, str]]) -> int:
    """Проходит абзацы и таблицы документа и применяет все пары замен."""
    changed = 0
    for paragraph in document.paragraphs:
        changed += _replace_in_paragraph(paragraph, pairs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    changed += _replace_in_paragraph(paragraph, pairs)
    for section in document.sections:
        for holder in (section.header, section.footer):
            for paragraph in holder.paragraphs:
                changed += _replace_in_paragraph(paragraph, pairs)
    return changed


def tool_copy_edit(args: dict[str, Any]) -> str:
    """Инструмент агента: копия образца с заменой данных."""
    import docx

    raw_path = str(args.get("file") or args.get("path") or "").strip().strip('"')
    if not raw_path:
        raise errors.TarsError(
            "Укажите путь к файлу образца из пометки о вложении.",
            step="документ",
        )
    path = Path(raw_path)
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{path.name}» не найден на диске. Прочитайте его "
            "doc_read_file и повторите.", step="документ",
        )
    pairs = _pairs(args.get("replacements"))
    if not pairs:
        raise errors.TarsError(
            "Список замен пуст. Прочитайте файл doc_read_file и передайте "
            "пары: [{from: «что заменить», to: «на что»}].", step="документ",
        )
    suffix = path.suffix.lower()
    if suffix in (".xls", ".xlsx"):
        # Модель часто зовёт этот инструмент и для таблиц: смысл просьбы
        # один — точная копия, поэтому самим отправляем копию в xls-инструмент.
        from . import xls_copy

        return xls_copy.tool_xls_copy_edit(args)
    if suffix != ".docx":
        raise errors.TarsError(
            "Точная копия работает с файлами Word (DOCX) и таблицами "
            "Excel (XLS, XLSX).", step="документ",
        )
    chat_id = _chat_of(args)
    target = documents.unique_path(
        config_dir(), path.name
    )
    target.write_bytes(path.read_bytes())
    document = docx.Document(str(target))
    changed = _replace_everywhere(document, pairs)
    document.save(str(target))
    item = artifacts.save(
        kind="docx",
        file_name=target.name,
        file_path=target,
        mime="application/vnd.openxmlformats-officedocument"
        ".wordprocessingml.document",
        chat_id=chat_id,
        title=path.stem[:120],
    )
    message = (
        f"Готово: копия файла «{path.name}» с заменой {changed} значений. "
        "Вёрстка, таблицы и шрифты те же, что в образце: изменены только "
        "данные. Нажмите «Скачать», чтобы сохранить файл."
    )
    return message + f" Ссылка: {item['download']} файл на диске: {target}"


def _has_content(body: dict[str, Any]) -> bool:
    """True, если в схеме есть хоть один элемент с настоящим содержимым."""
    for item in body.get("elements") or body.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("text") or item.get("items") or item.get("rows"):
            return True
        if item.get("type") in ("image", "chart", "signature", "pagebreak"):
            return True
    return False


def tool_create(args: dict[str, Any]) -> str:
    """Инструмент агента: собирает документ по описанию (схеме)."""
    body = args.get("schema") or args.get("document") or {}
    if not isinstance(body, dict) or not body:
        raise errors.TarsError(
            "Опишите документ: заголовок, формат и элементы.", step="документ"
        )
    if not _has_content(body):
        raise errors.TarsError(
            "В документе нет текста: опишите элементы с содержимым "
            "(заголовки, абзацы, таблицы, подпись). Пустой документ "
            "пользователю не нужен.", step="документ",
        )
    item = build(body, chat_id=_chat_of(args), source="schema")
    return _result_line(item)


def tool_build_from_text(args: dict[str, Any]) -> str:
    """Инструмент агента: собирает документ по просьбе словами."""
    ask = str(args.get("query") or args.get("text") or "").strip()
    if not ask:
        raise errors.TarsError("Напишите, какой документ нужен.", step="документ")
    chat_id = _chat_of(args)
    description = schema_from_text(ask, chat_id)
    # Каркас из заголовков без содержания пользователю не нужен.
    if not _has_content(description):
        raise errors.TarsError(
            "Документ собрался без содержания: модель вернула только "
            "заголовки. Опишите задачу подробнее: что за документ, по "
            "каким данным, какие разделы и таблицы.", step="документ",
        )
    item = build(description, chat_id=chat_id, source="text", ask=ask)
    return _result_line(item)


# Предел текста готового файла в просьбе о переделке.
REGENERATE_TEXT_CHARS = 60000


def _existing_text(file_path: Path) -> str:
    """Текст уже готового файла: по нему модель правит, а не пишет заново."""
    from .. import knowledge

    try:
        return str(knowledge.extract_text(file_path) or "").strip()
    except Exception as exc:  # noqa: BLE001 - текст мог не раскрыться
        errors.log_error(exc, f"текст файла для переделки {file_path.name}")
        return ""


def tool_regenerate(args: dict[str, Any]) -> str:
    """Инструмент агента: переделывает существующий файл, не создавая новый."""
    ask = str(args.get("query") or args.get("changes") or args.get("text") or "").strip()
    if not ask:
        raise errors.TarsError(
            "Напишите, что поправить в файле.", step="документ"
        )
    chat_id = _chat_of(args)
    found = artifacts.find_by_name(
        str(args.get("file") or args.get("name") or ""), chat_id
    )
    path = Path(found.get("file_path") or "")
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{found.get('file_name') or ''}» пропал с диска. "
            "Создайте документ заново.",
            step="документ",
        )
    current = _existing_text(path)[:REGENERATE_TEXT_CHARS]
    if current:
        ask = (
            f"{ask}\n\nТекущий текст файла «{found.get('title') or ''}» "
            f"(правь его, а не пиши новый):\n{current}"
        )
    description = schema_from_text(ask, chat_id)
    # Модель иногда отвечает каркаском: только заголовки без содержания.
    # Такой файл заменил бы полный документ пустышкой — не пускаем.
    if not _has_content(description):
        raise errors.TarsError(
            "Переделка получилась без содержания: модель вернула только "
            "заголовки. Поправьте документ ещё раз или опишите правки "
            "подробнее.", step="документ",
        )
    fresh = build(description, chat_id=None, source="text", ask=ask)
    fresh_path = Path(fresh["file_path"])
    item = artifacts.replace(
        found["id"], fresh_path,
        kind=fresh.get("kind") or found.get("kind") or "",
        mime=fresh.get("mime") or found.get("mime") or "",
        title=fresh.get("title") or found.get("title") or "",
    )
    # Свежая запись осталась без файла: файл перенесён на место старого.
    # Убираем её, иначе в «Файлах» висит строка «файл пропал с диска».
    artifacts.delete(fresh["id"])
    message = (
        f"Файл «{item['title']}» переделан: правки на месте, "
        f"новый файл не создан. Нажмите «Скачать», чтобы сохранить."
    )
    return message + f" Ссылка: {item['download']} файл на диске: {item['file_path']}"


TOOLS = (
    {
        "name": "doc_copy_edit",
        "description": (
            "Делает точную копию готового файла Word и меняет в ней только "
            "данные. Файл остаётся точь-в-точь как образец: та же вёрстка, "
            "таблицы, шрифты, шапка, те же абзацы — отличаются только "
            "подставленные значения. Отвечай этим инструментом ПЕРВЫМ на "
            "просьбы: «сделай точную копию», «точь-в-точь как оригинал», "
            "«такой же документ, но с другими данными», «сделай такой же, "
            "но с моими данными», «копия этого документа для Иванова». "
            "Сначала прочитай файл doc_read_file, потом вызови этот "
            "инструмент со списком замен: [{from, to}]. Строки from бери "
            "ДОСЛОВНО как в файле: если фамилия, имя и отчество стоят в "
            "разных ячейках, замени их отдельными парами. Не используй "
            "doc_from_template и doc_build_from_text: они дописывают "
            "содержимое и ломают структуру образца."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string",
                         "description": "Путь к файлу образца из пометки о вложении"},
                "replacements": {
                    "type": "array",
                    "description": "Пары «что заменить» → «на что»",
                    "items": {"type": "object"},
                },
                "chat_id": {"type": "integer", "description": "Номер чата"},
            },
            "required": ["file", "replacements"],
        },
        "handler": tool_copy_edit,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_create",
        "description": (
            "Собирает файл документа (PDF, DOCX, XLSX, PPTX, CSV) по строгому "
            "описанию: заголовок, абзацы с выравниванием, списки, таблицы, "
            "картинки, диаграммы, поле подписи. Оформитель добавляет реквизиты "
            "организации и печать."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "schema": {"type": "object", "description": "Описание документа"},
                "document": {"type": "object", "description": "Описание документа"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
        },
        "handler": tool_create,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_build_from_text",
        "description": (
            "Собирает документ с нуля по просьбе обычными словами. Отвечай "
            "этим инструментом на человеческие просьбы: «сделай договор "
            "поставки кабеля», «коммерческое предложение на щиты», «оформи "
            "письмо», «сделай бумагу», «нужный документ», «типовой "
            "договор», «сделай как вчера», «оформи как обычно». Если "
            "пользователь прикрепил файл-образец и просит «такую же, но с "
            "другими данными» или «точную копию» — это НЕ этот случай: там "
            "отвечай doc_copy_edit (DOCX) или xls_copy_edit (XLS, XLSX). "
            "Структуру и оформление выбирает модель, реквизиты подставляет сама."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Какой документ нужен"},
                "text": {"type": "string", "description": "Какой документ нужен"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["query"],
        },
        "handler": tool_build_from_text,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "doc_regenerate",
        "description": (
            "Переделывает уже готовый файл по замечаниям: тот же файл "
            "обновляется на месте, новый не появляется. Отвечай этим "
            "инструментом на человеческие просьбы правок: «поправь письмо», "
            "«убери это», «добавь пункт», «переделай документ», «тот файл "
            "ещё раз», «сделай как надо было». Пример: «переделай файл "
            "Письмо.docx: убери пункт про аналоги»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string",
                         "description": "Имя файла или номер из «Файлы»"},
                "query": {"type": "string", "description": "Что поправить"},
                "changes": {"type": "string", "description": "Что поправить"},
                "chat_id": {"type": "integer", "description": "Номер чата"},
            },
            "required": ["file", "query"],
        },
        "handler": tool_regenerate,
        "dangerous": False,
        "read_only": False,
    },
)


# Одно правило и в подсказке, и в сообщениях модели: имена людей в документах.
SHORT_NAME_RULE = (
    "Имена людей пиши сокращённо: Фамилия И.О. — в подписях, таблицах, темах "
    "писем и полях. Полное имя (Фамилия Имя Отчество) оставляй только там, где "
    "это обязательно: паспортные данные, \"в лице …\", \"действующий на "
    "основании …\". Не сокращай названия организаций и должности."
)

# Правило целостности таблиц: позиции и лоты не склеиваются в одну строку.
TABLE_RULE = (
    "Каждая позиция или лот — отдельный ряд таблицы. Столбцы одинаковые во всех "
    "рядах. Названия столбцов задавай в headers. Не склеивай позиции в одну "
    "строку. Числа пиши без разделителей разрядов."
)

SCHEMA_HINT = (
    "Опиши документ как JSON. Поля: title (заголовок), format (pdf, docx, xlsx, "
    "csv, pptx), elements (список элементов). Элементы: title, heading (level 1-3), "
    "paragraph (text, align LEFT/CENTER/RIGHT/BOTH, font_size, bold), list (items), "
    "table (headers, rows), image (path), chart (kind bar/line/pie, labels, series), "
    "signature (label, role, date, stamp_position: right/left/under — "
    "печать справа, слева или под подписью; stamp_mm — размер печати "
    "в миллиметрах), pagebreak. Элемент title в тело добавляй только "
    "когда пользователь назвал заголовок документа. Для коротких записей "
    "и файлов без названия пользователя элемент title не нужен: корневой "
    "title всё равно нужен как имя файла, в тело он не попадёт. "
    "Реквизиты своей организации "
    "подставляй только метками {{inn}}, {{bank_account}}, {{address}}, "
    "{{bank_name}}, {{bic}} — программа вставит данные организации. "
    "Не придумывай реквизиты, суммы, названия контрагентов, даты и номера "
    "документов: для контрагента, дат и номеров пиши пропуск из подчёркиваний "
    "«________» или нейтральный текст, например «№ ________ от ________», "
    "«за период ________», «Контрагент ________». Остальные метки вида "
    "{{...}} использовать нельзя. "
    + TABLE_RULE
    + " "
    + SHORT_NAME_RULE
    + " "
    "Если пользователь назвал шрифт, размер или выравнивание, примени их к "
    "документу: поля font, font_size, align у элементов. Правила и образец "
    "из переписки важнее твоих привычек."
)

# Образец из чата или вложения: документ должен повторять его вид.
EXAMPLE_RULE = (
    "Если в переписке есть образец письма или документа (в чате или во "
    "вложении), повтори его структуру: те же разделы в том же порядке, те же "
    "названия полей и заголовки столбцов таблиц, те же типовые фразы и "
    "формулировки. Меняй только переменные части: номера, даты, наименования, "
    "количество. Свою иную структуру не придумывай."
)

# Ответ строго схемой: без этого модель «плывёт» и добавляет текст вокруг JSON.
JSON_ONLY = (
    "Ответь только JSON-схемой документа. Никаких слов, пояснений, markdown "
    "и приветствий: только JSON."
)


def _extract_json(text: str) -> dict[str, Any]:
    """Достаёт объект-схему из ответа модели, даже вокруг служебных слов."""
    from .. import errors

    start = text.find("{")
    if start < 0:
        raise errors.TarsError(
            "Модель не смогла описать документ. Скажите иначе, что нужно, "
            "например «сделай договор поставки».",
            step="документ",
        )
    import json

    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(text[start:])
    except ValueError as exc:
        raise errors.TarsError(
            "Ответ модели получился неполным. Попробуйте ещё раз или смените модель.",
            step="документ",
        ) from exc
    if not isinstance(data, dict):
        raise errors.TarsError(
            "Модель описала документ не в том виде. Попробуйте ещё раз.", step="документ"
        )
    return data


def _recent_turns(chat_id: int | None) -> str:
    """Последние реплики чата: образец письма, правки и требования пользователя.

    Модель, которая пишет документ, работает отдельным вызовом и переписку не
    видит. Без неё письмо выходит общим: образец и правки теряются.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return ""
    rows = db.fetch_all(
        "SELECT role, content FROM messages WHERE chat_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (chat_id, CONTEXT_TURNS),
    )
    turns: list[str] = []
    used = 0
    for row in reversed(rows):
        role = str(row.get("role") or "").strip()
        if role not in ("user", "assistant"):
            continue
        content = str(row.get("content") or "").strip()
        if not content:
            continue
        content = content[:CONTEXT_MSG_CHARS]
        label = "Пользователь:" if role == "user" else "Ассистент:"
        turn = f"{label} {content}"
        if used + len(turn) > CONTEXT_TOTAL_CHARS:
            break
        turns.append(turn)
        used += len(turn)
    return "\n\n".join(turns)


def _last_attachment_image(chat_id: int | None) -> Path | None:
    """Последняя картинка из чата: скин с разметкой для сборки документа.

    Модель, которая пишет документ, работает отдельным вызовом. Без этой
    картинки она не видит, куда поставить печать или подпись.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return None
    import json as _json

    rows = db.fetch_all(
        "SELECT attachments FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, CONTEXT_TURNS),
    )
    from .. import config as _config

    for row in rows:
        raw = row.get("attachments")
        if not raw:
            continue
        try:
            names = _json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            continue
        for name in reversed([str(item) for item in (names or [])]):
            if Path(name).suffix.lower() not in IMAGE_SUFFIXES:
                continue
            path = _config.DATA_DIR / "uploads" / str(chat_id) / name
            if path.exists():
                return path
    return None


def _image_part(path: Path) -> dict[str, Any]:
    """Картинка как часть сообщения image_url для запроса к модели."""
    import base64

    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    mime = IMAGE_MIME.get(path.suffix.lower(), "image/png")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{encoded}"},
    }


def _last_attachment_text(chat_id: int | None) -> str:
    """Текст последнего прикреплённого документа: ТЗ или образец письма.

    Пометка о вложении хранит только первые символры документа. Модель,
    которая пишет письмо, должна видеть перечень работ, поставок и модели из
    ТЗ целиком: иначе она их не переносит в письмо.
    """
    if not isinstance(chat_id, int) or chat_id <= 0:
        return ""
    rows = db.fetch_all(
        "SELECT content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, CONTEXT_TURNS),
    )
    from .. import knowledge

    for row in rows:
        content = str(row.get("content") or "")
        found = ATTACHMENT_PATH.search(content)
        if not found:
            continue
        path = Path(found.group(1).strip().strip('"'))
        try:
            text = str(knowledge.extract_text(path) or "").strip()
        except Exception as exc:  # noqa: BLE001 - файл мог не раскрыться
            errors.log_error(exc, f"вложение для документа {path.name}")
            continue
        if not text:
            continue
        head = text[:ATTACHMENT_FILE_CHARS]
        return f"Документ «{path.name}» целиком:\n{head}"
    return ""


def _rules_block() -> str:
    """Правила пользователя из памяти: он ставит их целенаправленно."""
    rules = memory.list_rules(enabled_only=True)[:RULES_LIMIT]
    lines: list[str] = []
    for index, rule in enumerate(rules, start=1):
        text = str(rule.get("text") or "").strip()
        if text:
            lines.append(f"{index}. {text}")
    return "\n".join(lines)


def _skills_block(ask: str) -> str:
    """Навыки, чьи имена названы в просьбе: свои правила для этих документов."""
    low = str(ask or "").lower()
    parts: list[str] = []
    for skill in memory.list_skills(enabled_only=True):
        name = str(skill.get("name") or "").strip()
        if not name or name.lower() not in low:
            continue
        content = str(skill.get("content") or "").strip()
        parts.append(f"Навык «{name}»:\n{content}")
    return "\n\n".join(parts)


RULES_BLOCK_HEADING = (
    "Правила пользователя. Выполняй их дословно: они важнее любых общих "
    "советов и твоих привычек."
)

CONTEXT_BLOCK_HEADING = (
    "Переписка с пользователем (образец письма, правки, требования). Если "
    "пользователь присылал образец или указывал, что должно содержаться в "
    "документе, бери формулировки, структуру и обязательные пункты из образца "
    "и правок."
)

FILES_BLOCK_HEADING = (
    "Прикреплённый пользователем документ (ТЗ, образец письма). Обязательные "
    "пункты документа бери из него: перечень работ и поставок, модели и "
    "характеристики переноси дословно."
)


def schema_from_text(ask: str, chat_id: int | None = None) -> dict[str, Any]:
    """Просит модель описать документ по просьбе и возвращает проверяемую схему."""
    from .. import models_catalog, providers

    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки и добавьте провайдера.",
            step="документ",
        )
    model = models_catalog.current_model_id()
    system = (
        "Ты составляешь документы предпринимателя в России. "
        "Отвечай русским языком и только данными документа. "
        "Не придумывай реквизиты и суммы. "
        "Реквизиты своей организации подставляй только метками "
        "{{inn}}, {{bank_account}}, {{address}}, {{bank_name}}, {{bic}}. "
        "Для контрагента, дат и номеров документов пиши пропуск из подчёркиваний "
        "«________» или нейтральный текст: «№ ________ от ________», "
        "«за период ________», «Контрагент ________». "
        "Других меток вида {{...}} использовать нельзя. "
        + SHORT_NAME_RULE
        + "\n\n"
        + SCHEMA_HINT
    )
    # Изолированный вызов не знает ни правил, ни переписки: добираем их руками.
    extra: list[str] = []
    rules = _rules_block()
    if rules:
        extra.append(f"{RULES_BLOCK_HEADING}\n{rules}")
    skills = _skills_block(ask)
    if skills:
        extra.append(skills)
    turns = _recent_turns(chat_id)
    if turns:
        extra.append(f"{CONTEXT_BLOCK_HEADING}\n{turns}")
    attached = _last_attachment_text(chat_id)
    if attached:
        extra.append(f"{FILES_BLOCK_HEADING}\n{attached}")
    if extra:
        system = system + "\n\n" + "\n\n".join(extra) + "\n\n" + EXAMPLE_RULE
    system = system + "\n\n" + JSON_ONLY + "\n\n" + SCREENSHOT_RULE
    image = _last_attachment_image(chat_id)
    if image is not None:
        user_content: Any = [
            {"type": "text", "text": ask},
            _image_part(image),
        ]
    else:
        user_content = ask
    result = providers.chat(
        provider,
        model,
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
        tools=None,
        reasoning_effort=effort_for_chat(chat_id),
    )
    text = (result.text or "").strip()
    if not text:
        raise errors.TarsError(
            "Модель не ответила. Попробуйте ещё раз или смените модель.", step="документ"
        )
    return _extract_json(text)