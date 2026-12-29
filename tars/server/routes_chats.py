"""Маршруты чатов: список, создание, сообщения, режимы, встроенные команды."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors, mail, memory, providers, secrets, usage

router = APIRouter(tags=["chats"])

# Сжатие сессии: своя сводка вместо десятков старых сообщений.
COMPACT_PROMPT = (
    "Сожми переписку для сохранения контекста. Дай коротко: "
    "1) что просили; 2) что сделано до сжатия — списком по пунктам "
    "(какие документы, заявки, письма, ответы по закупкам); "
    "3) какие документы и данные собраны; 4) открытые вопросы и "
    "договорённости. Без воды и общих слов."
)
COMPACT_KEEP = 20
# Своё сжатие сессии: порог заполнения контекста в процентах. Сессия живёт
# на всё окно модели и сжимается только у самого предела, как в opencode.
AUTO_COMPACT_PERCENT = 95
# Ниже этого числа сообщений сжать нечего: сводка не короче оставшейся истории.
AUTO_COMPACT_MIN_MESSAGES = 26


def _public_chat(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "agent_id": row["agent_id"],
        "mode": row["mode"],
        "depth": row["depth"],
        "model_id": row["model_id"] or providers.current_model_id(),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/chats")
def list_chats() -> dict[str, Any]:
    rows = db.fetch_all("SELECT * FROM chats ORDER BY updated_at DESC, id DESC")
    return {"ok": True, "chats": [_public_chat(row) for row in rows]}


@router.post("/chats")
def create_chat(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    chat_id = db.execute(
        "INSERT INTO chats (title, agent_id, mode, depth, model_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            str(payload.get("title") or "Новый чат"),
            payload.get("agent_id"),
            str(payload.get("mode") or "do"),
            str(payload.get("depth") or "fast"),
            payload.get("model_id") or providers.current_model_id(),
        ),
    )
    return {"ok": True, "chat": _public_chat(db.fetch_one(
        "SELECT * FROM chats WHERE id = ?", (chat_id,)
    ) or {})}


@router.get("/chats/{chat_id}")
def get_chat(chat_id: int) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="чаты")
    return {"ok": True, "chat": _public_chat(row)}


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: int) -> dict[str, Any]:
    db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
    db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    return {"ok": True}


@router.put("/chats/{chat_id}")
def rename_chat(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Меняет название чата."""
    title = str(payload.get("title") or "").strip()
    if not title:
        raise errors.TarsError("Укажите название чата.", step="чаты")
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="чаты")
    db.execute(
        "UPDATE chats SET title = ?, updated_at = datetime('now') WHERE id = ?",
        (title, chat_id),
    )
    return {"ok": True, "chat": _public_chat(
        db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,)) or row
    )}


@router.get("/chats/{chat_id}/messages")
def chat_messages(chat_id: int) -> dict[str, Any]:
    rows = db.fetch_all(
        "SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)
    )
    for row in rows:
        row["tool_args"] = db.loads(row.get("tool_args"))
        row["steps"] = db.loads(row.get("steps"))
    return {"ok": True, "messages": rows}


@router.put("/chats/{chat_id}/mode")
def set_mode(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    mode = str(payload.get("mode") or "do")
    if mode not in ("do", "advise"):
        raise errors.TarsError(
            "Режим только «Сделай» (do) или «Советуй» (advise).", step="режим"
        )
    db.execute("UPDATE chats SET mode = ? WHERE id = ?", (mode, chat_id))
    return {"ok": True, "mode": mode}


@router.put("/chats/{chat_id}/depth")
def set_depth(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    depth = str(payload.get("depth") or "fast")
    if depth not in db.DEPTH_VALUES:
        raise errors.TarsError(
            "Анализ только «Быстрый» (fast), «Глубокий» (deep) или «Авто» (auto).",
            step="режим",
        )
    db.set_chat_depth(chat_id, depth)
    return {"ok": True, "depth": depth}


@router.put("/chats/{chat_id}/model")
def set_model(chat_id: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    model_id = str(payload.get("model_id") or "").strip()
    if not model_id:
        raise errors.TarsError("Укажите модель.", step="модель")
    db.execute("UPDATE chats SET model_id = ? WHERE id = ?", (model_id, chat_id))
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('model_id', ?)", (model_id,)
    )
    return {"ok": True, "model_id": model_id}


@router.get("/chats/{chat_id}/context")
def chat_context(chat_id: int) -> dict[str, Any]:
    """Расход контекста чата: токены провайдера или оценка по символам."""
    return {"ok": True, **usage.context_info(chat_id)}


def _summary_messages(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Старые сообщения чата одним списком для просьбы о сжатии."""
    items: list[dict[str, Any]] = []
    for row in rows:
        role = row["role"]
        content = str(row.get("content") or "")
        if role == "user":
            items.append({"role": "user", "content": content})
        elif role == "assistant":
            if content:
                items.append({"role": "assistant", "content": content})
        elif role == "tool":
            items.append(
                {
                    "role": "user",
                    "content": f"Результат инструмента "
                    f"{row.get('tool_name')}: {row.get('tool_result')}",
                }
            )
    return items


def _removed_tokens(rows: list[dict[str, Any]]) -> int:
    """Оценка сэкономленных токенов: текст удаляемых сообщений."""
    total = 0
    for row in rows:
        text = str(row.get("content") or "")
        if not text:
            text = str(row.get("tool_result") or "")
        total += memory.estimate_tokens(text)
    return total


def _tokens_text(value: int) -> str:
    if value >= 1000:
        return f"{round(value / 1000)} тыс."
    return str(value)


def compact_session(chat_id: int) -> dict[str, Any]:
    """Сердце сжатия: сводка модели вместо старых сообщений, свежие 20 остаются.

    Один путь для команды /compact и для собственного сжатия сессии: правило
    «сводка + последние 20 сообщений» меняется только здесь.
    """
    chat = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if chat is None:
        raise errors.TarsError("Чат не найден.", step="команды")
    rows = db.fetch_all(
        "SELECT id, role, content, tool_name, tool_result FROM messages "
        "WHERE chat_id = ? ORDER BY id",
        (chat_id,),
    )
    # За последними 20 сообщениями остаётся только прежняя сводка: сжимать нечего.
    if len(rows) - COMPACT_KEEP <= 1:
        return {
            "compacted": False,
            "message": f"Сжимать нечего: в чате {len(rows)} сообщений.",
        }
    old = rows[:-COMPACT_KEEP]
    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки.", step="команды"
        )
    model = chat.get("model_id") or providers.current_model_id()
    try:
        result = providers.chat(
            provider,
            model,
            [{"role": "system", "content": COMPACT_PROMPT}]
            + _summary_messages(old),
            stream=False,
        )
    except errors.ProviderError as exc:
        return {
            "compacted": False,
            "message": f"Сессию сжать не получилось: {exc.message}",
        }
    digest = result.text.strip()
    if not digest:
        return {
            "compacted": False,
            "message": "Сессию сжать не получилось: модель вернула пустой ответ.",
        }
    saved = _removed_tokens(old)
    db.execute(
        "INSERT INTO messages (chat_id, role, content, steps) VALUES (?, ?, ?, ?)",
        (
            chat_id,
            "assistant",
            f"Сжатие сессии\n\n{digest}",
            db.dumps({"compact": True}),
        ),
    )
    ids = [row["id"] for row in old]
    marks = ",".join("?" * len(ids))
    db.execute(
        f"DELETE FROM messages WHERE chat_id = ? AND id IN ({marks})",
        (chat_id, *ids),
    )
    db.execute(
        "UPDATE chats SET updated_at = datetime('now') WHERE id = ?", (chat_id,)
    )
    kept = len(rows) - len(old)
    return {
        "compacted": True,
        "before": len(rows),
        "after": kept + 1,
        "saved": saved,
    }


def compact_chat(chat_id: int) -> dict[str, Any]:
    """Сжатие по команде /compact: ответ пользователю одной фразой."""
    result = compact_session(chat_id)
    if not result.get("compacted"):
        return {"ok": True, "message": result.get("message") or "Сжимать нечего."}
    return {
        "ok": True,
        "message": f"Сессия сжата: было {result['before']} сообщений, "
        f"стало {result['after']}. "
        f"Остатки: последние {COMPACT_KEEP} сообщений и сводка. "
        f"Примерная экономия контекста: {_tokens_text(result['saved'])} токенов.",
    }


def auto_compact_enabled() -> bool:
    """Настройка «сжать сессию сама»: ключ settings auto_compact, по умолчанию включена."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'auto_compact'")
    if row is None:
        return True
    return str(row.get("value") or "") != "0"


def maybe_auto_compact(chat_id: int) -> dict[str, Any] | None:
    """Сжатие сессии перед ходом: порог контекста достигнут — чат сжимается сам.

    Возвращает числа для заметки в чат или None, если сжатие не нужно либо не
    получилось. Сбой сводки ход не ломает: пользователь получает обычный ответ.
    После сжатия доля контекста падает ниже порога, поэтому одно и то же
    заполнение повторно не сжимается.
    """
    if not auto_compact_enabled():
        return None
    total = int(
        db.scalar("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,)) or 0
    )
    if total < AUTO_COMPACT_MIN_MESSAGES:
        return None
    try:
        info = usage.context_info(chat_id)
    except errors.TarsError:
        return None
    limit = int(info.get("context_limit") or 0)
    used = int(info.get("used") or 0)
    if not limit or used < limit * AUTO_COMPACT_PERCENT // 100:
        return None
    try:
        result = compact_session(chat_id)
    except Exception:  # noqa: BLE001 - ход пользователя важнее сжатия
        return None
    if not result.get("compacted"):
        return None
    return {
        "before": int(result.get("before") or total),
        "after": int(result.get("after") or 0),
    }


# Сколько моделей показываем кнопками в команде /model.
MODEL_BUTTON_LIMIT = 20
# Заготовки провайдеров для команды /connect: пользователь повторяет фразу.
CONNECT_TEXT = (
    "Провайдеры, которые подключаются из чата:\n"
    "- RouterAI — https://routerai.ru\n"
    "- OpenRouter — https://openrouter.ai\n"
    "- DeepSeek — https://deepseek.com\n"
    "- OpenAI — https://openai.com\n"
    "- свой OpenAI-совместимый провайдер — нужны только Base URL и ключ\n"
    "Скажите так: подключи провайдера <название>, базовый адрес <url>, "
    "ключ <ключ>. Например: подключи провайдера OpenRouter, базовый адрес "
    "https://openrouter.ai/api/v1, ключ sk-or-...."
)
TENDERS_TEXT = (
    "Напишите, что искать, например: найди закупки на обслуживание "
    "кондиционеров в Москве. Можно уточнить цену, срок и регион: "
    "«найди закупки на поставку бумаги А4 до 200 тысяч рублей в "
    "Санкт-Петербурге»."
)
MODEL_EMPTY_TEXT = (
    "Список моделей пуст. Добавьте провайдера в Настройках или скажите "
    "«подключи провайдера RouterAI ключ ...»."
)
BACKUP_FALLBACK_TEXT = (
    "Скопируйте папку данных целиком — это и есть резервная копия. "
    "Папка: {path}."
)


def _model_options() -> list[dict[str, str]]:
    """Кнопки моделей: текущая первой, дальше по идентификатору."""
    rows = db.fetch_all("SELECT model_id, name FROM models ORDER BY model_id")
    current = providers.current_model_id()
    ordered = sorted(
        rows,
        key=lambda row: (str(row.get("model_id") or "") != current,
                         str(row.get("model_id") or "")),
    )
    options: list[dict[str, str]] = []
    for row in ordered[:MODEL_BUTTON_LIMIT]:
        model_id = str(row.get("model_id") or "").strip()
        if not model_id:
            continue
        label = str(row.get("name") or "").strip() or model_id
        options.append({"label": label, "value": model_id})
    return options


def model_command(chat_id: Any, emit: Any = None) -> dict[str, Any]:
    """Команда /model: список моделей кнопками, выбор сохраняется."""
    if not chat_id:
        raise errors.TarsError("Выберите чат, чтобы сменить модель.", step="команды")
    options = _model_options()
    if not options:
        return {"ok": True, "message": MODEL_EMPTY_TEXT}
    question = "Какую модель включить?"
    if emit is None:
        # Команду вызвали без потока (POST /api/commands): отвечаем текстом.
        current = providers.current_model_id()
        lines = [question]
        for item in options:
            mark = " ← текущая" if item["value"] == current else ""
            lines.append(f"- {item['value']} — {item['label']}{mark}")
        lines.append("Скажите «включи модель <идентификатор>», чтобы переключить.")
        return {"ok": True, "message": "\n".join(lines)}
    emit({
        "type": "question",
        "question": question,
        "options": options,
        "action": "model",
        "text": question,
    })
    # Текст ответа не нужен: команда ответила карточкой с кнопками.
    return {"ok": True, "event": True, "message": question}


def keys_command() -> dict[str, Any]:
    """Команда /keys: какие ключи заполнены, а какие нужно вставить."""
    known = list(secrets.KEY_NAMES)
    for name in secrets.list_names():
        if name not in known:
            known.append(name)
    missing = [name for name in known if not secrets.get_value(name)]
    filled = [name for name in known if secrets.get_value(name)]
    lines = ["Ключи доступа:"]
    if missing:
        lines.append("Не заполнены: " + ", ".join(missing) + ".")
    if filled:
        masks = [
            f"{name} ({secrets.mask(secrets.get_value(name))})" for name in filled
        ]
        lines.append("Заполнены: " + ", ".join(masks) + ".")
    lines.append(
        "Вставьте ключ следующим сообщением, агент его сохранит: "
        "значение видно только вам и в чат не печатается."
    )
    return {"ok": True, "message": "\n".join(lines)}


def mode_command(chat_id: int, advise: bool) -> dict[str, Any]:
    """Команда /do и /advise: режим работы агента для этого чата."""
    mode = "advise" if advise else "do"
    _chat_row(chat_id)
    db.execute(
        "UPDATE chats SET mode = ?, updated_at = datetime('now') WHERE id = ?",
        (mode, chat_id),
    )
    title = "Советуй" if advise else "Сделай"
    return {"ok": True, "message": f"Режим «{title}» включён для этого чата."}


def depth_command(chat_id: int, deep: bool) -> dict[str, Any]:
    """Команда /deep и /fast: глубина анализа для чата и для новых чатов."""
    depth = "deep" if deep else "fast"
    _chat_row(chat_id)
    db.set_chat_depth(chat_id, depth)
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('default_depth', ?)",
        (depth,),
    )
    title = "Глубокий" if deep else "Быстрый"
    return {
        "ok": True,
        "message": f"Анализ «{title}» включён для этого чата и для новых чатов.",
    }


def memory_command() -> dict[str, Any]:
    """Команда /memory: список сохранённых правил."""
    rules = memory.list_rules(enabled_only=True)
    if not rules:
        return {
            "ok": True,
            "message": "Сохранённых правил нет. Скажите: «Запомни правило: "
            "шрифт 14».",
        }
    lines = [f"- {rule['text']}" for rule in rules]
    return {"ok": True, "message": "Правила:\n" + "\n".join(lines)}


def backup_command() -> str:
    """Команда /backup: резервная копия той же функцией, что и маршрут."""
    fallback = BACKUP_FALLBACK_TEXT.format(path=config.DATA_DIR)
    try:
        from .routes_backup import _backup_name, _build_archive
    except Exception:  # noqa: BLE001 - маршрут может быть недоступен
        return fallback
    try:
        target = _build_archive()
    except errors.TarsError as exc:
        return f"Резервную копию сделать не получилось: {exc.message}\n{fallback}"
    except Exception as exc:  # noqa: BLE001 - сбой архива не роняет чат
        errors.log_error(exc, "резервная копия")
        return f"Резервную копию сделать не получилось.\n{fallback}"
    return (
        f"Резервная копия готова: {_backup_name()}.\n"
        f"Файл: {target}\n"
        "Скачать её можно в Настройках, раздел «Данные». Файл остаётся "
        "во временной папке: после скачивания его можно удалить."
    )


def _chat_row(chat_id: int) -> dict[str, Any]:
    """Строка чата: команды меняют настройки этого чата."""
    row = db.fetch_one("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if row is None:
        raise errors.TarsError("Чат не найден.", step="команды")
    return row


@router.post("/commands")
def run_command(payload: dict[str, Any] = Body(...), emit: Any = None) -> dict[str, Any]:
    """Команды чата: /clear, /compact, /help, /skills, /agents и новые.

    emit — поток событий SSE. Команда, которая отвечает карточкой с кнопками
    (/model), отправляет событие «question» сама и возвращает event: True.
    """
    text = str(payload.get("text") or "").strip()
    if not text.startswith("/"):
        raise errors.TarsError("Это не команда. Команды начинаются с «/».", step="команды")
    command = text.split()[0].lower()
    if command == "/clear":
        chat_id = payload.get("chat_id")
        if chat_id:
            db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        return {"ok": True, "message": "История чата очищена."}
    if command == "/compact":
        chat_id = payload.get("chat_id")
        if not chat_id:
            raise errors.TarsError("Выберите чат, чтобы сжать сессию.", step="команды")
        return compact_chat(int(chat_id))
    if command == "/help":
        return {
            "ok": True,
            "message": "Команды: /clear очистить чат, /compact сжать длинную "
            "сессию, /skills навыки, /agents субагенты. "
            "Субагента вызывайте так: @Юрист проверь договор. "
            "Правило запомните так: Запомни правило: шрифт 14.\n"
            "Ещё: /model сменить модель, /keys какие ключи заполнены, "
            "/connect как подключить провайдера, /fast быстрый анализ, "
            "/deep глубокий анализ, /do режим «Сделай», /advise режим "
            "«Советуй», /tenders как искать закупки, /memory правила, "
            "/backup резервная копия, /doctor диагностика почты "
                "(«/doctor selftest» — с тестовым письмом).",
        }
    if command == "/skills":
        items = memory.list_skills()
        if not items:
            return {"ok": True, "message": "Навыков пока нет. Добавьте их в Настройках."}
        lines = [f"- {item['name']}" for item in items]
        return {"ok": True, "message": "Навыки:\n" + "\n".join(lines)}
    if command == "/model":
        return model_command(payload.get("chat_id"), emit)
    if command == "/keys":
        return keys_command()
    if command == "/connect":
        return {"ok": True, "message": CONNECT_TEXT}
    if command in ("/fast", "/deep"):
        chat_id = payload.get("chat_id")
        if not chat_id:
            raise errors.TarsError("Выберите чат, чтобы сменить глубину анализа.",
                                   step="команды")
        return depth_command(int(chat_id), command == "/deep")
    if command in ("/do", "/advise"):
        chat_id = payload.get("chat_id")
        if not chat_id:
            raise errors.TarsError("Выберите чат, чтобы сменить режим.",
                                   step="команды")
        return mode_command(int(chat_id), command == "/advise")
    if command == "/tenders":
        return {"ok": True, "message": TENDERS_TEXT}
    if command == "/memory":
        return memory_command()
    if command == "/backup":
        return {"ok": True, "message": backup_command()}
    if command == "/doctor":
        # Диагностика почты из чата: файлы журналов заказчик не пришлёт.
        rest = text.split()[1:]
        mode = "selftest" if rest and rest[0].lower() == "selftest" else "check"
        return {"ok": True, "message": mail.tool_mail_doctor({"mode": mode})}
    raise errors.TarsError(
        f"Команда {command} пока не поддерживается. Доступны: /clear, /compact, "
        "/help, /model, /keys, /connect, /fast, /deep, /do, /advise, /tenders, "
        "/memory, /backup, /skills, /agents, /doctor.",
        step="команды",
    )