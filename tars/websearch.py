"""Веб-поиск без ключей: модель с интернетом, затем DuckDuckGo. Чтение страниц."""
from __future__ import annotations

from typing import Any


_httpx_module = None


class _LazyHttpx:
    """Держит имя httpx доступным: модуль грузится при первом обращении.

Это экономит память на старте, а проверки этапа 4 по-прежнему подменяют
websearch.httpx.Client.
    """

    def __getattr__(self, name):
        global _httpx_module
        if _httpx_module is None:
            import httpx as _httpx

            _httpx_module = _httpx
        return getattr(_httpx_module, name)

    def __setattr__(self, name, value):
        global _httpx_module
        if _httpx_module is None:
            import httpx as _httpx

            _httpx_module = _httpx
        setattr(_httpx_module, name, value)


httpx = _LazyHttpx()

from . import db, errors, providers  # noqa: E402
from .web_ddg import URL_RE, _DDGParser, _search_bing, _search_ddg  # noqa: E402
from .web_fetch import clean_html, fetch_page, fetch_pages, fetch_text  # noqa: E402


def _search_free(query: str, count: int) -> list[dict[str, Any]]:
    """Бесплатный поиск без ключей: Bing, затем DuckDuckGo."""
    items = _search_bing(query, count)
    if items:
        return items
    return _search_ddg(query, count)


def _settings_mode() -> str:
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'web_search_mode'")
    value = str((row or {}).get("value") or "auto").strip().lower()
    return value if value in ("auto", "model", "ddg") else "auto"


def pick_web_model() -> str:
    """Модель с поиском в интернете: сначала sonar и подобные, иначе текущая."""
    row = db.fetch_one("SELECT value FROM settings WHERE key = 'web_search_model'")
    saved = str((row or {}).get("value") or "").strip()
    if saved:
        return saved
    rows = db.fetch_all(
        "SELECT model_id FROM models WHERE (lower(model_id) LIKE '%sonar%' "
        "OR lower(model_id) LIKE '%:online%' "
        "OR lower(description) LIKE '%web search%') "
        "AND lower(model_id) NOT LIKE '%embed%' "
        "AND lower(model_id) NOT LIKE '%rerank%' "
        "AND lower(model_id) NOT LIKE '%image%' "
        "AND lower(model_id) NOT LIKE '%tts%' "
        "AND lower(model_id) NOT LIKE '%whisper%' "
        "ORDER BY CASE WHEN lower(model_id) LIKE '%sonar-pro-search%' THEN 0 "
        "WHEN lower(model_id) LIKE '%sonar-pro%' THEN 1 ELSE 2 END, "
        "cached_at DESC LIMIT 1"
    )
    if rows:
        return str(rows[0].get("model_id") or "")
    return providers.current_model_id()


def model_with_web() -> bool:
    """Есть ли у выбранной для поиска модели провайдера доступ в интернет."""
    model = pick_web_model()
    if not model:
        return False
    try:
        rows = db.fetch_all(
            "SELECT * FROM models WHERE model_id = ? ORDER BY cached_at DESC LIMIT 1",
            (model,),
        )
    except Exception:  # noqa: BLE001 - кэша моделей может не быть
        rows = []
    text = f"{model} " + " ".join(
        str(rows[0].get(key) or "") for key in ("description", "input_modalities")
        if rows) if rows else model.lower() + " "
    marks = ("web", "internet", "онлайн", "search", "поиск", "sonar", "online")
    if any(mark in text.lower() for mark in marks):
        return True
    current = providers.current_model_id()
    return bool(current) and current != model


def _search_via_model(query: str, count: int) -> list[dict[str, Any]]:
    """Спрашивает модель с доступом в интернет: она возвращает ссылки."""
    provider = providers.active_provider()
    if provider is None:
        return []
    model = pick_web_model() or providers.current_model_id()
    prompt = (
        f"Найди в интернете: {query}. Верни до {count} ссылок. "
        "Каждый результат с новой строки: заголовок, затем ссылка."
    )
    result = providers.chat(provider, model,
                            [{"role": "user", "content": prompt}])
    items = []
    for line in result.text.splitlines():
        line = line.strip()
        if not line:
            continue
        found = URL_RE.search(line)
        if not found:
            continue
        title = line[:found.start()].strip(" -–—:.")
        items.append({"title": title or found.group(0)[:80],
                      "url": found.group(0).rstrip(".,"), "snippet": ""})
        if len(items) >= count:
            break
    return items


def search(query: str, count: int = 5) -> dict[str, Any]:
    """Ищет в интернете: сначала модель с доступом, затем бесплатный резерв."""
    query = (query or "").strip()
    if not query:
        raise errors.TarsError("Напишите, что искать.", step="веб-поиск")
    count = max(1, min(int(count or 5), 10))
    mode = _settings_mode()
    if mode != "ddg" and model_with_web():
        try:
            items = _search_via_model(query, count)
            if items:
                return {"source": "модель", "query": query, "results": items}
        except errors.TarsError as exc:
            errors.log_error(exc, "веб-поиск через модель")
    items = _search_free(query, count)
    if not items:
        raise errors.TarsError(
            "Поиск ничего не нашёл. Проверьте связь и повторите.", step="веб-поиск"
        )
    source = "DuckDuckGo" if "duckduckgo" in str(items[0].get("url", ""))[:60] else "Bing"
    return {"source": source, "query": query, "results": items}


def search_text(query: str, count: int = 5) -> str:
    return results_text(search(query, count))


def results_text(data: dict[str, Any]) -> str:
    """Текст выдачи поиска для чата и маршрута."""
    lines = [f"Результаты поиска «{data.get('query') or ''}» "
             f"(источник: {data.get('source')}): {len(data.get('results') or [])}"]
    for item in data.get("results") or []:
        lines.append(f"• {item['title']}\n  {item['url']}\n  {item['snippet']}")
    return "\n".join(lines)


def tool_search(args: dict[str, Any]) -> str:
    args = args or {}
    data = search(str(args.get("query") or ""), int(args.get("count") or 5))
    return results_text(data)


def tool_fetch(args: dict[str, Any]) -> str:
    args = args or {}
    return fetch_text(str(args.get("url") or ""))


TOOLS = (
    {
        "name": "web_search",
        "description": ("Ищет информацию в интернете без ключей. Сначала пробует "
                        "модель с доступом в интернет, затем бесплатный поиск "
                        "DuckDuckGo."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Что искать"},
                "count": {"type": "integer", "description": "Сколько результатов"},
            },
            "required": ["query"],
        },
        "handler": tool_search,
        "dangerous": False,
        "read_only": True,
    },
    {
        "name": "web_fetch",
        "description": ("Читает страницу или документ по ссылке и возвращает текст "
                        "без рекламы и меню. Ссылку на техническое задание можно "
                        "вставить прямо в чат."),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Ссылка на страницу или файл"},
            },
            "required": ["url"],
        },
        "handler": tool_fetch,
        "dangerous": False,
        "read_only": True,
    },
)