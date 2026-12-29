"""Проверки этапа 11: группы инструментов, инструмент skill, тихий хук RAG.

Тест работает без провайдеров модели: схемы, группы и обработчик skill
берём прямо из реестра, хук базы знаний вызываем функцией. Настройки,
навык и строки базы знаний убираем за собой.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    agent,
    config,
    db,
    knowledge,
    memory,
    models_catalog,
    tools,
)

# Редкое слово: по нему документ точно находится в индексе.
RARE_WORD = "электромонтажноеслово"
# Модель, которой нет в кэше каталога.
GHOST_MODEL = "модель-вне-кэша-проверки"


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        mark = "ок  " if condition else "ПРОВАЛ"
        print(f"{mark}: {message}")
        if not condition:
            self.failures.append(message)
        return condition


def names(schemas: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("function", {}).get("name") or "") for item in schemas]


def setting(key: str) -> str | None:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    return None if row is None else str(row.get("value") or "")


def set_setting(key: str, value: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
    )


def restore(key: str, value: str | None) -> None:
    if value is None:
        db.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        set_setting(key, value)


def check_groups(checks: Checks) -> None:
    print("== Группы по теме запроса")
    groups = tools.topic_groups("найди закупки на кондиционеры")
    checks.ok("tenders" in groups, f"«закупки» открыли tenders: {sorted(groups)}")
    checks.ok("mail" not in groups, "«закупки» не открыли почту")
    checks.ok(
        "mail" in tools.topic_groups("проверь почту и письма"),
        "«проверь почту» открыло mail",
    )
    checks.ok(not tools.topic_groups("привет, как дела"),
              "нейтральная реплика не открывает группы")
    checks.ok("stock" in tools.topic_groups("сверь смету со складом")
              and "docs" in tools.topic_groups("сверь смету со складом"),
              "«сверь смету со складом» открыло склад и документы")

    print("== Схемы хода")
    tender = names(tools.REGISTRY.schemas_for("найди закупки на кондиционеры"))
    checks.ok("rostender_search" in tender and "tender_analyze" in tender,
              "схема по закупкам содержит инструменты РосТендера")
    mail_in_tender = [item for item in tender if "mail" in item]
    checks.ok(not mail_in_tender, f"схема по закупкам без почты: {mail_in_tender}")

    sticky = names(tools.REGISTRY.schemas_for("", ["mail_send"]))
    checks.ok("mail_send" in sticky and "mail_check" in sticky,
              "«липкая» группа открыта по использованному инструменту")
    for name in ("read_file", "write_file", "shell", "knowledge_search", "skill",
                 "select_model"):
        checks.ok(name in sticky, f"ядро всегда в схемах: {name}")

    print("== Группа инструмента по имени")
    cases = (
        ("rostender_search", "tenders"),
        ("tender_analyze", "tenders"),
        ("mail_send", "mail"),
        ("stock_list", "stock"),
        ("employee_list", "staff"),
        ("org_get", "staff"),
        ("stamp_setup", "staff"),
        ("doc_create", "docs"),
        ("chart_create", "docs"),
        ("zip_pack", "docs"),
        ("template_add", "docs"),
        ("image_generate", "docs"),
        ("watch_add", "schedule"),
    )
    for name, group in cases:
        checks.ok(tools.group_for_tool(name) == group,
                  f"группа «{name}» = «{group}»")


def check_skill(checks: Checks) -> int | None:
    print("== Инструмент skill")
    skill_id = memory.save_skill(
        "Проверка навыка групп", "Шаг 1: прочитай документ.\nШаг 2: сверь сумму."
    )
    result = tools.REGISTRY.execute(
        "skill", {"id": "Проверка навыка групп"}, mode="do"
    )
    checks.ok(
        result.status == "ok" and "Навык «Проверка навыка групп»" in result.output
        and "Шаг 2: сверь сумму." in result.output,
        f"skill отдал тело навыка по имени: {result.status}",
    )
    result = tools.REGISTRY.execute("skill", {"id": str(skill_id)}, mode="do")
    checks.ok("Шаг 1: прочитай документ." in result.output,
              "skill отдал тело навыка по номеру")
    result = tools.REGISTRY.execute("skill", {"id": "такого навыка нет"}, mode="do")
    checks.ok(result.status == "error" and "Проверка навыка групп" in result.output,
              "skill назвал доступные навыки, когда нужный не найден")
    result = tools.REGISTRY.execute("skill", {"id": "проверка"}, mode="do")
    checks.ok("Шаг 2: сверь сумму." in result.output,
              "skill нашёл навык по части имени")
    return skill_id


def check_model(checks: Checks) -> None:
    print("== Текущая модель без молчаливой подмены")
    set_setting("model_id", GHOST_MODEL)
    checks.ok(models_catalog.current_model_id() == GHOST_MODEL,
              "сохранённая модель вернулась как есть")
    checks.ok(setting("model_id") == GHOST_MODEL,
              "settings.model_id не перезаписан")
    checks.ok(callable(models_catalog.fallback_model),
              "fallback_model осталась в файле для совместимости")


def check_kb_hook(checks: Checks, last_kb: int) -> list[Path]:
    print("== Тихий хук базы знаний")
    body = (
        f"Договор подряда. Исполнитель обязан работать с {RARE_WORD}. "
        "Сумма договора: 100000 рублей, срок: 30 дней."
    )
    item = knowledge.add_file(
        "проверка-хука-групп.txt", body.encode("utf-8"),
        title="Договор проверки хука",
    )
    files = [Path(str(item["file_path"]))]
    note = agent.knowledge_note(f"что у нас в договоре про {RARE_WORD}?")
    checks.ok(agent.KB_HOOK_NOTE in note,
              "хук добавил блок «Найдено в ваших документах»")
    checks.ok(RARE_WORD in note, "хук отдал фрагмент с редким словом")
    checks.ok("Договор проверки хука" in note, "хук назвал документ")
    snippet = note.split("\n")[1] if "\n" in note else note
    checks.ok(len(snippet) <= agent.KB_SNIPPET_LIMIT + 200,
              f"фрагмент короткий: {len(snippet)} знаков")

    checks.ok(agent.knowledge_note("создай папку для отчетов") == "",
              "без слов темы документов хук молчит")
    checks.ok(agent.knowledge_note("привет") == "",
              "пустой запрос хук молчит")
    checks.ok("kb_read" in agent.knowledge_note("мои документы")
              or agent.knowledge_note("мои документы") == "",
              "запрос «мои документы» либо отдал блок, либо база пуста")
    return files


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    knowledge.ensure_index()
    checks = Checks()
    saved_model = setting("model_id")
    last_kb = int(db.scalar("SELECT MAX(id) FROM kb_items") or 0)
    skill_id: int | None = None
    files: list[Path] = []

    try:
        check_groups(checks)
        skill_id = check_skill(checks)
        check_model(checks)
        files = check_kb_hook(checks, last_kb)
    finally:
        restore("model_id", saved_model)
        if skill_id is not None:
            memory.delete_skill(skill_id)
        db.execute("DELETE FROM kb_items WHERE id > ?", (last_kb,))
        db.execute("DELETE FROM kb_fts WHERE rowid > ?", (last_kb,))
        for path in files:
            try:
                path.unlink()
            except OSError:
                pass

    if checks.failures:
        print("\nПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("\nВСЕ ПРОВЕРКИ ГРУПП ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())