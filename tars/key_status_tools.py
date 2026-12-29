"""Инструмент чата: состояние API-ключа провайдера (остаток, credits).

Программа следит за ключом сама, поэтому инструмент показывает последние
точные цифры и объясняет, что делать, если баланс израсходован. Значение
ключа не печатается: только маска и цифры остатка.
"""

from __future__ import annotations

from typing import Any

from . import key_watch


def provider_status(args: dict[str, Any] | None = None) -> str:
    """Отчёт по ключу провайдера: остаток лимита, credits, предупреждение."""
    args = args or {}
    force = bool(args.get("force"))
    state = key_watch.status(force=force)
    if not state.get("ok"):
        return str(state.get("message") or "Состояние ключа неизвестно.")
    name = str(state.get("name") or "").strip() or "провайдера"
    reset = str(state.get("limit_reset") or "").strip()
    line = (
        f"Ключ «{name}»: израсходовано {key_watch.money(state.get('usage'))} "
        f"из {key_watch.money(state.get('limit'))} рублей "
        f"{key_watch.period_word(reset)}"
    )
    if reset:
        line += f" (сброс: {reset})"
    line += (
        f", остаток {key_watch.money(state.get('remaining'))} рублей; "
        f"бонусных рублей: {key_watch.money(state.get('credits'))}."
    )
    warning = key_watch.warning(state)
    if warning:
        return f"{line} {warning}"
    return f"{line} Запас в порядке."


TOOLS = (
    {
        "name": "provider_status",
        "description": (
            "Показывает состояние API-ключа провайдера: остаток лимита, "
            "credits, активность ключа и предупреждение, если баланс "
            "израсходован. Примеры фраз: «какой статус ключа?», «проверь "
            "баланс», «проверь ключ». Параметр force=true проверяет ключ у "
            "провайдера сразу, иначе берётся последняя проверка программы."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "force": {
                    "type": "boolean",
                    "description": "true - опросить провайдера сразу, "
                                   "не из кэша программы",
                },
            },
        },
        "handler": provider_status,
        "dangerous": False,
        "read_only": True,
    },
)