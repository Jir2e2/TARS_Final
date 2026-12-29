"""Запуск программы: uvicorn на свободном порту и окно pywebview."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path

import uvicorn

from . import config

WINDOW_TITLE = "ТАРС • Универсальный ИИ-агент"
WINDOW_SIZE = (1280, 860)
WINDOW_MIN = (420, 720)


def restore_console_streams() -> None:
    """В оконном режиме у процесса нет консоли: sys.stdout и sys.stderr равны None.

    Библиотеки вроде uvicorn обращаются к sys.stderr напрямую, поэтому подменяем
    потоком в пусто. Иначе запуск падает с ошибкой на настройке журналов.
    """
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


restore_console_streams()

BUSY_PAGE = """<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ТАРС • Порт занят</title>
<style>
 body { margin:0; min-height:100vh; display:flex; align-items:center;
        justify-content:center; background:#0F172A; color:#F8FAFC;
        font-family:Inter, "Segoe UI", system-ui, sans-serif; padding:24px; }
 .card { background:#222735; border:1px solid #334155; border-radius:16px;
         padding:28px; max-width:520px; }
 h1 { font-size:20px; margin:0 0 12px; }
 p { color:#94A3B8; line-height:1.5; margin:0 0 12px; }
 button { background:#3ECF8E; color:#06210F; border:0; border-radius:10px;
          padding:12px 18px; font:inherit; font-weight:600; cursor:pointer; }
 button:hover { filter:brightness(1.08); }
</style></head><body><div class="card">
<h1>Порты 8000-8050 заняты</h1>
<p>ТАРС не смог занять ни один порт из диапазона 8000-8050.
   Закройте другую копию программы или освободите порт.</p>
<p id="status">Жду свободный порт… Проверяю каждые 3 секунды.</p>
<button id="retry">Повторить</button>
</div>
<script>
 document.getElementById('retry').onclick = function () {
   document.getElementById('status').textContent = 'Проверяю порты заново…';
   location.reload();
 };
</script></body></html>
"""


def build_server(port: int | None = None) -> uvicorn.Server:
    """Собирает конфигурацию uvicorn. Слушает 0.0.0.0 для доступа с телефона."""
    from .server.app import create_app

    port = port or config.find_free_port()
    config.ACTIVE_PORT = port
    return uvicorn.Server(
        uvicorn.Config(
            create_app(),
            host=config.HOST,
            port=port,
            log_level="warning",
            access_log=False,
        )
    )


def busy_page_path():
    config.ensure_dirs()
    path = config.DATA_DIR / "port_busy.html"
    path.write_text(BUSY_PAGE, encoding="utf-8")
    return path


class SaveApi:
    """Нативный диалог «Сохранить как» для окна программы.

    Веб-просмотрщик внутри окна не показывает системный диалог сохранения,
    файл молча уходил в служебную папку. Этот мост даёт настоящее окно
    Windows, где пользователь выбирает папку и имя.
    """

    def save_file(self, filename: str, data: str) -> str:
        """Сохраняет файл через системный диалог. Отмена — пустая строка."""
        import base64

        try:
            import webview

            window = webview.active_window()
            if window is None:
                return ""
            chosen = window.create_file_dialog(
                webview.SAVE_DIALOG, save_filename=str(filename or "TARS-файл")
            )
            if not chosen:
                return ""
            if isinstance(chosen, (list, tuple)):
                chosen = chosen[0] if chosen else ""
            if not chosen:
                return ""
            Path(chosen).write_bytes(base64.b64decode(data))
            return str(chosen)
        except Exception as exc:  # noqa: BLE001 - диалог мог не открыться
            from . import errors

            errors.log_error(exc, "диалог сохранения")
            return ""


def open_window(port: int) -> None:
    """Открывает окно программы. Без графики работа продолжается без окна."""
    url = f"http://{config.WINDOW_HOST}:{port}"
    try:
        import webview

        webview.create_window(
            WINDOW_TITLE, url,
            width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
            min_size=WINDOW_MIN,
            js_api=SaveApi(),
        )
        webview.start()
    except Exception as exc:  # noqa: BLE001 - нет графики не повод не работать
        from . import errors

        errors.log_error(exc, "окно")
        print(
            f"Окно открыть не получилось. Откройте в браузере: {url}",
            file=sys.stderr,
        )


def watch_free_port(window) -> None:
    """Ждёт свободный порт и переключает окно на рабочий адрес."""

    def worker() -> None:
        for _ in range(40):
            time.sleep(3)
            try:
                port = config.find_free_port()
            except RuntimeError:
                continue
            try:
                server = build_server(port)
            except Exception:  # noqa: BLE001 - порт мог занять кто-то ещё
                continue
            threading.Thread(target=server.run, daemon=True).start()
            window.load_url(f"http://{config.WINDOW_HOST}:{port}")
            return

    threading.Thread(target=worker, daemon=True).start()


def open_busy_window() -> None:
    """Показывает экран «Порты заняты» с кнопкой «Повторить»."""
    try:
        import webview

        window = webview.create_window(
            WINDOW_TITLE, busy_page_path().as_uri(),
            width=680, height=420, min_size=(360, 480),
        )
        watch_free_port(window)
        webview.start()
        return
    except Exception as exc:  # noqa: BLE001 - нет графики не повод не работать
        from . import errors

        errors.log_error(exc, "окно занятых портов")
    print(
        "Все порты 8000-8050 заняты. Освободите порт и нажмите «Повторить».",
        file=sys.stderr,
    )


_key_watch_started = False


def start_key_watch_daemon() -> None:
    """Слежение за API-ключом провайдера: остаток лимита, credits, активность.

    Поток демон по образцу туннеля: проверка при запуске и дальше каждые
    KEY_WATCH_PERIOD_SECONDS. Результат лежит в настройке key_watch_state,
    поэтому интерфейс и агент читают цифры без сети. Критическое
    предупреждение пишется в журнал ошибок. Любая ошибка потока не роняет
    программу.
    """
    global _key_watch_started
    if _key_watch_started:
        return
    _key_watch_started = True

    def worker() -> None:
        from . import key_watch

        while True:
            try:
                state = key_watch.status(force=True)
                if state.get("level") == "error":
                    errors.log_error(
                        state.get("message") or "проблема с API-ключом",
                        "ключ провайдера",
                    )
            except Exception as exc:  # noqa: BLE001 - слежение не роняет запуск
                errors.log_error(exc, "слежение за ключом")
            time.sleep(config.KEY_WATCH_PERIOD_SECONDS)

    threading.Thread(target=worker, daemon=True, name="key-watch").start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TARS: универсальный ИИ-агент")
    parser.add_argument("--no-window", action="store_true", help="без окна pywebview")
    parser.add_argument("--port", type=int, default=0, help="фиксированный порт")
    args = parser.parse_args(argv)

    config.ensure_dirs()
    try:
        if args.port:
            config.ACTIVE_PORT = args.port
            import uvicorn as _uvicorn

            from .server.app import create_app

            start_key_watch_daemon()
            _uvicorn.run(
                create_app(),
                host=config.HOST,
                port=args.port,
                log_level="warning",
                access_log=False,
            )
            return 0
        server = build_server()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        from . import errors

        errors.log_error(exc, "порты")
        if not args.no_window:
            open_busy_window()
        return 2

    port = server.config.port
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    print(f"TARS работает: http://{config.WINDOW_HOST}:{port}", flush=True)
    start_key_watch_daemon()
    if args.no_window or "--no-window" in sys.argv:
        try:
            thread.join()
        except KeyboardInterrupt:
            server.should_exit = True
        return 0
    open_window(port)
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())