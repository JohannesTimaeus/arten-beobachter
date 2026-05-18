"""Async RSS client (NGO-Feeds).

Strategie: feedparser ist synchron und greift selbst auf das Netz zu.
Wir holen den Feed-Inhalt zunächst via httpx (async, parallelisierbar),
parsen anschließend mit feedparser im Thread-Pool (``asyncio.to_thread``),
um den Event-Loop nicht zu blockieren.
"""

from __future__ import annotations

import asyncio

import feedparser

from .http_client import get_client

# All active NGO feeds
NGO_FEEDS = [
    {"url": "https://beavertrust.org/feed/",         "name": "Beaver Trust",                   "lang": "en"},
    {"url": "https://rewildingeurope.com/feed/",     "name": "Rewilding Europe",               "lang": "en"},
    {"url": "https://www.birdlife.org/feed/",        "name": "BirdLife International",         "lang": "en"},
    {"url": "https://eeb.org/feed/",                 "name": "European Environmental Bureau",  "lang": "en"},
    {"url": "https://www.europarc.org/feed/",        "name": "Europarc Federation",            "lang": "en"},
]

# Manche Feeds blockieren den Default-Python-User-Agent
_FEED_UA = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:124.0) Gecko/20100101 Firefox/124.0"
)
feedparser.USER_AGENT = _FEED_UA


def _entry_date(entry: dict) -> str:
    for field in ("published_parsed", "updated_parsed"):
        t = entry.get(field)
        if t:
            try:
                import time as _time
                return _time.strftime("%Y-%m-%d", t)
            except Exception:
                pass
    raw = entry.get("published") or entry.get("updated") or ""
    return raw[:10] if len(raw) >= 10 else ""


def _matches(entry: dict, keywords: list[str]) -> bool:
    haystack = (
        (entry.get("title") or "")
        + " "
        + (entry.get("summary") or "")
        + " "
        + (entry.get("content", [{}])[0].get("value") or "" if entry.get("content") else "")
    ).lower()
    return any(kw.lower() in haystack for kw in keywords)


async def _fetch_and_parse(feed_cfg: dict) -> tuple[dict, list]:
    """Lade Feed via httpx, parse im Thread-Pool. Liefert (cfg, entries)."""
    client = get_client()
    try:
        resp = await client.get(
            feed_cfg["url"],
            headers={"User-Agent": _FEED_UA},
            timeout=20,
        )
        resp.raise_for_status()
        # feedparser akzeptiert bytes — kein decode nötig
        parsed = await asyncio.to_thread(feedparser.parse, resp.content)
        return feed_cfg, parsed.entries
    except Exception as e:
        print(f"[RSS] {feed_cfg['name']}: {e}")
        return feed_cfg, []


async def fetch_articles(
    keywords: list[str],
    date_from: str,
    date_to: str,
    feeds: list[dict] | None = None,
) -> list[dict]:
    """Fetch+filter RSS entries matching any keyword within the date range.

    Feeds werden parallel geladen, anschließend lokal nach Datum/Keyword
    gefiltert.
    """
    active_feeds = feeds if feeds is not None else NGO_FEEDS
    tasks = [_fetch_and_parse(cfg) for cfg in active_feeds]
    fetched = await asyncio.gather(*tasks, return_exceptions=True)

    seen_urls: set[str] = set()
    results: list[dict] = []
    for item in fetched:
        if isinstance(item, Exception):
            print(f"[RSS] fetch error: {item}")
            continue
        feed_cfg, entries = item
        for entry in entries:
            date_str = _entry_date(entry)
            if date_str and (date_str < date_from or date_str > date_to):
                continue
            if not _matches(entry, keywords):
                continue
            url = entry.get("link") or entry.get("id") or ""
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            entry["_feed_name"] = feed_cfg["name"]
            entry["_lang"]      = feed_cfg.get("lang", "en")
            entry["_date"]      = date_str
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
        rows.append({
            "title":          title,
            "description":    summary[:800],
            "url":            url,
            "published_date": e.get("_date", ""),
            "source_name":    e.get("_feed_name", "RSS"),
            "language":       e.get("_lang", "en"),
            "species_key":    species_key,
            "lat":            None,
            "lon":            None,
            "location_name":  None,
            "data_source":    "rss",
        })
    return rows
