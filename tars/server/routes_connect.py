"""Маршруты подключения телефона: QR-коды Tailscale и Wi-Fi, PIN и вход по токену."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from .. import config, connect, db, errors, tailscale

router = APIRouter(tags=["connect"])

OPEN_PATHS = (
    "/api/health",
    "/api/connect/pin",
    "/api/connect/pin/login",
)

LAN_CHECK_TIMEOUT = 1.5
LAN_PROBE_WORKERS = 5
LAN_HINT = "Телефон должен быть в той же Wi-Fi сети."
TAILSCALE_HINT = "Телефон подключится из любой сети через Tailscale."
PRIMARY_OK = ("QR для телефона через Tailscale: работает и дома, "
              "и вне дома. Покажите его камере телефона.")
NO_ADDRESS_MESSAGE = ("Основной QR не готов: Tailscale пока не сообщил "
                      "адрес, и ни один адрес по Wi-Fi не отвечает. "
                      "Включите Tailscale или проверьте, что телефон "
                      "в той же сети, и нажмите «Проверить связь».")


def _require_owner(request: Any) -> None:
    """Смену PIN делает только хозяин: этот компьютер или сессия с токеном."""
    if request is None:
        raise errors.TarsError("Смена PIN доступна с компьютера.", step="PIN")
    client = request.client.host if request.client else ""
    if connect.is_local_host(client):
        return
    token = request.headers.get(connect.TOKEN_HEADER) or ""
    if not token:
        token = str(request.cookies.get(connect.TOKEN_COOKIE) or "")
    if not connect.verify_token(token):
        raise errors.TarsError(
            "Смена PIN доступна только с компьютера.", step="PIN"
        )


def _port(request: Request) -> int:
    port = int(getattr(config, "ACTIVE_PORT", 0) or 0)
    if port:
        return port
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'server_port'")
    value = int(str((row or {}).get("value") or 0))
    return value or request.url.port or 8000


def _tailscale_code(port: int) -> dict[str, Any] | None:
    live_url = tailscale.url(port)
    if not live_url:
        return None
    return connect.qr_pair(live_url)


# Сколько адресов этого компьютера перечисляем текстом под QR. У машины
# бывает несколько сетей: Wi-Fi, Ethernet, VPN и виртуальные адаптеры, и
# телефон соединяется не с каждой. QR один, а запасные адреса видны списком.
LAN_CODES_LIMIT = 5


def _codes(port: int) -> list[str]:
    """Адреса текстом: список остаётся для разбора и подписей под QR."""
    codes: list[str] = []
    for ip, ok, problem in _probe_all(port, connect.qr_hosts()[:LAN_CODES_LIMIT]):
        url = connect.lan_url(port, ip)
        if ok:
            codes.append(f"Wi-Fi: {url} (адрес отвечает)")
        else:
            codes.append(f"Wi-Fi: {url} (адрес не отвечает: {problem})")
    live = tailscale.url(port)
    if live:
        codes.append(f"Tailscale: {live} (работает везде)")
    return codes


def _primary(port: int) -> dict[str, Any] | None:
    """Один основной QR: сначала адрес Tailscale, иначе локальная сеть.

    Адрес 127.0.0.1 в QR не попадает: телефон открывал бы сам себя.
    Если ничего не отвечает, QR-кода нет, и экран говорит почему.
    """
    ts_url = tailscale.url(port)
    if ts_url:
        pair = connect.qr_pair(ts_url)
        pair["kind"] = "tailscale"
        pair["note"] = TAILSCALE_HINT
        return pair
    for ip, ok, _problem in _probe_all(port, connect.qr_hosts()[:LAN_CODES_LIMIT]):
        if ok:
            pair = connect.qr_pair(connect.lan_url(port, ip))
            pair["kind"] = "lan"
            pair["note"] = f"{LAN_HINT} Адрес отвечает, телефон подключится."
            return pair
    return None


def _probe(url: str) -> tuple[bool, str]:
    """Один запрос к адресу. Успех: код 200."""
    import httpx

    try:
        with httpx.Client(timeout=LAN_CHECK_TIMEOUT,
                          follow_redirects=True) as client:
            response = client.get(url)
    except Exception:  # noqa: BLE001 - сеть отдаёт любые ошибки
        return False, "нет ответа"
    if response.status_code != 200:
        return False, f"код {response.status_code}"
    return True, ""


def _probe_all(port: int, hosts: list[str]) -> list[tuple[str, bool, str]]:
    """Проверяет адреса сразу и в том же порядке: (адрес, отвечает, проблема).

    У машины бывает несколько сетей: Wi-Fi, Ethernet, VPN и виртуальные
    адаптера. Часть адресов не отвечает вовсе, и последовательные проверки
    по пять секунд каждая съедали минуту: экран QR выглядел зависшим, а
    телефон не дожидался кода. Проверка одного адреса длится не дольше
    LAN_CHECK_TIMEOUT, адреса опрашиваются параллельно.
    """
    if not hosts:
        return []
    found: dict[str, tuple[bool, str]] = {}

    def work(ip: str) -> None:
        found[ip] = _probe(f"http://{ip}:{port}/api/health")

    with ThreadPoolExecutor(max_workers=min(len(hosts), LAN_PROBE_WORKERS)) as pool:
        for future in [pool.submit(work, ip) for ip in hosts]:
            try:
                future.result(timeout=LAN_CHECK_TIMEOUT * 2)
            except Exception:  # noqa: BLE001 - проверка адреса не-critical
                pass
    return [(ip, *found.get(ip, (False, "нет ответа"))) for ip in hosts]


def _lan_checks(port: int) -> list[dict[str, Any]]:
    """Проверяет каждый адрес этого компьютера, куда можно прийти по Wi-Fi.

    Адрес 127.0.0.1 здесь не проверяется: он отвечает всегда, но телефон
    через него не подключится. Для телефона считаются только адреса сети.
    """
    hosts = connect.qr_hosts()
    if not hosts:
        return [{
            "url": f"http://{config.WINDOW_HOST}:{port}/",
            "ok": False,
            "message": ("Адрес для телефона не найден. Подключите компьютер "
                        "к Wi-Fi сети и нажмите «Проверить связь» снова."),
        }]
    rows: list[dict[str, Any]] = []
    for host, ok, problem in _probe_all(port, hosts):
        rows.append({
            "url": f"http://{host}:{port}/api/health",
            "ok": ok,
            "message": ("Адрес отвечает, телефон подключится."
                        if ok else
                        f"Адрес не отвечает ({problem}). Проверьте Wi-Fi."),
        })
    return rows


def _tailscale_check(port: int) -> dict[str, Any]:
    """Состояние Tailscale: установлен, запущен, адрес отвечает."""
    state = tailscale.status(force=True)
    url = tailscale.url(port)
    if not state.get("installed"):
        return {
            "ok": False,
            "url": "",
            "message": ("Tailscale не установлен на этом компьютере. "
                        "Поставьте его по инструкции выше."),
        }
    if not state.get("running") or not url:
        return {
            "ok": False,
            "url": url,
            "message": ("Tailscale выключен. Запустите его на этом "
                        "компьютере и войдите в свой аккаунт."),
        }
    ok, problem = _probe(url)
    if ok:
        return {
            "ok": True,
            "url": url,
            "message": "Tailscale работает, телефон подключится из любой сети.",
        }
    return {
        "ok": False,
        "url": url,
        "message": f"Адрес Tailscale не отвечает ({problem}). Проверьте Tailscale.",
    }


def _check_summary(lan_ok: bool, tailscale_ok: bool, checked_tailscale: bool) -> str:
    if lan_ok and tailscale_ok:
        return "Телефон подключится и по Wi-Fi, и через Tailscale из любой сети."
    if lan_ok and checked_tailscale:
        return "Телефон подключится по Wi-Fi. Через Tailscale связь не работает."
    if lan_ok:
        return "Телефон подключится по Wi-Fi."
    if tailscale_ok:
        return ("Телефон подключится через Tailscale из любой сети. "
                "По Wi-Fi связь не проверена.")
    if checked_tailscale:
        return ("Телефон не подключится ни по Wi-Fi, ни через Tailscale. "
                "Проверьте сеть.")
    return "Телефон не подключится по Wi-Fi. Проверьте сеть."


@router.get("/connect/tailscale")
def tailscale_state() -> dict[str, Any]:
    """Статус Tailscale для экрана подключения телефона."""
    return {"ok": True, "tailscale": tailscale.status()}


@router.get("/connect/qr")
def connect_qr(request: Request) -> dict[str, Any]:
    """Один основной QR: адрес Tailscale, иначе адрес по Wi-Fi.

    Телефон сканирует один код и работает и дома, и вне дома. Под QR
    остаётся список адресов текстом — на случай, если камера не сработает.
    """
    port = _port(request)
    codes = _codes(port)
    ts_code = _tailscale_code(port)
    state = tailscale.status()
    primary = _primary(port)
    ts_block: dict[str, Any] = {
        "available": bool(ts_code),
        "running": bool(state.get("running")),
        "installed": bool(state.get("installed")),
        "url": tailscale.url(port),
        "message": str(state.get("message") or ""),
        "code": ts_code,
        "note": TAILSCALE_HINT,
    }
    return {
        "ok": True,
        "port": port,
        "window_url": connect.window_url(port),
        "codes": codes,
        "primary": primary,
        "tailscale": ts_block,
        "pin_mask": connect.pin_mask(),
        "message": PRIMARY_OK if primary else NO_ADDRESS_MESSAGE,
    }


@router.post("/connect/check")
def connect_check(payload: dict[str, Any] = Body(default={}),
                  request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
    """Проверяет оба пути к телефону: QR по Wi-Fi и адрес Tailscale.

    Tailscale считается работающим, только если адрес реально отвечает.
    """
    asked = (payload or {}).get("paths") or ["lan", "tailscale"]
    if isinstance(asked, str):
        asked = [asked]
    wanted = {str(item).strip().lower() for item in asked if str(item).strip()}
    wanted |= {"lan", "tailscale"} if not wanted else set()
    port = _port(request)
    result: dict[str, Any] = {"ok": False, "port": port, "paths": sorted(wanted)}
    lan_rows: list[dict[str, Any]] = []
    ts_row: dict[str, Any] = {"ok": False, "message": "Путь не проверен."}
    if "lan" in wanted:
        lan_rows = _lan_checks(port)
        result["lan"] = lan_rows
    if "tailscale" in wanted:
        ts_row = _tailscale_check(port)
        result["tailscale"] = ts_row
    lan_ok = any(row["ok"] for row in lan_rows) if lan_rows else False
    ts_ok = bool(ts_row.get("ok")) if "tailscale" in wanted else False
    result["ok"] = bool(lan_ok or ts_ok)
    result["message"] = _check_summary(lan_ok, ts_ok, "tailscale" in wanted)
    return result


@router.get("/connect/pin")
def pin_state(request: Request) -> dict[str, Any]:
    """Маска PIN. Сам код виден только с этого компьютера."""
    client = request.client.host if request.client else ""
    local = connect.is_local_host(client)
    return {
        "ok": True,
        "mask": connect.pin_mask(),
        "pin": connect.ensure_pin() if local else "",
        "local": local,
        "sessions": connect.token_count(),
        "message": ("PIN задан. Введите его на телефоне."
                    if local else "Введите PIN с компьютера."),
    }


@router.post("/connect/pin")
def pin_change(payload: dict[str, Any] = Body(...),
               request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
    """Смена PIN. После смены все телефоны входят заново."""
    _require_owner(request)
    code = str((payload or {}).get("code") or "").strip()
    connect.set_pin(code)
    return {"ok": True, "mask": connect.pin_mask(),
            "message": "PIN изменён. Телефоны нужно подключить заново."}


@router.post("/connect/pin/login")
def pin_login(payload: dict[str, Any] = Body(...)) -> JSONResponse:
    """Проверка PIN с телефона. Верный код даёт токен сессии."""
    code = str((payload or {}).get("code") or "").strip()
    if not connect.check_pin(code):
        return JSONResponse(
            status_code=403,
            content={"ok": False, "message": "PIN не подошёл. "
                                            "Проверьте четыре цифры."},
        )
    token = connect.issue_token()
    return JSONResponse(
        content={"ok": True, "token": token,
                 "message": "Телефон подключён. PIN больше не спрашивается."},
        headers={"Set-Cookie": connect.cookie_header(token)},
    )


def _token_from_scope(scope: dict) -> str:
    for name, value in scope.get("headers") or []:
        if name == b"x-tars-token":
            return value.decode("latin-1")
    for name, value in scope.get("headers") or []:
        if name == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, item = part.strip().partition("=")
                if key == connect.TOKEN_COOKIE:
                    return item
    return ""


class PinGuard:
    """Пропускает запросы без PIN только с этого компьютера."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        if not path.startswith("/api") or path in OPEN_PATHS:
            await self.app(scope, receive, send)
            return
        client = (scope.get("client") or ("", 0))[0]
        if connect.is_local_host(client):
            await self.app(scope, receive, send)
            return
        if connect.verify_token(_token_from_scope(scope)):
            await self.app(scope, receive, send)
            return
        await _deny(send)


async def _deny(send) -> None:
    body = json.dumps(
        {"ok": False, "need_pin": True,
         "message": "Нужен PIN-код. Введите четыре цифры с экрана компьютера."},
        ensure_ascii=False,
    ).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 401,
        "headers": [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
    })
    await send({"type": "http.response.body", "body": body})