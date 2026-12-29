"""Проверка инструментов чата: skill_add и пути вложений."""

from __future__ import annotations

import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from tars import attachments, config, db  # noqa: E402
from tars.skill_setup_tools import _raw_url, tool_add_skill  # noqa: E402
from tars.server import routes_system  # noqa: E402

SKILL_TEXT = """# Проверка сметы

Навык для проверки: складывай суммы, не придумывай цены.
"""


class FileHandler(BaseHTTPRequestHandler):
    """Отдаёт SKILL.md как обычный текст (это raw-ссылка, без разметки)."""

    def log_message(self, *args) -> None:  # тишина в консоли
        return

    def do_GET(self) -> None:
        data = SKILL_TEXT.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def use_temp_data() -> Path:
    """Переносит папку данных во временную, чтобы не трогать рабочую."""
    folder = Path(tempfile.mkdtemp(prefix="tars_setup_"))
    config.DATA_DIR = folder
    config.DB_PATH = folder / "tars.db"
    config.SECRET_KEY_PATH = folder / "secret.key"
    config.LOG_PATH = folder / "tars_error.log"
    db.reset()
    return folder


def main() -> int:
    folder = use_temp_data()
    failures: list[str] = []
    app = FastAPI(title="TARS-test", version=config.APP_VERSION)
    app.include_router(routes_system.router, prefix="/api")
    client = TestClient(app)

    files = HTTPServer(("127.0.0.1", 0), FileHandler)
    threading.Thread(target=files.serve_forever, daemon=True).start()

    # Ссылку на страницу файла GitHub превращаем в raw сами: хост github.com
    # в проверке не поднять, поэтому адрес локальный, а превращение смотрим отдельно.
    skill_page = f"http://127.0.0.1:{files.server_address[1]}/user/repo/blob/main/SKILL.md"
    skill_raw = f"http://127.0.0.1:{files.server_address[1]}/SKILL.md"

    try:
        # 0. Ссылка на страницу файла GitHub превращается в raw-ссылку.
        page = "https://github.com/user/repo/blob/main/SKILL.md"
        raw = _raw_url(page)
        print(f"ссылка GitHub: {page} -> {raw}")
        if raw != "https://raw.githubusercontent.com/user/repo/main/SKILL.md":
            failures.append("ссылка на страницу файла GitHub не превращена в raw")

        # 1. skill_add: ссылка на страницу GitHub и raw-ссылка.
        for url in (skill_page, skill_raw):
            answer = tool_add_skill({"url": url})
            print(f"skill_add: {answer}")
            if "Проверка сметы" not in answer:
                failures.append("skill_add не назвал навык по заголовку")
            if "Память и навыки" not in answer or "/skills" not in answer:
                failures.append("skill_add не сказал, где найти навык")
        saved = db.fetch_all("SELECT name, content FROM skills ORDER BY id")
        print(f"skills: {[item['name'] for item in saved]}")
        if len(saved) != 1:
            failures.append("skill_add создал второй навык с тем же именем")
        elif saved[0]["name"] != "Проверка сметы" or "# Проверка" not in saved[0]["content"]:
            failures.append("skill_add сохранил не тот текст навыка")

        # 2. skill_add без ссылки.
        try:
            tool_add_skill({"url": ""})
            failures.append("skill_add принял пустую ссылку")
        except Exception as exc:  # noqa: BLE001 - ждём TarsError
            print(f"отказ skill_add: {exc}")
            if "ссылку" not in str(exc).lower():
                failures.append("в отказе skill_add нет требования ссылки")

        # 3. Вложения: путь файла на диске попадает в текст для модели.
        source = folder / "photo.jpg"
        source.write_bytes(b"\xff\xd8\xff\xd9")
        note = attachments.prepare(3, [str(source)])
        text = note.text("Что на фото?")
        saved_path = config.DATA_DIR / "uploads" / "3" / "photo.jpg"
        print(f"вложение: {text}")
        if f"файл на диске: {saved_path}" not in text:
            failures.append("в строке вложения нет пути файла на диске")

        # 4. Инструмент виден в реестре и в маршруте.
        names = [tool.name for tool in registry_tools()]
        print(f"реестр: skill_add -> {'skill_add' in names}")
        if "skill_add" not in names:
            failures.append("инструмента skill_add нет в реестре")
        item = next((tool for tool in registry_tools() if tool.name == "skill_add"), None)
        if item is not None and (item.read_only or item.dangerous):
            failures.append("инструмент skill_add помечен неверно")
        response = client.get("/api/tools")
        print(f"GET /api/tools: {response.status_code}")
        listed = [item["name"] for item in response.json()["tools"]]
        if "skill_add" not in listed:
            failures.append("skill_add не виден в /api/tools")
    finally:
        files.shutdown()
        db.execute("DELETE FROM skills")
        shutil.rmtree(folder, ignore_errors=True)

    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nПРОВЕРКА ИНСТРУМЕНТОВ ЧАТА ПРОЙДЕНА")
    return 0


def registry_tools() -> list:
    from tars import tools

    return tools.REGISTRY.list()


if __name__ == "__main__":
    raise SystemExit(main())
