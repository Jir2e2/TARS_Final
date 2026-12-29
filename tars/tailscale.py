"""Tailscale: статус и адрес этого компьютера для телефона.

Программа не ставит Tailscale и не входит в аккаунт за пользователя:
это делает человек один раз по инструкции на экране. Программа только
читает состояние (`tailscale status`) и показывает адрес машины.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

_CACHE_SECONDS = 10.0
_cache: tuple[float, dict[str, Any]] = (0.0, {})
_lock = threading.Lock()

_POSSIBLE_PATHS = (
    Path(r"C:\Program Files\Tailscale\tailscale.exe"),
    Path(r"C:\Program Files (x86)\Tailscale\tailscale.exe"),
)


def binary() -> str:
    """Путь к tailscale.exe: PATH, затем стандартные папки Windows."""
    found = shutil.which("tailscale")
    if found:
        return found
    for candidate in _POSSIBLE_PATHS:
        if candidate.exists():
            return str(candidate)
    return ""


def _fresh() -> dict[str, Any]:
    """Спрашивает Tailscale сейчас, без кэша."""
    tool = binary()
    if not tool:
        return {
            "installed": False,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Tailscale не установлен на этом компьютере.",
        }
    try:
        done = subprocess.run(
            [tool, "status", "--json"],
            capture_output=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Не удалось спросить Tailscale. Попробуйте ещё раз.",
        }
    if done.returncode != 0:
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": ("Tailscale выключен. Запустите его на этом "
                        "компьютере и войдите в свой аккаунт."),
        }
    try:
        payload = json.loads((done.stdout or b"").decode("utf-8", "ignore"))
    except ValueError:
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Tailscale ответил непонятно. Попробуйте ещё раз.",
        }
    self_info = payload.get("Self") if isinstance(payload, dict) else None
    if not isinstance(self_info, dict):
        return {
            "installed": True,
            "running": False,
            "dns": "",
            "ips": [],
            "message": "Tailscale не сообщает адрес этой машины.",
        }
    ips = [str(item) for item in (self_info.get("TailscaleIPs") or [])
           if str(item).strip()]
    dns = str(self_info.get("DNSName") or "").strip().rstrip(".")
    running = bool(payload.get("BackendState") == "Running" or ips)
    return {
        "installed": True,
        "running": running,
        "dns": dns,
        "ips": ips,
        "message": ("Tailscale работает: телефон подключится с этого "
                    "адреса из любой сети." if running else
                    "Tailscale выключен."),
    }


def status(force: bool = False) -> dict[str, Any]:
    """Состояние Tailscale с кэшем на 10 секунд (экран не должен ждать)."""
    global _cache
    now = time.monotonic()
    with _lock:
        cached_at, cached = _cache
        if not force and cached and now - cached_at < _CACHE_SECONDS:
            return dict(cached)
    fresh = _fresh()
    if fresh.get("running"):
        with _lock:
            _cache = (now, fresh)
    return dict(fresh)


def host() -> str:
    """Адрес машины для QR: имя MagicDNS, иначе первый IP Tailscale."""
    state = status()
    if state.get("dns"):
        return str(state["dns"])
    ips = state.get("ips") or []
    return str(ips[0]) if ips else ""


def url(port: int) -> str:
    """Полная ссылка на программу для телефона через Tailscale."""
    name = host()
    return f"http://{name}:{port}/" if name else ""
