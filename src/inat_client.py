import requests
import time

_BASE = "https://api.inaturalist.org/v1/observations"
_HEADERS = {"Accept": "application/json"}

# Bounding box covering Europe (mainland + islands)
_EU_BBOX = {"swlat": 34.5, "swlng": -31.3, "nelat": 71.5, "nelng": 40.2}

_MAX_PAGES = 3   # up to 600 observations per fetch
_PER_PAGE  = 200


def fetch_observations(
    taxon_name: str,
    date_from: str,
    date_to: str,
    quality_grade: str = "research",
    taxon_id: int | None = None,
) -> list[dict]:
    """Fetch iNaturalist observations for a taxon within Europe.

    Returns raw result dicts from the iNaturalist v1 API.
    No API key required for public data.
    Prefer taxon_id over taxon_name to avoid false positives from homonyms.
    """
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
            resp = requests.get(_BASE, params=params, headers=_HEADERS, timeout=20)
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
        time.sleep(0.5)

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
