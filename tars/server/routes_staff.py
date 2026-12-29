"""Маршруты сотрудников: карточки, вложения, даты допусков и их удаление."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, Form, UploadFile

from .. import config, documents, errors, staff

router = APIRouter(tags=["staff"])


@router.get("/employees")
def employees() -> dict[str, Any]:
    return {
        "ok": True,
        "employees": staff.list_employees(),
        "labels": staff.LABELS,
    }


@router.post("/employees")
def create_employee(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    data = staff.add_employee(payload)
    return {"ok": True, "employee": data["employee"], "labels": staff.LABELS}


@router.get("/employees/{employee_id}")
def employee_card(employee_id: int) -> dict[str, Any]:
    return {"ok": True, **staff.get_employee(employee_id)}


@router.patch("/employees/{employee_id}")
def edit_employee(employee_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    data = staff.update_employee(employee_id, payload)
    return {"ok": True, "employee": data["employee"], "labels": staff.LABELS}


@router.delete("/employees/{employee_id}")
def remove_employee(employee_id: int) -> dict[str, Any]:
    staff.delete_employee(employee_id)
    return {"ok": True}


@router.post("/employees/{employee_id}/docs")
async def attach_doc(
    employee_id: int,
    file: UploadFile = File(...),
    doc_type: str = Form(""),
    title: str = Form(""),
    issued_at: str = Form(""),
    expires_at: str = Form(""),
) -> dict[str, Any]:
    data = await file.read()
    documents.check_upload(data, file.filename or "документ")
    card = staff.attach_doc(
        employee_id,
        str(documents.save_upload(
            config.DATA_DIR / "staff_docs", file.filename or "документ", data
        )),
        doc_type=doc_type,
        title=title,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    return {"ok": True, "employee": card["employee"], "docs": card["docs"]}


@router.delete("/employees/{employee_id}/docs/{doc_id}")
def remove_doc(employee_id: int, doc_id: int) -> dict[str, Any]:
    row = staff.get_employee(employee_id)
    if not any(item["id"] == doc_id for item in row["docs"]):
        raise errors.TarsError("Вложение не найдено у этого сотрудника.", step="вложения")
    staff.delete_doc(doc_id)
    return {"ok": True}