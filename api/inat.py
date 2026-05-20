"""Async iNaturalist v1 client.

Strukturell identisch zu ``src/inat_client.py``, aber httpx.AsyncClient statt
``requests``. ``to_rows()`` ist unverändert übernommen (reine Daten-
Transformation, kein I/O).
"""

from __future__ import annotations

import asyncio

from .http_client import get_client

_BASE = "https://api.inaturalist.org/v1/observations"

# Bounding box covering Europe (mainland + islands)
_EU_BBOX = {"swlat": 34.5, "swlng": -31.3, "nelat": 71.5, "nelng": 40.2}

# Safety-Cap: bis zu 50 Seiten × 200 = 10 000 Beobachtungen pro Abruf.
# Die Schleife bricht früher ab, sobald die API weniger als _PER_PAGE
# liefert oder ``total_results`` erreicht ist — so kostet eine kleine
# Anfrage trotzdem nur eine Seite.
_MAX_PAGES = 50
_PER_PAGE  = 200


async def fetch_observations(
    taxon_name: str,
    date_from: str,
    date_to: str,
    quality_grade: str = "research",
    taxon_id: int | None = None,
) -> list[dict]:
    """Fetch iNaturalist observations for a taxon within Europe.

    Pagination bleibt sequentiell, weil wir aus ``total_results`` früh abbrechen
    können sobald alle Datensätze geholt sind. Höflichkeitspause 0,5 s zwischen
    Seiten — iNat-API hat keine harten Rate-Limits, aber wir bleiben fair.
    """
    client = get_client()
    all_results: list[dict] = []

    for page in range(1, _MAX_PAGES + 1):
        params: dict = {
            "d1": date_from,
            "d2": date_to,
            "quality_grade": quality_grade,
            "per_page": _PER_PAGE,
            "page": page,
            "order": "desc",
            "order_by": "observed_on",
            **_EU_BBOX,
        }
        if taxon_id is not None:
            params["taxon_id"] = taxon_id
        else:
            params["taxon_name"] = taxon_name
        try:
            resp = await client.get(_BASE, params=params)
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])
            all_results.extend(results)
            total = data.get("total_results", 0)
            if len(all_results) >= total or len(results) < _PER_PAGE:
                break
        except Exception as e:
            print(f"[iNaturalist] error page {page}: {e}")
            break
        await asyncio.sleep(0.5)

    return all_results


def to_rows(observations: list[dict], species_key: str) -> list[dict]:
    """Normalise iNaturalist results to the shared article schema.

    Coordinates come directly from the observation — no geocoding needed.
    """
    rows = []
    for obs in observations:
        loc = obs.get("location")  # "lat,lon" string or None
        if not loc:
            continue
        try:
            lat, lon = map(float, loc.split(","))
        except ValueError:
            continue

        taxon  = obs.get("taxon") or {}
        place  = obs.get("place_guess") or ""
        user   = (obs.get("user") or {}).get("login", "")
        uri    = obs.get("uri") or f"https://www.inaturalist.org/observations/{obs.get('id','')}"
        photos = obs.get("photos") or []
        photo_url = ""
        if photos:
            sq = photos[0].get("url") or ""
            photo_url = sq.replace("/square.", "/medium.") if sq else ""

        rows.append({
            "title":          f"{taxon.get('name', species_key)} – {place}" if place else taxon.get("name", species_key),
            "description":    obs.get("description") or "",
            "url":            uri,
            "published_date": obs.get("observed_on") or "",
            "source_name":    f"iNaturalist ({user})",
            "language":       "inat",
            "species_key":    species_key,
            "lat":            lat,
            "lon":            lon,
            "location_name":  place,
            "data_source":    "inat",
            "photo_url":      photo_url,
        })
    return rows
