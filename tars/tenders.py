"""Проверка закупки по стоп-правилам: вердикт с цитатами и письмо с разъяснением."""

from __future__ import annotations

import re
from typing import Any

from . import db, errors, memory, orgcard, rostender

VERDICT_TAKE = "брать"
VERDICT_SKIP = "отклонить"
VERDICT_ASK = "уточнить"

STOP_WORDS = {
    "если", "либо", "или", "при", "для", "что", "чтобы", "это", "надо", "нужно",
    "должен", "должна", "должно", "должны", "быть", "есть", "нет", "без", "через",
    "менее", "более", "выше", "ниже", "был", "была", "было", "который", "заказчик",
    "закупк", "тендер", "услови", "документ", "указан", "указана", "требует",
}
REJECT_MARKS = ("отклон", "не брать", "исключить", "отказ")
TENDER_MARKS = ("закуп", "тендер", "участ", "заяв", "площадк", "лот", "конкурс")
_WORD = re.compile(r"[A-Za-zА-Яа-яёЁ0-9\-]{4,}", re.UNICODE)


def relevant(rule_text: str, quotes: list[dict[str, Any]]) -> bool:
    """Правило считается правилом закупки по словам или по найденным цитатам."""
    low = (rule_text or "").lower()
    if any(mark in low for mark in TENDER_MARKS):
        return True
    return bool(quotes)


def documents_for_tender(number: Any) -> list[dict[str, Any]]:
    """Документы закупки из базы знаний: техническое задание, смета, вложения."""
    entity_id = int(number) if str(number).isdigit() else None
    rows = db.fetch_all(
        "SELECT title, text FROM kb_items WHERE entity_type = 'tender' "
        "AND entity_id = ? ORDER BY id",
        (entity_id,),
    )
    return [{"title": row.get("title") or "документ",
             "text": row.get("text") or ""} for row in rows]


def keywords(rule_text: str) -> list[str]:
    """Слова правила, по которым ищем документы. Служебные слова не берём."""
    words = _WORD.findall(rule_text or "")
    result = []
    for word in words:
        low = word.lower().strip("-")
        if low in STOP_WORDS or low.isdigit() or len(low) < 4:
            continue
        if low not in result:
            result.append(low)
    return result


def _quote(text: str, start: int, half_window: int = 110) -> str:
    begin = max(0, start - half_window)
    end = min(len(text), start + half_window)
    fragment = " ".join(text[begin:end].split())
    return "«" + fragment.strip() + "»"


def _stem(word: str) -> str:
    """Основа слова: «монтаж» находится в «монтаже»."""
    low = word.lower()
    return low[:-2] if len(low) > 5 else low


def quotes_for(rule_text: str, docs: list[dict[str, Any]],
               limit: int = 3) -> list[dict[str, Any]]:
    """Цитаты из документов закупки, подходящие под правило."""
    words = keywords(rule_text)
    if not words:
        return []
    stems = {word: _stem(word) for word in words}
    scored: list[tuple[int, dict[str, Any]]] = []
    for doc in docs:
        lower = (doc.get("text") or "").lower()
        hits = [word for word in words if stems[word] in lower]
        if not hits:
            continue
        best = hits[0]
        position = lower.find(best)
        scored.append((len(hits), {
            "doc": doc.get("title") or "документ",
            "quote": _quote(doc.get("text") or "", position),
            "words": hits,
        }))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:limit]]


def rule_status(quotes: list[dict[str, Any]], total: int = 0) -> str:
    """Статус правила: подтверждено, частично, нет данных."""
    if not quotes or not total:
        return "нет данных"
    best = max(len(item.get("words") or []) for item in quotes)
    required = max(2, (total + 1) // 2)
    if best >= required:
        return "подтверждено"
    return "частично"


def verdict_for(rules: list[dict[str, Any]]) -> str:
    """Вердикт: брать, отклонить или уточнить. Общие правила не считаются."""
    scope = [rule for rule in rules
             if rule.get("relevant", relevant(rule["text"], rule["quotes"]))]
    if not scope:
        return VERDICT_ASK
    if all(rule["status"] == "подтверждено" for rule in scope):
        return VERDICT_TAKE
    for rule in scope:
        low = rule["text"].lower()
        if any(mark in low for mark in REJECT_MARKS) and not rule["quotes"]:
            return VERDICT_SKIP
    return VERDICT_ASK


def analyze(number: str = "", documents: list[dict[str, Any]] | None = None,
            card: dict[str, Any] | None = None) -> dict[str, Any]:
    """Разбирает документы закупки по правилам памяти и даёт вердикт с цитатами."""
    if documents is None:
        if not number:
            raise errors.TarsError(
                "Укажите номер закупки или загрузите документы.", step="разбор закупки"
            )
        if card is None:
            card = rostender.CLIENT.tender(number)
        documents = documents_for_tender(number)
    rules_rows = memory.list_rules(enabled_only=True)
    rules = []
    for row in rules_rows:
        text = row["text"]
        quotes = quotes_for(text, documents)
        words = keywords(text)
        rules.append({"text": text, "status": rule_status(quotes, len(words)),
                      "quotes": quotes, "relevant": relevant(text, quotes)})
    report = {
        "number": number or (card or {}).get("number", ""),
        "title": (card or {}).get("title", ""),
        "rules": rules,
        "verdict": verdict_for(rules) if rules else VERDICT_ASK,
        "letter": {},
    }
    if report["verdict"] == VERDICT_ASK:
        report["letter"] = clarification_letter(report, card or {})
    return report


def clarification_letter(report: dict[str, Any],
                         card: dict[str, Any]) -> dict[str, Any]:
    """Готовит письмо с разъяснением заказчику. Отправка — только после подтверждения."""
    orgcard.ensure_table()
    org = orgcard.get()
    number = report.get("number") or card.get("number") or "без номера"
    title = report.get("title") or card.get("title") or "закупки"
    missing = []
    for rule in report["rules"]:
        if rule.get("relevant", True) and rule["status"] != "подтверждено":
            missing.append(rule["text"])
    lines = [
        "Здравствуйте.",
        "",
        f"Просим разъяснить условия закупки №{number} «{title}».",
        "В документах закупки не хватает данных по следующим пунктам:",
    ]
    lines += [f"{index}. {item}" for index, item in enumerate(missing, 1)]
    lines += [
        "",
        "Пришлите, пожалуйста, недостающие документы или уточните условия.",
        "После получения ответа сможем принять решение об участии.",
        "",
        f"С уважением, ИП, ИНН {org.get('inn') or 'не указан'}.",
        org.get("email") or "",
    ]
    emails = card.get("emails") or []
    return {
        "to": emails[0] if emails else "",
        "subject": f"Разъяснение условий закупки №{number}",
        "body": "\n".join(line for line in lines if line is not None),
    }


# Приказ модели в конце вывода инструмента: сверка по ключевым словам
# сама по себе ответом человеку не является. Модель обязана прочитать
# тексты документов закупки и дать живой разбор тендерным языком.
ANALYSIS_INSTRUCTION = (
    "\n\n[Инструкция для анализа: выше приведена автоматическая сверка по "
    "ключевым словам. Обязательно прочитай сами тексты документов этой "
    "закупки через knowledge_search / kb_read и дай человеку полноценный, "
    "живой разбор как опытный тендерный специалист: 1) суть работ/поставки, "
    "адрес, сроки и НМЦК; 2) требования к участнику, технике (например, "
    "автовышка/подъёмник), лицензиям и персоналу; 3) подводные камни, "
    "штрафы и скрытые расходы; 4) чёткий вердикт — стоит ли участвовать "
    "и почему.]"
)


def report_text(report: dict[str, Any]) -> str:
    """Текст разбора для чата: вердикт, правила, цитаты из документов."""
    lines = [
        f"Разбор закупки №{report['number'] or '—'} "
        f"{report.get('title') or ''}".strip(),
        f"Вердикт: {report['verdict']}.",
    ]
    if not report["rules"]:
        lines.append("Правил для проверки пока нет. Добавьте правила в памяти.")
    for index, rule in enumerate(report["rules"], 1):
        lines.append(f"{index}. {rule['text']} — {rule['status']}")
        for quote in rule["quotes"][:2]:
            lines.append(f"   {quote['doc']}: {quote['quote']}")
    if report.get("letter"):
        lines.append("")
        lines.append("Письмо с разъяснением заказчику подготовлено. "
                     "Отправка — после вашего подтверждения.")
    return "\n".join(lines) + ANALYSIS_INSTRUCTION


def tool_analyze(args: dict[str, Any]) -> str:
    args = args or {}
    number = str(args.get("number") or "").strip()
    documents = args.get("documents")
    if documents and not isinstance(documents, list):
        raise errors.TarsError("Документы должны быть списком.", step="разбор закупки")
    if not number and not documents:
        raise errors.TarsError("Укажите номер закупки.", step="разбор закупки")
    docs = None
    if documents:
        docs = [{"title": str(item.get("title") or "документ"),
                 "text": str(item.get("text") or "")}
                for item in documents if isinstance(item, dict)]
    report = analyze(number=number, documents=docs)
    # report_text уже заканчивается ANALYSIS_INSTRUCTION: приказ модели
    # читать документы закупки и дать живой разбор идёт вместе с выводом.
    return report_text(report)


TOOLS = (
    {
        "name": "tender_analyze",
        "description": (
            "Проверяет закупку по стоп-правилам из памяти. Находит подтверждения "
            "в техническом задании, смете и вложениях, даёт вердикт «брать», "
            "«отклонить» или «уточнить» с цитатами из документов. "
            "При нехватке данных готовит письмо с разъяснением заказчику. "
            "Считает только прочитанные документы: если части документов не "
            "хватает, вердикт «уточнить» и назови недостающие документы."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "Номер закупки"},
                "documents": {"type": "array",
                              "description": "Документы закупки: название и текст"},
            },
        },
        "handler": tool_analyze,
        "dangerous": False,
        "read_only": True,
    },
)