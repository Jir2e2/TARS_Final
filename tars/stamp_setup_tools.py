"""Инструмент чата: загрузка печати и подписи из прикреплённого файла."""

from __future__ import annotations

from . import documents, errors, stamps
from .tools import Tool


def tool_setup_stamp(args: dict) -> str:
    """Сохраняет файл с диска как печать, подпись или оба изображения вместе."""
    path = str(args.get("path") or "").strip()
    if not path:
        raise errors.TarsError(
            "Укажите путь к файлу: возьмите его из заметки «файл на диске:» "
            "у прикреплённого сообщения.", step="печать и подпись")
    kind_value = str(args.get("kind") or "").strip().lower()
    if not kind_value:
        kind_value = "печать"
    try:
        data = documents.read_bytes(path)
    except Exception as exc:  # noqa: BLE001 - файла может не быть
        raise errors.TarsError(
            f"Не удалось прочитать файл по пути {path}. "
            "Прикрепите файл заново и повторите.", step="печать и подпись") from exc
    saved = stamps.save(kind_value, path.split("\\")[-1].split("/")[-1], data)
    return (f"{saved['message']} Программа выровняла наклон и убрала белые поля. "
            + "Документы теперь ставят её у подписи и «М.П.».")


TOOLS = (
    {
        "name": "stamp_setup",
        "description": (
            "Загружает печать или подпись из прикреплённого файла "
            "(PNG, JPG, WEBP, BMP, PDF или DOCX с картинкой). "
            "Пример: «вот файл с печатью — используй его как печать и подпись вместе». "
            "Вид загрузки: печать, подпись или печать с подписью вместе "
            "(если на скане они наложены друг на друга)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Путь к файлу из заметки «файл на диске:»"},
                "kind": {"type": "string",
                         "description": "Что загружаем: печать, подпись или вместе"},
            },
            "required": ["path"],
        },
        "handler": tool_setup_stamp,
        "dangerous": False,
        "read_only": False,
    },
)