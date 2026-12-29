"""Маршруты живого диалога: SSE-поток, «Стоп», подтверждение опасного действия."""

from __future__ import annotations

import collections
import json
import queue
import threading
import time
from typing import Any

from fastapi import APIRouter, Body, File, UploadFile
from fastapi.responses import StreamingResponse

from .. import agent, attachments, config, db, documents, errors

router = APIRouter(tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

# Журнал хода по чатам: пользователь уходит с экрана чата, а агент работает.
# Вернувшись, клиент забирает шаги из журнала и дописывает новые.
RUNS: dict[int, dict[str, Any]] = {}
RUNS_LOCK = threading.Lock()
RUN_LOG = 500
# Follow-поток держит соединение не дольше этого времени: ход на сервере
# живёт дальше, а вернувшийся клиент подключается снова через attach().
FOLLOW_SECONDS = 600
# Тихий SSE-комментарий каждые несколько секунд простоя: соединение не
# выглядит мёртвым для браузера, а очередь событий ждёт с таймаутом.
HEARTBEAT_SECONDS = 15.0
STREAM_SECONDS = 1800.0


def _run_for(chat_id: int | None) -> dict[str, Any] | None:
    """Возвращает журнал чата, создавая его при первом обращении."""
    if not chat_id:
        return None
    with RUNS_LOCK:
        slot = RUNS.get(chat_id)
        if slot is None:
            slot = {
                "active": False,
                "done": False,
                "events": collections.deque(maxlen=RUN_LOG),
            }
            RUNS[chat_id] = slot
        return slot


def _start_run(chat_id: int | None) -> dict[str, Any] | None:
    """Новый ход: журнал чата очищается, прошлые шаги больше не нужны."""
    slot = _run_for(chat_id)
    if slot is None:
        return None
    with RUNS_LOCK:
        slot["events"].clear()
        slot["done"] = False
        slot["active"] = True
    return slot


def _log(slot: dict[str, Any] | None, event: dict[str, Any]) -> None:
    """Копит событие в журнале, чтобы вернувшийся клиент его увидел."""
    if slot is None:
        return
    with RUNS_LOCK:
        slot["events"].append(dict(event))
        if event.get("type") == "done":
            slot["done"] = True
            slot["active"] = False


def _finish_run(slot: dict[str, Any] | None) -> None:
    """Поток закончен: журнал остаётся для чтения и закрывается точкой."""
    if slot is None:
        return
    with RUNS_LOCK:
        if not slot["done"]:
            slot["done"] = True
            slot["events"].append({"type": "done"})
        slot["active"] = False


def _sse(event: dict[str, Any]) -> str:
    kind = event.get("type", "message")
    return f"event: {kind}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _files(value: Any) -> list[str]:
    """Пути вложений из payload: список путей, один путь или ничего."""
    if not value:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = [value]
    return [str(item) for item in items if str(item or "").strip()]


def _stream(runner, chat_id: int | None = None) -> StreamingResponse:
    """Запускает ход агента в потоке и отдаёт события клиенту.

    Ход агента живёт в своём потоке и не зависит от клиента: если пользователь
    ушёл с экрана чата, поток добивает ответ до конца, а события копятся в
    журнале чата (RUNS) для возвращающегося клиента.
    """
    events: "queue.Queue[dict[str, Any] | None]" = queue.Queue()
    slot = _start_run(chat_id)

    def emit(event: dict[str, Any]) -> None:
        events.put(event)
        _log(slot, event)

    def worker() -> None:
        try:
            runner(emit)
        except Exception as exc:  # noqa: BLE001 - поток не должен молчать
            emit({"type": "error", "message": errors.handle(exc, "поток чата")})
        finally:
            events.put(None)
            _finish_run(slot)

    threading.Thread(target=worker, daemon=True).start()

    def generate():
        started = time.monotonic()
        while True:
            try:
                item = events.get(timeout=HEARTBEAT_SECONDS)
            except queue.Empty:
                if time.monotonic() - started > STREAM_SECONDS:
                    break
                yield ": ping\n\n"
                continue
            if item is None:
                break
            yield _sse(item)

    return StreamingResponse(
        generate(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post("/chat/stream")
def chat_stream(payload: dict[str, Any] = Body(...)) -> StreamingResponse:
    chat_id = int(payload.get("chat_id") or 0)
    text = str(payload.get("text") or "").strip()
    files = _files(payload.get("files"))
    if not chat_id:
        raise errors.TarsError("Не выбран чат.", step="чат")
    if db.fetch_one("SELECT id FROM chats WHERE id = ?", (chat_id,)) is None:
        raise errors.TarsError("Чат не найден.", step="чат")
    if not text and not files:
        raise errors.TarsError("Сообщение пустое.", step="чат")
    if text.startswith("/"):
        from .routes_chats import run_command

        def runner(emit) -> None:
            try:
                result = run_command({"chat_id": chat_id, "text": text}, emit)
                if result.get("event"):
                    # Команда ответила карточкой (кнопки моделей): она уже
                    # ушла событием, второй раз текстом не дублируем.
                    emit({"type": "done"})
                    return
                emit({"type": "message", "role": "assistant",
                      "content": result["message"]})
            except errors.TarsError as exc:
                emit({"type": "error", "message": errors.handle(exc, "команда")})
            emit({"type": "done"})

        return _stream(runner, chat_id)
    return _stream(
        lambda emit: agent.run_chat(chat_id, text, emit, files), chat_id
    )


@router.post("/chat/upload")
async def chat_upload(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    """Сохраняет вложения чата в Data/uploads и возвращает список путей."""
    if not files:
        raise errors.TarsError("Выберите файлы для загрузки.", step="вложения")
    if len(files) > attachments.MAX_FILES:
        raise errors.TarsError(
            f"За раз можно загрузить не больше {attachments.MAX_FILES} файлов. "
            "Отправьте остальные отдельным сообщением.",
            step="вложения",
        )
    folder = config.DATA_DIR / "uploads"
    saved: list[dict[str, Any]] = []
    total = 0
    for item in files:
        data = await item.read()
        total += len(data)
        documents.check_upload(data, item.filename or "файл")
        if total > documents.MAX_UPLOAD_BYTES:
            raise errors.TarsError(
                "Вложения занимают больше 50 МБ. Отправьте их частями.",
                step="вложения",
            )
        path = documents.save_upload(folder, item.filename or "файл", data)
        saved.append({"name": path.name, "path": str(path), "size": len(data)})
    return {
        "ok": True,
        "count": len(saved),
        "files": [item["path"] for item in saved],
        "items": saved,
    }


@router.post("/chat/stop")
def chat_stop(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    chat_id = int(payload.get("chat_id") or 0)
    agent.request_stop(chat_id)
    return {"ok": True, "stopped": True}


@router.get("/chat/runs")
def chat_runs(chat_id: int = 0) -> dict[str, Any]:
    """Идёт ли ход агента: по ответу чат решает, подключаться к событиям."""
    slot = RUNS.get(int(chat_id or 0))
    if slot is None:
        return {"ok": True, "active": False, "done": False}
    with RUNS_LOCK:
        return {
            "ok": True,
            "active": bool(slot["active"]),
            "done": bool(slot["done"]),
        }


@router.get("/chat/events")
def chat_events(chat_id: int = 0) -> StreamingResponse:
    """События текущего хода: журнал для вернувшегося клиента и новые события."""
    slot = _run_for(int(chat_id or 0))

    def generate():
        if slot is None:
            yield _sse({"type": "done"})
            return
        started = time.monotonic()
        last_ping = started
        index = 0
        while True:
            with RUNS_LOCK:
                batch = list(slot["events"])[index:]
            if batch:
                index += len(batch)
                for event in batch:
                    yield _sse(event)
                continue
            with RUNS_LOCK:
                finished = slot["done"]
            if finished:
                break
            now = time.monotonic()
            if now - started > FOLLOW_SECONDS:
                break
            if now - last_ping >= 5.0:
                last_ping = now
                yield ": ping\n\n"
            time.sleep(0.2)
        yield _sse({"type": "done"})

    return StreamingResponse(
        generate(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post("/chat/answer")
def chat_answer(payload: dict[str, Any] = Body(...)) -> StreamingResponse:
    """Ответ пользователя агенту: текст ответа на вопрос или ключ доступа."""
    chat_id = int(payload.get("chat_id") or 0)
    value = str(payload.get("value") or "")
    kind = str(payload.get("kind") or "question")
    if kind not in ("question", "secret"):
        kind = "question"
    if not chat_id:
        raise errors.TarsError("Не выбран чат.", step="чат")
    return _stream(
        lambda emit: agent.answer_chat(chat_id, value, emit), chat_id
    )