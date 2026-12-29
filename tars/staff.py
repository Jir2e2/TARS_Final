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