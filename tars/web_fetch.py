"""Чтение страниц и документов по ссылке: текст без рекламы и меню."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import config, errors, knowledge
from .web_ddg import USER_AGENT

MAX_PAGE_CHARS = 20000


class _TextExtractor(HTMLParser):
    """Оставляет текст страницы: реклама, меню и скрипты выбрасываются."""

    SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside", "form",
                 "iframe", "svg", "noscript", "button", "select"}
    SKIP_MARKS = ("ad", "banner", "menu", "nav", "cookie", "popup", "sidebar",
                  "comment", "share", "promo")
    VOID = {"br", "img", "hr", "meta", "link", "input", "source", "area", "base",
            "col", "embed", "param", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.parts: list[str] = []
        self._stack: list[tuple[str, bool]] = []
        self._skip_depth = 0
        self._in_title = False

    def _mark_skip(self, tag: str, attrs: list[tuple[str, Any]]) -> bool:
        if tag in self.SKIP_TAGS:
            return True
        for key, value in attrs:
            if key in ("class", "id") and any(
                    mark in str(value or "").lower() for mark in self.SKIP_MARKS):
                return True
        return False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Any]]) -> None:
        self._open(tag, attrs, False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Any]]) -> None:
        self._open(tag, attrs, True)

    def _open(self, tag: str, attrs: list[tuple[str, Any]], alone: bool) -> None:
        if tag == "title":
            self._in_title = True
            return
        skip = self._skip_depth > 0 or self._mark_skip(tag, attrs)
        if alone or tag in self.VOID:
            return
        self._stack.append((tag, skip))
        if skip:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
            return
        if tag in self.VOID:
            return
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] != tag:
                continue
            for _, skip in self._stack[index:]:
                if skip:
                    self._skip_depth -= 1
            del self._stack[index:]
            return

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self._skip_depth == 0:
            self.parts.append(data)


def clean_html(html: str) -> dict[str, Any]:
    """Очищает страницу от рекламы и меню и возвращает заголовок с текстом."""
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception as exc:  # noqa: BLE001 - сырой HTML не должен ломать чтение
        errors.log_error(exc, "чтение страницы")
    text = "\n".join(" ".join(part.split())
                     for part in parser.parts if part.strip())
    text = re.sub(r"\n{2,}", "\n\n", text).strip()[:MAX_PAGE_CHARS]
    return {"title": " ".join(parser.title.split())[:200], "text": text}


def _document_text(data: bytes, filename: str) -> str:
    """Распознаёт документ по ссылке: PDF, DOCX, XLSX, CSV, TXT."""
    folder = config.DATA_DIR / "kb" / "web"
    folder.mkdir(parents=True, exist_ok=True)
    from . import documents

    path = documents.unique_path(folder, filename)
    path.write_bytes(data)
    return knowledge.extract_text(path)


def fetch_page(url: str) -> dict[str, Any]:
    import httpx
    """Читает страницу или документ по ссылке. Текст возвращается без разметки."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise errors.TarsError(
            "Ссылка должна начинаться с http:// или https://.", step="веб-поиск"
        )
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    import time
    network_errors = (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError,
                      httpx.RemoteProtocolError, httpx.PoolTimeout)
    response = None
    for attempt in (1, 2, 3):
        try:
            with httpx.Client(timeout=40.0, follow_redirects=True) as client:
                response = client.get(url, headers=headers)
            break
        except network_errors as exc:
            if attempt == 3:
                raise errors.TarsError(
                    "Не удалось открыть ссылку за отведённое время. "
                    "Проверьте интернет и нажмите «Повторить».",
                    step="веб-поиск",
                ) from exc
            time.sleep(3.0 * attempt)
        except httpx.HTTPError as exc:
            raise errors.TarsError(
                "Не удалось открыть ссылку. Проверьте интернет и повторите.",
                step="веб-поиск",
            ) from exc
    if response.status_code >= 400:
        raise errors.TarsError(
            f"Сайт ответил отказом ({response.status_code}). Попробуйте другую ссылку.",
            step="веб-поиск",
        )
    content_type = response.headers.get("content-type", "").lower()
    name = Path(urlparse(url).path).name or "страница.html"
    if "html" in content_type:
        cleaned = clean_html(response.text)
        cleaned.update({"url": url, "kind": "страница"})
        return cleaned
    if any(mark in content_type for mark in ("pdf", "word", "excel", "sheet",
                                             "csv", "text", "octet-stream")):
        try:
            text = _document_text(response.content, name)
        except errors.TarsError:
            raise
        except Exception as exc:  # noqa: BLE001
            errors.log_error(exc, "документ по ссылке")
            raise errors.TarsError(
                "Не удалось прочитать документ по ссылке. Попробуйте скачать "
                "файл и открыть его через базу знаний.", step="веб-поиск",
            ) from exc
        return {"url": url, "kind": "документ", "title": name,
                "text": text[:MAX_PAGE_CHARS]}
    cleaned = clean_html(response.text)
    cleaned.update({"url": url, "kind": "страница"})
    return cleaned


def fetch_pages(urls: list[str]) -> list[dict[str, Any]]:
    """Читает несколько ссылок параллельно."""
    items = [str(url) for url in (urls or []) if str(url).strip()][:5]
    if not items:
        raise errors.TarsError("Передайте хотя бы одну ссылку.", step="веб-поиск")
    with ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
        results = list(pool.map(fetch_page, items))
    return results


def fetch_text(url: str) -> str:
    data = fetch_page(url)
    text = (f"{data.get('title') or 'Без названия'} ({data['kind']})\n"
            f"{data['url']}\n\n{data['text']}")
    note = ""
    if data["kind"] == "документ":
        note = "\n\nДокумент распознан. Чтобы сохранить его в базу знаний, скажите об этом."
    return text[:6000] + note