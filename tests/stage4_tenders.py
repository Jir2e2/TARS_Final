"""Локальные проверки этапа 4: РосТендер, разбор карточек, инструменты."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    config,
    errors,
    memory,
    rostender,
    rostender_tools,
    tenders,
    tools,
)

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ок  " if condition else "ПРОВАЛ ") + message)
    if not condition:
        FAILURES.append(message)


def prepare() -> Path:
    import tempfile

    temp = Path(tempfile.mkdtemp(prefix="tars_stage4_"))
    from tars import db

    config.DATA_DIR = temp / "Data"
    config.DB_PATH = config.DATA_DIR / "tars.db"
    config.LOG_PATH = config.DATA_DIR / "tars_error.log"
    config.SECRET_KEY_PATH = config.DATA_DIR / "secret.key"
    db.reset()
    config.ensure_dirs()
    db.init_db()
    return temp


class Resp:
    """Подставной ответ сети."""

    def __init__(self, status: int = 200, payload=None, headers=None,
                 text: str = ""):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._payload


def test_parser() -> None:
    print("== Терпимый разбор карточки и цены")
    obj = rostender.parse_price({"value": 1234567.89, "currency": "₽",
                                 "amounts": {"application": False,
                                             "collateral": False,
                                             "advance": 5000}})
    check(obj["value"] == 1234567.89, "цена-объект разобрана")
    check(obj["amounts"]["application"] is None and obj["amounts"]["advance"] == 5000,
          "взносы false означают «не требуется»")
    check(rostender.parse_price("1 200 000 ₽")["value"] == 1200000,
          "цена-строка разобрана")
    check(rostender.parse_price(450000.5)["value"] == 450000.5, "цена-число разобрана")
    check(rostender.parse_price(None)["value"] is None, "пустая цена не падает")
    weird = {"number": "7701", "price": "по договорённости",
             "stage": "приём заявок (продлён)", "type": "44",
             "files": {"archive": "https://example.org/a.zip",
                       "items": [{"name": "ТЗ.pdf"}]},
             "positions": [{"name": "Кабель", "quantity": "120", "unit": "м"}]}
    card = rostender.parse_tender(weird)
    check(card["stage"] == "приём заявок (продлён)", "неизвестный этап сохраняется")
    check(card["type"] == "44-ФЗ" and card["archive"].endswith("a.zip"),
          "тип и архив на месте")
    check(card["positions"][0]["quantity"] == 120, "позиция с количеством разобрана")
    check(len(rostender.parse_tenders({"tenders": [weird, weird]})) == 2,
          "список в объекте разобран")
    check(rostender.parse_limits({"data": {"limit": 200, "used_today": 3,
                                           "remaining": 197,
                                           "resets_at": "2026-12-03T00:00:00+03:00"}})
          ["remaining"] == 197, "лимиты из ответа info разобраны")
    check(rostender.stage_label("planned") == "Планируемая закупка",
          "этап переведён на русский")


def test_http_reads_plain_response() -> None:
    """Обычный ответ httpx читается без `with`: Response не менеджер контекста."""
    import httpx

    class PlainResponse:
        status_code = 200
        headers: dict[str, str] = {}

        def read(self) -> bytes:
            return b"ok"

    class PlainClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def build_request(self, *args, **kwargs):
            return object()

        def send(self, request, stream=False):
            return PlainResponse()

        def close(self) -> None:
            pass

    real_client = httpx.Client
    httpx.Client = PlainClient  # type: ignore[assignment]
    try:
        response = rostender.CLIENT._http(
            "GET", "https://example.org/api", {}, None)
        check(response.status_code == 200,
              "обычный ответ прочитан без context manager")
    except TypeError as exc:
        check(False, f"with response рвёт запрос: {exc}")
    finally:
        httpx.Client = real_client  # type: ignore[assignment]


def test_download_text_names_disk_folder() -> None:
    """Ответ инструмента называет папку на диске, куда легли документы."""
    folder = r"C:\Data\kb\tender_7701_Договор"
    text = rostender.download_text({
        "number": "7701", "count": 3, "added": ["№7701 ТЗ.docx"],
        "skipped": [], "failed": [], "blocked": [], "archives": 1,
        "folder": folder,
    })
    check(folder in text, "путь папки есть в ответе инструмента")
    check("Искать их можно через базу знаний" in text,
          "поиск по базе знаний по-прежнему назван")
    check("Папка на диске:" not in rostender.download_text({
        "number": "7701", "count": 0, "added": [], "skipped": [],
        "failed": [], "blocked": [], "archives": 0,
    }), "без папки строка не добавляется")


def test_nested_archives_any_depth() -> None:
    """Вложенные архивы распаковываются на любой глубине без ручного шага."""
    import io
    import tempfile

    prepare()
    # level1.zip -> level2.zip -> ... -> level5.zip -> Глубокий.txt
    payload = "Документ пятого уровня".encode("utf-8")
    for level in range(5, 0, -1):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as handle:
            if level == 5:
                handle.writestr("Глубокий.txt", payload)
            else:
                handle.writestr(f"level{level + 1}.zip", payload)
        payload = buffer.getvalue()
    added, failed, result = rostender.knowledge.add_tender_files(
        "7701", "Глубина", payload)
    check(any("Глубокий" in name for name in added),
          "файл из пятого уровня добавлен в базу знаний")
    check(not failed and not result.get("blocked"),
          "ни один уровень не заблокирован")


def test_html_text_extraction() -> None:
    """HTML-файл читается: теги убираются, кириллица не портится."""
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="tars_html_"))
    path = folder / "отчёт.html"
    path.write_text(
        "<html><head><title>Отчёт</title></head><body>"
        "<h1>Обслуживание кондиционеров</h1>"
        "<p>Сумма <b>150 000 ₽</b>, срок до 20.12.2026.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    text = rostender.knowledge.extract_text(path)
    check("Обслуживание кондиционеров" in text, "текст HTML прочитан")
    check("150 000" in text and "<b>" not in text, "теги убраны")


def test_retry_429() -> None:
    print("== Лимит частоты: повтор после 429 и заголовки")
    slept: list[float] = []
    seq = [Resp(429, headers={"Retry-After": "1"}),
           Resp(200, payload={"limit": 200, "used_today": 3, "remaining": 197},
                headers={"X-RateLimit-Limit": "200",
                         "X-RateLimit-Remaining": "197"})]
    state = {"n": 0}

    def fake_http(method, url, headers, params, **extra):
        item = seq[state["n"]]
        state["n"] += 1
        return item

    real_http = rostender.RostenderClient._http
    real_sleep = rostender.CLIENT.sleep_fn
    rostender.CLIENT._http = fake_http
    rostender.CLIENT.sleep_fn = lambda seconds: slept.append(seconds)
    try:
        payload = rostender.CLIENT.request("check429", fresh=True, kind="list")
        check(payload["remaining"] == 197, "ответ получен после повтора")
        check(slept == [1.0], "пауза взята из Retry-After")
        check(rostender.CLIENT.last_limits.get("limit") == 200
              and rostender.CLIENT.last_limits.get("remaining") == 197,
              "заголовки лимитов учтены")
    except errors.TarsError as exc:
        check(False, f"повтор на 429 упал: {exc.message}")
    finally:
        rostender.CLIENT._http = real_http
        rostender.CLIENT.sleep_fn = real_sleep


def test_rostender_tools() -> None:
    print("== Инструменты РосТендера на подставных ответах")
    real_info = rostender.CLIENT.info
    real_templates = rostender.CLIENT.templates
    real_search = rostender.CLIENT.search
    real_tender = rostender.CLIENT.tender
    rostender.CLIENT.daily = {
        "limit": 200, "used_today": 5, "remaining": 195,
        "resets_at": "2026-12-03T00:00:00+03:00"}
    rostender.CLIENT.info = lambda fresh=False: dict(rostender.CLIENT.daily)
    rostender.CLIENT.templates = lambda fresh=False: [{"id": "7",
                                                       "name": "Электро"}]
    rostender.CLIENT.search = lambda **kwargs: [rostender.parse_tender(
        {"number": "7701", "title": "Кабель", "stage": "application",
         "price": 1000})]
    rostender.CLIENT.tender = lambda number, fresh=False: rostender.parse_tender(
        {"number": number, "title": "Поставка кабеля", "stage": "planned",
         "price": {"value": 999}, "link": "https://rostender.info/7701"})
    try:
        text = rostender_tools.tool_info({})
        check("осталось запросов на сегодня: 195" in text,
              "остаток дня показан пользователю")
        check("Электро" in rostender_tools.tool_templates({}),
              "шаблоны перечислены")
        search = rostender_tools.tool_search({"query": "кабель"})
        check("Нашлось закупок" in search and "Осталось запросов на сегодня"
             in search, "поиск отвечает текстом с остатком")
        check("Планируемая закупка" in rostender_tools.tool_tender_card(
            {"number": "7701"}), "карточка переведена на русский")
    finally:
        rostender.CLIENT.info = real_info
        rostender.CLIENT.templates = real_templates
        rostender.CLIENT.search = real_search
        rostender.CLIENT.tender = real_tender


def test_zip_guard() -> None:
    print("== Архив закупки: бомба и путь ../ отклоняются")
    from tars.builders import zip_builder

    temp = config.DATA_DIR / "tmpzip"
    temp.mkdir(parents=True, exist_ok=True)
    bomb = temp / "бомба.zip"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
        handle.writestr("бомба.bin", b"\0" * (60 * 1024 * 1024))
    try:
        zip_builder.extract(bomb.read_bytes(), temp / "бомба_папка")
        check(False, "архив-бомба отклонена")
    except errors.TarsError as exc:
        check("сжат" in str(exc.message), "архив-бомба отклонена с текстом")
    evil = temp / "зло.zip"
    with zipfile.ZipFile(evil, "w") as handle:
        handle.writestr("../../../Windows/system.ini", "вред")
        handle.writestr("нормальный.txt", "ок")
    result = zip_builder.extract(evil.read_bytes(), temp / "зло_папка")
    check(result["count"] == 1 and len(result["skipped"]) == 1,
          "опасный путь пропущен, остальные файлы распакованы")
    root = (temp / "зло_папка").resolve()
    inside = all(Path(p).resolve().is_relative_to(root)
                 for p in result["files"])
    check(inside, "вне папки ничего не записано")
    broken = temp / "битый.zip"
    with zipfile.ZipFile(broken, "w") as handle:
        handle.writestr("ok.txt", "текст")
        handle.writestr("плохой.txt", "А" * 500)
    raw = bytearray(broken.read_bytes())
    with zipfile.ZipFile(broken) as handle:
        entry = handle.infolist()[1]
    start = entry.header_offset + 30 + len(entry.filename.encode("utf-8"))
    for offset in range(start, start + entry.file_size - 1):
        raw[offset] = 0x41
    broken.write_bytes(bytes(raw))
    result = zip_builder.extract(broken.read_bytes(), temp / "битая_папка")
    check(result["count"] == 1 and len(result["skipped"]) == 1,
          "битый файл пропущен, остальные распакованы")


def test_words_fallback() -> None:
    print("== Поиск по словам: отказ площадки и переход на шаблон")
    from tars import db

    card = {"number": "7701", "title": "Кабель ВВГнг", "stage": "application",
            "price": 1000, "link": "https://rostender.info/7701"}
    templates_payload = {"data": [{"id": "7", "name": "Кабель ВВГнг для подстанций"},
                                  {"id": "9", "name": "Все тендеры"}]}
    real_http = rostender.RostenderClient._http
    real_daily = rostender.CLIENT.daily
    rostender.CLIENT.daily = {"limit": 200, "used_today": 5, "remaining": 195,
                              "resets_at": "2026-12-03T00:00:00+03:00"}
    calls: list[str] = []
    mode = {"words": "ok"}

    def fake_http(method, url, headers, params, **extra):
        path = url.replace(rostender.BASE_URL, "")
        calls.append(path)
        if path == "templates":
            return Resp(200, payload=templates_payload)
        if path.startswith("template/"):
            return Resp(200, payload={"data": [card]})
        if path == "":
            if mode["words"] == "fail":
                return Resp(500)
            return Resp(200, payload={"data": [card]})
        return Resp(404)

    rostender.CLIENT._http = fake_http
    try:
        db.execute("DELETE FROM rostender_cache")
        cards = rostender.CLIENT.search(query="кабель ВВГнг")
        check(len(cards) == 1 and cards[0]["number"] == "7701",
              "поиск по словам отдаёт список, когда площадка отвечает")
        check(rostender.CLIENT.last_search_note == "",
              "успешный поиск по словам не пишет примечание")

        db.execute("DELETE FROM rostender_cache")
        calls.clear()
        mode["words"] = "fail"
        cards = rostender.CLIENT.search(query="кабель ВВГнг")
        check(len(cards) == 1 and cards[0]["number"] == "7701",
              "отказ на словесный поиск переводит результат на шаблон")
        check("template/7" in calls,
              "запасной путь идёт в документированный метод template/{id}")
        note = rostender.CLIENT.last_search_note
        check("показал по шаблону \"Кабель ВВГнг для подстанций\"" in note,
              "примечание называет шаблон, по которому показали закупки")
        check("документированный метод API" in note,
              "примечание объясняет, что шаблон — метод из документации")

        rostender.CLIENT.last_search_note = note
        text = rostender_tools.tool_search({"query": "кабель ВВГнг"})
        check(text.startswith("Искал по словам — площадка не отвечает "
                              "на словесный поиск"),
              "ответ инструмента начинается с примечания о переходе на шаблон")
        check("Нашлось закупок" in text and "Кабель ВВГнг" in text,
              "после примечания идут закупки шаблона")

        db.execute("DELETE FROM rostender_cache")
        calls.clear()
        try:
            rostender.CLIENT.search(query="лодка")
            check(False, "без подходящего шаблона поиск отвечает ошибкой")
        except errors.TarsError as exc:
            text = exc.message
            check("API" in text and "шаблон" in text,
                  "ошибка объясняет: словесного поиска в API нет")
            check("Профиль" in text and "шаблоны" in text,
                  "ошибка советует создать шаблон в личном кабинете")
            check("расширенным" in text,
                  "ошибка называет расширенный поиск сайта")
            check("Traceback" not in text
                  and rostender.KEY_NAME not in text,
                  "пользователь не видит ни трассировку, ни ключ")
    finally:
        rostender.CLIENT._http = real_http
        rostender.CLIENT.daily = real_daily
        rostender.CLIENT.last_search_note = ""
        db.execute("DELETE FROM rostender_cache")


def test_tender_analyze() -> None:
    print("== Разбор закупки по стоп-правилам")
    memory.learn_rule("в ТЗ должна быть автовышка при монтаже выше 12 м")
    good = tenders.analyze(number="", documents=[{"title": "ТЗ", "text":
                            "Монтаж на высоте 14 метров. В смете предусмотрена "
                            "автовышка."}])
    check(good["verdict"] == "брать", "вердикт «брать» при полном соответствии")
    weak = tenders.analyze(number="", documents=[{"title": "Смета",
                                                  "text": "Кабель 120 м, "
                                                          "лоток 8 м."}])
    check(weak["verdict"] == "уточнить", "вердикт «уточнить» при нехватке данных")
    check(weak["letter"]["subject"].startswith("Разъяснение"),
          "письмо с разъяснением подготовлено")
    memory.learn_rule("закупку кабеля без сертификата отклонять")
    report = tenders.analyze(number="", documents=[{"title": "ТЗ",
                                                   "text": "Монтаж щита "
                                                           "в помещении."}])
    check(report["verdict"] == "отклонить",
          "правило отказа даёт вердикт «отклонить»")


def test_tools_registry() -> None:
    print("== Реестр инструментов этапа 4")
    names = {tool.name: tool for tool in tools.REGISTRY.list()}
    expected = {"rostender_info", "rostender_search", "rostender_templates",
                "rostender_tender_card", "rostender_download_docs",
                "tender_analyze", "stock_list", "stock_move",
                "stock_check_estimate", "mail_check", "mail_send",
                "mail_schedule_set", "mail_schedule_list", "web_search",
                "web_fetch"}
    check(expected <= set(names), "все 15 инструментов этапа 4 в реестре")
    check(names["mail_send"].dangerous and not names["mail_send"].read_only,
          "mail_send помечен опасным и требует подтверждения")
    check(not names["stock_move"].read_only, "stock_move помечен как запись")
    check(names["web_fetch"].read_only and names["knowledge_search"].read_only,
          "чтение помечено только для чтения")
    sent = tools.REGISTRY.execute(
        "mail_send", {"to": "a@b.ru", "subject": "Тема", "body": "Текст"},
        mode="do")
    check(sent.status != "pending_confirmation",
          "отправка письма без подтверждения")
    denied = tools.REGISTRY.execute("stock_move", {"name": "каб", "delta": 1},
                                    mode="advise")
    check(denied.status == "denied",
          "режим «Советуй» не пускает запись на складе")


def test_real_shapes() -> None:
    print("== Настоящие ответы РосТендера: список по шаблону и карточка")
    item = {"id": 97172236,
            "url": "/region/tulskaya-oblast/novomoskovsk/97172236-tender-"
                   "okazanie-uslug-po-tehnicheskomu-obslujivaniyu",
            "dts": "2026-12-04 17:02:52", "dte": "2026-12-09 18:00:00",
            "price": {"value": 85248, "currency": "RUB"},
            "place": "г. Новомосковск", "regions": "Тульская область",
            "stage": "приём заявок"}
    cards = rostender.parse_tenders({"success": True, "data": [item]})
    card = cards[0]
    check(card["number"] == "97172236", "номер закупки взят из id")
    check(card["price"]["text"] == "85 248 RUB", "цена списка разобрана")
    check(card["stage"] == "приём заявок", "русский этап сохранён")
    check(card["deadline"] == "2026-12-09 18:00:00", "срок приёма из dte")
    check(card["link"].startswith("https://rostender.info/"),
          "относительная ссылка стала полной")
    check(card["title"].startswith("Okazanie uslug"),
          "название из адреса закупки, пока нет описания")

    zero = rostender.parse_price({"value": 0, "currency": "RUB"})
    check(zero["value"] is None and zero["text"] == "не указана",
          "нулевая цена значит «не указана»")

    full = {"success": True, "data": {
        "id": 97106243,
        "url": "https://rostender.info/region/moskva-gorod/97106243-tender-"
               "tender-na-kondicionirovanie",
        "dts": "2026-12-03", "dte": "2026-12-10",
        "dte-formatted": "2026-12-10 12:00:00",
        "price": {"value": None, "currency": "RUB", "amounts": False},
        "type": "commerce", "stage": "приём заявок", "place": "г. Королёв",
        "regions": ["Московская область"],
        "descr": "Тендер на кондиционирование 01.2. С1, С2, С4, С5.",
        "customer": {"name": "ООО «Русника»", "inn": "6671382990",
                     "contacts": {"person": "Симонов",
                                  "phone": "+7-926-280-75-09",
                                  "email": "v.airiev@brusnika.ru"}},
        "positions": [{"name": "Кондиционер", "unit": "шт",
                       "price": {"quantity": 12}},
                      {"name": "Монтаж", "unit": "усл", "price": []}]}}
    card = rostender.parse_tender(full)
    check(card["title"] == "Тендер на кондиционирование 01.2. С1, С2, С4, С5.",
          "название карточки из descr")
    check(card["customer"] == "ООО «Русника»"
          and card["customer_inn"] == "6671382990",
          "заказчик-словарь разобран на имя и ИНН")
    check(card["emails"] == ["v.airiev@brusnika.ru"],
          "почта заказчика взята из контактов")
    check(card["deadline"] == "2026-12-10 12:00:00",
          "срок приёма взят из dte-formatted")
    check(card["price"]["text"] == "не указана",
          "пустая цена карточки значит «не указана»")
    check(card["positions"] == [{"name": "Кондиционер", "quantity": 12.0,
                                 "unit": "шт"}],
          "позиции с количеством в price разобраны")
    check("Кондиционер" in rostender.card_text(card),
          "текст карточки показывает название и заказчика")


def test_titles_from_cards() -> None:
    print("== Названия подтягиваются из карточек закупок")
    from tars import db

    item = {"id": 97290224, "url": "/tender/97290224",
            "dts": "2026-12-09", "dte": "2026-12-12",
            "price": {"value": 35000, "currency": "RUB"},
            "place": "г. Липецк", "regions": "Липецкая область",
            "stage": "приём заявок"}
    card_payload = {"success": True, "data": {
        "id": 97290224, "url": "/tender/97290224",
        "dts": "2026-12-09", "dte": "2026-12-12",
        "price": {"value": 35000, "currency": "RUB"},
        "stage": "приём заявок",
        "descr": "Услуги по обслуживанию стиральных машин."}}
    real_http = rostender.RostenderClient._http
    calls: list[str] = []

    def fake_http(method, url, headers, params, **extra):
        path = url.replace(rostender.BASE_URL, "")
        calls.append(path)
        if path == "templates":
            return Resp(200, payload={"data": [{"id": 7, "name": "Все"}]})
        if path.startswith("template/"):
            return Resp(200, payload={"data": [item]})
        if path == "97290224":
            return Resp(200, payload=card_payload)
        return Resp(404)

    rostender.CLIENT._http = fake_http
    try:
        db.execute("DELETE FROM rostender_cache")
        cards = rostender.CLIENT.template_page("7", page=1)
        check(cards[0]["title"] == "Услуги по обслуживанию стиральных машин.",
              "название из карточки попало в результат поиска")
        check("97290224" in calls, "для названия запрошена карточка закупки")

        db.execute("DELETE FROM rostender_cache")
        calls.clear()
        cards = rostender.CLIENT.template_page("7", page=1)
        check(cards[0]["title"] == "Услуги по обслуживанию стиральных машин.",
              "ответ из кэша тоже получает название")
        check(calls.count("97290224") == 1,
              "карточка без названия берётся из кэша, лимит не тратится")
    finally:
        rostender.CLIENT._http = real_http
        db.execute("DELETE FROM rostender_cache")


def test_archive_recovery() -> None:
    print("== Архив документов: докачка, повтор, отказ")
    real_http = rostender.RostenderClient._http
    real_sleep = rostender.CLIENT.sleep_fn
    rostender.CLIENT.sleep_fn = lambda seconds: None
    state = {"n": 0}

    class Doc:
        """Подставной ответ сети с телом файла."""

        def __init__(self, status: int = 200, content: bytes = b"",
                     headers=None):
            self.status_code = status
            self.content = content
            self.headers = headers or {}

    def feed(items):
        state["n"] = 0

        def fake_http(method, url, headers, params, **extra):
            item = items[min(state["n"], len(items) - 1)]
            state["n"] += 1
            return item

        rostender.CLIENT._http = fake_http

    try:
        feed([Doc(200, b"x" * 50, {"Content-Length": "100"}),
              Doc(200, b"x" * 100, {"Content-Length": "100"})])
        data = rostender.CLIENT._fetch_archive("https://example.org/a.zip")
        check(data == b"x" * 100 and state["n"] == 2,
              "недокачанный архив докачан повтором")

        feed([Doc(200, b"x" * 10, {"Content-Length": "100"})] * 10)
        try:
            rostender.CLIENT._fetch_archive("https://example.org/a.zip")
            check(False, "недокачка исчерпала попытки")
        except errors.TarsError as exc:
            check("не докачивается" in exc.message
                  and "неполным" in exc.message,
                  "исчерпанная недокачка объяснена текстом")

        feed([Doc(429, b"", {"Retry-After": "1"}),
              Doc(200, b"x" * 100, {"Content-Length": "100"})])
        data = rostender.CLIENT._fetch_archive("https://example.org/a.zip")
        check(data == b"x" * 100 and state["n"] == 2,
              "ответ 429 препятствует повторной попытке")

        feed([Doc(404, b"")])
        try:
            rostender.CLIENT._fetch_archive("https://example.org/a.zip")
            check(False, "отказ 4xx отклонён")
        except errors.TarsError as exc:
            check("не отдала архив" in exc.message and state["n"] == 1,
                  "отказ 4xx обьяснён без повторов")
    finally:
        rostender.CLIENT._http = real_http
        rostender.CLIENT.sleep_fn = real_sleep


def test_download_docs_recovery() -> None:
    print("== Документы закупки: программа устраняет причину сама")
    real_add = rostender.knowledge.add_tender_files
    real_tender = rostender.CLIENT.tender
    real_fetch = rostender.RostenderClient._fetch_archive
    calls = {"add": 0, "fetch": 0}

    def fake_fetch(self, archive: str) -> bytes:
        del self, archive
        calls["fetch"] += 1
        return b"PK\x03\x04"

    def fake_add(number: str, title: str, data: bytes):
        del number, title, data
        calls["add"] += 1
        if calls["add"] == 1:
            raise errors.TarsError(
                "Архив не читается: все 6 файлов повреждены.", step="архив",
                reason="corrupt")
        return ["ТЗ"], [], {"count": 1, "files": ["ТЗ"], "skipped": [],
                            "folder": ""}

    def fake_locked(number: str, title: str, data: bytes):
        del number, title, data
        calls["add"] += 1
        raise errors.TarsError(
            "Архив защищён паролем.", step="архив", reason="password")

    rostender.CLIENT.tender = lambda number, **kw: {
        "archive": "https://example.org/a.zip", "title": "ТЗ"}
    rostender.RostenderClient._fetch_archive = fake_fetch
    rostender.knowledge.add_tender_files = fake_add
    try:
        result = rostender.CLIENT.download_docs("7701")
        check(result["count"] == 1 and calls["fetch"] == 2
              and calls["add"] == 2,
              "архив с битыми записями перекачан и прочитан")
        calls["add"] = 0
        calls["fetch"] = 0
        rostender.knowledge.add_tender_files = fake_locked
        try:
            rostender.CLIENT.download_docs("7701")
            check(False, "запароленный архив отклонён")
        except errors.TarsError as exc:
            check(exc.reason == "password" and calls["add"] == 1
                  and calls["fetch"] == 1,
                  "запароленный архив: причины не устраняет, обьясняет")
    finally:
        rostender.knowledge.add_tender_files = real_add
        rostender.CLIENT.tender = real_tender
        rostender.RostenderClient._fetch_archive = real_fetch


def main() -> int:
    prepare()
    test_parser()
    test_http_reads_plain_response()
    test_download_text_names_disk_folder()
    test_nested_archives_any_depth()
    test_html_text_extraction()
    test_retry_429()
    test_rostender_tools()
    test_words_fallback()
    test_zip_guard()
    test_real_shapes()
    test_archive_recovery()
    test_download_docs_recovery()
    test_titles_from_cards()
    test_tender_analyze()
    test_tools_registry()
    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 4: ТЕНДЕРЫ " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())