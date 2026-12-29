"""Файлы пользователя: чтение, запись, правка, поиск и рабочие папки."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import errors, knowledge, workspace

# Сколько строк отдаём за одно чтение и сколько знаков влезает в ответ.
READ_LINE_LIMIT = 10000
READ_CHAR_LIMIT = 200000
GREP_LINE_LIMIT = 200
GREP_FILE_LIMIT = 4 * 1024 * 1024
GLOB_LIMIT = 300
# Предел общего вывода: как у результатов инструментов в целом. Обрезка
# до этого предела называется точными числами и способом дочитать остаток.
RESULT_CHAR_LIMIT = 2000000

# Пометка обрезки: точные размеры и следующее действие модели. Формат
# машинночитаемый, чтобы модель могла продолжить чтение сама.
CUT_NOTE_TEMPLATE = (
    "[текст обрезан: показано {shown} знаков из {total}, осталось {rest} "
    "знаков, читайте дальше: {how}]"
)


def _cut_note(shown: int, total: int, how: str) -> str:
    """Точная пометка обрезки: размеры и как дочитать остаток."""
    return CUT_NOTE_TEMPLATE.format(
        shown=int(shown), total=int(total), rest=int(total) - int(shown),
        how=str(how or "инструмент чтения по тому же файлу"),
    )


# Форматы, которые читаем как обычный текст: документы и картинки идут в
# knowledge, он распознаёт их текст (в том числе сканы).
TEXT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".log", ".json", ".ini", ".cfg", ".yaml",
    ".yml", ".toml", ".csv", ".tsv", ".py", ".bat", ".cmd", ".ps1", ".srt",
    ".url",
}
# Двоичные файлы: grep по ним ищет мусор, поэтому пропускаем.
BINARY_SUFFIXES = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".png", ".jpg",
    ".jpeg", ".webp", ".zip", ".rar", ".7z", ".exe", ".dll", ".db", ".ttf",
    ".otf", ".woff", ".woff2",
}


def _decode(data: bytes) -> str:
    """Текст файла: UTF-8, затем Windows-1251 для старых файлов."""
    for encoding in ("utf-8", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _positive(value: Any, default: int) -> int:
    """Положительное число из аргумента: пустое или испорченное даёт значение по умолчанию."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _times(count: int) -> str:
    """Склонение слова «раз»: 2 раза, 5 раз."""
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "раза"
    return "раз"


def read_file(args: dict[str, Any]) -> str:
    """Читает файл из рабочей папки: текст с номерами строк."""
    args = args or {}
    raw = str(args.get("path") or args.get("file") or "").strip()
    if not raw:
        raise errors.TarsError(
            "Укажите путь к файлу: «прочитай файл C:\\Тендеры\\договор.pdf».",
            step="файлы",
        )
    target = workspace.resolve(raw)
    if not target.exists():
        raise errors.TarsError(
            f"Файла «{target.name}» нет по пути {target}. Проверьте имя и папку.",
            step="файлы",
        )
    if target.is_dir():
        raise errors.TarsError(
            f"«{target.name}» — папка. Список файлов даёт glob, поиск текста — grep.",
            step="файлы",
        )
    offset = max(0, _positive(args.get("offset"), 1) - 1)
    limit = min(_positive(args.get("limit"), READ_LINE_LIMIT), READ_LINE_LIMIT)
    suffix = target.suffix.lower()
    recognized = suffix not in TEXT_SUFFIXES
    if recognized:
        # PDF, DOCX, XLSX, PPTX и картинки: текст берёт база знаний, сканы читает OCR.
        text = knowledge.extract_text(target)
    else:
        text = _decode(target.read_bytes())
    lines = text.splitlines()
    total = len(lines)
    window = lines[offset:offset + limit]
    head = [f"Файл: {workspace.display(target)} ({target.stat().st_size} байт)"]
    if recognized:
        head.append(
            "Текст распознан из файла: нумерация строк идёт по результату распознавания."
        )
    head.append(f"Строк в файле: {total}. Показываю строки {offset + 1}-{offset + len(window)}.")
    if not window:
        head.append("Здесь строк нет: файл пустой или смещение больше числа строк.")
        return "\n".join(head)
    body = "\n".join(
        f"{offset + number}\t{line}" for number, line in enumerate(window, start=1)
    )
    answer = "\n".join(head) + "\n" + body
    if len(answer) > READ_CHAR_LIMIT:
        # Обрезка называет точные размеры и следующее действие: молчаливой
        # потери текста нет, модель дочитывает файл порцией.
        next_line = offset + len(window) + 1
        answer = answer[:READ_CHAR_LIMIT] + "\n" + _cut_note(
            READ_CHAR_LIMIT, len(answer),
            f"read_file path={target} offset={next_line} "
            f"limit={limit}, doc_read_file или kb_read",
        )
    return answer


def write_file(args: dict[str, Any]) -> str:
    """Создаёт или перезаписывает файл в рабочей папке."""
    args = args or {}
    raw = str(args.get("path") or args.get("file") or "").strip()
    if not raw:
        raise errors.TarsError(
            "Укажите путь к файлу: «запиши файл C:\\Тендеры\\список.txt».", step="файлы"
        )
    content = args.get("content")
    if content is None:
        content = args.get("text") or ""
    target = workspace.resolve(raw)
    if target.is_dir():
        raise errors.TarsError(
            f"«{target.name}» — папка. Укажите имя файла внутри папки.", step="файлы"
        )
    body = str(content)
    existed = target.exists()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    except OSError as exc:
        raise errors.TarsError(errors.handle(exc, "запись файла"), step="файлы") from exc
    action = "перезаписан" if existed else "создан"
    return (
        f"Файл {action}: {workspace.display(target)} ({target}). "
        f"Знаков записано: {len(body)}."
    )


def edit_file(args: dict[str, Any]) -> str:
    """Заменяет точный фрагмент текста в файле рабочей папки."""
    args = args or {}
    raw = str(args.get("path") or args.get("file") or "").strip()
    old = str(args.get("old_string") or "")
    new = str(args.get("new_string") or "")
    if not raw:
        raise errors.TarsError("Укажите путь к файлу.", step="файлы")
    if not old.strip():
        raise errors.TarsError(
            "Укажите old_string: какой текст заменить. Берите строку из read_file.",
            step="файлы",
        )
    if old == new:
        raise errors.TarsError(
            "Новый текст совпадает со старым. Менять нечего.", step="файлы"
        )
    target = workspace.resolve(raw)
    if not target.is_file():
        raise errors.TarsError(
            f"Файла «{target.name}» нет по пути {target}. "
            "Сначала создайте его через write_file.",
            step="файлы",
        )
    text = target.read_text(encoding="utf-8", errors="replace")
    count = text.count(old)
    if count == 0:
        raise errors.TarsError(
            f"В файле {workspace.display(target)} такого текста нет. "
            "Правка не внесена: скопируйте строку из read_file дословно.",
            step="файлы",
        )
    if count > 1:
        raise errors.TarsError(
            f"Такой текст есть в файле {workspace.display(target)} "
            f"{count} {_times(count)}. Допишите в old_string соседние строки, "
            "чтобы совпадение осталось одно.",
            step="файлы",
        )
    try:
        target.write_text(text.replace(old, new, 1), encoding="utf-8")
    except OSError as exc:
        raise errors.TarsError(errors.handle(exc, "правка файла"), step="файлы") from exc
    return (
        f"Файл исправлен: {workspace.display(target)} ({target}). "
        "Замена внесена в одно место."
    )


def glob_files(args: dict[str, Any]) -> str:
    """Ищет файлы по шаблону в разрешённых папках: «**/*.pdf»."""
    args = args or {}
    pattern = str(args.get("pattern") or "").strip()
    if not pattern:
        raise errors.TarsError(
            "Укажите шаблон: «**/*.pdf» найдёт все PDF в рабочих папках.",
            step="файлы",
        )
    found: list[Path] = []
    for root in workspace.roots():
        if not root.is_dir():
            continue
        try:
            candidates = list(root.glob(pattern))
        except (ValueError, NotImplementedError) as exc:
            raise errors.TarsError(
                f"Не получилось разобрать шаблон «{pattern}». "
                "Пример рабочего шаблона: «**/*.pdf».",
                step="файлы",
            ) from exc
        found.extend(item for item in candidates if item.is_file())
    unique: dict[str, Path] = {}
    for item in found:
        unique.setdefault(str(item).lower(), item)
    ordered = sorted(
        unique.values(), key=lambda item: (item.name.lower(), str(item).lower())
    )
    if not ordered:
        return f"По шаблону «{pattern}» файлов не нашлось."
    lines = [f"Нашлось файлов: {len(ordered)}"]
    for item in ordered[:GLOB_LIMIT]:
        lines.append(f"- {workspace.display(item)}\t({item})")
    if len(ordered) > GLOB_LIMIT:
        lines.append(
            f"[показано {GLOB_LIMIT} файлов из {len(ordered)}: назовите папку точнее]"
        )
    answer = "\n".join(lines)
    if len(answer) > RESULT_CHAR_LIMIT:
        # Предел общий для всех инструментов: обрезка называет точные
        # числа и следующий шаг, молчаливой потери списка нет.
        answer = answer[:RESULT_CHAR_LIMIT] + "\n" + _cut_note(
            RESULT_CHAR_LIMIT, len(answer),
            "назовите папку точнее или сузьте шаблон (pattern)",
        )
    return answer


def _walk(folder: Path) -> list[Path]:
    """Все файлы папки: подпапки обходим рекурсивно."""
    if not folder.is_dir():
        return []
    return [item for item in sorted(folder.rglob("*")) if item.is_file()]


def grep_files(args: dict[str, Any]) -> str:
    """Ищет регулярное выражение по файлам рабочих папок."""
    args = args or {}
    pattern = str(args.get("pattern") or args.get("query") or "").strip()
    if not pattern:
        raise errors.TarsError(
            "Укажите, что искать: слово или фрагмент, например «договор».",
            step="файлы",
        )
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise errors.TarsError(
            f"Не получилось разобрать выражение «{pattern}»: {exc}. "
            "Ищите простым словом, например «договор».",
            step="файлы",
        ) from exc
    limit = min(_positive(args.get("limit"), GREP_LINE_LIMIT), 1000)
    raw_path = str(args.get("path") or "").strip()
    if raw_path:
        target = workspace.resolve(raw_path)
        if not target.exists():
            raise errors.TarsError(
                f"Не нашлось «{target.name}» по пути {target}.", step="файлы"
            )
        files = [target] if target.is_file() else _walk(target)
    else:
        files: list[Path] = []
        for root in workspace.roots():
            files.extend(_walk(root))
    matches: list[str] = []
    scanned = 0
    for item in files:
        if len(matches) >= limit:
            break
        if item.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            # Большие файлы пропускаем: чтение целиком жрет память и время.
            if item.stat().st_size > GREP_FILE_LIMIT:
                continue
            text = _decode(item.read_bytes())
        except (OSError, UnicodeDecodeError):
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), start=1):
            if len(matches) >= limit:
                break
            if regex.search(line):
                matches.append(f"{workspace.display(item)}:{number}:{line.strip()}")
    if not matches:
        return (
            f"По запросу «{pattern}» ничего не нашлось. "
            f"Просмотрено файлов: {scanned}."
        )
    lines = [f"Нашлось строк: {len(matches)}"]
    lines.extend(matches)
    lines.append(f"[просмотрено файлов: {scanned}]")
    if len(matches) >= limit:
        lines.append(f"[показано {limit} строк: уточните запрос или папку]")
    answer = "\n".join(lines)
    if len(answer) > RESULT_CHAR_LIMIT:
        # Обрезка называет точные числа и следующий шаг: grep продолжается
        # тем же запросом с меньшим limit или по одному файлу (path).
        answer = answer[:RESULT_CHAR_LIMIT] + "\n" + _cut_note(
            RESULT_CHAR_LIMIT, len(answer),
            "grep с тем же pattern и меньшим limit или path=«путь к файлу»",
        )
    return answer


def workspace_add_dir(args: dict[str, Any]) -> str:
    """Добавляет папку пользователя в разрешённые рабочие папки."""
    args = args or {}
    raw = str(args.get("path") or args.get("folder") or args.get("dir") or "").strip()
    if not raw:
        raise errors.TarsError(
            "Укажите папку: «работай с папкой C:\\Тендеры».", step="рабочая папка"
        )
    result = workspace.add_dir(raw)
    return (
        f"{result} Файлы этой папки теперь доступны инструментам read_file, "
        "write_file, edit_file, glob и grep."
    )


def workspace_list(args: dict[str, Any]) -> str:
    """Показывает режим разрешений и список рабочих папок."""
    args = args or {}
    del args
    mode = workspace.permissions_mode()
    mode_text = (
        "«Сам»: безопасные действия выполняются без вопросов"
        if mode == workspace.MODE_SELF
        else "«Спрашивай»: каждое изменение данных требует подтверждения"
    )
    lines = [f"Режим разрешений: {mode_text}."]
    lines.append("Разрешённые рабочие папки:")
    for root in workspace.roots():
        lines.append(f"- {workspace.display(root)}\t({root})")
    lines.append(
        "Чтобы работала другая папка, скажите агенту: «работай с папкой <путь>»."
    )
    return "\n".join(lines)


TOOLS = (
    {
        "name": "read_file",
        "description": (
            "Читает файл из рабочей папки и показывает текст с номерами строк. "
            "Читает PDF, DOCX, XLSX, PPTX, XLS, ODT, ODS, DOC, RTF, CSV, HTML, "
            "XML и картинки, включая TIFF (распознаёт текст, в том числе "
            "сканы), а также обычные текстовые файлы. Электронные подписи "
            "(sig, p7s, sign) пропускаются. Вызывай, когда просят «прочитай файл "
            "C:\\Тендеры\\договор.pdf» или «покажи, что в notes.txt». "
            "Аргумент offset задаёт первую строку, limit — сколько строк показать."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу внутри разрешённой рабочей папки",
                },
                "offset": {
                    "type": "integer",
                    "description": "С какой строки читать (по умолчанию 1)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Сколько строк показать (по умолчанию 10000)",
                },
            },
            "required": ["path"],
        },
        "handler": read_file,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
    {
        "name": "write_file",
        "description": (
            "Создаёт или перезаписывает файл в рабочей папке. Вызывай, когда "
            "пользователь просит «сохрани текст в файл C:\\Тендеры\\ответ.txt» "
            "или «создай файл список.txt с этим содержанием»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу внутри разрешённой рабочей папки",
                },
                "content": {
                    "type": "string",
                    "description": "Что записать в файл",
                },
            },
            "required": ["path", "content"],
        },
        "handler": write_file,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
    {
        "name": "edit_file",
        "description": (
            "Заменяет точный фрагмент текста в файле рабочей папки. Вызывай, "
            "когда пользователь просит «поменяй в договоре сумму на 150000» или "
            "«исправь строку в notes.txt». Фрагмент должен встречаться в файле "
            "ровно один раз: берите его дословно из read_file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к файлу внутри разрешённой рабочей папки",
                },
                "old_string": {
                    "type": "string",
                    "description": "Какой текст заменить (дословно из файла)",
                },
                "new_string": {
                    "type": "string",
                    "description": "На что заменить",
                },
            },
            "required": ["path", "old_string", "new_string"],
        },
        "handler": edit_file,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
    {
        "name": "glob",
        "description": (
            "Находит файлы по шаблону в разрешённых рабочих папках. Шаблон "
            "как «**/*.pdf» или «**/*.xlsx»: звёздочки — любые символы, "
            "две звёздочки — любое число папок. Вызывай, когда пользователь "
            "просит «найди в папке файлы *.xlsx» или «покажи все PDF»."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Шаблон пути, например «**/*.pdf»",
                },
            },
            "required": ["pattern"],
        },
        "handler": glob_files,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
    {
        "name": "grep",
        "description": (
            "Ищет слово или регулярное выражение по файлам рабочих папок и "
            "возвращает строки в виде «файл:строка:текст». Вызывай, когда "
            "пользователь просит «найди слово договор в моих файлах» или "
            "«где встречается ИНН 7707083893». Необязательный path ограничивает "
            "поиск одной папкой или файлом."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Что искать: слово или регулярное выражение",
                },
                "path": {
                    "type": "string",
                    "description": "Папка или файл, где искать (по умолчанию все рабочие папки)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Сколько строк показать (по умолчанию 200)",
                },
            },
            "required": ["pattern"],
        },
        "handler": grep_files,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
    {
        "name": "workspace_add_dir",
        "description": (
            "Добавляет папку пользователя в разрешённые рабочие папки. Вызывай, "
            "когда пользователь просит «работай с папкой C:\\Тендеры» или "
            "«посмотри файлы в папке D:\\Отчёты», а эта папка ещё не разрешена."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Путь к папке, например C:\\Тендеры",
                },
            },
            "required": ["path"],
        },
        "handler": workspace_add_dir,
        "dangerous": False,
        "read_only": False,
        "perm": "write",
    },
    {
        "name": "workspace_list",
        "description": (
            "Показывает режим разрешений и список разрешённых рабочих папок. "
            "Вызывай, когда пользователь спрашивает «с какими папками ты "
            "работаешь» или «какой режим разрешений»."
        ),
        "parameters": {"type": "object", "properties": {}},
        "handler": workspace_list,
        "dangerous": False,
        "read_only": True,
        "perm": "read",
    },
)