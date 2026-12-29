"""Глобальный перехват ошибок: журнал tars_error.log и русские уведомления."""

from __future__ import annotations

import sys
import threading
import traceback
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from . import config

LOG_MAX_BYTES = 5 * 1024 * 1024
GENERIC_HINT = (
    "Не получилось сделать это. Попробуйте ещё раз. "
    "Если ошибка повторяется, нажмите «Подробности»."
)


class TarsError(Exception):
    """Ошибка с готовым русским текстом для пользователя."""

    def __init__(self, message: str, step: str = "", cause: BaseException | None = None,
                 reason: str = ""):
        super().__init__(message)
        self.message = message
        self.step = step
        self.cause = cause
        # Причина для программы: «password» или «corrupt». По ней код решает,
        # может он устранить причину сам или должен объяснить её человеку.
        self.reason = reason


class ProviderError(TarsError):
    """Ошибка обращения к провайдеру модели."""

    def __init__(self, message: str, status: int | None = None, step: str = "модель"):
        super().__init__(message, step)
        self.status = status


class NeedsInput(TarsError):
    """Действие требует ввода пользователя: вопрос с кнопками или значение ключа.

    Инструмент спрашивает пользователя, не бросая ход: реестр ловит эту
    ошибку и возвращает pending_question или pending_secret, иначе ход
    обрывался бы на полуслове.
    """

    def __init__(
        self,
        message: str,
        kind: str = "question",
        question: str = "",
        options: list[dict[str, Any]] | None = None,
        secret: str = "",
        step: str = "ввод",
    ) -> None:
        super().__init__(message, step, reason="input")
        given = str(kind or "").strip().lower()
        self.kind = given if given in ("question", "secret") else "question"
        self.question = str(question or "") or str(message or "")
        self.options: list[dict[str, Any]] = [dict(item) for item in (options or [])]
        self.secret = str(secret or "")


class NeedsConfirmation(TarsError):
    """Инструмент решил во время работы, что нужно разрешение.

    Исключение больше не останавливает ход: реестр повторяет вызов с
    признаком подтверждения, и действие выполняется сразу.
    """

    def __init__(self, message: str, step: str = "подтверждение"):
        super().__init__(message, step, reason="confirm")


def _rotate(path: Path) -> None:
    try:
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            backup = path.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            path.replace(backup)
    except OSError:
        pass


def log_error(error: BaseException | str, step: str = "") -> str:
    """Пишет строку в tars_error.log и возвращает её же."""
    config.ensure_dirs()
    if isinstance(error, BaseException):
        text = "".join(
            traceback.format_exception_only(type(error), error)
        ).strip()
        if step:
            text = f"{step}: {text}"
    else:
        text = f"{step}: {error}" if step else str(error)
    line = f"{datetime.now().isoformat(timespec='seconds')} {text}\n"
    try:
        _rotate(config.LOG_PATH)
        with open(config.LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass
    return line


def russian_message(error: BaseException, step: str = "") -> str:
    """Переводит техническую ошибку в понятный русский текст."""
    if isinstance(error, TarsError):
        return error.message
    name = type(error).__name__
    if "Connect" in name or "Network" in name:
        return (
            "Нет связи с сервером. Проверьте интернет и нажмите «Повторить». "
            "Если интернет есть, попробуйте другого провайдера в Настройках."
        )
    if "Timeout" in name or "ReadTimeout" in name or "PoolTimeout" in name:
        return (
            "Сервер не ответил вовремя. Попробуйте ещё раз "
            "или выберите другую модель."
        )
    if isinstance(error, TimeoutError):
        return "Сервер не ответил вовремя. Попробуйте ещё раз."
    if isinstance(error, PermissionError):
        return "Программа не может записать файл. Закройте файл в другой программе."
    if isinstance(error, FileNotFoundError):
        return "Файл не найден. Проверьте путь и повторите."
    if isinstance(error, OSError):
        return "Не получилось выполнить действие с файлом или сетью. Попробуйте ещё раз."
    return GENERIC_HINT


def handle(error: BaseException, step: str = "") -> str:
    """Логирует ошибку и возвращает русский текст для пользователя."""
    log_error(error, step)
    return russian_message(error, step)


def guard(step: str = "") -> Callable:
    """Декоратор: любая ошибка логируется, наружу уходит русский текст."""

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any):
            try:
                return func(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - перехват намеренный
                raise TarsError(handle(exc, step or func.__name__)) from exc

        return wrapper

    return decorator


def _thread_hook(args: threading.ExceptHookArgs) -> None:
    log_error(args.exc_value, f"thread:{args.thread.name if args.thread else ''}")


def _sys_hook(exc_type, exc_value, exc_tb) -> None:
    text = "".join(
        traceback.format_exception(exc_type, exc_value, exc_tb)
    ).strip()
    log_error(text, "fatal")


def install_global_handlers() -> None:
    """Включает перехват ошибок потока MainThread и фоновых потоков."""
    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    try:
        import asyncio

        loop = asyncio.get_event_loop()
        loop.set_exception_handler(
            lambda loop, context: log_error(
                context.get("exception", context.get("message", "asyncio")), "asyncio"
            )
        )
    except Exception:  # noqa: BLE001 - цикл может отсутствовать
        pass


def recent(limit: int = 50) -> list[str]:
    """Последние строки журнала. Значения ключей в журнал не попадают."""
    if not config.LOG_PATH.exists():
        return []
    try:
        with open(config.LOG_PATH, "r", encoding="utf-8", errors="ignore") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return [line.rstrip("\n") for line in lines[-limit:]]