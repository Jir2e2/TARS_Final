"""Живая проверка провайдера: список моделей и один ответ чата."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, errors, models_catalog, providers, secrets  # noqa: E402


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    provider = models_catalog.active_provider()
    if provider is None:
        print("ПРОВАЛ: провайдер не настроен")
        return 1
    mask = secrets.mask(secrets.get_value(provider.get("api_key_secret")))
    print(f"провайдер: {provider['name']} base={provider['base_url']} ключ={mask}")
    failures = []

    try:
        models = models_catalog.list_models(provider)
    except errors.TarsError as exc:
        print(f"ПРОВАЛ: {exc.message}")
        return 1
    cached = db.fetch_all("SELECT model_id FROM models")
    print(f"моделей у провайдера: {len(models)}, в кэше models: {len(cached)}")
    if not models:
        failures.append("список моделей пуст")
    if len(cached) < 1:
        failures.append("кэш models не заполнен")

    model_id = config.DEFAULT_MODEL
    known = {item["model_id"] for item in models}
    if model_id not in known:
        print(f"модели {model_id} нет в списке, беру первую из кэша")
        model_id = cached[0]["model_id"] if cached else model_id
    print(f"модель для проверки: {model_id}")
    try:
        result = providers.chat(
            provider,
            model_id,
            [{"role": "user", "content": "Ответь одним словом: готов"}],
            stream=True,
        )
    except errors.TarsError as exc:
        print(f"ПРОВАЛ чата: {exc.message}")
        return 1
    answer = result.text.strip()
    print(f"ответ модели: {answer[:200]!r}")
    print(f"reasoning: {len(result.reasoning)} символов, "
          f"tool_calls: {len(result.tool_calls)}")
    if not answer:
        failures.append("модель вернула пустой текст")

    if failures:
        for item in failures:
            print(f"ПРОВАЛ: {item}")
        return 1
    print("ЖИВАЯ ПРОВЕРКА ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())