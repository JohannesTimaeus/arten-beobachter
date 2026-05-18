"""Equivalenz-Test: api/bluesky.py (parallel) ↔ src/bluesky_client.py (sequentiell)."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.bluesky_client as sync_client
import api.bluesky        as async_client
from api.http_client import close_client

ENV_FILE = ROOT / ".env"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

HANDLE   = os.environ.get("BLUESKY_HANDLE")
PASSWORD = os.environ.get("BLUESKY_APP_PASSWORD")

TERMS     = ["Biber", "European beaver", "Castor fiber"]
LANGS     = ["de", "en"]
DATE_FROM = "2026-04-01"
DATE_TO   = "2026-05-15"


async def main():
    if not HANDLE or not PASSWORD:
        print("❌ BLUESKY_HANDLE/BLUESKY_APP_PASSWORD fehlt — Test übersprungen")
        return

    print("── sync (requests, sequentiell) ──")
    t0 = time.perf_counter()
    sync_raw = sync_client.fetch_posts(TERMS, DATE_FROM, DATE_TO, LANGS,
                                        handle=HANDLE, app_password=PASSWORD)
    sync_rows = sync_client.to_rows(sync_raw, "Biber")
    t_sync = time.perf_counter() - t0
    print(f"  {len(sync_raw)} posts, {len(sync_rows)} rows in {t_sync:.2f}s")

    print("── async (httpx, parallel) ───────")
    t0 = time.perf_counter()
    async_raw = await async_client.fetch_posts(TERMS, DATE_FROM, DATE_TO, LANGS,
                                                handle=HANDLE, app_password=PASSWORD)
    async_rows = async_client.to_rows(async_raw, "Biber")
    t_async = time.perf_counter() - t0
    await close_client()
    print(f"  {len(async_raw)} posts, {len(async_rows)} rows in {t_async:.2f}s")

    print("── Diff (URL-Set) ──────────────────")
    sync_urls  = {r["url"] for r in sync_rows}
    async_urls = {r["url"] for r in async_rows}
    only_sync  = sync_urls - async_urls
    only_async = async_urls - sync_urls
    if not only_sync and not only_async:
        print(f"  ✅ identisch ({len(sync_urls)} URLs)")
    else:
        # Bluesky kann zwischen 2 Calls neue Posts haben — Toleranz angeben
        intersection = sync_urls & async_urls
        union = sync_urls | async_urls
        overlap_pct = 100 * len(intersection) / len(union) if union else 0
        print(f"  ⚠️  Unterschied: nur sync={len(only_sync)}, nur async={len(only_async)}")
        print(f"     Overlap: {len(intersection)}/{len(union)} ({overlap_pct:.0f}%)")
        print(f"     (kleine Diffs sind ok — Bluesky liefert live, zwischen Calls können neue Posts kommen)")

    speedup = t_sync / t_async if t_async else 0
    print(f"── Speedup ───────────── {speedup:.2f}x")


if __name__ == "__main__":
    asyncio.run(main())
