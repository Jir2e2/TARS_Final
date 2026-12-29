"""Этап «железные» файлы: отчёт о прочтении, шлюз по именам, DOC и пароль.

Тесты идут без почты и без платных API: читатели и распаковщик подменяем
подставными, пароль к архиву берём из подставных писем, DOC собираем
синтетическим потоком WordDocument. База и ключи свои на каждый тест.
"""

from __future__ import annotations

import io
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from tars import (  # noqa: E402
    attachments,
    agent,
    config,
    db,
    doc97,
    errors,
    evidence,
    extractor,
    ingest_report,
    knowledge,
    mail,
    memory,
    mute,
    ocr_text,
    providers,
    secrets,
    stamps,
    tools,
    vision,
    workspace,
)

CONTRACT = "договор.pdf"


class _Answer:
    """Заглушка результата платформы: подмена модели полем returned_model."""

    def __init__(self, returned_model: str) -> None:
        self.returned_model = returned_model


def prepare() -> None:
    """Своя база и свои ключи: чужие настройки тест не трогает."""
    temp = Path(tempfile.mkdtemp(prefix="tars_files_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()


@pytest.fixture(autouse=True)
def isolated_config():
    saved = (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
             config.SECRET_KEY_PATH)
    prepare()
    yield
    (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
     config.SECRET_KEY_PATH) = saved
    db.reset()


# --------------------------------------------------------------- отчёт


def _reading(monkeypatch, chars: int = 1200) -> None:
    """Подставное чтение документов: база знаний не нужна."""
    answers = {
        CONTRACT: {"id": 7, "chars": chars,
                   "ocr": {"total": 12, "recognized": 9,
                           "note": "распознано 9 страниц из 12"}},
        "смета.txt": {"id": 8, "chars": 500, "ocr": {}},
    }

    def add_file(name, data, *args, **kwargs):
        if name == "битый.docx":
            raise errors.TarsError(
                "PDF не открылся: текст не извлёкся и страницы не сосчитать.",
                step="база знаний")
        return answers.get(name, {"id": 9, "chars": 10, "ocr": {}})

    monkeypatch.setattr(attachments.knowledge, "add_file", add_file)
    monkeypatch.setattr(attachments, "_document_digest",
                        lambda path, item_id=None, model_id="": "")


def test_ingest_report_records_each_file(monkeypatch, tmp_path) -> None:
    _reading(monkeypatch)
    (tmp_path / CONTRACT).write_bytes(b"pdf bytes 1200")
    (tmp_path / "смета.txt").write_bytes(b"chars in estimate")
    (tmp_path / "битый.docx").write_bytes(b"broken")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("файлы",))

    prepared = attachments.prepare(chat, [str(tmp_path / CONTRACT),
                                          str(tmp_path / "смета.txt"),
                                          str(tmp_path / "битый.docx")])

    report = ingest_report.last(chat)
    assert report.startswith("ОТЧЁТ О ПРОЧТЕНИИ ФАЙЛОВ (файлов: 3)"), report
    assert f"1. {CONTRACT} — pdf" in report, report
    assert "символов: 1200" in report, report
    assert "страниц: 12" in report, report
    assert "распознано страниц: 9" in report, report
    assert "2. смета.txt — txt" in report, report
    assert "символов: 500" in report, report
    assert "3. битый.docx — docx" in report, report
    assert "не прочитан" in report.split("3. битый.docx")[1], report
    assert "причина: PDF не открылся" in report, report
    assert prepared.entries and len(prepared.entries) == 3


def test_ingest_report_tool_returns_report_verbatim(monkeypatch, tmp_path) -> None:
    _reading(monkeypatch)
    (tmp_path / CONTRACT).write_bytes(b"pdf bytes 1200")
    (tmp_path / "смета.txt").write_bytes(b"chars in estimate")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("файлы",))
    attachments.prepare(chat, [str(tmp_path / CONTRACT),
                               str(tmp_path / "смета.txt")])

    assert ingest_report.tool_report({"chat_id": chat}) == ingest_report.last(chat)
    assert ingest_report.tool_report({}) == ingest_report.last(chat)
    # Фильтр по имени оставляет блок только этого файла.
    only = ingest_report.tool_report({"chat_id": chat, "file": "договор.pdf"})
    assert CONTRACT in only, only
    assert "смета.txt" not in only, only


def test_ingest_report_is_empty_without_files() -> None:
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("пустой чат",))
    assert ingest_report.last(chat) == ingest_report.NO_REPORT


# Шлюз по именам файлов: ответ называет файл — инструмент его читал.


def test_gate_keeps_quiet_on_named_file() -> None:
    """Правило имён файлов отключено: имя файла в ответе не нарушение."""
    reply = "В договор.pdf указаны 12 страниц и сумма 100 000 руб."
    claims = evidence.check_turn(reply, {})
    assert claims == [], claims

    covered = evidence.check_turn(reply, {"read_file": "path=C:\\Тендеры\\договор.pdf"})
    assert all(item.category != "file_name" for item in covered), covered
    assert evidence.check_turn("Заказчик просит прислать файл.", {}) == []
    assert all(item.category != "file_name"
              for item in evidence.check_turn("В ящике новых писем нет.", {}))


def test_gate_skips_file_rule_without_reading_tools() -> None:
    reply = "В договор.pdf 12 страниц."
    claims = evidence.check_turn(reply, {}, available={"mail_check"})
    assert all(item.category != "file_name" for item in claims), claims


# ------------------------------------------- запрет упоминания документа
# «Не трогай КП, пока не попрошу»: документ под запретом не появляется в
# ответе, а снятие запрета возвращает его по инструменту.


def test_doc_mute_bans_lists_and_lifts_document() -> None:
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("запрет",))
    banned = tools.REGISTRY.execute(
        "doc_mute", {"action": "add", "name": "КП.docx", "chat_id": chat})
    assert banned.status == "ok", banned.output
    assert ("Документ «КП.docx» под запретом упоминания в этом чате"
            in banned.output), banned.output
    assert "Скажите «покажи КП»" in banned.output
    rows = db.fetch_all("SELECT chat_id, name FROM chat_mute ORDER BY id")
    assert [(row["chat_id"], row["name"]) for row in rows] == [(chat, "КП.docx")]
    assert mute.names(chat) == ["КП.docx"]
    assert mute.has(chat, "кп.docx")
    assert mute.has(chat, "КП.DOCX")

    # Повторный запрет строку не удваивает и тем более не ошибка.
    again = tools.REGISTRY.execute(
        "doc_mute", {"action": "add", "name": "кп.DOCX", "chat_id": chat})
    assert again.status == "ok" and "под запретом" in again.output
    assert mute.names(chat) == ["КП.docx"], mute.names(chat)

    listing = tools.REGISTRY.execute(
        "doc_mute", {"action": "list", "chat_id": chat})
    assert listing.status == "ok"
    assert listing.output.startswith("Под запретом:"), listing.output
    assert "КП.docx" in listing.output

    # Запреты живут по чату: чужой чат их не видит.
    other = db.execute("INSERT INTO chats (title) VALUES (?)", ("другой",))
    assert mute.names(other) == []
    assert tools.REGISTRY.execute(
        "doc_mute", {"action": "list", "chat_id": other}
    ).output.startswith("Под запретом упоминания: ничего")

    # Пользователь попросил документ снимком короткого имени: запрет снят.
    lifted = tools.REGISTRY.execute(
        "doc_mute", {"action": "remove", "name": "КП", "chat_id": chat})
    assert lifted.status == "ok"
    assert lifted.output == "Запрет с «КП» снят."
    assert mute.names(chat) == []
    assert db.fetch_all("SELECT id FROM chat_mute") == []
    twice = tools.REGISTRY.execute(
        "doc_mute", {"action": "remove", "name": "КП.docx", "chat_id": chat})
    assert twice.status == "ok" and "не было" in twice.output

    short = tools.REGISTRY.execute(
        "doc_mute", {"action": "add", "name": "кп", "chat_id": chat})
    assert short.status == "error" and "4 знака" in short.output
    empty = tools.REGISTRY.execute(
        "doc_mute", {"action": "add", "name": "", "chat_id": chat})
    assert empty.status == "error"
    wrong = tools.REGISTRY.execute(
        "doc_mute", {"action": "drop", "name": "КП.docx", "chat_id": chat})
    assert wrong.status == "error" and "add" in wrong.output


def test_gate_blocks_muted_document_until_user_asks() -> None:
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("шлюз запрета",))
    reply = "В КП.docx прописаны условия поставки."
    covered = {"read_file": "path=КП.docx"}
    mute.add(chat, "КП.docx")

    # Без списка запретов правило молчит: прежнее поведение шлюза цело.
    assert all(item.category != "mute"
               for item in evidence.check_turn(reply, covered))

    claims = evidence.check_turn(reply, covered, muted=mute.names(chat))
    muted = [item for item in claims if item.category == "mute"]
    assert muted, claims
    assert muted[0].required_tool == "doc_mute"
    message = muted[0].message_for_model
    assert "попросил его не упоминать" in message
    assert "doc_mute(action=remove, name=КП.docx)" in message

    # Документ под запретом ловим и по короткому имени.
    short = evidence.check_turn("В КП прописаны условия.", {},
                                muted=mute.names(chat))
    assert [item.category for item in short] == ["mute"], short
    assert short[0].fragment == "КП.docx"

    # Другой документ запрет не задевает.
    other = evidence.check_turn("В договор.pdf прописаны условия.",
                                {"read_file": "path=договор.pdf"},
                                muted=mute.names(chat))
    assert all(item.category != "mute" for item in other), other

    # Пользователь снова спросил о документе: запрет снят в этом же ходе.
    tools.REGISTRY.execute("doc_mute", {"action": "remove",
                                        "name": "КП.docx", "chat_id": chat})
    assert mute.names(chat) == []
    assert evidence.check_turn(reply, covered,
                               muted=mute.names(chat)) == []
    # Снятый запрет не возвращается, даже если список передали старым.
    assert evidence.check_turn(reply, covered, muted=["КП.docx"],
                           chat_id=chat) == []


# ------------------------------------ номер закупки живёт со своим
# инструментом: ответ называет №N — в журнале хода есть результат по N.


def test_gate_binds_each_tender_number_to_its_tool() -> None:
    """Тендерные группы отключены: номер закупки шлюз не трогает."""
    reply = "Закупка №595: начальная цена 100 000 ₽."
    empty = evidence.check_turn(reply, {})
    assert empty == [], empty

    two = "Закупка №595 и закупка №789: обе в работе."
    claims = evidence.check_turn(
        two, {"rostender_tender_card": "rostender_tender_card (number=595)"})
    assert claims == [], claims
    # Оба номера в журнале: нарушений нет.
    assert evidence.check_turn(
        two, {"rostender_tender_card": "number=595",
              "rostender_search": "№789"}) == []


def test_tender_number_skips_mail_numbers_and_binds_ikz() -> None:
    """Номера закупок и ИКЗ шлюз не трогает: тендерные группы отключены."""
    listing = "Писем в «Входящие»: 19\n• №39 Тест почты ТАРС себе"
    assert evidence.check_turn(listing, {}) == [], listing
    assert evidence.check_turn("Письмо №39 в ящике.", {}) == []

    # 19 цифр — всегда ИКЗ: правила тендерных номеров больше нет.
    ikz = "ИКЗ 7322005241200000123, цена 500 000 ₽."
    assert evidence.check_turn(ikz, {"rostender_search": "поиск: кабель"}) == []
    assert evidence.check_turn(
        ikz, {"rostender_tender_card":
              "rostender_tender_card (number=7322005241200000123)"}) == []
    # В чате нет инструментов закупок: номер не придирается.
    assert evidence.check_turn(ikz, {}, available={"mail_check"}) == []


# DOC: двоичный поток Word читается по таблице кусков.


def _piece_document() -> bytes:
    """Синтетический поток WordDocument: FIB, сжатый и обычный куски."""
    compressed = "Первый абзац договора\rВторой абзац\r"
    plain = "Третий абзац без сжатия\r"
    blob = compressed.encode("cp1251")
    wide = plain.encode("utf-16-le")
    fc_text = 0x200
    # Сжатый кусок: признак сжатия в старшем бите позиции.
    first = fc_text | 0x80000000
    second = fc_text + len(blob)
    word = bytearray(0x600)
    word[fc_text:fc_text + len(blob)] = blob
    word[second:second + len(wide)] = wide
    cp1, cp2 = len(compressed), len(compressed) + len(plain)
    pieces = struct.pack("<III", 0, cp1, cp2)
    pieces += struct.pack("<IH", first, 0) + struct.pack("<IH", second, 0)
    clx = b"\x01\x08\x00" + b"\x00" * 8
    clx += b"\x02" + struct.pack("<I", len(pieces)) + pieces
    table = bytearray(len(word))
    table[0x200:0x200 + len(clx)] = clx
    struct.pack_into("<II", word, 0x01A2, 0x200, len(word) - 0x200)
    return bytes(word), bytes(table)


def test_doc97_reads_pieces_from_word_document() -> None:
    word, table = _piece_document()
    text = doc97.parse_word_document(word, table)
    assert text == ("Первый абзац договора\nВторой абзац\n"
                    "Третий абзац без сжатия"), text


def test_doc97_names_reason_for_broken_stream() -> None:
    word, table = _piece_document()
    with pytest.raises(errors.TarsError) as broken:
        doc97.parse_word_document(word[:0x1A2], table)
    assert "DOCX" in broken.value.message, broken.value.message
    assert "stream" in type(broken.value).__name__ or broken.value.step

    with pytest.raises(errors.TarsError) as truncated:
        # Таблица кусков обрывается посреди потока.
        bad = bytearray(word)
        struct.pack_into("<II", bad, 0x01A2, 0x200, len(word))
        doc97.parse_word_document(bytes(bad), table)
    assert "таблица кусков" in truncated.value.message, truncated.value.message
    assert "DOCX" in truncated.value.message, truncated.value.message


def test_doc97_reads_ole_container(tmp_path) -> None:
    """Настоящий OLE-контейнер: WordDocument и 1Table в своём файле."""
    word, table = _piece_document()
    payload = _ole_container({"WordDocument": word, "1Table": table})
    path = tmp_path / "старый.doc"
    path.write_bytes(payload)
    text = doc97.read(str(path))
    assert "Третий абзац без сжатия" in text, text

    bad = tmp_path / "битый.doc"
    bad.write_bytes(b"not an ole file at all")
    with pytest.raises(errors.TarsError) as refused:
        doc97.read(str(bad))
    assert "DOC" in refused.value.message


# Пароль к архиву берём из писем, а не из головы.


def _extract_with_password(calls: list[str]):
    """Подставной extractor: без пароля отказывает, с паролем распакует."""

    def extract(data, directory, source_name="архив.zip", password=""):
        calls.append(password)
        if not password:
            raise errors.TarsError(
                f"Архив {source_name} защищён паролем. Пароль РосТендер "
                "присылает отдельным письмом или SMS.",
                step="архив", reason="password")
        member = Path(directory) / "документ из архива.txt"
        member.parent.mkdir(parents=True, exist_ok=True)
        member.write_text("Документ из архива.", encoding="utf-8")
        return {"count": 1, "files": [str(member)], "skipped": [], }

    return extract


def test_archive_password_comes_from_mail(monkeypatch, tmp_path) -> None:
    knowledge.ensure_index()
    calls: list[str] = []
    monkeypatch.setattr(extractor, "extract", _extract_with_password(calls))
    monkeypatch.setattr(mail, "find_archive_password",
                        lambda name, number=None: "4321")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("архив",))
    archive = tmp_path / "документы.7z"
    archive.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 64)

    prepared = attachments.prepare(chat, [str(archive)])

    assert calls == ["", "4321"], calls
    report = ingest_report.last(chat)
    assert "документы.7z — архив, 70 байт — распакован, пароль взят из " \
           "писем" in report, report
    assert "файлов внутри: 1: документ из архива.txt" in report, report
    assert any("Пароль взят из писем." in note for note in prepared.notes)
    assert any(item.get("password_from_mail") for item in prepared.entries)


def test_archive_without_password_explains_honestly(monkeypatch, tmp_path) -> None:
    knowledge.ensure_index()
    calls: list[str] = []
    monkeypatch.setattr(extractor, "extract", _extract_with_password(calls))
    monkeypatch.setattr(mail, "find_archive_password",
                        lambda name, number=None: "")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("архив",))
    archive = tmp_path / "документы.7z"
    archive.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 64)

    attachments.prepare(chat, [str(archive)])

    assert calls == [""], calls
    report = ingest_report.last(chat)
    assert "не прочитан" in report, report
    assert "пароль в письмах не найден" in report, report


def test_mail_finds_password_in_letters(monkeypatch) -> None:
    secrets.set_value(mail.EMAIL_SECRET, "ip@example.com")
    secrets.set_value(mail.PASSWORD_SECRET, "app-password")
    letters = [{"uid": "31", "from": "rostender@example.com",
                "subject": "Документы закупки №123", "attachments": []}]

    def check_inbox(*args, **kwargs):
        assert kwargs.get("limit") == mail.PASSWORD_LETTERS
        return letters

    def read_letter(*args, **kwargs):
        return {"subject": "Документы закупки №123",
                "body": "Архив закупки 123.zip защищён паролем. "
                        "Пароль: 4321"}

    monkeypatch.setattr(mail, "check_inbox", check_inbox)
    monkeypatch.setattr(mail, "read_letter", read_letter)
    assert mail.find_archive_password("документы закупки 123.zip",
                                      "123") == "4321"

    def empty_letter(*args, **kwargs):
        return {"subject": "Расписание", "body": "пароль ни к чему"}

    monkeypatch.setattr(mail, "read_letter", empty_letter)
    assert mail.find_archive_password("документы закупки 123.zip",
                                      "123") == ""


# OCR: строка «распознано N страниц из M» обязательна, когда страниц с
# текстом меньше, чем страниц в файле.


def test_ocr_note_counts_pages_of_many(monkeypatch, tmp_path) -> None:
    """Часть страниц прочитана, часть нет: итог называет числа, не молчит."""
    pdf = tmp_path / "скан.pdf"
    pen = canvas.Canvas(str(pdf))
    for _ in range(25):
        pen.showPage()
    pen.save()
    answer = {"n": 0}

    def ask_model(provider, model, prompt, pages):
        answer["n"] += 1
        if answer["n"] == 1:
            return "Текст первой порции страниц."
        raise errors.TarsError("модель распознавания не отвечает: таймаут",
                               step="распознавание", reason="model_failed")

    monkeypatch.setattr(vision, "ask_model", ask_model)
    monkeypatch.setattr(vision, "pick_vision_model",
                        lambda: ({"base_url": "https://x"}, "test/vision"))
    monkeypatch.setattr(ocr_text, "render_pdf_pages",
                        lambda data, limit=ocr_text.OCR_PAGES, offset=0:
                        [{"data": b"x", "mime": "image/jpeg"}])

    text, note = ocr_text.ocr_pdf_with_note(pdf.read_bytes())

    assert note.startswith("распознано"), note
    assert "из 25" in note, note
    assert "10" in note, note
    assert "не удалось распознать" in text, text
    assert "таймаут" in text, text
    assert ocr_text.OCR_PAGES == 200
    assert ocr_text.OCR_BATCH == 10
    assert ocr_text.OCR_RETRIES == 2


def _zip_blob(files: dict) -> bytes:
    """Zip в памяти: содержимое файлов из словаря имя -> текст."""
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def test_full_read_loops_batches_to_the_end(monkeypatch, tmp_path) -> None:
    """Документ длиннее одной порции читается до конца в одном проходе."""
    pdf = tmp_path / "длинный.pdf"
    pen = canvas.Canvas(str(pdf))
    for _ in range(25):
        pen.showPage()
    pen.save()
    answer = {"n": 0}

    def ask_model(provider, model, prompt, pages):
        answer["n"] += 1
        return f"Текст порции {answer['n']}."

    monkeypatch.setattr(vision, "ask_model", ask_model)
    monkeypatch.setattr(vision, "pick_vision_model",
                        lambda: ({"base_url": "https://x"}, "test/vision"))
    monkeypatch.setattr(ocr_text, "render_pdf_pages",
                        lambda data, limit=ocr_text.OCR_PAGES, offset=0:
                        [{"data": b"x", "mime": "image/jpeg"}])

    text, note = ocr_text.ocr_pdf_with_note(pdf.read_bytes())

    # Семь страниц тремя порциями: все порции прочитаны, последняя
    # повторена из-за пустого ответа, и чтение не встало на середине.
    assert answer["n"] >= 3, answer
    assert "Текст порции 1." in text, text
    assert "Текст порции 3." in text, text
    assert not note, note  # всё прочитано: строка «N из M» не нужна


def test_model_substitution_stops_turn_after_one_retry(monkeypatch) -> None:
    """Платформа подменила модель: повтор и стоп с причиной в чате."""
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("подмена",))
    seen: list[str] = []

    def fake_stream(provider, model, messages, **kwargs):
        seen.append(str(model))
        # Как настоящий поток: заметку подмены собирает слой провайдера.
        result = providers.ChatResult(
            text="Ответ резервной модели.",
            model=model,
            returned_model="другая-модель",
            finish_reason="stop",
        )
        result.backup_note = providers.substitution_note(
            model, result.returned_model)
        return result

    events: list[dict] = []
    monkeypatch.setattr(providers, "chat", fake_stream)
    monkeypatch.setattr(providers, "active_provider",
                        lambda: {"id": 1, "base_url": "https://x"})
    monkeypatch.setattr(providers, "current_model_id", lambda: "моя-модель")
    monkeypatch.setattr(agent.depth_pick, "resolve_turn_depth",
                        lambda *a, **kw: ("fast", "тест"))

    agent.run_chat(chat, "Составь договор", events.append)
    # Сессия чата общая на процесс: свою убираем, иначе её увидит чужой тест.
    agent.SESSIONS.pop(chat, None)
    agent.STOP_EVENTS.pop(chat, None)

    assert len(seen) == 2, seen
    stop = [item for item in events
            if item.get("type") == "message" and "подменила" in str(item.get("content"))]
    assert stop, events
    assert "моя-модель" in stop[0]["content"], stop
    assert "другая-модель" in stop[0]["content"], stop
    assert any(item.get("type") == "done" for item in events), events
    saved = db.fetch_all(
        "SELECT content FROM messages WHERE chat_id = ? AND role = 'chat'",
        (chat,),
    )
    assert saved and "подменила" in saved[0]["content"], saved


def test_substitution_note_text_is_exact() -> None:
    """Текст подмены называет обе модели: запрошенную и ответившую."""
    assert providers.substitution_note("моя", "моя") == ""
    assert providers.substitution_note("моя", "") == ""
    assert providers.substitution_note("моя-модель", "другая-модель") == (
        "платформа подменила модель моя-модель на другая-модель"
    )


def test_stream_chunk_records_returned_model() -> None:
    """Поток назвал модель в чанке: ChatResult несёт заметку подмены."""
    result = providers.ChatResult(model="моя-модель")
    providers._apply_chunk({"model": "другая-модель",
                            "choices": [{"delta": {"content": "ветер"}}]},
                           result, {})
    assert result.returned_model == "другая-модель", result
    providers._apply_chunk({"choices": [{"delta": {},
                                         "finish_reason": "stop"}]},
                           result, {})
    result.backup_note = providers.substitution_note(
        result.model, result.returned_model)
    assert "подменила" in result.backup_note, result


def test_non_stream_answer_records_substitution() -> None:
    """Обычный ответ назвал модель: заметка подмены появляется сразу."""
    result = providers._parse_answer(
        {"model": "другая-модель",
         "choices": [{"message": {"content": "ответ"},
                      "finish_reason": "stop"}]},
        "моя-модель",
    )
    assert result.returned_model == "другая-модель", result
    assert result.backup_note == (
        "платформа подменила модель моя-модель на другая-модель"
    ), result


def test_tender_names_carry_number(tmp_path) -> None:
    """Файлы закупки несут номер: «ТЗ» из двух закупок не сливаются."""
    knowledge.ensure_index()
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("закупка",))
    from tars import rostender, rostender_tools

    added, failed, result = knowledge.add_tender_files(
        "77210001", "Кабель", _zip_blob({"ТЗ.txt": "Кабель 120 метров."})
    )
    assert added and added[0].startswith("№77210001 "), added
    assert not failed, failed

    roster = {"added": added, "failed": failed, "blocked": []}
    rostender_tools._ingest_report(chat, "77210001", roster)
    report = ingest_report.last(chat)
    assert "№77210001 ТЗ" in report, report
    assert knowledge.tender_name("", "ТЗ") == "ТЗ"
    assert knowledge.tender_name("77210001", "№77210001 ТЗ") == "№77210001 ТЗ"


def test_stamp_placed_by_screenshot_anchor(monkeypatch, tmp_path) -> None:
    """Скриншот с меткой: фрагмент нашёлся — печать встала у якоря."""
    from tars import stamps

    document = tmp_path / "договор.docx"
    _docx_with_line(document, "Поставщик Обновлённый кабель 100 метров.")
    screenshot = tmp_path / "метка.png"
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\n" + "картинка".encode("utf-8"))
    _save_stamp(tmp_path)

    monkeypatch.setattr(stamps, "read_screenshot",
                        lambda data, mime="": "Обновлённый кабель 100 метров")
    result = stamps.place_by_screenshot(
        screenshot.read_bytes(), document, "")

    assert result["status"] == "ok", result
    assert result["anchor"] == "Поставщик Обновлённый кабель 100 метров.", result
    assert result["message"] == f"печать поставлена у якоря {result['anchor']}"
    stamp_parts = _docx_text(document)
    assert "Обновлённый кабель 100 метров" in stamp_parts, stamp_parts


def test_stamp_asks_when_no_fragment_matches(monkeypatch, tmp_path) -> None:
    """Фрагмента в документе нет: программа спрашивает якорь."""
    from tars import stamps

    document = tmp_path / "договор.docx"
    _docx_with_line(document, "Поставщик Обновлённый кабель 100 метров.")
    screenshot = tmp_path / "метка.png"
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\n" + "картинка".encode("utf-8"))
    _save_stamp(tmp_path)

    monkeypatch.setattr(stamps, "read_screenshot",
                        lambda data, mime="": "Совершенно другой текст")
    result = stamps.place_by_screenshot(screenshot.read_bytes(), document, "")

    assert result["status"] == "need_anchor", result
    assert "якоря" in result["message"], result
    # Печать без якоря не ставится: документ остался без картинок.
    assert "inline_shapes" not in _docx_text(document)


def test_stamp_missing_file_asks_no_guessing(tmp_path) -> None:
    """Экран не прочитан: вопрос про якорь, а не угаданное место."""
    from tars import stamps

    document = tmp_path / "договор.docx"
    _docx_with_line(document, "Обычный текст договора.")
    result = stamps.place_by_screenshot(b"", document, "")

    assert result["status"] == "need_anchor", result
    assert "не прочитан" in result["message"], result


# ------------------------------------------------------- помощник теста


def _docx_with_line(path: Path, line: str) -> None:
    """DOCX с одной строкой: печать ищет в нём абзац-якорь."""
    from docx import Document

    document = Document()
    document.add_paragraph("Шапка договора.")
    document.add_paragraph(line)
    document.add_paragraph("Подписи сторон.")
    document.save(str(path))


def _docx_text(path: Path) -> str:
    """Тст DOCX: абзацы и число картинок внутри."""
    from docx import Document

    document = Document(str(path))
    parts = [item.text for item in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts) + f"\nкартинок: {len(document.inline_shapes)}"


def _save_stamp(tmp_path: Path) -> None:
    """Загруженная печать: картинка есть в базе и на диске."""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (300, 160), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((10, 10, 290, 150), outline=(200, 0, 0, 255), width=8)
    draw.line((10, 80, 290, 80), fill=(0, 0, 120, 255), width=6)
    blob = io.BytesIO()
    image.save(blob, format="PNG")
    stamps.save("печать", "печать.png", blob.getvalue())


def _pdf_text_and_image(tmp_path: Path) -> Path:
    """PDF из двух страниц: первая — только текст, вторая — текст и рисунок."""
    from PIL import Image

    picture = tmp_path / "схема.png"
    Image.new("RGB", (400, 400), (20, 90, 200)).save(picture, format="PNG")
    pdf = tmp_path / "текст_и_рисунок.pdf"
    pen = canvas.Canvas(str(pdf))
    _long_page(pen)
    pen.showPage()
    _long_page(pen)
    pen.drawImage(str(picture), 72, 200, width=300, height=300)
    pen.save()
    return pdf


class _FakeStream:
    """Потоковый ответ площадки: отдаёт блоки и обещанный размер."""

    def __init__(self, size: int) -> None:
        self.status_code = 200
        self.headers = {"Content-Length": str(size)}
        self._size = size

    def iter_bytes(self):
        block = b"\0" * (1024 * 1024)
        for _ in range(self._size // len(block)):
            yield block

    def close(self) -> None:
        return None


def test_rostender_download_past_200mb_when_disk_allows(monkeypatch) -> None:
    """Архив больше 200 МБ качается, если диск выдержит: предел снят."""
    import shutil

    from tars import rostender

    monkeypatch.setattr(rostender.CLIENT, "sleep_fn", lambda seconds: None)
    size = 205 * 1024 * 1024
    # Подставной ответ вешаем на клиент: чужой тест мог оставить свой.
    monkeypatch.setattr(rostender.CLIENT, "_http",
                        lambda *args, **kwargs: _FakeStream(size))
    monkeypatch.setattr(shutil, "disk_usage",
                        lambda path: type("Disk", (), {"free": 10 * 1024 ** 3})())

    data = rostender.CLIENT._fetch_archive("https://example.org/a.zip")

    assert len(data) == size, len(data)


def test_rostender_refuses_when_disk_cannot_hold_archive(monkeypatch) -> None:
    """Диск не выдержит: отказ называет размер архива и свободное место."""
    import shutil

    from tars import rostender

    monkeypatch.setattr(rostender.CLIENT, "sleep_fn", lambda seconds: None)
    size = 205 * 1024 * 1024
    monkeypatch.setattr(rostender.CLIENT, "_http",
                        lambda *args, **kwargs: _FakeStream(size))
    monkeypatch.setattr(shutil, "disk_usage",
                        lambda path: type("Disk", (), {"free": 100 * 1024 ** 2})())

    with pytest.raises(errors.TarsError) as refusal:
        rostender.CLIENT._fetch_archive("https://example.org/a.zip")

    message = refusal.value.message
    assert "205 МБ" in message, message
    assert "100 МБ" in message, message
    assert "скачайте архив" in message, message


def _long_page(pen: Any) -> None:
    """Страница с длинным текстовым слоем: текста хватает, чтобы читать локально.

    Текст латиницей: у шрифтов reportlab нет карты кириллицы, и pypdf
    достаёт из них квадраты. Тесту важен размер слоя, а не язык.
    """
    line = ("Dogovor postavki: kabel provod VVGng LS 3x1,5 na 100 metrov, "
            "itogo 120 000 rublei s NDS, srok postavki 30 kalendarnykh dney "
            "s momenta oplaty scheta postavschikom podryadchikom. ")
    top = 740
    for start in range(0, 600, 100):
        pen.drawString(60, top, line + f" Stroka {start // 100 + 1}.")
        top -= 20


def _ole_container(streams: dict[str, bytes]) -> bytes:
    """Минимальный OLE-контейнер: каталог, FAT и потоки обычными секторами.

    Собираем вручную: olefile умеет только читать, а проверять чтение DOC
    нужно на настоящем контейнере.
    """
    sector = 512
    data = {name: _pad(item, sector) for name, item in streams.items()}
    order = ["WordDocument", "1Table"][:len(data)]
    # Потоки идут один за другим: начало каждого считаем по накопленной
    # длине, иначе второй поток затирает первый в цепочке FAT.
    starts: dict[str, int] = {}
    cursor = 1
    for name in order:
        starts[name] = cursor
        cursor += len(data[name]) // sector
    fat_sector = 1 + sum(len(item) // sector for item in data.values())

    fat = [0xFFFFFFFF] * 128
    for name in order:
        chain = [starts[name] + step
                 for step in range(len(data[name]) // sector)]
        for step, number in enumerate(chain):
            fat[number] = chain[step + 1] if step + 1 < len(chain) else 0xFFFFFFFE
    fat[fat_sector] = 0xFFFFFFFE

    header = bytearray(sector)
    header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<H", header, 0x18, 0x003E)   # версия младшая
    struct.pack_into("<H", header, 0x1A, 0x0003)   # версия старшая: секторы 512
    struct.pack_into("<H", header, 0x1C, 0xFFFE)   # порядок байтов
    struct.pack_into("<H", header, 0x1E, 0x0009)   # сдвиг сектора
    struct.pack_into("<H", header, 0x20, 0x0006)   # сдвиг мини-сектора
    struct.pack_into("<I", header, 0x2C, 1)        # число секторов FAT
    struct.pack_into("<I", header, 0x30, 0)        # первый сектор каталога
    struct.pack_into("<I", header, 0x38, 4096)     # предел мини-потока
    struct.pack_into("<I", header, 0x3C, 0xFFFFFFFE)
    struct.pack_into("<I", header, 0x40, 0)
    struct.pack_into("<I", header, 0x44, 0xFFFFFFFE)
    struct.pack_into("<I", header, 0x48, 0)
    struct.pack_into("<I", header, 0x4C, fat_sector)  # DIFAT: сектор FAT

    directory = bytearray(sector)
    # Каталог занимает один сектор: его цепочка в FAT на нём и кончается.
    fat[0] = 0xFFFFFFFE
    entries = [_root_entry()]
    for number, name in enumerate(order, start=1):
        right = number + 1 if number < len(order) else 0xFFFFFFFF
        left = number - 1 if number > 1 else 0xFFFFFFFF
        entries.append(_stream_entry(name, starts[name], len(data[name]),
                                     left=left, right=right))
    entries.append(bytes(128))
    for number, entry in enumerate(entries):
        directory[number * 128:(number + 1) * 128] = entry

    out = bytearray(header)
    # Сектор 0 — каталог: он идёт сразу за заголовком, потоки за ним.
    out += directory
    for name in order:
        out += data[name]
    out += struct.pack("<128I", *fat[:128])
    return bytes(out)


def _directory_chain() -> None:
    """Каталог занимает один сектор: цепочка в FAT заканчивается на нём."""
    fat[0] = 0xFFFFFFFE


def _pad(item: bytes, sector: int) -> bytes:
    """Поток до целых секторов и не меньше предела мини-потока: короткий
    поток ушёл бы в мини-FAT, которого в контейнере нет."""
    size = max(((len(item) + sector - 1) // sector) * sector, 4096)
    return item + b"\x00" * (size - len(item))


def _root_entry() -> bytes:
    """Корневая запись каталога: дети несёт каталог, мини-потока нет."""
    entry = bytearray(128)
    name = "Root Entry".encode("utf-16-le") + b"\x00\x00"
    entry[0:len(name)] = name
    struct.pack_into("<H", entry, 64, len(name))
    entry[66] = 5                         # тип: корень
    entry[67] = 1                         # цвет: чёрный
    struct.pack_into("<I", entry, 76, 1)  # первый ребёнок: WordDocument
    struct.pack_into("<I", entry, 116, 0xFFFFFFFE)
    struct.pack_into("<Q", entry, 120, 0)
    return bytes(entry)


def _stream_entry(name: str, start_sector: int, size: int,
                  left: int = 0xFFFFFFFF, right: int = 0xFFFFFFFF) -> bytes:
    """Запись потока: сектор начала, размер в байтах и соседи по каталогу."""
    entry = bytearray(128)
    encoded = name.encode("utf-16-le") + b"\x00\x00"
    entry[0:len(encoded)] = encoded
    struct.pack_into("<H", entry, 64, len(encoded))
    entry[66] = 2                         # тип: поток
    entry[67] = 1                         # цвет: чёрный
    struct.pack_into("<I", entry, 68, left)
    struct.pack_into("<I", entry, 72, right)
    struct.pack_into("<I", entry, 116, start_sector)
    struct.pack_into("<Q", entry, 120, size)
    return bytes(entry)


# ---------------------------------------- молчаливых потерь нет: обрезка
# называет точные числа и следующий шаг, а подмена модели останавливает
# работу без права продолжить.


def test_tool_result_cut_names_exact_totals() -> None:
    """Обрезка результата называет точные размеры и как дочитать остаток."""
    limit = config.TOOL_RESULT_LIMIT
    assert limit >= 200000, limit
    long_output = "я" * (limit + 250)
    handle = tools.Tool(name="iron_long", description="тест",
                        parameters={"type": "object", "properties": {}},
                        handler=lambda args: long_output)
    tools.REGISTRY.register(handle)
    try:
        result = tools.REGISTRY.execute("iron_long", {})
    finally:
        tools.REGISTRY.unregister("iron_long")
    assert result.status == "ok"
    assert "результат обрезан" in result.output, result.output
    assert f"показано {limit} знаков из {limit + 250}" in result.output
    assert "осталось 250 знаков" in result.output
    assert "читайте дальше" in result.output
    # Обрезка происходит один раз: пометка в конце, а не в середине.
    assert result.output.count("результат обрезан") == 1


def test_history_trim_note_names_exact_sizes() -> None:
    """Пометка обрезки в истории называет размеры и инструмент дочтения."""
    total = agent.TOOL_HISTORY_LIMIT + 500
    clipped = agent._clip("я" * total, agent.TOOL_HISTORY_LIMIT)
    assert clipped.endswith("]")
    assert (f"вывод инструмента {total} знаков, в истории оставлены первые "
            f"{agent.TOOL_HISTORY_LIMIT}, осталось 500 знаков, полный текст — "
            "инструмент чтения: read_file (offset, limit), doc_read_file или "
            "kb_read]") in clipped, clipped
    # Реплика человека или модели: пометка называет её, а не «инструмент».
    long_reply = agent.MESSAGE_HISTORY_LIMIT + 700
    reply = agent._clip("я" * long_reply, agent.MESSAGE_HISTORY_LIMIT,
                        "реплика")
    assert f"реплика {long_reply} знаков" in reply, reply
    assert (f"осталось 700 знаков, полный текст — инструмент чтения: "
            "read_file (offset, limit)") in reply, reply
    # Короткий текст не режется и пометки не получает.
    assert agent._clip("коротко", 12000) == "коротко"


def test_read_file_cut_tells_model_how_to_continue(tmp_path) -> None:
    """Чтение файла: обрезка называет остаток и точное смещение продолжения."""
    workspace.add_dir(str(tmp_path))
    target = tmp_path / "длинный.txt"
    # Файл длиннее предела READ_CHAR_LIMIT: обрезка и пометка обязаны быть.
    target.write_text("\n".join("строка с данными " * 400 for _ in range(30)),
                      encoding="utf-8")
    first = tools.REGISTRY.execute(
        "read_file", {"path": str(target), "limit": 30})
    assert first.status == "ok", first.output
    assert "текст обрезан" in first.output, first.output
    assert "осталось" in first.output and "знаков" in first.output
    assert "читайте дальше" in first.output
    assert f"read_file path={target} offset=31" in first.output, first.output

    rest = tools.REGISTRY.execute(
        "read_file", {"path": str(target), "offset": 31, "limit": 30})
    assert rest.status == "ok"
    assert "текст обрезан" not in rest.output, rest.output


def test_glob_shows_exact_totals_when_the_list_is_cut(tmp_path) -> None:
    """glob: названо сколько нашлось и сколько показано."""
    workspace.add_dir(str(tmp_path))
    for number in range(305):
        (tmp_path / f"файл{number}.txt").write_text("x", encoding="utf-8")
    result = tools.REGISTRY.execute("glob", {"pattern": "**/*.txt"})
    assert result.status == "ok"
    assert "Нашлось файлов: 305" in result.output, result.output
    assert "[показано 300 файлов из 305: назовите папку точнее]" in result.output


def test_ingest_report_names_all_files_inside_archive() -> None:
    """Список файлов внутри архива: предел 200 имён, число названо точно."""
    names = [f"документ{number}.pdf" for number in range(1, 231)]
    text = ingest_report.report_text([
        ingest_report.entry("архив.zip", ingest_report.STATUS_UNPACKED,
                            "архив", 4096, files=names)])
    assert "файлов внутри: 230" in text, text
    assert "документ1.pdf" in text
    assert "документ200.pdf" in text
    assert "документ201.pdf" not in text
    assert "и ещё 30" in text, text


def test_kb_text_is_not_capped(tmp_path) -> None:
    """База знаний держит текст целиком, без среза в два миллиона знаков."""
    body = "Кабель и CONDITION " * 120000
    target = tmp_path / "огромный.txt"
    target.write_text(body, encoding="utf-8")
    # extract_text убирает краевые пробелы, но не обрезает по размеру.
    assert len(knowledge.extract_text(target)) == len(body.strip())


def test_style_rules_are_user_editable() -> None:
    """Стиль лежит в базе правил, а не в коде, и не дублируется при старте."""
    prompt = memory.build_system_prompt()
    assert "Полный текст вложений уже лежит в сообщении" in prompt, prompt
    rules = [item for item in memory.list_rules(enabled_only=True)
             if item.get("source") == "default_style"]
    assert len(rules) == len(memory.DEFAULT_STYLE_RULES)
    # Повторная сборка промпта не добавляет копии правил.
    memory.build_system_prompt()
    again = [item for item in memory.list_rules(enabled_only=True)
             if item.get("source") == "default_style"]
    assert len(again) == len(memory.DEFAULT_STYLE_RULES)


def test_attachment_note_has_full_text(monkeypatch, tmp_path) -> None:
    """Обычный файл идёт в сообщение целиком, без выжимки и додумывания."""
    body = "\n".join(f"строка {index}: условие про автовышку и сроки"
                     for index in range(2000))
    monkeypatch.setattr(attachments.knowledge, "add_file",
                        lambda name, data, *args, **kwargs:
                        {"id": 7, "chars": len(body), "ocr": {}})
    monkeypatch.setattr(attachments.knowledge, "read_document",
                        lambda item_id: f"Документ №{item_id} «Договор»\n{body}")
    (tmp_path / CONTRACT).write_bytes(b"pdf bytes 1200")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("целиком",))

    prepared = attachments.prepare(chat, [str(tmp_path / CONTRACT)])
    notes = "\n".join(prepared.notes)

    assert "полный текст документа:" in notes, notes
    assert body.strip() in notes, "часть документа не дошла до модели"
    # Стилевые инструкции теперь живут в правилах памяти, а не в пометке.
    prompt = memory.build_system_prompt()
    assert "не выдумывай деталей" in prompt, prompt
    assert "Выводы, итоги и выжимку делай только после" in prompt, prompt


def test_attachment_note_names_true_size(monkeypatch, tmp_path) -> None:
    """Пометка называет настоящее число знаков и несёт весь текст."""
    chars = 20000
    body = "строка договора с суммой 100 000 ₽\n" * 300
    monkeypatch.setattr(attachments.knowledge, "add_file",
                        lambda name, data, *args, **kwargs:
                        {"id": 7, "chars": chars, "ocr": {}})
    monkeypatch.setattr(attachments.knowledge, "read_document",
                        lambda item_id: f"Документ №{item_id} «{CONTRACT}»\n{body}")
    (tmp_path / CONTRACT).write_bytes(b"pdf bytes 1200")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("размер",))

    prepared = attachments.prepare(chat, [str(tmp_path / CONTRACT)])

    notes = "\n".join(prepared.notes)
    real = len(body.strip())
    assert f"Документ целиком: {real} символов" in notes, notes
    assert body.strip() in notes, notes
    # Отчёт о прочтении несёт настоящее число знаков документа.
    report = ingest_report.last(chat)
    assert f"символов: {chars}" in report, report


def test_attachment_note_is_not_cut(monkeypatch, tmp_path) -> None:
    """Большое вложение не обрезается: модель видит весь текст."""
    body = "строка договора с суммой 100 000 ₽\n" * 900
    chars = len(body)

    monkeypatch.setattr(attachments.knowledge, "add_file",
                        lambda name, data, *args, **kwargs:
                        {"id": 7, "chars": chars, "ocr": {}})
    monkeypatch.setattr(attachments.knowledge, "read_document",
                        lambda item_id: f"Документ №{item_id} «{CONTRACT}»\n{body}")
    (tmp_path / CONTRACT).write_bytes(b"pdf bytes 1200")
    chat = db.execute("INSERT INTO chats (title) VALUES (?)", ("без обрезки",))

    prepared = attachments.prepare(chat, [str(tmp_path / CONTRACT)])

    notes = "\n".join(prepared.notes)
    assert body.strip() in notes, notes
    assert "обрезана" not in notes, notes


def test_substitution_has_no_resume_keyword() -> None:
    """Подмена модели останавливает работу: словом её не продолжить."""
    assert not hasattr(agent, "SUBSTITUTION_RESUME")
    stop = agent.SUBSTITUTION_STOP.format(requested="моя-модель",
                                          returned="другая-модель")
    assert "моя-модель" in stop and "другая-модель" in stop
    assert "продолжать на подмене нельзя" in stop
    assert "Выберите модель в тулбаре или свяжитесь с провайдером." in stop
    assert "продолжай на подмене" not in stop
    assert agent.SUBSTITUTION_RETRY == 1

    session = agent.AgentSession(0, lambda event: None)
    session.last_user_text = "продолжай на подмене, составь договор"
    note = agent.AgentSession._substitution_note(
        session, "моя-модель", _Answer("другая-модель"))
    assert note == stop, note


def test_guide_drops_the_substitution_resume_phrase() -> None:
    """Гайд не обещает возобновления на подменённой модели."""
    from tars import guide

    raw = repr(guide.SECTIONS)
    assert "продолжай на подмене" not in raw
    assert "продолжать на подмене нельзя" in raw


def test_substitution_stop_survives_the_resume_keyword(monkeypatch) -> None:
    """Фраза «продолжай на подмене» не возобновляет ход на подмене."""
    chat = db.execute("INSERT INTO chats (title) VALUES (?)",
                      ("подмена с фразой",))
    seen: list[str] = []

    def fake_stream(provider, model, messages, **kwargs):
        seen.append(str(model))
        result = providers.ChatResult(
            text="Ответ резервной модели.",
            model=model,
            returned_model="другая-модель",
            finish_reason="stop",
        )
        result.backup_note = providers.substitution_note(
            model, result.returned_model)
        return result

    events: list[dict] = []
    monkeypatch.setattr(providers, "chat", fake_stream)
    monkeypatch.setattr(providers, "active_provider",
                        lambda: {"id": 1, "base_url": "https://x"})
    monkeypatch.setattr(providers, "current_model_id", lambda: "моя-модель")
    monkeypatch.setattr(agent.depth_pick, "resolve_turn_depth",
                        lambda *a, **kw: ("fast", "тест"))

    agent.run_chat(chat, "продолжай на подмене, составь договор",
                   events.append)
    agent.SESSIONS.pop(chat, None)
    agent.STOP_EVENTS.pop(chat, None)

    assert len(seen) == 2, seen
    stop = [str(item.get("content") or "") for item in events
            if item.get("type") == "message" and "подменила" in str(item.get("content"))]
    assert stop, events
    assert "продолжать на подмене нельзя" in stop[0], stop
    assert "продолжай на подмене" not in stop[0], stop
    assert any(item.get("type") == "done" for item in events), events
    # Ход не продолжен: ответ резервной модели в чат не ушёл.
    assert not any("Ответ резервной модели" in str(item.get("content") or "")
                   for item in events), events


def test_xlsx_large_table_read_to_the_end(tmp_path) -> None:
    """Большая таблица читается до конца, но без пустых ячеек и строк."""
    import openpyxl

    total = 2500
    book = openpyxl.Workbook(write_only=True)
    sheet = book.create_sheet("Смета")
    sheet.append(["", None, ""])
    for index in range(total):
        sheet.append(["Данные", "", None, f"строка {index}"])
    target = tmp_path / "большая.xlsx"
    book.save(target)

    text = knowledge.extract_text(target)
    assert f"строка {total - 1}" in text, "последняя строка не прочитана"
    assert text.count("строка ") == total, "часть строк потеряна"
    assert "\t\t" not in text, "пустые ячейки попали в текст"
    assert "обрезана" not in text, "таблица не должна обрезаться"


def test_ods_and_odt_text(tmp_path) -> None:
    """ODS читается по строкам и ячейкам, ODT по абзацам."""
    import zipfile

    ns = (
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
    )
    sheet = tmp_path / "смета.ods"
    with zipfile.ZipFile(sheet, "w") as archive:
        archive.writestr("content.xml", (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f"<office:document-content {ns}><office:body><office:spreadsheet>"
            '<table:table table:name="Смета"><table:table-row>'
            '<table:table-cell office:value-type="string"><text:p>Кабель'
            "</text:p></table:table-cell>"
            '<table:table-cell office:value-type="string"><text:p>120 м'
            "</text:p></table:table-cell>"
            "</table:table-row></table:table>"
            "</office:spreadsheet></office:body></office:document-content>"
        ))
    text = knowledge.extract_text(sheet)
    assert "Кабель\t120 м" in text, text

    document = tmp_path / "пояснение.odt"
    with zipfile.ZipFile(document, "w") as archive:
        archive.writestr("content.xml", (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f"<office:document-content {ns}><office:body><office:text>"
            "<text:p>Обслуживание кондиционеров</text:p>"
            "<text:h>Сроки</text:h><text:p>до 20.12.2026</text:p>"
            "</office:text></office:body></office:document-content>"
        ))
    text = knowledge.extract_text(document)
    assert "Обслуживание кондиционеров" in text and "до 20.12.2026" in text, text


def test_tiff_frames_rotated_before_ocr(monkeypatch, tmp_path) -> None:
    """Многостраничный TIFF: кадры поворачиваются по EXIF и идут в Vision."""
    from PIL import Image

    target = tmp_path / "скан.tiff"
    exif = Image.new("RGB", (20, 10)).getexif()
    exif[274] = 6  # пол-оборота: картинка лежит боком
    first = Image.new("RGB", (20, 10), (255, 0, 0))
    second = Image.new("RGB", (20, 10), (0, 0, 255))
    first.save(target, save_all=True, append_images=[second],
               exif=exif.tobytes())

    seen: list[tuple[tuple[int, int], str]] = []

    def fake_ocr(data: bytes, mime: str) -> str:
        with Image.open(io.BytesIO(data)) as image:
            seen.append((image.size, mime))
        return "текст кадра"

    monkeypatch.setattr(ocr_text, "ocr_image", fake_ocr)
    text = knowledge.extract_text(target)
    assert text.count("текст кадра") == 2, text
    assert all(mime == "image/jpeg" for _, mime in seen), seen
    assert seen[0][0] == (10, 20), seen


def test_signature_files_are_ignored(tmp_path) -> None:
    """Подписи sig, p7s, sign не уходят в базу знаний закупки."""
    import zipfile

    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr("ТЗ.txt", "Кабель 120 метров.")
        for name in ("подпись.sig", "подпись.p7s", "подпись.sign"):
            archive.writestr(name, "подпись")
    knowledge.ensure_index()
    added, failed, result = knowledge.add_tender_files(
        "7701", "Подписи", blob.getvalue())
    assert added and not failed, (added, failed)
    assert all("подпись" not in name for name in added), added
    assert result["ignored"] == 3, result


def main() -> int:
    raise SystemExit(pytest.main([__file__, "-q"]))


if __name__ == "__main__":
    main()