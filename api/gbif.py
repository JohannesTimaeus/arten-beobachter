"""Async GBIF occurrence API client.

Parallele Pagination: alle ``_MAX_PAGES`` Seiten werden gleichzeitig
angefragt (``asyncio.gather``). Bricht früher ab, wenn ``endOfRecords``
auf einer früheren Seite gesetzt war.
"""

from __future__ import annotations

import asyncio

from .http_client import get_client

_BASE = "https://api.gbif.org/v1/occurrence/search"
_PER_PAGE  = 300
_MAX_PAGES = 5   # up to 1500 records per fetch


async def _fetch_page(taxon_key: int, date_from: str, date_to: str, page: int) -> dict:
    params = {
        "taxonKey":      taxon_key,
        "continent":     "EUROPE",
        "hasCoordinate": "true",
        "basisOfRecord": "HUMAN_OBSERVATION",
        "eventDate":     f"{date_from},{date_to}",
        "limit":         _PER_PAGE,
        "offset":        page * _PER_PAGE,
    }
    resp = await get_client().get(_BASE, params=params)
    resp.raise_for_status()
    return resp.json()


async def fetch_observations(
    taxon_key: int,
    date_from: str,
    date_to: str,
) -> list[dict]:
    """Fetch GBIF occurrences for a taxon key within Europe.

    Alle Pages parallel; Reihenfolge der Ergebnisse bleibt erhalten durch
    sortierte Aggregation nach Page-Index.
    """
    tasks = [_fetch_page(taxon_key, date_from, date_to, p) for p in range(_MAX_PAGES)]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    all_results: list[dict] = []
    for page, data in enumerate(results):
        if isinstance(data, Exception):
            print(f"[GBIF] page {page} error: {data}")
            # Folgepages könnten trotzdem Daten enthalten; nicht abbrechen
            continue
        page_results = data.get("results", [])
        all_results.extend(page_results)
        # Wenn Seite leer oder vor _PER_PAGE endet, gibt es danach nichts mehr
        # Diese Optimierung nutzen wir nicht (alle Pages laufen parallel),
        # aber wir filtern leere Pages still aus.
    return all_results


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
