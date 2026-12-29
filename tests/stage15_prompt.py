"""Проверка этапа 15: правила автономной работы в системном промпте.

Тест работает без провайдеров модели: промпт собирается функцией
memory.build_system_prompt. Настройка last_prompt_tokens сохраняется перед
прогоном и восстанавливается после.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, memory  # noqa: E402

NEW_RULES = (
    ("NO_ASK_HINT", "НЕ СПРАШИВАЙ РАЗРЕШЕНИЯ"),
    ("RECOVERY_HINT", "ОБХОД ОШИБОК"),
    ("SPEED_MONEY_HINT", "СКОРОСТЬ И ЭКОНОМИЯ"),
    ("WEB_HINT", "АКТУАЛЬНОСТЬ"),
)

OLD_HINTS = (
    ("LIVE_SPEECH_HINT", "ЖИВАЯ РЕЧЬ"),
    ("KB_TOOL_HINT", "knowledge_search"),
    ("COMPACT_HINT", "/compact"),
)


class Checks:
    """Собирает результаты проверок и печатает их по ходу дела."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, condition: bool, message: str) -> bool:
        mark = "ок  " if condition else "ПРОВАЛ"
        print(f"{mark}: {message}")
        if not condition:
            self.failures.append(message)
        return condition


def setting(key: str) -> str | None:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
    return None if row is None else str(row.get("value") or "")


def restore(key: str, value: str | None) -> None:
    if value is None:
        db.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )


def main() -> int:
    checks = Checks()
    saved_tokens = setting("last_prompt_tokens")
    try:
        prompt = memory.build_system_prompt(None, "do")
        for name, phrase in NEW_RULES:
            checks.ok(phrase in prompt, f"промпт содержит правило {name} («{phrase}»)")
        for name, phrase in OLD_HINTS:
            checks.ok(
                phrase in prompt, f"промпт не вытеснил старую подсказку {name}"
            )
        recorded = setting("last_prompt_tokens")
        print(f"last_prompt_tokens: {recorded} из бюджета "
              f"{config.MEMORY_TOKEN_BUDGET}")
        checks.ok(
            recorded is not None and 0 < int(recorded) <= config.MEMORY_TOKEN_BUDGET,
            "last_prompt_tokens в пределах бюджета",
        )
    finally:
        restore("last_prompt_tokens", saved_tokens)

    if checks.failures:
        print("ПРОВАЛ:")
        for item in checks.failures:
            print(f" - {item}")
        return 1
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())