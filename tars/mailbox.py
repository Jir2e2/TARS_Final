"""Ящик Яндекс.Почты: список писем, чтение писем и вложений."""

from __future__ import annotations

import base64
import imaplib
import re
import socket
import ssl
import time
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_policy
from typing import Any

from . import errors, knowledge

IMAP_HOST, IMAP_PORT = "imap.yandex.ru", 993


def _decode_message(raw: bytes) -> dict[str, Any]:
    message = BytesParser(policy=email_policy).parsebytes(raw)
    body = ""
    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_content_type() == "text/plain":
            try:
                body = part.get_content()
            except Exception:  # noqa: BLE001 - редкие кодировки писем
                payload = part.get_payload(decode=True) or b""
                body = payload.decode("utf-8", "ignore")
            if body.strip():
                break
    if not body.strip():
        for part in message.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True) or b""
                body = re.sub(r"<[^>]+>", " ", payload.decode("utf-8", "ignore"))
                break
    attachments = []
    for part in message.walk():
        name = part.get_filename()
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        attachments.append({"filename": name, "size": len(data), "data": data})
    return {
        "from": str(message.get("From") or ""),
        "to": str(message.get("To") or ""),
        "subject": str(message.get("Subject") or "без темы"),
        "date": str(message.get("Date") or ""),
        "body": body.strip(),
        "attachments": attachments,
    }


def _imap(login: str, password: str, host: str, port: int,
          timeout: int = 30) -> imaplib.IMAP4_SSL:
    try:
        client = imaplib.IMAP4_SSL(host, port, timeout=timeout)
        client.login(login, password)
    except imaplib.IMAP4.error as exc:
        raise errors.TarsError(
            "Почта не приняла вход. Проверьте адрес и пароль приложения. "
            f"Ответ сервера: {str(exc).strip()}", step="почта",
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise errors.TarsError(
            "Почта не ответила вовремя. Проверьте интернет и повторите.",
            step="почта",
        ) from exc
    except (OSError, ssl.SSLError) as exc:
        raise errors.TarsError(
            f"Нет связи с почтой {host}. Проверьте интернет и повторите.",
            step="почта",
        ) from exc
    return client


def _utf7_text(text: str) -> str:
    """Имя в кодировке IMAP (изменённая UTF-7, RFC 3501, раздел 5.1.3)."""
    out: list[str] = []
    plain: list[str] = []

    def flush() -> None:
        if not plain:
            return
        chunk = "".join(plain)
        encoded = base64.b64encode(
            chunk.encode("utf-16-be", "replace")).decode("ascii").rstrip("=")
        out.append("&" + encoded.replace("/", ",") + "-")
        plain.clear()

    for char in text:
        if char == "&":
            flush()
            out.append("&-")
        elif " " <= char <= "~":
            out.append(char)
        else:
            plain.append(char)
    flush()
    return "".join(out)


def _quote(name: str) -> str:
    """Имя в кавычках: кавычки и обратные слеши экранируются."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(name: str) -> str:
    """Имя без обрамляющих кавычек: «"Отправленные"» -> «Отправленные»."""
    if len(name) < 2 or name[0] != '"' or name[-1] != '"':
        return name
    body = name[1:-1]
    result: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            result.append(body[index + 1])
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _bare_names_pass(name: str) -> bool:
    """Имя без спецсимволов: такой атом IMAP читает и без кавычек."""
    if not name:
        return False
    return all(char.isascii() and (char.isalnum() or char in "-_./+")
               for char in name)


def _qualified_name(exc: BaseException) -> str:
    """Полное имя класса ошибки: «imaplib.IMAP4.error» вместо «error».

    Короткого имени мало: у imaplib все ошибки зовутся error или abort,
    и из одного «error» не понять, что ответил сервер, а не программа.
    """
    cls = type(exc)
    module = getattr(cls, "__module__", "") or ""
    name = getattr(cls, "__qualname__", cls.__name__)
    if module and module != "builtins":
        return f"{module}.{name}"
    return name


def _folder_token(name: str) -> str:
    """Имя папки в том виде, который принимает IMAP-сервер.

    Яндекс отвечает «BAD [CLIENTBUG] EXAMINE Bad folder name» на имя
    кириллицей без кавычек, поэтому не-ASCII и спецсимволы идут в
    кавычках. Имя, которое нельзя закодировать в UTF-8, идёт кавычками
    в кодировке IMAP UTF-7.
    """
    text = _unquote(str(name or "").strip()) or "INBOX"
    if _bare_names_pass(text):
        return text
    try:
        token = _quote(text)
        token.encode("utf-8")
        return token
    except Exception:  # noqa: BLE001 - нет UTF-8: кодируем по IMAP UTF-7
        return _quote(_utf7_text(text))


def _folder_forms(name: str) -> list[str]:
    """Виды одного имени папки: какой примет сервер, тот и уйдёт в команду."""
    text = _unquote(str(name or "").strip()) or "INBOX"
    forms = [text, _folder_token(text)]
    if not text.isascii():
        forms.append(_quote(_utf7_text(text)))
    result: list[str] = []
    for form in forms:
        if form not in result:
            result.append(form)
    return result


def _select_folder(client: imaplib.IMAP4_SSL, folder: str,
                   readonly: bool = True) -> str:
    """Вид имени папки, который сервер принимает на SELECT.

    Сначала пробуем имя как есть: так его отдаёт LIST. Кириллица без
    кавычек сервер отвергает, поэтому дальше идут кавычки UTF-8 и
    кавычки IMAP UTF-7. Возвращаем первый принятый вид. Если сервер не
    принял ни один, ошибка называет его ответ: без него «проверить
    почту» выглядит как пустой ящик.
    """
    forms = _folder_forms(folder)
    single = len(forms) == 1
    reply = "сервер не ответил"
    for form in forms:
        try:
            status, _data = client.select(form, readonly=readonly)
        except imaplib.IMAP4.error as exc:
            if single:
                # Одна форма имени: отказ сервера отдаём как есть.
                raise
            reply = f"{type(exc).__name__}: {exc}"
            continue
        except UnicodeEncodeError as exc:
            # imaplib кодирует аргумент своей кодировкой (ascii без
            # ENABLE UTF8=ACCEPT): имя кириллицей не уйдёт на провод.
            # Байты не ушли, соединение живо — пробуем следующий вид.
            if single:
                raise
            reply = f"{type(exc).__name__}: {exc}"
            continue
        if str(status).upper() == "OK":
            return form
        reply = f"статус: {status}"
    raise errors.TarsError(
        f"Почта не открыла папку «{folder}». Ответ сервера: {reply}",
        step="почта",
    )


# Системный флаг IMAP: сервер так помечает папку отправленных.
SENT_FLAG = "\\sent"
# Имена папки отправленных: русское, английское и вид имени в кодировке
# IMAP UTF-7 («&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-»).
SENT_FOLDER_MARKERS = (
    "отправлен", "sent", "&bb4eqgq,beaemaqybdse",
)


def _list_folder_name(line: str) -> str:
    """Имя папки из строки LIST: флаги, разделитель, затем имя.

    Яндекс отдаёт `(\\HasNoChildren \\Unmarked \\Sent) "|" Sent`: имя идёт
    после разделителя и без кавычек. Старый разбор хватал разделитель как
    имя, и папка «открывалась» под именем «|».
    """
    text = str(line or "").strip()
    if text.startswith("*"):
        text = text[1:].strip()
    close = text.find(")")
    rest = text[close + 1:].lstrip() if close != -1 else text
    if rest.startswith('"'):
        end = rest.find('"', 1)
        name = rest[end + 1:].strip() if end != -1 else ""
    else:
        parts = rest.split(None, 1)
        name = parts[1].strip() if len(parts) > 1 else ""
    if name.startswith('"') and name.endswith('"') and len(name) >= 2:
        name = name[1:-1]
    return name.strip()


def _list_flags(line: str) -> list[str]:
    """Флаги папки из строки LIST: «(\\HasNoChildren \\Sent)» -> их список."""
    text = str(line or "")
    close = text.find(")")
    if close == -1:
        return []
    body = text[:close].strip()
    if body.startswith("*"):
        body = body[1:]
    return [flag.lower() for flag in re.findall(r"\\[A-Za-z]+", body)]


def _sent_folder(client: imaplib.IMAP4_SSL) -> str:
    """Папка отправленных у провайдера: системный флаг \\Sent, затем имя.

    Сервер сам указывает папку отправленных флагом \\Sent в LIST, поэтому
    он и есть главный признак. Имя («Отправленные», «Sent» и вид имени в
    кодировке IMAP UTF-7) проверяем, только когда флага в списке нет.
    """
    try:
        _status, listing = client.list()
    except Exception:  # noqa: BLE001 - список недоступен: пробуем запасные имена
        return "Отправленные"
    lines: list[str] = []
    for line in listing or []:
        text = line.decode("utf-8", "ignore") if isinstance(line, bytes) else str(line)
        lines.append(text)
    for text in lines:
        if SENT_FLAG in _list_flags(text):
            name = _list_folder_name(text)
            if name:
                return name
    for text in lines:
        lowered = text.lower()
        if any(marker in lowered for marker in SENT_FOLDER_MARKERS):
            name = _list_folder_name(text)
            if name:
                return name
    return "Отправленные"


def save_sent_copy(login: str, password: str, host: str, port: int,
                     payload: bytes) -> bool:
    """Копия отправленного письма в папку «Отправленные» через IMAP APPEND.

    SMTP отправку в эту папку сам не кладёт: без копии проверить факт
    отправки в веб-интерфейсе нельзя, и агент остаётся единственным
    «источником правды» о письме. Сбой копии отправку не отменяет:
    функция бросает TarsError с причиной, вызывающий код добавляет её
    к тексту успешной отправки отдельной строкой.
    """
    client = None
    reason = ""
    for attempt in range(2):
        try:
            client = _imap(login, password, host, port, timeout=60)
            # Папку открываем на запись: копию в неё кладёт APPEND, а
            # читающий SELECT оставляет её только для чтения.
            folder = _select_folder(client, _sent_folder(client), readonly=False)
            # INTERNALDATE не задаём: imaplib принимает только struct_time
            # или None, а дату сервер ставит сам.
            status, _resp = client.append(folder, "(\\Seen)", None, payload)
            if str(status).upper() == "OK":
                return True
            reason = f"статус: {status}"
        except Exception as exc:  # noqa: BLE001 - копия необязательна, письмо уже ушло
            reason = f"{type(exc).__name__}: {exc}"
            errors.log_error(exc, "копия письма в Отправленные")
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:  # noqa: BLE001
                    pass
                client = None
        if attempt == 0:
            # Почта после серии соединений отвечает не сразу: пауза и
            # новое соединение вместо мгновенного отказа.
            time.sleep(5)
    raise errors.TarsError(
        f"Почта не приняла копию в «Отправленные»: {reason}",
        step="почта",
    )


def _close(client: imaplib.IMAP4_SSL) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - закрытие после ошибки не ломает ответ
        pass
    try:
        client.logout()
    except Exception:  # noqa: BLE001
        pass


# Названия месяцев IMAP только английские: локализованные «декабря» сервер
# не принимает, поэтому месяц берём из своей таблицы, а не из strftime.
IMAP_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Значения параметра folder, которые означают папку отправленных.
SENT_FOLDER_NAMES = ("sent", "отправленные")


def _imap_date(value: str) -> str:
    """Дата ISO (2026-12-15) в формат IMAP (15-Dec-2026)."""
    text = str(value or "").strip()
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise errors.TarsError(
            "Дата не разобрана. Укажите дату в формате ГГГГ-ММ-ДД, "
            "например 2026-12-15.",
            step="почта",
        ) from exc
    return f"{day.day:02d}-{IMAP_MONTHS[day.month - 1]}-{day.year}"


def _resolve_folder(client: imaplib.IMAP4_SSL, folder: str) -> str:
    """Папка для показа: «sent» и «отправленные» ищем по списку папок ящика.

    Вид имени для команды (кавычки, UTF-7) выбирает _select_folder — он
    пробует формы против сервера.
    """
    name = str(folder or "").strip() or "INBOX"
    if name.lower().strip(" «»") in SENT_FOLDER_NAMES:
        return _sent_folder(client)
    return name


def check_inbox(login: str, password: str, host: str, port: int,
                limit: int = 10, unseen_only: bool = True,
                folder: str = "INBOX", since: str | None = None,
                before: str | None = None) -> list[dict[str, Any]]:
    """Список писем: новые первыми, с отметкой о вложениях.

    folder выбирает папку («sent» — папка отправленного), since и before
    ограничивают период датой ISO. Письмо, которое почта не отдала,
    список не обрывает: непрочитанное письмо читаем заново на новом
    соединении, а после трёх попыток бросаем ошибку — неполный список
    выглядел бы для агента как полный.
    """
    client = _imap(login, password, host, port)
    try:
        target = _select_folder(client, _resolve_folder(client, folder))
        criteria = ["UNSEEN"] if unseen_only else ["ALL"]
        if since:
            criteria.append(f"SINCE {_imap_date(since)}")
        if before:
            criteria.append(f"BEFORE {_imap_date(before)}")
        status, data = client.uid("search", None, *criteria)
        if status != "OK":
            raise errors.TarsError(
                "Почта не отдала список писем. Попробуйте позже.", step="почта"
            )
        uids = data[0].split()[-max(1, min(int(limit), 50)):]
        result = []
        for uid in reversed(uids):
            letter = None
            reason = ""
            for attempt in range(3):
                try:
                    fetch_status, raw = client.uid("fetch", uid, "(RFC822)")
                    if fetch_status == "OK" and raw and raw[0]:
                        letter = _decode_message(raw[0][1])
                        break
                    reason = f"статус: {fetch_status}"
                except (imaplib.IMAP4.abort, OSError, ssl.SSLError,
                        socket.error) as exc:
                    reason = f"{type(exc).__name__}: {exc}"
                if attempt < 2:
                    # Соединение оборвалось: новое соединение, та же папка,
                    # тот же UID. Часть списка молча не отдаём.
                    _close(client)
                    client = _imap(login, password, host, port)
                    _select_folder(client, target)
            if letter is None:
                text = (f"письмо {uid.decode('utf-8', 'ignore')} "
                        f"не прочитано ({reason})")
                errors.log_error(text, "список писем")
                raise errors.TarsError(
                    "Почта отдала часть писем и оборвала соединение. "
                    "Список неполный — повторите проверку.",
                    step="почта",
                )
            result.append({
                "uid": uid.decode("utf-8", "ignore"),
                "from": letter["from"],
                "subject": letter["subject"],
                "date": letter["date"],
                "attachments": [item["filename"]
                                for item in letter["attachments"]],
            })
        return result
    finally:
        _close(client)


def read_letter(login: str, password: str, host: str, port: int,
                uid: str) -> dict[str, Any]:
    """Читает одно письмо целиком: текст и вложения."""
    client = _imap(login, password, host, port)
    try:
        client.select(_folder_token("INBOX"), readonly=True)
        status, raw = client.uid("fetch", str(uid).encode(), "(RFC822)")
        if status != "OK" or not raw or not raw[0]:
            raise errors.TarsError(
                "Письмо не найдено. Возможно, его удалили.", step="почта"
            )
        return _decode_message(raw[0][1])
    finally:
        _close(client)


def mark_seen(login: str, password: str, host: str, port: int,
              uid: str) -> None:
    """Помечает письмо прочитанным. Повторный показ одного письма не нужен."""
    client = _imap(login, password, host, port)
    try:
        client.select(_folder_token("INBOX"))
        client.uid("store", str(uid).encode(), "+FLAGS", "(\\Seen)")
    finally:
        _close(client)


def save_attachments(letter: dict[str, Any]) -> list[str]:
    """Кладёт вложения письма в базу знаний. Возвращает названия."""
    saved = []
    for item in letter.get("attachments") or []:
        try:
            knowledge.add_file(item["filename"], item["data"], "employee")
            saved.append(item["filename"])
        except errors.TarsError as exc:
            errors.log_error(exc, f"вложение письма {item.get('filename')}")
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, f"вложение письма {item.get('filename')}")
    return saved


def _ru_date(value: str | None) -> str:
    """Дата ISO в вид дд.мм.гггг. Не разобралась — показываем как есть."""
    text = str(value or "").strip()
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return text
    return day.strftime("%d.%m.%Y")


def _folder_label(folder: str) -> str:
    """Название папки для человека: «Входящие» или «Отправленные»."""
    name = str(folder or "inbox").strip().lower().strip(" «»")
    if name in SENT_FOLDER_NAMES or name.startswith("отправлен"):
        return "«Отправленные»"
    return "«Входящие»"


def _period_text(since: str | None, before: str | None) -> str:
    """Период показа: «с 15.12.2026», «до 17.12.2026», «за …–…»."""
    start = _ru_date(since) if since else ""
    end = _ru_date(before) if before else ""
    if start and end:
        return f"за {start}–{end}"
    if start:
        return f"с {start}"
    return f"до {end}" if end else ""


def inbox_text(letters: list[dict[str, Any]], folder: str = "inbox",
               since: str | None = None,
               before: str | None = None) -> str:
    """Текст списка писем для чата.

    Первая строка всегда называет область показа: папку, период и
    количество. Без неё «новых писем нет» нельзя отличить от «ящик не
    проверялся», и агент отвечает не по тому, что прочитал.
    """
    scope = f"Писем в {_folder_label(folder)}: {len(letters)}"
    period = _period_text(since, before)
    if period:
        scope += f" ({period})"
    if not letters:
        return f"{scope} — писем нет."
    lines = [scope]
    for letter in letters:
        mark = ""
        if letter["attachments"]:
            mark = f" (вложения: {', '.join(letter['attachments'])})"
        lines.append(f"• №{letter['uid']} {letter['subject']} — "
                     f"{letter['from']}{mark}")
    return "\n".join(lines)