"""Локальные проверки этапа 4: веб-поиск без ключей и письма с вложениями."""

from __future__ import annotations

import sys
from email.parser import BytesParser
from email.policy import default as email_policy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tars import errors, mail, secrets, websearch  # noqa: E402
from stage4_tenders import FAILURES, Resp, check, prepare  # noqa: E402

# main() вызывает prepare(), но pytest собирает test_* без него: изоляция
# базы нужна и там, иначе delete_value бьёт по рабочей базе проекта.
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_db():
    prepare()
    yield


def test_ddg_and_html() -> None:
    print("== Веб: разбор выдачи и очистка страницы")
    html = (
        '<div class="result results_links">'
        '<a class="result__a" href="//duckduckgo.com/l/?uddg='
        'https%3A%2F%2Fexample.org%2Fpage1">Первая ссылка</a>'
        '<a class="result__snippet">Текст сниппета один.</a></div>'
        '<div class="result results_links">'
        '<a class="result__a" href="https://example.org/page2">Вторая ссылка</a>'
        '<a class="result__snippet">Текст сниппета два.</a></div>'
    )
    parser = websearch._DDGParser()
    parser.feed(html)
    check(len(parser.items) == 2, "выдача DuckDuckGo разобрана")
    check(parser.items[0]["url"] == "https://example.org/page1",
          "переходная ссылка раскрыта")
    check(parser.items[1]["title"] == "Вторая ссылка", "заголовок ссылки взят")
    check(parser.items[0]["snippet"] == "Текст сниппета один.",
          "сниппет взят из выдачи")
    page = (
        "<html><head><title>Тестовая страница</title>"
        "<script>var x = 1;</script></head><body>"
        '<nav class="menu">Главная О нас</nav>'
        '<div class="ad-banner">Реклама кабеля</div>'
        '<div id="content"><p>Полезный текст о кабеле.</p>'
        "<p>Второй абзац.</p></div><footer>Контакты</footer></body></html>"
    )
    cleaned = websearch.clean_html(page)
    check(cleaned["title"] == "Тестовая страница", "заголовок страницы взят")
    check("Реклама кабеля" not in cleaned["text"] and "Главная" not in cleaned["text"]
          and "var x" not in cleaned["text"], "реклама, меню и скрипты вырезаны")
    check("Полезный текст о кабеле." in cleaned["text"],
          "осмысленный текст остался")
    real_client = websearch.httpx.Client

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None, **kwargs):
            return Resp(200, payload=None, headers={"content-type": "text/html"},
                        text="<html><body><p>Текст страницы по ссылке.</p>"
                             "</body></html>")

    websearch.httpx.Client = FakeClient
    try:
        fetched = websearch.fetch_page("https://example.org/page")
        check("Текст страницы по ссылке." in fetched["text"],
              "страница прочитана по ссылке")
    finally:
        websearch.httpx.Client = real_client


def test_mail_mime() -> None:
    print("== Почта: сборка письма и предпросмотр без отправки")
    secrets.set_value(mail.EMAIL_SECRET, "ip@example.com")
    secrets.set_value(mail.PASSWORD_SECRET, "app-password")
    payload = mail.build_message(
        "zakaz@example.com", "Разъяснение условий закупки",
        "Прошу прислать документы.",
        attachments=[{"filename": "смета.xlsx", "data": b"xlsx-bytes"}],
    )
    parsed = BytesParser(policy=email_policy).parsebytes(payload)
    check(parsed["Subject"] == "Разъяснение условий закупки",
          "тема письма сохранена")
    parts = list(parsed.iter_attachments())
    check(len(parts) == 1, "вложение одно")
    check(parts[0].get_filename() == "смета.xlsx",
          "русское имя вложения кодируется корректно")
    check(parts[0].get_payload(decode=True) == b"xlsx-bytes",
          "байты вложения не пострадали")
    plain = (parsed.get_body(preferencelist=("plain",))).get_content()
    check("Прошу прислать документы." in plain, "текст письма на месте")
    preview = mail.preview_message("zakaz@example.com", "Тема", "Текст",
                                   attachments=[{"filename": "а.pdf",
                                                 "data": b"1"}])
    check(preview["ready"] and preview["attachments"] == ["а.pdf"],
          "предпросмотр показывает вложения")
    try:
        mail.build_message("", "Тема", "Текст")
        check(False, "письмо без адресата отклонено")
    except errors.TarsError as exc:
        check("адрес получателя" in exc.message, "письмо без адресата отклонено")
    try:
        secrets.delete_value(mail.EMAIL_SECRET)
        secrets.delete_value(mail.PASSWORD_SECRET)
        mail.tool_mail_check({"mode": "connection"})
        check(False, "вход без ключей отклонён")
    except errors.TarsError as exc:
        check("Почта не подключена" in exc.message,
              "вход без ключей отклонён понятным текстом")


def main() -> int:
    prepare()
    test_ddg_and_html()
    test_mail_mime()
    print(f"\nпроверок провалено: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("ЭТАП 4: ПОЧТА И ВЕБ " + ("ПРОЙДЕНЫ" if not FAILURES else "ПРОВАЛЕНЫ"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())