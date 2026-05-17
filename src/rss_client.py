"""RSS client for NGO and conservation organisation feeds.

No authentication required. Fetches all entries from configured feeds,
then filters by species keywords and date range.
Requires: feedparser (pip install feedparser)
"""

import time
import feedparser

# All active NGO feeds — add/remove URLs here as needed
NGO_FEEDS = [
    {
        "url":    "https://beavertrust.org/feed/",
        "name":   "Beaver Trust",
        "lang":   "en",
    },
    {
        "url":    "https://rewildingeurope.com/feed/",
        "name":   "Rewilding Europe",
        "lang":   "en",
    },
    {
        "url":    "https://www.birdlife.org/feed/",
        "name":   "BirdLife International",
        "lang":   "en",
    },
    {
        "url":    "https://eeb.org/feed/",
        "name":   "European Environmental Bureau",
        "lang":   "en",
    },
    {
        "url":    "https://www.europarc.org/feed/",
        "name":   "Europarc Federation",
        "lang":   "en",
    },
]

# feedparser user-agent (some feeds reject the default Python UA)
feedparser.USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:124.0) Gecko/20100101 Firefox/124.0"
)


def _entry_date(entry: dict) -> str:
    """Return YYYY-MM-DD from a feedparser entry, or ''."""
    for field in ("published_parsed", "updated_parsed"):
        t = entry.get(field)
        if t:
            try:
                import time as _time
                return _time.strftime("%Y-%m-%d", t)
            except Exception:
                pass
    # Fallback: raw string
    raw = entry.get("published") or entry.get("updated") or ""
    return raw[:10] if len(raw) >= 10 else ""


def _matches(entry: dict, keywords: list[str]) -> bool:
    """True if any keyword appears (case-insensitive) in title or summary."""
    haystack = (
        (entry.get("title") or "")
        + " "
        + (entry.get("summary") or "")
        + " "
        + (entry.get("content", [{}])[0].get("value") or "" if entry.get("content") else "")
    ).lower()
    return any(kw.lower() in haystack for kw in keywords)


def fetch_articles(
    keywords: list[str],
    date_from: str,
    date_to: str,
    feeds: list[dict] | None = None,
) -> list[dict]:
    """Fetch and filter RSS entries matching any keyword within the date range.

    keywords: list of terms to match against title + summary (OR logic).
    Returns raw feedparser entry dicts with added `_feed_name` and `_lang`.
    """
    active_feeds = feeds if feeds is not None else NGO_FEEDS
    seen_urls: set[str] = set()
    results: list[dict] = []

    for feed_cfg in active_feeds:
        try:
            parsed = feedparser.parse(feed_cfg["url"])
        except Exception as e:
            print(f"[RSS] {feed_cfg['name']}: {e}")
            continue

        for entry in parsed.entries:
            date_str = _entry_date(entry)
            if date_str and (date_str < date_from or date_str > date_to):
                continue
            if not _matches(entry, keywords):
                continue
            url = entry.get("link") or entry.get("id") or ""
            if url in seen_urls:
                continue
            seen_urls.add(url)
            entry["_feed_name"] = feed_cfg["name"]
            entry["_lang"]      = feed_cfg.get("lang", "en")
            entry["_date"]      = date_str
            results.append(entry)

        time.sleep(0.3)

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
