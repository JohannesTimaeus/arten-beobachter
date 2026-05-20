"""Async Bluesky client (AT Protocol searchPosts).

Alle (term × lang)-Kombinationen werden parallel abgefragt.
Token wird einmal vorab geholt; bei 401 in einem der Tasks erneuern und
betroffene Tasks wiederholen.
"""

from __future__ import annotations

import asyncio

from .http_client import get_client

_SESSION_URL = "https://bsky.social/xrpc/com.atproto.server.createSession"
_SEARCH_URL  = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"

_session_token: str | None = None


async def _login(handle: str, app_password: str) -> str | None:
    """Hole JWT-Access-Token. None bei Fehler."""
    global _session_token
    handle = handle.lstrip("@")
    try:
        resp = await get_client().post(
            _SESSION_URL,
            json={"identifier": handle, "password": app_password},
            timeout=15,
        )
        resp.raise_for_status()
        _session_token = resp.json().get("accessJwt")
        return _session_token
    except Exception as e:
        print(f"[Bluesky] login failed: {e}")
        return None


def _post_url(post: dict) -> str:
    uri    = post.get("uri", "")
    handle = (post.get("author") or {}).get("handle", "")
    rkey   = uri.split("/")[-1] if "/" in uri else ""
    if handle and rkey:
        return f"https://bsky.app/profile/{handle}/post/{rkey}"
    return uri


# Pro (term, lang) bis zu so vielen Posts sammeln. Hoch genug, dass auch
# umfangreiche Themen komplett abgedeckt sind; gleichzeitig als Safety-
# Net, falls die API endlos paginiert.
_MAX_POSTS_PER_QUERY = 1000
_PER_PAGE = 100


async def _search(term: str, lang: str, since: str, until: str,
                  headers: dict, handle: str, app_password: str) -> list[dict]:
    """Suche eine einzelne (term, lang)-Kombination mit Cursor-Pagination.

    Bluesky's searchPosts liefert pro Seite max. 100 Posts und einen
    ``cursor`` für die nächste Seite. Wir paginieren bis kein cursor mehr
    kommt oder ``_MAX_POSTS_PER_QUERY`` erreicht ist.
    """
    client = get_client()
    collected: list[dict] = []
    cursor: str | None = None
    while True:
        params: dict = {"q": term, "limit": _PER_PAGE, "since": since, "until": until}
        if lang != "all":
            params["lang"] = lang
        if cursor:
            params["cursor"] = cursor
        try:
            resp = await client.get(_SEARCH_URL, params=params, headers=headers, timeout=15)
            if resp.status_code == 401:
                token = await _login(handle, app_password)
                if not token:
                    break
                headers = {"Authorization": f"Bearer {token}"}
                resp = await client.get(_SEARCH_URL, params=params, headers=headers, timeout=15)
            resp.raise_for_status()
            data   = resp.json()
            posts  = data.get("posts", [])
            cursor = data.get("cursor")
            for p in posts:
                p["_term"] = term
                p["_lang"] = lang
            collected.extend(posts)
        except Exception as e:
            print(f"[Bluesky] error term='{term}' lang={lang}: {e}")
            break

        # Abbruchkriterien: API liefert kein cursor mehr ODER weniger als
        # eine volle Seite ODER Safety-Cap erreicht.
        if not cursor or len(posts) < _PER_PAGE:
            break
        if len(collected) >= _MAX_POSTS_PER_QUERY:
            break
        # Fairer Abstand zwischen Folge-Anfragen
        await asyncio.sleep(0.1)

    return collected


async def fetch_posts(
    terms: list[str],
    date_from: str,
    date_to: str,
    languages: list[str],
    handle: str | None = None,
    app_password: str | None = None,
) -> list[dict]:
    """Search Bluesky for posts matching any of `terms`.

    Alle (term, lang)-Kombinationen laufen parallel. Dedupliziert nach `uri`.
    """
    global _session_token

    if not handle or not app_password:
        print("[Bluesky] no credentials configured — skipping (add BLUESKY_HANDLE and BLUESKY_APP_PASSWORD to .env)")
        return []

    token = _session_token or await _login(handle, app_password)
    if not token:
        return []

    headers = {"Authorization": f"Bearer {token}"}
    since   = f"{date_from}T00:00:00Z"
    until   = f"{date_to}T23:59:59Z"

    tasks = [
        _search(term, lang, since, until, headers, handle, app_password)
        for term in terms
        for lang in languages
    ]
    batches = await asyncio.gather(*tasks, return_exceptions=True)

    seen_uris: set[str] = set()
    all_posts: list[dict] = []
    for b in batches:
        if isinstance(b, Exception):
            print(f"[Bluesky] batch error: {b}")
            continue
        for p in b:
            uri = p.get("uri", "")
            if uri and uri not in seen_uris:
                seen_uris.add(uri)
                all_posts.append(p)
    return all_posts


def to_rows(posts: list[dict], species_key: str) -> list[dict]:
    rows = []
    for p in posts:
        record = p.get("record") or {}
        text   = record.get("text") or ""
        if not text:
            continue
        created  = record.get("createdAt") or p.get("indexedAt") or ""
        date_str = created[:10] if len(created) >= 10 else ""
        author   = p.get("author") or {}
        handle   = author.get("handle", "")

        rows.append({
            "title":          text[:120],
            "description":    text[120:] if len(text) > 120 else "",
            "url":            _post_url(p),
            "published_date": date_str,
            "source_name":    f"Bluesky (@{handle})",
            "language":       p.get("_lang", ""),
            "species_key":    species_key,
            "lat":            None,
            "lon":            None,
            "location_name":  None,
            "data_source":    "bluesky",
        })
    return rows
