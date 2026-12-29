"""Проверка этапа 13: список задач чата, загрузка папки и порции документов.

Тест работает без провайдеров модели: обработчики инструментов вызываются
напрямую через реестр. Настройка workspace_dirs, временная папка, список
задач и добавленные документы удаляются после прогона.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, errors, memory, tools, workspace  # noqa: E402

CHAT = 4242
OTHER_CHAT = 4243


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


def run_tool(name: str, args: dict[str, Any]) -> str:
    """Вызывает обработчик инструмента из реестра и возвращает текст ответа."""
    tool = tools.REGISTRY.get(name)
    if tool is None:
        raise RuntimeError(f"инструмент «{name}» не зарегистрирован")
    return str(tool.handler(dict(args)))


def error_text(action: Callable[[], Any], note: str) -> str:
    """Текст отказа: инструмент обязан объяснить причину по-русски."""
    try:
        result = action()
    except errors.TarsError as exc:
        return exc.message
    except Exception as exc:  # noqa: BLE001 - отказ может прийти любым сбоем
        raise RuntimeError(f"{note}: отказ пришёл не как TarsError: {exc!r}") from exc
    raise RuntimeError(f"{note}: инструмент не отказал, а ответил: {str(result)[:200]}")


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


def cleanup() -> None:
    """Убирает за собой: список задач двух чатов и документы этого теста."""
    db.execute("DELETE FROM chat_todos WHERE chat_id IN (?, ?)", (CHAT, OTHER_CHAT))
    db.execute(
        "DELETE FROM kb_fts WHERE rowid IN "
        "(SELECT id FROM kb_items WHERE title LIKE 'stage13%')"
    )
    db.execute("DELETE FROM kb_items WHERE title LIKE 'stage13%'")
    for path in (config.DATA_DIR / "kb").glob("stage13*"):
        path.unlink(missing_ok=True)


def main() -> int:
    config.ensure_dirs()
    checks = Checks()
    temp_root = Path(tempfile.mkdtemp(prefix="tars_stage13_"))
    work = temp_root / "закупка"
    work.mkdir()
    (work / "stage13_первый.txt").write_text(
        "Договор поставки\nСумма: 100000 рублей\nСрок: 30 дней", encoding="utf-8"
    )
    (work / "stage13_второй.txt").write_text(
        "Смета\nКабель 10 мм, количество 100", encoding="utf-8"
    )
    (work / "stage13_прочий.bin").write_bytes(b"\x00\x01\x02")
    # Для порций чтения: строка из 100 цифр, срез легко проверить.
    digits = "".join(str(i % 10) for i in range(100))
    (work / "stage13_срез.txt").write_text(digits, encoding="utf-8")
    cleanup()
    saved_dirs = setting(workspace.DIRS_KEY)
    saved_mode = setting(workspace.MODE_KEY)
    set_setting(workspace.DIRS_KEY, json.dumps([str(work)], ensure_ascii=False))
    set_setting(workspace.MODE_KEY, workspace.MODE_SELF)
    print(f"рабочая папка теста: {work}")
    try:
        # Список задач: запись, отметки и изоляция по чату.
        answer = run_tool("todo_write", {
            "chat_id": CHAT,
            "items": ["разобрать папку", {"text": "сделать КП", "done": True}],
        })
        checks.ok(
            "- [ ] разобрать папку" in answer and "- [x] сделать КП" in answer
            and "Задач в списке: 2" in answer,
            f"todo_write: {answer.splitlines()[0]}",
        )
        answer = run_tool("todo_read", {"chat_id": CHAT})
        checks.ok("- [x] сделать КП" in answer and "Осталось: 1" in answer,
                  f"todo_read: {answer.splitlines()[0]}")
        answer = run_tool("todo_read", {"chat_id": OTHER_CHAT})
        checks.ok("Список задач пуст" in answer,
                  f"todo_read чужого чата: {answer}")
        message = error_text(lambda: run_tool("todo_write", {"items": ["тест"]}),
                             "todo_write без чата")
        checks.ok("чат" in message, f"todo_write без чата: {message}")
        # Перезапись: старый план уходит, новый встаёт.
        run_tool("todo_write", {"chat_id": CHAT,
                                "items": ["шаг один", "шаг два"]})
        answer = run_tool("todo_read", {"chat_id": CHAT})
        checks.ok(
            "разобрать папку" not in answer and "шаг два" in answer,
            "todo_write перезаписывает список, а не дополняет",
        )

        # Загрузка папки в базу знаний: два читаемых, один неподдерживаемый.
        answer = run_tool("kb_ingest_folder", {"path": str(work),
                                               "chat_id": CHAT})
        checks.ok(
            "Загружено: 3" in answer and "пропущено: 1" in answer
            and "уже было: 0" in answer and "символов:" in answer,
            f"kb_ingest_folder: {answer.splitlines()[0]}",
        )
        checks.ok("stage13_прочий.bin" in answer,
                  "kb_ingest_folder называет пропущенный файл")
        # Повторный запуск: документы уже есть, новых копий нет.
        answer = run_tool("kb_ingest_folder", {"path": str(work),
                                               "chat_id": CHAT})
        checks.ok(
            "уже было: 3" in answer and "Загружено: 0" in answer,
            f"kb_ingest_folder повторно: {answer.splitlines()[0]}",
        )

        # Большие документы: порции и продолжение со следующего offset.
        answer = run_tool("doc_read_file", {
            "path": str(work / "stage13_срез.txt"), "offset": 10, "limit": 20,
        })
        checks.ok(
            digits[10:30] in answer and "символы 10-30 из 100" in answer
            and "offset 30" in answer,
            f"doc_read_file offset/limit: {answer.splitlines()[0]}",
        )
        answer = run_tool("doc_read_file",
                          {"path": str(work / "stage13_срез.txt")})
        checks.ok(
            "Файл «stage13_срез.txt»" in answer and digits in answer,
            "doc_read_file без offset читает файл целиком",
        )

        # Защита рабочей папки: путь вне корней получает подсказку.
        message = error_text(
            lambda: run_tool("kb_ingest_folder",
                             {"path": str(temp_root / "вне")}),
            "kb_ingest_folder вне корней",
        )
        checks.ok(
            "вне разрешённых рабочих папок" in message
            and "работай с папкой" in message,
            f"kb_ingest_folder вне корней: {message.splitlines()[0]}",
        )

        # Системный промпт: четыре новых правила на месте.
        prompt = memory.build_system_prompt()
        for word in ("точь-в-точь", "todo_write", "kb_ingest_folder",
                     "не найдено"):
            checks.ok(word in prompt, f"промпт содержит «{word}»")
    finally:
        restore(workspace.DIRS_KEY, saved_dirs)
        restore(workspace.MODE_KEY, saved_mode)
        cleanup()
        shutil.rmtree(temp_root, ignore_errors=True)

    if checks.failures:
        print("ПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())