"""GBIF occurrence API client.

No authentication required for public data.
Fetches georeferenced human observations from Europe.
Max 300 records per request; paginates up to _MAX_PAGES.
"""

import time
import requests

_BASE = "https://api.gbif.org/v1/occurrence/search"
_PER_PAGE  = 300
_MAX_PAGES = 5   # up to 1500 records per fetch


def fetch_observations(
    taxon_key: int,
    date_from: str,
    date_to: str,
) -> list[dict]:
    """Fetch GBIF occurrences for a taxon key within Europe.

    Returns raw GBIF result dicts. Only human observations with coordinates
    are requested. date_from / date_to: ISO strings like "2024-01-01".
    """
    all_results: list[dict] = []

    for page in range(_MAX_PAGES):
        params = {
            "taxonKey":      taxon_key,
            "continent":     "EUROPE",
            "hasCoordinate": "true",
            "basisOfRecord": "HUMAN_OBSERVATION",
            "eventDate":     f"{date_from},{date_to}",
            "limit":         _PER_PAGE,
            "offset":        page * _PER_PAGE,
        }
        try:
            resp = requests.get(_BASE, params=params, timeout=20)
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])
            all_results.extend(results)
            if data.get("endOfRecords", True):
                break
        except Exception as e:
            print(f"[GBIF] page {page} error: {e}")
            break
        time.sleep(0.3)

    return all_results


_INAT_DATASET_KEY = "50c9509d-22c7-4a22-a47d-8c48425ef4a7"


def to_rows(observations: list[dict], species_key: str) -> list[dict]:
    """Normalise GBIF results to the shared schema.

    Coordinates come directly from the occurrence — no geocoding needed.
    iNaturalist records are skipped: they are fetched separately via the
    iNat client and would otherwise appear twice on the map.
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
