"""Отчёт о прочтении файлов: машиночитаемый, по одному блоку на файл.

Модель уверенно рассказывала, что «в договоре.pdf 12 страниц и сумма
100 000 ₽», хотя программа файл не открыла. Здесь каждый проглоченный
файл (вложение чата, файл из архива, документ закупки) оставляет запись:
имя, вид, размер, сколько прочитано символов и страниц, сколько
распознано и что не прочитано с точной причиной. Отчёт лежит в базе по
чату и выдаётся инструментом ingest_report дословно: агент называет
факты о файле только по этому отчёту.
"""

from __future__ import annotations

from typing import Any

from . import db, errors

TABLE = "chat_ingest"
# Сколько последних отчётов держим: история решения по файлам пригодится.
KEEP_REPORTS = 20
# Сколько имён файлов внутри архива называем в блоке отчёта. Список
# заканчивается только на пределе, а строка «файлов внутри: N» называет
# точное число: молчаливой потери списка нет.
FILE_LIST_LIMIT = 200

STATUS_READ = "прочитан"
STATUS_UNPACKED = "распакован"
STATUS_SKIPPED = "пропущен"
STATUS_FAILED = "не прочитан"

NO_REPORT = (
    "Отчёта о прочтении файлов нет: программа не получала файлов в этом "
    "чате. Скажите об этом и попросите прислать файл."
)


def entry(name: str, status: str, kind: str = "", size: int = 0, chars: int = 0,
          pages: int = 0, ocr: int = 0, images: int = 0, reason: str = "",
          note: str = "", files: list[str] | None = None,
          password_from_mail: bool = False) -> dict[str, Any]:
    """Один блок отчёта: имя, итог чтения и точная причина при отказе."""
    return {
        "name": str(name or "").strip() or "файл",
        "status": str(status or STATUS_READ),
        "kind": str(kind or ""),
        "size": int(size or 0),
        "chars": int(chars or 0),
        "pages": int(pages or 0),
        "ocr": int(ocr or 0),
        "images": int(images or 0),
        "reason": str(reason or ""),
        "note": str(note or ""),
        "files": [str(item) for item in (files or [])],
        "password_from_mail": bool(password_from_mail),
    }


def report_text(entries: Any) -> str:
    """Текст отчёта: строка области показа и по блоку на файл."""
    items = [item for item in (entries or []) if isinstance(item, dict)]
    lines = [f"ОТЧЁТ О ПРОЧТЕНИИ ФАЙЛОВ (файлов: {len(items)})"]
    for number, item in enumerate(items, start=1):
        lines.append(_block(number, item))
    return "\n".join(lines)


def _block(number: int, item: dict[str, Any]) -> str:
    """Блок одного файла: итог первой строкой, детали с отступом."""
    head = f"{number}. {item['name']}"
    if item["kind"]:
        head += f" — {item['kind']}"
    if item["size"]:
        head += f", {item['size']} байт"
    head += f" — {item['status']}"
    if item.get("password_from_mail"):
        head += ", пароль взят из писем"
    lines = [head]
    facts = []
    if item["chars"]:
        facts.append(f"символов: {item['chars']}")
    if item["pages"]:
        facts.append(f"страниц: {item['pages']}")
    if item["ocr"]:
        facts.append(f"распознано страниц: {item['ocr']}")
    if item["images"]:
        facts.append(f"изображений модели: {item['images']}")
    if facts:
        lines.append("   " + ", ".join(facts))
    if item.get("files"):
        names = ", ".join(item["files"][:FILE_LIST_LIMIT])
        more = ""
        if len(item["files"]) > FILE_LIST_LIMIT:
            more = f" и ещё {len(item['files']) - FILE_LIST_LIMIT}"
        lines.append(f"   файлов внутри: {len(item['files'])}: {names}{more}")
    if item.get("reason"):
        lines.append(f"   причина: {item['reason']}")
    if item.get("note"):
        lines.append(f"   {item['note']}")
    return "\n".join(lines)


def save(chat_id: int | None, entries: Any) -> str:
    """Пишет отчёт по чату и возвращает его текст. Сбой записи ход не ломает."""
    text = report_text(entries)
    try:
        if chat_id:
            db.execute(f"DELETE FROM {TABLE} WHERE chat_id = ?", (chat_id,))
        db.execute(
            f"INSERT INTO {TABLE} (chat_id, report) VALUES (?, ?)",
            (chat_id, text),
        )
        _trim(chat_id)
    except Exception as exc:  # noqa: BLE001 - отчёт не должен ломать приём файлов
        errors.log_error(exc, "отчёт о прочтении файлов")
    return text


def _trim(chat_id: int | None) -> None:
    """Лишние отчёты убираем: у чата свой последний, плюс общий запас."""
    if chat_id:
        rows = db.fetch_all(
            f"SELECT id FROM {TABLE} WHERE chat_id = ? ORDER BY id DESC",
            (chat_id,),
        )
        for row in rows[KEEP_REPORTS:]:
            db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (row["id"],))
    rows = db.fetch_all(f"SELECT id FROM {TABLE} ORDER BY id DESC")
    for row in rows[KEEP_REPORTS * 4:]:
        db.execute(f"DELETE FROM {TABLE} WHERE id = ?", (row["id"],))


def last(chat_id: int | None = None, name: str = "") -> str:
    """Последний отчёт чата дословно. name оставляет только блоки файла."""
    rows = _rows(chat_id)
    if not rows:
        return NO_REPORT
    text = str(rows[0].get("report") or "")
    wanted = str(name or "").strip().lower()
    if wanted:
        text = _filter(text, wanted)
    return text


def _rows(chat_id: int | None) -> list[dict[str, Any]]:
    if chat_id:
        rows = db.fetch_all(
            f"SELECT report FROM {TABLE} WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
            (chat_id,),
        )
        if rows:
            return rows
    return db.fetch_all(f"SELECT report FROM {TABLE} ORDER BY id DESC LIMIT 1") or []


def _filter(text: str, wanted: str) -> str:
    """Отчёт по одному файлу: остаются строка области показа и его блоки."""
    lines = text.split("\n")
    head = [line for line in lines if line.startswith("ОТЧЁТ")]
    kept = [line for line in lines if wanted in line.lower()]
    return "\n".join(head + kept) if kept else text


def tool_report(args: dict[str, Any]) -> str:
    """Возвращает последний отчёт о прочтении файлов чата дословно."""
    raw = (args or {}).get("chat_id")
    chat_id = None
    if raw not in (None, "") and str(raw).strip():
        try:
            chat_id = int(raw)
        except (TypeError, ValueError):
            chat_id = None
    return last(chat_id, str((args or {}).get("file") or ""))