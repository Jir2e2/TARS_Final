"""Живая проверка этапа 3: одна настоящая картинка по запросу к RouterAI.

Ключ берётся из keys.env. Значение ключа не печатается: только вид ответа код.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import artifacts, config, db, errors, imagegen, models_catalog, providers  # noqa: E402

PROMPT = "Схема подключения электрического щита: вводной автомат, УЗО и три группы"


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    provider = providers.active_provider()
    if provider is None:
        print("Провайдер модели не настроен: живая проверка невозможна.")
        return 1
    key = models_catalog.provider_key(provider)
    print(f"провайдер: {provider['base_url']}, ключ заполнен: {bool(key)}")
    model = imagegen.pick_model()
    print(f"модель изображений: {model}")
    started = time.time()
    try:
        item = imagegen.generate(PROMPT, model=model)
    except errors.TarsError as exc:
        print(f"ПРОВАЛ: {exc.message}")
        return 1
    path = Path(item["file_path"])
    head = path.read_bytes()[:12] if path.exists() else b""
    kinds = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpeg", b"RIFF": "webp"}
    kind = next((name for magic, name in kinds.items() if head.startswith(magic)), "?")
    print(f"HTTP-запрос выполнен, файл: {path.name}")
    print(f"размер: {path.stat().st_size} байт, формат: {kind}")
    print(f"ссылка: {item['download']}, время: {time.time() - started:.1f} с")
    ok = path.exists() and path.stat().st_size > 1000 and kind != "?"
    stored = db.fetch_one("SELECT id FROM artifacts WHERE id = ?", (item["id"],))
    print(f"запись в таблице artifacts: {'есть' if stored else 'нет'}")
    print("ЖИВАЯ КАРТИНКА " + ("ПОЛУЧЕНА" if ok and stored else "ПРОВАЛЕНА"))
    return 0 if ok and stored else 1


if __name__ == "__main__":
    raise SystemExit(main())