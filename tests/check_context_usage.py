"""Проверка живого потока: событие usage и источник «usage» в /api/chats/{id}/context."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import db  # noqa: E402
from tars.server.app import create_app  # noqa: E402


def wait_ready(client: httpx.Client, url: str, tries: int = 80) -> dict:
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
    port = 8045
    app = create_app()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=url, timeout=180) as client:
        wait_ready(client, url)
        chat_id = client.post(
            "/api/chats", json={"title": "Проверка контекста"}
        ).json()["chat"]["id"]

        usage_event = None
        order = []
        with client.stream(
            "POST",
            "/api/chat/stream",
            json={"chat_id": chat_id, "text": "Ответь одним словом: готово"},
        ) as response:
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                kind = event.get("type")
                order.append(kind)
                if kind == "usage":
                    usage_event = event
                if kind == "done":
                    break
        print("порядок событий:", order)
        print("событие usage:", usage_event)
        assert usage_event, "поток не отдал событие usage"
        assert usage_event["total"] > 0, usage_event
        assert order.index("usage") == len(order) - 2, order

        row = db.fetch_one("SELECT * FROM chat_usage WHERE chat_id = ?", (chat_id,))
        print("строка chat_usage:", dict(row) if row else None)
        assert row, "токены хода не сохранились"
        assert row["total"] == usage_event["total"], row

        data = client.get(f"/api/chats/{chat_id}/context").json()
        print("контекст после потока:", data)
        assert data["source"] == "usage", data
        assert data["used"] == usage_event["total"], data
        assert data["prompt_tokens"] == usage_event["prompt"], data
        assert data["completion_tokens"] == usage_event["completion"], data
        assert data["reasoning_tokens"] == usage_event["reasoning"], data
        assert data["messages"] >= 2, data
        assert data["percent"] >= 0, data
        print("ПРОВЕРКА ПРОЙДЕНА")
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())