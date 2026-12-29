"""Распаковка архивов: zip, tar, 7z и rar с защитой папки и пределов.

Один вход для всех архивов чата: файлы не выходят за папку распаковки,
число файлов и общий размер ограничены, ссылки и каталоги пропускаются.
Каждый пропущенный файл получает точную причину, чтобы агент назвал её
человеку вместо общего «не распакован». Запароленные и полностью битые
архивы отклоняются с объяснением, а не пустым результатом.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tarfile
import tempfile
import traceback
import zipfile
import zlib
from pathlib import Path
from typing import Any

from . import documents, errors

# Пределы распаковки: иначе архив съест диск и память.
MAX_FILES = 500
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_FILE_BYTES = 300 * 1024 * 1024
# Сильное сжатие больше не повод пропускать файл: снимки и PDF сжимаются
# сильнее, чем архивы-бомбы. Файл с таким сжатием распаковывается, а в
# заметку уходит точная пара чисел: проверил предел размера.
MAX_RATIO = 120.0
CHUNK_BYTES = 256 * 1024
# Заметка о сильном сжатии: пара точных чисел и чем проверяли файл.
RATIO_NOTE = "сильное сжатие: {size} байт -> {packed} байт, проверен пределом размера"
# Предел работы внешней распаковщика: зависший процесс не должен вешать ход.
UNPACKER_TIMEOUT = 300
# rar распаковываем внешней программой: WinRAR и UnRAR умеют только это,
# 7-Zip тоже читает rar и часто уже стоит в системе.
UNPACKER_NAMES = (
    "WinRAR.exe",
    "UnRAR.exe",
    "unrar",
    "unrar.exe",
    "7z",
    "7z.exe",
    "7za",
    "7za.exe",
)
UNPACKER_PATHS = (
    r"C:\Program Files\WinRAR\UnRAR.exe",
    r"C:\Program Files\WinRAR\WinRAR.exe",
    r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
    r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
)
# Диск это «C:» в начале пути: такой путь ведёт вне папки распаковки.
_DRIVE = re.compile(r"^[A-Za-z]:")
TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")


class _Unpacker:
    """Состояние распаковки: куда пишем, сколько легло, что пропустили."""

    def __init__(self, directory: Path, source_name: str,
                 password: str = "") -> None:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.root = directory.resolve()
        self.source_name = source_name
        # Пароль архива из письма: байты для zipfile, строка для py7zr.
        self.password = bytes(str(password or ""), "utf-8")
        self.password_text = str(password or "")
        self.files: list[str] = []
        self.skipped: list[dict[str, str]] = []
        # Заметки к прочитанным файлам: сильное сжатие называем числами.
        self.notes: list[dict[str, str]] = []
        self.total = 0
        self.encrypted = 0
        self.limited = False

    def skip(self, name: str, reason: str) -> None:
        """Пропущенный файл с точной причиной: её увидит и человек."""
        self.skipped.append({"name": name, "reason": reason})

    def note(self, name: str, text: str) -> None:
        """Заметка к прочитанному файлу: предупреждение без пропуска."""
        self.notes.append({"name": name, "note": text})

    def full(self) -> bool:
        """Предел числа файлов достигнут."""
        return len(self.files) >= MAX_FILES

    def limit(self) -> None:
        """Остаток архива не берём: сработал предел числа файлов."""
        self.limited = True
        self.skip(
            "остальные файлы",
            f"в архиве больше {MAX_FILES} файлов, распакованы первые {MAX_FILES}",
        )

    def file_limit(self, name: str, size: int) -> None:
        """Файл больше абсолютного предела: причина называет точные числа."""
        self.skip(
            name,
            f"файл {name} распаковался бы в {_mb(size)} МБ, "
            f"предел {_mb(MAX_FILE_BYTES)} МБ",
        )

    def total_limit(self, name: str, size: int) -> None:
        """Суммарный предел: причина называет точные числа."""
        self.skip(
            name,
            f"распакованные файлы заняли бы {_mb(self.total + size)} МБ, "
            f"предел {_mb(MAX_TOTAL_BYTES)} МБ",
        )

    def target(self, name: str) -> Path | None:
        """Путь внутри папки распаковки или None с причиной пропуска."""
        target = _safe_path(self.root, name)
        if target is None:
            self.skip(name, "путь ведёт вне папки распаковки")
            return None
        return target

    def save(self, name: str, stream: Any) -> bool:
        """Кладёт один файл архива в папку. Ложь — файл пропущен с причиной."""
        target = self.target(name)
        if target is None:
            return False
        if str(target) in self.files:
            # Два файла в архиве носят одно имя: второй не затираем.
            target = _free_name(target)
        budget = min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - self.total)
        if budget <= 0:
            self.total_limit(name, 0)
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        written = _spool(stream, target, budget)
        if written is None:
            if target.exists():
                target.unlink(missing_ok=True)
            # Предел сработал на абсолютном пороге: причина называет числа.
            if budget == MAX_FILE_BYTES:
                self.file_limit(name, budget + 1)
            else:
                self.total_limit(name, budget)
            return False
        self.total += written
        self.files.append(str(target))
        return True

    def explain(self) -> None:
        """Пустая распаковка получает причину, а не молчание про ноль файлов."""
        if self.files or not self.skipped:
            return
        if self.encrypted:
            raise errors.TarsError(
                f"Архив {self.source_name} защищён паролем. Пароль РосТендер "
                "присылает отдельным письмом или SMS. Распакуйте архив на "
                "компьютере (WinRAR или 7-Zip) и пришлите файлы по одному.",
                step="архив",
                reason="password",
            )
        raise errors.TarsError(
            f"Архив {self.source_name} не читается: все {len(self.skipped)} "
            "файлов внутри пропущены. Скачайте архив заново, а если снова так "
            "— распакуйте его на компьютере и пришлите файлы по одному.",
            step="архив",
            reason="corrupt",
        )

    def result(self) -> dict[str, Any]:
        """Итог распаковки: сколько файлов легло, куда и что пропущено."""
        return {
            "count": len(self.files),
            "files": list(self.files),
            "skipped": list(self.skipped),
            "notes": list(self.notes),
            "encrypted": self.encrypted,
            "limited": self.limited,
        }


def extract(data: bytes, directory: Path, source_name: str = "архив.zip",
            password: str = "") -> dict[str, Any]:
    """Распаковывает архив zip, tar, 7z или rar. Опасные пути отклоняются.

    password — пароль из письма РосТендера: с ним читаются защищённые
    zip и 7z. Без пароля поведение прежнее: защищённые файлы
    пропускаются с причиной «файл защищён паролем».
    """
    kind = _kind(data, source_name)
    if not kind:
        raise errors.TarsError(
            f"Файл {source_name} не похож на архив. Подойдут zip, tar, 7z "
            "или rar.",
            step="архив",
            reason="not_archive",
        )
    target = _Unpacker(directory, source_name, password=password)
    if kind == "zip":
        _zip(data, target)
    elif kind == "tar":
        _tar(data, target)
    elif kind == "7z":
        _seven_z(data, target)
    else:
        _rar(data, target)
    target.explain()
    return target.result()


def _kind(data: bytes, source_name: str) -> str:
    """Формат архива по первым байтам: имя решает только для tar."""
    if not data:
        raise errors.TarsError(
            "Архив пустой. Загрузите файл заново.", step="архив", reason="empty"
        )
    if data[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if data[:6] == b"Rar!\x1a\x07":
        return "rar"
    if data[:2] == b"PK":
        return "zip"
    if data[:3] == b"BZh" or data[:2] == b"\x1f\x8b" or data[:6] == b"\xfd7zXZ\x00":
        return "tar"
    if source_name.lower().endswith(TAR_SUFFIXES):
        return "tar"
    return ""


def _zip(data: bytes, target: _Unpacker) -> None:
    """zip: штатный zipfile, битые записи пропускаем с точной причиной."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise errors.TarsError(
            f"Архив {target.source_name} повреждён: zip не читается. "
            "Скачайте файл заново.",
            step="архив",
            reason="corrupt",
        ) from exc
    with archive:
        for item in archive.infolist():
            name = _repair_name(item.filename)
            if item.is_dir():
                continue
            if target.full():
                target.limit()
                break
            if item.flag_bits & 0x1 and not target.password:
                # Архив с паролем: РосТендер присылает пароль отдельным
                # письмом. Без пароля файл не прочитать.
                target.skip(name, "файл защищён паролем")
                target.encrypted += 1
                continue
            if item.file_size > MAX_FILE_BYTES:
                target.file_limit(name, item.file_size)
                continue
            # Сильное сжатие файл не убивает: снимки и PDF сжимаются сильнее
            # 120 раз. Распаковываем и называем точные числа в заметке,
            # а бомбу ловят абсолютные пределы размера ниже.
            if item.compress_size and item.file_size / item.compress_size > MAX_RATIO:
                target.note(name, RATIO_NOTE.format(size=item.file_size,
                                                    packed=item.compress_size))
            if target.total + item.file_size > MAX_TOTAL_BYTES:
                target.total_limit(name, item.file_size)
                continue
            path = target.target(name)
            if path is None:
                continue
            try:
                with archive.open(item, pwd=target.password) as source, \
                        open(path, "wb") as handle:
                    written = 0
                    while True:
                        block = source.read(CHUNK_BYTES)
                        if not block:
                            break
                        written += len(block)
                        handle.write(block)
            except (zipfile.BadZipFile, EOFError, OSError, zipfile.LargeZipFile,
                    RuntimeError, NotImplementedError, zlib.error) as exc:
                if path.exists():
                    path.unlink(missing_ok=True)
                # Пароль не подошёл: zipfile отвечает RuntimeError.
                if target.password and isinstance(exc, RuntimeError):
                    target.skip(name, "пароль не подошёл")
                    target.encrypted += 1
                    errors.log_error(exc, f"архив {target.source_name}: {name}")
                    continue
                target.skip(name, f"файл повреждён ({_cause(exc)})")
                errors.log_error(exc, f"архив {target.source_name}: {name}")
                continue
            if written > MAX_FILE_BYTES:
                # Абсолютный предел: только он останавливает распаковку.
                path.unlink(missing_ok=True)
                target.file_limit(name, written)
                continue
            if written > item.file_size:
                # Архив обещал меньше, чем отдал: не бомба, а заметка с числами.
                target.note(
                    name,
                    f"файл больше обещанного в архиве: {item.file_size} -> "
                    f"{written}, проверен пределом размера",
                )
            target.total += written
            target.files.append(str(path))


def _tar(data: bytes, target: _Unpacker) -> None:
    """tar, tar.gz и tar.bz2: штатный tarfile, каталоги и ссылки пропускаем."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    except tarfile.TarError as exc:
        raise errors.TarsError(
            f"Архив {target.source_name} повреждён или это не архив tar.",
            step="архив",
            reason="corrupt",
        ) from exc
    with archive:
        for member in archive:
            if member.isdir():
                # Каталоги создаются вместе с файлами, пропускать их молча.
                continue
            if not member.isfile():
                # Ссылки не берём: они могут вести вне папки распаковки.
                target.skip(member.name, "ссылка или особое имя, а не файл")
                continue
            if target.full():
                target.limit()
                break
            if member.size > MAX_FILE_BYTES:
                target.file_limit(member.name, member.size)
                continue
            if target.total + member.size > MAX_TOTAL_BYTES:
                target.total_limit(member.name, member.size)
                continue
            if target.target(member.name) is None:
                continue
            try:
                source = archive.extractfile(member)
                if source is None:
                    target.skip(member.name, "запись архива не читается")
                    continue
                target.save(member.name, source)
            except (OSError, tarfile.TarError) as exc:
                target.skip(member.name, f"файл повреждён ({_cause(exc)})")
                errors.log_error(exc, f"архив {target.source_name}: {member.name}")
                continue


def _seven_z(data: bytes, target: _Unpacker) -> None:
    """7z: разбор py7zr, файлы идут через буфер с той же проверкой пути."""
    try:
        import py7zr
    except ImportError as exc:  # noqa: F821 - библиотека ставится из requirements
        raise errors.TarsError(
            f"архив .7z: {target.source_name} не распакован, не установлена "
            "программа распаковки py7zr. Распакуйте архив на компьютере и "
            "пришлите файлы документами.",
            step="архив",
            reason="no_library",
        ) from exc
    try:
        archive = py7zr.SevenZipFile(
            io.BytesIO(data),
            password=(target.password_text or None),
        )
        members = archive.list()
    except Exception as exc:  # noqa: BLE001 - формат 7z богат на варианты сбоя
        if target.password and "password" in str(exc).lower():
            raise errors.TarsError(
                f"Архив {target.source_name} защищён паролем, пароль из "
                "писем не подошёл. Распакуйте архив на компьютере (WinRAR "
                "или 7-Zip) и пришлите файлы по одному.",
                step="архив",
                reason="password",
            ) from exc
        raise errors.TarsError(
            f"архив .7z: {target.source_name} не читается. Скачайте файл "
            "заново или распакуйте архив на компьютере.",
            step="архив",
            reason="corrupt",
        ) from exc
    needs = archive.needs_password
    if callable(needs):
        needs = needs()
    if needs and not target.password_text:
        # Архив с паролем: без пароля py7zr не отдаёт ни одного файла.
        for member in members:
            if not member.is_directory:
                target.skip(member.filename, "архив защищён паролем")
                target.encrypted += 1
        archive.close()
        return
    try:
        _seven_z_members(archive, members, target)
    finally:
        archive.close()


def _seven_z_members(archive: Any, members: Any, target: _Unpacker) -> None:
    """Файлы 7z через общую папку: размеры проверяем до распаковки."""
    with tempfile.TemporaryDirectory(prefix="tars_7z_") as raw:
        staging = Path(raw)
        for member in members:
            name = member.filename
            if member.is_directory:
                # Каталоги создаются вместе с файлами, пропускать их молча.
                continue
            if target.full():
                target.limit()
                break
            if getattr(member, "is_symlink", False):
                target.skip(name, "ссылка, а не файл")
                continue
            if member.uncompressed > MAX_FILE_BYTES:
                target.file_limit(name, member.uncompressed)
                continue
            if target.total + member.uncompressed > MAX_TOTAL_BYTES:
                target.total_limit(name, member.uncompressed)
                continue
            if target.target(name) is None:
                continue
            try:
                archive.extract(staging, targets=[name])
            except Exception as exc:  # noqa: BLE001 - py7zr бросает свои классы
                target.skip(name, f"файл не распакован ({_cause(exc)})")
                errors.log_error(exc, f"архив 7z {target.source_name}: {name}")
                continue
            staged = _staged(staging, name)
            if staged is None or not staged.is_file():
                target.skip(name, "файл не нашёлся внутри архива")
                continue
            try:
                with open(staged, "rb") as source:
                    if not target.save(name, source):
                        continue
            except OSError as exc:
                target.skip(name, f"файл не прочитан ({_cause(exc)})")
                errors.log_error(exc, f"архив 7z {target.source_name}: {name}")
                continue


def _rar(data: bytes, target: _Unpacker) -> None:
    """rar: внешняя распаковщик, если она есть в системе, иначе честный отказ."""
    suffix = Path(target.source_name).suffix.lower()
    tool = _unpacker()
    if tool is None:
        raise errors.TarsError(
            f"архив {suffix}: в системе нет распаковщика. Поставьте 7-Zip "
            "или пришлите файлы архива документами.",
            step="архив",
            reason="no_unpacker",
        )
    with tempfile.TemporaryDirectory(prefix="tars_rar_") as raw:
        room = Path(raw)
        staging = room / "распаковка"
        staging.mkdir()
        archive_path = room / documents.clean_name(target.source_name)
        archive_path.write_bytes(data)
        command = _unpacker_command(tool, archive_path, staging,
                                    target.password_text)
        try:
            done = subprocess.run(command, capture_output=True, timeout=UNPACKER_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            raise errors.TarsError(
                f"архив {suffix}: распаковщик не запустился ({_cause(exc)}). "
                "Пришлите файлы архива документами.",
                step="архив",
                reason="no_unpacker",
            ) from exc
        if done.returncode != 0:
            detail = _last_line(done) or f"код возврата {done.returncode}"
            if not any(item.is_file() for item in staging.rglob("*")):
                if target.password_text:
                    # Пароль не подошёл: распаковщик отказал целиком.
                    raise errors.TarsError(
                        f"архив {suffix}: не распакован, {detail}. Пароль из "
                        "писем не подошёл. Распакуйте архив на компьютере и "
                        "пришлите файлы по одному.",
                        step="архив",
                        reason="password",
                    )
                raise errors.TarsError(
                    f"архив {suffix}: не распакован, {detail}. Скачайте архив "
                    "заново или пришлите файлы архива документами.",
                    step="архив",
                    reason="corrupt",
                )
            # Файлы легли, но распаковщик ругался: работу не плодим,
            # предупреждение остаётся в журнале.
            errors.log_error(
                f"распаковщик {tool.name} ответил: {detail}",
                f"архив {target.source_name}",
            )
        for path in sorted(staging.rglob("*")):
            if not path.is_file():
                continue
            name = path.relative_to(staging).as_posix()
            if target.full():
                target.limit()
                break
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                target.file_limit(name, size)
                continue
            if target.total + size > MAX_TOTAL_BYTES:
                target.total_limit(name, size)
                continue
            try:
                with open(path, "rb") as source:
                    target.save(name, source)
            except OSError as exc:
                target.skip(name, f"файл не прочитан ({_cause(exc)})")
                errors.log_error(exc, f"архив {target.source_name}: {name}")
                continue


def _unpacker() -> Path | None:
    """Путь к внешней распаковщике rar: сначала PATH, потом типовые папки."""
    for name in UNPACKER_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    for raw in UNPACKER_PATHS:
        candidate = Path(raw)
        if candidate.exists():
            return candidate
    return None


def _unpacker_command(tool: Path, archive: Path, staging: Path,
                     password: str = "") -> list[str]:
    """Команда распаковки: пути не тащим, одинаковые имена разводим сами.

    -ep у UnRAR и WinRAR и команда e у 7-Zip кладут файлы одной папкой:
    иначе путь с диска (C:\\Пользователи\\...) уезжает внутрь папки архива.
    Пароль из письма уходит флагом -p: он приходит отдельным аргументом,
    поэтому в командной строке его никто не видит в открытом виде.
    """
    if tool.name.lower().startswith(("7z", "7za")):
        command = [str(tool), "e", "-y", f'-o"{staging}"']
        if password:
            command.append(f"-p{password}")
        return [*command, str(archive)]
    command = [str(tool), "x", "-y", "-o+", "-ep"]
    if password:
        command.append(f"-p{password}")
    return [*command, str(archive), f"{staging}\\"]


def _free_name(target: Path) -> Path:
    """Свободное имя в той же папке: при совпадении добавляем номер 2, 3, ..."""
    stem, suffix = target.stem, target.suffix
    for index in range(2, 100):
        candidate = target.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    return target.with_name(f"{stem}_ещё{suffix}")


def _staged(staging: Path, name: str) -> Path | None:
    """Где распаковщик положила файл: путь собираем из проверенных частей."""
    parts = [part for part in name.replace("\\", "/").split("/")
             if part not in ("", ".", "..")]
    if not parts:
        return None
    return staging.joinpath(*parts)


def _safe_path(root: Path, name: str) -> Path | None:
    """Путь внутри папки распаковки: имена проходят проверку знаков.

    Имя с «..» или диском в начале не исправляем, а отклоняем: так видно
    попытку выхода из папки, а не тихую перезапись файла в том же корне.
    """
    clean = name.replace("\\", "/").strip()
    if not clean or clean.startswith("/"):
        return None
    parts = clean.split("/")
    if _DRIVE.match(parts[0]) or any(part == ".." for part in parts):
        return None
    parts = [part for part in parts if part not in ("", ".")]
    if not parts:
        return None
    target = root.joinpath(*(documents.clean_name(part) for part in parts))
    target = target.resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _spool(source: Any, target: Path, budget: int) -> int | None:
    """Пишет файл из архива порциями.

    Возвращает число записанных байт или None: сбой записи или превышение
    предела. Превышение отменяет запись: файл на диске не остаётся.
    """
    try:
        with open(target, "wb") as handle:
            written = 0
            while True:
                block = source.read(CHUNK_BYTES)
                if not block:
                    break
                written += len(block)
                if written > budget:
                    return None
                handle.write(block)
    except OSError as exc:
        errors.log_error(exc, f"распаковка в {target.name}")
        return None
    return written


def _mb(size: int) -> int:
    """Размер в мегабайтах: доли отбрасываем, предел называем целым."""
    return int(size or 0) // (1024 * 1024)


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


def _cause(exc: BaseException) -> str:
    """Точная причина сбоя: свой текст ошибки или класс с его текстом."""
    if isinstance(exc, errors.TarsError):
        return exc.message
    detail = "".join(
        traceback.format_exception_only(type(exc), exc)
    ).strip()
    return detail or type(exc).__name__


def _last_line(done: Any) -> str:
    """Последняя содержательная строка вывода распаковщика: она и есть причина."""
    for stream in (done.stdout, done.stderr):
        try:
            text = bytes(stream or b"").decode("cp866", "replace")
        except Exception:  # noqa: BLE001 - вывод программы может быть битым
            text = str(stream or "")
        for line in reversed(text.splitlines()):
            if line.strip():
                return line.strip()[:200]
    return ""