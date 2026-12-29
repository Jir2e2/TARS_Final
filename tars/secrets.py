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