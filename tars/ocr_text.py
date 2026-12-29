"""Распознавание сканов и картинок: текст через Vision-модель."""

from __future__ import annotations

import io
import time
import traceback
from typing import Any

from . import errors, vision

# До 200 страниц за проход: длинные выписки и ЕГРИП читаем целиком,
# а счёт страниц при этом честно попадает в строку «распознано N из M».
OCR_PAGES = 200
# Портция страниц на один запрос к Vision-модели: документ любой длины
# читается частями, предела по числу страниц нет. Страницы уходят JPEG
# (render ниже), поэтому 10 страниц — это пара мегабайт, а не десятки:
# меньше запросов, документ читается быстрее.
OCR_BATCH = 10
OCR_PROMPT = (
    "Перепиши дословно весь текст со страниц документа на изображениях. "
    "Не переводи, не сокращай, не переформулируй, не добавляй пояснений. "
    "Повреждённые или неполные строки перепиши как есть. "
    "Если текста на странице нет, верни пустую строку."
)
MIN_TEXT_CHARS = 100
# Повторов у упавшей порции: сетевые сбои проходят сами, терять страницы
# молча нельзя, но и долбить модель бесконечно тоже.
OCR_RETRIES = 2
# Полное чтение идёт до конца документа порциями по десять страниц.
FULL_BATCH = 10
# Сколько порций подряд может упасть, прежде чем программа остановится:
# одна порция часто падает из-за сети или лимита частоты, поэтому ждём
# пять падений подряд, прежде чем объявить, что модель не отвечает.
FULL_STOP_STREAK = 5
# Порций в одной волне и параллельных запросов к Vision-модели: только
# один запрос за раз. Параллельные волны на больших сканах исчерпывали
# лимит частоты (429) и обрывали чтение на середине документа.
FULL_WAVE = 1
# Общий срок полного чтения одного документа: время тоже ресурс.
FULL_DEADLINE_SECONDS = 3600.0
FULL_NO_MODEL = "нет доступной Vision-модели"
FULL_TIME_STOP = "истёк срок чтения документа"
# Сторона рисунка в пикселях: мельше — оформление (логотип в бланке,
# распорка), а не место документа. Решает и чтение, и просмотр моделью.
DECORATIVE_MIN_SIDE = 100


def render_pdf_pages(data: bytes, limit: int = OCR_PAGES,
                     offset: int = 0) -> list[dict[str, Any]]:
    """Картинки страниц PDF: превью через pypdfium2, как в окне файла."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(io.BytesIO(data))
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(document):
        if index < max(0, int(offset)):
            continue
        # Предел просмотра страниц общий с распознаванием: иначе один вызов
        # показывает втрое меньше страниц, чем читает программа.
        if len(pages) >= max(1, min(int(limit), OCR_PAGES)):
            break
        bitmap = page.render(scale=2)
        image = bitmap.to_pil()
        buffer = io.BytesIO()
        # JPEG вместо PNG: скан страницы в разы легче, а для чтения текста
        # моделью разница глазу не видна. Запрос уходит в разы меньше.
        image.convert("RGB").save(buffer, format="JPEG", quality=82)
        pages.append({"data": buffer.getvalue(), "mime": "image/jpeg"})
    if not pages:
        raise errors.TarsError(
            "В файле не нашлись страницы для распознавания.", step="распознавание"
        )
    return pages


def _page_count(data: bytes) -> int:
    """Число страниц PDF: 0, если файл не открылся."""
    try:
        from pypdf import PdfReader

        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception as exc:  # noqa: BLE001 - счёт страниц не критичен
        errors.log_error(exc, "число страниц PDF")
        return 0


def ocr_pages(pages: list[dict[str, Any]]) -> str:
    """Текст страниц с картинок: одна Vision-модель читает все страницы."""
    if not pages:
        return ""
    try:
        provider, model = vision.pick_vision_model()
    except errors.TarsError as exc:
        # Без модели, которая принимает картинки, распознавать нечем:
        # называем, что искали, вместо общего «модель не ответила».
        raise errors.TarsError(
            f"нет доступной Vision-модели: {exc.message.rstrip('.')}.",
            step="распознавание",
            reason="no_model",
        ) from exc
    try:
        return vision.ask_model(provider, model, OCR_PROMPT, pages)
    except Exception as exc:  # noqa: BLE001 - повод называем точно
        raise errors.TarsError(
            f"модель распознавания не отвечает: {_cause(exc)}",
            step="распознавание",
            reason="model_failed",
        ) from exc


# Запасной признак: сколько символов слоя должно быть на странице, чтобы
# верить слою, когда разбор рисунков не сработал. Решает наличие
# осмысленного рисунка: страница с длинным слоем и настоящим рисунком
# тоже идёт к модели, а страница с текстом и без рисунков не идёт.
PAGE_TEXT_MIN = 300


def ocr_pdf(data: bytes, from_page: int = 0, pages: int = 0) -> str:
    """PDF смешанный: текст после чтения слоя и распознавания сканов.

    from_page и pages читают диапазон страниц по требованию: без них
    документ читается целиком за один проход.
    """
    text, _note = ocr_pdf_with_note(data, from_page=from_page, pages=pages)
    return text


def _page_classes(reader: Any, page_texts: list[str],
                  start: int, end: int) -> list[int]:
    """Какие страницы уходят к модели: нет текста или есть осмысленный рисунок.

    Порог длины текста больше не единственный судья: страница с длинным
    текстовым слоем и настоящим рисунком (схема, график, таблица картинкой)
    тоже идёт модели. Страница с текстом и без рисунков модели не стоит.
    """
    need: list[int] = []
    for index in range(start, end):
        text = (page_texts[index] if index < len(page_texts) else "")
        if len(text.strip()) < PAGE_TEXT_MIN or _meaningful_image(reader, index):
            need.append(index)
    return need


def image_size(image: Any) -> tuple[int, int]:
    """Стороны рисунка страницы в пикселях.

    pypdf отдаёт рисунок объектом с данными и PIL-картинкой, но без полей
    width и height: их берём из картинки, а не придумываем.
    """
    pil = getattr(image, "image", None)
    if pil is not None:
        try:
            width, height = pil.size
            return int(width), int(height)
        except Exception:  # noqa: BLE001 - размер мог не раскрыться
            pass
    data = getattr(image, "data", b"") or b""
    if data:
        try:
            import io as _io

            from PIL import Image

            with Image.open(_io.BytesIO(data)) as opened:
                return int(opened.width), int(opened.height)
        except Exception:  # noqa: BLE001 - рисунок мог быть нечитаемым
            return 0, 0
    return 0, 0


def _meaningful_image(reader: Any, index: int) -> bool:
    """True, если на странице есть рисунок крупнее оформления.

    Логотип в бланке и распорка мельче порога стороны: они не делают
    страницу местом. Сбой разбора рисунков не считается наличием места.
    """
    if reader is None or index < 0:
        return False
    try:
        images = list(reader.pages[index].images)
    except Exception:  # noqa: BLE001 - рисунки страницы могли не раскрыться
        return False
    for image in images:
        width, height = image_size(image)
        if width >= DECORATIVE_MIN_SIDE and height >= DECORATIVE_MIN_SIDE:
            return True
    return False


def ocr_pdf_with_note(data: bytes, from_page: int = 0,
                      pages: int = 0) -> tuple[str, str]:
    """PDF смешанный: текст плюс строка «распознано N страниц из M».

    Документ длиннее одной порции читается до конца в этом же проход:
    порции по FULL_BATCH идут волнами по одной, пока страницы не
    кончатся. Остановка только на ресурсе: модель недоступна, порции подряд
    падают (FULL_STOP_STREAK) или вышел срок FULL_DEADLINE_SECONDS. Причина
    остановки попадает в отчёт строкой «остановка: <причина>».
    from_page и pages читают диапазон по требованию, без них — весь файл.

    Если не распозналась ни одна страница скана и слоя нет — ошибка
    называет точную причину.
    """
    page_texts: list[str] = []
    reader: Any = None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        page_texts = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - слой мог не раскрыться
        errors.log_error(exc, "текстовый слой при распознавании")
    total = len(page_texts) or _page_count(data)
    if total <= 0:
        raise errors.TarsError(
            "PDF не открылся: текст не извлёкся и страницы не сосчитать. "
            "Сохраните файл заново или пришлите текст сообщением.",
            step="распознавание",
        )
    page_texts = (page_texts + [""] * total)[:total]
    start = max(0, int(from_page or 0))
    end = total if not pages else min(total, start + max(1, int(pages)))
    if end <= start:
        raise errors.TarsError(
            f"В файле {total} страниц: с {start + 1} взять нечего. "
            "Назовите страницу от 1.",
            step="распознавание",
        )
    scan_pages = _page_classes(reader, page_texts, start, end)
    if not scan_pages:
        with_text = sum(1 for text in page_texts[start:end] if text.strip())
        shown = "\n".join(page_texts[start:end])
        return shown, ocr_note(total, with_text, [])

    def run_batch(batch: list[int]) -> tuple[list[int], str, str]:
        try:
            pages = []
            for index in batch:
                pages.extend(render_pdf_pages(data, 1, index))
        except errors.TarsError as exc:
            return batch, "", str(exc)
        recognized, cause = _ocr_batch(pages)
        return batch, recognized, cause

    from concurrent.futures import ThreadPoolExecutor

    batches = [
        scan_pages[begin:begin + FULL_BATCH]
        for begin in range(0, len(scan_pages), FULL_BATCH)
    ]
    done: dict[int, tuple[str, str]] = {}
    stop = ""
    streak = 0
    deadline = time.monotonic() + FULL_DEADLINE_SECONDS
    with ThreadPoolExecutor(max_workers=FULL_WAVE) as pool:
        for begin in range(0, len(batches), FULL_WAVE):
            wave = batches[begin:begin + FULL_WAVE]
            left = deadline - time.monotonic()
            if left <= 0:
                stop = FULL_TIME_STOP
                break
            wave_results = list(pool.map(run_batch, wave))
            failed_now = 0
            for batch, recognized, cause in wave_results:
                done[batch[0]] = (recognized, cause)
                if cause.startswith(FULL_NO_MODEL):
                    stop = cause
                elif cause:
                    failed_now += 1
            if stop:
                break
            streak = streak + failed_now if failed_now else 0
            if streak >= FULL_STOP_STREAK:
                stop = ("модель распознавания перестала отвечать: "
                        + _last_cause(wave_results))
                break

    assembled: list[str] = list(page_texts)
    failed: list[str] = []
    causes: list[str] = []
    no_model = ""
    recognized_pages = 0
    batch_failed: set[int] = set()
    for batch in batches:
        first = batch[0]
        if first not in done:
            # Порция не читали: остановка по ресурсу названа строкой ниже.
            span = (
                f"{batch[0] + 1}-{batch[-1] + 1}" if len(batch) > 1
                else f"{batch[0] + 1}"
            )
            batch_failed.update(batch)
            assembled[first] = (
                f"[страницы {span} не прочитаны: чтение остановлено]"
            )
            continue
        recognized, cause = done[first]
        if cause:
            if cause.startswith(FULL_NO_MODEL):
                no_model = cause
                batch_failed.update(batch)
                assembled[first] = f"[страница {first + 1} не распознана: {cause}]"
                continue
            span = (
                f"{batch[0] + 1}-{batch[-1] + 1}" if len(batch) > 1
                else f"{batch[0] + 1}"
            )
            errors.log_error(
                f"распознавание страниц {span}: {cause}", "распознавание"
            )
            failed.append(f"страницы {span} ({cause})")
            causes.append(cause)
            batch_failed.update(batch)
            assembled[first] = (
                f"[страницы {span} не удалось распознать: {cause}]"
            )
        elif recognized:
            recognized_pages += len(batch)
            assembled[first] = recognized
            for index in batch[1:]:
                assembled[index] = ""
    # Страницы с текстовым слоем, которые не ходили к модели: они тоже
    # прочитаны, и в счёт «распознано N из M» входят они too.
    layer_pages = sum(
        1 for index in range(start, end)
        if index not in scan_pages and len(page_texts[index].strip()) >= MIN_TEXT_CHARS
    )
    has_layer = layer_pages > 0
    if not recognized_pages and not has_layer:
        detail = (no_model or (causes[0] if causes else
                               "модель распознавания не ответила ни на одну порцию"))
        raise errors.TarsError(
            f"Скан PDF не распознался: {detail.rstrip('.')}. Проверьте модель в "
            "Настройках или пришлите текст сообщением.",
            step="распознавание",
        )
    broken = [part for part in assembled if part.startswith("[страниц")]
    read_pages = recognized_pages + layer_pages
    text = "\n".join(part for part in assembled if part.strip())
    return text, ocr_note(total, read_pages, broken, stop)


def ocr_note(total: int, recognized: int, broken: list[str] | None = None,
             stop: str = "") -> str:
    """Честный счёт страниц: «распознано N страниц из M».

    Без этой строки модель объявляла документ прочитанным целиком, хотя
    распознавались только первые страницы. stop называет причину остановки:
    строка появляется только когда чтение встало на ресурсе.
    """
    if total <= 0 or recognized >= total:
        return ""
    note = f"распознано {recognized} {_pages_word(recognized)} из {total}"
    reason = str(stop or "").strip().rstrip(".")
    if reason:
        note += f", остановка: {reason}"
    if broken:
        note += f"; без текста страницы: {', '.join(_page_numbers(item) for item in broken)}"
    return note


def _page_numbers(marker: str) -> str:
    """Номера страниц из пометки «[страницы 4-6 не удалось распознать …]»."""
    body = marker.strip("[]")
    head = body.split(" ", 2)
    if len(head) >= 2 and head[1][:1].isdigit():
        return head[1]
    return body[:20]


def _pages_word(number: int) -> str:
    """Согласование числительного со словом «страница» по-русски."""
    if number % 10 == 1 and number % 100 != 11:
        return "страница"
    if number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14):
        return "страницы"
    return "страниц"


def _last_cause(wave_results: list[tuple[list[int], str, str]]) -> str:
    """Причина последней упавшей порции волны: её называем в остановке."""
    for _batch, _recognized, cause in reversed(wave_results):
        if cause:
            return str(cause).rstrip(".")
    return "модель не ответила"


def _ocr_batch(pages: list[dict[str, Any]]) -> tuple[str, str]:
    """Одна порция страниц: один повтор, потом текст с точной причиной.

    Ответ пустой — повод не повторять: модель ответила, что текста на
    страницах нет.
    """
    cause = ""
    for attempt in range(1, OCR_RETRIES + 1):
        try:
            return ocr_pages(pages), ""
        except errors.TarsError as exc:
            cause = exc.message if isinstance(exc, errors.TarsError) else str(exc)
            if exc.reason == "no_model":
                break
            errors.log_error(
                exc, f"распознавание порции страниц, попытка {attempt}"
            )
        except Exception as exc:  # noqa: BLE001 - сетевой сбой порции
            cause = f"модель распознавания не отвечает: {_cause(exc)}"
            errors.log_error(
                exc, f"распознавание порции страниц, попытка {attempt}"
            )
    return "", cause


def ocr_image(data: bytes, mime: str) -> str:
    """Картинка документа: текст через Vision-модель."""
    return ocr_pages([{"data": data, "mime": mime or "image/jpeg"}])


def _cause(exc: BaseException) -> str:
    """Точная причина сбоя: свой текст ошибки или класс с его текстом."""
    if isinstance(exc, errors.TarsError):
        return exc.message
    detail = "".join(
        traceback.format_exception_only(type(exc), exc)
    ).strip()
    return detail or type(exc).__name__