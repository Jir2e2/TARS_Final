"""Маршруты резервной копии: скачать все данные и восстановить их из архива."""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import APIRouter, File, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from .. import config, db, errors

router = APIRouter(tags=["backup"])

# Временный шум не попадает в архив: служебный файл порта,
# загрузки пользователя и файлы журналов базы.
# Остальное в папке Data копируем целиком.
SKIP_DIRS = {"__pycache__", "uploads"}
SKIP_FILES = {
    "port_busy.html",
    "tars.db-wal",
    "tars.db-shm",
}
SKIP_SUFFIXES = (".pyc", ".pyo")
UPLOAD_CHUNK = 1024 * 1024
MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024
DB_NAME = "tars.db"
OLD_PREFIX = "старая-"


def _skipped(parts: tuple[str, ...], skip_tools: bool = False) -> bool:
    """Решает, попадёт ли файл в архив или в распаковку."""
    if not parts:
        return True
    if skip_tools and parts[0] == "tools":
        return True
    if any(part in SKIP_DIRS for part in parts):
        return True
    name = parts[-1]
    if name in SKIP_FILES:
        return True
    return name.endswith(SKIP_SUFFIXES)


def _temp_file(prefix: str) -> tuple[Path, int]:
    """Создаёт пустой временный файл: архив собираем и читаем с диска."""
    handle, name = tempfile.mkstemp(prefix=prefix, suffix=".zip")
    return Path(name), handle


def _checkpoint() -> None:
    """Переносит записи журнала WAL в файл базы: архив получается полным."""
    try:
        conn = db.connect()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.commit()
    except Exception:  # noqa: BLE001 - архиву хватает файла базы без точки
        pass


def _build_archive() -> Path:
    """Собирает zip с папкой данных во временный файл и возвращает его путь."""
    source = config.DATA_DIR
    if not source.is_dir():
        raise errors.TarsError(
            "Папка данных не найдена. Проверьте папку Data рядом с программой.",
            step="резервная копия",
        )
    if not (source / DB_NAME).is_file():
        raise errors.TarsError(
            "База данных не найдена. Запустите программу и попробуйте снова.",
            step="резервная копия",
        )
    _checkpoint()
    target, handle = _temp_file("tars-backup-")
    os.close(handle)
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(source.rglob("*")):
                if not path.is_file():
                    continue
                relative = path.relative_to(source)
                if _skipped(relative.parts):
                    continue
                archive.write(path, arcname=relative.as_posix())
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise errors.TarsError(
            "Не получилось подготовить архив. Освободите место на диске "
            "и нажмите «Скачать резервную копию» снова.",
            step="резервная копия",
            cause=exc,
        )
    return target


def _backup_name() -> str:
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M")
    return f"TARS-копия-{stamp}.zip"


@router.get("/backup/path")
def backup_path() -> dict[str, Any]:
    """Путь к активной папке данных: той, которую использует программа."""
    folder = config.DATA_DIR
    return {"ok": True, "path": str(folder), "exists": folder.is_dir()}


@router.post("/backup/create")
def create_backup() -> Response:
    """Отдаёт архив всех данных на скачивание. Ничего не удаляет."""
    target = _build_archive()
    response = FileResponse(
        str(target),
        media_type="application/zip",
        filename=_backup_name(),
    )
    response.headers["X-TARS-Backup-Bytes"] = str(target.stat().st_size)
    response.background = BackgroundTask(target.unlink, missing_ok=True)
    return response


async def _save_upload(file: UploadFile) -> Path:
    """Пишет загруженный архив во временный файл, проверяя размер."""
    target, handle = _temp_file("tars-restore-")
    os.close(handle)
    written = 0
    try:
        with open(target, "wb") as out:
            while True:
                chunk = await file.read(UPLOAD_CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_BACKUP_BYTES:
                    raise errors.TarsError(
                        "Файл копии больше 2 ГБ. Возьмите другую копию "
                        "или освободите место на диске.",
                        step="резервная копия",
                    )
                out.write(chunk)
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise errors.TarsError(
            "Не получилось сохранить загруженный файл. Попробуйте ещё раз.",
            step="резервная копия",
            cause=exc,
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target


def _archive_entries(archive_path: Path) -> list[str]:
    """Имена файлов архива без папок и без общего корня, если он есть."""
    if not zipfile.is_zipfile(archive_path):
        raise errors.TarsError(
            "Это не резервная копия ТАРС: файл не похож на архив zip. "
            "Выберите файл «TARS-копия-дата-время.zip».",
            step="резервная копия",
        )
    with zipfile.ZipFile(archive_path) as archive:
        names = [name for name in archive.namelist() if not name.endswith("/")]
    if DB_NAME in names:
        return names
    tops = {PurePosixPath(name).parts[0] for name in names if name.strip()}
    if len(tops) == 1:
        top = tops.pop()
        if f"{top}/{DB_NAME}" in names:
            return [name[len(top) + 1:] for name in names]
    raise errors.TarsError(
        "Это не резервная копия ТАРС: в архиве нет файла базы tars.db. "
        "Выберите файл «TARS-копия-дата-время.zip», "
        "который вы сделали кнопкой «Скачать резервную копия».",
        step="резервная копия",
    )


def _extract(archive_path: Path, entries: list[str]) -> None:
    """Распаковывает архив в папку данных, пропуская папку tools."""
    root = config.DATA_DIR.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for name in entries:
            parts = PurePosixPath(name).parts
            if _skipped(parts, skip_tools=True):
                continue
            destination = (root.joinpath(*parts)).resolve()
            if destination != root and root not in destination.parents:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, open(destination, "wb") as out:
                shutil.copyfileobj(source, out)


def _restore(archive_path: Path) -> None:
    """Заменяет папку данных данными из архива. Старую папку переименовывает."""
    source = config.DATA_DIR
    if not source.is_dir():
        raise errors.TarsError(
            "Папка данных не найдена. Проверьте папку Data рядом с программой.",
            step="резервная копия",
        )
    entries = _archive_entries(archive_path)

    # Соединение с базой закрываем: иначе Windows не даст переименовать папку.
    db.reset()
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    old_folder = source.parent / f"{OLD_PREFIX}{stamp}"
    number = 2
    while old_folder.exists():
        old_folder = source.parent / f"{OLD_PREFIX}{stamp}-{number}"
        number += 1
    moved = False
    try:
        shutil.move(str(source), str(old_folder))
        moved = True
        source.mkdir(parents=True, exist_ok=True)
        _extract(archive_path, entries)
        _carry_missing(old_folder, source)
        config.ensure_dirs()
    except errors.TarsError:
        _rollback(old_folder, source, moved)
        raise
    except Exception as exc:
        _rollback(old_folder, source, moved)
        raise errors.TarsError(
            "Не получилось восстановить данные из архива. "
            "Старые данные остались на месте.",
            step="резервная копия",
            cause=exc,
        )


def _carry_missing(old_folder: Path, source: Path) -> None:
    """Переносит папки, которых не было в архиве: инструменты и загрузки.

    Без переноса восстановление удалило бы то, что скачала программа.
    """
    for entry in sorted(old_folder.iterdir()):
        if not entry.is_dir() or entry.name in SKIP_DIRS:
            continue
        if (source / entry.name).exists():
            continue
        try:
            shutil.copytree(entry, source / entry.name)
        except OSError:
            # Файл занят запущенным процессом: программа скачает его снова.
            continue


def _rollback(old_folder: Path, source: Path, moved: bool) -> None:
    """Возвращает старую папку на место, если распаковка не удалась."""
    if moved and old_folder.is_dir() and not source.exists():
        shutil.move(str(old_folder), str(source))


@router.post("/backup/restore")
async def restore_backup(file: UploadFile = File(...)) -> dict[str, Any]:
    """Принимает архив копии, заменяет данные и просит программу перезапуститься."""
    archive_path = await _save_upload(file)
    try:
        await run_in_threadpool(_restore, archive_path)
    finally:
        archive_path.unlink(missing_ok=True)
    return {
        "ok": True,
        "restart": True,
        "message": "Данные восстановлены. Программа перезапустится.",
    }