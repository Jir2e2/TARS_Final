"""Подключение телефона: адреса, QR-коды, PIN и токены сессии."""

from __future__ import annotations

import base64
import io
import secrets
import socket
import threading
import time
from typing import Any

from . import config, db

PIN_KEY = "connect_pin"
TOKEN_COOKIE = "tars_session"
TOKEN_HEADER = "x-tars-token"
TOKEN_TTL_SECONDS = 30 * 24 * 3600
LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost", "")

_tokens: dict[str, float] = {}
_lock = threading.Lock()
# Список адресов живёт в кэше: gethostbyname_ex на некоторых машинах
# отвечает секундами, а экран QR должен открываться быстро.
_ips_cache: tuple[float, list[str]] = (0.0, [])
IPS_CACHE_SECONDS = 10.0


def local_ips() -> list[str]:
    """Адреса этого компьютера в локальной сети. Первый — адрес интернет-канала."""
    global _ips_cache
    now = time.monotonic()
    if now - _ips_cache[0] < IPS_CACHE_SECONDS and _ips_cache[1]:
        return list(_ips_cache[1])
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        found.append(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    try:
        for item in socket.gethostbyname_ex(socket.gethostname())[2]:
            if item not in found:
                found.append(item)
    except OSError:
        pass
    clean = []
    for item in found:
        if ":" in item or item.startswith("127.") or item in clean:
            continue
        clean.append(item)
    _ips_cache = (time.monotonic(), list(clean))
    return clean


def qr_hosts() -> list[str]:
    """Адреса этого компьютера для QR-кода: только локальная сеть.

    Адрес 127.0.0.1 и имя localhost в QR попадать не должны: телефон,
    открыв такой адрес, обращается к самому себе и получает белый экран.
    Если адресов локальной сети нет, список остаётся пустым.
    """
    hosts: list[str] = []
    for item in local_ips():
        text = str(item or "").strip()
        if not text or ":" in text or text.startswith("127."):
            continue
        if text.lower() in ("localhost", "::1", "::"):
            continue
        if text not in hosts:
            hosts.append(text)
    return hosts


def _setting(key: str) -> str:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    return str((row or {}).get("value") or "")


def _save_setting(key: str, value: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
    )


def ensure_pin() -> str:
    """Создаёт 4-значный PIN при первом запуске и возвращает его."""
    pin = _setting(PIN_KEY)
    if len(pin) == 4 and pin.isdigit():
        return pin
    pin = f"{secrets.randbelow(10000):04d}"
    _save_setting(PIN_KEY, pin)
    return pin


def pin_mask() -> str:
    """Маска PIN для показа: сами цифры не раскрываются."""
    pin = ensure_pin()
    return "*" * len(pin)


def set_pin(code: str) -> str:
    """Меняет PIN. Прежние токены перестают работать."""
    value = str(code or "").strip()
    if len(value) != 4 or not value.isdigit():
        from . import errors

        raise errors.TarsError(
            "PIN состоит ровно из четырёх цифр, например 4821.", step="PIN"
        )
    _save_setting(PIN_KEY, value)
    clear_tokens()
    return value


def check_pin(code: str) -> bool:
    return str(code or "").strip() == ensure_pin()


def issue_token() -> str:
    token = secrets.token_urlsafe(24)
    with _lock:
        _tokens[token] = time.time()
    return token


def verify_token(token: str | None) -> bool:
    if not token:
        return False
    with _lock:
        created = _tokens.get(str(token))
        if created is None:
            return False
        if time.time() - created > TOKEN_TTL_SECONDS:
            _tokens.pop(str(token), None)
            return False
    return True


def clear_tokens() -> None:
    with _lock:
        _tokens.clear()


def token_count() -> int:
    with _lock:
        return len(_tokens)


def is_local_host(host: str | None) -> bool:
    """Проверяет, что запрос пришёл с этого компьютера."""
    text = str(host or "").strip().lower()
    return text in LOCAL_HOSTS or text.startswith("127.")


def cookie_header(token: str) -> str:
    return f"{TOKEN_COOKIE}={token}; Path=/; SameSite=Lax"


def qr_svg(payload: str) -> str:
    """QR-код как SVG: чёткий на любом экране."""
    import qrcode
    from qrcode.image.svg import SvgPathImage

    image = qrcode.make(payload, image_factory=SvgPathImage, box_size=10, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    text = buffer.getvalue().decode("utf-8")
    if "xmlns" not in text:
        text = text.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    return text


def qr_png_base64(payload: str) -> str:
    """QR-код как PNG в data-url: универсально для тегов img."""
    import qrcode

    image = qrcode.make(payload, box_size=10, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return "data:image/png;base64," + encoded


def qr_pair(payload: str) -> dict[str, str]:
    return {"payload": payload, "svg": qr_svg(payload), "data_url": qr_png_base64(payload)}


def window_url(port: int) -> str:
    return f"http://{config.WINDOW_HOST}:{port}/"


def lan_url(port: int, ip: str) -> str:
    return f"http://{ip}:{port}/"


def summary() -> dict[str, Any]:
    """Короткое состояние для экрана «Подключение телефона»."""
    return {
        "port": int(getattr(config, "ACTIVE_PORT", 0) or 0),
        "ips": local_ips(),
        "pin_set": bool(ensure_pin()),
        "sessions": token_count(),
    }