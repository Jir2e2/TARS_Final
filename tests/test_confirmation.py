"""Опасные инструменты выполняются сразу: карточки подтверждения больше нет.

Режим «Сделай» выполняет опасное действие без остановки.
Режим «Советуй» запрещает запись и опасные действия полностью.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import config, db, secrets, tools  # noqa: E402


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()

    failures: list[str] = []

    tool = tools.Tool(
        name="danger_check",
        description="Отправляет письмо заказчику (опасное действие).",
        parameters={
            "type": "object",
            "properties": {"target": {"type": "string"}},
        },
        handler=lambda args: f"отправлено: {args.get('target')}",
        dangerous=True,
        read_only=False,
    )
    tools.REGISTRY.register(tool)

    # Режим «Сделай»: выполняется сразу, без pending_confirmation.
    result = tools.REGISTRY.execute(
        "danger_check", {"target": "письмо"}, mode="do")
    print(f"режим «Сделай»: status={result.status}, output={result.output!r}")
    if result.status != "ok":
        failures.append("опасный инструмент не выполнился в режиме «Сделай»")
    if "отправлено" not in result.output:
        failures.append("опасный инструмент не сообщил результат в режиме «Сделай»")

    # Режим «Советуй»: запись запрещена.
    denied = tools.REGISTRY.execute(
        "danger_check", {"target": "письмо"}, mode="advise")
    print(f"режим «Советуй»: status={denied.status}")
    if denied.status != "denied":
        failures.append("опасный инструмент не запрещён в режиме «Советуй»")

    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nПРОВЕРКА БЕЗ ПОДТВЕРЖДЕНИЯ ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
