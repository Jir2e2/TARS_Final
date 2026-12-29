"""Глубина размышлений на каждый ход: сначала правила, для неясного — модель.

Каждое сообщение человека проходим двумя ступенями. Сначала правила:
тендеры, закупки, почта, документы, числа, сроки и длинное сообщение сами
говорят, что быстрого ответа не хватит; приветствие, короткий вопрос,
«стоп» и подтверждение говорят, что размышления не нужны. Неясное
сообщение отдаём маленькой модели-классификатору. Любой сбой
классификатора возвращает выбор по правилам: ход не ломается, а причина
выбора доходит до интерфейса строкой «классификатор недоступен».

Точка подключения агента: resolve_turn_depth(chat_depth, user_text).
Глубина «auto» в настройках чата отдаёт выбор программе, «fast» и «deep»
ставит человек, и программа их не трогает.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from . import config, db, errors, providers

FAST = "fast"
DEEP = "deep"
AUTO = "auto"

# Те же значения принимает колонка chats.depth и маршрут анализа.
DEPTH_VALUES = (FAST, DEEP, AUTO)

# Границы неоднозначного сообщения. Короткое решают правила (приветствие,
# подтверждение), длинное — правило длины, а между ними помогает
# классификатор.
VAGUE_MIN = 20
VAGUE_MAX = 400

# Сообщение длиннее этого — работа, быстрый ответ не справится.
LONG_TEXT = 400
# Три разных числа или даты: пересчёт, сверка, разбор цифр.
DEEP_NUMBERS = 3
# Сколько слов причины просим у классификатора.
CLASSIFIER_REASON_WORDS = 8
# Сколько символов сообщения уходит классификатору: дальше текст бесполезен.
CLASSIFIER_TEXT_LIMIT = 2000
# Ответ классификатора — одно слово и одна строка причины.
CLASSIFIER_MAX_TOKENS = 120

# Ключ настройки с моделью-классификатора. Админ меняет его в Настройках.
# По умолчанию берём модель по умолчанию программы: она самая дешёвая в
# каталоге (config.DEFAULT_MODEL), отдельный ключ позволяет поставить
# другую мелкую модель.
CLASSIFIER_MODEL_KEY = "DEPTH_CLASSIFIER_MODEL"
DEFAULT_CLASSIFIER_MODEL = config.DEFAULT_MODEL

CLASSIFIER_SYSTEM = (
    "Ты классификатор. Ответь строго одним словом: fast или deep. "
    "deep — если сообщение про тендеры, закупки, почту, документы, числа, "
    "дедлайны или многошаговую работу. Второй строкой — причина до 8 слов "
    "на русском."
)

# Причина работы: слово-маркер и короткая русская фраза для интерфейса.
# Порядок важен: «проверь почту» должен попасть в почту, а не в «документ».
DEEP_MARKS = (
    ("проверь почту", "работа с почтой"),
    ("отправь письмо", "письмо"),
    ("тендер", "разбор закупки"),
    ("закупк", "разбор закупки"),
    ("извещени", "разбор закупки"),
    ("конкурс", "разбор закупки"),
    ("торги", "разбор закупки"),
    ("заявк", "заявка"),
    ("почт", "работа с почтой"),
    ("писем", "работа с почтой"),
    ("письмо", "работа с почтой"),
    ("документ", "разбор документа"),
    ("дедлайн", "сроки и дедлайн"),
    ("счет", "счёт и расчёт"),
    ("счёт", "счёт и расчёт"),
    ("разбери", "разбор задания"),
    ("проанализируй", "разбор задания"),
    ("сравни", "сравнение"),
    ("пересчитай", "пересчёт чисел"),
)

# Приветствия, болтовня и короткие реакции: фразы длинные, поэтому
# совпадение по подстроке безопасно.
FAST_MARKS = (
    "привет", "здравствуй", "добрый день", "доброе утро", "добрый вечер",
    "доброй ночи", "как дела", "как жизнь", "что нового", "как ты",
    "спасибо", "пожалуйста", "отлично", "хорошо", "понятно", "молодец",
    "круто", "ясно", "забудь", "не надо", "не нужно", "отмена",
)

# Короткие слова-реакции: совпадение только целиком, иначе «нет» находит
# себя в «интернет», а «сток» — в «источник».
FAST_WORDS = (
    "да", "нет", "ага", "ок", "окей", "хай", "ку", "стоп", "стой",
    "хватит", "дальше", "давай", "согласен", "подтверждаю", "конечно",
    "разумеется", "продолжай", "продолжи", "го",
)

# Слова просьбы: сами по себе слабый сигнал, им нужен классификатор,
# но при сбое классификатора они тянут на глубокий разбор.
ASK_MARKS = ("нужно", "надо", "сделай", "помоги", "можешь", "хочу")

TIME_MARK = re.compile(r"\b[0-2]?\d[:.]\d{2}\b")
DATE_MARK = re.compile(
    r"\b\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\b"
    r"|\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа"
    r"|сентября|октября|ноября|декабря)\b"
)
NUMBER_MARK = re.compile(r"\d+")
FAST_WORD_MARK = re.compile(
    r"\b(?:" + "|".join(FAST_WORDS) + r")\b", re.IGNORECASE
)
QUESTION_MARK = "?"


def _clean(text: Any) -> str:
    """Текст сообщения одной строкой: правила считают символы и подстроки."""
    return str(text or "").strip()


def _has_attachments(attachments: Any) -> bool:
    """Вложение в ходу: флаг, список файлов или строка с именем."""
    if attachments is None or attachments is False:
        return False
    if isinstance(attachments, (bool, int, float)):
        return bool(attachments)
    if isinstance(attachments, (list, tuple, set, dict, str)):
        return bool(attachments)
    return bool(attachments)


def _count_marks(text: str) -> set[str]:
    """Числа и даты как отдельные единицы: дата не разбивается на числа.

    «20.10 до 16:00» даёт три единицы: дату и два числа времени.
    """
    dates = {str(item) for item in DATE_MARK.findall(text)}
    rest = NUMBER_MARK.findall(DATE_MARK.sub(" ", text))
    return dates | set(rest)


def _weak_deep(text: str) -> bool:
    """Слабый сигнал работы: без классификатора лучше не отвечать быстро."""
    low = text.lower()
    return (
        len(_count_marks(text)) >= 2
        or len(text) > 150
        or any(mark in low for mark in ASK_MARKS)
    )


def _fast_verdict(text: str) -> tuple[str, str] | None:
    """Быстрый ответ: приветствие, реакция, короткий вопрос."""
    low = text.lower()
    for mark in FAST_MARKS:
        if mark in low:
            return (FAST, "приветствие или короткая реплика")
    if FAST_WORD_MARK.search(low):
        return (FAST, "короткая команда или подтверждение")
    if QUESTION_MARK in text and len(text) < VAGUE_MIN:
        return (FAST, "короткий вопрос")
    return None


def _deep_verdict(text: str) -> tuple[str, str] | None:
    """Глубокий разбор: маркеры работы, срок, числа, длина."""
    low = text.lower()
    for mark, reason in DEEP_MARKS:
        if mark in low:
            return (DEEP, reason)
    if TIME_MARK.search(text) and (DATE_MARK.search(text) or " до " in low):
        return (DEEP, "срок и время")
    if len(_count_marks(text)) >= DEEP_NUMBERS:
        return (DEEP, "много чисел и дат")
    if len(text) > LONG_TEXT:
        return (DEEP, "длинное сообщение")
    return None


def _rule_verdict(
    text: str,
    attachments: Any = None,
    quote_only: bool = False,
) -> tuple[str, str] | None:
    """Ответ правил или None, когда правила молчат.

    quote_only — сообщение это цитата прошлого результата инструмента.
    Ключевое слово в цитате не повод включать размышления, поэтому цитата
    всегда отвечает быстро.
    """
    if quote_only:
        return (FAST, "цитата прошлого результата")
    if not text:
        return (FAST, "пустое сообщение")
    if _has_attachments(attachments):
        return (DEEP, "вложение в сообщении — нужен разбор")
    deep = _deep_verdict(text)
    if deep is not None:
        return deep
    return _fast_verdict(text)


def needs_classifier(
    text: str,
    attachments: Any = None,
    quote_only: bool = False,
) -> bool:
    """Нужен ли классификатор: правила молчат и сообщение не короткое.

    Короткое сообщение без маркеров — это «да», «ок» и подобное, ему
    правила уже ответили. Длинное правило длины тоже решило.
    """
    clean = _clean(text)
    if _rule_verdict(clean, attachments, quote_only) is not None:
        return False
    return VAGUE_MIN <= len(clean) <= VAGUE_MAX


# Имя из задачи: тесты и вызывающий код спрашивают NEEDS_CLASSIFIER(text).
NEEDS_CLASSIFIER = needs_classifier


def classifier_model() -> str:
    """Модель-классификатор: настройка DEPTH_CLASSIFIER_MODEL или модель
    программы по умолчанию."""
    row = db.fetch_one(
        "SELECT value FROM settings WHERE key = ?", (CLASSIFIER_MODEL_KEY,)
    )
    saved = str((row or {}).get("value") or "").strip()
    return saved or DEFAULT_CLASSIFIER_MODEL


def parse_classifier_answer(answer: Any) -> tuple[str, str]:
    """Разбор ответа классификатора: первое слово fast или deep, вторая
    строка — причина. Всё остальное считается сбоем."""
    lines = [line.strip() for line in str(answer or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        raise ValueError("классификатор вернул пустой ответ")
    first = lines[0].lower().lstrip("*`#>_- \t")
    if first.startswith(FAST):
        depth = FAST
    elif first.startswith(DEEP):
        depth = DEEP
    else:
        raise ValueError(
            f"классификатор ответил не словом fast или deep: {lines[0][:40]}"
        )
    reason = lines[1] if len(lines) > 1 else ""
    words = reason.split()
    return depth, " ".join(words[:CLASSIFIER_REASON_WORDS])


def classify_depth_via_model(text: str) -> tuple[str, str]:
    """Спрашивает маленькую модель: fast или deep плюс причина.

    Инструменты не запрашиваем, вывод короткий, температура ноль: решает
    классификатор, а не фантазия модели. Ошибка провайдера, пустой ответ и
    ответ не словом fast/deep — исключение, вызывающий код переходит на
    правила.
    """
    clean = _clean(text)
    if not clean:
        raise ValueError("классификатору передали пустое сообщение")
    provider = providers.active_provider()
    if provider is None:
        raise errors.TarsError(
            "Провайдер модели не настроен. Откройте Настройки.", step="размышления"
        )
    model = classifier_model()
    if not model:
        raise errors.TarsError(
            "Модель-классификатор не выбрана в Настройках.", step="размышления"
        )
    result = providers.chat(
        provider,
        model,
        [
            {"role": "system", "content": CLASSIFIER_SYSTEM},
            {"role": "user", "content": clean[:CLASSIFIER_TEXT_LIMIT]},
        ],
        reasoning_effort="none",
        temperature=0,
        max_tokens=CLASSIFIER_MAX_TOKENS,
    )
    return parse_classifier_answer(result.text)


def _rules_only(text: str) -> tuple[str, str]:
    """Консервативный выбор без классификатора.

    Слабый сигнал работы (числа, просьба, длинный текст) тянет на глубокий
    разбор: пропустить закупку хуже, чем подумать лишние секунды. Слабого
    сигнала нет — отвечаем быстро.
    """
    reason = "классификатор недоступен — выбрано по правилам"
    if _weak_deep(text):
        return (DEEP, reason)
    return (FAST, reason)


def pick_depth(
    text: str,
    *,
    classifier: Callable[[str], tuple[str, str]] | None = None,
    attachments: Any = None,
    quote_only: bool = False,
) -> tuple[str, str]:
    """Выбирает глубину размышлений для одного сообщения.

    Возвращает («fast»|«deep», причина). Причина — короткая русская фраза
    для интерфейса. Правила решают всегда, кроме неоднозначного сообщения:
    его отдаём функции classifier. Любая ошибка classifier возвращает
    консервативный выбор по правилам с причиной про отказ классификатора.

    classifier — вызываемая функция вида (text) -> (fast|deep, причина).
    Без неё программа работает по одним правилам. В продакшене агент
    передаёт classify_depth_via_model, тесты — заглушку.

    attachments — вложения этого хода: флаг, список файлов или строка.
    Вложение в непустом сообщении значит разбор файла, это глубокий ход.

    quote_only=True — сообщение это цитата прошлого результата инструмента.
    Ключевое слово внутри цитаты не повод включать размышления, поэтому
    цитата всегда отвечает быстро.
    """
    clean = _clean(text)
    verdict = _rule_verdict(clean, attachments, quote_only)
    if verdict is not None:
        return verdict
    if not needs_classifier(clean, attachments, quote_only):
        # Правила молчат и сообщение вне границ неоднозначного: короткая
        # реплика без смысла, классификатор тут не поможет.
        return (FAST, "непонятное сообщение — быстрый ответ")
    if classifier is None:
        return _rules_only(clean)
    try:
        depth, reason = classifier(clean)
    except Exception as exc:  # noqa: BLE001 - сбой классификатора не ломает ход
        errors.log_error(exc, "классификатор глубины")
        return _rules_only(clean)
    depth = str(depth or "").strip().lower()
    if depth not in (FAST, DEEP):
        return _rules_only(clean)
    reason = " ".join(str(reason or "").split())[:160]
    message = "неоднозначное сообщение — уточнил классификатор"
    return (depth, f"{message}: {reason}" if reason else message)


def resolve_turn_depth(
    chat_depth: str,
    user_text: str,
    *,
    classifier: Callable[[str], tuple[str, str]] | None = None,
    attachments: Any = None,
    quote_only: bool = False,
) -> tuple[str, str]:
    """Точка подключения агента: глубина размышлений на этот ход.

    «auto» в настройках чата — программа выбирает сама по сообщению
    (правила, для неясного — маленькая модель). «fast» и «deep» ставит
    человек, их не трогаем. Возвращает («fast»|«deep», причина).
    """
    saved = str(chat_depth or FAST).strip().lower()
    if saved not in DEPTH_VALUES:
        saved = FAST
    if saved != AUTO:
        return saved, "выбрано вручную"
    return pick_depth(
        user_text,
        classifier=classifier or classify_depth_via_model,
        attachments=attachments,
        quote_only=quote_only,
    )


def event_payload(depth: str, reason: str, auto: bool = False) -> dict[str, Any]:
    """Событие для интерфейса: какую глубину выбрали и почему.

    Форма события: {"type": "depth", "depth": "deep", "reason": "разбор
    закупки", "auto": true}. Агент отправляет его одним вызовом на каждом
    ходу, интерфейс показывает причину подсказкой у выбора анализа.
    """
    return {
        "type": "depth",
        "depth": depth if depth in (FAST, DEEP) else FAST,
        "reason": str(reason or ""),
        "auto": bool(auto),
    }