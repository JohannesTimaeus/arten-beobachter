"""NiceGUI-Entry-Point für species_in_media.

Liest Secrets (.env oder ``os.environ`` für HuggingFace-Spaces), öffnet
den geteilten HTTP-Client beim Start, schließt ihn beim Shutdown,
registriert die Seiten und startet ``ui.run``.

Lokaler Start:
    python app_nicegui.py
"""

from __future__ import annotations

import os
from pathlib import Path

from nicegui import app, ui

from api.http_client import close_client, init_client
from ui.pages        import register_pages


_ENV_FILE = Path(__file__).parent / ".env"


def _load_env() -> dict[str, str]:
    """Reihenfolge: ``os.environ`` (HF Secrets) als Basis, dann ``.env`` überschreibt lokal."""
    env: dict[str, str] = dict(os.environ)
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


ENV = _load_env()


@app.on_startup
async def _startup():
    init_client()


@app.on_shutdown
async def _shutdown():
    await close_client()


register_pages(ENV)


if __name__ in {"__main__", "__mp_main__"}:
    # HuggingFace-Spaces-konformer Port: 7860. Lokal auch frei wählbar.
    ui.run(
        title="Arten in den Medien",
        favicon="📰",
        port=int(os.environ.get("PORT", 8088)),
        host="0.0.0.0",
        reload=False,
        storage_secret=os.environ.get("STORAGE_SECRET", "dev-secret-change-me"),
        show=False,
    )
