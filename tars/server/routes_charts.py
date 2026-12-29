"""Маршруты диаграмм: сборка картинки и вставка в документ."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter

from .. import artifacts, db, errors
from ..builders import charts

router = APIRouter(tags=["charts"])

KINDS = ("bar", "line", "pie", "hbar")


def _chat_id(value: int | None) -> int | None:
    if not value:
        return None
    row = db.fetch_one("SELECT id FROM chats WHERE id = ?", (value,))
    return row["id"] if row else None


def _inline(path: str) -> str:
    """Картинка в ответе для показа в чате, если файл невелик."""
    from pathlib import Path

    file = Path(path)
    if not file.exists() or file.stat().st_size > 400 * 1024:
        return ""
    encoded = base64.b64encode(file.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


@router.post("/charts")
def create_chart(payload: dict[str, Any]) -> dict[str, Any]:
    """Рисует диаграмму по числам и возвращает карточку файла."""
    body = payload or {}
    spec = body.get("chart") or body.get("spec") or body
    from .. import documents

    target = artifacts.ensure_dirs()
    path = documents.unique_path(target, "диаграмма.png")
    rendered = charts.render(spec, path, path.with_suffix(".svg"))
    item = artifacts.save(
        kind="chart",
        file_name=path.name,
        file_path=path,
        mime="image/png",
        chat_id=_chat_id(body.get("chat_id")),
        title=str(spec.get("title") or "диаграмма"),
    )
    return {
        "ok": True,
        "item": item,
        "message": "Диаграмма готова. Её можно вставить в документ или скачать.",
        "image": _inline(rendered["png"]),
        "svg": rendered.get("svg", ""),
    }


@router.get("/charts/kinds")
def chart_kinds() -> dict[str, Any]:
    return {"ok": True, "kinds": list(KINDS), "message": ", ".join(KINDS)}


@router.post("/charts/inline")
def chart_inline(payload: dict[str, Any]) -> dict[str, Any]:
    """Рисует диаграмму и сразу отдаёт картинку без записи в список файлов."""
    body = payload or {}
    spec = body.get("chart") or body.get("spec") or body
    from pathlib import Path

    path = artifacts.ensure_dirs() / "черновик.png"
    rendered = charts.render(spec, path)
    try:
        path.unlink()
    except OSError:
        pass
    return {"ok": True, "image": _inline(rendered["png"]), "width": rendered["width"],
            "height": rendered["height"], "message": "Диаграмма готова."}