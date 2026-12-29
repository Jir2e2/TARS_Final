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