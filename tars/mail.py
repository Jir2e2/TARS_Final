"""Яндекс.Почта: вход по паролю приложения, отправка писем с подтверждением."""

from __future__ import annotations

import re
import smtplib
import socket
import ssl
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate
from pathlib import Path
from typing import Any

from . import artifacts, clock, config, db, errors, mailbox, secrets
from .mailbox import (IMAP_HOST, IMAP_PORT, check_inbox, inbox_text,  # noqa: F401
                      read_letter, save_attachments, save_sent_copy)

EMAIL_SECRET = "YANDEX_EMAIL"
PASSWORD_SECRET = "YANDEX_APP_PASSWORD"
SMTP_HOST, SMTP_PORT = "smtp.yandex.ru", 465
MAX_ATTACH_BYTES = 25 * 1024 * 1024
_NO_KEY = ("Почта не подключена. Откройте «Настройки → Ключи» "
           "и сохраните адрес Яндекс.Почты и пароль приложения.")


# Последние письма, в которых ищем пароль: пароль приходит вместе с
# архивом, искать его в глубине ящика незачем.
PASSWORD_LETTERS = 50
# Слово, рядом с которым в письме стоит пароль.
PASSWORD_WORD = re.compile(r"парол\w*", re.IGNORECASE)
# Сам пароль: после двоеточия, тире или в кавычках после слова «пароль».
PASSWORD_VALUE = re.compile(
    r"парол\w*\s{0,20}(?:от архива\s{0,20}|к архиву\s{0,20}|для архива\s{0,20})?"
    r"[\s:>\-–—]{0,10}[«\"'](?P<quoted>[^»\"']{3,32})[»\"']"
    r"|парол\w*[^\n.]{0,30}?[\s:>\-–—]{1,10}(?P<plain>[^\s.,;:]{3,32})",
    re.IGNORECASE,
)
# Что паролем не считается: начало слова рядом с «паролем» в письмах.
PASSWORD_STOP = ("архив", "документ", "файл", "запаролен", "защищён",
                 "присыла", "отправл", "уточн", "смотр", "вложен", "нет",
                 "sms", "смс", "тендер", "закупк", "письм")


def find_archive_password(name: str, number: str | None = None) -> str:
    """Пароль к архиву из последних писем входящих.

    РосТендер присылает пароль к архиву отдельным письмом, поэтому
    программа читает последние письма и ищёт пароль рядом с именем архива
    или номером закупки. Ничего не отправляет и вложения не качает.
    Не нашлось — пустая строка: человеку уходит прежнее объяснение, что
    пароль приходит письмом или SMS. Случайные пароли не перебираем.
    """
    try:
        email, password = _credentials()
        letters = check_inbox(email, password, IMAP_HOST, IMAP_PORT,
                              limit=PASSWORD_LETTERS, unseen_only=False)
    except Exception as exc:  # noqa: BLE001 - почта может быть не подключена
        errors.log_error(exc, f"поиск пароля к архиву {name}")
        return ""
    archive = str(name or "").strip().lower()
    tender = str(number or "").strip().lower()
    for letter in letters:
        uid = str(letter.get("uid") or "")
        if not uid:
            continue
        try:
            full = read_letter(email, password, IMAP_HOST, IMAP_PORT, uid)
        except Exception as exc:  # noqa: BLE001 - одно письмо не должно всё ломать
            errors.log_error(exc, f"письмо {uid} при поиске пароля")
            continue
        found = _password_in_letter(full, archive, tender)
        if found:
            return found
    return ""


def _password_in_letter(letter: dict[str, Any], archive: str,
                        tender: str) -> str:
    """Пароль из одного письма: рядом должны быть имя архива или номер."""
    subject = str(letter.get("subject") or "")
    body = str(letter.get("body") or "")
    text = f"{subject}\n{body}"
    lowered = text.lower()
    if archive and archive not in lowered:
        # Имя архива не названо: письмо годится, если назван номер закупки.
        if not (tender and tender in lowered):
            return ""
    if not PASSWORD_WORD.search(lowered):
        return ""
    for match in PASSWORD_VALUE.finditer(lowered):
        value = (match.group("quoted") or match.group("plain") or "").strip(" .:;,-")
        if _password_fits(value, archive):
            return value
    return ""


def _password_fits(value: str, archive: str) -> bool:
    """Годится ли найденное как пароль: не пустое, не слово и не имя архива."""
    if not value or len(value) < 3 or len(value) > 32:
        return False
    low = value.lower()
    if low.startswith(PASSWORD_STOP) or low in archive:
        return False
    return not any(char.isspace() for char in value)


def _credentials() -> tuple[str, str]:
    email = secrets.get_value(EMAIL_SECRET) or ""
    password = secrets.get_value(PASSWORD_SECRET) or ""
    if not email or not password:
        raise errors.TarsError(_NO_KEY, step="почта")
    return email, password


def ensure_account() -> dict[str, Any]:
    """Держит одну запись почты в mail_accounts. Ключи остаются в secrets."""
    row = db.fetch_one("SELECT * FROM mail_accounts ORDER BY id LIMIT 1")
    email = secrets.get_value(EMAIL_SECRET) or ""
    if row is None and email:
        row_id = db.execute(
            "INSERT INTO mail_accounts (email, login_secret, password_secret) "
            "VALUES (?, ?, ?)", (email, EMAIL_SECRET, PASSWORD_SECRET),
        )
        row = db.fetch_one("SELECT * FROM mail_accounts WHERE id = ?", (row_id,))
    return {
        "email": secrets.mask(email) if email else "",
        "connected": bool(email),
        "imap_host": (row or {}).get("imap_host") or IMAP_HOST,
        "imap_port": int((row or {}).get("imap_port") or IMAP_PORT),
        "smtp_host": (row or {}).get("smtp_host") or SMTP_HOST,
        "smtp_port": int((row or {}).get("smtp_port") or SMTP_PORT),
    }


def check_connection() -> str:
    """Проверяет вход на Яндекс.Почту. Ошибка приходит с ответом сервера."""
    email, password = _credentials()
    account = ensure_account()
    from .mailbox import _imap

    client = _imap(email, password, account["imap_host"], account["imap_port"])
    try:
        client.logout()
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - соединение может быть уже закрыто
            pass
    return (f"Подключение работает. Почта {email} отвечает, "
            "вход по паролю приложения выполнен.")


# Папки данных, где лежит тот же файл под другим путём: документы
# организации, готовые файлы и база знаний.
_ATTACH_ROOTS = ("org", "artifacts", "kb")


def _attachment_candidates(name: str) -> list[Path]:
    """Файлы с таким же именем (без учёта регистра) в папках данных."""
    wanted = str(name or "").strip().lower()
    if not wanted:
        return []
    found: list[Path] = []
    for folder in _ATTACH_ROOTS:
        root = config.DATA_DIR / folder
        try:
            for item in sorted(root.iterdir()):
                if item.is_file() and item.name.lower() == wanted:
                    found.append(item)
        except OSError:  # noqa: BLE001 - папки может не быть
            continue
    uploads = config.DATA_DIR / "uploads"
    try:
        for item in sorted(uploads.rglob("*")):
            if item.is_file() and item.name.lower() == wanted:
                found.append(item)
    except OSError:  # noqa: BLE001 - папки может не быть
        pass
    return found


def _attachment_fallback(source: Path) -> Path | None:
    """Тот же файл в папках данных: самый свежий по времени правки."""
    candidates = _attachment_candidates(source.name)
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.stat().st_mtime)


def attachment_parts(attachments: Any) -> list[dict[str, Any]]:
    """Приводит вложения к паре «имя, байты»: путь, номер файла или готовые байты."""
    result: list[dict[str, Any]] = []
    if attachments in (None, ""):
        return result
    if isinstance(attachments, (str, int)):
        attachments = [attachments]
    for item in attachments:
        if isinstance(item, dict):
            data = item.get("data")
            name = str(item.get("filename") or item.get("name") or "файл")
            if data is None and item.get("path"):
                source = Path(str(item["path"]))
                data = source.read_bytes()
                name = item.get("filename") or source.name
        elif isinstance(item, int):
            data, name, _ = artifacts.read(item)
        else:
            source = Path(str(item))
            if not source.exists():
                # Путь мог устареть: файл с тем же именем лежит в папках
                # данных. Берём самый свежий, иначе прикладывать нечего.
                found = _attachment_fallback(source)
                if found is None:
                    raise errors.TarsError(
                        f"Файл «{source.name}» для прикладывания не найден.",
                        step="почта",
                    )
                source = found
            data = source.read_bytes()
            name = source.name
        if not data:
            raise errors.TarsError("Нельзя прикрепить пустой файл.", step="почта")
        if len(data) > MAX_ATTACH_BYTES:
            raise errors.TarsError(
                "Файл для прикладывания больше 25 МБ. Отправьте его отдельно.",
                step="почта",
            )
        result.append({"filename": name, "data": data})
    return result


def build_message(to: str, subject: str, body: str,
                  attachments: Any = None, cc: str = "") -> bytes:
    """Собирает письмо с вложениями. Имена файлов кодируются по стандарту."""
    if not str(to or "").strip():
        raise errors.TarsError("Укажите адрес получателя.", step="почта")
    if not str(body or "").strip():
        raise errors.TarsError("Текст письма пустой.", step="почта")
    parts = attachment_parts(attachments)
    if parts:
        from email.mime.application import MIMEApplication

        message: Any = MIMEMultipart("mixed")
        message.attach(MIMEText(body, "plain", "utf-8"))
        for part in parts:
            payload = MIMEApplication(part["data"], Name=part["filename"])
            payload.add_header("Content-Disposition", "attachment",
                               filename=("utf-8", "", part["filename"]))
            message.attach(payload)
    else:
        message = MIMEMultipart("alternative")
        message.attach(MIMEText(body, "plain", "utf-8"))
    email, _ = _credentials()
    message["From"] = formataddr((str(Header(email.split("@")[0], "utf-8")), email))
    message["To"] = str(to).strip()
    if cc:
        message["Cc"] = str(cc).strip()
    message["Subject"] = str(Header(subject or "Без темы", "utf-8"))
    message["Date"] = formatdate(localtime=True)
    return message.as_bytes()


def _smtp_line(answer: Any) -> str:
    """Ответ сервера одной строкой: код и текст («250 2.0.0 Ok: queued as …»)."""
    code, message = (list(answer) + ["", ""])[:2]
    if isinstance(message, bytes):
        message = message.decode("utf-8", "replace")
    return f"{code} {str(message).strip()}".strip()


def _refused_text(exc: BaseException) -> str:
    """Отказ по адресатам: каждому адресу свой код и сообщение сервера."""
    recipients = getattr(exc, "recipients", None)
    if not isinstance(recipients, dict) or not recipients:
        return ""
    lines = []
    for address, answer in recipients.items():
        lines.append(f"{address}: {_smtp_line(answer)}")
    return "; ".join(lines)


def _store_sent_copy(email: str, password: str, account: dict[str, Any],
                     payload: bytes) -> tuple[bool, str]:
    """Копия письма в «Отправленные». Письмо уже ушло: сбой копии не
    отменяет отправку, он дописывается к ответу строкой с причиной."""
    try:
        saved = save_sent_copy(email, password, account["imap_host"],
                               account["imap_port"], payload)
    except errors.TarsError as exc:
        return False, exc.message
    if saved:
        return True, ""
    return False, "почта не подтвердила запись копии"


def send_message(to: str, subject: str, body: str,
                 attachments: Any = None, cc: str = "") -> str:
    """Отправляет письмо через SMTP Яндекс.Почты после подтверждения."""
    email, password = _credentials()
    payload = build_message(to, subject, body, attachments, cc)
    account = ensure_account()
    accepted: dict[str, str] = {}
    receivers: list[str] = []
    try:
        server = smtplib.SMTP_SSL(account["smtp_host"], account["smtp_port"],
                                  timeout=60)
        server.login(email, password)
        receivers = [str(to).strip()] + ([str(cc).strip()] if cc else [])
        # Ответ сервера на команду DATA sendmail не возвращает: без него
        # «250 2.0.0 Ok: queued as …» взялось бы только из головы модели.
        real_data = server.data

        def data_with_answer(message: bytes) -> tuple[int, bytes]:
            answer = real_data(message)
            accepted["answer"] = _smtp_line(answer)
            return answer

        server.data = data_with_answer  # type: ignore[method-assign]
        server.sendmail(email, receivers, payload)
        server.quit()
    except smtplib.SMTPAuthenticationError as exc:
        raise errors.TarsError(
            "Почта не приняла вход для отправки. Проверьте пароль приложения. "
            f"Ответ сервера: {str(exc).strip()}", step="почта",
        ) from exc
    except smtplib.SMTPException as exc:
        detail = _refused_text(exc) or str(exc).strip()
        raise errors.TarsError(
            "Почта не смогла отправить письмо. Попробуйте позже. "
            f"Ответ сервера: {detail}", step="почта",
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise errors.TarsError(
            "Почта не ответила вовремя. Проверьте интернет и повторите.",
            step="почта",
        ) from exc
    except (OSError, ssl.SSLError) as exc:
        raise errors.TarsError(
            f"Нет связи с почтой {account['smtp_host']}. Проверьте интернет "
            "и повторите.", step="почта",
        ) from exc
    text = (f"Письмо отправлено на {to}. Тема: «{subject}». "
            "Отправка выполнена после подтверждения.")
    answer = accepted.get("answer") or ""
    if answer and receivers:
        lines = [f"{address}: {answer}" for address in receivers]
        text += "\nОтвет сервера по адресам:\n" + "\n".join(lines)
    saved, reason = _store_sent_copy(email, password, account, payload)
    if not saved:
        text += f"\nКопия в «Отправленные» не сохранена: {reason}."
    return text


def preview_message(to: str, subject: str, body: str,
                    attachments: Any = None) -> dict[str, Any]:
    """Показывает письмо до отправки: без реальной отправки."""
    parts = attachment_parts(attachments)
    return {
        "to": str(to or ""),
        "subject": str(subject or "Без темы"),
        "body": str(body or ""),
        "attachments": [item["filename"] for item in parts],
        "ready": bool(str(to or "").strip() and str(body or "").strip()),
    }


def list_inbox(limit: int = 10, unseen_only: bool = True,
               folder: str = "inbox", since: str | None = None,
               before: str | None = None) -> list[dict[str, Any]]:
    """Список писем ящика с входом по паролю приложения.

    folder выбирает папку («inbox» или «sent»), since и before
    ограничивают период датой ISO.
    """
    email, password = _credentials()
    account = ensure_account()
    return check_inbox(email, password, account["imap_host"],
                       account["imap_port"], limit, unseen_only,
                       folder=folder, since=since, before=before)


def open_letter(uid: str) -> dict[str, Any]:
    """Одно письмо целиком с входом по паролю приложения."""
    email, password = _credentials()
    account = ensure_account()
    return read_letter(email, password, account["imap_host"],
                       account["imap_port"], uid)


def mark_seen(uid: str) -> None:
    """Помечает письмо прочитанным: повторный разбор не нужен."""
    email, password = _credentials()
    account = ensure_account()
    from .mailbox import mark_seen as _mark_seen

    _mark_seen(email, password, account["imap_host"],
               account["imap_port"], uid)


def tool_mail_check(args: dict[str, Any]) -> str:
    args = args or {}
    mode = str(args.get("mode") or "inbox")
    if mode == "connection":
        return check_connection()
    if mode == "letter":
        uid = str(args.get("uid") or "").strip()
        if not uid:
            raise errors.TarsError("Укажите номер письма.", step="почта")
        letter = open_letter(uid)
        saved = save_attachments(letter)
        text = (f"Письмо «{letter['subject']}»\nот: {letter['from']}\n"
                f"дата: {letter['date']}\n\n{letter['body'][:2000]}")
        if saved:
            text += f"\n\nВложения добавлены в базу знаний: {', '.join(saved)}."
        return text
    folder = str(args.get("folder") or "inbox").strip().lower()
    if folder not in ("inbox", "sent"):
        folder = "inbox"
    unseen = args.get("unseen_only")
    if unseen is None:
        # Папка «Отправленные» хранит отправленные письма прочитанными:
        # фильтр «только новые» показывал бы там всегда пустой список, и
        # агент отвечал бы «писем нет» по запросу, который не выполнялся.
        unseen_only = folder != "sent"
    else:
        unseen_only = bool(unseen)
    since = str(args.get("since") or "").strip() or None
    before = str(args.get("before") or "").strip() or None
    try:
        letters = list_inbox(limit=int(args.get("limit") or 10),
                             unseen_only=unseen_only, folder=folder,
                             since=since, before=before)
    except errors.TarsError as exc:
        # Причину не прячем: «прочитать не удалось» без причины выглядит
        # как пустой ящик, хотя список мог оборваться на середине.
        return ("Почта отвечает, но письма прочитать не получилось: "
                f"{exc.message} Нажмите «Проверить подключение» в "
                "Настройках и повторите.")
    except Exception as exc:  # noqa: BLE001 - imaplib.IMAP4.error тоже причина
        # Ошибка IMAP (не TarsError) несёт ответ сервера: «BAD [CLIENTBUG]
        # EXAMINE Bad folder name» с ней видно, что чинить.
        reason = _doctor_reason(exc)
        return (f"Почта отвечает, но письма прочитать не получилось: {reason} "
                "Нажмите «Проверить подключение» в Настройках и повторите.")
    return check_connection() + "\n" + inbox_text(letters, folder=folder,
                                                  since=since, before=before)


def tool_mail_send(args: dict[str, Any]) -> str:
    args = args or {}
    to = str(args.get("to") or "").strip()
    subject = str(args.get("subject") or "").strip()
    body = str(args.get("body") or "").strip()
    if not to:
        raise errors.TarsError("Укажите адрес получателя.", step="почта")
    if not subject:
        raise errors.TarsError("Укажите тему письма.", step="почта")
    if not body:
        raise errors.TarsError("Напишите текст письма.", step="почта")
    return send_message(to, subject, body, args.get("attachments"),
                        str(args.get("cc") or ""))


def _doctor_reason(exc: BaseException) -> str:
    """Причина сбоя для вывода диагностики.

    Своя ошибка программы несёт готовый текст, чужая (imaplib.IMAP4.abort,
    OSError, RuntimeError) — полное имя класса и текст: класс и есть
    первая зацепка. Полное имя берём из mailbox: у imaplib все ошибки
    зовутся error или abort, и «error» без hодула не отличить от
    серверного отказа.
    """
    if isinstance(exc, errors.TarsError):
        return exc.message
    return f"{mailbox._qualified_name(exc)}: {exc}"


def tool_mail_doctor(args: dict[str, Any]) -> str:
    """Диагностика почты из чата: ключи, вход, папки, тестовое письмо.

    Файлы журналов заказчик прислать не может, поэтому проверка идёт из
    чата: шаг за шагом, с причиной каждого сбоя на месте сбоя.
    """
    args = args or {}
    mode = str(args.get("mode") or "check").strip().lower()
    if mode not in ("check", "selftest"):
        raise errors.TarsError(
            "Режим диагностики только «check» или «selftest».", step="почта"
        )
    lines = ["ДИАГНОСТИКА ПОЧТЫ ТАРС"]
    problems: list[str] = []
    email = secrets.get_value(EMAIL_SECRET) or ""
    if email:
        lines.append(f"Адрес: {secrets.mask(email)}")
    try:
        _credentials()
    except Exception as exc:  # noqa: BLE001 - реестр вернёт общий errors.GENERIC_HINT
        reason = _doctor_reason(exc)
        problems.append(reason)
        lines.append(f"НЕ УДАЛОСЬ: {reason}")
    else:
        try:
            lines.append(check_connection())
        except Exception as exc:  # noqa: BLE001 - imaplib.IMAP4.abort теряет причину
            reason = _doctor_reason(exc)
            problems.append(reason)
            lines.append(f"НЕ УДАЛОСЬ: {reason}")
    for folder, label in (("inbox", "Входящие"), ("sent", "Отправленные")):
        try:
            letters = list_inbox(folder=folder, limit=5)
        except Exception as exc:  # noqa: BLE001 - OSError и KeyError тоже причина
            reason = _doctor_reason(exc)
            problems.append(f"{label}: {reason}")
            lines.append(f"{label}: НЕ УДАЛОСЬ: {reason}")
            continue
        lines.append(f"{label}: писем {len(letters)}.")
        for letter in letters[:5]:
            lines.append(
                f"• №{letter.get('uid')} {letter.get('subject')} — "
                f"{letter.get('from')}"
            )
    if mode == "selftest":
        lines.append(_selftest_block(email, problems))
    lines.append("")
    if problems:
        lines.append(f"ПРОБЛЕМА: {problems[0]}")
    else:
        lines.append("ПОЧТА РАБОТАЕТ")
    return "\n".join(lines)


def _selftest_block(email: str, problems: list[str]) -> str:
    """Тестовое письмо себе и проверка, что легло в «Отправленные»."""
    if not email:
        problems.append("адрес не сохранён, тестовое письмо не отправить")
        return ("НЕ УДАЛОСЬ: тестовое письмо не отправлено, "
                "адрес Яндекс.Почты не сохранён")
    subject = f"ТАРС ТЕСТ {clock.msk_str()}"
    try:
        answer = send_message(
            email, subject, "Диагностика ТАРС: это письмо создано автоматически."
        )
    except Exception as exc:  # noqa: BLE001 - реестр вернёт общий errors.GENERIC_HINT
        reason = _doctor_reason(exc)
        problems.append(reason)
        return f"НЕ УДАЛОСЬ: {reason}"
    lines = [answer]
    today = clock.now_msk().date().isoformat()
    try:
        letters = list_inbox(folder="sent", limit=5, since=today)
    except Exception as exc:  # noqa: BLE001 - OSError и KeyError тоже причина
        reason = _doctor_reason(exc)
        problems.append(f"проверка «Отправленные»: {reason}")
        return "\n".join(lines + [f"НЕ УДАЛОСЬ: {reason}"])
    found = any(str(item.get("subject") or "") == subject for item in letters)
    lines.append(
        f"Тестовое письмо в «Отправленные» за {today}: "
        + ("есть." if found else "нет.")
    )
    if not found:
        problems.append("тестового письма нет в «Отправленные»")
    return "\n".join(lines)


TOOLS = (
    {
        "name": "mail_check",
        "description": ("Проверяет почту Яндекс.Почта: подключение, новые письма, "
                        "вложения. Номер письма открывает его текст. folder=\"sent\" "
                        "показывает отправленные письма, since и before — период."),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string",
                         "description": "inbox — проверить ящик, connection — вход, "
                                        "letter — открыть письмо"},
                "uid": {"type": "string", "description": "Номер письма"},
                "limit": {"type": "integer", "description": "Сколько писем показать"},
                "unseen_only": {"type": "boolean", "description": "Только новые"},
                "folder": {"type": "string",
                           "description": "Какую папку показывать: inbox — входящие, "
                                          "sent — отправленные"},
                "since": {"type": "string",
                          "description": "Показывать письма с даты включительно, "
                                         "ГГГГ-ММ-ДД (2026-12-15)"},
                "before": {"type": "string",
                           "description": "Показывать письма до даты, "
                                          "ГГГГ-ММ-ДД (2026-12-17)"},
            },
        },
        "handler": tool_mail_check,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "mail_send",
        "description": ("Отправляет письмо через Яндекс.Почту, можно с вложениями. "
                        "Отправка только после подтверждения пользователя. "
                        "Для отправки всегда вызывай этот инструмент: без его "
                        "вызова письмо не отправлено. Результат сообщай только "
                        "по ответу инструмента, коды подтверждения не выдумывай."),
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Адрес получателя"},
                "subject": {"type": "string", "description": "Тема письма"},
                "body": {"type": "string", "description": "Текст письма"},
                "cc": {"type": "string", "description": "Копия письма"},
                "attachments": {"type": "array",
                                "description": "Вложения: пути к файлам "
                                               "или номера файлов"},
            },
            "required": ["to", "subject", "body"],
        },
        "handler": tool_mail_send,
        "dangerous": True,
        "read_only": False,
    },
    {
        "name": "mail_doctor",
        "description": ("Диагностика почты Яндекс.Почта из чата: проверяет "
                        "сохранённые ключи, вход, входящие и «Отправленные». "
                        "Режим «selftest» ещё отправляет тестовое письмо "
                        "самому себе и проверяет, что оно легло в "
                        "«Отправленные». Вызывай, когда пользователь "
                        "спрашивает, работает ли почта, просит «проверь "
                        "почту полностью» или пишет «/doctor». Отчёт "
                        "показывай дословно: он и называет причину сбоя."),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string",
                         "description": "check — проверка без отправки "
                                        "(по умолчанию), selftest — проверка "
                                        "с тестовым письмом себе"},
            },
        },
        "handler": tool_mail_doctor,
        "dangerous": False,
        "read_only": True,
    },
)