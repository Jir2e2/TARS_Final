"""Печать и подпись: загрузка любой картинки, хранение и превью."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from . import config, db, documents, errors

# Печать по скриншоту с меткой: инструмент и тексты для чата.
SCREEN_PROMPT = (
    "На скриншоте помечено место в документе. Перепиши дословно фрагмент "
    "документа, который виден рядом с меткой: от одной до трёх строк. "
    "Не переводи, не сокращай, не переформулируй. Если текста рядом с "
    "меткой нет, верни пустую строку."
)
# Сколько символов фрагмента берём со скриншота: дальше искать нечего.
SCREEN_MAX_CHARS = 400
ASK_ANCHOR = (
    "Не могу поставить печать по скриншоту: {reason} Напишите, у какого "
    "якоря ставить: название абзаца, строка документа или его номер. "
    "Без якоря печать не ставлю: угаданное место в документе — это ошибка."
)
STAMP_WIDTH_MM = 45
PLACED_STAMP = "печать поставлена у якоря {anchor}"
STAMP_MISSING = (
    "Печать или подпись не загружены. Загрузите файл в «Настройки → Печать "
    "и подпись» или пришлите его в чат: «вот файл с печатью»."
)
STAMP_KINDS = ("stamp", "signature", "both")

KIND_BY_TITLE = {
    "печать": "stamp",
    "штамп": "stamp",
    "stamp": "stamp",
    "подпись": "signature",
    "signature": "signature",
    "вместе": "both",
    "печать и подпись": "both",
    "печать и подпись вместе": "both",
    "печать с подписью": "both",
    "both": "both",
}
KINDS = ("stamp", "signature", "both")
LABELS = {
    "stamp": "Печать",
    "signature": "Подпись",
    "both": "Печать и подпись вместе",
}
DONE_MESSAGES = {
    "stamp": "Печать загружена.",
    "signature": "Подпись загружена.",
    "both": "Печать и подпись вместе загружены.",
}
THEMES = {"light": (255, 255, 255), "dark": (31, 41, 55)}
PREVIEW_SIZE = (360, 180)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
STEP = "печать и подпись"
FORMATS = ("PNG", "JPG", "WEBP", "BMP", "PDF", "DOCX")
FORMAT_HINT = "Подходят PNG, JPG, WEBP, BMP, PDF (первая страница) или DOCX с картинкой."
KIND_HINT = "Укажите, что загружаете: печать, подпись или печать с подписью вместе."
WHITE_LIMIT = 245
TRIM_PADDING = 4
MAX_EDGE = 2400
PDF_SCALE = 200 / 72

_MAGIC_FORMATS = (
    (PNG_MAGIC, "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"%PDF", "pdf"),
    (b"BM", "bmp"),
)
_EXTENSIONS = {
    "png": "png",
    "jpg": "jpg",
    "jpeg": "jpg",
    "webp": "webp",
    "bmp": "bmp",
    "pdf": "pdf",
    "docx": "docx",
}


def _docx_has_image(data: bytes) -> bool:
    """True, если внутри DOCX лежит хоть одна картинка в word/media."""
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [name for name in archive.namelist()
                     if name.startswith("word/media/")]
            return bool(names)
    except Exception:  # noqa: BLE001 - не архив: это не DOCX
        return False


def _kind(value: str) -> str:
    text = (value or "").strip().lower()
    kind = KIND_BY_TITLE.get(text)
    if kind is None:
        raise errors.TarsError(KIND_HINT, step=STEP)
    return kind


def _image(data: bytes):
    from PIL import Image

    return Image.open(io.BytesIO(data))


def _check_png(data: bytes, filename: str) -> None:
    """Проверяет, что файл читается как картинка PNG."""
    if not data.startswith(PNG_MAGIC):
        raise errors.TarsError(
            f"Файл {filename} не PNG. Загрузите картинку в формате PNG.", step=STEP
        )
    try:
        image = _image(data)
        image.load()
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        raise errors.TarsError(
            f"Не удалось прочитать файл {filename} как картинку.", step=STEP
        ) from exc


def _format_of(data: bytes, filename: str) -> str | None:
    """Формат файла по первым байтам, а если они не о чем не говорят, по расширению."""
    for magic, name in _MAGIC_FORMATS:
        if data.startswith(magic):
            return name
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:2] == b"PK" and _docx_has_image(data):
        return "docx"
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    return _EXTENSIONS.get(suffix)


def _white_mask(image):
    """Где на картинке чистое место бумаги: белые точки возвращают 0."""
    from PIL import ImageChops

    channels = image.convert("RGB").split()[:3]
    ink = [channel.point(lambda value: 255 if value < WHITE_LIMIT else 0)
           for channel in channels]
    return ImageChops.darker(ImageChops.darker(ink[0], ink[1]), ink[2])


def _to_rgba(image):
    """Картинка с прозрачным фоном: белое место бумаги убираем сами."""
    from PIL import ImageChops

    paper = _white_mask(image)
    result = image.convert("RGBA")
    if result.getchannel("A").getextrema()[0] < 255:
        result.putalpha(ImageChops.darker(result.getchannel("A"), paper))
    else:
        result.putalpha(paper)
    return result


def _trim(image):
    """Обрезает прозрачные поля, чтобы печать стояла ровно."""
    box = image.getchannel("A").getbbox()
    if not box:
        return image
    left = max(0, box[0] - TRIM_PADDING)
    top = max(0, box[1] - TRIM_PADDING)
    right = min(image.width, box[2] + TRIM_PADDING)
    bottom = min(image.height, box[3] + TRIM_PADDING)
    return image.crop((left, top, right, bottom))


def _limit(image):
    """Уменьшает большой скан: иначе документ становится тяжёлым."""
    from PIL import Image

    longest = max(image.size)
    if longest <= MAX_EDGE:
        return image
    ratio = MAX_EDGE / longest
    size = (
        max(1, round(image.width * ratio)),
        max(1, round(image.height * ratio)),
    )
    return image.resize(size, Image.Resampling.LANCZOS)


def _open_image(data: bytes, filename: str):
    try:
        image = _image(data)
        image.load()
        return image
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        raise errors.TarsError(
            f"Не удалось прочитать файл {filename} как картинку.", step=STEP
        ) from exc


def _pdf_image(data: bytes, filename: str):
    """Первая страница PDF картинкой: печать часто приходит сканом в PDF."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(io.BytesIO(data))
        if len(document) < 1:
            raise errors.TarsError(
                f"В файле {filename} нет страниц. Загрузите файл с печатью или подписью.",
                step=STEP,
            )
        return document[0].render(scale=PDF_SCALE).to_pil()
    except errors.TarsError:
        raise
    except Exception as exc:  # noqa: BLE001 - PDF может быть битым
        raise errors.TarsError(
            f"Не удалось прочитать файл {filename} как PDF. "
            f"{FORMAT_HINT}",
            step=STEP,
        ) from exc


def _docx_image(data: bytes, filename: str):
    """Картинка из DOCX: берёт самую большую картинку из word/media."""
    import zipfile

    from PIL import Image

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            media = sorted(
                (item for item in archive.infolist()
                 if item.filename.startswith("word/media/")),
                key=lambda item: item.file_size,
                reverse=True,
            )
            for item in media:
                blob = archive.read(item)
                if _format_of(blob, item.filename) in ("png", "jpg", "webp", "bmp"):
                    loaded = Image.open(io.BytesIO(blob))
                    loaded.load()
                    return loaded
    except Exception as exc:  # noqa: BLE001 - архив может быть битым
        raise errors.TarsError(
            f"Не получилось прочитать файл {filename} как DOCX. {FORMAT_HINT}",
            step=STEP,
        ) from exc
    raise errors.TarsError(
        f"В файле {filename} не нашлась картинка с печатью. "
        "Сохраните печать отдельной картинкой (PNG или JPG) "
        "или пришлите PDF-скан.", step=STEP)


def _deskew(image):
    """Выравнивает наклон: при верном угле чернила складываются в полосы."""
    from PIL import Image, ImageChops

    rgba = image.convert("RGBA")
    dark = _white_mask(rgba)
    alpha = rgba.getchannel("A").point(lambda value: 255 if value > 12 else 0)
    mask = ImageChops.darker(dark, alpha)
    if mask.getbbox() is None:
        return image

    def score(angle):
        rotated = mask.rotate(angle, resample=Image.BILINEAR, expand=False)
        box = rotated.getbbox()
        if not box:
            return 0
        cropped = rotated.crop(box)
        rows = cropped.resize((1, cropped.height), Image.BILINEAR)
        return sum(value * value for value in rows.getdata())

    best_angle = 0.0
    best = score(0.0)
    angle = -15.0
    while angle <= 15.0:
        value = score(angle)
        if value > best:
            best = value
            best_angle = angle
        angle += 1.0
    fine = best_angle
    top = score(fine)
    angle = best_angle - 1.0
    while angle <= best_angle + 1.0:
        value = score(angle)
        if value > top:
            top = value
            fine = angle
        angle += 0.25
    if abs(fine) < 1.0:
        return image
    return image.rotate(fine, resample=Image.BICUBIC, expand=False)


def _normalize(data: bytes, filename: str) -> bytes:
    """Готовит PNG с прозрачным фоном: любой формат сводит к одному виду."""
    source = _format_of(data, filename)
    if source is None:
        raise errors.TarsError(f"Файл {filename} не подходит. {FORMAT_HINT}", step=STEP)
    if source == "png":
        _check_png(data, filename)
    if source == "pdf":
        image = _pdf_image(data, filename)
    elif source == "docx":
        image = _docx_image(data, filename)
    else:
        image = _open_image(data, filename)
    result = _limit(_trim(_deskew(_to_rgba(image))))
    if result.getchannel("A").getbbox() is None:
        raise errors.TarsError(
            f"В файле {filename} не осталось ничего, кроме белого фона. "
            "Похоже, это не печать и не подпись.", step=STEP)
    buffer = io.BytesIO()
    result.save(buffer, format="PNG")
    return buffer.getvalue()


def save(kind_value: str, filename: str, data: bytes) -> dict[str, Any]:
    """Сохраняет файл печати или подписи взамен прежнего."""
    kind = _kind(kind_value)
    documents.check_upload(data, filename)
    blob = _normalize(data, filename)
    directory = config.DATA_DIR / "stamps"
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob(f"{kind}*.png"):
        old.unlink()
    path = directory / f"{kind}.png"
    path.write_bytes(blob)
    db.execute("DELETE FROM stamps WHERE kind = ?", (kind,))
    stamp_id = db.execute(
        "INSERT INTO stamps (kind, file_path) VALUES (?, ?)", (kind, str(path))
    )
    return {
        "id": stamp_id,
        "kind": kind,
        "file_path": str(path),
        "message": DONE_MESSAGES[kind],
    }


def state() -> dict[str, Any]:
    """Сохранённые печать и подпись с адресами превью."""
    rows = db.fetch_all("SELECT * FROM stamps ORDER BY id DESC")
    result: dict[str, Any] = {}
    for kind in KINDS:
        row = next((item for item in rows if item["kind"] == kind), None)
        if row is None:
            result[kind] = None
            continue
        result[kind] = {
            "id": row["id"],
            "kind": kind,
            "label": LABELS[kind],
            "file_path": row["file_path"],
            "preview_light": f"/api/stamps/{kind}/preview/light",
            "preview_dark": f"/api/stamps/{kind}/preview/dark",
        }
    return result


def preview_bytes(kind_value: str, theme: str) -> bytes:
    """Готовит превью файла на светлом или тёмном фоне."""
    kind = _kind(kind_value)
    background = THEMES.get(theme)
    if background is None:
        raise errors.TarsError("Фон превью только «light» или «dark».", step="превью")
    row = db.fetch_one(
        "SELECT file_path FROM stamps WHERE kind = ? ORDER BY id DESC LIMIT 1", (kind,)
    )
    path = Path((row or {}).get("file_path") or "")
    if not path.exists():
        raise errors.TarsError(
            "Файл не загружен. Сначала загрузите печать или подпись.", step="превью"
        )
    image = _image(path.read_bytes()).convert("RGBA")
    image.thumbnail((PREVIEW_SIZE[0] - 30, PREVIEW_SIZE[1] - 30))
    canvas = _image_solid(PREVIEW_SIZE, background)
    offset = (
        (PREVIEW_SIZE[0] - image.width) // 2,
        (PREVIEW_SIZE[1] - image.height) // 2,
    )
    canvas.paste(image, offset, image)
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def _image_solid(size: tuple[int, int], color: tuple[int, int, int]):
    from PIL import Image

    return Image.new("RGB", size, color)


def state_text() -> str:
    data = state()
    lines = []
    for kind in KINDS:
        item = data[kind]
        lines.append(f"{LABELS[kind]}: {'загружена' if item else 'не загружена'}")
    return "\n".join(lines)


def tool_state(args: dict[str, Any]) -> str:
    return state_text()


# ------------------------------------------------------- печать по скриншоту


def read_screenshot(data: bytes, mime: str = "") -> str:
    """Видимый фрагмент документа рядом с меткой на скриншоте.

    Скриншот читает мультимодальная модель: программа не угадывает место
    по координатам, а берёт текст, который человек видно пометил.
    """
    from . import vision

    provider, model = vision.pick_vision_model()
    answer = vision.ask_model(
        provider, model, SCREEN_PROMPT, [{"data": data, "mime": mime or "image/png"}]
    )
    return " ".join(str(answer or "").split())[:SCREEN_MAX_CHARS]


def _stamp_image() -> Path | None:
    """Файл печати или подписи для постановки: общий, потом раздельные."""
    rows = db.fetch_all("SELECT kind, file_path FROM stamps ORDER BY id DESC")
    by_kind: dict[str, Path] = {}
    for row in rows:
        kind = str(row.get("kind") or "")
        path = Path(str(row.get("file_path") or ""))
        if kind and str(path):
            by_kind.setdefault(kind, path)
    for kind in ("both", "stamp", "signature"):
        path = by_kind.get(kind)
        if path is not None and path.is_file():
            return path
    return None


def _fold_text(text: str) -> str:
    """Сравнение фрагментов: пробелы и регистр не важны, знаки важны."""
    return " ".join(str(text or "").split()).lower().replace("ё", "е")


def _anchor_of(text: str, fragment: str) -> str:
    """Строка документа с фрагментом: она и есть якорь печати."""
    wanted = _fold_text(fragment)
    if not wanted:
        return ""
    for line in str(text or "").splitlines():
        if wanted in _fold_text(line):
            return " ".join(line.split())[:120]
    return ""


def place_by_screenshot(data: bytes, target: Path, mime: str = "",
                        fragment: str = "") -> dict[str, Any]:
    """Ставит печать ту, куда указывает скриншот с меткой.

    Скриншот читаем моделью, берём видимый фрагмент документа, находим его
    в целевом документе и ставим печать у найденного якоря. Фрагмент или
    якорь не нашлись — спрашиваем, у какого якоря ставить: печать без якоря
    не ставим.
    """
    target = Path(target)
    if not target.exists():
        return _asked("файл не найден на диске")
    if not fragment:
        try:
            fragment = read_screenshot(data, mime)
        except errors.TarsError as exc:
            return _asked(f"скриншот не прочитан ({exc.message.rstrip('.')})")
        except Exception as exc:  # noqa: BLE001 - модель могла не ответить
            errors.log_error(exc, "скриншот с меткой")
            return _asked("модель не приняла скриншот")
    fragment = " ".join(str(fragment or "").split())
    if not fragment:
        return _asked("рядом с меткой на скриншоте не видно текста")
    try:
        text = _document_text(target)
    except errors.TarsError as exc:
        return _asked(f"документ не прочитан ({exc.message.rstrip('.')})")
    except Exception as exc:  # noqa: BLE001 - текст мог не раскрыться
        errors.log_error(exc, f"текст документа {target.name}")
        return _asked("документ не прочитан")
    anchor = _anchor_of(text, fragment)
    if not anchor:
        return _asked("такого фрагмента в документе нет")
    image = _stamp_image()
    if image is None:
        return {"status": "no_stamp", "anchor": anchor,
                "message": STAMP_MISSING}
    if target.suffix.lower() == ".docx":
        try:
            _place_docx(target, image, anchor)
        except Exception as exc:  # noqa: BLE001 - docx мог не открыться
            errors.log_error(exc, f"печать в {target.name}")
            return _asked(f"документ не открылся на запись ({exc})")
        return {"status": "ok", "anchor": anchor, "image": str(image),
                "message": PLACED_STAMP.format(anchor=anchor)}
    return _asked(
        "фрагмент найден, но этот формат программа правит не умеет: "
        f"пришлите DOCX"
    )


def _asked(reason: str) -> dict[str, Any]:
    """Ответ-вопрос: печать без якоря не ставим, спрашиваем про якорь."""
    return {"status": "need_anchor", "anchor": "",
            "message": ASK_ANCHOR.format(reason=reason)}


def _document_text(target: Path) -> str:
    """Текст целевого документа: ищем в нём фрагмент со скриншота."""
    from . import knowledge

    return knowledge.extract_text(target)


def _place_docx(target: Path, image: Path, anchor: str) -> None:
    """Вставляет картинку печати сразу за абзацем-якорем."""
    from docx import Document
    from docx.shared import Cm

    document = Document(str(target))
    wanted = _fold_text(anchor)
    hit = None
    for paragraph in document.paragraphs:
        if wanted and wanted in _fold_text(paragraph.text):
            hit = paragraph
            break
    if hit is None:
        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        if wanted and wanted in _fold_text(paragraph.text):
                            hit = paragraph
                            break
                    if hit is not None:
                        break
                if hit is not None:
                    break
    if hit is None:
        raise errors.TarsError("Абзац-якорь не нашёлся в документе.",
                               step=STEP)
    fresh = _paragraph_after(hit)
    fresh.add_run().add_picture(str(image), width=Cm(STAMP_WIDTH_MM / 10))
    document.save(str(target))


def _paragraph_after(paragraph: Any):
    """Новый абзац сразу за указанным: штатный порядок абзацев сохраняется."""
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph

    fresh = paragraph._p.makeelement(qn("w:p"), {})
    paragraph._p.addnext(fresh)
    return Paragraph(fresh, paragraph._parent)


def tool_place_stamp(args: dict[str, Any]) -> str:
    """Ставит печать по скриншоту с меткой: инструмент чата."""
    args = args or {}
    document = str(args.get("document") or args.get("path") or "").strip()
    screenshot = str(args.get("screenshot") or args.get("image") or "").strip()
    if not document:
        raise errors.TarsError(
            "Укажите документ: путь к файлу, куда ставить печать.", step=STEP
        )
    if not screenshot:
        raise errors.TarsError(
            "Укажите скриншот с меткой: путь к файлу из пометки "
            "«файл на диске:».", step=STEP
        )
    target = _inside(document)
    shot = _inside(screenshot)
    if target is None:
        raise errors.TarsError(
            f"Файл «{Path(document).name}» не найден на диске.", step=STEP
        )
    if shot is None:
        raise errors.TarsError(
            f"Скриншот «{Path(screenshot).name}» не найден на диске.", step=STEP
        )
    data = shot.read_bytes()
    mime = IMAGE_MIME_BY_SUFFIX.get(shot.suffix.lower(), "image/png")
    result = place_by_screenshot(data, target, mime,
                                 str(args.get("fragment") or ""))
    return str(result.get("message") or "")


def _inside(value: str) -> Path | None:
    """Путь к файлу: сначала как задан, потом внутри папки данных."""
    raw = str(value or "").strip().strip('"')
    if not raw:
        return None
    path = Path(raw)
    if path.exists():
        return path
    root = config.DATA_DIR.resolve()
    candidate = (root / raw).resolve()
    if candidate != root and root in candidate.parents and candidate.exists():
        return candidate
    return None


IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}


TOOLS = (
    {
        "name": "stamps_state",
        "description": "Показывает, загружены ли печать и подпись организации.",
        "parameters": {"type": "object", "properties": {}},
        "handler": tool_state,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "stamp_place",
        "description": (
            "Ставит печать или подпись в документ ту, куда указывает "
            "скриншот с меткой (Win+Shift+S, стрелка, обводка). Программа "
            "читает скриншот, берёт видимый фрагмент документа, находит его "
            "в документе и ставит печать у этого якоря. Фрагмент или якорь "
            "не нашлись — программа спрашивает, у какого якоря ставить, и "
            "печать без якоря не ставит."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "document": {
                    "type": "string",
                    "description": "Путь к документу, куда ставить печать",
                },
                "screenshot": {
                    "type": "string",
                    "description": "Путь к скриншоту из пометки «файл на диске:»",
                },
                "fragment": {
                    "type": "string",
                    "description": "Видимый фрагмент, если он уже прочитан",
                },
            },
            "required": ["document", "screenshot"],
        },
        "handler": tool_place_stamp,
        "dangerous": False,
        "read_only": False,
    },
)