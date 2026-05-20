"""Async Guardian Open Platform client.

Alle Sektionen (z. B. ``environment``, ``science``, ``world``) werden parallel
abgefragt. Pro Sektion bleibt die Pagination sequentiell, da wir aus
``response.pages`` früh abbrechen können.
"""

from __future__ import annotations

import asyncio

from .http_client import get_client

_BASE_URL = "https://content.guardianapis.com/search"
_PAGE_SIZE = 200


async def _fetch_section(
    api_key: str,
    query: str,
    date_from: str,
    date_to: str,
    section: str | None,
    max_pages: int,
) -> list[dict]:
    """Hole alle Seiten einer einzelnen Sektion (oder None = keine Filter)."""
    client = get_client()
    results: list[dict] = []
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
            resp = await client.get(_BASE_URL, params=params)
            resp.raise_for_status()
            data = resp.json().get("response", {})
            page_results = data.get("results", [])
            results.extend(page_results)
            total_pages = data.get("pages", 1)
            if page >= total_pages:
                break
        except Exception as e:
            print(f"[Guardian] section={section} page={page} error: {e}")
            break
        await asyncio.sleep(0.3)
    return results


async def fetch_articles(
    api_key: str,
    query: str,
    date_from: str,
    date_to: str,
    max_pages: int = 10,                        # bis zu 2000 Artikel/Section
    sections: list[str] | None = None,
) -> list[dict]:
    """Fetch articles from The Guardian for a query.

    Sektionen parallel; identische IDs werden über alle Sektionen hinweg
    dedupliziert (Guardian liefert manchmal denselben Artikel in mehreren
    Sektionen).
    """
    section_list = sections if sections else [None]
    tasks = [
        _fetch_section(api_key, query, date_from, date_to, s, max_pages)
        for s in section_list
    ]
    section_results = await asyncio.gather(*tasks, return_exceptions=True)

    seen_ids: set[str] = set()
    all_results: list[dict] = []
    for section, res in zip(section_list, section_results):
        if isinstance(res, Exception):
            print(f"[Guardian] section={section} failed: {res}")
            continue
        for r in res:
            rid = r.get("id", r.get("webUrl", ""))
            if rid and rid not in seen_ids:
                seen_ids.add(rid)
                all_results.append(r)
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
