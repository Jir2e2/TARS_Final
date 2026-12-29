"""Загрузка папки или архива в базу знаний целиком, с отчётом.

Инструмент kb_ingest_folder берёт папку пользователя (или архив zip, tar,
tgz, tar.gz), распаковывает её с теми же защитами, что и вложения чата,
и складывает все читаемые файлы в базу знаний. Слишком большие файлы и
неподдерживаемые форматы пропускаются и называются в отчёте, файл с тем
же именем не дублируется. Путь только внутри разрешённых рабочих папок.
"""

from __future__ import annotations

import io
import os
import re
import tarfile
from pathlib import Path
from typing import Any

from . import (config, db, documents, errors, ingest_report, knowledge,  # noqa: F401
                workspace)
from .builders import zip_builder

# Предел одного файла внутри папки: файл больше не берём.
INGEST_MAX_FILE_MB = 200
INGEST_MAX_FILE_BYTES = INGEST_MAX_FILE_MB * 1024 * 1024
# Читаемые форматы: те же, что у базы знаний, плюс картинки.
READABLE_SUFFIXES = (".pdf", ".docx", ".xlsx", ".xls", ".txt", ".csv", ".md",
                     ".pptx", ".png", ".jpg", ".jpeg", ".webp")
TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")
# Защиты распаковки tar те же, что у вложений чата: архив не съест диск.
TAR_MAX_FILES = 500
TAR_MAX_BYTES = 500 * 1024 * 1024
TAR_MAX_FILE_BYTES = 300 * 1024 * 1024
# Диск это «C:» в начале пути: такой путь ведёт вне папки распаковки.
_DRIVE = re.compile(r"^[A-Za-z]:")
NO_ARCHIVE = (
    "Такой архив программа не распаковывает. Подойдут zip, tar, tgz и "
    "tar.gz; архив rar или 7z распакуйте на компьютере и пришлите папку "
    "или файлы документами."
)
UNPACK_NOTE = (
    "формат не читаю: подойдут PDF, DOCX, XLSX, XLS, TXT, CSV, MD, PPTX "
    "и картинки"
)


def _is_tar_name(name: str) -> bool:
    """tar, tgz и tar.gz: у составного расширения suffix даёт только .gz."""
    return name.lower().endswith(TAR_SUFFIXES)


def _entity(args: dict[str, Any]) -> tuple[str, Any]:
    """Привязка документа: org, employee или tender плюс номер."""
    entity_type = str(args.get("entity_type") or "").strip().lower()
    if entity_type and entity_type not in knowledge.ENTITY_LABELS:
        raise errors.TarsError(
            "Привязка только «org» (организация), «employee» (сотрудник) "
            "или «tender» (закупка).",
            step="база знаний",
        )
    entity_id = args.get("entity_id")
    if entity_id in (None, ""):
        return entity_type, None
    try:
        return entity_type, int(entity_id)
    except (TypeError, ValueError) as exc:
        raise errors.TarsError(
            "Номер сотрудника или закупки должен быть числом.",
            step="база знаний",
        ) from exc


def _walk(folder: Path) -> list[Path]:
    """Все файлы папки по порядку: подпапки обходим сами."""
    found: list[Path] = []
    for root, dirs, names in os.walk(folder):
        dirs.sort()
        for name in sorted(names):
            found.append(Path(root) / name)
    return found


def _safe_archive_path(root: Path, name: str) -> Path | None:
    """Путь внутри папки распаковки: имена проходят проверку знаков."""
    clean = name.replace("\\", "/").strip()
    if not clean or clean.startswith("/") or _DRIVE.match(clean.split("/")[0]):
        return None
    parts = [part for part in clean.split("/") if part not in ("", ".", "..")]
    if not parts:
        return None
    target = root.joinpath(*(documents.clean_name(part) for part in parts))
    target = target.resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _spool(source: Any, target: Path, budget: int) -> int | None:
    """Пишет файл из архива порциями. Превышение предела отменяет запись."""
    written = 0
    with open(target, "wb") as handle:
        while True:
            block = source.read(1024 * 256)
            if not block:
                break
            written += len(block)
            if written > budget:
                return None
            handle.write(block)
    return written


def _extract_tar(data: bytes, folder: Path, name: str) -> list[Path]:
    """Распаковка tar и tar.gz: пути вне папки и архивы-бомбы не берём."""
    folder.mkdir(parents=True, exist_ok=True)
    root = folder.resolve()
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    except tarfile.TarError as exc:
        errors.log_error(exc, f"архив {name}")
        raise errors.TarsError(
            f"Архив {name} не читается: файл повреждён или это не архив tar.",
            step="архив",
        ) from exc
    unpacked: list[Path] = []
    total = 0
    with archive:
        for member in archive:
            if not member.isfile():
                # Папки и ссылки не берём: ссылка может вести вне папки.
                continue
            if len(unpacked) >= TAR_MAX_FILES:
                break
            if (member.size > TAR_MAX_FILE_BYTES
                    or total + member.size > TAR_MAX_BYTES):
                continue
            target = _safe_archive_path(root, member.name)
            if target is None:
                continue
            try:
                source = archive.extractfile(member)
                if source is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = _spool(source, target, TAR_MAX_BYTES - total)
            except (OSError, tarfile.TarError) as exc:
                errors.log_error(exc, f"архив {name}: {member.name}")
                continue
            if written is None:
                # Файл распаковался больше обещанного: это бомба, убираем.
                target.unlink(missing_ok=True)
                continue
            total += written
            unpacked.append(target)
    if not unpacked:
        raise errors.TarsError(
            f"Архив {name} не читается: внутри нет файлов или все пути "
            "небезопасны. Распакуйте архив на компьютере и пришлите файлы "
            "документами.",
            step="архив",
        )
    return unpacked


def _expand_inner(files: list[Path]) -> list[Path]:
    """Вложенные архивы: документы закупок часто лежат в zip внутри zip."""
    extra: list[Path] = []
    for path in files:
        if path.suffix.lower() != ".zip" or not path.exists():
            continue
        target = path.parent / documents.clean_name(f"_часть {path.stem}")[:80]
        try:
            result = zip_builder.extract(path.read_bytes(), target, path.name)
        except errors.TarsError as exc:
            errors.log_error(exc, f"вложенный архив {path.name}")
            continue
        extra.extend(Path(item) for item in result["files"])
    return [item for item in files if item.suffix.lower() != ".zip"] + extra


def _archive_files(target: Path) -> list[Path]:
    """Распаковывает архив и возвращает список файлов для индекса."""
    data = target.read_bytes()
    folder = config.DATA_DIR / "archives" / documents.clean_name(target.stem)
    if target.suffix.lower() == ".zip":
        result = zip_builder.extract(data, folder, target.name)
        return _expand_inner([Path(item) for item in result["files"]])
    if _is_tar_name(target.name):
        return _expand_inner(_extract_tar(data, folder, target.name))
    raise errors.TarsError(NO_ARCHIVE, step="архив")


def kb_ingest_folder(args: dict[str, Any]) -> str:
    """Грузит папку или архив в базу знаний и отчитывается числами."""
    args = args or {}
    target = workspace.resolve(args.get("path"))
    entity_type, entity_id = _entity(args)
    if target.is_dir():
        files = _walk(target)
    elif target.is_file() and (target.suffix.lower() == ".zip"
                               or _is_tar_name(target.name)):
        files = _archive_files(target)
    else:
        files = [target]
    if not files:
        return (f"В папке «{workspace.display(target)}» файлов не нашлось. "
                "Проверьте путь и повторите.")

    loaded = 0
    skipped = 0
    already = 0
    chars = 0
    notes: list[str] = []
    entries: list[dict[str, Any]] = []
    for path in files:
        suffix = path.suffix.lower()
        if suffix not in READABLE_SUFFIXES:
            skipped += 1
            notes.append(f"{path.name}: {UNPACK_NOTE}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_SKIPPED, suffix.strip("."),
                reason=UNPACK_NOTE))
            continue
        try:
            size = path.stat().st_size
        except OSError as exc:
            skipped += 1
            errors.log_error(exc, f"файл {path.name}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_FAILED, suffix.strip("."),
                reason=f"файл не прочитан ({type(exc).__name__}: {exc})"))
            continue
        if size > INGEST_MAX_FILE_BYTES:
            skipped += 1
            reason = f"файл больше {INGEST_MAX_FILE_MB} МБ"
            notes.append(f"{path.name}: {reason}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_SKIPPED, suffix.strip("."),
                size, reason=reason))
            continue
        # Дубли не создаём: документ с таким именем уже в базе знаний.
        title = Path(documents.clean_name(path.name)).stem
        if db.fetch_one("SELECT id FROM kb_items WHERE title = ?", (title,)) is not None:
            already += 1
            continue
        try:
            item = knowledge.add_file(path.name, path.read_bytes(),
                                      entity_type, entity_id, title)
        except errors.TarsError as exc:
            skipped += 1
            notes.append(f"{path.name}: {exc.message}")
            entries.append(ingest_report.entry(
                path.name, ingest_report.STATUS_FAILED, suffix.strip("."),
                size, reason=exc.message))
            continue
        loaded += 1
        read_chars = int(item.get("chars") or 0)
        chars += read_chars
        ocr = item.get("ocr") or {}
        entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_READ, suffix.strip("."), size,
            chars=read_chars, pages=int(ocr.get("total") or 0),
            ocr=int(ocr.get("recognized") or 0), note=str(ocr.get("note") or "")))
    if entries:
        # Отчёт о прочтении: по нему агент называет факты о файлах.
        ingest_report.save(_chat_number(args.get("chat_id")), entries)
    report = (f"Загружено: {loaded}, пропущено: {skipped}, "
              f"уже было: {already}, символов: {chars}.")
    if loaded == 0 and already > 0:
        report += ("\nДокументы с такими именами уже есть в базе знаний: "
                   "новые копии не добавляем.")
    if notes:
        shown = "; ".join(notes[:10])
        if len(notes) > 10:
            shown += f"; и ещё {len(notes) - 10}"
        report += f"\nПропущены файлы: {shown}."
    return report


def _chat_number(value: Any) -> int | None:
    """Номер чата из аргументов: его добавляет агент перед вызовом."""
    if value in (None, "") or not str(value).strip():
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def report_files(args: dict[str, Any]) -> str:
    """Отдаёт последний отчёт о прочтении файлов чата дословно.

    Отчёт пишет сама программа при каждом проглоченном файле: вложении
    чата, файле из архива, документе закупки. Числа, страницы и причины
    оттуда, а не из головы.
    """
    return ingest_report.tool_report(args or {})


TOOLS = (
    {
        "name": "kb_ingest_folder",
        "description": (
            "Загружает папку или архив целиком в базу знаний: распаковывает "
            "zip, tar, tgz и tar.gz, читает PDF, DOCX, XLSX, XLS, TXT, CSV, "
            "MD, PPTX и картинки. Слишком большие и неподдерживаемые файлы "
            "пропускает с отчётом, файл с тем же именем не дублирует. Путь "
            "только внутри разрешённых рабочих папок. Большие документы "
            "после этого читай порциями инструментом doc_read_file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к папке или архиву",
                },
                "entity_type": {
                    "type": "string",
                    "description": "Привязка: org, employee или tender",
                },
                "entity_id": {
                    "type": "integer",
                    "description": "Номер сотрудника или закупки",
                },
            },
            "required": ["path"],
        },
        "handler": kb_ingest_folder,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "ingest_report",
        "description": (
            "Возвращает последний отчёт программы о прочтении файлов этого "
            "чата: по каждому файлу его имя, вид, размер, сколько символов и "
            "страниц прочитано, сколько страниц распознано и что не "
            "прочитано с точной причиной. Вызывай перед любыми словами о "
            "файле: «файл не читается», «в договоре N страниц», «файлов в "
            "архиве N» — только из этого отчёта. Аргумент file оставит в "
            "отчёте блоки одного файла."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {
                    "type": "string",
                    "description": "Имя файла: отчёту оставить блоки только о нём",
                },
            },
        },
        "handler": report_files,
        "dangerous": False,
        "read_only": True,
    },
)