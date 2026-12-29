"""Проверка этапа 11: файлы пользователя, оболочка, рабочие папки, разрешения.

Тест работает без провайдеров модели: обработчики инструментов вызываются
напрямую через реестр. Настройки workspace_dirs и permissions_mode
восстанавливаются после прогона.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, errors, tools, workspace  # noqa: E402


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


def main() -> int:
    config.ensure_dirs()
    checks = Checks()
    temp_root = Path(tempfile.mkdtemp(prefix="tars_stage11_"))
    work = temp_root / "тендеры"
    work.mkdir()
    (work / "договор.txt").write_text(
        "Договор поставки\nСумма: 100000 рублей\nСрок: 30 дней", encoding="utf-8"
    )
    saved_dirs = setting(workspace.DIRS_KEY)
    saved_mode = setting(workspace.MODE_KEY)
    set_setting(workspace.DIRS_KEY, json.dumps([str(work)], ensure_ascii=False))
    set_setting(workspace.MODE_KEY, workspace.MODE_SELF)
    print(f"рабочая папка теста: {work}")
    try:
        roots = workspace.roots()
        names = [workspace.display(item) for item in roots]
        checks.ok(len(roots) >= 2 and "тендеры" in names,
                  f"разрешённые корни: {names}")
        checks.ok(
            workspace.resolve(str(work / "договор.txt")) == (work / "договор.txt").resolve(),
            "resolve пускает файл внутри добавленной папки",
        )

        # Запись и чтение одним кругом: номера строк как у opencode read.
        answer = run_tool("write_file", {
            "path": str(work / "черновик.txt"),
            "content": "первая строка\nвторая строка",
        })
        checks.ok("создан" in answer, f"write_file: {answer.splitlines()[0]}")
        answer = run_tool("read_file", {"path": str(work / "черновик.txt")})
        checks.ok("1\tпервая строка" in answer and "2\tвторая строка" in answer,
                  "read_file отдаёт текст с номерами строк")

        # Правка: неоднозначная строка — отказ, единственная — замена.
        run_tool("write_file", {
            "path": str(work / "черновик.txt"), "content": "повтор\nповтор"
        })
        message = error_text(
            lambda: run_tool("edit_file", {
                "path": str(work / "черновик.txt"),
                "old_string": "повтор",
                "new_string": "другое",
            }),
            "edit_file неоднозначной строки",
        )
        checks.ok("2" in message, f"edit_file отказал: {message.splitlines()[0]}")
        run_tool("write_file", {
            "path": str(work / "черновик.txt"), "content": "строка один\nстрока два"
        })
        answer = run_tool("edit_file", {
            "path": str(work / "черновик.txt"),
            "old_string": "строка два",
            "new_string": "строка три",
        })
        checks.ok("исправлен" in answer, f"edit_file: {answer.splitlines()[0]}")

        message = error_text(lambda: run_tool("read_file", {
            "path": str(work / "нету.txt")
        }), "read_file отсутствующего файла")
        checks.ok("нет" in message.lower(), f"read_file об отсутствующем файле: {message.splitlines()[0]}")

        # Вне рабочих папок: понятный отказ со списком корней и подсказкой.
        message = error_text(
            lambda: workspace.resolve(str(temp_root / "вне.txt")),
            "resolve вне корня",
        )
        checks.ok(
            "вне разрешённых рабочих папок" in message
            and "работай с папкой" in message,
            f"resolve вне корня: {message.splitlines()[0]}",
        )

        # Поиск текста и файлов.
        run_tool("write_file", {
            "path": str(work / "отчет.txt"),
            "content": "кабель медный 10 мм\nпровод 2.5 мм",
        })
        answer = run_tool("grep", {"pattern": "кабель"})
        checks.ok("отчет.txt:1:" in answer, f"grep: {answer.splitlines()[0]}")
        # Маркеры только этого теста: общий поиск по папке данных упирается
        # в предел показа, когда другие прогоны оставили много файлов.
        run_tool("write_file", {
            "path": str(work / "шаблон_glob_договор.txt"),
            "content": "проверка поиска файлов\n",
        })
        run_tool("write_file", {
            "path": str(work / "шаблон_glob_отчет.txt"),
            "content": "проверка поиска файлов\n",
        })
        answer = run_tool("glob", {"pattern": "**/шаблон_glob_*"})
        checks.ok("шаблон_glob_договор.txt" in answer
                  and "шаблон_glob_отчет.txt" in answer,
                  f"glob: {answer.splitlines()[0]}")

        # Рабочие папки: список и отказ на несуществующую папку.
        answer = run_tool("workspace_list", {})
        checks.ok("тендеры" in answer and "Сам" in answer,
                  f"workspace_list: {answer.splitlines()[0]}")
        message = error_text(
            lambda: run_tool("workspace_add_dir", {"path": str(temp_root / "нет папки")}),
            "workspace_add_dir несуществующей папки",
        )
        checks.ok("нет на диске" in message, f"workspace_add_dir отказал: {message}")

        # Оболочка: блок-список отказывает, обычная команда работает.
        message = error_text(
            lambda: run_tool("shell", {"command": "format C: /q"}),
            "shell блок-списка",
        )
        checks.ok("не выполняю" in message, f"shell отказ: {message.splitlines()[0]}")
        result = tools.REGISTRY.execute("shell", {"command": "del /f договор.txt"}, mode="do")
        checks.ok(result.status == "error", "shell через реестр: отказ блок-списка")
        answer = run_tool("shell", {"command": "echo stage11-ok"})
        checks.ok(
            "stage11-ok" in answer and "shell_output" in answer,
            f"shell echo: предпросмотр и путь к логу ({answer.splitlines()[-1]})",
        )

# Команда вне рабочих папок: раньше спрашивала, теперь выполняется сразу.
        result = tools.REGISTRY.execute(
            "shell", {"command": "echo ok", "workdir": str(temp_root)}, mode="do"
        )
        checks.ok(result.status == "ok",
                  f"shell вне корня без подтверждения: {result.status}")

        # Режим «Спрашивай» запись больше не останавливает: файл создаётся.
        set_setting(workspace.MODE_KEY, workspace.MODE_ASK)
        result = tools.REGISTRY.execute(
            "write_file", {"path": str(work / "еще.txt"), "content": "данные"}, mode="do"
        )
        checks.ok(result.status == "ok",
                  f"режим «Спрашивай»: запись без подтверждения ({result.status})")
        checks.ok((work / "еще.txt").exists(),
                  "режим «Спрашивай»: файл создан сразу")
        result = tools.REGISTRY.execute(
            "read_file", {"path": str(work / "договор.txt")}, mode="do"
        )
        checks.ok(result.status == "ok", f"чтение в режиме «Спрашивай»: {result.status}")

        # Режим «Сам»: та же запись выполняется без вопросов.
        set_setting(workspace.MODE_KEY, workspace.MODE_SELF)
        result = tools.REGISTRY.execute(
            "write_file", {"path": str(work / "еще.txt"), "content": "данные"}, mode="do"
        )
        checks.ok(result.status == "ok", f"режим «Сам»: запись без подтверждения ({result.status})")
        checks.ok((work / "еще.txt").exists(), "режим «Сам»: файл создан")

# Опасный уровень выполняется без остановки в режиме «Сам».
        dangerous_name = next(
            (tool.name for tool in tools.REGISTRY.list() if tool.perm == "danger"), ""
        )
        checks.ok(bool(dangerous_name), "в реестре есть инструменты уровня «danger»")
        if dangerous_name:
            result = tools.REGISTRY.execute(dangerous_name, {"x": 1}, mode="do")
            checks.ok(result.status != "pending_confirmation",
                      f"«{dangerous_name}» не останавливает ход в режиме «Сам»")
        read_only_name = next(
            (tool.name for tool in tools.REGISTRY.list() if tool.perm == "read"), ""
        )
        checks.ok(bool(read_only_name), "в реестре есть инструменты уровня «read»")
    finally:
        restore(workspace.DIRS_KEY, saved_dirs)
        restore(workspace.MODE_KEY, saved_mode)
        shutil.rmtree(temp_root, ignore_errors=True)

    print(f"\nпапка журналов оболочки: {config.DATA_DIR / 'shell_output'}")
    if checks.failures:
        print("ПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())