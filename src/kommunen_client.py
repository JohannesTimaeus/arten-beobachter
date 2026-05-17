"""Google News RSS client for municipal and authority press coverage.

No authentication required. Uses Google News RSS search, which aggregates
local newspapers and official municipal/authority press releases.
Results are filtered by date after fetching (Google News RSS has no URL date param).
"""

import time
import feedparser
from urllib.parse import urlencode

_BASE_URL = "https://news.google.com/rss/search"

feedparser.USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:124.0) Gecko/20100101 Firefox/124.0"
)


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


def fetch_articles(
    queries: list[dict],
    date_from: str,
    date_to: str,
) -> list[dict]:
    """Fetch Google News RSS results for a list of query configs.

    Each query config must have:
      - "q":    search string
      - "lang": language code (default "de")
      - "gl":   country code (default "DE")

    Returns deduplicated entries within [date_from, date_to] with added
    `_query_label` and `_lang` fields.
    """
    seen_urls: set[str] = set()
    results: list[dict] = []

    for qcfg in queries:
        q     = qcfg["q"]
        lang  = qcfg.get("lang", "de")
        gl    = qcfg.get("gl", "DE")
        label = qcfg.get("label", q[:40])

        url = _gnews_url(q, lang, gl)
        try:
            parsed = feedparser.parse(url)
        except Exception as e:
            print(f"[Kommunen] query='{q}': {e}")
            time.sleep(0.5)
            continue

        for entry in parsed.entries:
            date_str = _entry_date(entry)
            if date_str and (date_str < date_from or date_str > date_to):
                continue
            link = entry.get("link") or entry.get("id") or ""
            if link in seen_urls:
                continue
            seen_urls.add(link)
            entry["_query_label"] = label
            entry["_lang"]        = lang
            entry["_date"]        = date_str
            results.append(entry)

        time.sleep(0.4)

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
