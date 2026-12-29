"""Проверка этапа 13: экспорт чатов и сессий в Markdown.

Тест работает без провайдеров модели: чаты и сообщения вставляются прямо в базу,
файл markdown собирается модулем tars.export и отдаётся тестовым сервером.
Созданные чаты, сообщения и файлы удаляются после прогона.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from tars import config, connect, db, export  # noqa: E402
from tars.server import routes_export  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> bool:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)
    return condition


def make_chat(title: str, mode: str = "do", depth: str = "fast") -> dict:
    """Вставляет чат с перепиской: вопрос с вложениями, ответ, вызов инструмента."""
    chat_id = db.execute(
        "INSERT INTO chats (title, mode, depth, model_id) VALUES (?, ?, ?, ?)",
        (title, mode, depth, "тест-модель"),
    )
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,)) or {}
    long_result = "я" * 600
    db.execute(
        "INSERT INTO messages (chat_id, role, content, attachments) "
        "VALUES (?, 'user', ?, ?)",
        (chat_id, "Составь смету на кабель", db.dumps(["договор.pdf", "фото.png"])),
    )
    db.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, 'assistant', ?)",
        (chat_id, "Смета готова: 120000 рублей."),
    )
    db.execute(
        "INSERT INTO messages (chat_id, role, content, tool_name, tool_args, "
        "tool_result) VALUES (?, 'tool', ?, 'search', ?, ?)",
        (chat_id, long_result, db.dumps({"query": "кабель"}), long_result),
    )
    return row


def main() -> int:
    config.ensure_dirs()
    temp_root = Path(tempfile.mkdtemp(prefix="tars_stage13_"))
    first = make_chat("Договор: смета?")
    second = make_chat("Второй чат для экспорта")
    print(f"чаты для проверки: id={first['id']}, id={second['id']}")
    try:
        # --- Markdown одного чата ---
        text = export.chat_markdown(first)
        print("--- начало файла ---")
        print(text)
        print("--- конец файла ---")
        check(text.startswith("# Договор: смета?"),
              "chat_markdown начинается с названия чата")
        check("Создан: " in text and "Модель: тест-модель" in text
              and "Режим: Сделай" in text and "Анализ: Быстрый" in text,
              "мета чата показывает дату создания, модель и режим")
        check("**Вы** (" in text and "Составь смету на кабель" in text,
              "сообщение пользователя помечено «Вы» со временем")
        check("**ТАРС**: Смета готова" in text,
              "ответ агента помечен «ТАРС»")
        check('**Инструмент** `search` — готово' in text,
              "вызов инструмента показан именем и статусом")
        check("договор.pdf" in text and "фото.png" in text
              and "Вложения:" in text,
              "вложения перечислены именами")
        check("…обрезка" in text and "я" * 500 in text,
              "длинный результат инструмента обрезан с пометкой")
        check(text.count("обрезка") == 1,
              "обрезка отмечена один раз на чат")

        # --- Имя файла ---
        name = export.file_name("договор: смета? * |")
        check(name.endswith(".md") and name.startswith("ТАРС — ")
              and not set(':*?"<>|') & set(name),
              f"имя файла безопасно для Windows: {name}")
        check(export.file_name("   ").endswith("переписка.md"),
              "пустое название чата не ломает имя файла")

        # --- Все чаты ---
        every = export.all_chats_markdown()
        check("Договор: смета?" in every and "Второй чат для экспорта" in every,
              "файл всех чатов содержит оба тестовых чата")
        check(every.count("# ") >= 2,
              "у каждого чата в файле свой заголовок")

        # --- HTTP ---
        from tars.server.app import create_app

        app = create_app()
        port = config.find_free_port()
        config.ACTIVE_PORT = port
        url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host=config.HOST, port=port, log_level="error")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=url, timeout=30) as client:
                for _ in range(80):
                    try:
                        if client.get("/api/health", timeout=5).status_code == 200:
                            break
                    except httpx.HTTPError:
                        time.sleep(0.25)

                one = client.get(f"/api/chats/{first['id']}/export.md")
                header = one.headers.get("content-disposition", "")
                check(one.status_code == 200
                      and "text/markdown" in one.headers.get("content-type", ""),
                      "GET /api/chats/{id}/export.md отдаёт markdown")
                check("attachment" in header
                      and "filename*=UTF-8''" in header,
                      "файл уходит как вложение с именем в UTF-8")
                check("Договор: смета?" in one.text,
                      "ответ export.md содержит переписку чата")

                every = client.get("/api/chats/export.md")
                check(every.status_code == 200
                      and "text/markdown" in every.headers.get("content-type", "")
                      and "Второй чат для экспорта" in every.text,
                      "GET /api/chats/export.md отдаёт все чаты одним файлом")

                missing = client.get("/api/chats/9999999/export.md")
                check(missing.status_code == 400,
                      "экспорт несуществующего чата отвечает отказом")

                target = temp_root / "переписка чата.md"
                saved = client.post(f"/api/chats/{first['id']}/export/save",
                                    json={"path": str(target)})
                check(saved.status_code == 200 and saved.json().get("ok"),
                      "POST save с компьютера сохраняет файл")
                check(Path(saved.json().get("path", "")).exists(),
                      "POST save возвращает путь к файлу")
                check(target.exists()
                      and "Договор: смета?" in target.read_text(encoding="utf-8"),
                      "сохранённый файл содержит переписку")

                no_path = client.post(f"/api/chats/{first['id']}/export/save",
                                      json={"path": ""})
                check(no_path.status_code == 400,
                      "save без пути отвечает отказом")

                # Нелокальный запрос мимо промежуточного слоя: Request = None.
                try:
                    routes_export.save_chat_export(
                        first["id"], {"path": str(temp_root / "чужой.md")}, None
                    )
                    refused = None
                except HTTPException as exc:
                    refused = exc
                check(refused is not None and refused.status_code == 403,
                      "save с чужого адреса получает отказ 403")
                check(not (temp_root / "чужой.md").exists(),
                      "файл с чужого адреса не создан")

                # Через сервер: телефон с токеном проходит так же, как хозяин.
                lan = connect.local_ips()
                if lan:
                    login = client.post("/api/connect/pin/login",
                                        json={"code": connect.ensure_pin()})
                    token = login.json().get("token", "")
                    remote_url = f"http://{lan[0]}:{port}"
                    phone_file = temp_root / "с телефона.md"
                    with httpx.Client(base_url=remote_url, timeout=30) as remote:
                        answer = remote.post(
                            f"/api/chats/{first['id']}/export/save",
                            json={"path": str(phone_file)},
                            headers={"X-TARS-Token": token},
                        )
                    check(answer.status_code == 200,
                          "save с телефона по токену работает, как у хозяина")
                    check(phone_file.exists(),
                          "файл с токеном сохранён")
                else:
                    print("пропуск: адресов локальной сети нет")
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    finally:
        for row in (first, second):
            db.execute("DELETE FROM messages WHERE chat_id = ?", (row["id"],))
            db.execute("DELETE FROM chats WHERE id = ?", (row["id"],))
        shutil.rmtree(temp_root, ignore_errors=True)

    if FAILURES:
        print("\nПРОВАЛ:")
        for item in FAILURES:
            print(f" - {item}")
        return 1
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())