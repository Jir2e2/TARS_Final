"""Проверки маршрутов этапа 3: документы, диаграммы, картинки, архивы по HTTP."""

from __future__ import annotations

import sys
import threading
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, imagegen, orgcard  # noqa: E402
from stage3_docs import FAILURES, check, make_stamp, prepare  # noqa: E402

SCHEMA = {
    "title": "Договор поставки",
    "format": "pdf",
    "elements": [
        {"type": "heading", "text": "1. Предмет", "level": 1},
        {"type": "paragraph", "text": "Поставщик передаёт кабель {{inn}}.",
         "align": "по ширине"},
        {"type": "table", "headers": ["Наименование", "Количество"],
         "rows": [["Кабель ВВГнг", "2"]]},
        {"type": "signature", "label": "Подпись", "role": "Исполнитель"},
    ],
}


def fake_payload(provider: dict, model: str, prompt: str) -> dict:
    """Ответ провайдера с картинкой: проверка без обращения в сеть."""
    del provider, model, prompt
    return {
        "choices": [
            {
                "message": {
                    "content": [
                        {"type": "image", "image_url": {"url": "data:image/png;base64,"
                         "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
                         "nGNgYGBgAAAABQABh6EF1QAAAABJRU5ErkJggg=="}}
                    ]
                }
            }
        ]
    }


def main() -> int:
    prepare()
    orgcard.update({"inn": "770123456789"})
    make_stamp(Path(config.DATA_DIR) / "stamps")
    from tars import stamps

    stamps.save(
        "печать",
        "печать.png",
        (Path(config.DATA_DIR) / "stamps" / "печать.png").read_bytes(),
    )

    real_request = imagegen._request
    imagegen._request = fake_payload
    from tars.server.app import create_app

    port = config.find_free_port()
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=url, timeout=90) as client:
            for _ in range(80):
                try:
                    if client.get("/api/health", timeout=5).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.25)

            formats = client.get("/api/docs/formats").json()
            check("doc_create" in formats["formats"] or formats["formats"],
                  "GET /api/docs/formats отвечает")

            doc = client.post("/api/docs", json={"schema": SCHEMA}).json()
            check(doc["ok"] and doc["item"]["kind"] == "pdf", "POST /api/docs собирает PDF")
            item_id = doc["item"]["id"]
            check("/api/artifacts/" in doc["item"]["download"],
                  "в ответе ссылка на скачивание")

            preview = client.get(f"/api/artifacts/{item_id}/preview")
            check(preview.status_code == 200 and preview.content.startswith(b"\x89PNG"),
                  "превью PDF отдаётся картинкой")

            download = client.get(f"/api/artifacts/{item_id}/download")
            check(download.status_code == 200 and download.content[:4] == b"%PDF",
                  "файл скачивается")
            header = download.headers.get("content-disposition", "")
            check("attachment" in header and "UTF-8" in header,
                  "скачивание идёт вложением с русским именем")

            listing = client.get("/api/artifacts").json()
            check(listing["count"] >= 1 and listing["artifacts"][0]["id"] == item_id,
                  "GET /api/artifacts отдаёт список")

            chart = client.post(
                "/api/charts",
                json={"chart": {"kind": "bar", "title": "Затраты",
                                "labels": ["А", "Б"],
                                "series": [{"name": "План", "values": [1, 2]}]}},
            ).json()
            check(chart["ok"] and chart["item"]["kind"] == "chart",
                  "POST /api/charts рисует диаграмму")
            check(chart["image"].startswith("data:image/png;base64,"),
                  "диаграмма приходит картинкой для чата")

            image = client.post("/api/images", json={"prompt": "щит с автоматикой"}).json()
            check(image["ok"] and image["item"]["kind"] == "image",
                  "POST /api/images рисует картинку")
            saved = Path(image["item"]["file_path"])
            check(saved.exists() and saved.stat().st_size > 10,
                  "картинка сохранена в Data/artifacts")

            archive = client.post(
                "/api/zip/pack",
                json={"files": [item_id, chart["item"]["id"]], "name": "Пакет"},
            ).json()
            check(archive["ok"] and archive["item"]["kind"] == "zip",
                  "POST /api/zip/pack пакует файлы")
            with open(archive["item"]["file_path"], "rb") as handle:
                data = handle.read()
            unpacked = client.post(
                "/api/zip/extract",
                files={"file": ("пакет.zip", data, "application/zip")},
                data={"name": "приём"},
            ).json()
            check(unpacked["ok"] and unpacked["count"] == 2,
                  "POST /api/zip/extract распаковывает архив")

            broken = client.post(
                "/api/zip/extract",
                files={"file": ("файл.txt", "not-a-zip".encode("utf-8"), "text/plain")},
            )
            check(broken.status_code == 400 and "не похож" in broken.json()["message"],
                  "не архив отклонён понятным текстом")
    finally:
        imagegen._request = real_request
        server.should_exit = True
        thread.join(timeout=10)

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 3: МАРШРУТЫ " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())