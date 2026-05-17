"""Mastodon client using the public hashtag timeline API.

No authentication required — hashtag timelines are publicly accessible.
Queries multiple instances (mastodon.social, mastodon.green) for broader
federated coverage. Paginates backward until date_from is reached.
"""

import re
import time
import requests
from datetime import datetime, timezone

_INSTANCES = ["mastodon.social", "mastodon.green"]
_PAGE_LIMIT = 40   # max per request (Mastodon API cap)
_MAX_PAGES  = 5    # per (instance × hashtag) to avoid hammering


def _strip_html(html: str) -> str:
    """Remove HTML tags and decode common entities."""
    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    for ent, ch in [("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
                    ("&quot;", '"'), ("&#39;", "'"), ("&apos;", "'")]:
        text = text.replace(ent, ch)
    return text.strip()


def _parse_date(created_at: str) -> str:
    """Return YYYY-MM-DD from ISO-8601 string."""
    return created_at[:10] if created_at else ""


def _is_before(created_at: str, date_from: str) -> bool:
    """True if the post is older than date_from."""
    return bool(created_at) and created_at[:10] < date_from


def fetch_posts(
    hashtags: list[str],
    date_from: str,
    date_to: str,
    instances: list[str] | None = None,
) -> list[dict]:
    """Fetch public posts for each hashtag from each Mastodon instance.

    Returns deduplicated raw status dicts with added `_hashtag` and
    `_instance` fields. Only posts within [date_from, date_to] are returned.
    """
    seen_urls: set[str] = set()
    all_posts: list[dict] = []
    active_instances = instances or _INSTANCES

    for instance in active_instances:
        for tag in hashtags:
            url = f"https://{instance}/api/v1/timelines/tag/{tag}"
            params: dict = {"limit": _PAGE_LIMIT, "remote": "true"}

            for _page in range(_MAX_PAGES):
                try:
                    resp = requests.get(url, params=params, timeout=15)
                    resp.raise_for_status()
                    statuses = resp.json()
                except Exception as e:
                    print(f"[Mastodon] {instance} #{tag}: {e}")
                    break

                if not statuses:
                    break

                reached_cutoff = False
                for s in statuses:
                    created_at = s.get("created_at", "")
                    if _is_before(created_at, date_from):
                        reached_cutoff = True
                        break
                    if created_at[:10] > date_to:
                        continue
                    post_url = s.get("url") or s.get("uri") or ""
                    if post_url and post_url not in seen_urls:
                        seen_urls.add(post_url)
                        s["_hashtag"]  = tag
                        s["_instance"] = instance
                        all_posts.append(s)

                if reached_cutoff:
                    break

                # Paginate backward using the last post's id
                params["max_id"] = statuses[-1]["id"]
                time.sleep(0.4)

    return all_posts


def to_rows(posts: list[dict], species_key: str) -> list[dict]:
    rows = []
    for s in posts:
        raw_content = s.get("content") or ""
        text = _strip_html(raw_content)
        if not text:
            continue
        account  = s.get("account") or {}
        username = account.get("acct") or account.get("username") or ""
        instance = s.get("_instance", "mastodon.social")
        rows.append({
            "title":          text[:120],
            "description":    text[120:] if len(text) > 120 else "",
            "url":            s.get("url") or s.get("uri") or "",
            "published_date": _parse_date(s.get("created_at", "")),
            "source_name":    f"Mastodon (@{username})",
            "language":       s.get("language") or "",
            "species_key":    species_key,
            "lat":            None,
            "lon":            None,
            "location_name":  None,
            "data_source":    "mastodon",
        })
    return rows
