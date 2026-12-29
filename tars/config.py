"""Общие пути и настройки расположения данных TARS."""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent

if getattr(sys, "frozen", False):
    # Собранный TARS.exe: папка Data лежит рядом с программой.
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = PACKAGE_DIR.parent

DATA_DIR = APP_DIR / "Data"
DB_PATH = DATA_DIR / "tars.db"
SECRET_KEY_PATH = DATA_DIR / "secret.key"
LOG_PATH = DATA_DIR / "tars_error.log"
KEYS_ENV_PATH = APP_DIR / "keys.env"
STATIC_DIR = PACKAGE_DIR / "server" / "static"

PORT_RANGE = range(8000, 8051)
HOST = "0.0.0.0"
WINDOW_HOST = "127.0.0.1"

DEFAULT_MODEL = "z-ai/glm-5.3-flash"
DEFAULT_PROVIDER_NAME = "RouterAI"
DEFAULT_BASE_URL = "https://routerai.ru"

# Потолок шагов агента. Агент сам решает, когда закончить, поэтому запас
# большой: по 15 шагам длинные задачи не успевали и обрывались на середине.
# Потолок шагов одного хода: 150 шагов сжигали часы и деньги. Доводка до
# 60 плюс кэш повторов в ходе: одинаковый вызов второй раз не тащит
# документ заново. Предел достигается — программа собирает отчёт,
# «продолжай» продолжает работу.
AGENT_MAX_STEPS = 60
MEMORY_TOKEN_BUDGET = 6000
NETWORK_RETRIES = 3
NETWORK_PAUSE_SECONDS = 1.5
# Предел результата инструмента. Молчаливой обрезки нет: предел заведён
# только против аварийного вывода (миллионы знаков из архива), а пометка
# обрезки называет точные размеры и как дочитать остаток.
TOOL_RESULT_LIMIT = 20000000
# Фоновое слежение за API-ключом провайдера: пауза между проверками.
KEY_WATCH_PERIOD_SECONDS = 1800
APP_VERSION = "1.0.0"
# Префикс статики с версией: после обновления программы URL меняются,
# и браузер не отдаёт старые файлы интерфейса из кэша.
STATIC_PREFIX = f"/app-{APP_VERSION}"
APP_STAGE = 5
ACTIVE_PORT = 0


def ensure_dirs() -> None:
    """Создаёт папку Data и её подпапки, если их нет."""
    for path in (
        DATA_DIR,
        DATA_DIR / "artifacts",
        DATA_DIR / "fonts",
        DATA_DIR / "stamps",
        DATA_DIR / "tools",
        DATA_DIR / "staff_docs",
        DATA_DIR / "kb",
        DATA_DIR / "ocr",
        DATA_DIR / "archives",
        DATA_DIR / "previews",
        DATA_DIR / "reports",
        DATA_DIR / "shell_output",
    ):
        path.mkdir(parents=True, exist_ok=True)


_online_lock = threading.Lock()
_online_cache: tuple[float, bool] = (0.0, True)


def online(timeout: float = 2.0) -> bool:
    """Проверяет выход в интернет. Ответ запоминается на 10 секунд."""
    global _online_cache
    now = time.monotonic()
    with _online_lock:
        checked, result = _online_cache
        if now - checked < 10.0:
            return result
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=timeout):
            answer = True
    except OSError:
        answer = False
    with _online_lock:
        _online_cache = (time.monotonic(), answer)
    return answer


def find_free_port(host: str = WINDOW_HOST, ports: range = PORT_RANGE) -> int:
    """Возвращает первый свободный порт из диапазона."""
    del host  # проверяем wildcard-адрес: он видит занятость любым слушателем
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            # Без SO_REUSEADDR: на Windows этот флаг позволяет занять
            # порт, который уже слушает другая программа, и проверка
            # соврёт. Порт из TIME_WAIT тоже не подходит: его пропускаем.
            # Адрес 0.0.0.0, а не 127.0.0.1: занятый одним адресом порт
            # на 127.0.0.1 выглядит свободным, а серверу нужен 0.0.0.0.
            try:
                sock.bind(("0.0.0.0", port))
            except OSError:
                continue
            return port
    raise RuntimeError(
        "Все порты 8000-8050 заняты. Освободите порт и нажмите «Повторить»."
    )