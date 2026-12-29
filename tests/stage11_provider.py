"""Этап 11: провайдер из чата (provider_connect), запрос ключа, активация.

Headless: настоящие ключи не нужны, список моделей подменяется.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, errors, models_catalog, secrets, tools  # noqa: E402

NAME = "Stage11TestProvider"
SECRET = "PROVIDER_STAGE11TESTPROVIDER_KEY"


def check(condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(label)


def clean(saved_active: int | None = 0, saved_pin: str = "") -> None:
    """Убирает только строки этого теста: чужие провайдеры и модели не трогаем."""
    db.execute(
        "DELETE FROM providers WHERE lower(name) = lower(?)", (NAME,)
    )
    db.execute(
        "DELETE FROM models WHERE provider_id NOT IN "
        "(SELECT id FROM providers WHERE lower(name) <> lower(?))",
        (NAME,),
    )
    row = db.fetch_one("SELECT name FROM secrets WHERE name = ?", (SECRET,))
    if row is not None:
        db.execute("DELETE FROM secrets WHERE name = ?", (SECRET,))
    if saved_active:
        # Активным снова становится тот провайдер, что был до теста.
        db.execute("UPDATE providers SET is_active = 0")
        db.execute(
            "UPDATE providers SET is_active = 1 WHERE id = ?", (saved_active,)
        )
    if saved_pin:
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) "
            "VALUES ('provider_id', ?)",
            (saved_pin,),
        )


def main() -> None:
    config.ensure_dirs()
    active = db.fetch_one("SELECT id FROM providers WHERE is_active = 1")
    pinned = db.fetch_one(
        "SELECT value FROM settings WHERE key = 'provider_id'"
    )
    saved_active = int(active["id"]) if active else 0
    saved_pin = str((pinned or {}).get("value") or "")
    clean(saved_active, saved_pin)
    saved_list_models = models_catalog.list_models

    try:
        # 1. Без ключа инструмент просит ключ маскированным полем.
        result = tools.REGISTRY.execute(
            "provider_connect", {"name": NAME, "base_url": "http://127.0.0.1:9"}, mode="do"
        )
        check(result.status == "pending_secret",
              f"ожидался запрос ключа, получен статус {result.status}")
        check(result.secret == SECRET,
              f"имя ключа {result.secret}, ожидалось {SECRET}")
        created = db.fetch_one(
            "SELECT * FROM providers WHERE lower(name) = lower(?)", (NAME,)
        )
        check(created is not None, "провайдер не сохранён до вставки ключа")
        check(not created["is_active"], "провайдер стал активным без ключа")

        # 2. Ключ вставлен, список моделей подменён: ход завершается.
        secrets.set_value(SECRET, "test-key-1234567890")

        def fake_models(provider, use_cache=False):
            return [
                {"provider_id": provider["id"], "model_id": "m-one",
                 "name": "Модель Один", "context_length": 100000,
                 "input_modalities": "text", "output_modalities": "text",
                 "description": ""},
                {"provider_id": provider["id"], "model_id": "m-two",
                 "name": "Модель Два", "context_length": 200000,
                 "input_modalities": "text", "output_modalities": "text",
                 "description": ""},
            ]

        models_catalog.list_models = fake_models
        result2 = tools.REGISTRY.execute(
            "provider_connect", {"name": NAME, "base_url": "http://127.0.0.1:9"}, mode="do"
        )
        check(result2.status == "ok",
              f"повторный вызов должен подключить, статус {result2.status}")
        check(NAME in result2.output and "2" in result2.output,
              f"текст результата: {result2.output[:120]}")
        row = db.fetch_one(
            "SELECT * FROM providers WHERE lower(name) = lower(?)", (NAME,)
        )
        check(bool(row["is_active"]), "провайдер не стал активным")
        pinned = db.fetch_one(
            "SELECT value FROM settings WHERE key = 'provider_id'"
        )
        check(pinned and str(pinned["value"]) == str(row["id"]),
              "настройка provider_id не записана")

        # 3. Свой провайдер с адресом: без адреса отказ с понятным текстом.
        empty = tools.REGISTRY.execute(
            "provider_connect", {"name": "МойПровайдер"}, mode="do"
        )
        check(empty.status == "error" and "адрес" in empty.output,
              f"без адреса ожидался отказ, получено: {empty.output[:80]}")

        # 4. Ошибка провайдера (например 401) не роняет ход.
        def failing(provider, use_cache=False):
            raise errors.ProviderError(
                "Ключ провайдера отклонён (401).", step="провайдер"
            )

        models_catalog.list_models = failing
        bad = tools.REGISTRY.execute(
            "provider_connect",
            {"name": NAME, "base_url": "http://127.0.0.1:9"},
            mode="do",
        )
        check(bad.status == "ok" and "401" in bad.output,
              f"ошибка провайдера должна объясниться текстом: {bad.output[:100]}")
    finally:
        models_catalog.list_models = saved_list_models
        clean(saved_active, saved_pin)

    print("ЭТАП 11: ПРОВАЙДЕР ИЗ ЧАТА ПРОЙДЕН")


if __name__ == "__main__":
    main()