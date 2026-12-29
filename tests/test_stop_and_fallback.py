"""РџСЂРѕРІРµСЂРєР° В«РЎС‚РѕРїВ» Рё С„РѕР»Р±СЌРє-РїРµСЂРµС…РІР°С‚Р° РІС‹Р·РѕРІРѕРІ РёРЅСЃС‚СЂСѓРјРµРЅС‚Р° Р±РµР· РѕР±СЂР°С‰РµРЅРёСЏ Рє API."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    agent,
    config,
    db,
    providers,
    secrets,
    toolcalls,
    tools,
)


class FakeChat:
    """РџРѕРґРјРµРЅСЏРµС‚ providers.chat: РѕС‚РІРµС‡Р°РµС‚ РїРѕС‚РѕРєРѕРј СЃ РїР°СѓР·Р°РјРё."""

    def __init__(self, reply: str, chunks: int = 40):
        self.reply = reply
        self.chunks = chunks

    def __call__(self, provider, model, messages, **kwargs):
        stop = kwargs.get("stop")
        on_event = kwargs.get("on_event")
        piece = max(1, len(self.reply) // self.chunks)
        text = ""
        for index in range(self.chunks):
            if stop is not None and stop.is_set():
                break
            time.sleep(0.05)
            part = self.reply[index * piece : (index + 1) * piece]
            text += part
            if on_event:
                on_event({"type": "delta", "text": part})
        return providers.ChatResult(text=text, model=model, finish_reason="stop")


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    
    failures = []

    real_chat = providers.chat
    providers.chat = FakeChat("С„Р°РєРѕРІС‹Р№ " * 400)  # type: ignore[assignment]
    try:
        chat_id = db.execute("INSERT INTO chats (title) VALUES (?)", ("СЃС‚РѕРї",))
        events: list[dict] = []
        worker = threading.Thread(
            target=agent.run_chat,
            args=(chat_id, "РќР°РїРёС€Рё РґР»РёРЅРЅС‹Р№ С‚РµРєСЃС‚", events.append),
            daemon=True,
        )
        worker.start()
        time.sleep(0.6)
        agent.request_stop(chat_id)
        worker.join(timeout=30)
        kinds = [item["type"] for item in events]
        print(f"СЃРѕР±С‹С‚РёСЏ: {kinds[:5]} ... {kinds[-3:]}")
        message = next(
            (item for item in events if item["type"] == "message"), {}
        ).get("content", "")
        print(f"РёС‚РѕРі: {message[:60]!r}")
        if "РґР»РёРЅРЅС‹Р№" in message.lower() and "РѕСЃС‚Р°РЅРѕРІР»РµРЅР°" not in message:
            failures.append("В«РЎС‚РѕРїВ» РЅРµ РїСЂРµСЂРІР°Р» РіРµРЅРµСЂР°С†РёСЋ")
        if not worker.is_alive() and kinds and kinds[-1] != "done":
            failures.append("РїРѕС‚РѕРє РЅРµ Р·Р°РєСЂС‹Р»СЃСЏ СЃРѕР±С‹С‚РёРµРј done")

        parser = [
            {
                "РІ Р±Р»РѕРєРµ ```json": 'Р’С‹РїРѕР»РЅСЏСЋ.\n```json\n{"name": "memory_list_rules"}```',
                "СЃС‹СЂРѕР№ JSON": '{"name": "memory_list_rules", "arguments": {}}',
                "СЃРїРёСЃРѕРє tool_calls": '{"tool_calls": [{"name": "memory_list_rules"}]}',
                "РЅРµ РІС‹Р·РѕРІ": 'РџСЂРѕСЃС‚Рѕ С‚РµРєСЃС‚ Р±РµР· JSON.',
            }
        ]
        for label, text in parser[0].items():
            found = toolcalls.extract_json_calls(text)
            print(f"{label}: {found}")
            if label == "РЅРµ РІС‹Р·РѕРІ" and found:
                failures.append("РѕР±С‹С‡РЅС‹Р№ С‚РµРєСЃС‚ РїСЂРёРЅСЏС‚ Р·Р° РІС‹Р·РѕРІ РёРЅСЃС‚СЂСѓРјРµРЅС‚Р°")
            if label != "РЅРµ РІС‹Р·РѕРІ" and not found:
                failures.append(f"РЅРµ СЂР°Р·РѕР±СЂР°РЅ РІС‹Р·РѕРІ: {label}")

        clean = toolcalls.strip_json_calls('РўРµРєСЃС‚.\n```json\n{"name": "x"}\n```')
        print(f"РѕС‡РёСЃС‚РєР° РѕС‚РІРµС‚Р°: {clean!r}")
        if "json" in clean or "{" in clean:
            failures.append("Р±Р»РѕРє ```json РѕСЃС‚Р°Р»СЃСЏ РІ РѕС‚РІРµС‚Рµ")
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
        db.execute("DELETE FROM chats WHERE title = 'СЃС‚РѕРї'")
        db.execute("DELETE FROM messages")

    registry_result = tools.REGISTRY.execute(
        "РЅРµС‚ С‚Р°РєРѕРіРѕ РёРЅСЃС‚СЂСѓРјРµРЅС‚Р°", {}, mode="do"
    )
    print(f"РЅРµРёР·РІРµСЃС‚РЅС‹Р№ РёРЅСЃС‚СЂСѓРјРµРЅС‚: {registry_result.status}")
    if registry_result.status != "error":
        failures.append("РЅРµРёР·РІРµСЃС‚РЅС‹Р№ РёРЅСЃС‚СЂСѓРјРµРЅС‚ РЅРµ РІРµСЂРЅСѓР» РѕС€РёР±РєСѓ")

    if failures:
        print("\nРџР РћР’РђР›:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nSTOP-FALLBACK OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
