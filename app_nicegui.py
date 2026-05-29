"""NiceGUI-Entry-Point für species_in_media (Arten-Beobachter).

Liest Secrets (.env oder ``os.environ`` für HuggingFace-Spaces), öffnet
den geteilten HTTP-Client beim Start, schließt ihn beim Shutdown,
registriert die Seiten, hängt PWA-Manifest + Service-Worker in den
HTML-Head ein und startet ``ui.run``.

Lokaler Start:
    python app_nicegui.py
"""

from __future__ import annotations

import os
from pathlib import Path

from nicegui import app, ui

from api.geocoder    import flush_cache as flush_geocache
from api.http_client import close_client, init_client
from services         import hub_cache
from ui.pages        import register_pages


_ROOT     = Path(__file__).parent
_ENV_FILE = _ROOT / ".env"
_STATIC   = _ROOT / "static"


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


# Eigene JS/CSS-Helper + PWA-Dateien unter /static/ ausliefern.
app.add_static_files("/static", str(_STATIC))


# ── PWA-Head-Tags + Service-Worker-Registrierung ───────────────────────────────
# Wird in jedem @ui.page-HTML-Dokument ausgeliefert.
ui.add_head_html("""
<link rel="manifest" href="/static/manifest.json">
<meta name="theme-color" content="#1565c0">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Arten-Beobachter">
<link rel="apple-touch-icon" href="/static/icons/icon-180.png">
<link rel="icon" type="image/png" sizes="32x32" href="/static/icons/favicon-32.png">
<link rel="icon" type="image/png" sizes="64x64" href="/static/icons/favicon-64.png">
<script>
if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
        navigator.serviceWorker
            .register('/static/service-worker.js', { scope: '/' })
            .catch(function (err) { console.warn('SW-Registrierung fehlgeschlagen:', err); });
    });
}
</script>
""", shared=True)


ENV = _load_env()


@app.on_startup
async def _startup():
    init_client()
    # Persistenten Cache vom HF Hub Dataset ziehen, falls Token da ist.
    # Schlägt das fehl, läuft die App trotzdem an — wir leben dann mit
    # dem lokalen Stand. Ergebnis loggen, damit man im Server-Output
    # sieht warum der Cache leer ist.
    res = await hub_cache.pull()
    print(f"[hub_cache] pull: {res}")


@app.on_shutdown
async def _shutdown():
    # Geocache bei Shutdown sicher rausschreiben (sonst gehen die letzten
    # bis zu _FLUSH_EVERY neuen Cache-Einträge verloren).
    flush_geocache()
    await close_client()


register_pages(ENV)


if __name__ in {"__main__", "__mp_main__"}:
    # HuggingFace Docker Spaces erwarten Port 7860; lokal nehmen wir 8088.
    port = int(os.environ.get("PORT", 7860 if os.environ.get("SPACE_ID") else 8088))
    ui.run(
        title="Arten-Beobachter",
        favicon="/static/icons/favicon-64.png",
        port=port,
        host="0.0.0.0",
        reload=False,
        storage_secret=os.environ.get("STORAGE_SECRET", "dev-secret-change-me"),
        show=False,
    )
