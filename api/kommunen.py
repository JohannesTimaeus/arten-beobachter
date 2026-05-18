"""Async Google News RSS client (Kommunen & Behörden).

Pro Query-Config wird ein separater Google-News-RSS-Feed parallel geholt.
Parsing wieder im Thread-Pool via ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlencode

import feedparser

from .http_client import get_client

_BASE_URL = "https://news.google.com/rss/search"

_FEED_UA = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:124.0) Gecko/20100101 Firefox/124.0"
)
feedparser.USER_AGENT = _FEED_UA


def _gnews_url(query: str, lang: str = "de", country: str = "DE") -> str:
    params = urlencode({
        "q":    query,
        "hl":   lang,
        "gl":   country,
        "ceid": f"{country}:{lang}",
    })
    return f"{_BASE_URL}?{params}"


def _entry_date(entry: dict) -> str:
    for field in ("published_parsed", "updated_parsed"):
        t = entry.get(field)
        if t:
            try:
                import time as _t
                return _t.strftime("%Y-%m-%d", t)
            except Exception:
                pass
    raw = entry.get("published") or entry.get("updated") or ""
    return raw[:10] if len(raw) >= 10 else ""


async def _fetch_one(qcfg: dict) -> tuple[dict, list]:
    q     = qcfg["q"]
    lang  = qcfg.get("lang", "de")
    gl    = qcfg.get("gl", "DE")
    url   = _gnews_url(q, lang, gl)
    client = get_client()
    try:
        resp = await client.get(url, headers={"User-Agent": _FEED_UA}, timeout=20)
        resp.raise_for_status()
        parsed = await asyncio.to_thread(feedparser.parse, resp.content)
        return qcfg, parsed.entries
    except Exception as e:
        print(f"[Kommunen] query='{q}': {e}")
        return qcfg, []


async def fetch_articles(
    queries: list[dict],
    date_from: str,
    date_to: str,
) -> list[dict]:
    """Fetch Google News RSS results for a list of query configs, parallel.

    Each query config must have: ``q`` (search string), ``lang``, ``gl``.
    """
    tasks = [_fetch_one(qcfg) for qcfg in queries]
    fetched = await asyncio.gather(*tasks, return_exceptions=True)

    seen_urls: set[str] = set()
    results: list[dict] = []
    for item in fetched:
        if isinstance(item, Exception):
            print(f"[Kommunen] fetch error: {item}")
            continue
        qcfg, entries = item
        lang  = qcfg.get("lang", "de")
        label = qcfg.get("label", qcfg["q"][:40])
        for entry in entries:
            date_str = _entry_date(entry)
            if date_str and (date_str < date_from or date_str > date_to):
                continue
            link = entry.get("link") or entry.get("id") or ""
            if not link or link in seen_urls:
                continue
            seen_urls.add(link)
            entry["_query_label"] = label
            entry["_lang"]        = lang
            entry["_date"]        = date_str
            results.append(entry)
    return results


def to_rows(entries: list[dict], species_key: str) -> list[dict]:
    rows = []
    for e in entries:
        title   = e.get("title") or ""
        summary = e.get("summary") or ""
        url     = e.get("link") or e.get("id") or ""
        if not url:
            continue
        source  = (e.get("source") or {}).get("title") or e.get("_query_label", "Kommunen")
        rows.append({
            "title":          title,
            "description":    summary[:800],
            "url":            url,
            "published_date": e.get("_date", ""),
            "source_name":    source,
            "language":       e.get("_lang", "de"),
            "species_key":    species_key,
            "lat":            None,
            "lon":            None,
            "location_name":  None,
            "data_source":    "kommunen",
        })
    return rows
