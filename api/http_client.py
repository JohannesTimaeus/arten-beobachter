"""Geteilter httpx.AsyncClient für alle API-Aufrufe.

Wird in app.py beim Start initialisiert (``init_client``) und beim Shutdown
geschlossen (``close_client``). Alle ``api/*``-Module greifen über ``get_client``
auf die gleiche Connection-Pool-Instanz zu.
"""

from __future__ import annotations

import httpx

# Default-Header: Nominatim und einige RSS-Feeds blockieren leere User-Agents.
USER_AGENT = (
    "species_in_media/1.0 (+https://huggingface.co/spaces/Sueamit/species-noticias)"
)
DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)

_client: httpx.AsyncClient | None = None


def init_client() -> httpx.AsyncClient:
    """Erstelle den globalen Client (idempotent). Aufruf im NiceGUI-Startup-Hook."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            http2=True,
            timeout=DEFAULT_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        )
    return _client


async def close_client() -> None:
    """Schließe den Client beim Shutdown."""
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def get_client() -> httpx.AsyncClient:
    """Hole den aktiven Client. Initialisiert ihn lazy, falls noch nicht geschehen
    (nützlich für Tests und Skripte außerhalb der NiceGUI-Lifecycle-Hooks)."""
    if _client is None or _client.is_closed:
        return init_client()
    return _client
