"""Маршруты первого запуска: мастер настройки, его проверки и флаг."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import config, db, errors

router = APIRouter(tags=["setup"])

FLAG_KEY = "onboarding_done"

LINKS = {
    "keys": "#/settings/keys",
    "providers": "#/settings/providers",
    "org": "#/settings/org",
    "stamps": "#/settings/stamps",
    "mail": "#/settings/mail",
}
LINK_TITLES = {
    "keys": "Настройки → Ключи",
    "providers": "Настройки → Провайдеры и модели",
    "org": "Настройки → Организация",
    "stamps": "Настройки → Печать и подпись",
    "mail": "Настройки → Почта",
}


def _flag() -> bool:
    row = db.fetch_one("SELECT value FROM settings WHERE key = ?", (FLAG_KEY,))
    return str((row or {}).get("value") or "") == "1"


def _set_flag(value: bool) -> None:
    db.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        (FLAG_KEY, "1" if value else "0"),
    )


@router.get("/setup/onboarding")
def onboarding_state() -> dict[str, Any]:
    """Состояние онбординга: пройден ли и что уже заполнено."""
    from .. import orgcard, secrets

    org = orgcard.get()
    filled = [key for key, value in org.items() if str(value or "").strip()]
    return {
        "ok": True,
        "done": _flag(),
        "state": {
            "org_fields": len(filled),
            "keys": secrets.secret_names_status(),
            "model": db.fetch_one(
                "SELECT value FROM settings WHERE key = 'model_id'") or {},
        },
    }


@router.post("/setup/onboarding")
def onboarding_done(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Помечает онбординг пройденным. Повторно не показывается."""
    value = (payload or {}).get("done", True)
    _set_flag(bool(value))
    return {"ok": True, "done": _flag(), "version": config.APP_VERSION}


@router.get("/setup/checklist")
def checklist() -> dict[str, Any]:
    """Список того, что нужно заполнить перед работой."""
    from .. import orgcard, secrets, stamps

    org = orgcard.get()
    keys = {item["name"]: item["filled"] for item in secrets.secret_names_status()}
    stamp_state = stamps.state()
    return {
        "ok": True,
        "items": [
            {"id": "model", "title": "Модель выбрана", "done": True},
            {"id": "org", "title": "Реквизиты ИП заполнены",
             "done": bool([k for k, v in org.items() if str(v or "").strip()])},
            {"id": "stamp", "title": "Печать и подпись загружены",
             "done": all(stamp_state.get(kind) for kind in ("stamp", "signature"))},
            {"id": "keys", "title": "Ключи сохранены",
             "done": bool(keys.get("ROUTERAI_API_KEY"))},
            {"id": "phone", "title": "Телефон подключён", "done": False},
        ],
    }


CHECK_IDS = ("internet", "provider", "model", "rostender", "mail", "org", "stamps")


def _item(
    check_id: str,
    title: str,
    level: str,
    message: str,
    hint: str = "",
    fix: str = "",
    link: str = "",
    link_title: str = "",
    live: bool = False,
    required: bool = True,
) -> dict[str, Any]:
    """Одна проверка мастера: статус, объяснение и готовое решение."""
    return {
        "id": check_id,
        "title": title,
        "hint": hint,
        "level": level,
        "message": message,
        "fix": fix,
        "link": link,
        "link_title": link_title,
        # live проверка ходит в сеть по кнопке «Проверить лимит».
        "live": live,
        "required": required,
    }


def _check_internet() -> dict[str, Any]:
    """Связь с интернетом: готовая проверка из диагностики."""
    from .routes_diag import _check_internet as diag_internet

    base = diag_internet()
    return _item(
        "internet",
        "Интернет",
        base["level"],
        base["message"],
        hint="Без интернета программа не отвечает на вопросы и не ищет закупки.",
        fix=base.get("hint") or "",
        link=LINKS["keys"] if not base["ok"] else "",
        link_title=LINK_TITLES["keys"] if not base["ok"] else "",
    )


def _check_provider() -> dict[str, Any]:
    """Провайдер моделей: ключ на месте и список моделей отдаётся."""
    from .. import models_catalog, providers

    row = models_catalog.active_provider()
    if row is None:
        return _item(
            "provider",
            "Провайдер моделей",
            "error",
            "Провайдер не добавлен.",
            hint="Провайдер отдаёт список моделей и отвечает на вопросы.",
            fix="Откройте «Провайдеры и модели» и добавьте провайдера.",
            link=LINKS["providers"],
            link_title=LINK_TITLES["providers"],
        )
    title = f"Ключ провайдера {row['name']}"
    if not models_catalog.provider_key(row):
        return _item(
            "provider",
            title,
            "error",
            "Ключ провайдера не задан.",
            hint="Ключ провайдера лежит в «Настройки → Ключи». Само значение "
                 "программа не показывает, только маску.",
            fix="Ключа нет — вставьте ключ в «Настройки → Ключи» "
                "и нажмите «Сохранить ключ».",
            link=LINKS["keys"],
            link_title=LINK_TITLES["keys"],
        )
    cached = db.fetch_all(
        "SELECT model_id FROM models WHERE provider_id = ? LIMIT 1", (row["id"],)
    )
    if not cached:
        # Кэш пуст: один запрос списка моделей, как в проверке провайдера.
        try:
            models = providers.list_models(row)
        except Exception as exc:  # noqa: BLE001 - текст ошибки переводим в русский
            return _item(
                "provider",
                f"Провайдер {row['name']}",
                "error",
                errors.handle(exc, "модели"),
                hint="Ключ провайдера отклоняют или провайдер не отвечает.",
                fix="Проверьте интернет и ключ, затем нажмите «Проверить» ещё раз.",
                link=LINKS["providers"],
                link_title=LINK_TITLES["providers"],
            )
        return _item(
            "provider",
            f"Провайдер {row['name']}",
            "ok",
            f"Провайдер ответил списком моделей: {len(models)} моделей.",
            hint="Модели подтянулись от провайдера сами.",
        )
    count = int(db.fetch_one(
        "SELECT COUNT(*) AS n FROM models WHERE provider_id = ?", (row["id"],)
    )["n"])
    return _item(
        "provider",
        f"Провайдер {row['name']}",
        "ok",
        f"Ключ на месте, кэш списка моделей: {count} моделей.",
        hint="Список моделей уже загружен: сеть зря не тревожим.",
    )


def _check_model() -> dict[str, Any]:
    """Модель по умолчанию есть в кэше провайдера."""
    from .. import models_catalog

    model_id = models_catalog.current_model_id()
    cached = db.fetch_one(
        "SELECT model_id FROM models WHERE model_id = ?", (model_id,)
    )
    if cached:
        return _item(
            "model",
            "Модель по умолчанию",
            "ok",
            f"Модель {model_id} есть в списке провайдера.",
            hint="Этой моделью программа отвечает, пока вы не выберете другую.",
        )
    return _item(
        "model",
        "Модель по умолчанию",
        "warn",
        f"Модели {model_id} нет в списке провайдера.",
        hint="Список моделей загружается с первого шага.",
        fix="Нажмите «Проверить» на шаге 1, затем выберите модель из списка.",
        link=LINKS["providers"],
        link_title=LINK_TITLES["providers"],
    )


def _check_rostender() -> dict[str, Any]:
    """Ключ РосТендера: только наличие. Лимит тратится по кнопке."""
    from .. import rostender, secrets

    state = {item["name"]: item for item in secrets.secret_names_status()}
    item = state.get("ROSTENDER_API_KEY", {})
    if not item.get("filled"):
        return _item(
            "rostender",
            "Ключ РосТендера",
            "warn",
            "Ключ РосТендера не задан.",
            hint="Ключ нужен для поиска закупок и скачивания документов.",
            fix="Добавьте ключ РосТендера в «Настройки → Ключи».",
            link=LINKS["keys"],
            link_title=LINK_TITLES["keys"],
            required=False,
        )
    limits = rostender.CLIENT.daily or {}
    message = f"Ключ сохранён {item.get('mask') or '***'}."
    if limits.get("remaining") is not None:
        message += (f" Осталось запросов на сегодня: {limits['remaining']}. "
                    "Лимит обновится "
                    f"{limits.get('resets_at') or 'в 00:00 по московскому времени'}.")
    return _item(
        "rostender",
        "Ключ РосТендера",
        "ok",
        message,
        hint="Лимит проверяется по кнопке «Проверить лимит»: мастер не тратит "
             "запросы сам.",
        live=True,
        required=False,
    )


def _check_mail() -> dict[str, Any]:
    """Почта Яндекс: адрес и пароль приложения заданы."""
    from .. import secrets

    state = {item["name"]: item for item in secrets.secret_names_status()}
    missing = [name for name in ("YANDEX_EMAIL", "YANDEX_APP_PASSWORD")
               if not state.get(name, {}).get("filled")]
    if missing:
        names = {"YANDEX_EMAIL": "адрес Яндекс.Почты",
                 "YANDEX_APP_PASSWORD": "пароль приложения"}
        return _item(
            "mail",
            "Почта Яндекс",
            "warn",
            "Не заполнено: " + ", ".join(names[name] for name in missing) + ".",
            hint="Почта нужна, чтобы отправлять документы и отчёты.",
            fix="Заполните адрес и пароль приложения в «Настройки → Почта».",
            link=LINKS["mail"],
            link_title=LINK_TITLES["mail"],
            required=False,
        )
    return _item(
        "mail",
        "Почта Яндекс",
        "ok",
        "Адрес и пароль приложения сохранены.",
        hint="Документы и отчёты уходят письмом.",
        required=False,
    )


def _check_org() -> dict[str, Any]:
    """Реквизиты организации: ИНН и остальные поля."""
    from .. import orgcard

    filled = orgcard.filled()
    if not filled:
        return _item(
            "org",
            "Реквизиты организации",
            "warn",
            "Реквизиты не заполнены.",
            hint="Реквизиты ИП программа вставляет в документы сама.",
            fix="Заполните ИНН и реквизиты в «Настройки → Организация». "
                "Карточку можно заполнить из фото документа.",
            link=LINKS["org"],
            link_title=LINK_TITLES["org"],
            required=False,
        )
    if not filled.get("inn"):
        return _item(
            "org",
            "Реквизиты организации",
            "warn",
            "Заполнены не все реквизиты, ИНН не указан.",
            hint="Без ИНН документы не пройдут проверку.",
            fix="Допишите ИНН в «Настройки → Организация».",
            link=LINKS["org"],
            link_title=LINK_TITLES["org"],
            required=False,
        )
    return _item(
        "org",
        "Реквизиты организации",
        "ok",
        f"Реквизиты заполнены, полей: {len(filled)}.",
        hint="Документы собираются с этими реквизитами.",
        required=False,
    )


def _check_stamps() -> dict[str, Any]:
    """Печать и подпись загружены."""
    from .. import stamps

    state = stamps.state()
    stamp = state.get("stamp") or state.get("both")
    sign = state.get("signature") or state.get("both")
    if stamp and sign:
        return _item(
            "stamps",
            "Печать и подпись",
            "ok",
            "Печать и подпись загружены.",
            hint="Картинки вставляются в документы на место М.П. и подписи.",
            required=False,
        )
    missing = []
    if not stamp:
        missing.append("печать")
    if not sign:
        missing.append("подпись")
    return _item(
        "stamps",
        "Печать и подпись",
        "warn",
        "Не загружено: " + " и ".join(missing) + ".",
        hint="Подходит фото скана: белый фон бумаги программа убирает сама.",
        fix="Загрузите печать в «Настройки → Печать и подпись»: PNG, JPG, "
            "PDF или DOCX.",
        link=LINKS["stamps"],
        link_title=LINK_TITLES["stamps"],
        required=False,
    )


def _run_check(check_id: str) -> dict[str, Any]:
    """Выполняет одну проверку по имени."""
    builders = {
        "internet": _check_internet,
        "provider": _check_provider,
        "model": _check_model,
        "rostender": _check_rostender,
        "mail": _check_mail,
        "org": _check_org,
        "stamps": _check_stamps,
    }
    builder = builders.get(check_id)
    if builder is None:
        raise errors.TarsError(
            "Неизвестная проверка мастера настройки.", step="мастер настройки"
        )
    return builder()


def _summary(checks: list[dict[str, Any]]) -> dict[str, Any]:
    missing = [
        {"id": item["id"], "title": item["title"], "level": item["level"]}
        for item in checks
        if item["level"] != "ok"
    ]
    ready = all(
        item["level"] == "ok" for item in checks if item["required"]
    )
    return {"ready": ready, "missing": missing}


@router.get("/setup/checks")
def setup_checks(id: str = "") -> dict[str, Any]:
    """Проверки мастера настройки: связь, ключи, модель, реквизиты, печать."""
    wanted = (id or "").strip()
    if wanted:
        checks = [_run_check(wanted)]
    else:
        checks = [_run_check(name) for name in CHECK_IDS]
    result = {"ok": True, "done": _flag(), "version": config.APP_VERSION}
    result.update(_summary(checks))
    result["checks"] = checks
    return result


@router.post("/setup/wizard-done")
def wizard_done() -> dict[str, Any]:
    """Помечает мастер настройки пройденным и закрывает его."""
    _set_flag(True)
    return {"ok": True, "done": _flag(), "version": config.APP_VERSION}