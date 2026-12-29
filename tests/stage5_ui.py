"""Проверки этапа 5: QR, PIN, туннель, PWA, онбординг, гайдлайн."""

from __future__ import annotations

import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from tars import config, connect, guide  # noqa: E402
from stage4_routes import prepare, stub_rostender  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


TAILSCALE_DNS = "test-machine.tailtest.ts.net"


def stub_tailscale() -> None:
    connect._tokens.clear()
    import tars.tailscale as ts

    ts.status = lambda force=False: {
        "installed": True,
        "running": True,
        "dns": TAILSCALE_DNS,
        "ips": ["100.64.0.1"],
        "message": "Tailscale работает.",
    }
    ts.url = lambda port: f"http://{TAILSCALE_DNS}:{port}/"


def main() -> int:
    prepare()
    stub_rostender()
    stub_tailscale()
    from tars import secrets

    secrets.set_value("ROUTERAI_API_KEY", "значение-ключа-не-попадает-в-отчёт")

    from tars import secrets  # noqa: E402

    real_import = secrets.import_keys_env
    secrets.import_keys_env = lambda path=None: []
    try:
        from tars.server.app import create_app

        app_factory = create_app()
    finally:
        secrets.import_keys_env = real_import

    port = config.find_free_port()
    config.ACTIVE_PORT = port
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(app_factory, host=config.HOST, port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    lan = connect.local_ips()
    lan_url = f"http://{lan[0]}:{port}" if lan else url
    try:
        with httpx.Client(base_url=lan_url, timeout=60) as remote, \
                httpx.Client(base_url=url, timeout=60) as client:
            for _ in range(80):
                try:
                    if client.get("/api/health", timeout=5).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.25)

            health = client.get("/api/health").json()
            check(health["version"] == "1.0.0",
                  "GET /api/health показывает версию 1.0.0")
            check(health["stage"] == 5, "GET /api/health показывает этап 5")

            qr = client.get("/api/connect/qr").json()
            ts_code = qr["tailscale"]["code"]
            primary = qr.get("primary")
            check(isinstance(qr["codes"], list)
                  and all(isinstance(item, str) for item in qr["codes"]),
                  "GET /api/connect/qr отдаёт адреса текстом (Wi-Fi и Tailscale)")
            check(primary is not None
                  and primary.get("kind") in ("lan", "tailscale")
                  and "<svg" in primary.get("svg", ""),
                  "основной QR один и отдаётся как SVG")
            roots = [primary] if primary else ([ts_code] if ts_code else [])
            check(len(roots) >= 1,
                  "GET /api/connect/qr отдаёт QR-код (Wi-Fi или Tailscale)")
            root = ET.fromstring(roots[0]["svg"])
            check(root.tag.endswith("svg") and root.find(
                "{http://www.w3.org/2000/svg}path") is not None,
                "SVG QR-кода разбирается как XML с путём")
            check(primary is not None
                  and "127.0.0.1" not in primary["payload"]
                  and "localhost" not in primary["payload"],
                  "в основном QR нет адреса самого компьютера")
            check(bool(ts_code) and ts_code["payload"].startswith(f"http://{TAILSCALE_DNS}:"),
                  "QR-код Tailscale ведёт на адрес Tailscale")

            bad = remote.get("/api/warehouse")
            check(bad.status_code == 401 and bad.json()["need_pin"],
                  "запрос с чужого адреса без PIN получает отказ")
            good = remote.get("/api/warehouse", headers={"X-TARS-Token": "wrong-token"})
            check(good.status_code == 401, "неверный токен не пускают")
            static_ok = remote.get("/api/health")
            check(static_ok.status_code == 200,
                  "экраны открываются без PIN: /api/health доступен")
            page = remote.get("/")
            check(page.status_code == 200 and "app.js" in page.text,
                  "интерфейс открывается с телефона до ввода PIN")

            status = client.get("/api/connect/tailscale").json()
            check(status["ok"] and status["tailscale"]["running"],
                  "GET /api/connect/tailscale показывает состояние")

            diag = client.get("/api/diagnostics").json()
            titles = [item["id"] for item in diag["checks"]]
            check(titles == ["internet", "port", "db", "keys", "tailscale", "lan"],
                  "GET /api/diagnostics проверяет интернет, порт, базу, "
                  "ключи, Tailscale и адрес")

            payload = guide.payload()
            found = [section["id"] for section in payload["sections"]]
            for section_id in ("about", "talk", "documents", "templates", "style", "memory", "tenders", "stock", "staff", "org", "mail", "stamps", "tools", "commands", "voice", "chats", "settings", "phone", "problems", "limits", "examples"):
                check(section_id in found, f"справка содержит раздел <{section_id}>")
            examples = [item for section in payload["sections"]
                        for block in section["blocks"] if block["kind"] == "examples"
                        for item in block["items"]]
            check(len(examples) >= 3, "гайдлайн содержит примеры запросов")
            guide_api = client.get("/api/guide").json()
            check(guide_api["ok"] and guide_api["sections"],
                  "GET /api/guide отдаёт гайдлайн")

            static = client.get("/").text
            check("ТАРС" in static and "/js/app.js" in static,
                  "GET / отдаёт интерфейс с модулями")
            check(client.get("/css/base.css").status_code == 200,
                  "GET /css/base.css отдаёт стили")
            check(client.get("/fonts/Inter-Variable.woff2").status_code == 200,
                  "GET /fonts/Inter-Variable.woff2 отдаёт шрифт Inter")
            manifest = client.get("/manifest.webmanifest")
            check(manifest.status_code == 200
                  and "manifest" in manifest.headers.get("content-type", ""),
                  "GET /manifest.webmanifest отдаёт манифест с нужным типом")
            data = manifest.json()
            check(any(item["purpose"] == "maskable" for item in data["icons"]),
                  "манифест содержит maskable-иконку")
            for size in (192, 512):
                answer = client.get(f"/icons/icon-{size}.png")
                check(answer.status_code == 200 and answer.content[:4] == b"\x89PNG",
                      f"иконка icon-{size}.png отдаётся как PNG")
            sw = client.get("/sw.js")
            check(sw.status_code == 200, "GET /sw.js отдаёт service worker")

            onboarding = client.get("/api/setup/onboarding").json()
            check(onboarding["ok"] and onboarding["done"] is False,
                  "онбординг не пройден при первом запуске")
            done = client.post("/api/setup/onboarding", json={"done": True}).json()
            check(done["done"] is True, "POST /api/setup/onboarding помечает "
                                        "онбординг пройденным")
            again = client.get("/api/setup/onboarding").json()
            check(again["done"] is True, "флаг онбординга сохраняется")

            pin = connect.ensure_pin()
            check(len(pin) == 4 and pin.isdigit(), "PIN состоит из четырёх цифр")
            state = client.get("/api/connect/pin").json()
            check(state["pin"] == pin and state["mask"] == "****",
                  "GET /api/connect/pin показывает код локальному хосту "
                  "и маску всем")
            changed = client.post("/api/connect/pin", json={"code": "9090"}).json()
            check(changed["mask"] == "****" and connect.ensure_pin() == "9090",
                  "POST /api/connect/pin меняет PIN")
            wrong = client.post("/api/connect/pin/login", json={"code": "0000"})
            check(wrong.status_code == 403, "неверный PIN не пускает")
            right = client.post("/api/connect/pin/login", json={"code": "9090"})
            check(right.status_code == 200 and right.json()["token"],
                  "верный PIN выдаёт токен сессии")
            token = right.json()["token"]
            check("tars_session" in right.headers.get("set-cookie", ""),
                  "токен уходит в cookie")
            with_token = client.get("/api/warehouse",
                                    headers={"X-TARS-Token": token})
            check(with_token.status_code == 200,
                  "запрос с токеном работает без PIN")

            report = client.post("/api/report", json={
                "mode": "save", "step": "проверка этапа 5",
                "message": "Тестовая ошибка для отчёта",
                "details": "подробности без ключей"}).json()
            check(report["ok"] and Path(report["path"]).exists(),
                  "POST /api/report сохраняет файл отчёта")
            saved = Path(report["path"]).read_text(encoding="utf-8")
            check("значение-ключа-не-попадает-в-отчёт" not in saved,
                  "в отчёте только маски ключей")
            check("***" in saved, "маска ключа видна в отчёте")
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 5: ИНТЕРФЕЙС И ТЕЛЕФОН " + ("ПРОЙДЕНЫ" if not FAILURES
                                            else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
