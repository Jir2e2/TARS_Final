"""Запрет упоминания документов: не трогать, пока пользователь не попросит.

Пользователь говорит «не показывай КП, пока не попрошу» — инструмент
doc_mute ставит запрет, и шлюз реальности не пропускает ответ, который
называет этот документ. Пользователь снова спрашивает о документе
(«покажи КП», «вернёмся к договору») — модель первой же командой
снимает запрет через doc_mute(action=remove) и показывает документ по
инструменту, а не по памяти. Номер чата программа подставляет сама.
"""

from __future__ import annotations

from typing import Any

from . import errors, mute

ACTIONS = ("add", "remove", "list")


def _chat_number(value: Any) -> int | None:
    """Номер чата из аргументов: его добавляет агент перед вызовом."""
    if value in (None, "") or not str(value).strip():
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def doc_mute(args: dict[str, Any]) -> str:
    """Ставит, снимает или показывает запрет упоминания документа."""
    args = args or {}
    action = str(args.get("action") or "").strip().lower()
    if action not in ACTIONS:
        raise errors.TarsError(
            "Действие инструмента doc_mute одно из «add» (запретить "
            "упоминание), «remove» (снять запрет) или «list» (показать "
            "текущие запреты чата).",
            step="запрет упоминания",
        )
    chat_id = _chat_number(args.get("chat_id"))
    if action == "list":
        return mute.list_text(chat_id)
    name = args.get("name")
    if action == "add":
        return mute.add(chat_id, name)
    return mute.remove(chat_id, name)


TOOLS = (
    {
        "name": "doc_mute",
        "description": (
            "Запрет упоминания документа в этом чате. Вызывай с "
            "action=add и name (имя документа, например «КП.docx» или "
            "«договор.pdf»), когда пользователь просит не трогать, не "
            "показывать или не упоминать документ, пока он не попросит "
            "(«не трогай КП», «про договор забудь», «не показывай смету»). "
            "Вызывай с action=remove и name, когда пользователь снова "
            "спрашивает о документе («покажи КП», «вернёмся к договору», "
            "«что в той смете») или просит вернуться к нему: сначала "
            "сними запрет, потом показывай документ по инструменту. "
            "action=list показывает текущие запреты чата. Пока запрет "
            "действует, документ не называют в ответах никак."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "add, remove или list",
                },
                "name": {
                    "type": "string",
                    "description": "Имя документа: КП.docx, договор.pdf",
                },
            },
            "required": ["action"],
        },
        "handler": doc_mute,
        "dangerous": False,
        "read_only": True,
    },
)