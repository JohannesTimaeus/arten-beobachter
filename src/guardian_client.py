"""The Guardian Open Platform client.

Free tier: 500 requests/day, full article body available via show-fields=bodyText.
Register at https://open-platform.theguardian.com/access/ to get a key.
Set GUARDIAN_API_KEY in .env to enable this source.
"""

import time
import requests

_BASE_URL = "https://content.guardianapis.com/search"
_PAGE_SIZE = 200


def fetch_articles(
    api_key: str,
    query: str,
    date_from: str,
    date_to: str,
    max_pages: int = 2,
    sections: list[str] | None = None,
) -> list[dict]:
    """Fetch articles from The Guardian for a query.

    Returns raw result dicts with bodyText included for better geocoding.
    date_from / date_to: ISO date strings like "2024-01-01".
    sections: list of Guardian section names to query separately and merge
    (e.g. ["environment", "science", "world"]). If None, no section filter
    is applied (broader results, more false positives).
    """
    seen_ids: set[str] = set()
    all_results: list[dict] = []

    section_list = sections if sections else [None]

    for section in section_list:
        for page in range(1, max_pages + 1):
            params: dict = {
                "q": query,
                "from-date": date_from,
                "to-date": date_to,
                "page-size": _PAGE_SIZE,
                "page": page,
                "order-by": "newest",
                "show-fields": "trailText,bodyText",
                "api-key": api_key,
            }
            if section:
                params["section"] = section
            try:
                resp = requests.get(_BASE_URL, params=params, timeout=20)
                resp.raise_for_status()
                data = resp.json().get("response", {})
                results = data.get("results", [])
                for r in results:
                    rid = r.get("id", r.get("webUrl", ""))
                    if rid not in seen_ids:
                        seen_ids.add(rid)
                        all_results.append(r)
                total_pages = data.get("pages", 1)
                if page >= total_pages:
                    break
            except requests.RequestException as e:
                print(f"[Guardian] section={section} page={page} error: {e}")
                break

            time.sleep(0.3)

    return all_results


def to_rows(results: list[dict], species_key: str) -> list[dict]:
    """Normalize Guardian result dicts to the shared schema.

    bodyText is stored in description for use by the geocoder's text extractor.
    """
    rows = []
    for r in results:
        if not r.get("webUrl"):
            continue
        fields = r.get("fields") or {}
        body = fields.get("bodyText") or ""
        trail = fields.get("trailText") or ""
        # Use first 800 chars of body for geocoding text; fall back to trail
        description = body[:800] if body else trail
        rows.append({
            "title":          r.get("webTitle") or "",
            "description":    description,
            "url":            r.get("webUrl") or "",
            "published_date": (r.get("webPublicationDate") or "")[:10],
            "source_name":    "The Guardian",
            "language":       "en",
            "species_key":    species_key,
            "lat":            None,
            "lon":            None,
            "location_name":  None,
            "data_source":    "guardian",
        })
    return rows
