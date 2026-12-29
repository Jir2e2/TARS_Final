"""Маршруты памяти: правила и навыки, обучение по фразе, предпросмотр промпта."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors, memory

router = APIRouter(tags=["memory"])


@router.get("/memory/rules")
def rules(enabled_only: bool = True) -> dict[str, Any]:
    return {"ok": True, "rules": memory.list_rules(enabled_only)}


@router.post("/memory/rules")
def create_rule(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise errors.TarsError("Текст правила пустой.", step="память")
    return {"ok": True, "rule": memory.learn_rule(text, source="settings")}


@router.put("/memory/rules/{rule_id}")
def update_rule(rule_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    memory.update_rule(
        rule_id,
        text=payload.get("text"),
        enabled=payload.get("enabled"),
    )
    return {"ok": True}


@router.delete("/memory/rules/{rule_id}")
def delete_rule(rule_id: int) -> dict[str, Any]:
    memory.delete_rule(rule_id)
    return {"ok": True}


@router.post("/memory/learn")
def learn(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Разбирает фразу «Запомни правило: ...» и сохраняет правило."""
    text = str(payload.get("text") or "").strip()
    if not text:
        raise errors.TarsError("Фраза пустая.", step="память")
    parsed = memory.parse_learn(text)
    if parsed is None:
        return {
            "ok": False,
            "message": "Не нашел фразу «Запомни правило: ...». Скажите, например: "
            "«Запомни правило: шрифт Times New Roman 14».",
        }
    rule = memory.learn_rule(parsed, source="chat")
    return {"ok": True, "rule": rule}


@router.get("/memory/skills")
def skills() -> dict[str, Any]:
    return {"ok": True, "skills": memory.list_skills(enabled_only=False)}


@router.post("/memory/skills")
def create_skill(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    content = str(payload.get("content") or "").strip()
    if not name or not content:
        raise errors.TarsError("Укажите название и текст навыка.", step="навыки")
    skill_id = memory.save_skill(name, content)
    return {"ok": True, "id": skill_id}


@router.put("/memory/skills/{skill_id}")
def update_skill(skill_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM skills WHERE id = ?", (skill_id,))
    if row is None:
        raise errors.TarsError("Навык не найден.", step="навыки")
    name = str(payload.get("name") or row["name"]).strip()
    content = str(payload.get("content") or row["content"])
    enabled = payload.get("enabled")
    memory.save_skill(name, content, skill_id)
    if enabled is not None:
        db.execute(
            "UPDATE skills SET enabled = ?, updated_at = datetime('now') WHERE id = ?",
            (1 if enabled else 0, skill_id),
        )
    return {"ok": True}


@router.delete("/memory/skills/{skill_id}")
def delete_skill(skill_id: int) -> dict[str, Any]:
    memory.delete_skill(skill_id)
    return {"ok": True}


@router.get("/memory/prompt")
def prompt_preview() -> dict[str, Any]:
    prompt = memory.build_system_prompt(None)
    return {
        "ok": True,
        "prompt": prompt,
        "tokens": memory.estimate_tokens(prompt),
        "budget": config.MEMORY_TOKEN_BUDGET,
    }


@router.get("/memory/stats")
def stats() -> dict[str, Any]:
    data = memory.stats()
    data["db_bytes"] = db.db_size_bytes()
    return {"ok": True, "stats": data}