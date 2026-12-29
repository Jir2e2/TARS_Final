"""Разбор вызовов инструментов из ответа модели (фолбэк без нативных tool_calls)."""

from __future__ import annotations

import json
import re
from typing import Any

JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
RAW_JSON = re.compile(r"^\s*(\{.*\})\s*$", re.DOTALL)


def _load_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _parse_call_obj(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    name = data.get("name") or data.get("tool") or data.get("function")
    args = (
        data.get("arguments")
        if data.get("arguments") is not None
        else data.get("args") or data.get("parameters") or {}
    )
    if isinstance(args, str):
        args = _load_json(args)
    if not isinstance(name, str) or not name:
        return None
    return {"name": name, "arguments": args if isinstance(args, dict) else {}}


def extract_json_calls(text: str) -> list[dict[str, Any]]:
    """Достаёт вызовы инструментов из ```json блоков и сырого JSON."""
    found: list[dict[str, Any]] = []
    for match in JSON_BLOCK.finditer(text or ""):
        data = _load_json(match.group(1))
        call = _parse_call_obj(data)
        if call:
            found.append(call)
    if found:
        return found
    raw = RAW_JSON.match(text or "")
    if raw:
        parsed = _load_json(raw.group(1))
        if isinstance(parsed, dict):
            if isinstance(parsed.get("tool_calls"), list):
                for item in parsed["tool_calls"]:
                    call = _parse_call_obj(item)
                    if call:
                        found.append(call)
                return found
            call = _parse_call_obj(parsed)
            if call:
                found.append(call)
    return found


def strip_json_calls(text: str) -> str:
    """Убирает блоки ```json из ответа, чтобы сырой JSON не показывать."""
    return JSON_BLOCK.sub("", text or "").strip()