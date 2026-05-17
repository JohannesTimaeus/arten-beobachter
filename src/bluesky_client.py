"""Bluesky client using the AT Protocol search API.

Authentication: Bluesky searchPosts requires a valid session.
Set BLUESKY_HANDLE and BLUESKY_APP_PASSWORD in .env to enable this source.
App passwords can be created at: Settings → Privacy and Security → App Passwords
"""

import requests
import time

_SESSION_URL = "https://bsky.social/xrpc/com.atproto.server.createSession"
_SEARCH_URL  = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"

_session_token: str | None = None


def _login(handle: str, app_password: str) -> str | None:
    """Obtain a JWT access token. Returns None on failure."""
    global _session_token
    handle = handle.lstrip("@")  # API does not accept leading @
    try:
        resp = requests.post(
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


def fetch_posts(
    terms: list[str],
    date_from: str,
    date_to: str,
    languages: list[str],
    handle: str | None = None,
    app_password: str | None = None,
) -> list[dict]:
    """Search Bluesky for posts matching any of `terms`.

    Requires handle + app_password for authentication.
    Returns [] with a printed warning if credentials are missing or invalid.
    """
    global _session_token

    if not handle or not app_password:
        print("[Bluesky] no credentials configured — skipping (add BLUESKY_HANDLE and BLUESKY_APP_PASSWORD to .env)")
        return []

    token = _session_token or _login(handle, app_password)
    if not token:
        return []

    headers   = {"Authorization": f"Bearer {token}"}
    seen_uris: set[str] = set()
    all_posts: list[dict] = []

    since = f"{date_from}T00:00:00Z"
    until = f"{date_to}T23:59:59Z"

    for term in terms:
        for lang in languages:
            params: dict = {"q": term, "limit": 100, "since": since, "until": until}
            if lang != "all":
                params["lang"] = lang
            try:
                resp = requests.get(_SEARCH_URL, params=params, headers=headers, timeout=15)
                if resp.status_code == 401:
                    # Token expired — re-login once
                    token = _login(handle, app_password)
                    if not token:
                        return all_posts
                    headers = {"Authorization": f"Bearer {token}"}
                    resp = requests.get(_SEARCH_URL, params=params, headers=headers, timeout=15)
                resp.raise_for_status()
                for p in resp.json().get("posts", []):
                    uri = p.get("uri", "")
                    if uri and uri not in seen_uris:
                        seen_uris.add(uri)
                        p["_term"] = term
                        p["_lang"] = lang
                        all_posts.append(p)
            except Exception as e:
                print(f"[Bluesky] error term='{term}' lang={lang}: {e}")
            time.sleep(0.3)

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
