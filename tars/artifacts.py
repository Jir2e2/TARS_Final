"""Готовые файлы: хранение, список, скачивание и превью первой страницы."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import config, db, errors

MAX_LIST = 200


def ensure_dirs() -> Path:
    """????? ??????? ??????: ????? ??????? ?? ??????? ????? ??????."""
    config.ensure_dirs()
    path = config.DATA_DIR / "artifacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def preview_dir() -> Path:
    """????? ?????? ?????? ????????."""
    config.ensure_dirs()
    folder = config.DATA_DIR / "previews"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(kind: str, file_name: str, file_path: Path | str, mime: str = "",
         chat_id: int | None = None, title: str = "") -> dict[str, Any]:
    """Запоминает готовый файл и возвращает его карточку."""
    ensure_dirs()
    path = Path(file_path)
    size = path.stat().st_size if path.exists() else 0
    item_id = db.execute(
        "INSERT INTO artifacts (chat_id, kind, file_name, file_path, mime, title, size) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (chat_id, kind, path.name, str(path), mime, title or path.stem, size),
    )
    return get(item_id)


def get(item_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(
            "Файл не найден. Возможно, его удалили. Создайте документ заново.",
            step="файлы",
        )
    return public(row)


def public(row: dict[str, Any]) -> dict[str, Any]:
    path = _resolve(row)
    return {
        "id": row["id"],
        "kind": row.get("kind") or "",
        "file_name": row.get("file_name") or "",
        "title": row.get("title") or row.get("file_name") or "",
        "mime": row.get("mime") or "",
        "size": row.get("size") or 0,
        "chat_id": row.get("chat_id"),
        "created_at": row.get("created_at") or "",
        "download": f"/api/artifacts/{row['id']}/download",
        "preview": f"/api/artifacts/{row['id']}/preview",
        "exists": path.exists(),
        "file_path": row.get("file_path") or "",
    }


def list_items(chat_id: int | None = None, kind: str = "",
               limit: int = 50) -> list[dict[str, Any]]:
    """Последние файлы: всего чата или только выбранного."""
    conditions, params = [], []
    if chat_id:
        conditions.append("chat_id = ?")
        params.append(chat_id)
    if kind:
        conditions.append("kind = ?")
        params.append(kind)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = db.fetch_all(
        f"SELECT * FROM artifacts {where} ORDER BY id DESC LIMIT ?",
        tuple(params + [max(1, min(limit, MAX_LIST))]),
    )
    return [public(row) for row in rows]


def _resolve(row: dict[str, Any]) -> Path:
    """Путь к файлу: как сохранён, иначе рядом с папкой Data программы."""
    stored = str(row.get("file_path") or "")
    path = Path(stored)
    if path.exists():
        return path
    from . import config

    fallback = config.DATA_DIR / "artifacts" / (row.get("file_name") or path.name)
    if fallback.exists():
        return fallback
    return path


def replace(item_id: int, file_path: Path | str, kind: str = "",
            mime: str = "", title: str = "") -> dict[str, Any]:
    """Заменяет файл существующей записи: тот же файл обновляется на месте.

    Нужно, когда документ переделывают по замечаниям: новый файл не
    заводится, запись и ссылка остаются прежними.
    """
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(
            "Файл не найден. Выберите файл из списка «Файлы» и повторите.",
            step="файлы",
        )
    path = Path(file_path)
    if not path.exists():
        raise errors.TarsError(
            "Новый вариант файла не собрался. Попробуйте ещё раз.",
            step="файлы",
        )
    old_path = _resolve(row)
    size = old_path.stat().st_size if old_path.exists() else 0
    # Сначала запись: если база откажет, файл на диске остаётся прежним.
    db.execute(
        "UPDATE artifacts SET kind = ?, mime = ?, title = ?, file_name = ?, "
        "file_path = ?, size = ? WHERE id = ?",
        (
            kind or row.get("kind") or "",
            mime or row.get("mime") or "",
            title or row.get("title") or old_path.stem,
            old_path.name,
            str(old_path),
            size,
            item_id,
        ),
    )
    if old_path != path:
        path.replace(old_path)
    return get(item_id)


def find_by_name(value: str, chat_id: int | None = None) -> dict[str, Any]:
    """Ищет готовый файл по имени или номеру из списка «Файлы»."""
    raw = str(value or "").strip().strip('"')
    if not raw:
        raise errors.TarsError(
            "Назовите файл, который нужно переделать, или его номер из «Файлы».",
            step="файлы",
        )
    if raw.isdigit():
        return get(int(raw))
    items = list_items(chat_id=chat_id, limit=MAX_LIST)
    low = raw.lower()
    for item in items:
        if low in str(item.get("file_name") or "").lower():
            return item
    for item in items:
        if low in str(item.get("title") or "").lower():
            return item
    raise errors.TarsError(
        f"Файл «{raw}» не найден в этом чате. Откройте «Файлы» и назовите "
        "файл точнее или его номер.",
        step="файлы",
    )


def delete(item_id: int) -> None:
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is not None:
        path = _resolve(row)
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            errors.log_error(exc, f"удаление файла {path.name}")
    db.execute("DELETE FROM artifacts WHERE id = ?", (item_id,))


def read(item_id: int) -> tuple[bytes, str, str]:
    """Возвращает байты файла, его имя и тип. Файла нет — понятная ошибка."""
    row = db.fetch_one("SELECT * FROM artifacts WHERE id = ?", (item_id,))
    if row is None:
        raise errors.TarsError(
            "Файл не найден. Возможно, его удалили. Создайте документ заново.",
            step="файлы",
        )
    path = _resolve(row)
    if not path.exists():
        raise errors.TarsError(
            f"Файл «{row.get('file_name') or ''}» пропал с диска. Создайте документ заново.",
            step="файлы",
        )
    return path.read_bytes(), row.get("file_name") or path.name, row.get("mime") or ""


def _pdf_first_page(data: bytes) -> bytes:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    page = pdf[0]
    bitmap = page.render(scale=1.4)
    image = bitmap.to_pil().convert("RGB")
    from io import BytesIO

    from PIL import Image

    canvas = Image.new("RGB", (image.width + 12, image.height + 12), "white")
    canvas.paste(image, (6, 6))
    buffer = BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def _docx_lines(data: bytes) -> list[str]:
    import docx

    document = docx.Document(_stream(data))
    lines = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables[:1]:
        for row in table.rows[:4]:
            lines.append(" | ".join(cell.text for cell in row.cells))
    return lines


def _xlsx_lines(data: bytes) -> list[str]:
    from openpyxl import load_workbook

    book = load_workbook(_stream(data), read_only=True)
    lines: list[str] = []
    for sheet in book.worksheets[:1]:
        for row in sheet.iter_rows(max_row=14, values_only=True):
            values = [str(value) for value in row if value not in (None, "")]
            if values:
                lines.append(" | ".join(values))
    return lines


def _pptx_lines(data: bytes) -> list[str]:
    from pptx import Presentation

    document = Presentation(_stream(data))
    lines: list[str] = []
    for slide in document.slides[:1]:
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    lines.append(text)
    return lines


def _stream(data: bytes):
    import io

    return io.BytesIO(data)


def preview(item_id: int) -> tuple[bytes, str]:
    """Готовит PNG первой страницы: PDF, картинка или текст документа."""
    data, name, mime = read(item_id)
    suffix = Path(name).suffix.lower()
    if mime.startswith("image/") or suffix in (".png", ".jpg", ".jpeg", ".gif"):
        from PIL import Image

        from io import BytesIO

        image = Image.open(BytesIO(data)).convert("RGB")
        image.thumbnail((1200, 1200))
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue(), "image/png"
    if suffix == ".pdf" or mime == "application/pdf":
        try:
            return _pdf_first_page(data), "image/png"
        except Exception as exc:  # noqa: BLE001 - файл может быть битым
            errors.log_error(exc, "превью PDF")
            raise errors.TarsError(
                "Не удалось показать превью этого PDF. Файл можно скачать.",
                step="превью",
            ) from exc
    lines: list[str] = []
    try:
        if suffix == ".docx":
            lines = _docx_lines(data)
        elif suffix == ".xlsx":
            lines = _xlsx_lines(data)
        elif suffix == ".pptx":
            lines = _pptx_lines(data)
    except Exception as exc:  # noqa: BLE001 - файл может быть битым
        errors.log_error(exc, "превью документа")
    if not lines:
        lines = [Path(name).stem]
    from .builders import raster

    return raster.text_page(lines[:30]), "image/png"


def save_preview(item_id: int) -> Path:
    """Сохраняет превью на диск и возвращает путь."""
    folder = preview_dir()
    data, _ = preview(item_id)
    path = folder / f"{item_id}.png"
    path.write_bytes(data)
    return path