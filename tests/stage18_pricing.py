"""Проверка цен провайдера: таблица model_prices, расход хода и итог чата.

Тест headless: сеть не нужна, запрос списка моделей провайдера отключён
подменой pricing._fetch_provider_prices. Созданные строки удаляются в конце.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, pricing, usage  # noqa: E402

TEST_MODEL = "m1"
NO_PRICE_MODEL = "m9"


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        mark = "ок  " if condition else "ПРОВАЛ"
        try:
            print(f"{mark}: {message}")
        except UnicodeEncodeError:
            # Консоль Windows в cp1251 не знает знака рубля: печатаем без него.
            print(f"{mark}: {message.replace(chr(0x20BD), 'руб.')}")
        if not condition:
            self.failures.append(message)
        return condition


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    checks = Checks()
    saved_fetch = pricing._fetch_provider_prices
    chat_id = 0
    try:
        # Цены из ответа провайдера сохраняются и читаются обратно.
        pricing.save_prices(
            [{"id": TEST_MODEL, "pricing": {"prompt": 1e-05, "completion": 2e-05}}]
        )
        prompt_price, completion_price = pricing.get(TEST_MODEL)
        checks.ok(
            abs(prompt_price - 1e-05) < 1e-15
            and abs(completion_price - 2e-05) < 1e-15,
            f"get({TEST_MODEL}) вернул цены {prompt_price}, {completion_price}",
        )

        expected = 1000 * 1e-05 + 500 * 2e-05
        value = pricing.cost(TEST_MODEL, 1000, 500)
        checks.ok(
            abs(value - expected) < 1e-9,
            f"cost({TEST_MODEL}, 1000, 500) = {value}, ждали {expected}",
        )

        # Формат рублей: запятая и значок ₽.
        text = pricing.format(12.34)
        checks.ok("12,34" in text and "₽" in text, f"format(12.34) = {text}")
        small = pricing.format(0.004)
        checks.ok("меньше 0,01" in small, f"format(0.004) = {small}")
        checks.ok(pricing.format(0) == "0,00 ₽", f"format(0) = {pricing.format(0)}")

        # Модель без цены: расход ноль, сеть не трогаем.
        pricing._fetch_provider_prices = lambda: {}
        checks.ok(pricing.get(NO_PRICE_MODEL) == (0.0, 0.0),
                  f"get({NO_PRICE_MODEL}) без цены дал ноль")
        checks.ok(pricing.cost(NO_PRICE_MODEL, 100000, 100000) == 0.0,
                  "стоимость по модели без цены равна 0")
        pricing._fetch_provider_prices = saved_fetch

        # Итог чата: cost и cost_text в сводке контекста.
        chat_id = db.execute(
            "INSERT INTO chats (title) VALUES (?)", ("проверка цен",)
        )
        usage.record(
            chat_id,
            {"prompt": 1000, "completion": 500, "reasoning": 0, "total": 1500},
            TEST_MODEL,
        )
        info = usage.context_info(chat_id)
        checks.ok("cost" in info and "cost_text" in info,
                  f"context_info вернул {sorted(info)}")
        checks.ok(abs(float(info["cost"]) - expected) < 1e-9,
                  f"cost чата = {info['cost']}")
        checks.ok("₽" in str(info["cost_text"]),
                  f"cost_text чата = {info['cost_text']}")

        # Стоимость хода для события usage: рубли и текст рядом.
        turn = usage.turn_cost(
            TEST_MODEL, {"prompt": 1000, "completion": 500, "total": 1500}
        )
        checks.ok(abs(turn["cost"] - expected) < 1e-9
                  and "₽" in turn["cost_text"],
                  f"turn_cost = {turn}")
    finally:
        pricing._fetch_provider_prices = saved_fetch
        if chat_id:
            db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
            db.execute("DELETE FROM chat_usage WHERE chat_id = ?", (chat_id,))
            db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        for model_id in (TEST_MODEL, NO_PRICE_MODEL):
            db.execute("DELETE FROM model_prices WHERE model_id = ?", (model_id,))

    if checks.failures:
        print("ПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())