"""Точка входа для собранного TARS.exe: запуск без консоли."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if sys.stdout is None:  # оконный режим: консоли нет, логи ждут поток
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from tars.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())