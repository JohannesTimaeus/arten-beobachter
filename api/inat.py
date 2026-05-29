"""Async iNaturalist v1 client mit Cursor-Pagination.

Hintergrund: iNats offset-Pagination (`page × per_page`) ist hart bei
10 000 Records gedeckelt — Anfragen jenseits davon scheitern mit
HTTP 422. Für dichte Arten/lange Zeiträume (Wolf, Branta canadensis
in 12-Monats-Fenstern) verlieren wir damit still Daten.

Cursor-Pagination via ``id_above=<last_id>`` + ``order_by=id,order=asc``
hat **kein** Mengen-Limit; jede Page liefert die nächsten
``_PER_PAGE`` Records mit ID > letztem gesehenen Wert. Loop bis die
API weniger als ``_PER_PAGE`` zurückgibt (= letzte Seite).

Nachteil: rein sequentiell (jede Page hängt vom Cursor der vorigen ab).
Bei iNats üblichem Antwortverhalten und 0,2 s Höflichkeitspause sind
das ~3 Pages/Sekunde, also ~36 000 Records/Minute — deutlich schneller
als die alte 0,5-s-Pause-Variante.
"""

from __future__ import annotations

import asyncio

import httpx

from .http_client import get_client

_BASE = "https://api.inaturalist.org/v1/observations"

# Bounding box covering Europe (mainland + islands)
_EU_BBOX = {"swlat": 34.5, "swlng": -31.3, "nelat": 71.5, "nelng": 40.2}

_PER_PAGE = 200

# Höflichkeitspause zwischen Pages. iNat erlaubt offiziell ~100
# Req/Min — 0,2 s liegt deutlich darunter und lässt anderen Clients
# (z. B. parallele Species-Calls im Dashboard) genug Luft.
_INTER_PAGE_DELAY = 0.2

# Schutz vor Endlosschleifen falls die API komische Daten liefert.
# 1 000 Pages × 200 = 200 000 Records, höher als realistisch für eine
# einzelne (Art × 12 Monate)-Anfrage.
_MAX_PAGES = 1_000

_RETRYABLE_NET = (
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
    httpx.PoolTimeout,
    httpx.ConnectError,
    httpx.ReadTimeout,
    httpx.ConnectTimeout,
)
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


async def _fetch_page(params: dict, max_retries: int = 4) -> dict:
    """Single page with retry on transient errors."""
    last_exc: Exception | None = None
    client = get_client()
    for attempt in range(max_retries + 1):
        try:
            resp = await asyncio.wait_for(
                client.get(_BASE, params=params),
                timeout=30.0,
            )
            if resp.status_code in _RETRYABLE_STATUS:
                last_exc = httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp,
                )
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (3 ** attempt))
                    continue
                raise last_exc
            resp.raise_for_status()
            return resp.json()
        except _RETRYABLE_NET as e:
            last_exc = e
            if attempt < max_retries:
                await asyncio.sleep(0.5 * (3 ** attempt))
                continue
            raise
        except asyncio.TimeoutError as e:
            last_exc = e
            if attempt < max_retries:
                await asyncio.sleep(0.5 * (3 ** attempt))
                continue
            raise
    assert last_exc is not None
    raise last_exc


async def fetch_observations(
    taxon_name: str,
    date_from: str,
    date_to: str,
    quality_grade: str = "research",
    taxon_id: int | None = None,
) -> list[dict]:
    """Fetch iNaturalist observations für ein Taxon innerhalb Europas.

    Cursor-Pagination via ``id_above`` — kein 10 000-Limit, alle Records
    im Zeitraum werden geholt. Sequentielle Loop, bricht bei Teilseite
    oder leerer Antwort ab.
    """
    all_results: list[dict] = []
    last_id = 0

    for _ in range(_MAX_PAGES):
        params: dict = {
            "d1": date_from,
            "d2": date_to,
            "quality_grade": quality_grade,
            "per_page": _PER_PAGE,
            "order": "asc",
            "order_by": "id",
            "id_above": last_id,
            **_EU_BBOX,
        }
        if taxon_id is not None:
            params["taxon_id"] = taxon_id
        else:
            params["taxon_name"] = taxon_name

        try:
            data = await _fetch_page(params)
        except Exception as e:
            print(f"[iNaturalist] error at id_above={last_id}: "
                  f"{type(e).__name__}: {e!s}")
            break

        results = data.get("results", [])
        if not results:
            break
        all_results.extend(results)
        last_id = results[-1].get("id", last_id)
        if len(results) < _PER_PAGE:
            break

        await asyncio.sleep(_INTER_PAGE_DELAY)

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
