"""Проверка установки MCP-сервера из репозитория: скачивание, запуск, stdio.

Фикстура собирается на диске, пакуется в архив и отдаётся локальным
сервером на порту 8046 по такому же пути, как codeload.github.com.
Доступ в интернет для проверки не нужен.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from tars import config, db, errors, mcp_client, mcp_install, mcp_setup, mcp_stdio, tools  # noqa: E402
from tars.mcp_install import tool_install_server  # noqa: E402
from tars.server import routes_mcp  # noqa: E402

SOURCE_PORT = 8046

PY_SERVER = '''# -*- coding: utf-8 -*-
"""Проверочный MCP-сервер на stdio: initialize, tools/list, tools/call."""
import json
import sys

TOOLS = [{
    "name": "echo",
    "description": "Повторяет переданный текст.",
    "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
}]


def send(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\\n")
    sys.stdout.flush()


def answer(message):
    method = message.get("method")
    if method == "initialize":
        return {"protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1.0.0"}}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        params = message.get("params") or {}
        text = str((params.get("arguments") or {}).get("text") or "")
        return {"content": [{"type": "text", "text": "эхо: " + text}],
                "isError": False}
    raise ValueError("нет метода " + str(method))


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        if "id" not in message:
            continue
        try:
            result = answer(message)
        except Exception as exc:  # noqa: BLE001 - отчёт клиенту
            send({"jsonrpc": "2.0", "id": message["id"],
                  "error": {"code": -32601, "message": str(exc)}})
            continue
        send({"jsonrpc": "2.0", "id": message["id"], "result": result})


if __name__ == "__main__":
    main()
'''

PY_PROJECT = '''[project]
name = "fixture-mcp"
version = "0.1.0"
description = "Проверочный MCP-сервер"
requires-python = ">=3.9"

[project.scripts]
fixture-mcp = "server:main"
'''

NODE_SERVER = '''# Проверочный MCP-сервер на stdio.
const readline = require("readline");

const TOOLS = [{
  name: "echo",
  description: "Повторяет переданный текст.",
  inputSchema: {type: "object", properties: {text: {type: "string"}}},
}];

function send(payload) {
  process.stdout.write(JSON.stringify(payload) + "\\n");
}

function answer(message) {
  const method = message.method;
  if (method === "initialize") {
    return {protocolVersion: "2025-03-26", capabilities: {tools: {}},
            serverInfo: {name: "fixture-node", version: "1.0.0"}};
  }
  if (method === "tools/list") {
    return {tools: TOOLS};
  }
  if (method === "tools/call") {
    const text = String((message.params || {}).arguments?.text || "");
    return {content: [{type: "text", text: "эхо: " + text}], isError: false};
  }
  throw new Error("нет метода " + method);
}

const rl = readline.createInterface({input: process.stdin});
rl.on("line", (line) => {
  const text = String(line || "").trim();
  if (!text) return;
  let message;
  try {
    message = JSON.parse(text);
  } catch (error) {
    return;
  }
  if (message.id === undefined) return;
  try {
    send({jsonrpc: "2.0", id: message.id, result: answer(message)});
  } catch (error) {
    send({jsonrpc: "2.0", id: message.id,
          error: {code: -32601, message: String(error.message || error)}});
  }
});
'''

NODE_PACKAGE = json.dumps(
    {
        "name": "fixture-mcp-node",
        "version": "0.1.0",
        "description": "Проверочный MCP-сервер на Node",
        "main": "server.js",
        "scripts": {"mcp": "node server.js"},
    },
    ensure_ascii=False,
    indent=2,
)

NODE_README = """# Проверочный сервер

Запуск:

```bash
node server.js
```
"""

DOCKER_README = "# Проверочный сервер\n\nСобирается в Docker.\n"


class ArchiveHandler(BaseHTTPRequestHandler):
    """Отдаёт zip-архив репозитория, как это делает codeload.github.com."""

    payload = b""

    def log_message(self, *args) -> None:  # тишина в консоли
        return

    def do_GET(self) -> None:
        data = ArchiveHandler.payload or b""
        self.send_response(200 if data else 404)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def use_temp_data() -> Path:
    """Переносит папку данных во временную, чтобы не трогать рабочую."""
    folder = Path(tempfile.mkdtemp(prefix="tars_mcp_install_"))
    config.DATA_DIR = folder
    config.DB_PATH = folder / "tars.db"
    config.SECRET_KEY_PATH = folder / "secret.key"
    config.LOG_PATH = folder / "tars_error.log"
    db.reset()
    return folder


def make_zip(files: dict[str, str]) -> bytes:
    """Пакует файлы в архив с одной корневой папкой, как GitHub."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(f"repo-main/{name}", text)
    return buffer.getvalue()


def start_source() -> HTTPServer:
    try:
        return HTTPServer(("127.0.0.1", SOURCE_PORT), ArchiveHandler)
    except OSError:
        return HTTPServer(("127.0.0.1", 0), ArchiveHandler)


def main() -> int:
    folder = use_temp_data()
    failures: list[str] = []
    app = FastAPI(title="TARS-test", version=config.APP_VERSION)
    app.include_router(routes_mcp.router, prefix="/api")
    client = TestClient(app)
    source = start_source()
    threading.Thread(target=source.serve_forever, daemon=True).start()
    port = source.server_address[1]
    archive_url = f"http://127.0.0.1:{port}/owner/repo/zip/refs/heads/main"
    repo_url = "https://github.com/owner/repo"

    python_zip = make_zip({
        "pyproject.toml": PY_PROJECT,
        "server.py": PY_SERVER,
        "README.md": NODE_README,
    })
    node_zip = make_zip({
        "package.json": NODE_PACKAGE,
        "server.js": NODE_SERVER,
        "README.md": NODE_README,
    })

    created: list[int] = []
    try:
        # 0. Ссылка на репозиторий разбирается, адрес архива собирается верно.
        parsed = mcp_install.parse_repo("https://github.com/user/repo")
        print(f"разбор ссылки: {parsed}")
        if parsed["host"] != "github" or parsed["repo"] != "repo":
            failures.append("ссылка на github.com разобрана неверно")
        urls = mcp_install.archive_urls(parsed)
        print(f"адреса архива: {urls}")
        if not urls or urls[0] != "https://codeload.github.com/user/repo/zip/refs/heads/main":
            failures.append("адрес архива GitHub собран не по виду codeload")
        if urls[-1] != "https://codeload.github.com/user/repo/zip/refs/heads/master":
            failures.append("в адресах архива GitHub нет запасной ветки master")
        sub = mcp_install.parse_repo("https://github.com/user/repo/tree/dev/pkg/mcp")
        print(f"ссылка на папку: ветка {sub['branch']}, путь {sub['subdir']}")
        if sub["branch"] != "dev" or sub["subdir"] != ["pkg", "mcp"]:
            failures.append("ссылка /tree/{branch}/путь разобрана неверно")
        blob = mcp_install.parse_repo("https://github.com/user/repo/blob/main/README.md")
        if blob["branch"] != "main" or blob["subdir"] != ["README.md"]:
            failures.append("ссылка /blob/{branch}/путь разобрана неверно")
        gitlab = mcp_install.archive_urls(
            mcp_install.parse_repo("https://gitlab.com/group/project")
        )[0]
        print(f"адрес архива gitlab: {gitlab}")
        if gitlab != "https://gitlab.com/group/project/-/archive/main/project-main.zip":
            failures.append("адрес архива GitLab собран не по его виду")
        try:
            mcp_install.parse_repo("https://bitbucket.org/user/repo")
            failures.append("ссылка на сторонний хост принята")
        except errors.TarsError as exc:
            print(f"отказ по хосту: {exc}")
            if "github.com" not in exc.message or "gitlab.com" not in exc.message:
                failures.append("в отказе по хосту не названы github.com и gitlab.com")

        # 1. Инструмент чата опасный: подтверждение спрашивается до запуска.
        item = tools.REGISTRY.get("mcp_install")
        if item is None:
            failures.append("инструмента mcp_install нет в реестре")
        else:
            print(f"mcp_install: dangerous={item.dangerous} read_only={item.read_only}")
            if not item.dangerous:
                failures.append("mcp_install не помечен опасным")
            pending = tools.REGISTRY.execute(
                "mcp_install", {"name": "Проверка", "url": repo_url}
            )
            print(f"без подтверждения: {pending.status}")
            if pending.status != "pending_confirmation":
                failures.append("mcp_install выполняется без подтверждения")

        # 2. Скачивание и распаковка архива с локального сервера.
        ArchiveHandler.payload = python_zip
        downloaded = mcp_install.download_repo(repo_url, name="Локальный",
                                              archive_url=archive_url)
        print(f"скачано в: {downloaded['base']}")
        if not (downloaded["base"] / "pyproject.toml").is_file():
            failures.append("архив репозитория не распакован")
        if not (downloaded["base"] / "server.py").is_file():
            failures.append("файл сервера не распакован")
        if downloaded["dir"].parent != config.DATA_DIR / "mcp_repos":
            failures.append(f"папка репозитория не по виду mcp_repos: {downloaded['dir']}")

        # 3. Команда запуска определена по pyproject.toml.
        plan = mcp_install.detect_runner(downloaded["base"], downloaded["parsed"])
        print(f"план запуска: {plan.get('argv')} ({plan.get('kind')})")
        if plan.get("argv", [])[1:] != ["-m", "server"]:
            failures.append(f"команда запуска определена неверно: {plan.get('argv')}")
        if plan.get("kind") != "python":
            failures.append("источник команды запуска не pyproject.toml")

        # 4. Node-фикстура: команда из package.json (scripts.mcp).
        ArchiveHandler.payload = node_zip
        node_dir = mcp_install.download_repo(repo_url, name="нодовый",
                                            archive_url=archive_url)
        node_plan = mcp_install.detect_runner(node_dir["base"])
        print(f"node-план: {node_plan.get('argv')} ({node_plan.get('kind')})")
        if node_plan.get("kind") != "node" or "mcp" not in node_plan.get("argv", []):
            failures.append(f"команда Node не взята из package.json: {node_plan.get('argv')}")

        # 5. Установка целиком: скачан, запущен, подключён, инструмент в реестре.
        ArchiveHandler.payload = python_zip
        answer = tool_install_server(
            {"name": "Локальный", "url": repo_url, "archive_url": archive_url}
        )
        print(f"установка: {answer}")
        for piece in ("установлен из репозитория", "скачан", "запущен",
                      "подключён", "инструментов загружено: 1",
                      "Проверка связи прошла", "Локальный"):
            if piece not in answer:
                failures.append(f"в ответе об установке нет «{piece}»")
        row = db.fetch_one("SELECT * FROM mcp_servers WHERE name = 'Локальный'")
        if row is None:
            failures.append("после установки сервера нет в mcp_servers")
        else:
            created.append(row["id"])
            print(f"строка сервера: transport={row['transport']} url={row['url']} "
                  f"status={row['status']}")
            if row["status"] != "ok":
                failures.append(f"статус установленного сервера: {row['status']}")
            if row["transport"] != "stdio":
                failures.append("установленный сервер не помечен как stdio")
            if "stdio:local/" not in row["url"]:
                failures.append(f"адрес сервера не псевдо-URL: {row['url']}")
            spec = json.loads(row["command"])
            if spec.get("argv", [])[1:] != ["-m", "server"] or not spec.get("cwd"):
                failures.append(f"в базе сохранена не та команда: {spec}")
            server_id = row["id"]
            cached = db.fetch_all("SELECT * FROM mcp_tools WHERE server_id = ?",
                                 (server_id,))
            print(f"mcp_tools: {[item['name'] for item in cached]}")
            if [item["name"] for item in cached] != ["echo"]:
                failures.append("инструменты сервера не сохранены в mcp_tools")
            registered = tools.REGISTRY.get(f"mcp_{server_id}_echo")
            if registered is None:
                failures.append(f"инструмента mcp_{server_id}_echo нет в реестре")
            else:
                if registered.kind != "mcp" or registered.server_id != server_id:
                    failures.append("инструмент установленного сервера помечен неверно")
            if not mcp_stdio.running(server_id):
                failures.append("процесс локального сервера не запущен")
            first_pid = mcp_stdio.pid(server_id)
            print(f"процесс сервера: pid={first_pid}")
            if first_pid <= 0:
                failures.append("номер процесса локального сервера не получен")

            # 6. Вызов инструмента идёт через менеджер процессов.
            result = tools.REGISTRY.execute(f"mcp_{server_id}_echo",
                                           {"text": "привет"})
            print(f"вызов echo: {result.status} {result.output!r}")
            if result.status != "ok" or "эхо: привет" not in result.output:
                failures.append("инструмент stdio-сервера не вернул результат")

            listed = client.get("/api/tools")
            names = [item["name"] for item in listed.json()["tools"]]
            print(f"GET /api/tools: echo сервера -> {f'mcp_{server_id}_echo' in names}")
            if f"mcp_{server_id}_echo" not in names:
                failures.append("инструмента нет в GET /api/tools")

            # 7. Старт программы заново: процесс поднят снова, инструменты на месте.
            mcp_stdio.stop(server_id)  # закрытие программы
            mcp_client.connect_all(tools.REGISTRY)
            second_pid = mcp_stdio.pid(server_id)
            print(f"после старта программы: pid={second_pid}")
            if not mcp_stdio.running(server_id):
                failures.append("после старта программы процесс не поднялся")
            elif second_pid == first_pid:
                failures.append("процесс не перезапущен при старте программы")
            row_after = db.fetch_one("SELECT * FROM mcp_servers WHERE id = ?",
                                     (server_id,))
            if row_after["status"] != "ok":
                failures.append("статус после старта программы не ok")
            echo_again = tools.REGISTRY.execute(f"mcp_{server_id}_echo",
                                               {"text": "снова"})
            if echo_again.status != "ok" or "эхо: снова" not in echo_again.output:
                failures.append("после старта программы вызов инструмента сломан")

            # 8. Удаление останавливает процесс и убирает инструменты.
            response = client.delete(f"/api/mcp/servers/{server_id}")
            print(f"DELETE /api/mcp/servers/{server_id}: {response.status_code}")
            if mcp_stdio.running(server_id):
                failures.append("после удаления процесс сервера остался жив")
            if tools.REGISTRY.get(f"mcp_{server_id}_echo") is not None:
                failures.append("после удаления инструмент остался в реестре")
            if db.fetch_one("SELECT * FROM mcp_servers WHERE id = ?", (server_id,)):
                failures.append("строка сервера осталась в базе после удаления")
            created.remove(server_id)

        # 9. Нет запускающей программы: русский ответ, запуска ничего не началось.
        real_which = mcp_install._which
        mcp_install._which = lambda program: ""  # type: ignore[assignment]
        try:
            answer = tool_install_server(
                {"name": "Без Python", "url": repo_url, "archive_url": archive_url}
            )
        finally:
            mcp_install._which = real_which  # type: ignore[assignment]
        print(f"без программы: {answer}")
        for piece in ("python", "uv", "uv run", "вручную", "127.0.0.1"):
            if piece not in answer:
                failures.append(f"в ответе о нехватке программы нет «{piece}»")
        if "установлен из репозитория" in answer or "подключён" in answer:
            failures.append("сервер отмечен установленным без запускающей программы")
        if db.fetch_one("SELECT * FROM mcp_servers WHERE name = 'Без Python'"):
            failures.append("без запускающей программы сервер всё равно сохранён")
        if mcp_stdio._sessions:
            failures.append("без запускающей программы процесс всё равно запущен")

        # 10. Docker-сервер: запуск отдаём человеку командой.
        ArchiveHandler.payload = make_zip(
            {"Dockerfile": "FROM python:3.12-slim\n", "README.md": DOCKER_README}
        )
        docker_dir = mcp_install.download_repo(repo_url, name="докерный",
                                              archive_url=archive_url)
        docker_plan = mcp_install.detect_runner(docker_dir["base"])
        print(f"docker-план: {docker_plan.get('kind')} {docker_plan.get('manual')}")
        if docker_plan.get("kind") != "docker":
            failures.append("Dockerfile не распознан как неподдерживаемый случай")
        docker_answer = tool_install_server(
            {"name": "Докерный", "url": repo_url, "archive_url": archive_url}
        )
        print(f"docker-ответ: {docker_answer}")
        if "docker compose up --build" not in docker_answer:
            failures.append("в ответе про Docker нет команды ручного запуска")
        if "Docker" not in docker_answer:
            failures.append("в ответе про Docker не названа недостающая часть")
        if db.fetch_one("SELECT * FROM mcp_servers WHERE name = 'Докерный'"):
            failures.append("docker-сервер сохранён как установленный")

        # 11. Не скачалось: русский отказ, запусков нет.
        ArchiveHandler.payload = b""
        answer = tool_install_server(
            {"name": "Не скачан", "url": repo_url,
             "archive_url": "http://127.0.0.1:9/nope.zip"}
        )
        print(f"не скачалось: {answer}")
        if "скачать" not in answer:
            failures.append("в отказе о загрузке не сказано про скачивание")
        if mcp_stdio._sessions:
            failures.append("при неудачной загрузке процесс всё равно запущен")

        # 12. Ссылка не на репозиторий: русский отказ.
        answer = tool_install_server(
            {"name": "Не тот хост", "url": "https://bitbucket.org/user/repo"}
        )
        print(f"не тот хост: {answer}")
        if "github.com" not in answer or "gitlab.com" not in answer:
            failures.append("в отказе по хосту не названы github.com и gitlab.com")

        # 13. Инструмент mcp_add не сломан: сервер по http подключается как раньше.
        answer = mcp_setup.create_server("Через mcp_add",
                                         "http://127.0.0.1:9/mcp")
        created.append(answer)
        row = db.fetch_one("SELECT * FROM mcp_servers WHERE id = ?", (answer,))
        print(f"mcp_add: transport={row['transport']} command={row['command']!r}")
        if row["transport"] != "http" or row["command"]:
            failures.append("сервер по http получил не те транспорт и команду")
    finally:
        source.shutdown()
        mcp_stdio.stop_all()
        for server_id in list(created):
            db.execute("DELETE FROM mcp_tools WHERE server_id = ?", (server_id,))
            db.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,))
        shutil.rmtree(folder, ignore_errors=True)

    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nПРОВЕРКА УСТАНОВКИ MCP ИЗ РЕПОЗИТОРИЯ ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())