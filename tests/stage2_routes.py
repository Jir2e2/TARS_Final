"""Проверки маршрутов этапа 2: HTTP-запросы к базе знаний, сотрудникам, OCR."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, vision  # noqa: E402
from stage2_knowledge import (  # noqa: E402
    FAILURES,
    check,
    make_image,
    make_stamp,
    prepare,
    stub_answer,
)


def main() -> int:
    temp = prepare()

    print("== Маршруты через HTTP")
    picture = make_image("ПАСПОРТ РФ", "паспорт_Иванов_4510.jpg", temp)
    data = picture.read_bytes()
    stamp_file = make_stamp(temp)
    real_ask = vision.ask_model
    calls: list[int] = []

    def counting_ask(provider, model, prompt, pages):
        calls.append(len(pages))
        return stub_answer(prompt, pages)

    vision.ask_model = counting_ask
    vision.pick_vision_model = lambda: ({"base_url": "https://routerai.ru"}, "test/vision")

    from tars.server.app import create_app

    port = config.find_free_port()
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=url, timeout=60) as client:
            for _ in range(80):
                try:
                    if client.get("/api/health", timeout=5).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.25)

            org = client.post("/api/org", json={"inn": "770999888777"}).json()
            check(org["ok"] and org["org"]["inn"] == "770999888777", "POST /api/org сохраняет")

            created = client.post(
                "/api/employees",
                json={"full_name": "Петров Пётр Петрович", "position": "Монтажник"},
            ).json()
            emp_id = created["employee"]["id"]
            check(created["ok"], "POST /api/employees создаёт карточку")

            with open(stamp_file, "rb") as handle:
                stamp_response = client.post(
                    "/api/stamps",
                    files={"file": ("печать.png", handle.read(), "image/png")},
                    data={"kind": "печать"},
                )
            check(stamp_response.status_code == 200, "POST /api/stamps принимает PNG")
            preview = client.get("/api/stamps/stamp/preview/dark")
            check(preview.status_code == 200 and preview.content.startswith(b"\x89PNG"),
                  "превью штампов отдаётся по HTTP")
            stamps_state = client.get("/api/stamps").json()["stamps"]
            check(stamps_state["stamp"]["preview_dark"] == "/api/stamps/stamp/preview/dark",
                  "GET /api/stamps отдаёт адреса превью")

            attach = client.post(
                f"/api/employees/{emp_id}/docs",
                files={"file": ("допуск.pdf", b"%PDF-1.4 test", "application/pdf")},
                data={"doc_type": "допуск", "issued_at": "01.03.2025",
                      "expires_at": "01.03.2028"},
            )
            check(attach.status_code == 200, "POST вложения принимает файл")
            attach_id = attach.json()["docs"][-1]["id"]
            removed = client.delete(f"/api/employees/{emp_id}/docs/{attach_id}")
            check(removed.status_code == 200, "DELETE вложения удаляет запись")

            note = client.post(
                "/api/kb/docs",
                files={"file": ("смета.txt", "Кабель лоток 120 знаков".encode("utf-8"),
                                "text/plain")},
                data={"title": "Смета", "entity_type": "org"},
            ).json()
            check(note["ok"] and "базу знаний" in note["message"],
                  "POST /api/kb/docs индексирует TXT")

            broken = client.post(
                "/api/kb/docs",
                files={"file": ("кабель.docx", b"not-a-real-docx",
                                "application/vnd.openxmlformats-officedocument."
                                "wordprocessingml.document")},
                data={"title": "Кабель"},
            )
            check(broken.status_code >= 400 and not broken.json()["ok"],
                  "битый DOCX не сломал сервер")

            wrong = client.post(
                "/api/kb/docs",
                files={"file": ("архив.exe", b"MZ", "application/octet-stream")},
                data={"title": "Архив"},
            )
            check(
                wrong.status_code == 400
                and "PDF, DOCX, XLSX" in wrong.json()["message"],
                "неподдерживаемый формат отклонён понятным текстом",
            )

            found = client.get("/api/kb", params={"q": "каб"}).json()
            check(found["count"] >= 1, "GET /api/kb находит по короткому слову")

            ocr = client.post(
                "/api/ocr",
                files=[
                    ("files", ("паспорт_Иванов_4510.jpg", data, "image/jpeg")),
                    ("files", ("паспорт_Иванов_4510_2.jpg", data, "image/jpeg")),
                    ("files", ("договор_1.jpg", data, "image/jpeg")),
                ],
                data={"kind": "паспорт"},
            )
            body = ocr.json()
            check(ocr.status_code == 200 and body["ok"], "POST /api/ocr отвечает 200")
            check(body["count"] == 2, "два черновика: паспорт и договор")
            check(
                body["drafts"][0]["pages"] == ["паспорт_Иванов_4510.jpg",
                                               "паспорт_Иванов_4510_2.jpg"],
                "страницы паспорта склеены в один черновик",
            )
            check("Сохранить" in body["message"], "в ответе предложение сохранить")
            check(body["draft"]["draft"]["passport_number"] == "123456",
                  "черновик заполнен по ответу модели")
    finally:
        vision.ask_model = real_ask
        server.should_exit = True
        thread.join(timeout=10)

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 2: МАРШРУТЫ " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())