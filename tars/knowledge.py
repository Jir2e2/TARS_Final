"""База знаний: извлечение текста из файлов, поиск FTS5, порции для модели."""

from __future__ import annotations

import csv
import io
import re
import shutil
from pathlib import Path
from typing import Any

from . import config, db, doc97, documents, errors

UNRAR_PATHS = (
    Path(r"C:\Program Files\WinRAR\UnRAR.exe"),
    Path(r"C:\Program Files (x86)\WinRAR\UnRAR.exe"),
)

ENTITY_LABELS = {
    "org": "организация",
    "employee": "сотрудник",
    "tender": "закупка",
}
AGENT_DOC_LIMIT = 5
SEARCH_LIMIT_MAX = 50
# Выжимка побольше: в короткой обрезались ИНН, суммы и сроки.
SNIPPET_MAX_TOKENS = 40
SNIPPET_MAX_CHARS = 300
_WORD = re.compile(r"[\w\-]+", re.UNICODE)
# MIME картинок по расширению файла: раньше распознавание получало всегда png.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
                  ".tif", ".tiff")
IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
# Электронные подписи к документам закупки: человеку не нужны, в базу не идут.
IGNORE_SUFFIXES = (".sig", ".p7s", ".sign")
# Защита от больного атрибута повтора ячеек в ODS: обычные файлы до неё
# никогда не доходят, файл читается целиком.
ODF_REPEAT_SAFE = 16384
# Сколько кадров многостраничного TIFF отдаём Vision за один проход.
TIFF_PAGES = 12
ODF_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
ODF_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def ensure_index() -> None:
    """Создаёт поисковый индекс FTS5, если его ещё нет."""
    db.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts USING fts5("
        "title, body, tokenize='unicode61')"
    )


def _decode(data: bytes) -> str:
    for encoding in ("utf-8", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")


# Какой порог длины текста на странице считаем запасным признаком скана,
# живёт в ocr_text.PAGE_TEXT_MIN: там же решает наличие рисунка.

# Счёт страниц последнего прочитанного PDF: его читает вызывающий код
# сразу после extract_text, без повторного распознавания скана.
LAST_OCR: dict[str, int | str] = {}
# Помета о том, что текст взяли из старого DOC и его стоит перепроверить.
DOC_MARKER = "распознано из DOC, проверьте"


def _pdf(data: bytes) -> str:
    """Текст PDF: текстовый слой, а если страницы требуют модели — чтение."""
    global LAST_OCR

    LAST_OCR = {}
    page_texts: list[str] = []
    reader: Any = None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        page_texts = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - файл может оказаться сканом
        errors.log_error(exc, "текстовый слой PDF")
    from . import ocr_text

    # Какие страницы читает модель, решает тот же классификатор, что и
    # полное чтение: нет текста или есть осмысленный рисунок. Страница с
    # текстом и без рисунков читается локально и модели не стоит.
    if page_texts and not ocr_text._page_classes(
        reader, page_texts, 0, len(page_texts)
    ):
        return "\n".join(page_texts)
    text, note = ocr_text.ocr_pdf_with_note(data)
    pages = len(page_texts) or ocr_text._page_count(data)
    recognized = pages
    if note:
        head = note.split(" ", 3)
        # «распознано N страниц из M»: числа берём из этой же строки,
        # чтобы отчёт называл ровно то, что прочитала программа.
        try:
            recognized = int(head[1])
        except (IndexError, ValueError):
            recognized = 0
    LAST_OCR = {"total": pages, "recognized": max(recognized, 0), "note": note}
    return text


def _docx(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _row_text(values: Any) -> str:
    """Строка таблицы: пустые ячейки не уходят, данные не теряются."""
    cells: list[str] = []
    for item in values or ():
        if item is None:
            continue
        text = str(item).strip()
        if text:
            cells.append(text)
    return "\t".join(cells)


def _table_text(rows: Any, label: str = "") -> str:
    """Все строки таблицы до конца: из контекста убираем только пустоты.

    Пустые ячейки и целые пустые строки отбрасываются, настоящие данные
    читаются полностью. Пометок об обрезке нет, потому что обрезки нет.
    """
    lines: list[str] = []
    for row in rows:
        line = _row_text(row)
        if line:
            lines.append(line)
    return "\n".join(lines)


def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts: list[str] = []
    try:
        for sheet in book.worksheets:
            lines = _table_text(sheet.iter_rows(values_only=True), sheet.title)
            if not lines:
                continue
            if len(book.worksheets) > 1:
                parts.append(f"[Лист: {sheet.title}]\n{lines}")
            else:
                parts.append(lines)
    finally:
        book.close()
    return "\n".join(parts)


def _csv_text(data: bytes) -> str:
    return _table_text(csv.reader(io.StringIO(_decode(data))))


def _pptx_text(data: bytes) -> str:
    from pptx import Presentation

    document = Presentation(io.BytesIO(data))
    parts: list[str] = []
    for slide in document.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    line = "".join(run.text for run in paragraph.runs).strip()
                    if line:
                        parts.append(line)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _xls_text(data: bytes) -> str:
    """Старый Excel (XLS): все листы через xlrd, с пределами по таблицам."""
    import xlrd

    book = xlrd.open_workbook(file_contents=data)
    parts: list[str] = []
    for sheet in book.sheets():
        rows = (sheet.row_values(index) for index in range(sheet.nrows))
        lines = _table_text(rows, sheet.name)
        if not lines:
            continue
        if book.nsheets > 1:
            parts.append(f"[Лист: {sheet.name}]\n{lines}")
        else:
            parts.append(lines)
    return "\n".join(parts)


def _odf_text(data: bytes, table: bool = False) -> str:
    """ODT и ODS: текст из content.xml без дополнительных библиотек.

    ODS собираем по строкам и ячейкам, чтобы таблица не превращалась в
    сплошной поток слов. ODT берём по абзацам и заголовкам.
    """
    import zipfile

    from lxml import etree

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = etree.fromstring(archive.read("content.xml"))
    if table:
        rows: list[list[str]] = []
        for sheet in root.iter(f"{ODF_TABLE}table"):
            for row in sheet.iter(f"{ODF_TABLE}table-row"):
                cells: list[str] = []
                for cell in row:
                    if cell.tag not in (f"{ODF_TABLE}table-cell",
                                        f"{ODF_TABLE}covered-table-cell"):
                        continue
                    value = " ".join("".join(cell.itertext()).split())
                    repeat = cell.get(f"{ODF_TABLE}number-columns-repeated", "1")
                    try:
                        times = max(1, min(int(str(repeat)), ODF_REPEAT_SAFE))
                    except (TypeError, ValueError):
                        times = 1
                    cells.extend([value] * times)
                while cells and not cells[-1]:
                    cells.pop()
                if any(cells):
                    rows.append(cells)
        return _table_text(rows)
    lines: list[str] = []
    for node in root.iter():
        if node.tag not in (f"{ODF_TEXT}p", f"{ODF_TEXT}h"):
            continue
        line = " ".join("".join(node.itertext()).split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def _ods_text(data: bytes) -> str:
    """ODS: таблица из content.xml, по строкам и ячейкам."""
    return _odf_text(data, table=True)


def _oriented_jpeg(data: Any) -> bytes:
    """EXIF-поворот картинки перед OCR: сканер часто кладёт страницу боком.

    Принимает байты файла или уже открытый кадр многостраничного TIFF.
    """
    from PIL import Image, ImageOps

    def encoded(image: Any) -> bytes:
        oriented = ImageOps.exif_transpose(image)
        buffer = io.BytesIO()
        oriented.convert("RGB").save(buffer, format="JPEG", quality=90)
        return buffer.getvalue()

    if isinstance(data, (bytes, bytearray)):
        with Image.open(io.BytesIO(data)) as image:
            return encoded(image)
    return encoded(data)


def _tiff_text(data: bytes) -> str:
    """Многостраничный TIFF: каждый кадр поворачиваем и читаем Vision."""
    from PIL import Image, ImageSequence

    from . import ocr_text

    parts: list[str] = []
    with Image.open(io.BytesIO(data)) as image:
        for index, frame in enumerate(ImageSequence.Iterator(image)):
            if index >= TIFF_PAGES:
                break
            try:
                payload = _oriented_jpeg(frame)
            except Exception as exc:  # noqa: BLE001 - кадр может быть битым
                errors.log_error(exc, f"кадр TIFF {index + 1}")
                continue
            text = ocr_text.ocr_image(payload, "image/jpeg").strip()
            if text:
                parts.append(text)
    return "\n".join(parts)


def _image_mime(path: str | Path) -> str:
    """MIME картинки по расширению файла: jpg, webp, gif и bmp тоже читаем."""
    return IMAGE_MIME_BY_SUFFIX.get(Path(path).suffix.lower(), "image/jpeg")


def _image_ocr(data: bytes, path: str | Path = "") -> str:
    """Картинка документа: поправляем поворот и читаем через Vision-модель."""
    from . import ocr_text

    suffix = Path(path).suffix.lower()
    if suffix in (".tif", ".tiff"):
        return _tiff_text(data)
    try:
        payload = _oriented_jpeg(data)
    except Exception as exc:  # noqa: BLE001 - битая картинка уходит как есть
        errors.log_error(exc, "поворот картинки")
        payload = data
        mime = _image_mime(path)
    else:
        mime = "image/jpeg"
    return ocr_text.ocr_image(payload, mime)


def _rtf_text(data: bytes) -> str:
    """RTF: разметка убираем, коды \\'xx раскрываем по кодировке cp1251."""
    text = re.sub(
        r"\\'([0-9a-fA-F]{2})",
        lambda m: bytes([int(m.group(1), 16)]).decode("cp1251", "replace"),
        _decode(data),
    )
    text = re.sub(r"\\par\b", "\n", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _markup_text(data: bytes) -> str:
    """XML и HTML: теги убираем, текст остаётся. Кодировку определяем сами:
    без объявления lxml читает байты как Latin-1 и портит кириллицу."""
    from lxml import html as lxml_html

    for encoding in ("utf-8", "cp1251"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", "replace")
    text = re.sub(r"<\?xml[^>]*\?>", "", text, count=1)
    root = lxml_html.fromstring(text)
    lines = [" ".join(line.split()) for line in root.text_content().splitlines()]
    return "\n".join(line for line in lines if line)


def _printable_runs(text: str, minimum: int = 40) -> list[str]:
    """Слова и строки подряд: из двоичного документа вытаскиваем читаемое."""
    runs = []
    for match in re.finditer(r"[^\x00-\x08\x0b-\x1f\x7f]{%d,}" % minimum, text):
        chunk = " ".join(match.group(0).split())
        if len(chunk) >= minimum:
            runs.append(chunk)
    return runs


def _doc_text(data: bytes) -> str:
    """Старый Word: читаем OLE-контейнер по таблице кусков.
    Пробуем по порядку: DOCX с чужим расширением, DOC бинарный (OLE),
    RTF с чужим расширением, печатные строки из двоичного потока. Что не
    нашли — то уйдёт в «не удалось прочитать» с причиной от doc97."""
    try:
        return _docx(data)
    except Exception:  # noqa: BLE001 - это не архив Word из Office
        pass
    ole_error: errors.TarsError | None = None
    try:
        return doc97.read(data)
    except errors.TarsError as exc:
        # Не контейнер OLE: это может быть текст или чужой формат с
        # расширением .doc, для него работают прежние способы.
        ole_error = exc
    except Exception as exc:  # noqa: BLE001 - OLE бывает битым
        errors.log_error(exc, "двоичный DOC")
    try:
        text = _decode(data)
    except Exception:  # noqa: BLE001 - двоичный файл не декодируется
        text = ""
    if text.lstrip().startswith("{\\rtf"):
        return _rtf_text(data)
    best: list[str] = []
    for encoding in ("utf-16-le", "cp1251"):
        decoded = data.decode(encoding, errors="ignore")
        runs = _printable_runs(decoded)
        score = sum(len(run) for run in runs)
        if runs and score > sum(len(run) for run in best):
            best = runs
    if best:
        return "\n".join(best)
    # Ни один способ не дал текста: причина отказа должна быть точной.
    if ole_error is not None:
        raise ole_error
    return "\n".join(best)


def _sobx_text(data: bytes) -> str:
    """Читает смету в формате .sobx: это архив с таблицами JSON.

    Внутри лежат таблицы сметной программы: Fields и Data. Схему не
    разбираем, а собираем строки с текстом (наименования работ и
    материалов, единицы, примечания), чтобы они находились поиском
    по базе знаний. Кодировка таблиц бывает utf-8 или cp1251."""
    import json
    import zipfile

    parts: list[str] = []
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise errors.TarsError(
            "Файл сметы не открывается: внутри не архив.",
            step="чтение файла") from exc

    def load(raw: bytes) -> Any:
        """Разбирает JSON: подходит utf-8, иначе cp1251."""
        for encoding in ("utf-8", "cp1251"):
            try:
                return json.loads(raw.decode(encoding))
            except (UnicodeDecodeError, ValueError):
                continue
        return None

    with archive:
        for name in archive.namelist():
            if not name.lower().endswith(".json"):
                continue
            table = load(archive.read(name))
            rows = table.get("Data") if isinstance(table, dict) else None
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, list):
                    continue
                words = [str(value).strip() for value in row
                         if isinstance(value, str) and value.strip()]
                # Служебные значения: идентификаторы и суммы в шестнадцатеричном
                # виде ($4142...). Они не несут смысла для поиска.
                words = [word for word in words
                         if not word.startswith("$") and len(word) > 1]
                if words:
                    parts.append(" ".join(words))
    return "\n".join(parts)


def extract_text(path: str | Path) -> str:
    """Достаёт текст из PDF, DOCX, XLSX, TXT или CSV по расширению файла."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix in IGNORE_SUFFIXES:
        raise errors.TarsError(
            f"«{target.name}» — электронная подпись, а не документ. "
            "Её содержимое в базу знаний не идёт.", step="база знаний"
        )
    readers = {
        ".pdf": _pdf,
        ".docx": _docx,
        ".xlsx": _xlsx,
        ".txt": _decode,
        ".csv": _csv_text,
        ".pptx": _pptx_text,
        # Навыки приходят ссылками на SKILL.md, Markdown читается как текст.
        ".md": _decode,
        ".markdown": _decode,
        ".xls": _xls_text,
        ".png": _image_ocr,
        ".jpg": _image_ocr,
        ".jpeg": _image_ocr,
        ".webp": _image_ocr,
        ".gif": _image_ocr,
        ".bmp": _image_ocr,
        ".tif": _image_ocr,
        ".tiff": _image_ocr,
        ".rtf": _rtf_text,
        ".xml": _markup_text,
        ".html": _markup_text,
        ".htm": _markup_text,
        ".odt": _odf_text,
        ".ods": _ods_text,
        ".doc": _doc_text,
        # Смета из сметной программы: архив с таблицами внутри.
        ".sobx": _sobx_text,
    }
    reader = readers.get(suffix)
    if suffix in IMAGE_SUFFIXES:
        # Картинки: MIME берём по расширению файла, а не всегда image/png.
        text = (_image_ocr(target.read_bytes(), target) or "").strip()
    elif reader is None:
        raise errors.TarsError(
            "Такой формат не читаю. Подойдут PDF, DOCX, XLSX, XLS, ODT, ODS, "
            "DOC, RTF, TXT, CSV, MD, PPTX, XML, HTML и картинки, в том числе "
            "TIFF; PDF, в том числе сканы. Сохраните файл в одном из этих "
            "форматов и загрузите снова.",
            step="база знаний",
        )
    else:
        text = (reader(target.read_bytes()) or "").strip()
    if not text:
        raise errors.TarsError(
            "В файле не нашёлся текст. Если это скан, распознайте его через "
            "распознавание изображений.",
            step="база знаний",
        )
    return text


def _index(title: str, body: str, entity_type: str, entity_id: Any, file_path: str, mime: str) -> int:
    item_id = db.execute(
        "INSERT INTO kb_items (title, text, entity_type, entity_id, file_path, mime) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (title, body, entity_type, entity_id or None, file_path, mime),
    )
    db.execute(
        "INSERT INTO kb_fts (rowid, title, body) VALUES (?, ?, ?)",
        (item_id, title, body),
    )
    return item_id


def add_file(
    filename: str,
    data: bytes,
    entity_type: str = "",
    entity_id: Any = None,
    title: str = "",
) -> dict[str, Any]:
    """Сохраняет загруженный документ, достаёт текст и добавляет в индекс."""
    _entity_type(entity_type)
    if not data:
        raise errors.TarsError("Файл пустой.", step="база знаний")
    path = documents.save_upload(config.DATA_DIR / "kb", filename, data)
    try:
        text = extract_text(path)
    except errors.TarsError:
        raise
    except Exception as exc:  # noqa: BLE001 - файл может быть повреждён
        raise errors.TarsError(
            f"Не удалось прочитать файл {Path(filename).name}. "
            "Проверьте, что он не повреждён, и загрузите снова.",
            step="база знаний",
        ) from exc
    marker = DOC_MARKER if path.suffix.lower() == ".doc" else ""
    if marker:
        # DOC читаем по бинарным кускам: вёрстка в нём печатная, поэтому
        # текст помечаем как требующий проверки.
        text = marker + "\n" + text
    item_id = _index(
        title.strip() or path.stem, text, entity_type, entity_id, str(path), ""
    )
    return {
        "id": item_id,
        "title": title.strip() or path.stem,
        "file_path": str(path),
        "chars": len(text) - (len(marker) + 1 if marker else 0),
        "ocr": dict(LAST_OCR),
    }


ARCHIVE_SUFFIXES = (".zip", ".rar", ".7z")
# Предел вложенности: обычные архивы закупок имеют два-три уровня, 12
# оставляет большой запас и при этом останавливает цепочку бомб.
MAX_ARCHIVE_DEPTH = 12


def _expand_archives(paths: list[str], folder: Path,
                     password: str = "") -> tuple[list[str], list[str]]:
    """Вложенные архивы любой глубины: zip в zip, rar в zip и так далее.

    Каждый архив распаковывается в свою папку, потом внутри неё ищем
    архивы следующего уровня. Защиты от бомб и битых файлов работают на
    каждом уровне. Возвращает все найденные файлы и имена архивов,
    которые распаковать не удалось.
    """
    from .builders import zip_builder

    extra: list[str] = []
    blocked: list[str] = []
    counter = {"n": 0}

    def walk(items: list[str], target: Path, depth: int) -> None:
        for path in items:
            source = Path(path)
            suffix = source.suffix.lower()
            if suffix not in ARCHIVE_SUFFIXES:
                continue
            if depth >= MAX_ARCHIVE_DEPTH:
                errors.log_error(
                    f"вложенный архив {source.name}: глубина больше "
                    f"{MAX_ARCHIVE_DEPTH}", "распаковка"
                )
                blocked.append(source.name)
                continue
            counter["n"] += 1
            place = target / f"_часть {counter['n']} {source.stem}"[:90]
            try:
                if suffix == ".zip":
                    files = zip_builder.extract(
                        source.read_bytes(), place, source.name,
                        password=password
                    )["files"]
                elif suffix == ".7z":
                    files = _extract_7z(source, place, password=password)
                else:
                    files = _extract_rar(source, place, password=password)
            except errors.TarsError as exc:
                errors.log_error(exc, f"вложенный архив {source.name}")
                blocked.append(source.name)
                continue
            extra.extend(files)
            # Следующий уровень ищем среди только что распакованных файлов.
            walk(files, place, depth + 1)

    walk(paths, folder, 0)
    return extra, blocked


def _extract_7z(path: str | Path, target: Path,
                password: str = "") -> list[str]:
    """Распаковывает .7z библиотекой py7zr."""
    import py7zr

    source = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    options = {"password": password} if password else {}
    with py7zr.SevenZipFile(str(source), mode="r", **options) as archive:
        for name in archive.getnames():
            if name.startswith("/") or ".." in Path(name).parts:
                raise errors.TarsError(
                    f"В архиве {source.name} есть файл с опасным именем.",
                    step="распаковка", reason="corrupt")
        archive.extractall(path=str(target))
    return [str(item) for item in target.rglob("*") if item.is_file()]


def _unrar_tool() -> str:
    """Путь к UnRAR.exe: стандартные папки WinRAR, затем PATH."""
    for candidate in UNRAR_PATHS:
        if candidate.exists():
            return str(candidate)
    found = shutil.which("unrar") or shutil.which("UnRAR")
    if not found:
        raise errors.TarsError(
            "На компьютере нет программы для архивов .rar. Распакуйте архив "
            "вручную (WinRAR или 7-Zip) и пришлите файлы по одному.",
            step="распаковка", reason="rar-tool")
    return found


def _extract_rar(path: str | Path, target: Path,
                 password: str = "") -> list[str]:
    """Распаковывает .rar через UnRAR.exe от WinRAR."""
    import subprocess

    source = Path(path)
    tool = _unrar_tool()
    target.mkdir(parents=True, exist_ok=True)
    folder_arg = str(target) + "\\"
    command = [tool, "x", "-o+", "-y", "-idq"]
    if password:
        command.append(f"-p{password}")
    command += [str(source), folder_arg]
    try:
        done = subprocess.run(
            command, capture_output=True, timeout=900, check=False)
    except subprocess.TimeoutExpired as exc:
        raise errors.TarsError(
            f"Архив {source.name} распаковывается слишком долго.",
            step="распаковка") from exc
    if done.returncode != 0:
        detail = (done.stderr or b"").decode("utf-8", "ignore").strip()
        raise errors.TarsError(
            f"Архив {source.name} не распаковался"
            + (f": {detail[:120]}" if detail else ".")
            + " Возможно, он с паролем или повреждён.",
            step="распаковка", reason="corrupt")
    return [str(item) for item in target.rglob("*") if item.is_file()]


def tender_name(number: str, name: str) -> str:
    """Имя документа с номером закупки: «№7721 ТЗ».

    В архивах двух закупок файлы часто называются одинаково («ТЗ.docx»).
    Без номера закупки в имени документы разных закупок сливаются в одном
    списке, и поиск отдаёт чужое. Нет номера — имя остаётся как есть.
    """
    number = str(number or "").strip()
    name = str(name or "").strip()
    if not number or not name:
        return name
    if name.startswith(f"№{number} "):
        return name
    return f"№{number} {name}"


def add_tender_files(number: str, title: str,
                     data: bytes,
                     password: str = "") -> tuple[list[str], list[str], dict[str, Any]]:
    """Распаковывает архив закупки в базу знаний. Защита от бомб и битых файлов.

    password — пароль из письма: с ним читается защищённый архив. Имена
    файлов в базе знаний несут номер закупки (см. tender_name): «ТЗ.docx»
    из двух закупок не должны сливаться в один документ."""
    from .builders import zip_builder

    folder = config.DATA_DIR / "kb" / documents.clean_name(
        f"tender_{number}_{title[:20] or 'z'}"
    )
    result = zip_builder.extract(data, folder, f"{number}.zip", password=password)
    inner, blocked = _expand_archives(result["files"], folder, password=password)
    files = sorted(set(result["files"]) | set(inner))
    # Архивы-вложения остаются файлами: если распаковать не удалось,
    # имя попадает в blocked и пользователь увидит причину.
    # Архивы и электронные подписи в базу знаний не идут: подписи — мусор
    # для модели, архивы уже распакованы на предыдущих шагах.
    ignored = ARCHIVE_SUFFIXES + IGNORE_SUFFIXES
    plain_files = [path for path in files
                   if Path(path).suffix.lower() not in ignored]
    added: list[str] = []
    failed: list[str] = []
    reasons: dict[str, str] = {}
    entity_id = int(number) if str(number).isdigit() else None
    for path in plain_files:
        try:
            item = add_file(Path(path).name, Path(path).read_bytes(),
                            "tender", entity_id,
                            tender_name(number, Path(path).stem))
            added.append(tender_name(number, item["title"]))
        except Exception as exc:  # noqa: BLE001 - файл может быть битым
            name = tender_name(number, Path(path).name)
            failed.append(name)
            reasons[name] = (exc.message if isinstance(exc, errors.TarsError)
                            else f"{type(exc).__name__}: {exc}")
            errors.log_error(exc, f"документ закупки {number}: {name}")
    archives = [path for path in files if Path(path).suffix.lower() == ".zip"]
    return added, failed, {**result, "files": plain_files,
                           "count": len(plain_files),
                           "archives": len(archives), "blocked": blocked,
                           "ignored": len(files) - len(plain_files),
                           "reasons": reasons, "folder": str(folder)}


def add_text(
    title: str, text: str, entity_type: str = "", entity_id: Any = None
) -> dict[str, Any]:
    """Добавляет в базу знаний текст без файла."""
    _entity_type(entity_type)
    body = (text or "").strip()
    if not body:
        raise errors.TarsError("Текст пустой.", step="база знаний")
    name = documents.clean_name(title.strip() or "заметка") + ".txt"
    path = documents.unique_path(config.DATA_DIR / "kb", name)
    path.write_text(body, encoding="utf-8")
    item_id = _index(title.strip() or path.stem, body, entity_type, entity_id, str(path), "text/plain")
    return {"id": item_id, "title": title.strip() or path.stem, "file_path": str(path), "chars": len(body)}


def tender_numbers(text: str) -> set[str]:
    """Длинные номера закупок из текста: 8 и больше цифр подряд."""
    return set(re.findall(r"\d{8,19}", str(text or "")))


def _same_tender_only(rows: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Чужие закупки из поиска убираем: в кадре только названный номер.

    Документы других тендеров с похожими словами («кондиционеры»)
    модель принимала за документы текущей закупки. Не тендерные
    документы (org, employee, без привязки) остаются как были.
    """
    numbers = tender_numbers(query)
    if not numbers:
        return rows
    return [
        row for row in rows
        if (row.get("entity_type") or "") != "tender"
        or str(row.get("entity_id") or "") in numbers
    ]


def search(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Ищет по коротким словам с приставками: «каб» находит «кабель»."""
    words = _WORD.findall(query or "")
    if not words:
        return []
    match = " ".join(f'"{word}"*' for word in words)
    rows = db.fetch_all(
        "SELECT kb_items.id, kb_items.title, kb_items.entity_type, "
        "kb_items.entity_id, kb_items.file_path, "
        "snippet(kb_fts, 1, '[', ']', '…', ?) AS snippet "
        "FROM kb_fts JOIN kb_items ON kb_items.id = kb_fts.rowid "
        "WHERE kb_fts MATCH ? ORDER BY rank LIMIT ?",
        (SNIPPET_MAX_TOKENS, match, max(1, min(int(limit), SEARCH_LIMIT_MAX))),
    )
    for row in rows:
        row["snippet"] = _trim_snippet(str(row.get("snippet") or ""))
        row["entity_label"] = ENTITY_LABELS.get(row.get("entity_type") or "", "без привязки")
    return _same_tender_only(rows, query)


def _trim_snippet(snippet: str) -> str:
    """Обрезает выжимку до 300 символов: модель видит числа и ИНН целиком."""
    if len(snippet) <= SNIPPET_MAX_CHARS:
        return snippet
    cut = snippet[:SNIPPET_MAX_CHARS]
    space = cut.rfind(" ")
    if space > SNIPPET_MAX_CHARS // 2:
        cut = cut[:space]
    return cut.rstrip() + "…"


def _entity_type(value: str) -> str:
    text = (value or "").strip().lower()
    if text and text not in ENTITY_LABELS:
        raise errors.TarsError(
            "Привязка только «org» (организация), «employee» (сотрудник) "
            "или «tender» (закупка).",
            step="база знаний",
        )
    return text


def search_text(query: str, limit: int = 10) -> str:
    """Формирует ответ для агента: короткие выжимки найденного."""
    rows = search(query, limit)
    if not rows:
        return f"По запросу «{query}» ничего не нашлось."
    lines = [f"Нашлось документов: {len(rows)}"]
    for row in rows:
        lines.append(
            f"- №{row['id']} {row['title']} ({row['entity_label']}): {row['snippet']}"
        )
    return "\n".join(lines)


def tool_search(args: dict[str, Any]) -> str:
    query = str((args or {}).get("query") or "")
    limit = int((args or {}).get("limit") or AGENT_DOC_LIMIT)
    return search_text(query, limit)


def tool_add_doc(args: dict[str, Any]) -> str:
    args = args or {}
    path = str(args.get("path") or "").strip()
    title = str(args.get("title") or "").strip()
    entity_type = str(args.get("entity_type") or "")
    entity_id = args.get("entity_id")
    if path:
        item = add_file(Path(path).name, documents.read_bytes(path), entity_type, entity_id, title)
    elif args.get("text"):
        item = add_text(title or "Заметка", str(args["text"]), entity_type, entity_id)
    else:
        raise errors.TarsError(
            "Укажите путь к файлу или текст заметки.", step="база знаний"
        )
    return (
        f"Документ «{item['title']}» добавлен в базу знаний (№{item['id']}, "
        f"{item['chars']} знаков). Найти его можно поиском."
    )


def read_document(item_id: int) -> str:
    """Полный текст документа из базы знаний: без обрезок поиска."""
    row = db.fetch_one("SELECT title, text FROM kb_items WHERE id = ?", (int(item_id),))
    if row is None:
        raise errors.TarsError(
            "Документа с таким номером в базе знаний нет.", step="база знаний"
        )
    body = str(row.get("text") or "")
    if not body:
        raise errors.TarsError("Документ пустой.", step="база знаний")
    return f"Документ №{item_id} «{row.get('title') or ''}»\n{body}"


def tool_read(args: dict[str, Any]) -> str:
    args = args or {}
    raw = args.get("id") or args.get("item_id") or args.get("number") or 0
    item_id = int(str(raw).strip() or 0)
    if not item_id:
        raise errors.TarsError(
            "Укажите номер документа из results поиска.", step="база знаний"
        )
    return read_document(item_id)


def _file_inside(value: str) -> Path | None:
    """Разрешает путь внутри папки Data. Вне Data — отказ."""
    from . import config

    root = config.DATA_DIR.resolve()
    candidate = (root / value).resolve()
    if candidate != root and root in candidate.parents:
        return candidate
    return None


def _int_arg(args: dict[str, Any], key: str) -> int:
    """Числовой аргумент инструмента: нечисловой мусор даёт ноль."""
    try:
        return int(str((args or {}).get(key) or 0))
    except (TypeError, ValueError):
        return 0


def _kb_text_for_file(candidate: Path) -> str:
    """Текст этого же файла из базы знаний: имя и размер совпали, копия цела."""
    try:
        rows = db.fetch_all(
            "SELECT file_path, text FROM kb_items WHERE title = ? ORDER BY id DESC LIMIT 5",
            (candidate.stem,),
        )
        size = candidate.stat().st_size
    except Exception:  # noqa: BLE001 - кэш необязателен, дальше обычный путь
        return ""
    for row in rows:
        saved = Path(str(row.get("file_path") or ""))
        try:
            same = saved.exists() and saved.stat().st_size == size
        except Exception:  # noqa: BLE001
            same = False
        if same and str(row.get("text") or "").strip():
            return str(row["text"])
    return ""


def read_file_text(path_value: str, offset: int = 0, limit: int = 0) -> str:
    """Текст файла с диска: PDF, DOCX, XLSX, TXT, CSV. Без offset и limit
    отдаёт файл целиком, с ними — порцию символов и подсказку, где
    продолжать."""
    raw = str(path_value or "").strip().strip('"')
    if not raw:
        raise errors.TarsError("Укажите путь к файлу.", step="база знаний")
    candidate = Path(raw)
    if not candidate.exists():
        inside = _file_inside(raw)
        if inside is not None:
            candidate = inside
    if not candidate.exists():
        raise errors.TarsError(
            f"Файл «{candidate.name}» не найден на диске.", step="база знаний"
        )
    # Скан уже распознан при добавлении в базу: повторный extract_text
    # запускал полное распознавание на каждую порцию чтения.
    body = _kb_text_for_file(candidate) or extract_text(candidate)
    if offset > 0 or limit > 0:
        start = max(0, offset)
        end = len(body)
        if limit > 0:
            end = min(len(body), start + limit)
        piece = body[start:end]
        head = f"Файл «{candidate.name}»: символы {start}-{end} из {len(body)}"
        if end < len(body):
            head += f", продолжай с offset {end}"
        return f"{head}\n{piece}"
    return f"Файл «{candidate.name}»\n{body}"


def tool_read_file(args: dict[str, Any]) -> str:
    args = args or {}
    return read_file_text(
        str(args.get("path") or args.get("file") or ""),
        _int_arg(args, "offset"),
        _int_arg(args, "limit"),
    )


TOOLS = (
    {
        "name": "doc_read_file",
        "description": (
            "Читает присланный файл с диска целиком или порцией: offset и "
            "limit заданы в символах. Большой файл читай порциями и продолжай "
            "со следующего offset (PDF, DOCX, XLSX, TXT, CSV). Путь берите из "
            "пометки о вложении в чате. Читает без обрезки. Нужен, когда "
            "недостаточно выжимки из базы знаний."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Путь к файлу из пометки о вложении"},
                "offset": {"type": "integer",
                           "description": "С какого символа читать (0 — начало)"},
                "limit": {"type": "integer",
                          "description": "Сколько символов прочитать"},
            },
            "required": ["path"],
        },
        "full_output": True,
        "handler": tool_read_file,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "kb_read",
        "description": (
            "Читает документ из базы знаний целиком, без обрезки, по номеру из "
            "knowledge_search. Нужен, когда поисковой выжимки мало: таблицы, "
            "ТЗ, приложения закупок."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "integer",
                       "description": "Номер документа из результатов поиска"},
            },
            "required": ["id"],
        },
        "full_output": True,
        "handler": tool_read,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "knowledge_search",
        "description": (
            "Ищет документы в базе знаний по коротким словам. "
            "Возвращает названия и краткие выжимки."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Слова для поиска"},
                "limit": {"type": "integer", "description": "Сколько документов вернуть"},
            },
            "required": ["query"],
        },
        "handler": tool_search,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "knowledge_add_doc",
        "description": (
            "Добавляет документ в базу знаний: путь к файлу (PDF, DOCX, XLSX, "
            "TXT, CSV) или текст. Привязка: org, employee, tender."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к файлу"},
                "text": {"type": "string", "description": "Текст заметки"},
                "title": {"type": "string", "description": "Название документа"},
                "entity_type": {"type": "string", "description": "org, employee или tender"},
                "entity_id": {"type": "integer", "description": "Номер сотрудника или закупки"},
            },
        },
        "handler": tool_add_doc,
        "dangerous": False,
        "read_only": False,
    },
)