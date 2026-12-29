"""Поиск DuckDuckGo без ключей: разбор выдачи html и lite."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import errors

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DDG_HTML = "https://html.duckduckgo.com/html/"
DDG_LITE = "https://lite.duckduckgo.com/lite/"
BING_HTML = "https://www.bing.com/search"
URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
BING_BLOCK = re.compile(r'<li class="b_algo[^"]*"[^>]*>.*?</li>', re.S)
BING_LINK = re.compile(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
TAG_RE = re.compile(r"<[^>]+>")
BING_U = re.compile(r"[?&]u=a1([^&]+)")
BASE64URL = re.compile(r"^[A-Za-z0-9_\-]+$")


class _DDGParser(HTMLParser):
    """Разбирает выдачи DuckDuckGo: html и lite."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict[str, Any]] = []
        self._link: dict[str, Any] | None = None
        self._snippet: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Any]]) -> None:
        classes = " ".join(str(value) for key, value in attrs if key == "class")
        href = ""
        for key, value in attrs:
            if key == "href":
                href = str(value or "")
        if tag == "a" and ("result__a" in classes or "result-link" in classes):
            self._link = {"href": href, "title": "", "url": _clean_url(href)}
        elif tag == "a" and ("result__snippet" in classes):
            self._snippet = {"url": _clean_url(href), "text": ""}
        elif tag == "td" and "result-snippet" in classes:
            self._snippet = {"url": "", "text": ""}

    def handle_data(self, data: str) -> None:
        if self._link is not None:
            self._link["title"] += data
        if self._snippet is not None:
            self._snippet["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._link is not None:
            if self._link["url"]:
                title = " ".join(self._link["title"].split())
                if title:
                    self.items.append(self._link)
            self._link = None
        if self._snippet is not None and tag in ("a", "td"):
            text = " ".join(self._snippet["text"].split())
            if text:
                for item in reversed(self.items):
                    if item.get("snippet"):
                        break
                    item["snippet"] = text
                    break
            self._snippet = None


def _clean_url(href: str) -> str:
    """Достаёт настоящую ссылку из переходной ссылки DuckDuckGo."""
    raw = (href or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    target = parse_qs(parsed.query).get("uddg")
    if target:
        return unquote(target[0])
    if parsed.scheme in ("http", "https") and "duckduckgo.com" not in parsed.netloc:
        return raw
    return ""


def _search_ddg(query: str, count: int) -> list[dict[str, Any]]:
    import httpx

    headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
    last: Exception | None = None
    for url in (DDG_HTML, DDG_LITE):
        try:
            with httpx.Client(timeout=25.0, follow_redirects=True) as client:
                response = client.get(url, params={"q": query}, headers=headers)
            if response.status_code >= 400:
                continue
            parser = _DDGParser()
            parser.feed(response.text)
            items = []
            for item in parser.items:
                if any(item["url"] == known["url"] for known in items):
                    continue
                item["snippet"] = item.get("snippet") or ""
                items.append(item)
                if len(items) >= count:
                    break
            if items:
                return items
        except httpx.HTTPError as exc:
            last = exc
    if last is not None:
        errors.log_error(last, "веб-поиск")
    return []


def _bing_url(href: str) -> str:
    """Достаёт настоящую ссылку из переходной ссылки Bing."""
    from html import unescape

    found = BING_U.search(unescape(href or ""))
    if not found:
        return ""
    encoded = found.group(1)
    if not BASE64URL.match(encoded):
        return ""
    padded = encoded.replace("_", "/").replace("-", "+")
    padded += "=" * (-len(padded) % 4)
    import base64
    try:
        decoded = base64.b64decode(padded).decode("utf-8", "replace")
    except Exception:
        return ""
    return decoded if decoded.startswith("http") else ""


def _search_bing(query: str, count: int) -> list[dict[str, Any]]:
    """Бесплатный поиск через Bing: отдаёт ссылки, когда DuckDuckGo показывает проверку."""
    import base64  # noqa: F401 - используется в _bing_url
    import httpx

    headers = {"User-Agent": USER_AGENT, "Accept": "text/html",
               "Accept-Language": "ru-RU,ru;q=0.9"}
    try:
        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            response = client.get(BING_HTML, params={"q": query}, headers=headers)
        if response.status_code >= 400:
            return []
    except httpx.HTTPError as exc:
        errors.log_error(exc, "веб-поиск Bing")
        return []
    items: list[dict[str, Any]] = []
    for block in BING_BLOCK.findall(response.text):
        url = ""
        title = ""
        for link in BING_LINK.finditer(block):
            decoded = _bing_url(link.group(1))
            if not decoded:
                continue
            clean_title = " ".join(TAG_RE.sub("", link.group(2)).split())
            if clean_title:
                url = decoded
                title = clean_title
                break
        if not url or not title:
            continue
        snippet_match = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snippet = " ".join(TAG_RE.sub("", snippet_match.group(1)).split()) if snippet_match else ""
        if any(item["url"] == url for item in items):
            continue
        items.append({"href": url, "title": title, "url": url, "snippet": snippet})
        if len(items) >= count:
            break
    return items