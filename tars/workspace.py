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