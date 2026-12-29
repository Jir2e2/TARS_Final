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