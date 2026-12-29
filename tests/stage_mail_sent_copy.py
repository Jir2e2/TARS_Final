"""Проверки этапа: отправку не выдумать, список писем не обрезать.

Тесты идут без почты: smtplib.SMTP_SSL и imaplib.IMAP4_SSL заменяем
подставными серверами, поэтому проверяем ровно то, что возвращает код:
ответ сервера по адресам, копию в «Отправленные» и полный список писем.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import imaplib  # noqa: E402
import pytest  # noqa: E402
import smtplib  # noqa: E402

from tars import agent, config, db, errors, mail, mailbox, secrets  # noqa: E402

LETTER_BYTES = (
    b"From: Client <client@example.com>\r\n"
    b"To: ip@example.com\r\n"
    b"Subject: Schet na oplatu\r\n"
    b"Date: Mon, 15 Dec 2026 10:00:00 +0300\r\n"
    b"\r\n"
    + "Текст письма для проверки.".encode("utf-8")
)


class FakeSMTP:
    """SMTP-сервер: отдаёт ответ DATA с номером очереди."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.data_called = False

    def login(self, user: str, password: str) -> None:
        return None

    def sendmail(self, from_addr: str, to_addrs: list[str], msg: bytes,
                 mail_options: list[str] | None = None,
                 rcpt_options: dict | None = None) -> dict[str, tuple]:
        self.data_called = True
        self.data(msg)
        return {}

    def data(self, msg: bytes) -> tuple[int, bytes]:
        return (250, b"2.0.0 Ok: queued as TESTQUEUE")

    def quit(self) -> None:
        return None


class RefusingSMTP(FakeSMTP):
    """SMTP-сервер: адрес получателя не принят."""

    def sendmail(self, from_addr: str, to_addrs: list[str], msg: bytes,
                 mail_options: list[str] | None = None,
                 rcpt_options: dict | None = None) -> dict[str, tuple]:
        raise smtplib.SMTPRecipientsRefused(
            {"zakaz@example.com": (550, b"no such user")}
        )


class FakeIMAP:
    """IMAP-сервер: список писем отдаёт, сами письма тоже."""

    created: list["FakeIMAP"] = []
    fetched: list[bytes] = []
    failed: list[bytes] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.selects: list[tuple[str, bool]] = []
        self.searches: list[tuple[str, ...]] = []
        FakeIMAP.created.append(self)

    def login(self, user: str, password: str) -> tuple[str, list]:
        return ("OK", [b""])

    def select(self, folder: str, readonly: bool = False) -> tuple[str, list]:
        self.selects.append((folder, readonly))
        return ("OK", [b""])

    def uid(self, command: str, *args: Any) -> tuple[str, list]:
        if command == "search":
            self.searches.append(tuple(str(item) for item in args))
            return ("OK", [b"101 102"])
        if command == "fetch":
            FakeIMAP.fetched.append(args[0])
            return ("OK", [(b"101 (RFC822 {100})", LETTER_BYTES)])
        raise AssertionError(command)

    def close(self) -> tuple[str, list]:
        return ("OK", [b""])

    def logout(self) -> tuple[str, list]:
        return ("OK", [b"Bye"])


class FlakyIMAP(FakeIMAP):
    """IMAP-сервер: первое письмо один раз обрывает соединение."""

    def uid(self, command: str, *args: Any) -> tuple[str, list]:
        if command == "fetch" and args[0] == b"101":
            if args[0] not in FakeIMAP.failed:
                FakeIMAP.failed.append(args[0])
                raise imaplib.IMAP4.abort("socket error: EOF")
        return super().uid(command, *args)


class SilentIMAP(FakeIMAP):
    """IMAP-сервер: письмо не отдаёт никогда."""

    def uid(self, command: str, *args: Any) -> tuple[str, list]:
        if command == "fetch":
            FakeIMAP.fetched.append(args[0])
            return ("NO", [None])
        return super().uid(command, *args)


class ListedIMAP(FakeIMAP):
    """IMAP-сервер с полным списком папок ящика."""

    def list(self) -> tuple[bytes, list]:
        line = '(\\HasNoChildren) "/" "Отправленные"'
        return (b"OK", [line.encode("utf-8")])


def prepare() -> Path:
    temp = Path(tempfile.mkdtemp(prefix="tars_mail_sent_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    secrets.set_value(mail.EMAIL_SECRET, "ip@example.com")
    secrets.set_value(mail.PASSWORD_SECRET, "app-password")
    return temp


@pytest.fixture(autouse=True)
def isolated_config():
    """Своя база и свои ключи на каждый тест: чужие настройки не трогаем."""
    saved = (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
             config.SECRET_KEY_PATH)
    prepare()
    yield
    (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
     config.SECRET_KEY_PATH) = saved
    db.reset()


def test_send_reports_server_answer(monkeypatch) -> None:
    prepare()
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    copies: list[bytes] = []
    monkeypatch.setattr(
        mail, "save_sent_copy",
        lambda *args, **kwargs: copies.append(args[4]) or True)
    text = mail.send_message("zakaz@example.com", "Разъяснение",
                             "Прошу прислать документы.")
    assert "Письмо отправлено на zakaz@example.com" in text
    assert "zakaz@example.com: 250 2.0.0 Ok: queued as TESTQUEUE" in text
    assert len(copies) == 1 and copies[0], "копия ушла в «Отправленные»"


def test_send_warns_when_copy_fails(monkeypatch) -> None:
    prepare()
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)

    def refuse(*args: Any, **kwargs: Any) -> bool:
        raise errors.TarsError("Почта не приняла копию: сбой IMAP", step="почта")

    monkeypatch.setattr(mail, "save_sent_copy", refuse)
    text = mail.send_message("zakaz@example.com", "Разъяснение", "Текст письма.")
    assert "Письмо отправлено на zakaz@example.com" in text
    assert "Копия в «Отправленные» не сохранена:" in text
    assert "Почта не приняла копию: сбой IMAP" in text

    monkeypatch.setattr(mail, "save_sent_copy", lambda *a, **kw: False)
    text = mail.send_message("zakaz@example.com", "Разъяснение", "Текст письма.")
    assert "Копия в «Отправленные» не сохранена: почта не подтвердила" in text


def test_send_keeps_refused_recipients(monkeypatch) -> None:
    prepare()
    monkeypatch.setattr(smtplib, "SMTP_SSL", RefusingSMTP)
    try:
        mail.send_message("zakaz@example.com", "Разъяснение", "Текст письма.")
    except errors.TarsError as exc:
        assert "почта не смогла отправить" in exc.message.lower()
        assert "zakaz@example.com: 550" in exc.message
        assert "no such user" in exc.message
    else:
        raise AssertionError("отказ адресату должен стать ошибкой отправки")


def test_inbox_retries_then_raises(monkeypatch) -> None:
    prepare()
    FakeIMAP.created = []
    FakeIMAP.fetched = []
    FakeIMAP.failed = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", FlakyIMAP)
    letters = mailbox.check_inbox("ip@example.com", "app-password",
                                  "imap.yandex.ru", 993)
    assert len(letters) == 2, "письмо прочитано со второй попытки"
    # Первое соединение плюс переподключение после обрыва.
    assert len(FakeIMAP.created) == 2, "обрыв соединения лечится reconnect"
    assert [item[0] for item in FakeIMAP.created[0].selects] == ["INBOX"]


def test_inbox_never_returns_partial_list(monkeypatch) -> None:
    prepare()
    FakeIMAP.created = []
    FakeIMAP.fetched = []
    FakeIMAP.failed = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", SilentIMAP)
    try:
        mailbox.check_inbox("ip@example.com", "app-password",
                            "imap.yandex.ru", 993)
    except errors.TarsError as exc:
        assert "Список неполный" in exc.message
    else:
        raise AssertionError("неполный список не должен выглядеть полным")
    # Три попытки на письмо: начальное соединение и два переподключения.
    # Ход останавливается на первом непрочитанном письме, не дочитывая
    # остальные до неполного списка.
    assert len(FakeIMAP.created) == 3, "на каждое письмо три попытки"
    assert len(FakeIMAP.fetched) == 3, "письмо пробуем читать трижды"


def test_inbox_sent_folder_and_period(monkeypatch) -> None:
    prepare()
    FakeIMAP.created = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", ListedIMAP)
    mailbox.check_inbox("ip@example.com", "app-password", "imap.yandex.ru", 993,
                        folder="sent", since="2026-12-15",
                        before="2026-12-17")
    client = FakeIMAP.created[0]
    assert ("Отправленные", True) in client.selects, "папку ищем по списку"
    assert "SINCE 15-Dec-2026" in client.searches[0]
    assert "BEFORE 17-Dec-2026" in client.searches[0]


def test_inbox_text_names_scope() -> None:
    empty = mailbox.inbox_text([], folder="sent", since="2026-12-15",
                               before="2026-12-17")
    assert "Писем в «Отправленные»: 0" in empty
    assert "(за 15.12.2026–17.12.2026)" in empty
    assert "писем нет" in empty
    letters = [{"uid": "7", "from": "client@example.com",
                "subject": "Счёт", "date": "", "attachments": []}]
    text = mailbox.inbox_text(letters)
    assert "Писем в «Входящие»: 1" in text


def test_agent_rejects_claims_without_tools() -> None:
    assert agent._claims_send("Отправил на оба адреса. Сервер принял.")
    assert agent._claims_send("Вот ответ: 250 2.0.0 Ok: queued as A364A9107C")
    assert not agent._claims_send("Письмо не отправлено: почта не ответила.")
    assert not agent._claims_send("Документ готов, держите файл.")
    assert agent._claims_mailbox("Новых писем за сегодня нет.")
    assert agent._claims_mailbox("В ящике ничего не приходило.")
    assert not agent._claims_mailbox("Всё готово, смотрите смету выше.")


def test_tool_mail_check_errors_name_reason(monkeypatch) -> None:
    prepare()

    def broken(**kwargs: Any) -> list[dict[str, Any]]:
        raise errors.TarsError("Почта отдала часть писем и оборвала "
                               "соединение. Список неполный — повторите "
                               "проверку.", step="почта")

    monkeypatch.setattr(mail, "list_inbox", broken)
    text = mail.tool_mail_check({})
    assert "Список неполный" in text