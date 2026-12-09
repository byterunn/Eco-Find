"""Educational content for the "Make Greener Choices" section."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LEARN_FILE = Path(__file__).resolve().parent.parent / "data" / "learn.json"


@lru_cache(maxsize=1)
def load_learn() -> dict:
    return json.loads(LEARN_FILE.read_text(encoding="utf-8"))
