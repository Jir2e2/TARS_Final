"""Проверка этапа 14: архивы 7z и rar, пропуски с причинами, распознавание порциями.

Тест работает без провайдеров модели: архивы распаковывает extractor,
распознавание страниц проверяем с подменённым vision.ask_model. Временную
базу, папку данных и все созданные файлы убираем за собой.
"""

from __future__ import annotations

import io
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    attachments,
    config,
    db,
    errors,
    extractor,
    knowledge,
    ocr_text,
    vision,
)

FAILURES: list[str] = []
CHAT_ID = 1414
MARKER = "маркерсемизипа"
EVIL_NAME = "../evil.txt"


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> Path:
    """Поднимает временную базу и папки данных для проверок."""
    temp = Path(tempfile.mkdtemp(prefix="tars_stage14_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    config.ensure_dirs()
    db.reset()
    db.init_db()
    knowledge.ensure_index()
    return temp


def notes_of(result: attachments.Prepared) -> str:
    return "\n".join(result.notes)


def make_seven_z(path: Path, text: str, evil: bool) -> None:
    """Архив 7z: документ в папке и, если попросили, опасное имя ../evil.txt."""
    import py7zr

    source = path.parent / "источник14.txt"
    source.write_text(text, encoding="utf-8")
    with py7zr.SevenZipFile(path, "w") as archive:
        archive.write(source, "папка закупки/документ из семизип.txt")
        if evil:
            archive.write(source, EVIL_NAME)


def make_tar(path: Path, text: str) -> None:
    """Архив tar.gz с одним документом внутри."""
    with tarfile.open(path, "w:gz") as archive:
        info = tarfile.TarInfo("документ из тара.txt")
        body = text.encode("utf-8")
        info.size = len(body)
        archive.addfile(info, io.BytesIO(body))


def make_zip(path: Path, evil: bool) -> None:
    """Архив zip: один документ и, если попросили, опасный путь."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("документ из зипа.txt", "Текст документа из зипа.")
        if evil:
            archive.writestr(EVIL_NAME, "вредоносный файл")


def check_seven_z(folder: Path) -> None:
    print("== Архив 7z: распаковка и пропуски с причинами")
    good = folder / "проверка14.7z"
    make_seven_z(good, f"Договор из 7z. {MARKER}. ИНН 123456789012.", evil=True)
    target = folder / "распаковка_7z"
    result = extractor.extract(good.read_bytes(), target, good.name)
    check(result["count"] == 1, "документ из 7z распакован")
    root = target.resolve()
    check(all(Path(item).resolve().is_relative_to(root) for item in result["files"]),
          "файлы 7z легли внутрь папки распаковки")
    dangerous = [item for item in result["skipped"] if EVIL_NAME in str(item.get("name"))]
    check(bool(dangerous), f"опасное имя {EVIL_NAME} пропущено")
    if dangerous:
        reason = str(dangerous[0].get("reason") or "")
        check("вне папки" in reason, f"причина пропуска названа: {reason!r}")
    check(not (folder / "evil.txt").exists(), "файл вне папки не создан")
    check(not (target / ".." / "evil.txt").resolve().exists(),
          "выход из папки распаковки невозможен")

    print("== Архив 7z через вложения: файл в базе знаний")
    staging = config.DATA_DIR / "uploads" / "источник14"
    staging.mkdir(parents=True, exist_ok=True)
    prepared = attachments.prepare(CHAT_ID, [str(good)])
    note = notes_of(prepared)
    print(f"   заметка: {note[:160]!r}")
    check("распакован" in note, "заметка сообщает про распаковку 7z")
    check("документ из семизип.txt" in note, "заметка называет файл из архива")
    rows = knowledge.search(MARKER, 5)
    check(bool(rows), "документ из 7z нашёлся в базе знаний")
    check(any(MARKER in str(row.get("snippet") or "") for row in rows),
          "поиск находит маркер документа из 7z")
    check("evil" not in note or "вне папки" in note,
          "об опасном имени сказано с причиной, а не молчанием")


def check_zip_escape(folder: Path) -> None:
    print("== Архив zip: тот же отсечённый путь")
    bad = folder / "проверка14_зло.zip"
    make_zip(bad, evil=True)
    result = extractor.extract(bad.read_bytes(), folder / "распаковка_зипа", bad.name)
    check(result["count"] == 1, "хороший файл из zip распакован")
    check(any("вне папки" in str(item.get("reason") or "")
              for item in result["skipped"]),
          "путь ../evil.txt отсечён с причиной")


def make_rar(path: Path, text: str) -> bool:
    """Настоящий архив rar: умеет только WinRAR, UnRAR лишь распаковывает."""
    import subprocess

    packer = Path(r"C:\Program Files\WinRAR\WinRAR.exe")
    if not packer.exists():
        return False
    source = path.parent / "источник14.txt"
    source.write_text(text, encoding="utf-8")
    done = subprocess.run(
        [str(packer), "a", "-y", "-inul", str(path), str(source)],
        capture_output=True,
    )
    return done.returncode == 0 and path.exists()


def check_rar(folder: Path) -> None:
    print("== Архив rar: распаковщик в системе и честный отказ без неё")
    real_unpacker = extractor._unpacker
    tool = real_unpacker()
    rar = folder / "проверка14.rar"
    rar.write_bytes(b"Rar!\x1a\x07\x01\x00" + bytes(48))

    if make_rar(folder / "настоящий.rar", f"Договор из rar. {MARKER}."):
        result = extractor.extract((folder / "настоящий.rar").read_bytes(),
                                   folder / "распаковка_рар", "настоящий.rar")
        check(result["count"] >= 1, "настоящий rar распакован внешней программой")
        print(f"   распаковано: {result['count']}, файлов: "
              f"{[Path(item).name for item in result['files']]}")
        if tool is not None:
            staged = folder / "распаковка_рар"
            check(all(Path(item).resolve().is_relative_to(staged.resolve())
                      for item in result["files"]),
                  "файлы rar легли внутрь папки распаковки")

    try:
        extractor.extract(rar.read_bytes(), folder / "распаковка_мусора", rar.name)
        check(False, "непонятный rar не распакован")
    except errors.TarsError as exc:
        print(f"   отказ (распаковщик есть): {exc.message}")
        check("не распакован" in exc.message, "причина отказа названа")
        check("Нет файлов" in exc.message or "код возврата" in exc.message,
              "в отказе причина от самой распаковщика")

    extractor._unpacker = lambda: None
    try:
        try:
            extractor.extract(rar.read_bytes(), folder / "распаковка_рар2", rar.name)
            check(False, "rar без распаковщика отклонён")
        except errors.TarsError as exc:
            print(f"   отказ (распаковщика нет): {exc.message}")
            check("распаковщик" in exc.message, "в отказе названа причина")
            check("7-Zip" in exc.message, "в отказе сказано, что поставить")
            check("документами" in exc.message, "в отказе сказано, что сделать")
        staging = config.DATA_DIR / "uploads" / "источник14"
        staging.mkdir(parents=True, exist_ok=True)
        prepared = attachments.prepare(CHAT_ID, [str(rar)])
        note = notes_of(prepared)
        print(f"   заметка: {note[:200]!r}")
        check("7-Zip" in note, "заметка про rar называет причину и что делать")
        check("проверка14.rar" in note, "заметка называет архив")
        saved = config.DATA_DIR / "uploads" / str(CHAT_ID) / rar.name
        check(saved.exists(), "файл остался на диске в папке чата")
        check(str(saved) in note, "заметка даёт путь к файлу")
        check(len(prepared.notes) == 1, "отказ по rar не тянет лишних строк")
    finally:
        extractor._unpacker = real_unpacker


def check_tar(folder: Path) -> None:
    print("== Архив tar.gz через extractor")
    tar = folder / "проверка14.tar.gz"
    make_tar(tar, f"Договор из тара. {MARKER}. ИНН 999888777655.")
    staging = config.DATA_DIR / "uploads" / "источник14"
    staging.mkdir(parents=True, exist_ok=True)
    prepared = attachments.prepare(CHAT_ID, [str(tar)])
    note = notes_of(prepared)
    check("распакован" in note, "tar.gz распакован")
    check("документ из тара.txt" in note, "заметка называет файл из tar")
    unpacked = (config.DATA_DIR / "archives" / "проверка14.tar").glob("*")
    check(any(item.is_file() for item in unpacked),
          "файл из tar лежит в Data/archives")
    check(bool(knowledge.search(MARKER, 5)), "файл из tar в базе знаний")


def make_pdf(pages: int) -> bytes:
    """PDF без текстового слоя: текстового слоя нет, страницы сосчитаются."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def check_ocr(folder: Path) -> None:
    print("== Распознавание: порции страниц и точные причины")
    data = make_pdf(12)
    real_ask = vision.ask_model
    real_pick = vision.pick_vision_model
    vision.pick_vision_model = lambda: ({"base_url": "https://routerai.ru"},
                                        "test/vision")
    seen: list[int] = []

    def answering_ask(provider, model, prompt, pages):
        del provider, model, prompt
        seen.append(len(pages))
        return f"ПОРЦИЯ {len(seen)} прочитана, страниц {len(pages)}"

    vision.ask_model = answering_ask
    try:
        text = ocr_text.ocr_pdf(data)
    finally:
        vision.ask_model = real_ask
    print(f"   порции: {seen}")
    check(sorted(seen) == [2, 10], "страницы разбиты на порции по 10")
    check("ПОРЦИЯ 1" in text and "ПОРЦИЯ 2" in text,
          "текст порций объединён в один ответ")
    check("[не удалось" not in text, "без сбоев отметки о пропуске нет")

    def broken_ask(provider, model, prompt, pages):
        del provider, model, prompt, pages
        raise RuntimeError("провайдер вернул 502")

    vision.ask_model = broken_ask
    try:
        try:
            ocr_text.ocr_pdf(data)
            check(False, "не отвечающая модель даёт ошибку")
        except errors.TarsError as exc:
            print(f"   отказ: {exc.message}")
            check("модель распознавания не отвечает" in exc.message,
                  "ошибка называет отказ модели распознавания")
            check("502" in exc.message, "в ошибке точная причина сбоя")
    finally:
        vision.ask_model = real_ask

    def no_model():
        raise errors.TarsError(
            "В списке моделей нет модели, которая принимает картинки.",
            step="распознавание",
        )

    vision.pick_vision_model = no_model
    try:
        try:
            ocr_text.ocr_pdf(data)
            check(False, "отсутствие Vision-модели даёт ошибку")
        except errors.TarsError as exc:
            print(f"   отказ: {exc.message}")
            check("нет доступной Vision-модели" in exc.message,
                  "ошибка называет, что искали")
            check("картинки" in exc.message, "в ошибке сказано, какой модели нет")
    finally:
        vision.pick_vision_model = real_pick

    print("== Распознавание: одна порция упала, остальное прочитано")
    calls: list[int] = []

    def half_ask(provider, model, prompt, pages):
        del provider, model, prompt
        calls.append(len(pages))
        if len(calls) <= 2:
            # Оба запроса первой порции (основной и повтор) не ответили.
            raise RuntimeError("провайдер вернул 503")
        return "ПОРЦИЯ после повтора"

    vision.pick_vision_model = lambda: ({"base_url": "https://routerai.ru"},
                                        "test/vision")
    vision.ask_model = half_ask
    try:
        text = ocr_text.ocr_pdf(data)
    finally:
        vision.ask_model = real_ask
        vision.pick_vision_model = real_pick
    print(f"   вызовы модели: {calls}")
    check(sorted(calls) == [2, 2, 10], "упавшая порция повторена один раз")
    check("не удалось распознать" in text, "про упавшую порцию сказано в ответе")
    check("модель распознавания не отвечает" in text,
          "в ответе названа причина упавшей порции")


def main() -> int:
    temp = prepare()
    folder = temp / "исходники"
    folder.mkdir(parents=True, exist_ok=True)
    first_kb = int(db.scalar("SELECT MAX(id) FROM kb_items") or 0)
    try:
        check_seven_z(folder)
        check_zip_escape(folder)
        check_rar(folder)
        check_tar(folder)
        check_ocr(folder)
    finally:
        db.execute("DELETE FROM kb_items WHERE id > ?", (first_kb,))
        db.execute("DELETE FROM kb_fts WHERE rowid > ?", (first_kb,))
        # Соединение с базой закрываем до уборки: иначе WAL-файлы останутся.
        db.reset()
        shutil.rmtree(config.DATA_DIR, ignore_errors=True)
        shutil.rmtree(temp, ignore_errors=True)

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 14: АРХИВЫ " + ("ПРОЙДЕН" if not FAILURES else "ПРОВАЛЕН"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())