"""Async GBIF occurrence API client.

Parallele Pagination: alle ``_MAX_PAGES`` Seiten werden gleichzeitig
angefragt (``asyncio.gather``). Bricht früher ab, wenn ``endOfRecords``
auf einer früheren Seite gesetzt war.
"""

from __future__ import annotations

import asyncio

import httpx

from .http_client import get_client

_BASE = "https://api.gbif.org/v1/occurrence/search"
_PER_PAGE  = 300
# WICHTIG: GBIFs Search-API kann Offsets > ~15 000 nicht performant
# bedienen — Pages mit offset 15000+ hängen praktisch unendlich
# (empirisch getestet 2026-05-21 mit Vespa velutina, count=41 974).
# Daher cappen wir bei 20 Seiten × 300 = 6 000 Records pro Abruf.
# Wer mehr will, muss den Zeitraum verkürzen oder eine separate
# GBIF-Download-Request stellen.
_MAX_PAGES = 20

# Fehlerklassen, bei denen ein Retry sinnvoll ist (transiente Probleme,
# meist Server-Disconnect aus dem httpx-Keep-Alive-Pool).
_RETRYABLE = (
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
    httpx.PoolTimeout,
    httpx.ConnectError,
)


async def _fetch_page(taxon_key: int, date_from: str, date_to: str, page: int,
                       max_retries: int = 2) -> dict:
    params = {
        "taxonKey":      taxon_key,
        "continent":     "EUROPE",
        "hasCoordinate": "true",
        "basisOfRecord": "HUMAN_OBSERVATION",
        "eventDate":     f"{date_from},{date_to}",
        "limit":         _PER_PAGE,
        "offset":        page * _PER_PAGE,
    }
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = await get_client().get(_BASE, params=params)
            resp.raise_for_status()
            return resp.json()
        except _RETRYABLE as e:
            last_exc = e
            if attempt < max_retries:
                # Exponential backoff: 0.4 s, 1.2 s
                await asyncio.sleep(0.4 * (3 ** attempt))
                continue
            raise
    assert last_exc is not None  # für mypy
    raise last_exc


async def fetch_observations(
    taxon_key: int,
    date_from: str,
    date_to: str,
) -> tuple[list[dict], int]:
    """Fetch GBIF occurrences smart-parallel.

    Liefert ``(results, total_count)``: die zurückgegebenen Records UND
    die GBIF-eigene Gesamtzahl. So kann die UI eine Warnung anzeigen,
    wenn der Cap unter dem tatsächlichen Volumen liegt.

    Strategie:
      1. Erste Seite holen → ``count`` ermitteln.
      2. Nötige Seitenanzahl berechnen, gedeckelt durch ``_MAX_PAGES``.
      3. Alle übrigen Seiten parallel mit individuellem Timeout —
         Pages über Offset ~15 000 würden sonst hängen.
    """
    try:
        first = await _fetch_page(taxon_key, date_from, date_to, 0)
    except Exception as e:
        print(f"[GBIF] erste Seite fehlgeschlagen: {e}")
        return [], 0

    all_results: list[dict] = list(first.get("results", []))
    total       = int(first.get("count", 0))
    end_of_recs = first.get("endOfRecords", True)

    if end_of_recs or total <= _PER_PAGE:
        return all_results, total

    needed_pages = min(_MAX_PAGES, -(-total // _PER_PAGE))
    remaining    = list(range(1, needed_pages))
    if not remaining:
        return all_results, total

    # Konkurrenz auf 5 begrenzen — GBIF lässt zwar viele Anfragen zu,
    # bei 20+ gleichzeitigen Calls fielen einzelne Pages aber still aus.
    sem = asyncio.Semaphore(5)

    async def _safe_page(p: int):
        async with sem:
            try:
                return await asyncio.wait_for(
                    _fetch_page(taxon_key, date_from, date_to, p),
                    timeout=25.0,
                )
            except asyncio.TimeoutError:
                return TimeoutError(f"page {p} > 25s")

    tasks   = [_safe_page(p) for p in remaining]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for page_idx, data in zip(remaining, results):
        if isinstance(data, BaseException):
            print(f"[GBIF] page {page_idx} error: {data}")
            continue
        all_results.extend(data.get("results", []))

    return all_results, total


_INAT_DATASET_KEY = "50c9509d-22c7-4a22-a47d-8c48425ef4a7"


def to_rows(observations: list[dict], species_key: str) -> list[dict]:
    """Normalise GBIF results to the shared schema.

    iNaturalist-Records werden ausgefiltert; sie laufen separat über api.inat.
    """
    rows = []
    for obs in observations:
        if obs.get("datasetKey") == _INAT_DATASET_KEY:
            continue

        lat = obs.get("decimalLatitude")
        lon = obs.get("decimalLongitude")
        if lat is None or lon is None:
            continue

        gbif_id     = obs.get("gbifID") or obs.get("key") or ""
        url         = f"https://www.gbif.org/occurrence/{gbif_id}" if gbif_id else ""
        event_date  = (obs.get("eventDate") or "")[:10]
        dataset     = obs.get("datasetName") or obs.get("institutionCode") or "GBIF"
        locality    = obs.get("locality") or ""
        state       = obs.get("stateProvince") or ""
        country     = obs.get("countryCode") or ""
        location    = locality or ", ".join(filter(None, [state, country]))
        sci_name    = obs.get("species") or obs.get("scientificName") or species_key

        rows.append({
            "title":          f"{sci_name} – {location}" if location else sci_name,
            "description":    obs.get("occurrenceRemarks") or "",
            "url":            url,
            "published_date": event_date,
            "source_name":    f"GBIF ({dataset})",
            "language":       "gbif",
            "species_key":    species_key,
            "lat":            float(lat),
            "lon":            float(lon),
            "location_name":  location,
            "data_source":    "gbif",
        })
    return rows
