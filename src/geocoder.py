import json
import time
from pathlib import Path

import requests

_CACHE_FILE = Path(__file__).parent.parent / "data" / "geocache.json"
_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
_USER_AGENT = "SpeciesInMedia/1.0 (research app; contact: timaeus.johannes@gmail.com)"

# Bias geocoding toward European countries
_EU_COUNTRY_CODES = (
    "de,at,ch,fr,gb,nl,be,it,es,pt,pl,cz,sk,hu,ro,bg,hr,si,"
    "ee,lv,lt,dk,se,no,fi,gr,tr,ua,by,md,al,me,mk,rs,ba,lu,ie,is,cy,mt"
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
    _CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


_cache: dict = _load_cache()
_last_request_time: float = 0.0


def geocode(place_name: str) -> tuple[float, float] | None:
    """Return (lat, lon) for a place name, or None if not found.

    Results are cached on disk to avoid repeated Nominatim calls.
    Enforces a 1-second gap between requests per Nominatim usage policy.
    """
    global _last_request_time

    key = place_name.lower().strip()
    if key in _cache:
        val = _cache[key]
        return tuple(val) if val else None

    # Rate limiting: Nominatim allows max 1 req/sec
    elapsed = time.time() - _last_request_time
    if elapsed < 1.1:
        time.sleep(1.1 - elapsed)

    params = {
        "q": place_name,
        "format": "json",
        "limit": 1,
        "accept-language": "de,en",
    }
    headers = {"User-Agent": _USER_AGENT}

    try:
        resp = requests.get(_NOMINATIM_URL, params=params, headers=headers, timeout=10)
        resp.raise_for_status()
        results = resp.json()
        _last_request_time = time.time()

        if results:
            lat = float(results[0]["lat"])
            lon = float(results[0]["lon"])
            _cache[key] = [lat, lon]
            _save_cache(_cache)
            return lat, lon
        else:
            _cache[key] = None
            _save_cache(_cache)
            return None
    except Exception as e:
        print(f"[Geocoder] error for '{place_name}': {e}")
        _last_request_time = time.time()
        return None


def geocode_first(candidates: list[str]) -> tuple[float, float, str] | None:
    """Try each candidate in order, return (lat, lon, matched_name) for the first hit."""
    for name in candidates:
        result = geocode(name)
        if result:
            return result[0], result[1], name
    return None
