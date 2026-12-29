"""Проверки этапа: имена папок IMAP и причина отказа почты.

Яндекс отвечает «BAD [CLIENTBUG] EXAMINE Bad folder name» на имя папки
кириллицей без кавычек. Поэтому имя уходит в кавычках (или в кодировке
IMAP UTF-7), а форма, которую сервер принял, проверяется на живом
соединении. Тесты идут без почты: imaplib.IMAP4_SSL заменяем подставным
сервером, который повторяет поведение Яндекса. База и ключи свои на
каждый тест.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import imaplib  # noqa: E402
import pytest  # noqa: E402

from tars import config, db, errors, mail, mailbox, secrets  # noqa: E402

SENT_CYRILLIC = "\u041e\u0442\u043f\u0440\u0430\u0432\u043b\u0435\u043d\u043d\u044b\u0435"
SENT_QUOTED = '"' + SENT_CYRILLIC + '"'
SENT_UTF7 = '"&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-"'

LETTER_BYTES = (
    b"From: Client <client@example.com>\r\n"
    b"To: ip@example.com\r\n"
    b"Subject: Schet na oplatu\r\n"
    b"Date: Mon, 15 Dec 2026 10:00:00 +0300\r\n"
    b"\r\n"
    + "\u0422\u0435\u043a\u0441\u0442 \u043f\u0438\u0441\u044c\u043c\u0430.".encode("utf-8")
)


def _bare_atom_ok(name: str) -> bool:
    """Имя без кавычек, которое IMAP читает как атом.

    Живой Яндекс отвечает «Bad folder name» на имя с «&» и «,» без
    кавычек: так выглядит имя папки в кодировке IMAP, отправленное
    голым атомом. В кавычках сервер принимает любое имя.
    """
    if len(name) < 2 or name[0] != '"' or name[-1] != '"':
        return False
    return True


class StrictIMAP:
    """IMAP-сервер вроде Яндекс: имя папки без кавычек не принимает.

    Отказ повторяет ответ Яндекса дословно: тот же текст и та же
    структура данных, поэтому код принимает ту же ветку, что и на живом
    сервере.
    """

    created: list["StrictIMAP"] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.selects: list[tuple[str, bool]] = []
        self.appends: list[tuple[str, bytes]] = []
        self.lists = 0
        StrictIMAP.created.append(self)

    def login(self, user: str, password: str) -> tuple[str, list]:
        return ("OK", [b""])

    def _accepts(self, folder: Any) -> bool:
        name = folder if isinstance(folder, str) else ""
        if not name:
            return True
        if _bare_atom_ok(name):
            return True
        # Не в кавычках: годится только имя из безопасых символов.
        return name.isascii() and all(
            char.isalnum() or char in "-_./+" for char in name)

    def list(self) -> tuple[bytes, list]:
        self.lists += 1
        line = f'(\\HasNoChildren) "/" "{SENT_CYRILLIC}"'
        return (b"OK", [line.encode("utf-8")])

    def select(self, folder: str, readonly: bool = False) -> tuple[str, list]:
        self.selects.append((folder, readonly))
        if not self._accepts(folder):
            raise imaplib.IMAP4.error(
                "EXAMINE command error: BAD "
                "[b'[CLIENTBUG] EXAMINE Bad folder name']"
            )
        return ("OK", [b""])

    def append(self, folder: str, flags: str, date_time: str,
               message: bytes) -> tuple[str, list]:
        self.appends.append((folder, message))
        if not self._accepts(folder):
            raise imaplib.IMAP4.error(
                "APPEND command error: BAD "
                "[b'[CLIENTBUG] APPEND Bad folder name']"
            )
        return ("OK", [b""])

    def uid(self, command: str, *args: Any) -> tuple[str, list]:
        if command == "search":
            return ("OK", [b"101 102"])
        if command == "fetch":
            return ("OK", [(b"101 (RFC822 {100})", LETTER_BYTES)])
        raise AssertionError(command)

    def close(self) -> tuple[str, list]:
        return ("OK", [b""])

    def logout(self) -> tuple[str, list]:
        return ("OK", [b"Bye"])


class NeverAcceptsIMAP(StrictIMAP):
    """IMAP-сервер, который не принимает ни один вид имени папки."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        NeverAcceptsIMAP.created.append(self)

    created: list["NeverAcceptsIMAP"] = []

    def _accepts(self, folder: Any) -> bool:
        return False


class AsciiOnlyIMAP(StrictIMAP):
    """IMAP-сервер, который работает с именами только в кодировке IMAP.

    Точная копия imaplib без «ENABLE UTF8=ACCEPT»: строковый аргумент
    сервер получает в своей кодировке, и имя кириллицей не уходит на
    провод. Живой Яндекс отвечает «BAD [CLIENTBUG] EXAMINE Bad folder
    name» на имя без кавычек, а кириллица в UTF-8 до него вообще не
    доходит, поэтому остаётся кодировка IMAP UTF-7.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        AsciiOnlyIMAP.created.append(self)

    created: list["AsciiOnlyIMAP"] = []

    def select(self, folder: str, readonly: bool = False) -> tuple[str, list]:
        self.selects.append((folder, readonly))
        if not folder.isascii():
            # imaplib кодирует аргумент своей кодировкой: без UTF8=ACCEPT
            # кириллица падает до отправки, байты на провод не уходят.
            raise UnicodeEncodeError("ascii", folder, 0, len(folder),
                                     "ordinal not in range(128)")
        if not self._accepts(folder):
            raise imaplib.IMAP4.error(
                "EXAMINE command error: BAD "
                "[b'[CLIENTBUG] EXAMINE Bad folder name']"
            )
        return ("OK", [b""])

    def append(self, folder: str, flags: str, date_time: str,
               message: bytes) -> tuple[str, list]:
        self.appends.append((folder, message))
        if not folder.isascii():
            raise UnicodeEncodeError("ascii", folder, 0, len(folder),
                                     "ordinal not in range(128)")
        if not self._accepts(folder):
            raise imaplib.IMAP4.error(
                "APPEND command error: BAD "
                "[b'[CLIENTBUG] APPEND Bad folder name']"
            )
        return ("OK", [b""])

    def list(self) -> tuple[bytes, list]:
        self.lists += 1
        # Сервер без UTF8=ACCEPT отдаёт имя в кодировке IMAP.
        line = '(\\HasNoChildren) "/" "&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-"'
        return (b"OK", [line.encode("ascii")])


def prepare() -> None:
    """Своя база и свои ключи: чужие настройки тест не трогает."""
    temp = Path(tempfile.mkdtemp(prefix="tars_imap_folder_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    secrets.set_value(mail.EMAIL_SECRET, "ip@example.com")
    secrets.set_value(mail.PASSWORD_SECRET, "app-password")


@pytest.fixture(autouse=True)
def isolated_config():
    saved = (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
             config.SECRET_KEY_PATH)
    prepare()
    yield
    (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
     config.SECRET_KEY_PATH) = saved
    db.reset()


def connect() -> tuple[str, str, str, int]:
    return "ip@example.com", "app-password", "imap.yandex.ru", 993


def test_folder_token_quotes_cyrillic() -> None:
    """Имя папки для IMAP: ASCII как есть, кириллица в кавычках."""
    assert mailbox._folder_token("INBOX") == "INBOX"
    assert mailbox._folder_token("Sent") == "Sent"
    assert mailbox._folder_token(SENT_CYRILLIC) == SENT_QUOTED
    # Имя с пробелом: пробел деляет атом, сервер такое без кавычек не
    # читает как одно имя.
    assert mailbox._folder_token("My Folder") == '"My Folder"'
    # Имя уже в кавычках: тот же вид, без двойных кавычек.
    assert mailbox._folder_token(SENT_QUOTED) == SENT_QUOTED
    assert mailbox._unquote(SENT_QUOTED) == SENT_CYRILLIC


def test_folder_token_falls_back_to_utf7() -> None:
    """Нет UTF-8 для имени — уходит кодировкой IMAP UTF-7."""
    broken = "Bad\ud800Name"
    token = mailbox._folder_token(broken)
    assert token.startswith('"') and token.endswith('"')
    assert token == '"' + mailbox._utf7_text(broken) + '"'
    # @allow: ampersand is escaped, the rest stays ASCII for the server.
    assert mailbox._utf7_text("A&B").isascii()
    assert mailbox._utf7_text(SENT_CYRILLIC).isascii()


def test_folder_forms_try_raw_first() -> None:
    """Порядок попыток: как есть, кавычки UTF-8, кавычки UTF-7."""
    forms = mailbox._folder_forms(SENT_CYRILLIC)
    assert forms[0] == SENT_CYRILLIC
    assert SENT_QUOTED in forms
    assert SENT_UTF7 in forms
    assert mailbox._folder_forms("INBOX") == ["INBOX"]


def test_check_inbox_sent_survives_quoted_folder(monkeypatch) -> None:
    """Папка «Отправленные» открывается кавычками, список писем приходит."""
    StrictIMAP.created = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", StrictIMAP)
    letters = mailbox.check_inbox(*connect(), folder="sent")
    client = StrictIMAP.created[0]
    assert len(letters) == 2, "список писем из «Отправленных» прочитан"
    assert client.lists == 1, "папку отправленных ищем по LIST"
    # Первая попытка — имя как его отдаёт LIST; сервер его отвергает.
    assert (SENT_CYRILLIC, True) in client.selects
    # Затем имя в кавычках: именно оно открыло папку.
    assert (SENT_QUOTED, True) in client.selects
    assert client.selects[-1][0] in (SENT_QUOTED, SENT_UTF7)


def test_save_sent_copy_appends_quoted_folder(monkeypatch) -> None:
    """Копия письма кладётся в папку, название которой сервер принял."""
    StrictIMAP.created = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", StrictIMAP)
    saved = mailbox.save_sent_copy(*connect(), LETTER_BYTES)
    client = StrictIMAP.created[0]
    assert saved is True
    folder, message = client.appends[0]
    assert folder in (SENT_QUOTED, SENT_UTF7), "копия ушла в кавычки"
    assert message == LETTER_BYTES
    # Папка открыта на запись: копию в неё кладёт APPEND.
    assert (SENT_QUOTED, False) in client.selects


def test_check_inbox_falls_back_to_utf7_when_utf8_blocked(monkeypatch) -> None:
    """Кодировка IMAP спасает, когда UTF-8 в имени до сервера не доходит.

    imaplib кодирует аргумент своей кодировкой: без «ENABLE UTF8=ACCEPT»
    имя кириллицей не уходит на провод. Именно поэтому имя папки
    «Отправленные» уходит в кодировке IMAP UTF-7.
    """
    AsciiOnlyIMAP.created = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", AsciiOnlyIMAP)
    letters = mailbox.check_inbox(*connect(), folder="sent")
    client = AsciiOnlyIMAP.created[0]
    assert len(letters) == 2, "список писем из «Отправленных» прочитан"
    assert client.lists == 1, "папку отправленных ищем по LIST"
    # Живой сервер отдал имя в кодировке IMAP, и без кавычек отвечает
    # «Bad folder name»: в команду уходит закавыченный вид. Голый атом
    # уже пробован первым, поэтому выбирается кавычки.
    assert (SENT_UTF7, True) in client.selects, "имя ушло в кавычках UTF-7"
    assert client.selects[0][0] == SENT_UTF7.strip('"')
    assert client.selects[-1][0] == SENT_UTF7


def test_folder_error_names_server_reply(monkeypatch) -> None:
    """Сервер не принял ни один вид имени: текст ошибки называет ответ."""
    NeverAcceptsIMAP.created = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", NeverAcceptsIMAP)
    with pytest.raises(errors.TarsError) as raised:
        mailbox.check_inbox(*connect(), folder="sent")
    message = raised.value.message
    assert "[CLIENTBUG] EXAMINE Bad folder name" in message
    assert SENT_CYRILLIC in message
    client = NeverAcceptsIMAP.created[0]
    # Три формы имени: raw, кавычки UTF-8, кавычки UTF-7.
    assert len(client.selects) == 3


def test_mail_check_names_server_error(monkeypatch) -> None:
    """Отказ IMAP доходит до пользователя с ответом сервера."""

    def refuse(**kwargs: Any) -> list[dict[str, Any]]:
        raise imaplib.IMAP4.error(
            "EXAMINE command error: BAD "
            "[b'[CLIENTBUG] EXAMINE Bad folder name']"
        )

    monkeypatch.setattr(mail, "list_inbox", refuse)
    text = mail.tool_mail_check({"folder": "sent"})
    assert "Bad folder name" in text
    assert "imaplib.IMAP4.error" in text
    assert "\u041d\u0435 \u043f\u043e\u043b\u0443\u0447\u0438\u043b\u043e\u0441\u044c" not in text


def main() -> int:
    raise SystemExit(pytest.main([__file__, "-q"]))


if __name__ == "__main__":
    main()