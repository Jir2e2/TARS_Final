"""Проверка этапа 12: выжимка вложений, tar-архивы, отказ для rar и 7z, MIME.

Тест работает без провайдеров модели: вложения обрабатывает
attachments.prepare, поиск по базе знаний вызываем функцией. Загруженные
файлы, строки базы знаний и папку архива убираем за собой.
"""

from __future__ import annotations

import io
import shutil
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import attachments, config, db, knowledge, memory  # noqa: E402

CHAT_ID = 4242
STAGING = "источник12"
DOC_STEM = "проверка12_договор"
TAR_STEM = "проверка12_архив.tar"
DOC_HEAD = "МАРКЕР_НАЧАЛА_ДОГОВОРА"
DOC_INN = "ИНН 123456789012"
DOC_SUM = "Сумма договора 1500000 рублей"
DOC_DATE = "срок исполнения: 25.12.2026"
TAR_MARKER = "уникальныймаркертара"
INSTRUCTION = "не выдумывай деталей"


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        mark = "ок  " if condition else "ПРОВАЛ"
        print(f"{mark}: {message}")
        if not condition:
            self.failures.append(message)
        return condition


def make_contract(path: Path) -> None:
    """Договор на бумаге: маркеры в начале, десятки пунктов после них."""
    lines = [
        DOC_HEAD,
        "Договор поставки оборудования № 12-2026",
        DOC_INN,
        DOC_SUM,
        DOC_DATE,
    ]
    for index in range(1, 396):
        lines.append(
            f"Пункт {index}. Исполнитель передаёт оборудование и выполняет "
            f"монтаж в согласованные сроки, строка номер {index}."
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def make_tar(path: Path) -> None:
    """Архив tar.gz с одним текстовым документом внутри."""
    body = (
        f"Договор из архива. {TAR_MARKER}. "
        "ИНН 999888777655 и сумма 10000 рублей, срок 5 рабочих дней."
    ).encode("utf-8")
    with tarfile.open(path, "w:gz") as archive:
        info = tarfile.TarInfo("документ из тара.txt")
        info.size = len(body)
        archive.addfile(info, io.BytesIO(body))


def kb_paths() -> set[Path]:
    rows = db.fetch_all("SELECT file_path FROM kb_items")
    return {Path(str(row["file_path"])) for row in rows if row.get("file_path")}


def check_document(checks: Checks, result: attachments.Prepared) -> None:
    print("== Выжимка документа")
    note = "\n".join(result.notes)
    print(f"   заметка: {note[:120]!r} ... ({len(note)} знаков)")
    checks.ok(DOC_HEAD in note, "в сообщении видно начало документа с маркером")
    checks.ok(DOC_INN in note, "в сообщении есть строка с ИНН")
    checks.ok(DOC_SUM in note, "в сообщении есть строка с суммой договора")
    checks.ok(DOC_DATE in note, "в сообщении есть строка со сроком и датой")
    checks.ok("полный текст документа:" in note,
              "в сообщении лежит весь текст, а не выжимка")
    prompt = memory.build_system_prompt()
    checks.ok(INSTRUCTION in prompt, "запрет додумывать лежит в правилах памяти")
    checks.ok("Выводы, итоги и выжимку делай только после" in prompt,
              "итоги после разбора записаны в правила памяти")
    checks.ok("символов" in note and "строк" in note,
              "в пометке есть статистика по символам и строкам")


def check_tar(checks: Checks, result: attachments.Prepared) -> None:
    print("== Архив tar.gz")
    note = "\n".join(result.notes)
    print(f"   заметка: {note[:160]!r}")
    checks.ok("распакован" in note, "заметка сообщает про распаковку tar")
    checks.ok("документ из тара.txt" in note, "заметка называет файл из архива")
    unpacked = (config.DATA_DIR / "archives" / TAR_STEM).glob("*")
    checks.ok(any(item.is_file() for item in unpacked),
              "файл из tar лежит в Data/archives")
    rows = knowledge.search(TAR_MARKER, 5)
    checks.ok(bool(rows), "файл из tar нашёлся в базе знаний")
    checks.ok(any(TAR_MARKER in str(row.get("snippet") or "") for row in rows),
              "поиск находит маркер файла из tar")


def check_rar(checks: Checks, result: attachments.Prepared) -> None:
    print("== Архив rar")
    note = "\n".join(result.notes)
    print(f"   заметка: {note[:160]!r}")
    # rar распаковываем внешней программой, если она есть в системе.
    # Нет программы — отказ называет причину и что сделать.
    checks.ok("распаковщик" in note or "не распакован" in note,
              "заметка честно объясняет судьбу rar")
    checks.ok("проверка12_архив.rar" in note, "заметка называет архив")
    checks.ok("файл на диске" in note, "заметка даёт путь к файлу")
    checks.ok(len(result.notes) == 1, "отказ по rar не тянет лишних строк")


def check_mime(checks: Checks) -> None:
    print("== MIME картинок по расширению")
    cases = {
        "фото.jpg": "image/jpeg",
        "фото.jpeg": "image/jpeg",
        "скан.png": "image/png",
        "скан.webp": "image/webp",
    }
    for name, mime in cases.items():
        checks.ok(knowledge._image_mime(name) == mime,
                  f"{name} -> {mime}")


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    knowledge.ensure_index()
    checks = Checks()
    chat_folder = config.DATA_DIR / "uploads" / str(CHAT_ID)
    chat_folder.mkdir(parents=True, exist_ok=True)
    # Файлы для отправки лежат отдельно: программа копирует их в папку чата,
    # и совпадение имён дало бы имени суффикс «_2».
    staging = config.DATA_DIR / "uploads" / STAGING
    staging.mkdir(parents=True, exist_ok=True)
    first_kb = int(db.scalar("SELECT MAX(id) FROM kb_items") or 0)
    kb_before = kb_paths()

    try:
        doc_path = staging / f"{DOC_STEM}.txt"
        make_contract(doc_path)
        check_document(checks, attachments.prepare(CHAT_ID, [str(doc_path)]))

        tar_path = staging / f"{TAR_STEM}.gz"
        make_tar(tar_path)
        check_tar(checks, attachments.prepare(CHAT_ID, [str(tar_path)]))

        rar_path = staging / "проверка12_архив.rar"
        rar_path.write_bytes(b"Rar!\x1a\x07\x01\x00" + bytes(48))
        check_rar(checks, attachments.prepare(CHAT_ID, [str(rar_path)]))

        check_mime(checks)
    finally:
        new_files = kb_paths() - kb_before
        db.execute("DELETE FROM kb_items WHERE id > ?", (first_kb,))
        db.execute("DELETE FROM kb_fts WHERE rowid > ?", (first_kb,))
        for path in new_files:
            try:
                path.unlink()
            except OSError:
                pass
        shutil.rmtree(config.DATA_DIR / "archives" / TAR_STEM, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(chat_folder, ignore_errors=True)

    if checks.failures:
        print("\nПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("\nВЛОЖЕНИЯ ЭТАПА 12 ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())