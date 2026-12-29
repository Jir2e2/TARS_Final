"""Смоук-проверка этапа 1: подъём сервера, база, ключи, журнал ошибок."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import (  # noqa: E402
    config,
    db,
    errors,
    memory,
    secrets,
    toolcalls,
    tools,
)
from tars.server.app import create_app  # noqa: E402

PLAN_TABLES = [
    "settings", "secrets", "providers", "models",
    "memory_rules", "skills", "chats", "messages", "kb_items",
    "employees", "employee_docs", "stamps", "warehouse", "rostender_cache",
    "mail_accounts", "mail_schedule", "artifacts",
]


def wait_ready(client: httpx.Client, url: str, tries: int = 60) -> dict:
    for _ in range(tries):
        try:
            response = client.get(url + "/api/health", timeout=5)
            if response.status_code == 200:
                return response.json()
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Сервер не ответил на /api/health")


def main() -> int:
    config.ensure_dirs()
    port = config.find_free_port()
    app = create_app()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    failures: list[str] = []
    with httpx.Client(base_url=url, timeout=30) as client:
        health = wait_ready(client, url)
        print(f"health: {health}")
        if health.get("status") != "ok":
            failures.append("health.status != ok")

        settings = client.get("/api/settings").json()["settings"]
        keys = {item["name"]: item for item in settings["keys"]}
        router = keys.get("ROUTERAI_API_KEY", {})
        print(f"ROUTERAI_API_KEY: filled={router.get('filled')} mask={router.get('mask')}")
        if not router.get("filled"):
            failures.append("ключ RouterAI не перенесён из keys.env")
        if router.get("mask") and "***" not in router["mask"]:
            failures.append("маска ключа без ***")

        tables = {
            row["name"]
            for row in db.fetch_all("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = [name for name in PLAN_TABLES if name not in tables]
        print(f"таблиц в плане: {len(PLAN_TABLES) - len(missing)}/{len(PLAN_TABLES)}")
        if missing:
            failures.append(f"нет таблиц: {missing}")

        learned = client.post(
            "/api/memory/learn", json={"text": "Запомни правило: шрифт Times New Roman 14"}
        ).json()
        print(f"правило: {learned.get('rule', learned)}")
        if not learned.get("ok"):
            failures.append("memory_learn не разобрал фразу")

        before = len(errors.recent(1))
        test = client.post("/api/errors/test").json()
        after = len(errors.recent(2))
        print(f"тест ошибки: {test.get('message')}")
        if after < before + 1:
            failures.append("строка в tars_error.log не появилась")

        registry_tools = [tool["name"] for tool in client.get("/api/tools").json()["tools"]]
        print(f"инструменты реестра: {registry_tools}")
        if "memory_save_rule" not in registry_tools:
            failures.append("в реестре нет встроенных инструментов")

    parsed_block = toolcalls.extract_json_calls(
        'Сейчас выполню.\n```json\n{"name": "memory_list_rules", "arguments": {}}\n```'
    )
    parsed_raw = toolcalls.extract_json_calls('{"name": "memory_list_rules"}')
    print(f"фолбэк блок: {parsed_block}")
    print(f"фолбэк сырой JSON: {parsed_raw}")
    if not parsed_block or not parsed_raw:
        failures.append("фолбэк-перехват вызова инструмента не работает")

    read_only = tools.REGISTRY.execute("memory_save_rule", {"text": "x"}, mode="advise")
    if read_only.status != "denied":
        failures.append("режим «Советуй» не блокирует инструмент записи")
    print(f"режим «Советуй»: {read_only.status}")

    dangerous = tools.REGISTRY.execute("memory_save_rule", {"text": "тест"}, mode="do")
    print(f"встроенный инструмент: {dangerous.status} {dangerous.output}")
    if dangerous.status != "ok":
        failures.append("встроенный инструмент не выполнился")

    prompt = memory.build_system_prompt(None)
    print(f"системный промпт: {memory.estimate_tokens(prompt)} токенов, "
          f"бюджет {config.MEMORY_TOKEN_BUDGET}")
    if memory.estimate_tokens(prompt) > config.MEMORY_TOKEN_BUDGET:
        failures.append("системный промпт больше бюджета")

    server.should_exit = True
    thread.join(timeout=10)
    print(f"\nпорт: {port}, база: {config.DB_PATH}, журнал: {config.LOG_PATH}")
    if failures:
        print("ПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())