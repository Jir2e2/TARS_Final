"""Навыки в разговоре: инструмент skill загружает текст SKILL.md в чат.

Навыки живут в memory.list_skills. Инструмент не выполняет ничего сам: он
отдаёт модели инструкцию навыка, когда задача подходит под его описание.
Так же работает skill-инструмент в opencode.
"""

from __future__ import annotations

from typing import Any

from . import errors, memory

# Сколько навыков показываем в ответе, когда нужный не найден: короткий
# список, чтобы модель выбрала имя, а не утонула в перечне.
SKILL_HINT_LIMIT = 8


def _find_skill(skills: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    """Ищет навык по имени или номеру: сначала точное совпадение, потом вхождение."""
    cleaned = query.strip()
    if not cleaned:
        return None
    for skill in skills:
        if str(skill.get("name") or "").strip().lower() == cleaned.lower():
            return skill
    if cleaned.isdigit():
        skill_id = int(cleaned)
        for skill in skills:
            if int(skill.get("id") or 0) == skill_id:
                return skill
    lowered = cleaned.lower()
    for skill in skills:
        name = str(skill.get("name") or "").strip().lower()
        if lowered in name or name in lowered:
            return skill
    return None


def tool_skill(args: dict[str, Any]) -> str:
    """Загружает инструкцию навыка в разговор по имени или номеру."""
    query = str((args or {}).get("id") or (args or {}).get("name") or "").strip()
    if not query:
        raise errors.TarsError(
            "Укажите имя навыка или его номер.", step="навыки"
        )
    skills = memory.list_skills(enabled_only=False)
    skill = _find_skill(skills, query)
    if skill is None:
        if not skills:
            raise errors.TarsError(
                "Сохранённых навыков нет. Добавьте навык по ссылке на SKILL.md "
                "инструментом skill_add.",
                step="навыки",
            )
        names = ", ".join(
            f"«{str(item.get('name') or '')}»" for item in skills[:SKILL_HINT_LIMIT]
        )
        raise errors.TarsError(
            f"Навык «{query}» не найден. Доступные навыки: {names}.",
            step="навыки",
        )
    name = str(skill.get("name") or "").strip()
    content = str(skill.get("content") or "").strip()
    if not content:
        raise errors.TarsError(f"Навык «{name}» пустой.", step="навыки")
    return f"Навык «{name}»:\n{content}"


TOOLS = (
    {
        "name": "skill",
        "description": (
            "Загружает инструкцию навыка в разговор, когда задача подходит под "
            "описание навыка. Передайте имя навыка или его номер. Ответ "
            "содержит текст навыка: дальше работайте по нему."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Имя навыка или его номер",
                },
            },
            "required": ["id"],
        },
        "handler": tool_skill,
        "dangerous": False,
        "read_only": True,
    },
)