"""Архивы zip: распаковка с защитой и упаковка набора файлов."""

from __future__ import annotations

import re
import zipfile
import zlib
from pathlib import Path
from typing import Any

from .. import db, errors

MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILE_BYTES = 300 * 1024 * 1024
MAX_RATIO = 120.0
SAFE_NAME = "архив.zip"
# Диск это «C:» в начале пути. Двоеточие внутри имени файла, например
# «Печатная форма: Запрос цен (ред. 1).doc», на безопасность не влияет.
_DRIVE = re.compile(r"^[A-Za-z]:")


def _unsafe(name: str) -> bool:
    """True, если путь ведёт вне папки назначения."""
    clean = name.replace("\\", "/").strip()
    if not clean:
        return True
    if clean.startswith("/") or _DRIVE.match(clean.split("/")[0]):
        return True
    return any(part == ".." for part in clean.split("/"))


def _repair_name(name: str) -> str:
    """Возвращает русские имена из архивов, собранных без флага UTF-8."""
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return name
    return decoded if any("\u0400" <= ch <= "\u04ff" for ch in decoded) else name


def _safe_target(directory: Path, name: str) -> Path:
    """Путь внутри папки: имя каждого файла проходит проверку знаков."""
    from .. import documents

    directory.mkdir(parents=True, exist_ok=True)
    clean = name.replace("\\", "/").strip().lstrip("/")
    parts = [part for part in clean.split("/") if part not in ("", ".", "..")]
    if not parts:
        parts = ["файл"]
    safe = [documents.clean_name(part) for part in parts]
    target = directory.joinpath(*safe).resolve()
    root = directory.resolve()
    if root not in target.parents and target != root:
        raise errors.TarsError(
            f"В архиве есть путь вне папки: {name}. Распаковка остановлена.",
            step="архив",
        )
    return target


def extract(data: bytes, directory: Path, source_name: str = "архив.zip",
            password: str = "") -> dict[str, Any]:
    """Распаковывает архив. Пути ../ и бомбы отклоняются, битые файлы пропускаются.

    password — пароль из письма: zipfile получает его в pwd, и защищённые
    записи читаются. Без пароля поведение прежнее: защищённые файлы
    пропускаются, а отказ называет причину.
    """
    if not data:
        raise errors.TarsError("Архив пустой. Загрузите файл .zip.", step="архив")
    if data[:2] != b"PK":
        raise errors.TarsError(
            f"Файл {source_name} не похож на архив zip. Загрузите файл .zip.",
            step="архив",
        )
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    key = bytes(str(password or ""), "utf-8")
    try:
        archive = zipfile.ZipFile(_as_bytes(data))
    except zipfile.BadZipFile as exc:
        raise errors.TarsError(
            f"Архив {source_name} повреждён. Попробуйте другой файл.", step="архив"
        ) from exc
    unpacked: list[str] = []
    skipped: list[str] = []
    encrypted = 0
    total = 0
    with archive:
        members = archive.infolist()
        names = {item.filename: _repair_name(item.filename) for item in members}
        for item in members:
            shown = names[item.filename]
            if _unsafe(shown) or _unsafe(item.filename):
                skipped.append(shown)
                continue
            if item.is_dir():
                continue
            if item.flag_bits & 0x1 and not key:
                # Архив с паролем: РосТендер присылает пароль отдельным
                # письмом. Без пароля файл не прочитать, объясняем это.
                skipped.append(shown)
                encrypted += 1
                continue
            if item.file_size > MAX_FILE_BYTES:
                raise errors.TarsError(
                    f"В архиве есть файл больше {MAX_FILE_BYTES // (1024 * 1024)} МБ: "
                    f"{item.filename}.",
                    step="архив",
                )
            if item.compress_size and item.file_size / item.compress_size > MAX_RATIO:
                raise errors.TarsError(
                    f"Архив подозрительно сильно сжат: {item.filename}. "
                    "Распаковка остановлена, файл не сохранён.",
                    step="архив",
                )
            if total + item.file_size > MAX_TOTAL_BYTES:
                raise errors.TarsError(
                    "В архиве больше 2 ГБ распакованных файлов. "
                    "Разделите архив на части.",
                    step="архив",
                )
            target = _safe_target(directory, shown)
            try:
                with archive.open(item, pwd=key) as source, \
                        open(target, "wb") as handle:
                    written = 0
                    while True:
                        block = source.read(1024 * 256)
                        if not block:
                            break
                        written += len(block)
                        handle.write(block)
            except (zipfile.BadZipFile, EOFError, OSError, zipfile.LargeZipFile,
                    RuntimeError, NotImplementedError, zlib.error) as exc:
                if target.exists():
                    target.unlink()
                skipped.append(shown)
                # Пароль не подошёл: zipfile отвечает RuntimeError.
                if key and isinstance(exc, RuntimeError):
                    encrypted += 1
                errors.log_error(exc, f"архив {item.filename}")
                continue
            total += written
            unpacked.append(str(target))
    _explain_failure(unpacked, skipped, encrypted, source_name)
    return {"files": unpacked, "skipped": skipped, "count": len(unpacked),
            "encrypted": encrypted}


def _explain_failure(unpacked: list[str], skipped: list[str],
                     encrypted: int, source_name: str) -> None:
    """Пустая распаковка получает причину по-русски, а не «0 файлов».
    Причина уходит ещё и машиночитаемым полем reason: по нему вызывающий
    код решает, устранить причину самому или объяснить её человеку."""
    if unpacked or not (skipped or encrypted):
        return
    if encrypted:
        raise errors.TarsError(
            f"Архив {source_name} защищён паролем. Пароль РосТендер присылает "
            "отдельным письмом или SMS. Распакуйте архив на компьютере "
            "(WinRAR или 7-Zip) и пришлите файлы по одному — программа "
            "прочитает PDF, DOCX, XLSX, DOC, RTF, TXT, CSV и картинки.",
            step="архив", reason="password",
        )
    raise errors.TarsError(
        f"Архив {source_name} не читается: все {len(skipped)} файлов внутри "
        "повреждены. Скачайте архив заново, а если снова так — распакуйте "
        "его на компьютере и пришлите файлы по одному.",
        step="архив", reason="corrupt",
    )


def _as_bytes(data: bytes):
    import io

    return io.BytesIO(data)


def pack(paths: list[Path], out_path: Path, names: dict[str, str] | None = None) -> Path:
    """Пакует файлы в один архив zip."""
    if not paths:
        raise errors.TarsError("Нечего упаковывать: список файлов пуст.", step="архив")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            source = Path(path)
            if not source.exists():
                raise errors.TarsError(
                    f"Файл «{source.name}» не найден. Упаковка отменена.", step="архив"
                )
            archive.write(source, arcname=(names or {}).get(str(source), source.name))
    return out_path


def tool_extract(args: dict[str, Any]) -> str:
    """Инструмент агента: распаковывает архив с защитой от бомб."""
    from .. import artifacts

    path = args.get("path") or args.get("file")
    if not path:
        item_id = args.get("artifact_id")
        if not isinstance(item_id, int):
            raise errors.TarsError(
                "Укажите архив: путь к файлу или номер готового файла.", step="архив"
            )
        data, name, _ = artifacts.read(item_id)
    else:
        source = Path(str(path))
        if not source.exists():
            raise errors.TarsError(
                f"Файл «{source.name}» не найден. Проверьте путь.", step="архив"
            )
        data = source.read_bytes()
        name = source.name
    target = artifacts.ensure_dirs() / "archives" / Path(name).stem
    result = extract(data, target, name)
    message = f"Распаковано файлов: {result['count']}."
    if result["skipped"]:
        message += f" Повреждённые файлы пропущены: {len(result['skipped'])}."
    return message


def tool_pack(args: dict[str, Any]) -> str:
    """Инструмент агента: пакует файлы в один архив."""
    from .. import artifacts, documents

    items = args.get("files") or args.get("items") or []
    if isinstance(items, (int, str)):
        items = [items]
    if not items:
        raise errors.TarsError("Назовите файлы для упаковки.", step="архив")
    paths: list[Path] = []
    for item in items:
        if isinstance(item, int):
            row = db.fetch_one("SELECT file_path FROM artifacts WHERE id = ?", (item,))
            if row is None:
                raise errors.TarsError(
                    f"Файл с номером {item} не найден.", step="архив"
                )
            paths.append(Path(row["file_path"]))
        else:
            paths.append(Path(str(item)))
    title = str(args.get("name") or "пакет документов").strip() or "пакет документов"
    target = documents.unique_path(
        artifacts.ensure_dirs(), f"{documents.clean_name(title)}.zip"
    )
    pack(paths, target)
    chat_id = args.get("chat_id")
    if not isinstance(chat_id, int):
        chat_id = None
    item = artifacts.save(
        kind="zip",
        file_name=target.name,
        file_path=target,
        mime="application/zip",
        chat_id=chat_id,
        title=title,
    )
    return f"Архив готов. Ссылка: {item['download']}"


TOOLS = (
    {
        "name": "zip_extract",
        "description": (
            "Распаковывает архив zip: файлы остаются в данных программы. "
            "Число файлов не ограничено, пути вне папки и архивы-бомбы отклоняются."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к архиву zip"},
                "artifact_id": {"type": "integer", "description": "Номер готового файла"},
            },
        },
        "handler": tool_extract,
        "dangerous": False,
        "read_only": False,
    },
    {
        "name": "zip_pack",
        "description": "Пакует выбранные файлы в один архив zip для отправки.",
        "parameters": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "description": "Пути или номера файлов"},
                "name": {"type": "string", "description": "Название архива"},
                "chat_id": {"type": "integer", "description": "Номер чата для списка файлов"},
            },
            "required": ["files"],
        },
        "handler": tool_pack,
        "dangerous": False,
        "read_only": False,
    },
)


def extension() -> str:
    return "zip"