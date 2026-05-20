"""Async Mastodon client (public hashtag timelines).

Alle (instance × hashtag)-Kombinationen werden parallel abgefragt.
Innerhalb einer Kombination bleibt die Pagination sequentiell (max_id-Cursor
verlangt das Ergebnis der vorigen Seite).
"""

from __future__ import annotations

import asyncio
import re

from .http_client import get_client

_INSTANCES  = ["mastodon.social", "mastodon.green"]
_PAGE_LIMIT = 40   # max per request (Mastodon API cap)
# Bis zu 25 × 40 = 1000 Posts pro (Instanz × Tag). Schleife bricht früh
# ab, sobald date_from-Schwelle erreicht ist oder die API leer liefert.
_MAX_PAGES  = 25


def _strip_html(html: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    for ent, ch in [("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
                    ("&quot;", '"'), ("&#39;", "'"), ("&apos;", "'")]:
        text = text.replace(ent, ch)
    return text.strip()


def _parse_date(created_at: str) -> str:
    return created_at[:10] if created_at else ""


def _is_before(created_at: str, date_from: str) -> bool:
    return bool(created_at) and created_at[:10] < date_from


async def _fetch_tag_from_instance(
    instance: str,
    tag: str,
    date_from: str,
    date_to: str,
) -> list[dict]:
    """Paginiert eine einzelne Hashtag-Timeline einer Instanz rückwärts."""
    client = get_client()
    url = f"https://{instance}/api/v1/timelines/tag/{tag}"
    params: dict = {"limit": _PAGE_LIMIT, "remote": "true"}
    collected: list[dict] = []

    for _page in range(_MAX_PAGES):
        try:
            resp = await client.get(url, params=params, timeout=15)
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
            s["_hashtag"]  = tag
            s["_instance"] = instance
            collected.append(s)

        if reached_cutoff:
            break

        params["max_id"] = statuses[-1]["id"]
        await asyncio.sleep(0.4)

    return collected


async def fetch_posts(
    hashtags: list[str],
    date_from: str,
    date_to: str,
    instances: list[str] | None = None,
) -> list[dict]:
    """Hole öffentliche Posts pro Hashtag von jeder Instanz, parallel.

    Dedupliziert nach `url`/`uri`.
    """
    active_instances = instances or _INSTANCES
    tasks = [
        _fetch_tag_from_instance(instance, tag, date_from, date_to)
        for instance in active_instances
        for tag in hashtags
    ]
    batches = await asyncio.gather(*tasks, return_exceptions=True)

    seen_urls: set[str] = set()
    all_posts: list[dict] = []
    for b in batches:
        if isinstance(b, Exception):
            print(f"[Mastodon] batch error: {b}")
            continue
        for s in b:
            post_url = s.get("url") or s.get("uri") or ""
            if post_url and post_url not in seen_urls:
                seen_urls.add(post_url)
                all_posts.append(s)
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
