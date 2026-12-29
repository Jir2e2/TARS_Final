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