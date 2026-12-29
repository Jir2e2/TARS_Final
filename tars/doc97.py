"""Старый Word (DOC, Word 97-2003): текст из OLE-контейнера по кускам.

Файл DOC — это составной файл OLE: внутри лежит поток WordDocument с
текстом и поток с таблицей кусков (CLX). Просто вынуть печатные строки из
двоичного потока нельзя: документ лежит вперемешку с полями,
колонтитулами и служебными записями, поэтому читаем таблицу кусков и
берём из каждого куска его символы. Дословность полная, кодировку
определяем сами.
"""

from __future__ import annotations

import io
import struct
from pathlib import Path
from typing import Any

from . import errors

# fcClx — начало таблицы кусков в потоке таблицы, lcbClx — её длина.
FIB_CLX_OFFSET = 0x01A2
FIB_CLX_SIZE = 0x01A6
# Какой поток держит таблицу, Word не обещает: часть файлов пишет 0Table.
TABLE_STREAMS = ("1Table", "0Table")
TEXT_STREAM = "WordDocument"
# Два верхних бита описания куска заняты признаками, а не позицией в
# потоке: без маски позиция уезжает за конец файла.
PIECE_FLAGS = 0xC0000000
PIECE_OFFSET_MASK = 0x3FFFFFFF
TKP_MARKER = 0x02
PRC_MARKER = 0x01
# Служебные символы Word: абзац 0x0D, перенос 0x0B, страница 0x0C,
# граница ячейки 0x07. Без перевода весь документ ложится одной строкой.
_MARKS = {"\r": "\n", "\x0b": "\n", "\x0c": "\n", "\x07": "\t"}


def _stream_bytes(container: Any, name: str) -> bytes | None:
    """Байты потока или None: контейнер мог собраться без него."""
    try:
        with container.openstream(name) as handle:
            return handle.read()
    except Exception:  # noqa: BLE001 - нет потока: это причина отказа
        return None


def read(source: str | Path | bytes) -> str:
    """Текст DOC: имя файла или его байты. Не прочитался — причина."""
    import olefile

    if isinstance(source, (str, Path)):
        path = Path(source)
        try:
            container = olefile.OleFileIO(str(path))
        except Exception as exc:  # noqa: BLE001 - OLE бывает битым
            raise errors.TarsError(
                f"Файл {path.name} не читается как DOC: {type(exc).__name__}: "
                f"{exc}. Сохраните документ как DOCX в Word и пришлите снова.",
                step="чтение файла",
            ) from exc
        name = path.name
    else:
        try:
            container = olefile.OleFileIO(io.BytesIO(source))
        except Exception as exc:  # noqa: BLE001 - OLE бывает битым
            raise errors.TarsError(
                f"Файл DOC не читается: {type(exc).__name__}: {exc}. "
                "Сохраните документ как DOCX в Word и пришлите снова.",
                step="чтение файла",
            ) from exc
        name = "файл DOC"
    try:
        return _read_container(container, name)
    finally:
        try:
            container.close()
        except Exception:  # noqa: BLE001 - закрытие не критично
            pass


def _read_container(container: Any, name: str) -> str:
    """Текст контейнера: поток документа плюс таблица кусков."""
    word = _stream_bytes(container, TEXT_STREAM)
    if word is None:
        raise errors.TarsError(
            f"Внутри {name} нет потока WordDocument. Файл повреждён или это "
            "не текстовый документ Word. Сохраните как DOCX и пришлите снова.",
            step="чтение файла",
        )
    table = b""
    for stream in TABLE_STREAMS:
        loaded = _stream_bytes(container, stream)
        if loaded:
            table = loaded
            break
    try:
        return parse_word_document(word, table)
    except errors.TarsError as exc:
        raise errors.TarsError(f"{name}: {exc.message}", step="чтение файла") from exc


def parse_word_document(word: bytes, table: bytes) -> str:
    """Текст из потока WordDocument по таблице кусков из потока таблицы."""
    word = bytes(word or b"")
    table = bytes(table or b"")
    if len(word) < 0x200:
        raise errors.TarsError(
            "поток WordDocument короче заголовка. Сохраните документ как "
            "DOCX и пришлите снова.",
            step="чтение файла",
        )
    if len(table) < 8:
        raise errors.TarsError(
            "в файле нет таблицы кусков. Сохраните документ как DOCX и "
            "пришлите снова.",
            step="чтение файла",
        )
    fc_clx, lcb_clx = struct.unpack_from("<II", word, FIB_CLX_OFFSET)
    pieces = _piece_table(table, fc_clx, lcb_clx)
    if not pieces:
        raise errors.TarsError(
            "куски текста в таблице не нашлись. Сохраните документ как DOCX "
            "и пришлите снова.",
            step="чтение файла",
        )
    return _read_pieces(word, pieces)


def _piece_table(table: bytes, fc_clx: int, lcb_clx: int) -> list[dict[str, Any]]:
    """Куски текста: CLX пропускает служебные блоки и берёт таблицу кусков."""
    if lcb_clx <= 0 or fc_clx + lcb_clx > len(table):
        raise errors.TarsError(
            "таблица кусков выходит за конец файла. Сохраните документ как "
            "DOCX и пришлите снова.",
            step="чтение файла",
        )
    position = fc_clx
    end = fc_clx + lcb_clx
    while position + 3 <= end:
        marker = table[position]
        if marker == PRC_MARKER:
            # Служебный блок свойств: его разбор не нужен, только длина.
            size = struct.unpack_from("<H", table, position + 1)[0]
            position += 3 + size
            continue
        if marker != TKP_MARKER:
            raise errors.TarsError(
                "в таблице кусков незнакомая запись. Сохраните документ как "
                "DOCX и пришлите снова.",
                step="чтение файла",
            )
        size = struct.unpack_from("<I", table, position + 1)[0]
        start = position + 5
        if size <= 0 or start + size > end:
            raise errors.TarsError(
                "таблица кусков обрезана. Сохраните документ как DOCX и "
                "пришлите снова.",
                step="чтение файла",
            )
        return _parse_pieces(table[start:start + size])
    raise errors.TarsError(
        "в таблице не нашлись куски текста. Сохраните документ как DOCX и "
        "пришлите снова.",
        step="чтение файла",
    )


def _parse_pieces(blob: bytes) -> list[dict[str, Any]]:
    """Разбор PlcPcd: переписываемые позиции по 4 байта, куски по 6 байт."""
    if len(blob) < 14 or (len(blob) - 4) % 10 != 0:
        raise errors.TarsError(
            "куски текста описаны не полностью. Сохраните документ как DOCX "
            "и пришлите снова.",
            step="чтение файла",
        )
    count = (len(blob) - 4) // 10
    pieces: list[dict[str, Any]] = []
    for index in range(count):
        start_cp, end_cp = struct.unpack_from("<II", blob, index * 4)
        fc_raw, = struct.unpack_from("<I", blob, (count + 1) * 4 + index * 6)
        piece = {
            "cp": end_cp - start_cp,
            "fc": fc_raw & PIECE_OFFSET_MASK,
            "compressed": bool(fc_raw & PIECE_FLAGS),
        }
        if piece["cp"] > 0:
            pieces.append(piece)
    return pieces


def _read_pieces(word: bytes, pieces: list[dict[str, Any]]) -> str:
    """Текст кусками: сжатые — однобайтная кодировка, прочие — UTF-16."""
    parts: list[str] = []
    for piece in pieces:
        size = piece["cp"] * (1 if piece["compressed"] else 2)
        start, end = piece["fc"], piece["fc"] + size
        if end > len(word):
            raise errors.TarsError(
                "кусок текста выходит за конец файла. Сохраните документ "
                "как DOCX и пришлите снова.",
                step="чтение файла",
            )
        blob = word[start:end]
        if piece["compressed"]:
            parts.append(_decode_single_byte(blob))
        else:
            parts.append(blob.decode("utf-16-le", "replace"))
    return _clean("".join(parts))


def _decode_single_byte(blob: bytes) -> str:
    """Однобайтная кодировка куска: русский DOC читаем как cp1251."""
    best = ""
    best_score = -1.0
    for encoding in ("cp1251", "cp1252", "cp866"):
        try:
            text = blob.decode(encoding)
        except (UnicodeDecodeError, LookupError):  # noqa: PERF203
            continue
        score = _readable(text)
        if score > best_score:
            best, best_score = text, score
    return best or blob.decode("cp1251", "replace")


def _readable(text: str) -> float:
    """Насколько текст похож на слово: служебные знаки штрафуем."""
    if not text:
        return 0.0
    good = sum(
        1 for char in text
        if char.isalnum() or char in " .,;:!?-_()[]{}\"«»/\\@"
    )
    bad = sum(
        1 for char in text
        if (char < " " and char not in "\t\n\r") or "\u0080" <= char <= "\u009f"
    )
    return good - 2 * bad


def _clean(text: str) -> str:
    """Служебные символы Word в переводы строк и пустые строки убираем."""
    out: list[str] = []
    for char in text:
        if char in _MARKS:
            out.append(_MARKS[char])
        elif char < " " or char == "\u007f" or "\u0080" <= char <= "\u009f":
            continue
        else:
            out.append(char)
    lines = [line.strip() for line in "".join(out).split("\n")]
    return "\n".join(line for line in lines if line)