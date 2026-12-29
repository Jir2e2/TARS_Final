"""Проверка закупки по Базе Знаний: профиль компании, сотрудники, техника."""

from __future__ import annotations

from typing import Any

from . import orgcard, staff
from .stock_queries import list_items

STAFF_MARKS = ("сертификат", "допуск", "лицензи", "аккредит", "квалификац",
               "аттестат", "дефектоскоп", "образовани")
TECH_MARKS = ("автовышка", "подъёмник", "подъемник", "вышка", "люлька", "леса",
              "компрессор", "дренаж", "чиллер", "фреон", "мойка", "вертикалка")
STATUS_RANK = {"нет данных": 0, "частично": 1, "подтверждено": 2}


def _documents_text(documents: list[dict[str, Any]]) -> str:
    """Текст всех документов закупки одной строкой в нижнем регистре."""
    return "\n".join(str(item.get("text") or "") for item in documents).lower()


def _marks(text: str, marks: tuple[str, ...]) -> list[str]:
    return [mark for mark in marks if mark in text]


def _staff_lines(text: str) -> list[str]:
    """Сотрудники и допуски из базы: есть по требованию или нет."""
    found_marks = _marks(text, STAFF_MARKS)
    if not found_marks:
        return []
    employees = staff.list_employees()
    if not employees:
        return ["Список сотрудников пуст: требования к персоналу проверить нечем."]
    lines: list[str] = []
    for mark in found_marks:
        matches: list[str] = []
        for employee in employees:
            data = staff.get_employee(employee["id"])
            name = str(data["employee"].get("name") or "сотрудник")
            for doc in data.get("docs") or []:
                title = str(doc.get("title") or "")
                kind = str(doc.get("doc_type") or "")
                if mark in title.lower() or mark in kind.lower():
                    matches.append(f"{name} — {title}")
        if matches:
            lines.append(f"Требование «{mark}»: закрыто ({'; '.join(matches[:5])}).")
        else:
            lines.append(f"Требование «{mark}»: в базе знаний нет сотрудника "
                         "с таким документом.")
    return lines


def _tech_lines(text: str) -> list[str]:
    """Техника и расходники на складе: есть в наличии или нет."""
    found_marks = _marks(text, TECH_MARKS)
    lines: list[str] = []
    for mark in found_marks:
        items = [row for row in list_items(mark)
                 if float(row.get("quantity") or 0) > 0]
        if items:
            names = ", ".join(
                f"{row['name']} ({row.get('quantity')} {row.get('unit') or 'шт'})"
                for row in items[:5])
            lines.append(f"Требование «{mark}»: есть на складе: {names}.")
        else:
            lines.append(f"Требование «{mark}»: на складе нет.")
    return lines


def _org_line() -> str:
    """Профиль компании из карточки организации."""
    orgcard.ensure_table()
    org = orgcard.get() or {}
    okpd = str(org.get("okpd") or "").strip()
    if okpd:
        return f"Профиль компании: ОКПД2 {okpd}."
    return "Профиль компании: ОКПД2 в карточке организации не заполнен."


def fit_text(documents: list[dict[str, Any]]) -> str:
    """Выжимка по Базе Знаний: профиль, персонал, техника."""
    text = _documents_text(documents)
    if not text.strip():
        return "Проверка по Базе Знаний: документы закупки пустые."
    lines = ["Проверка по Базе Знаний:", _org_line()]
    lines.extend(_staff_lines(text)
                 or ["Требования к персоналу в документах не названы."])
    lines.extend(_tech_lines(text)
                 or ["Требования к технике в документах не названы."])
    return "\n".join(lines)


def merge_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Сводит разборы пачек документов в один отчёт."""
    from . import tenders

    if not reports:
        raise ValueError("нет разборов для сведения")
    merged = dict(reports[0])
    rules: dict[str, dict[str, Any]] = {}
    for report in reports:
        for rule in report.get("rules") or []:
            key = str(rule.get("text") or "")
            current = rules.get(key)
            if current is None:
                rules[key] = rule
                continue
            best = rule if (STATUS_RANK.get(rule.get("status"), 0)
                            > STATUS_RANK.get(current.get("status"), 0)) else current
            rules[key] = best
    merged["rules"] = list(rules.values())
    merged["verdict"] = tenders.verdict_for(merged["rules"])
    if merged["verdict"] == tenders.VERDICT_ASK:
        merged["letter"] = tenders.clarification_letter(merged, {})
    return merged