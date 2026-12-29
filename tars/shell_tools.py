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