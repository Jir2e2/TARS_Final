"""Маршруты гайдлайна «Справка / Как пользоваться»."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from .. import guide

router = APIRouter(tags=["guide"])


@router.get("/guide")
def get_guide() -> dict[str, Any]:
    """Весь гайдлайн: разделы, тексты и примеры запросов."""
    return guide.payload()


@router.get("/guide/{section_id}")
def get_section(section_id: str) -> dict[str, Any]:
    section = guide.section_by_id(section_id)
    if section is None:
        from .. import errors

        raise errors.TarsError(
            "Такого раздела справки нет. Откройте «Справка» и выберите раздел.",
            step="справка",
        )
    return {"ok": True, "section": section}