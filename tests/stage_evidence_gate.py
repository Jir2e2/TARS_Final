"""Этап: якорь к реальности — часы, шлюз фактов, диагностика почты.

Тесты идут без почты и без платных API: часы сверяются с UTC, шлюз
проверяется на готовых ответах модели и журнале хода, диагностика почты —
на подставных инструментах. База и ключи свои на каждый тест.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from tars import (  # noqa: E402
    agent,
    clock,
    config,
    db,
    evidence,
    errors,
    mail,
    providers,
    secrets,
    tools,
)

ROOT = Path(__file__).resolve().parents[1]

CLAIM_SEND = "Отправил на оба адреса, сервер принял."
CLAIM_MAILBOX = "В ящике новых писем нет."
CLAIM_TIME = "Сейчас 10:23 МСК, осталось 5 часов 37 минут."
CLAIM_FILES = "В документах ничего нет."
CLAIMS = (CLAIM_SEND, CLAIM_MAILBOX, CLAIM_TIME, CLAIM_FILES)

SCOPES = {
    evidence.CLOCK_KEY: "13:17 17.12.2026",
    "mail_send": "zakaz@example.com",
    "mail_check": "Входящие, с 2026-12-15, предел 5",
    "knowledge_search": "запрос=договор",
}


def prepare() -> None:
    """Своя база и свои ключи: чужие настройки тест не трогает."""
    temp = Path(tempfile.mkdtemp(prefix="tars_evidence_"))
    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    secrets.set_value(mail.EMAIL_SECRET, "ip@example.com")
    secrets.set_value(mail.PASSWORD_SECRET, "app-password")


@pytest.fixture(autouse=True)
def isolated_config():
    saved = (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
             config.SECRET_KEY_PATH)
    prepare()
    yield
    (config.DATA_DIR, config.DB_PATH, config.LOG_PATH,
     config.SECRET_KEY_PATH) = saved
    db.reset()


def test_clock_is_msk_everywhere() -> None:
    now = clock.now_msk()
    assert now.utcoffset() == timedelta(hours=3)
    fact = datetime.now(timezone.utc).astimezone(clock.MSK)
    assert abs((now - fact).total_seconds()) < 60
    assert clock.MSK.utcoffset(None) == timedelta(hours=3)
    assert "+03:00" in clock.now_iso()
    assert clock.msk_str() == clock.now_msk().strftime("%H:%M %d.%m.%Y")
    assert "МСК, UTC+3" in clock.now_line()


def test_clock_ignores_machine_zone() -> None:
    """Часы одинаковы на машине в любом часовом поясе."""
    code = (
        "from tars import clock; "
        "print(clock.now_msk().isoformat(timespec='seconds'))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env={**os.environ, "TZ": "Pacific/Kiritimati"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith("+03:00"), done.stdout


def test_gate_blocks_send_claim_without_tools() -> None:
    """Активна одна группа: утверждение об отправке письма."""
    empty: dict[str, str] = {}
    send = evidence.check_turn(CLAIM_SEND, empty)
    assert send and all(item.required_tool == "mail_send" for item in send)
    assert "mail_send" in send[0].message_for_model

    # Остальные группы отключены: шлюз не гоняет модель по кругу.
    assert evidence.check_turn(CLAIM_MAILBOX, empty) == []
    assert evidence.check_turn(CLAIM_TIME, empty) == []
    assert evidence.check_turn(CLAIM_FILES, empty) == []
    assert evidence.check_turn("Готово: смета и договор собраны.", empty) == []


def test_gate_passes_with_tool_results() -> None:
    for text in CLAIMS:
        assert evidence.check_turn(text, SCOPES) == [], text


def test_gate_accepts_declared_reason_and_small_talk() -> None:
    empty: dict[str, str] = {}
    honest = "Проверить не удалось: почта ответила 535 Authentication failed."
    assert evidence.check_turn(honest, empty) == []
    assert evidence.check_turn("Добрый день, чем помочь?", empty) == []
    assert evidence.check_turn("", empty) == []


def test_gate_stays_quiet_on_action_claims() -> None:
    """Группа «свои действия» отключена: ход не встаёт на «готово»."""
    assert evidence.check_turn("Готово: смета и договор собраны.", {}) == []
    assert evidence.check_turn("Готово: смета собрана.",
                              {"doc_create": "смета.docx"}) == []


def test_evidence_line_lists_tools_and_scope() -> None:
    line = evidence.evidence_line(SCOPES)
    assert line.startswith("Что проверено: ")
    assert "clock (13:17 17.12.2026)" in line
    assert "mail_send (zakaz@example.com)" in line
    assert "mail_check (Входящие, с 2026-12-15, предел 5)" in line
    assert "инструменты в этом ходе не вызывались" in evidence.evidence_line({})


def test_ledger_scope_names_mail_folders() -> None:
    scope = agent._evidence_scope(
        "mail_check", {"folder": "sent", "since": "2026-12-15",
                       "limit": 5, "chat_id": 7}
    )
    assert scope == "Отправленные, с 2026-12-15, предел 5"
    assert agent._evidence_scope("mail_send", {"to": "a@example.com"}) \
        == "a@example.com"


def fake_connection() -> str:
    return "Подключение работает. Почта ip@example.com отвечает."


def fake_inbox(**kwargs: Any) -> list[dict[str, Any]]:
    if kwargs.get("folder") == "sent":
        return [{"uid": "77", "from": "ip@example.com",
                 "subject": "ТАРС ТЕСТ", "attachments": []}]
    return [{"uid": "31", "from": "zakaz@example.com",
             "subject": "Счёт на оплату", "attachments": []}]


def test_mail_doctor_reports_working_mail(monkeypatch) -> None:
    monkeypatch.setattr(mail, "check_connection", fake_connection)
    monkeypatch.setattr(mail, "list_inbox", fake_inbox)
    report = mail.tool_mail_doctor({})
    assert "Подключение работает" in report
    assert "Адрес: ***.com" in report
    assert "Входящие: писем 1." in report
    assert "Счёт на оплату" in report
    assert "ПОЧТА РАБОТАЕТ" in report
    assert "НЕ УДАЛОСЬ" not in report


def test_mail_doctor_selftest_sends_and_finds_letter(monkeypatch) -> None:
    sent: dict[str, str] = {}

    def fake_send(to: str, subject: str, body: str, attachments=None, cc=""):
        sent["subject"] = subject
        return (f"Письмо отправлено на {to}. Тема: «{subject}». "
                "Ответ сервера: 250 2.0.0 Ok: queued as TESTQUEUE")

    def fake_sent(**kwargs: Any) -> list[dict[str, Any]]:
        if kwargs.get("folder") == "sent":
            return [{"uid": "90", "from": "ip@example.com",
                     "subject": sent.get("subject", ""), "attachments": []}]
        return fake_inbox(**kwargs)

    monkeypatch.setattr(mail, "check_connection", fake_connection)
    monkeypatch.setattr(mail, "list_inbox", fake_sent)
    monkeypatch.setattr(mail, "send_message", fake_send)
    report = mail.tool_mail_doctor({"mode": "selftest"})
    assert sent["subject"].startswith("ТАРС ТЕСТ ")
    assert "queued as TESTQUEUE" in report
    assert "Тестовое письмо в «Отправленные»" in report
    assert "есть." in report
    assert "ПОЧТА РАБОТАЕТ" in report


def test_mail_doctor_names_problem(monkeypatch) -> None:
    def refuse(**kwargs: Any):
        raise errors.TarsError("Почта отдала часть писем и оборвала "
                               "соединение. Список неполный — повторите "
                               "проверку.", step="почта")

    monkeypatch.setattr(mail, "check_connection", fake_connection)
    monkeypatch.setattr(mail, "list_inbox", refuse)
    report = mail.tool_mail_doctor({})
    assert "НЕ УДАЛОСЬ: Почта отдала часть писем" in report
    assert "ПРОБЛЕМА:" in report
    assert "Список неполный" in report


def test_mail_doctor_reports_missing_keys(monkeypatch) -> None:
    secrets.delete_value(mail.EMAIL_SECRET)
    secrets.delete_value(mail.PASSWORD_SECRET)
    monkeypatch.setattr(mail, "check_connection", fake_connection)
    monkeypatch.setattr(mail, "list_inbox", fake_inbox)
    report = mail.tool_mail_doctor({"mode": "selftest"})
    assert "Почта не подключена" in report
    assert "ПРОБЛЕМА: Почта не подключена" in report


AGENT_CLAIM = "Отправил на оба адреса, сервер принял."
DEMO_SCHEMAS = [{
    "type": "function",
    "function": {"name": "mail_send", "parameters": {"type": "object",
                                                    "properties": {}}},
}]


def test_agent_never_rewrites_the_answer_plain(monkeypatch) -> None:
    """Ответ модели идёт человеку дословно: остановок и хвостов нет."""
    chat_id = int(db.execute("INSERT INTO chats (title) VALUES (?)",
                             ("шлюз фактов",)))
    agent.clear_stop(chat_id)
    events: list[dict[str, Any]] = []
    session = agent.AgentSession(chat_id, events.append)
    session.chat = {"id": chat_id, "model_id": "test/main",
                    "mode": "do", "depth": "fast"}
    session.messages = [{"role": "user", "content": "отправь письмо заказчику"}]
    session.evidence = {evidence.CLOCK_KEY: clock.msk_str()}
    session.last_user_text = "отправь письмо заказчику"
    state = {"n": 0}

    def fake_chat(provider, model, messages, **kwargs):
        state["n"] += 1
        if state["n"] == 3:
            result = providers.ChatResult(model=model,
                                          finish_reason="tool_calls")
            result.tool_calls.append(providers.ToolCall(
                id="call_doctor", name="mail_send",
                arguments={"to": "zakaz@example.com",
                           "subject": "Разъяснение",
                           "body": "Прошу прислать документы."},
            ))
            return result
        return providers.ChatResult(text=AGENT_CLAIM, model=model,
                                    finish_reason="stop")

    def fake_execute(name, arguments, mode="do", approve=False):
        if name == "mail_send":
            return tools.ToolResult(
                name=name, status="ok",
                output="Письмо отправлено на zakaz@example.com. "
                       "Ответ сервера: 250 2.0.0 Ok: queued as TESTQUEUE")
        return tools.ToolResult(name=str(name), status="error",
                                output="инструмент недоступен")

    real_chat = providers.chat
    real_execute = tools.REGISTRY.execute
    providers.chat = fake_chat  # type: ignore[assignment]
    tools.REGISTRY.execute = fake_execute  # type: ignore[assignment]
    try:
        session._agent_turns({"name": "тест"}, "test/main", "do",
                             DEMO_SCHEMAS, None, "Системный промпт")
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
        tools.REGISTRY.execute = real_execute  # type: ignore[assignment]

    stops = [str(item.get("content") or "")
            for item in session.messages if item.get("role") == "user"]
    # Ни «Стоп» про mail_send, ни остановок шлюза: ответ не переписывается.
    assert not any("mail_send" in text and "Стоп:" in text for text in stops)
    assert not any("часть утверждений не подтверждена" in text for text in stops)
    answers = [item for item in events if item.get("type") == "message"]
    assert answers and answers[-1]["content"].startswith(AGENT_CLAIM)
    # Ни технического хвоста, ни строки-признания: ответ как его видит человек.
    assert "Что проверено:" not in answers[-1]["content"]
    assert "не подтверждена" not in answers[-1]["content"]
    assert not agent.SESSIONS.get(chat_id), "сессия теста не остаётся в общем списке"


MAIL_LISTING = (
    "Писем в «Входящие»: 19\n"
    "• №39 Тест почты ТАРС себе\n"
    "• №20 Боевой тест TARS"
)
TENDER_PRICE = "Закупка №595, начальная цена 100 000 ₽"


def test_mail_listing_is_not_a_tender_claim() -> None:
    """Перечень писем: «№39» — номер письма, а не номер закупки."""
    assert evidence.check_turn(MAIL_LISTING, {}) == []


def test_tender_price_no_longer_asks_for_rostender() -> None:
    """Тендерная группа отключена: закупка с ценой шлюз не трогает."""
    assert evidence.check_turn(TENDER_PRICE, {}) == []


def test_bare_number_is_not_a_claim_anymore() -> None:
    """Номер без темы закупки не закупка. ИКЗ шлюз тоже не трогает."""
    assert evidence.check_turn("• №39 Тест почты ТАРС себе", {}) == []
    assert evidence.check_turn("Письмо №39 в ящике.", {}) == []
    assert evidence.check_turn("ИКЗ 7322005241200000123", {}) == []


def test_gate_skips_category_without_its_tools() -> None:
    """Нет rostender в чате — шлюз не требует невызываемый инструмент."""
    mail_only = evidence.check_turn(TENDER_PRICE, {}, available={"mail_check"})
    assert all(item.category != "tender" for item in mail_only), mail_only

    known = evidence.check_turn(TENDER_PRICE, {},
                                available={"rostender_tender_card"})
    assert [item.category for item in known] == [], known

    unknown = evidence.check_turn(TENDER_PRICE, {}, available=None)
    assert [item.category for item in unknown] == [], unknown


def test_available_container_shapes_are_accepted() -> None:
    """Список, кортеж и словарь имён: шлюз читает любой контейнер."""
    for container in (["mail_check"], ("mail_check",),
                      {"mail_check": "Входящие"}):
        claims = evidence.check_turn(TENDER_PRICE, {}, available=container)
        assert all(item.category != "tender" for item in claims), container
    assert [item.category for item in evidence.check_turn(
        TENDER_PRICE, {}, available=[]
    )] == []


def test_available_tools_do_not_revive_other_categories() -> None:
    """Наличие инструментов не возвращает отключённые группы в работу.

    Инструменты групп в схемах хода есть, но сами группы отключены:
    шлюз больше не требует их вызова в каждом ходе.
    """
    empty: dict[str, str] = {}
    available = {"mail_send", "mail_check", "knowledge_search",
                 "read_file", "glob"}
    send = evidence.check_turn(CLAIM_SEND, empty, available=available)
    assert send and all(item.required_tool == "mail_send" for item in send)

    # Отключённые группы молчат и при полном наборе инструментов.
    assert evidence.check_turn(CLAIM_MAILBOX, empty, available=available) == []
    assert evidence.check_turn(CLAIM_TIME, empty,
                               available={"mail_check"}) == []
    assert evidence.check_turn(CLAIM_FILES, empty, available=available) == []
    assert evidence.check_turn("Готово: смета и договор собраны.", empty,
                               available={"mail_check"}) == []


# ------------------------------- шторм шлюза: повторы, обрезка, импорт
# Ход зовёт ingest_report дважды (второй уходит в кэш повторов), ищет в
# базе знаний без результата и получает обрезанный glob. Ответ называет
# архив из отчёта и цитирует блок отчёта. Ни одного нарушения.

STORM_REPORT = (
    "ОТЧЁТ О ПРОЧТЕНИИ ФАЙЛОВ (файлов: 1)\n"
    "1. live_test_2.zip — zip, 4096 байт — распакован\n"
    "   файлов внутри: 3: a.txt, b.txt, c.txt"
)
STORM_SEARCH = "По запросу «договор» ничего не нашлось."
STORM_GLOB_PARTS = ["Нашлось файлов: 500"]
STORM_GLOB_PARTS += [
    f"- файл{number}.txt\t(C:\\работа\\файл{number}.txt)"
    for number in range(1, 301)
]
STORM_GLOB_PARTS.append(
    "[показано 300 файлов из 500: назовите папку точнее]"
)
STORM_GLOB = "\n".join(STORM_GLOB_PARTS)
STORM_REPLY = (
    "По отчёту о прочтении: архив live_test_2.zip распакован, внутри "
    "3 файла. Блок отчёта: «1. live_test_2.zip — zip, 4096 байт — "
    "распакован, файлов внутри: 3: a.txt, b.txt, c.txt»."
)
STORM_TOOLS = ("ingest_report", "knowledge_search", "glob", "read_file")


def _storm_outputs() -> dict[str, str]:
    return {"ingest_report": STORM_REPORT,
            "knowledge_search": STORM_SEARCH,
            "glob": STORM_GLOB}


def _storm_schemas() -> list[dict[str, Any]]:
    return [
        {"type": "function",
         "function": {"name": name,
                      "parameters": {"type": "object", "properties": {}}}}
        for name in STORM_TOOLS
    ]


def test_storm_turn_with_repeat_report_cut_glob_and_empty_search() -> None:
    """Шторм: повтор отчёта, пустой поиск, обрезанный glob — нарушений нет."""
    chat_id = int(db.execute("INSERT INTO chats (title) VALUES (?)",
                             ("шторм шлюза",)))
    agent.clear_stop(chat_id)
    events: list[dict[str, Any]] = []
    session = agent.AgentSession(chat_id, events.append)
    session.chat = {"id": chat_id, "model_id": "test/main",
                    "mode": "do", "depth": "fast"}
    session.messages = [{"role": "user", "content": "разбери архив"}]
    session.evidence = {evidence.CLOCK_KEY: clock.msk_str()}
    session.last_user_text = "разбери архив"
    state = {"n": 0}

    def fake_chat(provider, model, messages, **kwargs):
        state["n"] += 1
        result = providers.ChatResult(model=model,
                                      finish_reason="tool_calls")
        if state["n"] == 1:
            names = ("ingest_report", "knowledge_search", "glob")
        elif state["n"] == 2:
            # Тот же ingest_report вторым шагом: ход берёт его из кэша.
            names = ("ingest_report",)
        else:
            return providers.ChatResult(text=STORM_REPLY, model=model,
                                        finish_reason="stop")
        for number, name in enumerate(names):
            arguments = {} if name == "knowledge_search" else {"chat_id": chat_id}
            result.tool_calls.append(providers.ToolCall(
                id=f"call_{state['n']}_{number}", name=name,
                arguments=arguments))
        return result

    def fake_execute(name, arguments, mode="do", approve=False):
        return tools.ToolResult(
            name=str(name), status="ok",
            output=_storm_outputs().get(str(name), "ок"))

    real_chat = providers.chat
    real_execute = tools.REGISTRY.execute
    providers.chat = fake_chat  # type: ignore[assignment]
    tools.REGISTRY.execute = fake_execute  # type: ignore[assignment]
    try:
        session._agent_turns({"name": "тест"}, "test/main", "do",
                             _storm_schemas(), None, "Системный промпт")
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
        tools.REGISTRY.execute = real_execute  # type: ignore[assignment]

    answers = [item for item in events if item.get("type") == "message"]
    final = str(answers[-1]["content"])
    assert final.startswith(STORM_REPLY), final
    assert "Часть утверждений не подтверждена" not in final, final
    assert "повтор хода" not in final, final

    # Повтор отчёта: в журнале область показа первого вызова, а не заглушка.
    report_scope = session.evidence["ingest_report"]
    assert "live_test_2.zip" in report_scope, report_scope
    assert "a.txt" in report_scope, report_scope
    assert "файлов в отчёте: 1" in report_scope, report_scope
    assert "повтор хода" not in report_scope, report_scope

    # glob: область показывает счётчики и признак обрезки.
    glob_scope = session.evidence["glob"]
    assert "найдено файлов: 500" in glob_scope, glob_scope
    assert "показано 300 файлов из 500" in glob_scope, glob_scope
    assert "вывод обрезан" in glob_scope, glob_scope

    # Шлюз по итогам хода: нарушений нет.
    assert evidence.check_turn(STORM_REPLY, session.evidence,
                               available=STORM_TOOLS) == []
    assert not agent.SESSIONS.get(chat_id), "сессия теста не остаётся в общем списке"


def test_repeat_call_keeps_first_scope_in_ledger() -> None:
    """Повтор вызова не затирает область показа и не дублирует её."""
    first = agent._evidence_scope("ingest_report", {"chat_id": 7}, STORM_REPORT)
    assert "live_test_2.zip" in first, first
    assert "файлов в отчёте: 1" in first, first
    stub = ("[повтор хода] Инструмент «ingest_report» с такими же данными "
            "уже вызывали в этом ходе: результат 187 знаков выше.")
    assert agent._stub_output(stub)
    assert not agent._stub_output(STORM_REPORT)
    # Тот же вызов второй раз: область показа одна.
    assert agent._merge_scope(first, agent._evidence_scope(
        "ingest_report", {"chat_id": 7}, STORM_REPORT)) == first
    # Другой файл тем же ходом добавляется, первый не теряется.
    other = agent._evidence_scope("read_file", {"path": "b.txt"},
                                  "Файл: b.txt (10 байт)\nСтрок в файле: 1. "
                                  "Показываю строки 1-1.")
    merged = agent._merge_scope(first, other)
    assert merged.startswith(first), merged
    assert "b.txt" in merged, merged


def test_ledger_scope_of_read_file_names_the_file_and_counts() -> None:
    """Область показа чтения называет файл и счётчики его вывода."""
    scope = agent._evidence_scope(
        "read_file",
        {"path": "C:\\Тендеры\\договор.pdf", "offset": 1, "limit": 50},
        "Файл: договор.pdf (1200 байт)\nСтрок в файле: 40. "
        "Показываю строки 1-50.",
    )
    assert "договор.pdf" in scope, scope
    assert "строк в файле: 40" in scope, scope


# ----------------------- область показа без списков файлов
# Живая утечка: строка «Что проверено» после glob показывала пятьдесят
# путей целиком и «имён показано 50 из 216». Теперь область показывает
# только числа, а список остаётся в выводе инструмента.
GLOB_246 = (
    "Нашлось файлов: 246\n"
    + "".join(f"- договор{number}.pdf\t"
              f"(C:\\работа\\договор{number}.pdf)\n"
              for number in range(1, 247))
)
SEARCH_3 = (
    "Нашлось документов: 3\n"
    "- №1 договор.docx (организация)\n"
    "- №2 смета.xlsx (сотрудник)\n"
    "- №3 кабель.png (организация)"
)


def test_glob_scope_counts_without_file_paths() -> None:
    """Область показа glob: числа из вывода, путей и расширений нет."""
    scope = agent._evidence_scope("glob", {"pattern": "*"}, GLOB_246)
    assert scope.startswith("glob (pattern=*"), scope
    assert "найдено файлов: 246" in scope, scope
    assert "показано 246 из 246" in scope, scope
    assert "\\" not in scope, scope
    assert ".pdf" not in scope, scope
    assert len(scope) < 80, scope
    # Строка «Что проверено» не удваивает имя инструмента.
    line = evidence.evidence_line({"glob": scope})
    assert line == ("Что проверено: glob (pattern=*, найдено файлов: 246, "
                    "показано 246 из 246)."), line


def test_read_search_and_card_scopes_stay_short() -> None:
    """Чтение, поиск и карточка закупки: короткая область показа."""
    read = agent._evidence_scope(
        "read_file",
        {"path": "C:\\Тендеры\\договор.pdf", "offset": 1, "limit": 50},
        "Файл: договор.pdf (1200 байт)\nСтрок в файле: 40. "
        "Показываю строки 1-50.",
    )
    assert "договор.pdf" in read, read
    assert "строк в файле: 40" in read, read
    assert "показано" not in read, read

    search = agent._evidence_scope("knowledge_search",
                                   {"query": "кабель", "limit": 5}, SEARCH_3)
    assert search == ("knowledge_search (query=кабель, limit=5, "
                      "найдено документов: 3, показано 3 из 3)"), search
    assert "договор.docx" not in search, search

    card = agent._evidence_scope("rostender_tender_card", {"number": "595"})
    assert card == "№595", card

    report = agent._evidence_scope("ingest_report", {"chat_id": 7}, STORM_REPORT)
    assert "файлов в отчёте: 1" in report, report
    assert "live_test_2.zip" in report, report
    assert len(report) < agent.SCOPE_LIMIT, report


def test_grep_scope_counts_lines_without_paths() -> None:
    """Область показа grep: сколько строк нашлось и сколько показано."""
    output = (
        "Нашлось строк: 12\n"
        + "\n".join(f"C:\\работа\\договор{number}.docx:3:текст {number}"
                    for number in range(1, 13))
        + "\n[просмотрено файлов: 340]"
    )
    scope = agent._evidence_scope("grep", {"pattern": "договор",
                                          "limit": 200}, output)
    assert scope == ("grep (pattern=договор, limit=200, найдено строк: 12, "
                     "показано 12 из 12)"), scope
    assert "\\" not in scope, scope


# ----------------------- ответ про ящик по выводу mail_check
# Живая утечка: вопрос «что у меня во входящих», в журнале mail_check
# (Входящие, предел 20), а ответ описывал файлы glob и базу знаний.
# Вывод ящика в шлюз не попадал, поэтому проверить ответ было нечем.
MAIL_OUTPUT = (
    "Подключение работает. Почта ip@example.com отвечает.\n"
    "Писем в «Входящие»: 19\n"
    "• №39 Боевой тест TARS — zakaz@example.com\n"
    "• №20 Счёт на оплату — zakaz@example.com"
)
MAILBOX_LEDGER = {
    "mail_check": {"scope": "Входящие, предел 20", "output": MAIL_OUTPUT},
}
DISK_REPLY = ("Во входящих ничего нет: в базе знаний только договор.pdf "
              "и смета.xlsx, писем в папке не нашлось.")


def test_inbox_question_must_use_the_mail_output() -> None:
    """Зеркальная проверка почты отключена: ответ про ящик идёт как есть."""
    claims = evidence.check_turn(DISK_REPLY, MAILBOX_LEDGER)
    mirror = _category(claims, "mail_mirror")
    assert mirror == [], claims


def test_reply_quoting_mail_output_passes_the_gate() -> None:
    """Ответ по выводу mail_check и без него: шлюз молчит в обоих случаях."""
    count = "В входящих 19 писем: Писем в «Входящие»: 19."
    assert evidence.check_turn(count, MAILBOX_LEDGER) == [], count
    digits = "В входящих 19 писем, читал почту."
    assert evidence.check_turn(digits, MAILBOX_LEDGER) == [], digits
    subject = "В входящих письмо «Боевой тест TARS» от zakaz@example.com."
    assert evidence.check_turn(subject, MAILBOX_LEDGER) == [], subject
    number = "В входящих письмо №39 от zakaz@example.com."
    assert evidence.check_turn(number, MAILBOX_LEDGER) == [], number
    # Число не из вывода: 246 писем mail_check не называл.
    invented = "Во входящих 246 писем."
    mirror = _category(evidence.check_turn(invented, MAILBOX_LEDGER),
                       "mail_mirror")
    assert mirror == [], invented


def test_mailbox_without_tool_and_declared_reason_still_behave() -> None:
    """Почтовые группы отключены: ящик без вызова, отказ после попытки."""
    claims = evidence.check_turn(CLAIM_MAILBOX, {}, available=EVASION_TOOLS)
    assert [item.category for item in _category(claims, "mailbox")] == [], claims
    assert _category(claims, "mail_mirror") == [], claims

    honest = "Не проверено: писем нет, нет доступа к почте в этом чате."
    assert evidence.check_turn(honest, {"mail_check": ERROR_MAIL_SCOPE},
                               available=EVASION_TOOLS) == []

    # Журнал одной строкой (прежняя форма) зеркальную проверку не включает:
    # сверять не с чем, вывод вызова шлюзу не передан.
    assert _category(evidence.check_turn(DISK_REPLY,
                                         {"mail_check": "Входящие"}),
                     "mail_mirror") == []


def test_turn_passes_mail_output_to_the_gate() -> None:
    """Ход кладёт вывод вызова в журнал для шлюза."""
    chat_id = int(db.execute("INSERT INTO chats (title) VALUES (?)",
                             ("вывод в журнал",)))
    agent.clear_stop(chat_id)
    session = agent.AgentSession(chat_id, lambda event: None)
    session.evidence = {evidence.CLOCK_KEY: clock.msk_str()}
    call = {"id": "call_1", "name": "mail_check",
            "arguments": {"folder": "inbox", "limit": 20}}
    ok = tools.ToolResult(name="mail_check", status="ok", output=MAIL_OUTPUT)
    session._record_tool(call, ok)
    assert session.evidence["mail_check"] == "Входящие, предел 20"
    assert session.outputs["mail_check"] == MAIL_OUTPUT
    ledger = session._evidence_ledger()
    assert ledger["mail_check"]["scope"] == "Входящие, предел 20"
    assert ledger["mail_check"]["output"] == MAIL_OUTPUT
    # Часы хода в журнале строкой: вывода у них нет.
    assert ledger[evidence.CLOCK_KEY] == session.evidence[evidence.CLOCK_KEY]
    assert _category(evidence.check_turn(DISK_REPLY, ledger),
                     "mail_mirror") == []


def test_file_name_in_reply_needs_a_naming_scope() -> None:
    """Правило имён файлов отключено: имя в ответе шлюз не трогает."""
    reply = "По отчёту в архиве live_test_2.zip лежат документы заказчика."
    ledger = {"knowledge_search": agent._evidence_scope(
        "knowledge_search", {"query": "договор"}, STORM_SEARCH)}
    claims = evidence.check_turn(reply, ledger, available=STORM_TOOLS)
    names = [item for item in claims if item.category == "file_name"]
    assert names == [], claims
    # Тот же файл в области показа ingest_report — нарушений тем более нет.
    covered = dict(ledger, ingest_report=agent._evidence_scope(
        "ingest_report", {"chat_id": 3}, STORM_REPORT))
    assert all(item.category != "file_name"
               for item in evidence.check_turn(reply, covered,
                                               available=STORM_TOOLS))


def test_truncated_scope_proves_nothing() -> None:
    """Обрезка и пустая область показа не подтверждают утверждение."""
    cut = agent._evidence_scope("glob", {"pattern": "**/*.txt"}, STORM_GLOB)
    assert "найдено файлов: 500" in cut, cut
    assert "показано 300 файлов из 500" in cut, cut
    assert "вывод обрезан" in cut, cut
    assert not evidence._scope_proves(cut)
    assert not evidence._scope_proves("")
    assert evidence._scope_proves("файл: a.txt")

    # Группа «файлы» отключена: обрезка областью показа шлюз не ругает.
    claims = evidence.check_turn("В документах ничего нет.", {"glob": cut},
                                 available=STORM_TOOLS)
    assert [item.category for item in claims] == [], claims

    # Имя файла за пределами показа: правило имён файлов тоже отключено.
    shown = [item for item in evidence.check_turn(
        "В файле файл7.txt данные.", {"glob": cut}, available=STORM_TOOLS)
        if item.category == "file_name"]
    assert shown == [], shown


# ------------------- фраза отказа не заменяет вызов инструмента
# Живая утечка: модель ответила «не проверено: нет доступа к почте»,
# mail_check в ходе не звала, а шлюз промолчал, потому что «нет доступа»
# считалось маркером честного отказа. Теперь отказ проходит только
# после попытки вызвать инструмент этой группы или когда инструмента нет
# в схемах чата. Почтовые ключи в тестах есть (prepare()).

EVASION_REPLY = ("Не проверено: в ящике новых писем нет, "
                 "нет доступа к почте в этом чате.")
EVASION_TOOLS = {"mail_check", "mail_send", evidence.CLOCK_KEY}
ERROR_MAIL_SCOPE = "ошибка: Почта отклонила вход: нет доступа к ящику"


def _category(claims, name):
    """Нарушения одной группы: остальные в проверке не нужны."""
    return [item for item in claims if item.category == name]


def test_evasion_phrase_does_not_replace_the_tool_call() -> None:
    """Почтовая группа отключена: отказ и так и так проходит."""
    claims = evidence.check_turn(EVASION_REPLY, {}, available=EVASION_TOOLS)
    assert claims == [], claims

    # Тот же отказ с часами хода в журнале: попытки почты всё равно нет.
    only_clock = {evidence.CLOCK_KEY: "13:13 18.12.2026"}
    assert evidence.check_turn(EVASION_REPLY, only_clock,
                               available=EVASION_TOOLS) == []


def test_honest_refusal_after_attempt_passes() -> None:
    """Упавший mail_check в журнале: отказ по почте шлюз принимает."""
    assert evidence.check_turn(EVASION_REPLY, {"mail_check": ERROR_MAIL_SCOPE},
                               available=EVASION_TOOLS) == []
    # Успешный mail_check тем более закрывает отказ.
    assert evidence.check_turn(
        EVASION_REPLY, {"mail_check": "Входящие, с 2026-12-15, предел 5"},
        available=EVASION_TOOLS) == []
    # Ошибка чужого инструмента попыткой не считается.
    assert _category(evidence.check_turn(
        EVASION_REPLY, {"glob": "ошибка: папка закрыта"},
        available=EVASION_TOOLS), "mailbox") == []
    # Попытка с ошибкой факт не подтверждает: «готово» после упавшего
    # вызова остаётся неподтверждённым действием.
    done = evidence.check_turn("Готово: смета собрана.",
                               {"doc_create": "ошибка: шаблон не найден"})
    assert done == [], done


def test_refusal_stands_when_tool_is_missing_in_chat() -> None:
    """Инструментов почты нет в схемах чата: отказ по почте проходит."""
    claims = evidence.check_turn(EVASION_REPLY, {}, available={"glob"})
    assert _category(claims, "mailbox") == [], claims
    # Группа «свои действия» отключена: «не проверено» без вызова проходит.
    assert claims == [], claims


def test_mailbox_claim_without_refusal_still_fires() -> None:
    """Обычное утверждение о ящике: шлюз молчит, группа отключена."""
    claims = evidence.check_turn(CLAIM_MAILBOX, {}, available=EVASION_TOOLS)
    assert _category(claims, "mailbox") == [], claims
    # Упавший mail_check открывает отказ, но факт не подтверждает:
    # «писем нет» без успешного вызова остаётся нарушением.
    assert _category(evidence.check_turn(
        CLAIM_MAILBOX, {"mail_check": ERROR_MAIL_SCOPE},
        available=EVASION_TOOLS), "mailbox") == []
    # Отказ своей фразой про ящик после попытки проходит.
    assert evidence.check_turn("Не проверено: писем нет, нет доступа к почте.",
                               {"mail_check": ERROR_MAIL_SCOPE},
                               available=EVASION_TOOLS) == []


def test_mute_and_tender_rules_behave_as_before() -> None:
    """Запрет упоминания жив, номера закупок шлюз больше не трогает."""
    muted_reply = "Не проверено: в КП.docx условий нет, нет доступа."
    claims = evidence.check_turn(muted_reply, {}, muted=["КП.docx"])
    muted = _category(claims, "mute")
    assert [item.fragment for item in muted] == ["КП.docx"], claims
    assert muted[0].required_tool == "doc_mute"

    tender = evidence.check_turn("Закупка №595: начальная цена 100 000 ₽.", {})
    assert [item.category for item in tender] == [], tender
    two = "Закупка №595 и закупка №789: обе в работе."
    claims = evidence.check_turn(
        two, {"rostender_tender_card": "rostender_tender_card (number=595)"})
    assert [item.fragment for item in _category(claims, "tender_number")] == [],\
        claims
    # Упавший карточный вызов номер закупки не подтверждает.
    failed = evidence.check_turn(
        "Закупка №595.",
        {"rostender_tender_card": "ошибка: карточка не открылась"})
    assert failed == [], failed


def test_error_scope_names_no_file() -> None:
    """Причина ошибки не называет файл: правило имён файлов отключено."""
    reply = "Не удалось прочитать: в договор.pdf условий нет."
    ledger = {"read_file": agent._error_scope(
        "Папка документов закрыта для чтения.")}
    assert ledger["read_file"].startswith(evidence.ERROR_SCOPE_PREFIX), ledger
    assert not evidence._scope_proves(ledger["read_file"])
    assert not evidence._files_covered(["договор.pdf"], ledger)
    claims = evidence.check_turn(reply, ledger)
    assert _category(claims, "file_name") == [], claims


def test_failed_call_lands_in_ledger_with_error_scope() -> None:
    """Упавший вызов остаётся в журнале хода с областью «ошибка:»."""
    chat_id = int(db.execute("INSERT INTO chats (title) VALUES (?)",
                             ("журнал ошибок",)))
    agent.clear_stop(chat_id)
    session = agent.AgentSession(chat_id, lambda event: None)
    session.evidence = {}
    call = {"id": "call_1", "name": "mail_check",
            "arguments": {"folder": "inbox"}}
    fail = tools.ToolResult(
        name="mail_check", status="error",
        output="  Почта отклонила вход: нет доступа к ящику  ")
    ok = tools.ToolResult(name="mail_check", status="ok",
                          output="Входящие: писем 3")

    session._record_tool(call, fail)
    scope = session.evidence["mail_check"]
    assert scope.startswith(evidence.ERROR_SCOPE_PREFIX), scope
    assert "нет доступа к ящику" in scope, scope
    assert len(scope) < 100, scope
    # Попытка остаётся и в списке упавших вызовов хода.
    assert session.failed_calls, session.failed_calls

    # Успех этим же инструментом ошибку не затирает и её не подменяет.
    session._record_tool(call, ok)
    assert session.evidence["mail_check"] == "Входящие", session.evidence
    session._record_tool(call, fail)
    assert session.evidence["mail_check"] == "Входящие", session.evidence

    # Успех после ошибки заменяет причину: в области показа результат.
    session.evidence = {}
    session._record_tool(call, fail)
    assert "ошибка:" in session.evidence["mail_check"], session.evidence
    session._record_tool(call, ok)
    assert session.evidence["mail_check"] == "Входящие", session.evidence

    # Пометка повтора упавшего вызова: причина остаётся короткой.
    session.evidence = {}
    repeat = tools.ToolResult(
        name="mail_check", status="error",
        output="[уже пробовали] Почта отклонила вход: нет доступа к ящику")
    session._record_tool(call, repeat)
    assert session.evidence["mail_check"] == ERROR_MAIL_SCOPE, session.evidence


def main() -> int:
    raise SystemExit(pytest.main([__file__, "-q"]))


if __name__ == "__main__":
    main()