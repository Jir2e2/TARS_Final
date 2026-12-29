"""Живая проверка генерации документа словами: модель строит схему, программа собирает файл."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, errors, secrets  # noqa: E402
from tars.builders import docgen  # noqa: E402


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    failures: list[str] = []

    ask = "Сделай договор поставки: кабель ВВГнг, 100 метров по 250 рублей за метр"
    print(f"просьба: {ask}")
    try:
        description = docgen.schema_from_text(ask)
    except errors.TarsError as exc:
        print(f"ПРОВАЛ: {exc.message}")
        return 1
    elements = description.get("elements") or []
    print(f"схема от модели: формат {docgen.format_for(description)}, "
          f"заголовок {description.get('title')!r}, элементов {len(elements)}")
    if not elements:
        failures.append("модель вернула схему без элементов")

    try:
        item = docgen.build(description, source="text")
    except errors.TarsError as exc:
        print(f"ПРОВАЛ сборки: {exc.message}")
        return 1
    print(f"документ: {item['title']} -> {item['file_name']} ({item['kind']})")

    path = Path(str(item.get("file_path") or ""))
    if not path.exists():
        failures.append(f"файл не создан: {path}")
    elif path.stat().st_size < 3000:
        failures.append(f"файл подозрительно мал: {path.stat().st_size} байт")
    else:
        print(f"размер файла: {path.stat().st_size} байт")

    if path.suffix and path.suffix[1:].lower() != str(item["kind"]).lower():
        failures.append(f"расширение {path.suffix} не совпадает с видом {item['kind']}")
    if not item.get("download"):
        failures.append("в ответе нет ссылки на скачивание")
    else:
        print(f"ссылка: {item['download']}")

    saved = db.fetch_one("SELECT id FROM artifacts WHERE file_name = ?", (item["file_name"],))
    if not saved:
        failures.append("записи о файле нет в таблице artifacts")
    else:
        print(f"запись artifacts: №{saved['id']}")

    if failures:
        for item_text in failures:
            print(f"ПРОВАЛ: {item_text}")
        return 1
    print("ЖИВАЯ ПРОВЕРКА ДОКУМЕНТА ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())