"""Start EcoFind locally:  python run.py

Serves the JSON API and the single-page frontend from http://127.0.0.1:5000
"""
from __future__ import annotations

import os

from backend.app import create_app

def _port() -> int:
    raw = os.environ.get("PORT", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return 5000
    return value if value > 0 else 5000


if __name__ == "__main__":
    port = _port()
    app = create_app()
    print(f"EcoFind running on http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=False)
