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