"""Клиент РосТендера: ключ из secrets, лимиты частоты, повторы, архивы в базу знаний."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from . import config, db, errors, knowledge, secrets
from .tendercard import (  # noqa: F401 - разбор карточки доступен через этот модуль
    SORTS,
    STAGE_LABELS,
    TYPE_LABELS,
    card_text,
    download_text,
    format_money,
    parse_limits,
    parse_money,
    parse_price,
    parse_templates,
    parse_tender,
    parse_tenders,
    position_list,
    search_text,
    stage_label,
    type_label,
)

def _network_errors() -> tuple:
    """Сетевые сбои httpx: их повторяем, остальное сразу ошибка."""
    import httpx

    return (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError,
            httpx.RemoteProtocolError, httpx.PoolTimeout)


def _truncated(response: Any) -> bool:
    """True, если скачанный файл короче обещанного в Content-Length."""
    content = getattr(response, "content", None)
    if content is None:
        # Поток ещё не прочитан: длину берём после записи на диск.
        return False
    declared = str(getattr(response, "headers", {}).get("Content-Length") or "").strip()
    if not declared.isdigit():
        return False
    return len(content) < int(declared)


class _Stream:
    """Ответ площадки потоком: держит клиент открытым, пока читают блоки."""

    def __init__(self, response: Any, client: Any) -> None:
        self._response = response
        self._client = client
        self.status_code = response.status_code
        self.headers = response.headers

    def iter_bytes(self):
        return self._response.iter_bytes()

    def close(self) -> None:
        try:
            self._response.close()
        finally:
            self._client.close()


def _free_disk(folder: Path) -> int:
    """Свободное место на диске папки: 0, если диск не отвечает."""
    import shutil

    try:
        return int(shutil.disk_usage(str(folder)).free)
    except OSError as exc:  # noqa: BLE001 - сетевой диск может не ответить
        errors.log_error(exc, "свободное место на диске")
        return 0


def _disk_mb(size: int) -> int:
    """Размер в мегабайтах: доли отбрасываем, в тексте числа целые."""
    return int(size or 0) // (1024 * 1024)


BASE_URL = "https://rostender.info/api/tenders/get/"
KEY_NAME = "ROSTENDER_API_KEY"
DAILY_LIMIT = 200
WINDOW_10S = (200, 10.0)
WINDOW_MIN = (1000, 60.0)
LISTS_PER_MIN = (120, 60.0)
CARDS_PER_MIN = (600, 60.0)
CACHE_TTL = "600 seconds"
# Потолка размера архива больше нет: программа качает архив на диск и
# смотрит, хватит ли места. Отказ только когда диск не выдержит.
ARCHIVE_ATTEMPTS = 8
DOCS_ARCHIVE_TRIES = 3
# Общий предел одного скачивания документов в ходе: попытки внутри
# _fetch_archive и _download_archive делят этот срок, а не множат его.
DOWNLOAD_DEADLINE_SECONDS = 300.0
FORBIDDEN_ATTEMPTS = 3
RATE_MESSAGE = ("Площадка РосТендер ограничила частоту запросов. "
                "Подождите секунду и повторите.")
# Отдельный предел одного документа закупки: размер отвечает платформа,
# а программа ограничена только диском компьютера.
ARCHIVE_DOC_PATH = "документы закупки"
# Запас на распаковку: файл лежит на диске и архив рядом с ним.
ARCHIVE_DISK_MARGIN = 64 * 1024 * 1024
WORDS_SEARCH_HELP = (
    "В официальном API РосТендера нет поиска по словам: программа умеет "
    "получать закупки по шаблону, номеру закупки, метке и избранному. "
    "Создайте шаблон поиска в личном кабинете (Профиль → шаблоны) "
    "и ищите закупки по его номеру либо воспользуйтесь расширенным "
    "поиском на сайте РосТендера."
)
# Площадка отбивает браузерный User-Agent: сервер закрывает соединение без
# ответа, и запрос выглядит как таймаут. Простое имя клиента принимается.
USER_AGENT = "TARS/1.0"
SECRET_FIELDS = ("current_api_key", "api_key", "token")


def _strip_keys(payload: Any, depth: int = 0) -> Any:
    """Убирает ключи из ответа перед записью в кэш: значения не храним."""
    if isinstance(payload, dict):
        result = {}
        for key, value in payload.items():
            if key in SECRET_FIELDS:
                continue
            result[key] = _strip_keys(value, depth + 1) if depth < 3 else value
        return result
    if isinstance(payload, list) and depth < 3:
        return [_strip_keys(item, depth + 1) for item in payload]
    return payload


class RostenderClient:
    """Запросы к API РосТендера: лимиты частоты, повторы при 429, ответы на русском."""

    def __init__(self) -> None:
        self.last_limits: dict[str, int] = {}
        self.daily: dict[str, Any] = {}
        self.sleep_fn = time.sleep
        # Предел скачивания держит поток, который качает: два чата могут
        # качать одновременно, и общий атрибут смешал бы их сроки.
        self._download_local = threading.local()
        self._windows: dict[str, deque] = {}
        # Примечание к последнему поиску словами: площадка не ответила на
        # словесный поиск, результаты собраны по шаблону. Пусто, если поиск
        # прошёл по словам или шаблону сразу. Читает rostender_tools.tool_search.
        self.last_search_note = ""

    def api_key(self) -> str:
        return secrets.get_value(KEY_NAME) or ""

    def _throttle(self, kind: str) -> None:
        limit, span = {"all": WINDOW_10S, "minute": WINDOW_MIN,
                       "list": LISTS_PER_MIN, "card": CARDS_PER_MIN}[kind]
        window = self._windows.setdefault(kind, deque())
        now = time.monotonic()
        while window and now - window[0] >= span:
            window.popleft()
        if len(window) >= limit:
            delay = min(span - (now - window[0]), 10.0)
            if delay > 0:
                self.sleep_fn(delay)
        window.append(time.monotonic())

    def _http(self, method: str, url: str, headers: dict[str, str],
              params: dict[str, Any] | None, timeout: float = 25.0,
              attempts: int = 3, stream: bool = False) -> Any:
        import httpx

        network_errors = _network_errors()

        for attempt in range(1, attempts + 1):
            client = None
            try:
                client = httpx.Client(timeout=timeout, follow_redirects=True)
                request = client.build_request(method, url, headers=headers,
                                               params=params)
                response = client.send(request, stream=stream)
                if stream:
                    # Клиент держит соединение: закрывает _Stream.
                    return _Stream(response, client)
                # Обычный ответ уже прочитан client.send(stream=False).
                # У httpx.Response нет context manager: `with response`
                # рвал каждый запрос TypeError и ронял все методы API.
                response.read()
                # Тело прочитано: соединение закрываем, ответ ещё рабочий.
                client.close()
                client = None
                return response
            except network_errors as exc:
                if client is not None:
                    client.close()
                if attempt == attempts:
                    raise errors.TarsError(
                        "Площадка РосТендер отвечает дольше обычного. "
                        "Проверьте интернет и нажмите «Повторить».",
                        step="РосТендер",
                    ) from exc
                time.sleep(3.0 * attempt)
            except httpx.HTTPError as exc:
                if client is not None:
                    client.close()
                raise errors.TarsError(
                    "Нет связи с площадкой РосТендер. Проверьте интернет "
                    "и нажмите «Повторить».", step="РосТендер",
                ) from exc

    def _cache_get(self, path: str, params: dict[str, Any]) -> Any | None:
        row = db.fetch_one(
            "SELECT response FROM rostender_cache WHERE endpoint = ? AND params = ? "
            "AND fetched_at > datetime('now', '-" + CACHE_TTL + "') "
            "ORDER BY id DESC LIMIT 1",
            (path, json.dumps(params, ensure_ascii=False, sort_keys=True)),
        )
        if row is None:
            return None
        try:
            return json.loads(row["response"])
        except ValueError:
            return None

    def _cache_put(self, path: str, params: dict[str, Any], payload: Any) -> None:
        db.execute(
            "INSERT INTO rostender_cache (endpoint, params, response) VALUES (?, ?, ?)",
            (path, json.dumps(params, ensure_ascii=False, sort_keys=True),
             json.dumps(_strip_keys(payload), ensure_ascii=False, default=str)),
        )

    def request(self, path: str, params: dict[str, Any] | None = None,
                kind: str = "list", fresh: bool = False, auth: bool = True,
                timeout: float = 25.0, attempts: int = 3) -> Any:
        """Один запрос к API с учётом лимитов, повторов при 429 и кэша."""
        params = {key: value for key, value in (params or {}).items()
                  if value not in (None, "")}
        if not fresh:
            cached = self._cache_get(path, params)
            if cached is not None:
                return cached
        self._throttle("all")
        self._throttle("minute")
        self._throttle(kind)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if auth:
            key = self.api_key()
            if key:
                headers["X-API-KEY"] = key
        for _ in range(max(1, attempts)):
            response = self._http("GET", BASE_URL + path.lstrip("/"), headers,
                                  params, timeout=timeout)
            if response.status_code == 429:
                retry = response.headers.get("Retry-After") or "1"
                try:
                    delay = float(retry)
                except ValueError:
                    delay = 1.0
                self.sleep_fn(max(1.0, min(delay, 10.0)))
                continue
            self._read_limits(response)
            self._check_status(response)
            try:
                payload = response.json()
            except ValueError as exc:
                raise errors.TarsError(
                    "Площадка РосТендер ответила непонятным содержимым. "
                    "Попробуйте позже.", step="РосТендер",
                ) from exc
            self._cache_put(path, params, payload)
            return payload
        raise errors.TarsError(RATE_MESSAGE, step="РосТендер")

    def _check_status(self, response: Any) -> None:
        """Отказ переводится в понятный русский текст."""
        status = response.status_code
        if status in (401, 403):
            raise errors.TarsError(
                "Ключ РосТендера не подошёл. Откройте Настройки "
                "и сохраните ключ заново.", step="РосТендер",
            )
        if status >= 500:
            raise errors.TarsError(
                "Площадка РосТендер временно не отвечает. Попробуйте позже.",
                step="РосТендер",
            )
        if status >= 400:
            raise errors.TarsError(
                "Площадка РосТендер ответила отказом. Проверьте данные запроса "
                "и повторите.", step="РосТендер",
            )

    def _read_limits(self, response: Any) -> None:
        headers = getattr(response, "headers", {}) or {}
        for name, key in (("X-RateLimit-Limit", "limit"),
                          ("X-RateLimit-Remaining", "remaining")):
            try:
                self.last_limits[key] = int(str(headers.get(name, "")).strip())
            except (TypeError, ValueError):
                continue

    def info(self, fresh: bool = False) -> dict[str, Any]:
        data = self.request("info", kind="list", fresh=fresh)
        limits = parse_limits(data)
        if limits["limit"] is None:
            limits["limit"] = DAILY_LIMIT
        self.daily = limits
        return limits

    def templates(self, fresh: bool = False) -> list[dict[str, Any]]:
        return parse_templates(self.request("templates", kind="list", fresh=fresh))

    def template_page(self, template_id: str, page: int = 1, sort: str = "",
                      extra: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"page": page}
        sort_value = SORTS.get(str(sort or "").strip().lower(),
                               str(sort or "").strip())
        if sort_value:
            params["sort"] = sort_value
        params.update({key: str(value) for key, value in (extra or {}).items()})
        cards = parse_tenders(self.request(
            f"template/{template_id}", params=params, kind="list"))
        return self._titles_from_cards(cards)

    def _titles_from_cards(self, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Названия закупок: список по шаблону названий не содержит, поэтому
        программа берёт карточку каждой закупки из первой десятки. Отказ
        площадки оставляет название из адреса закупки, ответ не пустеет."""
        shown = cards[:10]
        if not shown:
            return cards
        from concurrent.futures import ThreadPoolExecutor

        def fetch(card: dict[str, Any]) -> dict[str, Any]:
            number = str(card.get("number") or "")
            raw = card.get("raw") if isinstance(card.get("raw"), dict) else {}
            # Название из адреса закупки не считается настоящим: берём карточку.
            has_title = any(raw.get(key) for key in
                            ("title", "name", "short_name", "descr",
                             "description"))
            if not number or has_title:
                return card
            try:
                # Название не стоит минут ожидания: одна попытка с коротким сроком.
                full = self.tender(number, timeout=20.0, attempts=1)
            except errors.TarsError as exc:
                errors.log_error(exc, f"название закупки {number}")
                return card
            if not full.get("title"):
                return card
            merged = dict(card)
            merged["title"] = full["title"]
            merged["deadline"] = full.get("deadline") or card.get("deadline")
            return merged

        with ThreadPoolExecutor(max_workers=5) as pool:
            enriched = list(pool.map(fetch, shown))
        return enriched + cards[len(shown):]

    def search(self, template_id: str = "", query: str = "", region: str = "",
               okpd2: str = "", page: int = 1, sort: str = "",
               fresh: bool = False) -> list[dict[str, Any]]:
        """Ищет закупки. Шаблон — документированный метод API. Слова —
        дополнительная возможность: если площадка не ответила, берём шаблон
        с подходящим названием и пишем причину в self.last_search_note."""
        extra = {"query": query, "region": region, "okpd2": okpd2}
        self.last_search_note = ""
        if template_id:
            return self.template_page(template_id, page, sort, extra)
        try:
            return self._words_page(extra, page, fresh)
        except Exception as exc:  # noqa: BLE001 - словесный поиск недокументирован
            errors.log_error(exc, "поиск по словам")
            return self._page_by_template_name(query, page, sort)

    def _words_page(self, extra: dict[str, Any], page: int,
                    fresh: bool) -> list[dict[str, Any]]:
        """Поиск по словам: голый базовый URL. Такого метода нет в документации
        API, поэтому одна быстрая попытка (15 с) без повторов: не ответила —
        search сразу переходит к шаблону."""
        key = self.api_key()
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if key:
            headers["X-API-KEY"] = key
        response = self._http("GET", BASE_URL, headers,
                              {**extra, "page": page}, timeout=15.0, attempts=1)
        if response.status_code >= 400:
            raise errors.TarsError(
                f"Площадка ответила {response.status_code} на поиск по словам.",
                step="РосТендер")
        try:
            payload = response.json()
        except ValueError as exc:
            raise errors.TarsError(
                "Площадка ответила не списком закупок.",
                step="РосТендер") from exc
        self._throttle("list")
        return parse_tenders(payload)

    def _page_by_template_name(self, query: str, page: int,
                               sort: str) -> list[dict[str, Any]]:
        """Запасной путь по документации: шаблон, в названии которого есть
        слова запроса. Если такого шаблона нет, объясняем, что делать."""
        best = self._template_by_words(query)
        if best is None:
            raise errors.TarsError(WORDS_SEARCH_HELP, step="РосТендер")
        name = best["name"]
        self.last_search_note = (
            f"Искал по словам — площадка не отвечает на словесный поиск, "
            f"показал по шаблону \"{name}\" (документированный метод API).")
        return self.template_page(best["id"], page, sort)

    def _template_by_words(self, query: str) -> dict[str, Any] | None:
        """Шаблон с наибольшим числом слов запроса в названии. None — если
        подходящего шаблона нет. Список шаблонов дневной лимит не тратит."""
        words = [word.lower() for word in str(query or "").split()]
        if not words:
            return None
        try:
            templates = self.templates()
        except errors.TarsError as exc:
            errors.log_error(exc, "шаблоны поиска")
            raise errors.TarsError(
                "Площадка РосТендер не ответила на поиск по словам и не отдала "
                "шаблоны. Попробуйте позже. Надёжный путь это закупки по "
                "шаблону из личного кабинета: Профиль → шаблоны.",
                step="РосТендер") from exc
        best, score = None, 0
        for item in templates:
            name = str(item.get("name") or "").lower()
            hits = sum(1 for word in words if word in name)
            if hits > score:
                best, score = item, hits
        return best

    def tender(self, number: str, fresh: bool = False,
                   timeout: float = 25.0, attempts: int = 3) -> dict[str, Any]:
        return parse_tender(self.request(str(number), kind="card", fresh=fresh,
                                         timeout=timeout, attempts=attempts))

    def eis_tender(self, number: str) -> list[dict[str, Any]]:
        return parse_tenders(self.request(f"eis/{number}", kind="card"))

    def favorites(self) -> list[dict[str, Any]]:
        return parse_tenders(self.request("favorites", kind="list"))

    def tags(self) -> Any:
        return self.request("tags", kind="list")

    def tag_page(self, tag_id: str, page: int = 1,
                 sort: str = "") -> list[dict[str, Any]]:
        params: dict[str, Any] = {"page": page}
        sort_value = SORTS.get(str(sort or "").strip().lower(),
                               str(sort or "").strip())
        if sort_value:
            params["sort"] = sort_value
        return parse_tenders(self.request(f"tag/{tag_id}", params=params,
                                          kind="list"))

    def daily_text(self) -> str:
        """Остаток дневного лимита словами для пользователя."""
        if not self.daily or self.daily.get("remaining") is None:
            return "Остаток на сегодня станет известен после запроса сведений о лимитах."
        remaining = self.daily["remaining"]
        resets = self.daily.get("resets_at") or "в 00:00 по московскому времени"
        return (f"Осталось запросов на сегодня: {remaining}. "
                f"Лимит обновится {resets}.")

    def _download_deadline(self) -> float:
        """Момент конца скачивания этого потока, задаёт download_docs."""
        local = getattr(self, "_download_local", None)
        deadline = getattr(local, "deadline", None) if local is not None else None
        if deadline is None:
            deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
        return deadline

    def _check_download_deadline(self) -> None:
        if time.monotonic() > self._download_deadline():
            raise errors.TarsError(
                "Скачивание архива документов заняло больше отведённого "
                "времени и остановлено. Попробуйте позже или скачайте "
                "архив на компьютере и пришлите файлы по одному.",
                step="РосТендер",
            )

    def _sleep_capped(self, seconds: float) -> None:
        """Пауза между попытками, но не за общий предел скачивания."""
        remaining = self._download_deadline() - time.monotonic()
        if remaining <= 0:
            self._check_download_deadline()
            return
        self.sleep_fn(min(seconds, remaining))

    def _fetch_archive(self, archive: str) -> bytes:
        """Качает архив документов на диск до конца: недокачка, обрывы связи,
        429 и 5xx программа устраняет сама повторами. Размер архива она не
        ограничивает: хватает ли место на диске, проверяет до скачивания.
        Отказ 4xx и нехватка места объясняются текстом: без полного файла
        документы не читаются."""
        # Архив отдаёт тот же хост, что и API: без ключа площадка
        # отвечает 403, поэтому ключ идёт и на скачивание файла.
        # Параметры запроса здесь None, а не {}: httpx при пустом
        # словаре params стирает из адреса строку «?t=...» с токеном
        # архива, и площадка отвечает 403 «вы забрели не туда».
        headers = {"Accept": "*/*", "User-Agent": USER_AGENT}
        archive_key = self.api_key()
        if archive_key:
            headers["X-API-KEY"] = archive_key
        reason = "площадка не ответила"
        for attempt in range(1, ARCHIVE_ATTEMPTS + 1):
            self._check_download_deadline()
            remaining = self._download_deadline() - time.monotonic()
            try:
                response = self._http("GET", archive, headers, None,
                                      timeout=max(1.0, min(120.0, remaining)),
                                      attempts=1, stream=True)
            except errors.TarsError as exc:
                reason = exc.message
                self._sleep_capped(min(30.0, 2.0 * attempt))
                continue
            status = response.status_code
            if status == 429:
                retry = response.headers.get("Retry-After") or "5"
                try:
                    delay = float(retry)
                except ValueError:
                    delay = 5.0
                reason = "площадка ограничила частоту запросов"
                self._sleep_capped(max(1.0, min(delay, 30.0)))
                continue
            if status >= 500:
                reason = f"площадка ответила {status}"
                self._sleep_capped(min(30.0, 3.0 * attempt))
                continue
            if status == 403:
                # Площадка отбивает часть попыток этим кодом, когда
                # запросы идут слишком часто. Пауза и повтор обычно
                # проходят: токен сессии остаётся прежним.
                reason = "площадка отказала в скачивании (код 403)"
                if attempt < FORBIDDEN_ATTEMPTS:
                    self._sleep_capped(30.0)
                    continue
                raise errors.TarsError(
                    "Площадка не отдала архив документов (код 403). "
                    "Попробуйте позже или скачайте архив на компьютере.",
                    step="РосТендер",
                )
            if status >= 400:
                raise errors.TarsError(
                    f"Площадка не отдала архив документов (код {status}). "
                    "Попробуйте позже или скачайте архив на компьютере.",
                    step="РосТендер",
                )
            if _truncated(response):
                reason = "файл пришёл неполным"
                self._sleep_capped(min(20.0, 2.0 * attempt))
                continue
            try:
                data = self._spool_archive(response)
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
            if data is None:
                # Поток оборвался раньше обещанного размера: причина
                # устранимая, качаем заново.
                reason = "файл пришёл неполным"
                self._sleep_capped(min(20.0, 2.0 * attempt))
                continue
            return data
        raise errors.TarsError(
            f"Архив документов не докачивается: {reason}. Проверьте интернет "
            "и нажмите «Повторить». Если не поможет — скачайте архив на "
            "компьютере и пришлите файлы по одному.",
            step="РосТендер",
        )

    def _spool_archive(self, response: Any) -> bytes | None:
        """Кладёт архив на диск и читает его: размер решает только диск.

        Свободное место проверяем до чтения потока, потом следим за ним на
        каждом блоке: диск может кончиться и без объявленного размера.
        Нехватка места называется точными числами: сколько архив занимает,
        сколько свободно и что сделать. None — поток оборвался короче
        обещанного размера: это повод скачать заново.
        """
        folder = config.DATA_DIR / "downloads"
        folder.mkdir(parents=True, exist_ok=True)
        headers = getattr(response, "headers", {}) or {}
        declared = str(headers.get("Content-Length") or "").strip()
        declared_bytes = int(declared) if declared.isdigit() else 0
        free = _free_disk(folder)
        if declared_bytes and declared_bytes + ARCHIVE_DISK_MARGIN > free:
            raise errors.TarsError(
                "Архив документов занимает "
                f"{_disk_mb(declared_bytes)} МБ, а на диске {_disk_mb(free)} МБ "
                f"свободно (нужно ещё {_disk_mb(ARCHIVE_DISK_MARGIN)} МБ на "
                "распаковку). Освободите место на диске или скачайте архив "
                f"на компьютере и пришлите файлы из папки «{ARCHIVE_DOC_PATH}» "
                "по одному.",
                step="РосТендер",
            )
        if free <= ARCHIVE_DISK_MARGIN:
            raise errors.TarsError(
                f"На диске {_disk_mb(free)} МБ свободно, этого мало на архив "
                f"даже без объявленного размера. Освободите место или "
                "скачайте архив на компьютере и пришлите файлы по одному.",
                step="РосТендер",
            )
        stream = getattr(response, "iter_bytes", None)
        target = folder / "архив_документов.zip"
        written = 0
        try:
            with open(target, "wb") as handle:
                if callable(stream):
                    for block in stream():
                        if not block:
                            continue
                        written += len(block)
                        if written + ARCHIVE_DISK_MARGIN > _free_disk(folder):
                            raise errors.TarsError(
                                "Архив перестал помещаться на диск: записи "
                                f"{_disk_mb(written)} МБ, свободно "
                                f"{_disk_mb(_free_disk(folder))} МБ. "
                                "Освободите место или скачайте архив на "
                                "компьютере и пришлите файлы по одному.",
                                step="РосТендер",
                            )
                        handle.write(block)
                else:
                    # Ответ без потока (тесты и обращения без httpx): берём тело.
                    body = getattr(response, "content", b"") or b""
                    written = len(body)
                    if written + ARCHIVE_DISK_MARGIN > _free_disk(folder):
                        raise errors.TarsError(
                            f"Архив {_disk_mb(written)} МБ не влезает на диск: "
                            f"свободно {_disk_mb(_free_disk(folder))} МБ. "
                            "Освободите место или скачайте архив на компьютере "
                            "и пришлите файлы по одному.",
                            step="РосТендер",
                        )
                    handle.write(body)
        except errors.TarsError:
            target.unlink(missing_ok=True)
            raise
        except OSError as exc:
            target.unlink(missing_ok=True)
            errors.log_error(exc, "архив документов на диск")
            raise errors.TarsError(
                "Архив документов не записался на диск. Освободите место или "
                "скачайте архив на компьютере и пришлите файлы по одному.",
                step="РосТендер",
            ) from exc
        data = target.read_bytes()
        target.unlink(missing_ok=True)
        # Архив лежал на диске под контролем места, дальше его читает
        # распаковщик: байты нужны и для zip, и для py7zr.
        if declared_bytes and written < declared_bytes:
            return None
        return data

    def _download_archive(self, number: str) -> tuple[bytes, dict[str, Any]]:
        """Качает архив закупки. Площадка отбивает часть попыток кодом 403,
        поэтому программа берёт свежую карточку (новый адрес архива) и
        повторяет попытку с паузой, а не сдаётся после первого отказа."""
        reason = "площадка не ответила"
        for attempt in range(1, DOCS_ARCHIVE_TRIES + 1):
            self._check_download_deadline()
            card = self.tender(number, fresh=attempt > 1)
            archive = card.get("archive") or ""
            if not archive:
                raise errors.TarsError(
                    f"У закупки №{number} нет архива документов для скачивания.",
                    step="РосТендер",
                )
            try:
                return self._fetch_archive(archive), card
            except errors.TarsError as exc:
                self._check_download_deadline()
                reason = exc.message
                errors.log_error(exc, f"архив закупки {number}, попытка {attempt}")
                if attempt < DOCS_ARCHIVE_TRIES:
                    self._sleep_capped(min(60.0, 20.0 * attempt))
        raise errors.TarsError(
            f"Архив документов закупки №{number} скачать не удалось: {reason}. "
            "Попробуйте позже или скачайте архив на компьютере и пришлите "
            "файлы по одному.",
            step="РосТендер",
        )

    def download_docs(self, number: str) -> dict[str, Any]:
        """Качает архив закупки и раскладывает документы в базу знаний.

        Одно скачивание в ходе ограничено DOWNLOAD_DEADLINE_SECONDS:
        повтор после битого архива делит тот же срок с первым."""
        previous = getattr(self._download_local, "deadline", None)
        self._download_local.deadline = (
            time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
        )
        try:
            data, card = self._download_archive(number)
            try:
                added, failed, result = knowledge.add_tender_files(
                    number, card.get("title") or "", data
                )
            except errors.TarsError as exc:
                if getattr(exc, "reason", "") == "password":
                    # Пароль к архиву закупки РосТендер присылает письмом:
                    # берём его из последних писем входящих и пробуем снова.
                    password = self._archive_password(number)
                    if not password:
                        raise
                    added, failed, result = knowledge.add_tender_files(
                        number, card.get("title") or "", data, password=password
                    )
                    return {"number": number, "title": card.get("title") or "",
                            "count": result["count"], "added": added,
                            "failed": failed, "skipped": result["skipped"],
                            "folder": result["folder"], "card": card,
                            "password_from_mail": True,
                            "reasons": result.get("reasons") or {}}
                if getattr(exc, "reason", "") != "corrupt":
                    # Пароль и другие причины программа не устраняет: объясняет.
                    raise
                # Битые записи выглядят и как недокачка. Пробуем свежим
                # скачиванием ещё раз, и только потом объявляем архив битым.
                errors.log_error(exc, f"архив закупки {number}")
                data, card = self._download_archive(number)
                added, failed, result = knowledge.add_tender_files(
                    number, card.get("title") or "", data
                )
            return {"number": number, "title": card.get("title") or "",
                    "count": result["count"], "added": added, "failed": failed,
                    "skipped": result["skipped"], "folder": result["folder"],
                    "card": card}
        finally:
            self._download_local.deadline = previous

    @staticmethod
    def _archive_password(number: str) -> str:
        """Пароль к архиву закупки из писем: почту читаем, ничего не шлём."""
        from . import mail

        try:
            return mail.find_archive_password(f"архив закупки {number}", number)
        except Exception as exc:  # noqa: BLE001 - почта может быть не подключена
            errors.log_error(exc, f"поиск пароля к архиву закупки {number}")
            return ""


CLIENT = RostenderClient()
