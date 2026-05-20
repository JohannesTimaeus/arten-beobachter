"""Async Geocoding via Photon (Komoot) — schneller Nominatim-Ersatz.

Photon ist ein freier OSM-basierter Geocoding-Dienst von Komoot
(https://photon.komoot.io). Anders als Nominatim hat er kein hartes
1-Request/Sekunde-Limit — wir bleiben aber höflich bei ca. 200 ms
Mindestabstand (≈ 5 req/s), seriell über ein asyncio.Lock.

Cache-Format (data/geocache.json) ist unverändert:
``{"<lowercased_query>": [lat, lon]}``  oder  ``null`` für negative Treffer.
Damit funktionieren bestehende 3 000+ Cache-Einträge weiter.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from .http_client import get_client

_CACHE_FILE = Path(__file__).parent.parent / "data" / "geocache.json"

# Photon-Endpunkt (komoot-hosted; OSM-Lizenz)
_PHOTON_URL = "https://photon.komoot.io/api"

# Höflichkeitspause zwischen Live-Anfragen. Photon kennt offiziell kein
# strenges Limit, in der Praxis sind 5 req/s problemlos.
_MIN_GAP_S = 0.20

_USER_AGENT = (
    "SpeciesInMedia/1.0 "
    "(https://huggingface.co/spaces/Sueamit/Arten-Beobachter; "
    "contact: timaeus.johannes@gmail.com)"
)


def _load_cache() -> dict:
    if _CACHE_FILE.exists():
        try:
            return json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_cache(cache: dict) -> None:
    _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _CACHE_FILE.with_suffix(_CACHE_FILE.suffix + ".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_CACHE_FILE)


_cache: dict = _load_cache()
_last_request_time: float = 0.0
_rate_lock = asyncio.Lock()

# Cache-Schreibvorgänge bündeln: nicht nach jedem Treffer flushen, sondern
# alle ``_FLUSH_EVERY`` neuen Einträge. Vor Programmende sollte einmal
# ``flush_cache`` aufgerufen werden (siehe app.on_shutdown).
_FLUSH_EVERY = 20
_dirty_count = 0


def flush_cache() -> None:
    """Schreibe ausstehende Änderungen auf die Platte."""
    global _dirty_count
    if _dirty_count:
        _save_cache(_cache)
        _dirty_count = 0


async def geocode(place_name: str) -> tuple[float, float] | None:
    """Return (lat, lon) for a place name, or None if not found.

    Cache-Hits umgehen das Rate-Limit. Nur echte Photon-Calls werden
    via Lock serialisiert mit ~200 ms Mindestabstand.
    """
    global _last_request_time, _dirty_count

    key = place_name.lower().strip()
    if not key:
        return None
    if key in _cache:
        val = _cache[key]
        return tuple(val) if val else None

    async with _rate_lock:
        # Mindestabstand wahren
        elapsed = time.time() - _last_request_time
        if elapsed < _MIN_GAP_S:
            await asyncio.sleep(_MIN_GAP_S - elapsed)

        # Photon-Parameter:
        # - q:    Suchstring
        # - limit: nur ein Treffer
        # - lang:  bevorzugt deutschsprachige Treffer; Photon fällt auf
        #          en zurück, wenn de nicht verfügbar
        params = {
            "q":     place_name,
            "limit": 1,
            "lang":  "de",
        }
        headers = {"User-Agent": _USER_AGENT}

        try:
            resp = await get_client().get(
                _PHOTON_URL, params=params, headers=headers, timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            _last_request_time = time.time()

            features = data.get("features") or []
            if features:
                coords = features[0].get("geometry", {}).get("coordinates")
                if coords and len(coords) >= 2:
                    # Photon liefert [lon, lat] — wir speichern [lat, lon]
                    lon, lat = float(coords[0]), float(coords[1])
                    _cache[key] = [lat, lon]
                    _dirty_count += 1
                    if _dirty_count >= _FLUSH_EVERY:
                        flush_cache()
                    return lat, lon

            # Kein Treffer → negativen Eintrag setzen, damit wir nicht
            # wiederholt anfragen.
            _cache[key] = None
            _dirty_count += 1
            if _dirty_count >= _FLUSH_EVERY:
                flush_cache()
            return None

        except Exception as e:
            print(f"[Photon] error for '{place_name}': {e}")
            _last_request_time = time.time()
            return None


async def geocode_first(candidates: list[str]) -> tuple[float, float, str] | None:
    """Probiere Kandidaten in Reihenfolge; gib (lat, lon, matched_name) für ersten Treffer."""
    for name in candidates:
        result = await geocode(name)
        if result:
            return result[0], result[1], name
    return None
