"""Маршруты склада расходников: позиции, плюс-минус, сверка со сметами."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import errors, warehouse

router = APIRouter(tags=["warehouse"])


@router.get("/warehouse")
def stock(query: str = "") -> dict[str, Any]:
    rows = warehouse.list_items(query)
    return {"ok": True, "items": rows, "low": warehouse.low_stock(),
            "text": warehouse.list_text(query)}


@router.post("/warehouse")
def add_item(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    body = payload or {}
    name = str(body.get("name") or "").strip()
    if not name:
        raise errors.TarsError("Название позиции не может быть пустым.", step="склад")
    item = warehouse.add_item(
        name,
        unit=str(body.get("unit") or "шт"),
        quantity=float(body.get("quantity") or 0),
        min_quantity=float(body.get("min_quantity") or 0),
    )
    return {"ok": True, "item": item,
            "text": f"Позиция «{item['name']}» сохранена: {item['quantity']:g} "
                    f"{item['unit']}."}


@router.post("/warehouse/{item_id}/move")
def move(item_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    delta = (payload or {}).get("delta")
    if delta is None:
        raise errors.TarsError(
            "Укажите, на сколько изменить остаток: плюс или минус.", step="склад"
        )
    moved = warehouse.move_item(item_id, float(delta))
    return {"ok": True, "item": moved,
            "text": f"{moved['name']}: остаток {moved['quantity']:g} "
                    f"{moved['unit']}."}


@router.delete("/warehouse/{item_id}")
def remove(item_id: int) -> dict[str, Any]:
    row = warehouse.get_item(item_id)
    warehouse.remove_item(item_id)
    return {"ok": True, "text": f"Позиция «{row['name']}» удалена."}


@router.post("/warehouse/check")
def check(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    body = payload or {}
    items = body.get("items")
    if items:
        args = {"items": [item for item in items if isinstance(item, dict)]}
    elif body.get("tender") or body.get("number"):
        args = {"tender": body["tender"] or body["number"]}
    else:
        args = body
    result = warehouse.check_estimate(warehouse._estimate_items(args))
    return {"ok": True, "result": result, "text": warehouse.check_text(result)}