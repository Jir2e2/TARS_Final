"""????????? ???????? ????? 3: ??????, ??????????? ? ?????."""

from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import artifacts, fonts, tools  # noqa: E402
from tars.builders import docgen, zip_builder  # noqa: E402
from stage3_docs import FAILURES, check, make_stamp, prepare  # noqa: E402


def test_zip() -> None:
    temp = prepare()
    print("== Архивы: упаковка, распаковка, защита")
    folder = artifacts.ensure_dirs()
    first = folder / "первый.txt"
    first.write_text("первый", encoding="utf-8")
    second = folder / "второй.txt"
    second.write_text("второй", encoding="utf-8")
    archive = folder / "пакет.zip"
    zip_builder.pack([first, second], archive)
    check(archive.exists() and zipfile.is_zipfile(archive), "набор файлов упакован")

    target = temp / "распаковка"
    result = zip_builder.extract(archive.read_bytes(), target)
    check(result["count"] == 2, "два файла распакованы")

    many = temp / "много.zip"
    with zipfile.ZipFile(many, "w") as handle:
        for index in range(60):
            handle.writestr(f"документ_{index}.txt", f"текст {index}")
    result = zip_builder.extract(many.read_bytes(), temp / "много_папка")
    check(result["count"] == 60, "архив с 60 файлами распакован полностью")

    evil = temp / "зло.zip"
    with zipfile.ZipFile(evil, "w") as handle:
        handle.writestr("../../../Windows/system.ini", "вред")
        handle.writestr("хороший.txt", "норм")
    result = zip_builder.extract(evil.read_bytes(), temp / "зло_папка")
    check(result["count"] == 1 and len(result["skipped"]) == 1,
          "опасный путь пропущен, остальные файлы распакованы")
    root = (temp / "зло_папка").resolve()
    inside = all(Path(p).resolve().is_relative_to(root)
                 for p in result["files"])
    check(inside, "вне папки ничего не записано")

    bomb = temp / "бомба.zip"
    payload = b"\0" * (60 * 1024 * 1024)
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
        handle.writestr("бомба.bin", payload)
    try:
        zip_builder.extract(bomb.read_bytes(), temp / "бомба_папка")
        check(False, "архив-бомба отклонена")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("сжат" in str(exc), "архив-бомба отклонена с текстом")

    broken = temp / "битый.zip"
    with zipfile.ZipFile(many) as handle:
        members = handle.infolist()
    target_entry = members[5]
    raw = bytearray(many.read_bytes())
    start = target_entry.header_offset + 30 + len(
        target_entry.filename.encode("utf-8")
    )
    size = max(1, target_entry.file_size - 1)
    for offset in range(start, start + size):
        raw[offset] = 0x41
    broken.write_bytes(bytes(raw))
    result = zip_builder.extract(broken.read_bytes(), temp / "битая_папка")
    check(result["count"] == 59 and len(result["skipped"]) == 1,
          "битый файл пропущен с сообщением")

    with_header = temp / "с_именем.zip"
    with_header.write_bytes((b"PK\x05\x06" + b"\0" * 18))
    try:
        zip_builder.extract(with_header.read_bytes(), temp / "пустая_папка")
        check(True, "пустой архив обработан")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("не похож" in str(exc) or "повреждён" in str(exc),
              "не архив отклонён с текстом")


def test_tools_and_artifacts() -> None:
    print("== Инструменты агента и файлы")
    names = {tool.name: tool for tool in tools.REGISTRY.list()}
    expected = {"doc_create", "doc_build_from_text", "chart_create", "image_generate",
                "zip_extract", "zip_pack"}
    check(expected <= set(names), "все инструменты этапа 3 в реестре")
    check(all(not names[name].read_only for name in expected if name in names),
          "пишущие инструменты помечены как запись")
    denied = tools.REGISTRY.execute("doc_create", {}, mode="advise")
    check(denied.status == "denied", "режим «Советуй» не пускает запись")
    wrong = tools.REGISTRY.execute("doc_create", {"schema": {"title": "Нет",
                                  "elements": [{"type": "стикер", "text": "х"}]}})
    check(wrong.status == "error" and "элемент" in wrong.output,
          "ошибка схемы приходит понятным текстом")
    chart = tools.REGISTRY.execute(
        "chart_create", {"chart": {"kind": "pie", "labels": ["А", "Б"], "values": [1, 2]}}
    )
    check(chart.status == "ok" and "Диаграмма" in chart.output, "инструмент chart_create работает")

    item = artifacts.list_items()[0]
    data, name, mime = artifacts.read(item["id"])
    check(data and name and mime, "файл читается по номеру")
    preview, kind = artifacts.preview(item["id"])
    check(preview.startswith(b"\x89PNG"), "превью первой страницы — PNG")
    pdf = docgen.build({"title": "Отчёт для превью", "format": "pdf",
                        "elements": [{"type": "paragraph", "text": "Текст отчёта."}]})
    image, kind = artifacts.preview(pdf["id"])
    check(image.startswith(b"\x89PNG") and kind == "image/png",
          "превью PDF отдаётся картинкой")
    state = fonts.state()
    check(state["ready"], "шрифты с кириллицей на месте")


def test_agent_tools(temp: Path) -> None:
    print("== Инструменты агента: документ по просьбе и картинка")
    from tars import imagegen, providers, stamps

    stamp = make_stamp(temp)
    stamps.save("печать", stamp.name, stamp.read_bytes())

    answer = (
        '{"title": "Письмо контрагенту", "format": "docx", '
        '"elements": [{"type": "paragraph", "text": "Прошу прислать счёт.", '
        '"align": "по ширине"}]}'
    )
    real_chat = providers.chat
    real_active = providers.active_provider

    def fake_chat(provider, model, messages, tools=None, **kwargs):
        del provider, model, messages, tools, kwargs
        return providers.ChatResult(text=answer, model="stub")

    def fake_active():
        return {"id": 1, "base_url": "https://routerai.ru", "api_key_secret": ""}

    providers.chat = fake_chat
    providers.active_provider = fake_active
    try:
        result = tools.REGISTRY.execute(
            "doc_build_from_text", {"query": "письмо контрагенту про счёт"}
        )
        check(result.status == "ok" and "Скачать" in result.output,
              "документ по просьбе словами собирается")
    finally:
        providers.chat = real_chat
        providers.active_provider = real_active

    real_request = imagegen._request

    def fake_request(provider, model, prompt):
        del provider, model, prompt
        return {
            "choices": [{"message": {"images": [
                {"type": "image", "image_url": {"url":
                 "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
                 "AAAADUlEQVR4nGNgYGBgAAAABQABh6EF1QAAAABJRU5ErkJggg=="}}]}}]
        }

    imagegen._request = fake_request
    providers.active_provider = fake_active
    try:
        picture = tools.REGISTRY.execute("image_generate", {"prompt": "щит"})
        check(picture.status == "ok" and "Скачать" in picture.output,
              "картинка по описанию рисуется инструментом")
    finally:
        imagegen._request = real_request
        providers.active_provider = real_active

    check(len(artifacts.list_items()) >= 3, "все файлы появились в списке")
    for fmt in ("pdf", "docx"):
        item = docgen.build(
            {
                "title": "Отчёт для превью",
                "format": fmt,
                "elements": [{"type": "paragraph", "text": "Текст отчёта."}],
            }
        )
        data, kind = artifacts.preview(item["id"])
        check(data.startswith(b"\x89PNG") and kind == "image/png",
              f"превью {item['kind']} отдаётся картинкой")


def test_names_and_nested() -> None:
    print("== Архивы закупок: имена с двоеточием и архив внутри архива")
    temp = prepare()
    outer = temp / "документы.zip"
    with zipfile.ZipFile(outer, "w") as handle:
        handle.writestr("Техническое задание.pdf", "проект контракта")
        handle.writestr("Печатная форма: Запрос цен (ред. 1).doc", "заявка")
        handle.writestr("Приложение: смета.xlsx", "ведомость")
    result = zip_builder.extract(outer.read_bytes(), temp / "kb" / "tender_1")
    check(result["count"] == 3 and not result["skipped"],
          "двоеточие в имени файла не теряет файлы")
    root = (temp / "kb" / "tender_1").resolve()
    inside = all(Path(p).resolve().is_relative_to(root) for p in result["files"])
    check(inside, "файлы с двоеточием легли внутрь папки")

    nested = temp / "с_вложением.zip"
    inner = temp / "часть.zip"
    with zipfile.ZipFile(inner, "w") as handle:
        handle.writestr("Проект договора.pdf", "условия поставки")
    with zipfile.ZipFile(nested, "w") as handle:
        handle.writestr("Извещение.pdf", "извещение о закупке")
        handle.write(inner, arcname="документы_часть_1.zip")
    folder = temp / "kb" / "tender_2"
    result = zip_builder.extract(nested.read_bytes(), folder, "с_вложением.zip")
    from tars.knowledge import _expand_archives

    inner_files, _blocked = _expand_archives(result["files"], folder)
    files = sorted(set(result["files"]) | set(inner_files))
    check(any("Проект договора" in Path(p).name for p in files),
          "документы из вложенного архива прочитаны")
    check(any("Извещение" in Path(p).name for p in files),
          "документы внешнего архива на месте")


def test_unreadable_archives() -> None:
    print("== Архивы, которые не читаются: пароль и битые записи")
    import struct
    import uuid

    temp = prepare()

    def make(path: Path, names: list[str]) -> None:
        """Текст не повторяется: иначе архив попадает под защиту от бомб."""
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as handle:
            for index, name in enumerate(names):
                body = " ".join(str(uuid.uuid4()) for _ in range(200))
                handle.writestr(name, body)

    locked = temp / "с_паролем.zip"
    make(locked, ["Приложение 5.docx", "ТЗ.pdf"])
    raw = bytearray(locked.read_bytes())
    end = raw.rfind(b"PK\x05\x06")
    offset = struct.unpack("<I", raw[end + 16:end + 20])[0]
    position = offset
    while raw[position:position + 4] == b"PK\x01\x02":
        raw[position + 8] |= 0x01
        extra = struct.unpack("<H", raw[position + 30:position + 32])[0]
        comment = struct.unpack("<H", raw[position + 32:position + 34])[0]
        name_len = struct.unpack("<H", raw[position + 28:position + 30])[0]
        position += 46 + name_len + extra + comment
    locked.write_bytes(bytes(raw))
    try:
        zip_builder.extract(locked.read_bytes(), temp / "locked_out")
        check(False, "архив с паролем отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("парол" in str(exc) and "WinRAR" in str(exc),
              "архив с паролем объяснён по-русски")

    broken = temp / "битые_записи.zip"
    make(broken, [f"Приложение {index}.docx" for index in range(6)])
    raw = bytearray(broken.read_bytes())
    with zipfile.ZipFile(broken) as handle:
        for item in handle.infolist():
            start = item.header_offset + 30 + len(item.filename.encode("utf-8"))
            for offset in range(start, start + 8):
                raw[offset] ^= 0xFF
    broken.write_bytes(bytes(raw))
    try:
        zip_builder.extract(broken.read_bytes(), temp / "broken_out")
        check(False, "архив с битыми записями отклонён")
    except Exception as exc:  # noqa: BLE001 - ожидаемая ошибка
        check("не читается" in str(exc) and "6" in str(exc),
              "архив с битыми записями назвал причину")

    empty = temp / "пустой.zip"
    with zipfile.ZipFile(empty, "w"):
        pass
    result = zip_builder.extract(empty.read_bytes(), temp / "empty_out")
    check(result["count"] == 0, "пустой архив обработан без ошибки")


def main() -> int:
    temp = prepare()
    test_zip()
    test_names_and_nested()
    test_unreadable_archives()
    test_tools_and_artifacts()
    test_agent_tools(temp)

    print(f"\n???????? ?????????: {len(FAILURES)}")
    for item in FAILURES:
        print(f" - {item}")
    print("???? 3: ?????? " + ("????????" if not FAILURES else "?????????"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
