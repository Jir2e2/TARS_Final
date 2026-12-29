"""Проверки авто-глубины размышлений: правила, классификатор, хранение, интерфейс."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from tars import config, db, depth_pick, errors, providers  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "tars" / "server" / "static"
CHAT_JS = STATIC / "js" / "chat.js"
STREAM_JS = STATIC / "js" / "chat_stream.js"

# Неоднозначное сообщение: правила молчат, длина в границах 20..400.
VAGUE = "Нужно подумать, как это оформить"
# Слабый сигнал работы: два числа. Правила молчат, но без классификатора
# консервативный выбор идёт в глубокий разбор.
VAGUE_WEAK = "Нужно подумать, как оформить 2 пункта и 3 строки"
# Неоднозначное без слабого сигнала: быстрый ответ.
VAGUE_CALM = "Сегодня будет плохая погода, наверное"


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Своя база в временной папке: проверки не трогают боевые данные."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "tars.db")
    db._conn = None
    yield
    db._conn = None


def stub_classifier(depth: str = "deep", reason: str = "разбор закупки"):
    """Классификатор-заглушка: запоминает вызовы, отвечает заданным словом."""
    calls: list[str] = []

    def classifier(text: str) -> tuple[str, str]:
        calls.append(text)
        return depth, reason

    return classifier, calls


# ---- Правила ---------------------------------------------------------------

@pytest.mark.parametrize(
    "text",
    [
        "Разбери закупку на кабель",
        "Найди тендер на обслуживание кондиционеров",
        "Проверь почту и отправь письмо",
        "Какие есть извещения о конкурсе",
        "Сделай сравнение торгов по позициям",
        "В дедлайне счёт 4 на оплату",
        "Разбери документ и пересчитай суммы",
        "Сделай это до 16:00 завтра",
        "Итого 125000, налог 22500, остаток 102500",
        "задача " * 90,
    ],
)
def test_rules_pick_deep(text):
    depth, reason = depth_pick.pick_depth(text)
    assert depth == "deep"
    assert reason


@pytest.mark.parametrize(
    "text",
    [
        "привет",
        "Здравствуйте!",
        "как дела?",
        "спасибо",
        "стоп",
        "продолжай",
        "да",
        "нет",
        "согласен, подтверждаю",
    ],
)
def test_rules_pick_fast(text):
    assert depth_pick.pick_depth(text)[0] == "fast"


def test_quote_of_tool_output_answers_fast():
    # Ключевое слово внутри цитаты прошлого результата не повод думать.
    depth, reason = depth_pick.pick_depth("Разбери закупку", quote_only=True)
    assert depth == "fast"
    assert "цитата" in reason


def test_attachment_picks_deep():
    assert depth_pick.pick_depth("посмотри вложение",
                                 attachments=["договор.pdf"])[0] == "deep"
    assert depth_pick.pick_depth("посмотри вложение", attachments=2)[0] == "deep"
    # Без вложений отвечают правила.
    assert depth_pick.pick_depth("посмотри вложение") == (
        "fast", "непонятное сообщение — быстрый ответ")


def test_short_reply_without_marks_does_not_need_model():
    assert depth_pick.NEEDS_CLASSIFIER("мм") is False
    assert depth_pick.pick_depth("мм")[0] == "fast"


# ---- Когда зовём классификатор --------------------------------------------

def test_classifier_runs_only_for_ambiguous_message():
    classifier, calls = stub_classifier()
    for text in ("Разбери закупку", "привет", "задача " * 90):
        assert depth_pick.NEEDS_CLASSIFIER(text) is False
        assert depth_pick.pick_depth(text, classifier=classifier)[0] in (
            "fast", "deep")
    assert calls == []
    assert depth_pick.NEEDS_CLASSIFIER(VAGUE) is True
    depth, reason = depth_pick.pick_depth(VAGUE, classifier=classifier)
    assert depth == "deep"
    assert reason.startswith("неоднозначное сообщение — уточнил классификатор")
    assert calls == [VAGUE]


def test_classifier_error_falls_back_to_rules():
    def broken(text: str) -> tuple[str, str]:
        raise RuntimeError("нет связи с провайдером")

    depth, reason = depth_pick.pick_depth(VAGUE_WEAK, classifier=broken)
    assert depth == "deep"
    assert reason == "классификатор недоступен — выбрано по правилам"

    depth, reason = depth_pick.pick_depth(VAGUE_CALM, classifier=broken)
    assert depth == "fast"
    assert reason == "классификатор недоступен — выбрано по правилам"


def test_classifier_garbage_answer_falls_back_to_rules():
    def odd(text: str) -> tuple[str, str]:
        return "может быть", "не знаю"

    depth, reason = depth_pick.pick_depth(VAGUE_WEAK, classifier=odd)
    assert depth == "deep"
    assert reason == "классификатор недоступен — выбрано по правилам"


# ---- Разбор ответа классификатора -----------------------------------------

def test_parse_classifier_answer():
    assert depth_pick.parse_classifier_answer("deep\nразбор закупки") == (
        "deep", "разбор закупки")
    assert depth_pick.parse_classifier_answer("Fast") == ("fast", "")
    long_reason = "разбор закупки почты писем дедлайна сроков и документов сегодня"
    _, reason = depth_pick.parse_classifier_answer(f"deep\n{long_reason}")
    assert reason.split() == long_reason.split()[:8]
    for bad in ("", "может быть", "оба варианта", "**скорый** ответ"):
        with pytest.raises(ValueError):
            depth_pick.parse_classifier_answer(bad)


# ---- Вызов модели через провайдер ----------------------------------------

def test_classify_via_model_uses_provider_layer(temp_db, monkeypatch):
    provider = {"id": 1, "base_url": "https://routerai.ru"}
    monkeypatch.setattr(providers, "active_provider", lambda: provider)
    seen: dict = {}

    def fake_chat(provider_arg, model, messages, **kwargs):
        seen.update(model=model, messages=messages, kwargs=kwargs)
        return providers.ChatResult(text="deep\nразбор закупки", model=model)

    monkeypatch.setattr(providers, "chat", fake_chat)
    db.execute(
        "INSERT INTO settings (key, value) VALUES ('DEPTH_CLASSIFIER_MODEL', ?)",
        ("мелкая-модель",),
    )
    assert depth_pick.classify_depth_via_model("проверь почту") == (
        "deep", "разбор закупки")

    assert seen["model"] == "мелкая-модель"
    assert seen["kwargs"]["temperature"] == 0
    assert seen["kwargs"]["reasoning_effort"] == "none"
    assert 0 < seen["kwargs"]["max_tokens"] <= depth_pick.CLASSIFIER_MAX_TOKENS
    assert "tools" not in seen["kwargs"] and not seen["kwargs"].get("tools")
    roles = [item["role"] for item in seen["messages"]]
    assert roles == ["system", "user"]
    assert "fast или deep" in seen["messages"][0]["content"]
    assert seen["messages"][1]["content"] == "проверь почту"


def test_classify_via_model_truncates_long_text(temp_db, monkeypatch):
    monkeypatch.setattr(
        providers, "active_provider",
        lambda: {"id": 1, "base_url": "https://routerai.ru"},
    )
    seen: dict = {}

    def fake_chat(provider_arg, model, messages, **kwargs):
        seen["len"] = len(messages[1]["content"])
        return providers.ChatResult(text="fast", model=model)

    monkeypatch.setattr(providers, "chat", fake_chat)
    depth_pick.classify_depth_via_model("длинное " * 900)
    assert seen["len"] == depth_pick.CLASSIFIER_TEXT_LIMIT


def test_classify_via_model_without_provider_raises(monkeypatch):
    monkeypatch.setattr(providers, "active_provider", lambda: None)
    with pytest.raises(errors.TarsError):
        depth_pick.classify_depth_via_model("проверь почту")


def test_classifier_model_setting(temp_db):
    assert depth_pick.classifier_model() == config.DEFAULT_MODEL
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) "
        "VALUES ('DEPTH_CLASSIFIER_MODEL', ?)",
        ("своя-мелкая-модель",),
    )
    assert depth_pick.classifier_model() == "своя-мелкая-модель"


# ---- Событие для интерфейса и точка подключения агента --------------------

def test_event_payload_shape():
    assert depth_pick.event_payload("deep", "разбор закупки", True) == {
        "type": "depth",
        "depth": "deep",
        "reason": "разбор закупки",
        "auto": True,
    }
    assert depth_pick.event_payload("средний", "")["depth"] == "fast"
    assert depth_pick.event_payload("fast", "простой вопрос")["auto"] is False


def test_resolve_turn_depth_keeps_manual_choice():
    assert depth_pick.resolve_turn_depth("deep", "привет") == (
        "deep", "выбрано вручную")
    assert depth_pick.resolve_turn_depth("fast", "Разбери почту") == (
        "fast", "выбрано вручную")
    assert depth_pick.resolve_turn_depth("", "Разбери почту") == (
        "fast", "выбрано вручную")


def test_resolve_turn_depth_auto_picks_by_rules():
    assert depth_pick.resolve_turn_depth("auto", "Разбери закупку") == (
        "deep", "разбор закупки")
    classifier, calls = stub_classifier()
    depth, reason = depth_pick.resolve_turn_depth("auto", VAGUE, classifier=classifier)
    assert depth == "deep"
    assert reason.startswith("неоднозначное сообщение")
    assert calls == [VAGUE]


def test_resolve_turn_depth_auto_without_classifier_falls_back(monkeypatch):
    monkeypatch.setattr(providers, "active_provider", lambda: None)
    assert depth_pick.resolve_turn_depth("auto", VAGUE_WEAK) == (
        "deep", "классификатор недоступен — выбрано по правилам")


def test_chat_depth_stores_auto(temp_db):
    from tars.server import routes_chats

    assert "auto" in db.DEPTH_VALUES
    chat_id = db.execute("INSERT INTO chats (title) VALUES (?)", ("проверка",))
    answer = routes_chats.set_depth(chat_id, {"depth": "auto"})
    assert answer == {"ok": True, "depth": "auto"}
    row = db.fetch_one("SELECT depth FROM chats WHERE id = ?", (chat_id,))
    assert row["depth"] == "auto"
    with pytest.raises(errors.TarsError):
        routes_chats.set_depth(chat_id, {"depth": "средний"})


def test_db_set_chat_depth_rejects_unknown_value(temp_db):
    chat_id = db.execute("INSERT INTO chats (title) VALUES (?)", ("проверка",))
    db.set_chat_depth(chat_id, "auto")
    assert db.fetch_one("SELECT depth FROM chats WHERE id = ?",
                       (chat_id,))["depth"] == "auto"
    with pytest.raises(ValueError):
        db.set_chat_depth(chat_id, "средний")


# ---- Интерфейс ------------------------------------------------------------

def test_ui_offers_auto_depth_option():
    # Проверяем исходники: в проекте нет запуска интерфейса в проверках.
    text = CHAT_JS.read_text(encoding="utf-8")
    assert '<option value="auto">Авто</option>' in text
    assert 'id="depth-note"' in text
    assert "onDepth:" in text


def test_ui_shows_chosen_depth_from_event():
    text = STREAM_JS.read_text(encoding="utf-8")
    assert 'case "depth": if (onDepth) onDepth(event); break;' in text


def test_ui_note_shows_reason():
    text = CHAT_JS.read_text(encoding="utf-8")
    assert "Размышления:" in text
    assert "Причина:" in text


# ---- Подключение к ходу агента ----------------------------------------------
#
# Полный ход собираем по образцу tests/stage_evidence_gate.py: сессия агента и
# её метод _loop, а провайдер модели, реестр инструментов и классификатор
# глубины подменяем. Сеть не трогаем: classify_depth_via_model по умолчанию
# падает, если кто-то её вызовет.

from typing import Any  # noqa: E402

from tars import (  # noqa: E402
    agent,
    clock,
    evidence,
    scheduler,
    tools,
)

MAIN_MODEL = "test/main"
# Ответ модели без утверждений о фактах: шлюз реальности его не задерживает.
FINAL_TEXT = "Ответ модели без утверждений о фактах."
TENDER_TEXT = "разбери закупку №123"
SMALL_TALK = "привет"
DEMO_SCHEMAS = [{
    "type": "function",
    "function": {"name": "demo_tool", "parameters": {"type": "object",
                                                    "properties": {}}},
}]


def classifier_refuses(text: str) -> tuple[str, str]:
    """Классификатор, который обязан остаться невызванным."""
    raise AssertionError("классификатор глубины не нужен: правила решили ход")


def run_turn(monkeypatch, depth: str, user_text: str, events: list,
             attachments=None, classifier=classifier_refuses,
             steps: int = 2) -> tuple[Any, list]:
    """Один полный ход агента и уровень размышлений каждого запроса.

    Швы, которые здесь используем:
      * AgentSession._loop — точка подключения глубины и события «depth»;
      * providers.chat — смотрим reasoning_effort настоящего запроса;
      * tools.REGISTRY.execute — инструмент без сети;
      * depth_pick.classify_depth_via_model — по умолчанию падает.
    """
    chat_id = int(db.execute(
        "INSERT INTO chats (title, depth) VALUES (?, ?)", ("глубина хода", depth)
    ))
    agent.clear_stop(chat_id)
    session = agent.AgentSession(chat_id, events.append)
    session.chat = {"id": chat_id, "model_id": MAIN_MODEL,
                    "mode": "do", "depth": depth}
    session.messages = [{"role": "user", "content": user_text}]
    session.last_user_text = user_text
    session.turn_attachments = attachments
    session.evidence = {evidence.CLOCK_KEY: clock.msk_str()}
    efforts: list = []
    state = {"n": 0}

    def fake_chat(provider, model, messages, **kwargs):
        efforts.append(kwargs.get("reasoning_effort"))
        state["n"] += 1
        if state["n"] < steps:
            result = providers.ChatResult(model=model,
                                          finish_reason="tool_calls")
            result.tool_calls.append(providers.ToolCall(
                id=f"call_{state['n']}", name="demo_tool",
                arguments={"n": state["n"]},
            ))
            return result
        return providers.ChatResult(text=FINAL_TEXT, model=model,
                                    finish_reason="stop")

    def fake_execute(name, arguments, mode="do", approve=False):
        return tools.ToolResult(name=str(name), status="ok",
                                output="инструмент отработал")

    monkeypatch.setattr(providers, "active_provider", lambda: {"name": "тест"})
    monkeypatch.setattr(providers, "chat", fake_chat)
    monkeypatch.setattr(tools.REGISTRY, "execute", fake_execute)
    monkeypatch.setattr(agent.depth_pick, "classify_depth_via_model", classifier)
    session._loop()
    return session, efforts


def depth_events(events: list) -> list:
    return [item for item in events if item.get("type") == "depth"]


def test_turn_auto_picks_deep_for_tender(temp_db, monkeypatch):
    """Закупка в чате «auto»: размышления «high» и одно событие глубины."""
    events: list = []
    session, efforts = run_turn(monkeypatch, "auto", TENDER_TEXT, events)
    assert efforts == ["high", "high"]
    assert depth_events(events) == [{
        "type": "depth",
        "depth": "deep",
        "reason": "разбор закупки",
        "auto": True,
    }]
    # Событие уходит один раз на ход и раньше первого шага, хотя в ходе
    # был вызов инструмента.
    first_step = next(index for index, item in enumerate(events)
                      if item.get("type") == "step")
    assert events.index(depth_events(events)[0]) < first_step
    assert session.steps == 2


@pytest.mark.parametrize("depth,text,effort", [
    ("deep", SMALL_TALK, "high"),
    ("fast", TENDER_TEXT, "none"),
])
def test_turn_keeps_manual_depth_without_classifier(temp_db, monkeypatch,
                                                    depth, text, effort):
    """Ручной выбор глубины: поведение прежнее, классификатор не зовём."""
    events: list = []
    _, efforts = run_turn(monkeypatch, depth, text, events)
    assert efforts == [effort, effort]
    assert depth_events(events) == [{
        "type": "depth",
        "depth": depth,
        "reason": "выбрано вручную",
        "auto": False,
    }]


def test_turn_auto_small_talk_answers_fast(temp_db, monkeypatch):
    """«Привет» в чате «auto»: быстрый ответ, классификатор не нужен."""
    events: list = []
    _, efforts = run_turn(monkeypatch, "auto", SMALL_TALK, events)
    assert efforts == ["none", "none"]
    assert depth_events(events) == [{
        "type": "depth",
        "depth": "fast",
        "reason": "приветствие или короткая реплика",
        "auto": True,
    }]


def test_turn_reports_reason_when_classifier_fails(temp_db, monkeypatch):
    """Сбой классификатора ход не ломает: причина доходит до интерфейса."""
    def broken(text: str) -> tuple[str, str]:
        raise RuntimeError("нет связи с провайдером")

    # Журнал ошибок тест не пишет: сбой классификатора здесь ожидаемый.
    monkeypatch.setattr(errors, "log_error", lambda *args, **kwargs: "")
    events: list = []
    _, efforts = run_turn(monkeypatch, "auto", VAGUE_WEAK, events,
                          classifier=broken)
    assert efforts == ["high", "high"]
    assert depth_events(events) == [{
        "type": "depth",
        "depth": "deep",
        "reason": "классификатор недоступен — выбрано по правилам",
        "auto": True,
    }]
    # Ход дошёл до ответа модели, а не оборвался на сбое классификатора.
    answers = [item for item in events if item.get("type") == "message"]
    assert answers and answers[-1]["content"].startswith(FINAL_TEXT)


def test_turn_attachments_pick_deep(temp_db, monkeypatch):
    """Вложение в чате «auto»: разбор документа, размышления «high»."""
    events: list = []
    _, efforts = run_turn(monkeypatch, "auto", "посмотри вложение", events,
                          attachments=["договор.pdf"])
    assert efforts == ["high", "high"]
    assert depth_events(events) == [{
        "type": "depth",
        "depth": "deep",
        "reason": "вложение в сообщении — нужен разбор",
        "auto": True,
    }]


def test_watch_chat_created_with_auto_depth(temp_db):
    """Чат «Слежение» создаётся с глубиной «auto»: глубину выбирает программа."""
    chat_id = scheduler.watch_chat_id()
    row = db.fetch_one("SELECT depth FROM chats WHERE id = ?", (chat_id,))
    assert row["depth"] == "auto"
    # Прежнее значение «fast» больше не ставится: анализ закупки шёл бы
    # без размышлений.
    assert depth_pick.resolve_turn_depth(
        row["depth"], TENDER_TEXT) == ("deep", "разбор закупки")


# ---- Перенос глубины чата «Слежение» ---------------------------------------


def flag_value() -> str:
    """Отметка одноразового переноса в настройках."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?",
                       (scheduler.WATCH_CHAT_DEPTH_KEY,))
    return str((row or {}).get("value") or "")


def make_watch_chat(depth: str) -> int:
    """Чат «Слежение» с заданной глубиной: так выглядит база старой копии."""
    return int(db.execute(
        "INSERT INTO chats (title, mode, depth) VALUES (?, 'do', ?)",
        (scheduler.WATCH_CHAT_TITLE, depth),
    ))


def watch_depth(chat_id: int) -> str:
    """Глубина чата из базы."""
    row = db.fetch_one("SELECT depth FROM chats WHERE id = ?", (chat_id,))
    return str((row or {}).get("depth") or "")


def test_migration_moves_watch_chat_from_fast_to_auto(temp_db):
    """Старый чат «Слежение» с «fast» уезжает на «auto» и получает отметку."""
    chat_id = make_watch_chat("fast")
    assert watch_depth(chat_id) == "fast"
    assert flag_value() == ""

    scheduler.ensure_watch_chat_depth()

    assert watch_depth(chat_id) == "auto"
    assert flag_value() == "1"


def test_migration_is_idempotent(temp_db):
    """Второй запуск ничего не меняет: отметка уже стоит."""
    chat_id = make_watch_chat("fast")
    scheduler.ensure_watch_chat_depth()
    assert watch_depth(chat_id) == "auto"

    scheduler.ensure_watch_chat_depth()
    scheduler.ensure_watch_chat_depth()

    assert watch_depth(chat_id) == "auto"
    assert flag_value() == "1"


def test_migration_keeps_manual_fast_after_first_run(temp_db):
    """«fast», поставленный человеком после переноса, выживает."""
    chat_id = make_watch_chat("fast")
    scheduler.ensure_watch_chat_depth()
    assert watch_depth(chat_id) == "auto"

    db.set_chat_depth(chat_id, "fast")
    scheduler.ensure_watch_chat_depth()

    assert watch_depth(chat_id) == "fast"
    assert flag_value() == "1"


def test_migration_skips_manual_depth(temp_db, monkeypatch):
    """Чат «Слежение» с «deep»: ручной выбор программа не ломает."""
    chat_id = make_watch_chat("deep")
    db.set_chat_depth(chat_id, "deep")

    scheduler.ensure_watch_chat_depth()

    assert watch_depth(chat_id) == "deep"
    # На чистой установке чат сразу рождается с «auto»: перенос не нужен,
    # отметка ставится, чтобы не перепроверять чат при каждом запуске.
    assert flag_value() == "1"

    scheduler.ensure_watch_chat_depth()
    assert watch_depth(chat_id) == "deep"


def test_migration_skips_watch_chat_already_on_auto(temp_db):
    """Чат «Слежение» уже на «auto»: перенос не нужен, отметка ставится."""
    chat_id = make_watch_chat("auto")

    scheduler.ensure_watch_chat_depth()

    assert watch_depth(chat_id) == "auto"
    assert flag_value() == "1"


def test_migration_survives_fresh_install(temp_db):
    """На чистой установке чат «Слежение» создаётся сразу с «auto»."""
    scheduler.ensure_watch_chat_depth()
    chat_id = scheduler.watch_chat_id()

    assert watch_depth(chat_id) == "auto"
    assert flag_value() == "1"

    # Повторный запуск после создания чата: перенос отработал, значение то же.
    scheduler.ensure_watch_chat_depth()
    assert watch_depth(chat_id) == "auto"


def test_migration_logs_and_does_not_crash_on_db_error(temp_db, monkeypatch):
    """Сбой базы не роняет запуск программы: ошибка пишется в журнал."""
    chat_id = make_watch_chat("fast")
    logged: list = []

    def broken_fetch_one(sql, params=()):
        raise RuntimeError("база недоступна")

    monkeypatch.setattr(db, "fetch_one", broken_fetch_one)
    monkeypatch.setattr(errors, "log_error",
                        lambda exc, step="": logged.append(str(step)))

    scheduler.ensure_watch_chat_depth()

    assert logged == ["перенос глубины чата «Слежение»"]
    # База не тронута: программа запустилась, чат остался как был.
    rows = db.fetch_all("SELECT depth FROM chats WHERE id = ?", (chat_id,))
    assert rows[0]["depth"] == "fast"