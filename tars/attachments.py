"""Вложения чата: проверка файлов, архивы, база знаний и картинки для модели."""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config, db, documents, errors, ingest_report, knowledge, ocr_text, usage

MAX_FILES = 50
# Числа картинок в сообщении программа не режет: запас против настоящего
# документа со схемами. Дальше решает провайдер — размер одной картинки
# в base64, см. IMAGE_MAX_BYTES.
MAX_IMAGES = 50
IMAGE_MAX_BYTES = 20 * 1024 * 1024
TOTAL_MESSAGE = "Вложения занимают больше 50 МБ. Отправьте их частями."

ARCHIVE_SUFFIXES = (".zip",)
TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")
# rar и 7z читает только extractor: 7z через py7zr, rar внешней
# распаковщик. Нет распаковщика — отказ называет причину и что сделать.
EXTERNAL_ARCHIVE_SUFFIXES = (".rar", ".7z")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
# DOC читаем сами: OLE-контейнер и таблица кусков, см. tars.doc97.
DOCUMENT_SUFFIXES = (".pdf", ".docx", ".xlsx", ".xls", ".doc", ".txt",
                     ".csv", ".pptx", ".md")
# Выжимка документа для модели: начало текста, важные строки и предел длины.
DIGEST_HEAD_CHARS = 6000
# Равномерные фрагменты по остатку документа: условие из середины ТЗ не
# должно теряться только потому, что оно не попало в первые 6000 знаков.
DIGEST_SAMPLE_CHARS = 2000
DIGEST_SAMPLE_PARTS = 4
KEY_LINE_LIMIT = 12
DIGEST_LINE_CHARS = 240
# Многостраничный PDF с текстом короче этого считаем сканом: текстовый слой
# не прочитался, и распознавание не справилось.
SCAN_MIN_CHARS = 300
# Многостраничный PDF с текстом короче этого считаем сканом: текстовый слой
# не прочитался, и распознавание не справилось. Теперь это запасной признак:
# решает наличие осмысленного рисунка на странице.
# Сторона рисунка и доля площади страницы: ниже порогов рисунок считаем
# оформлением (логотип в бланке, распорка), а не местом. Решает не длина
# текста, а наличие осмысленного рисунка на странице. Сторону делим с
# чтением: одно правило на оба места.
DECORATIVE_MIN_SIDE = ocr_text.DECORATIVE_MIN_SIDE
DECORATIVE_AREA_SHARE = 0.02
# Корни слов: ИНН, суммы, НМЦК, цены, стоимость, сроки, даты, рубли.
_KEY_LINE = re.compile(
    r"инн|сумм|нмцк|цен|стоим|срок|дат|руб|\u20bd", re.IGNORECASE | re.UNICODE
)
IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


@dataclass
class Prepared:
    """Готовые вложения одного сообщения: имена, строки для текста, картинки."""

    names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    # Машиночитаемые блоки отчёта: по одному на каждый проглоченный файл.
    entries: list[dict[str, Any]] = field(default_factory=list)
    chat_id: int | None = None
    # Пароль архива ищем в письмах один раз на сообщение: тот же архив
    # приходит частями, а почта за сообщение читается один раз.
    password_searched: bool = False
    password_from_mail: bool = False

    def text(self, user_text: str) -> str:
        """Добавляет строки о вложениях к тексту сообщения."""
        if not self.notes:
            return user_text
        joined = "\n".join(self.notes)
        return f"{user_text}\n{joined}" if user_text else joined

    def image_parts(self) -> list[dict[str, Any]]:
        """Картинки как части сообщения image_url (base64 data-url)."""
        parts: list[dict[str, Any]] = []
        for image in self.images:
            encoded = base64.b64encode(image["data"]).decode("ascii")
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image['mime']};base64,{encoded}"},
                }
            )
        return parts


def prepare(chat_id: int, files: Any = None) -> Prepared:
    """Проверяет вложения, раскладывает их по папкам и собирает строки для модели."""
    result = Prepared(chat_id=chat_id)
    paths = _list(files)
    if not paths:
        return result
    if len(paths) > MAX_FILES:
        raise errors.TarsError(
            f"Вложений больше {MAX_FILES}. Отправьте их частями.", step="вложения"
        )
    total = 0
    folder = config.DATA_DIR / "uploads" / str(chat_id)
    for raw in paths:
        source = Path(raw)
        if not source.exists():
            raise errors.TarsError(
                f"Файл «{source.name}» не найден. Проверьте путь и повторите.",
                step="вложения",
            )
        data = source.read_bytes()
        documents.check_upload(data, source.name)
        total += len(data)
        if total > documents.MAX_UPLOAD_BYTES:
            raise errors.TarsError(TOTAL_MESSAGE, step="вложения")
        saved = documents.save_upload(folder, source.name, data)
        result.names.append(saved.name)
        _handle(result, saved, data)
    if result.entries:
        ingest_report.save(chat_id, result.entries)
    return result


def _list(files: Any) -> list[str]:
    """Принимает список путей, один путь или ничего."""
    if not files:
        return []
    if isinstance(files, (str, Path)):
        return [str(files)]
    if isinstance(files, (list, tuple)):
        return [str(item) for item in files if str(item or "").strip()]
    return [str(files)]


def _note(text: str, path: Path) -> str:
    """Добавляет к строке путь файла на диске: инструменты агента берут путь."""
    return f"{text} файл на диске: {path}"


def _handle(result: Prepared, path: Path, data: bytes) -> None:
    suffix = path.suffix.lower()
    if suffix in ARCHIVE_SUFFIXES:
        # zip остаётся на zip_builder: он точнее объясняет пароль и бомбы.
        _archive(result, path, data)
    elif _is_tar_name(path.name) or suffix in EXTERNAL_ARCHIVE_SUFFIXES:
        _extractor_archive(result, path, data)
    elif suffix in IMAGE_SUFFIXES:
        _image(result, path, data)
    elif suffix in DOCUMENT_SUFFIXES:
        _document(result, path, data)
    else:
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, suffix.strip("."),
            len(data), reason="этот формат программа не читает"))
        result.notes.append(
            _note(
                f"Вложение: файл {path.name} сохранён, этот формат программа не читает. "
                "Подойдут PDF, DOCX, XLSX, XLS, DOC, TXT, CSV, MD, PPTX, ZIP "
                "и картинки; старые XLS сохраните как XLSX.",
                path,
            )
        )


def _is_tar_name(name: str) -> bool:
    """tar, tgz и tar.gz: у составного расширения suffix даёт только .gz."""
    return name.lower().endswith(TAR_SUFFIXES)


def _needs_password(exc: BaseException) -> bool:
    """Отказ из-за пароля: эта причина устранимая, пароль есть в письмах."""
    return getattr(exc, "reason", "") == "password"


def _extract(path: Path, data: bytes, folder: Path,
             password: str = "") -> dict[str, Any]:
    """Распаковка одного архива: zip через zip_builder, прочее через extractor.

    Пароль уходит в распаковщик: zipfile берёт его из pwd, py7zr — из
    аргумента password, внешний распаковщик получает флаг -p.
    """
    from . import extractor
    from .builders import zip_builder

    if path.suffix.lower() in ARCHIVE_SUFFIXES:
        return zip_builder.extract(data, folder, path.name, password=password)
    return extractor.extract(data, folder, path.name, password=password)


def _archive_password(result: Prepared, name: str) -> str:
    """Пароль к архиву из писем: почту читаем один раз на сообщение."""
    if result.password_searched:
        return ""
    result.password_searched = True
    try:
        from . import mail

        return mail.find_archive_password(name)
    except Exception as exc:  # noqa: BLE001 - почта может быть не подключена
        errors.log_error(exc, f"поиск пароля к архиву {name}")
        return ""


def _unpack(result: Prepared, path: Path, data: bytes,
            folder: Path) -> dict[str, Any] | None:
    """Распаковка с поиском пароля в письмах. None — пароля не нашлось.

    Пароль к архиву закупки РосТендер присылает отдельным письмом, поэтому
    программа смотрит последние письма входящих и берёт пароль оттуда. Не
    нашлось — уходит прежнее объяснение, что пароль приходит письмом или
    SMS. Случайные пароли не перебираем.
    """
    try:
        return _extract(path, data, folder)
    except errors.TarsError as first:
        if not _needs_password(first):
            raise
    password = _archive_password(result, path.name)
    if not password:
        return None
    try:
        result.password_from_mail = True
        return _extract(path, data, folder, password)
    except errors.TarsError as retry:
        if not _needs_password(retry):
            raise
        # Пароль из писем оказался чужим: честно называем оба факта.
        raise errors.TarsError(
            f"Пароль из писем не подошёл к архиву {path.name}. "
            f"{first.message}",
            step="архив",
            reason="password",
        ) from retry


def _extractor_archive(result: Prepared, path: Path, data: bytes) -> None:
    """tar, 7z и rar: распаковываем extractor'ом и индексируем файлы в базу.

    Отказ остаётся только когда распаковывать нечем: нет внешней
    распаковщика rar или библиотеки py7zr. Текст отказа называет причину
    и что сделать, а файл остаётся на диске.
    """
    folder = config.DATA_DIR / "archives" / documents.clean_name(path.stem)
    unpacked = _unpack_or_explain(result, path, data, folder, "Вложение:")
    if unpacked is None:
        return
    _report_archive(result, path, unpacked["count"], unpacked["files"],
                    unpacked["skipped"], unpacked.get("notes"))


def _archive(result: Prepared, path: Path, data: bytes) -> None:
    """Распаковывает архив с защитой zip_builder и индексируем файлы в базу."""
    folder = config.DATA_DIR / "archives" / documents.clean_name(path.stem)
    unpacked = _unpack_or_explain(result, path, data, folder,
                                  "Вложение: архив ")
    if unpacked is None:
        return
    _report_archive(result, path, unpacked["count"], unpacked["files"],
                    unpacked["skipped"], unpacked.get("notes"))


def _unpack_or_explain(result: Prepared, path: Path, data: bytes,
                       folder: Path, prefix: str) -> dict[str, Any] | None:
    """Распаковка архива: при отказе причина уходит человеку и в отчёт."""
    try:
        unpacked = _unpack(result, path, data, folder)
    except errors.TarsError as exc:
        errors.log_error(exc, f"вложение {path.name}")
        result.notes.append(_note(
            f"{prefix}{path.name} не распакован. {exc.message}", path))
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_FAILED, "архив", len(data),
            reason=exc.message))
        return None
    if unpacked is None:
        # Пароля в письмах нет: человеку уходит прежнее объяснение, что
        # пароль приходит письмом или SMS.
        result.notes.append(_note(
            f"{prefix}{path.name} не распакован. Пароль РосТендер присылает "
            "отдельным письмом или SMS. Распакуйте архив на компьютере "
            "(WinRAR или 7-Zip) и пришлите файлы по одному.", path))
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_FAILED, "архив", len(data),
            reason="архив защищён паролем, пароль в письмах не найден"))
        return None
    return unpacked


def _report_archive(result: Prepared, path: Path, count: int,
                    files: list[str],
                    skipped: Any = (),
                    notes: Any = ()) -> None:
    """Строка для модели: сколько файлов в архиве и что легло в базу знаний.

    Пропущенные файлы называем с причиной: строка «распаковано 0,
    повреждено 6» не говорит, что делать, а причина каждого файла говорит.
    Заметки распаковщика (сильное сжатие) попадают в тот же блок отчёта:
    файл прочитан, но числа стоит назвать.
    """
    note_by_name = _notes_by_name(notes)
    added, members = _index_archive_files(files, note_by_name)
    names = [Path(item).name for item in files]
    listing = ", ".join(names[:ingest_report.FILE_LIST_LIMIT])
    if len(names) > ingest_report.FILE_LIST_LIMIT:
        listing += f" и ещё {len(names) - ingest_report.FILE_LIST_LIMIT}"
    password = " Пароль взят из писем." if result.password_from_mail else ""
    note = (
        f"Вложение: архив распакован, файлов: {count}.{password} "
        f"Файлы в базе знаний: {listing}."
    )
    result.notes.append(_note(note, path))
    for line in _skipped_lines(path, skipped):
        result.notes.append(_note(line, path))
    for line in _notes_lines(notes):
        result.notes.append(_note(line, path))
    if added:
        result.notes.append(
            _note(f"В базу знаний добавлено документов: {added}.", path)
        )
    size = 0
    try:
        size = path.stat().st_size
    except OSError as exc:  # noqa: BLE001 - размер архива для отчёта
        errors.log_error(exc, f"размер архива {path.name}")
    archive_note = "; ".join(
        f"{name}: {text}" for name, text in note_by_name.items()
    )
    result.entries.append(ingest_report.entry(
        path.name, ingest_report.STATUS_UNPACKED, "архив", size,
        files=names, password_from_mail=result.password_from_mail,
        note=archive_note))
    result.entries.extend(members)


def _notes_by_name(notes: Any) -> dict[str, str]:
    """Заметки распаковщика по имени файла: «имя» -> текст заметки."""
    items = notes if isinstance(notes, (list, tuple)) else []
    result: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        text = str(item.get("note") or "").strip()
        if name and text:
            result.setdefault(name, text)
    return result


def _notes_lines(notes: Any) -> list[str]:
    """Строки заметок распаковщика для модели: имя и текст."""
    items = notes if isinstance(notes, (list, tuple)) else []
    lines = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "файл")
        text = str(item.get("note") or "").strip()
        if text:
            lines.append(f"{name}: {text}.")
    return lines


def _skipped_lines(path: Path, skipped: Any) -> list[str]:
    """Строки про пропущенные файлы: причина каждого названа точно."""
    if isinstance(skipped, int):
        items: list[Any] = [{"name": "файл", "reason": "причина не названа"}] * skipped
    elif isinstance(skipped, dict):
        items = [skipped]
    else:
        items = list(skipped or [])
    if not items:
        return []
    shown = []
    for item in items[:5]:
        if isinstance(item, dict):
            name = str(item.get("name") or "файл")
            reason = str(item.get("reason") or "причина не названа")
            shown.append(f"{name}: {reason}")
        else:
            shown.append(str(item))
    rest = f" и ещё {len(items) - 5}" if len(items) > 5 else ""
    return [
        f"В архиве {path.name} пропущено файлов: {len(items)} "
        f"({'; '.join(shown)}{rest})."
    ]


def _index_archive_files(
    files: list[str], notes: dict[str, str] | None = None
) -> tuple[int, list[dict[str, Any]]]:
    """Кладёт распакованные файлы в базу знаний: лишние форматы пропускаем.

    Возвращает счёт добавленных и блоки отчёта по каждому файлу: без них
    отчёт молчал бы про содержимое архива. Заметки распаковщика (сильное
    сжатие) попадают в блок файла, к которому относятся.
    """
    note_by_name = notes or {}
    added = 0
    members: list[dict[str, Any]] = []
    for item in files:
        source = Path(item)
        note = note_by_name.get(source.name, "")
        try:
            found = knowledge.add_file(source.name, source.read_bytes())
            added += 1
            members.append(ingest_report.entry(
                source.name, ingest_report.STATUS_READ,
                source.suffix.lower().strip("."),
                found.get("chars") and 0 or 0, chars=int(found.get("chars") or 0),
                note=note))
        except Exception as exc:  # noqa: BLE001 - файл в архиве может быть лишним
            errors.log_error(exc, f"вложение {item}")
            reason = _reason(exc)
            _index_unreadable(source.name, exc)
            members.append(ingest_report.entry(
                source.name, ingest_report.STATUS_FAILED,
                source.suffix.lower().strip("."), reason=reason, note=note))
    return added, members


def _reason(exc: BaseException) -> str:
    """Причина отказа по-русски: свой текст ошибки или класс с его текстом."""
    if isinstance(exc, errors.TarsError):
        return exc.message
    return f"{errors.russian_message(exc)} ({type(exc).__name__}: {exc})"


def _index_unreadable(name: str, exc: BaseException) -> None:
    """Кладёт в базу знаний запись с причиной: агент находит имя, а не пустоту.

    Скан без распознавания или нечитаемый формат не должны исчезать из базы
    знаний: поиск по имени файла находит причину и что сделать.
    """
    if isinstance(exc, errors.TarsError):
        reason = exc.message
    else:
        reason = f"{errors.russian_message(exc)} ({type(exc).__name__}: {exc})"
    try:
        knowledge.add_text(name, f"{name}: не распознан ({reason})")
    except Exception as log_exc:  # noqa: BLE001 - заглушка не должна ломать ход
        errors.log_error(log_exc, f"заглушка в базе знаний {name}")


def _image(result: Prepared, path: Path, data: bytes) -> None:
    if len(result.images) >= MAX_IMAGES:
        reason = (f"в сообщении больше {MAX_IMAGES} картинок: программа берёт "
                  "столько, сколько вы прислали, а провайдеры такое "
                  "количество уже не принимают")
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, "изображение",
            len(data), reason=reason))
        result.notes.append(
            _note(
                f"Вложение: изображение {path.name} модели не отправлено: "
                f"{reason}.",
                path,
            )
        )
        return
    mime = IMAGE_MIME.get(path.suffix.lower(), "image/jpeg")
    # Большой скриншот приводим к читаемому размеру, EXIF-поворот
    # запекаем в пиксели. Маленькие картинки уходят как есть.
    data, mime = _normalize_image(data, mime)
    if len(data) > IMAGE_MAX_BYTES:
        reason = (f"файл {len(data) // (1024 * 1024)} МБ даже после ужимки, "
                  f"а провайдер модели принимает картинки до "
                  f"{IMAGE_MAX_BYTES // (1024 * 1024)} МБ в base64")
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, "изображение",
            len(data), reason=reason))
        result.notes.append(
            _note(
                f"Вложение: изображение {path.name} модели не отправлено: "
                f"{reason}.",
                path,
            )
        )
        return
    result.images.append(
        {
            "name": path.name,
            "data": data,
            "mime": mime,
        }
    )
    result.entries.append(ingest_report.entry(
        path.name, ingest_report.STATUS_READ, "изображение", len(data),
        images=1))
    result.notes.append(
        _note(f"Вложение: изображение {path.name} отправлено модели.", path)
    )


def _copy_hint(suffix: str) -> str:
    """Какой инструмент делает точную копию этого файла образца."""
    if suffix == ".docx":
        return ("Точная копия этого файла — инструмент doc_copy_edit: "
                "та же вёрстка и данные только меняются.")
    if suffix in (".xls", ".xlsx"):
        return ("Точная копия этой таблицы — инструмент xls_copy_edit: "
                "те же листы и ячейки, данные только меняются.")
    if suffix in (".pdf", ".doc", ".rtf", ".odt"):
        return ("Точную копию этот формат не делает: PDF и старый DOC "
                "хранят печатный вид, из него не восстановить редактуру. "
                "Не читай файл ради копии: попроси прислать DOCX или XLSX "
                "и сделай точную копию инструментом. Если документ нужен "
                "сейчас, собери похожий doc_build_from_text по описанию "
                "пользователя.")
    return ""


EMBEDDED_MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
}
# Картинки внутри документа: запас против настоящего документа со схемами.
# Большая картинка приводится к стороне 2048 и JPEG: детали текста модель
# при этом читает так же, как из оригинала, а запрос уходит в разы легче
# и быстрее. Мелкие картинки не трогаем вообще. Пропуск называем по имени.
EMBEDDED_MAX_IMAGES = 50
EMBEDDED_MAX_BYTES = 10 * 1024 * 1024
EMBEDDED_TOTAL_BYTES = 32 * 1024 * 1024
EMBEDDED_MAX_SIDE = 2048


def _decorative(width: int, height: int) -> bool:
    """True, если рисунок — оформление, а не место документа.

    Логотип в бланке и распорка мельче порога стороны. Бланк во всю
    страницу тоже не место: его рисунок занимает площадь целиком.
    """
    if not width or not height:
        # Размер не прочитался: рисунок не отвергаем, пусть решает модель.
        return False
    return min(width, height) < DECORATIVE_MIN_SIDE


def _normalize_image(blob: bytes, mime: str) -> tuple[bytes, str]:
    """Большую картинку ужимаем до читаемого размера без каши в тексте.

    Поворот по EXIF (фото с телефона часто лежат боком только за счёт
    метки) запекаем в пиксели: провайдеры метку всё равно не смотрят.
    """
    try:
        from PIL import Image, ImageOps

        image = Image.open(io.BytesIO(blob))
        image.load()
        orientation = image.getexif().get(274)
        oriented = ImageOps.exif_transpose(image) if orientation not in (None, 1) else image
        if oriented is not image:
            buffer = io.BytesIO()
            oriented.convert("RGB").save(buffer, format="JPEG", quality=92)
            return buffer.getvalue(), "image/jpeg"
        if (
            max(image.width, image.height) <= EMBEDDED_MAX_SIDE
            and len(blob) <= 2 * 1024 * 1024
        ):
            return blob, mime
        resized = image.convert("RGB")
        resized.thumbnail((EMBEDDED_MAX_SIDE, EMBEDDED_MAX_SIDE))
        buffer = io.BytesIO()
        resized.save(buffer, format="JPEG", quality=88)
        shrunk = buffer.getvalue()
        # Редкая графика (схемы, скриншоты) в PNG и так лёгкая: оригинал
        # не ухудшаем, если JPEG вышел тяжелее.
        if len(shrunk) >= len(blob):
            return blob, mime
        return shrunk, "image/jpeg"
    except Exception:  # noqa: BLE001 - не ужалась: пробуем как есть
        return blob, mime


def embedded_images(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Картинки внутри документа для просмотра моделью и список пропущенных.

    DOCX и PPTX: медиафайлы из архива. PDF: встроенные рисунки страниц,
    кроме полностраничных сканов (их читает распознавание).
    Возвращает (картинки на просмотр, имена пропущенных по лимиту).
    """
    suffix = path.suffix.lower()
    found: list[dict[str, Any]] = []
    skipped: list[str] = []
    candidates: list[tuple[int, str, bytes, str]] = []

    def take(name: str, blob: bytes) -> None:
        mime = EMBEDDED_MIME.get(Path(name).suffix.lower())
        if not mime or not blob:
            return
        blob, mime = _normalize_image(blob, mime)
        if len(blob) > EMBEDDED_MAX_BYTES:
            skipped.append(name)
            return
        width = height = 0
        try:
            from PIL import Image

            with Image.open(io.BytesIO(blob)) as opened:
                width, height = opened.size
        except Exception:  # noqa: BLE001 - размер не обязателен для отбора
            pass
        # Оформление (логотип в бланке, распорка) местом не считается:
        # решают сторона рисунка и доля площади страницы.
        if _decorative(width, height):
            return
        candidates.append((width * height, name, blob, mime))

    try:
        if suffix in (".docx", ".pptx"):
            import zipfile

            roots = ("word/media/", "ppt/media/")
            with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    lowered = info.filename.lower()
                    if any(root in lowered for root in roots):
                        take(info.filename, zf.read(info.filename))
        elif suffix == ".pdf":
            from pypdf import PdfReader

            for page in PdfReader(io.BytesIO(path.read_bytes())).pages:
                box = page.mediabox
                page_area = float(box.width) * float(box.height)
                images = list(page.images)
                for image in images:
                    width, height = ocr_text.image_size(image)
                    # Полностраничный скан пропускаем: его текст уже дал OCR.
                    if width and height and len(images) == 1:
                        approx = width * height / (200 * 200 / (72 * 72))
                        if page_area and approx >= 0.85 * page_area:
                            continue
                    # Крошечная доля площади страницы: логотип в бланке.
                    if width and height and page_area and len(images) > 1:
                        approx = width * height / (200 * 200 / (72 * 72))
                        if approx < DECORATIVE_AREA_SHARE * page_area:
                            continue
                    take(str(getattr(image, "name", "картинка")), image.data)
    except Exception as exc:  # noqa: BLE001 - картинки необязательны, текст решает
        errors.log_error(exc, f"картинки внутри {path.name}")
    # Крупные картинки первыми: в лимит попадают схемы и логотипы,
    # а не мелкая служебная графика в начале архива.
    candidates.sort(key=lambda item: item[0], reverse=True)
    total = 0
    for _area, name, blob, mime in candidates:
        if len(found) >= EMBEDDED_MAX_IMAGES or total + len(blob) > EMBEDDED_TOTAL_BYTES:
            skipped.append(name)
            continue
        found.append({"name": name, "data": blob, "mime": mime})
        total += len(blob)
    return found, skipped


def _document(result: Prepared, path: Path, data: bytes) -> None:
    """Достаёт текст документа, кладёт его в базу знаний и отдаёт модели выжимку."""
    kind = path.suffix.lower().strip(".")
    try:
        item = knowledge.add_file(path.name, data)
    except Exception as exc:  # noqa: BLE001 - файл в базе может оказаться непригодным
        reason = (exc.message if isinstance(exc, errors.TarsError)
                  else str(exc))
        errors.log_error(exc, f"вложение {path.name}")
        # Запись с причиной: поиск по номеру находит файл, а не пустоту.
        _index_unreadable(path.name, exc)
        result.notes.append(
            _note(f"Вложение: документ {path.name} не прочитан. {reason}", path)
        )
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_FAILED, kind, len(data),
            reason=_reason(exc)))
        return
    ocr = item.get("ocr") or {}
    note = _note(
        f"Вложение: документ добавлен в базу знаний, символов: {item['chars']}",
        path,
    )
    # Подсказка просьбы копии: суффикс указывает инструмент прямой дорогой.
    copy_hint = _copy_hint(path.suffix.lower())
    if copy_hint:
        note = f"{note}\n{copy_hint}"
    document_text = _document_digest(
        path, item.get("id"), _chat_model(result.chat_id))
    if document_text:
        note = f"{note}\n{document_text}"
    if ocr.get("note"):
        # «распознано N страниц из M»: иначе модель объявляет скан
        # прочитанным целиком, хотя читала только часть страниц.
        # «распознано N страниц из M» остаётся сведением, а остановка
        # называет причину: ход не должен выглядеть дочитанным, если
        # распознавание встало на ресурсе.
        tail = (" — остальные страницы без текста."
                if "остановка" not in ocr["note"]
                else " — чтение остановлено, страницы дальше не прочитаны.")
        note = f"{note}\n{ocr['note'].capitalize()}{tail}"
    # Полный текст вложений не обрезаем: иначе модель отвечает по части
    # документа и додумывает остальное.
    result.notes.append(note)
    # Картинки внутри документа прикладываем модели на просмотр: схемы,
    # скриншоты и логотипы из текста не прочитать, а при переработке
    # и точной копии их нужно учитывать. Пропуски называем по именам.
    embedded, skipped = embedded_images(path)
    for image in embedded:
        result.images.append(image)
        result.notes.append(_note(
            f"Вложение: из документа {path.name} извлечено изображение "
            f"{image['name']} и отправлено модели на просмотр "
            f"в исходном размере.", path))
    if skipped:
        result.notes.append(_note(
            f"Вложение: из документа {path.name} модели не отправлены "
            f"изображения по лимиту (больше {EMBEDDED_MAX_IMAGES} штук, "
            f"больше {EMBEDDED_MAX_BYTES // (1024 * 1024)} МБ или "
            f"больше {EMBEDDED_TOTAL_BYTES // (1024 * 1024)} МБ суммарно): "
            f"{', '.join(skipped[:EMBEDDED_MAX_IMAGES])}. "
            f"Остальные файлы документа она видит.", path))
    result.entries.append(ingest_report.entry(
        path.name, ingest_report.STATUS_READ, kind, len(data),
        chars=int(item.get("chars") or 0), pages=int(ocr.get("total") or 0),
        ocr=int(ocr.get("recognized") or 0), images=len(embedded),
        note=(ocr.get("note") or "")))
    if skipped:
        result.entries.append(ingest_report.entry(
            path.name, ingest_report.STATUS_SKIPPED, "изображения в документе",
            len(skipped),
            reason="по лимиту: " + ", ".join(skipped[:EMBEDDED_MAX_IMAGES])))


def _full_text_limit(model_id: str = "") -> int:
    """Сколько знаков текста влезает в окно модели с запасом.

    Реальный лимит берём из каталога моделей (у современных моделей он
    миллионный), 131072 — только запасное значение. Меньше окна текст идёт
    целиком, больше — только тогда читаем порциями.
    """
    tokens = usage.context_limit(model_id or None)
    return max(0, int(tokens * 0.7 * 4))


def _chat_model(chat_id: Any) -> str:
    """Модель чата: нужна, чтобы понять, влезет ли текст в её окно."""
    if not chat_id:
        return ""
    row = db.fetch_one("SELECT model_id FROM chats WHERE id = ?", (chat_id,))
    return str((row or {}).get("model_id") or "")


def _document_digest(path: Path, item_id: Any = None,
                     model_id: str = "") -> str:
    """Отдаёт модели весь текст документа. Сбой чтения ход не ломает.

    Текст берём из базы знаний (item_id из add_file): повторный
    extract_text по скану запускал второе полное распознавание.
    """
    try:
        text = ""
        if item_id:
            full = knowledge.read_document(item_id)
            text = full.split("\n", 1)[1] if "\n" in full else full
        if not text.strip():
            text = knowledge.extract_text(path)
    except Exception as exc:  # noqa: BLE001 - текст мог не раскрыться, это не критично
        errors.log_error(exc, f"выжимка документа {path.name}")
        return ""
    body = text.strip()
    lines = len(body.splitlines())
    note = f"Документ целиком: {len(body)} символов, {lines} строк."
    if len(body) <= _full_text_limit(model_id):
        # Обычный файл целиком в сообщении. Как с ним работать, решает
        # правило памяти — его человек меняет фразой в чате, без кода.
        note += f"\nполный текст документа:\n{body}"
    else:
        # Файл больше окна модели: здесь нужна выжимка, а правило памяти
        # велит дочитать её порциями без запроса к человеку.
        note += f"\n{_digest(body)}"
    hint = _scan_hint(path, len(body))
    if hint:
        note = f"{note}\n{hint}"
    return note


def _scan_hint(path: Path, chars: int) -> str:
    """Мало текста у многостраничного PDF: это скан, слоя не хватило модели."""
    if chars >= SCAN_MIN_CHARS or path.suffix.lower() != ".pdf":
        return ""
    try:
        from pypdf import PdfReader

        pages = len(PdfReader(path.read_bytes()).pages)
    except Exception:  # noqa: BLE001 - счёт страниц подсказке не критичен
        return ""
    if pages < 2:
        return ""
    return (
        "Текста мало: возможно, это скан и распознавание не справилось. "
        "Читай документ инструментом doc_read_file или попроси точное "
        "распознавание."
    )


def _digest(text: str) -> str:
    """Выжимка для модели: начало документа и строки с реквизитами и деньгами.

    Выжимка не притворяется полным текстом: каждая обрезка называет точные
    размеры и путь до целого документа.
    """
    body = text.strip()
    head = body[:DIGEST_HEAD_CHARS]
    parts = [f"начало документа: {head}"]
    if len(body) > DIGEST_HEAD_CHARS:
        parts.append(
            f"выжимка: показано {DIGEST_HEAD_CHARS} знаков из {len(body)}, "
            f"осталось {len(body) - DIGEST_HEAD_CHARS} знаков, читайте "
            f"дальше: doc_read_file offset={DIGEST_HEAD_CHARS} или kb_read"
        )
        # Четыре куска по остатку: 25, 50, 75 и самый конец.
        tail = max(0, len(body) - DIGEST_HEAD_CHARS - DIGEST_SAMPLE_CHARS)
        samples: list[str] = []
        for index in range(1, DIGEST_SAMPLE_PARTS + 1):
            start = DIGEST_HEAD_CHARS + tail * index // DIGEST_SAMPLE_PARTS
            chunk = body[start:start + DIGEST_SAMPLE_CHARS].strip()
            if not chunk or chunk in head or chunk in samples:
                continue
            samples.append(chunk)
        if samples:
            parts.append(
                "фрагменты из середины и конца документа:\n"
                + "\n".join(f"- …{chunk}…" for chunk in samples)
            )
    shown, extra = _key_lines(body)
    if shown:
        block = (
            "строки с ИНН: плюс суммы, НМЦК, цены, стоимость, сроки и даты\n"
            + "\n".join(f"- {line}" for line in shown)
        )
        if extra:
            block += f"\nи ещё {extra} важных строк — читай документ инструментом"
        parts.append(block)
    return "\n".join(parts)


def _key_lines(body: str) -> tuple[list[str], int]:
    """Строки с деньгами, сроками и реквизитами: не больше предела, без повторов."""
    shown: list[str] = []
    seen: set[str] = set()
    extra = 0
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line in seen or not _KEY_LINE.search(line):
            continue
        seen.add(line)
        if len(shown) < KEY_LINE_LIMIT:
            # Строка короче предела: обрезка помечена, иначе важная сумма
            # выглядела бы оборванной молча.
            shown.append(line[:DIGEST_LINE_CHARS].rstrip()
                         + ("…" if len(line) > DIGEST_LINE_CHARS else ""))
        else:
            extra += 1
    return shown, extra
