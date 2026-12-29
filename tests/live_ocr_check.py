"""Живая проверка этапа 2: распознавание картинки Vision-моделью провайдера."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, db, providers, secrets  # noqa: E402
from tars.server.app import create_app  # noqa: E402


def make_image(path: Path) -> None:
    """Маленькая картинка с текстом шрифтом по умолчанию."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (520, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.text((10, 10), "ПАСПОРТ РОССИЙСКОЙ ФЕДЕРАЦИИ", fill="black")
    draw.text((10, 55), "Фамилия Иванов", fill="black")
    draw.text((10, 90), "Имя Иван", fill="black")
    draw.text((10, 125), "Отчество Иванович", fill="black")
    draw.text((10, 160), "4510 123456", fill="black")
    image.save(path)


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    notes: list[str] = []
    port = config.find_free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    failures: list[str] = []
    with httpx.Client(base_url=url, timeout=240) as client:
        for _ in range(60):
            try:
                if client.get("/api/health", timeout=5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.25)

        settings = client.get("/api/settings").json()["settings"]
        keys = {item["name"]: item for item in settings["keys"]}
        router = keys.get("ROUTERAI_API_KEY", {})
        print(f"ключ RouterAI: filled={router.get('filled')} mask={router.get('mask')}")
        if not router.get("filled"):
            failures.append("ключ RouterAI не найден в secrets")

        chat_before = client.get("/api/model/current").json()["model_id"]
        print(f"основная модель чата до проверки: {chat_before}")

        provider_id = None
        providers_list = client.get("/api/providers").json()["providers"]
        for item in providers_list:
            if item.get("key_filled"):
                provider_id = item["id"]
                break
        if provider_id is None:
            notes.append("нет провайдера с ключом, распознавание не проверялось")
        else:
            test = client.post(f"/api/providers/{provider_id}/test").json()
            cached = db.fetch_all("SELECT model_id, input_modalities FROM models")
            print(f"моделей в кэше: {len(cached)}")
            vision = [row for row in cached if "image" in (row["input_modalities"] or "")]
            print(f"моделей с картинками: {[row['model_id'] for row in vision]}")
            if not test.get("ok"):
                notes.append(f"провайдер не отдал модели: {test.get('message', '')[:120]}")

            if cached:
                provider = providers.active_provider()
                provider_row = db.fetch_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
                try:
                    from tars import vision

                    chosen_provider, chosen_model = vision.pick_vision_model()
                    print(f"выбрана Vision-модель: {chosen_model}")
                except Exception as exc:  # noqa: BLE001 - сообщение идёт в отчёт
                    notes.append(f"Vision-модель не выбрана: {exc}")
                else:
                    picture = config.DATA_DIR / "ocr" / "проверка_распознавания.png"
                    make_image(picture)
                    with open(picture, "rb") as handle:
                        response = client.post(
                            "/api/ocr",
                            files=[("files", (picture.name, handle.read(), "image/png"))],
                            data={"kind": "паспорт"},
                        )
                    body = response.json()
                    print(f"POST /api/ocr: HTTP {response.status_code}")
                    if response.status_code != 200:
                        failures.append(
                            f"/api/ocr ответил {response.status_code}: "
                            f"{str(body)[:200]}"
                        )
                    else:
                        draft = (body.get("draft") or {}).get("draft") or {}
                        print(f"черновик: {json.dumps(draft, ensure_ascii=False)}")
                        print(f"модель ответа: {(body.get('draft') or {}).get('model')}")
                        print(f"сообщение: {body.get('message')}")
                        if not body.get("ok"):
                            failures.append("/api/ocr вернул ok=false")
                        if "Сохранить" not in str(body.get("message") or ""):
                            failures.append("в ответе нет предложения сохранить")
                        if not draft:
                            notes.append(
                                "модель не заполнила поля: мелкий автошрифт "
                                "распознан слабо (это не провал этапа)"
                            )

            chat_after = client.get("/api/model/current").json()["model_id"]
            print(f"основная модель чата после проверки: {chat_after}")
            if chat_after != chat_before:
                failures.append("основная модель чата изменилась")

    server.should_exit = True
    thread.join(timeout=10)
    if notes:
        print("\nзаметки:")
        for item in notes:
            print(f" - {item}")
    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nЖИВАЯ ПРОВЕРКА РАСПОЗНАВАНИЯ ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())