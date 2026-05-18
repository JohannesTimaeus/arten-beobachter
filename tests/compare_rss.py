"""Equivalenz-Test: api/rss.py (httpx + feedparser im Thread) ↔ src/rss_client.py."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.rss_client as sync_client
import api.rss        as async_client
from api.http_client import close_client

KEYWORDS  = ["beaver", "Biber", "castor", "Castor fiber", "wolf", "lynx", "goose"]
DATE_FROM = "2026-01-01"
DATE_TO   = "2026-05-18"


async def main():
    print("── sync (feedparser, sequentiell) ──")
    t0 = time.perf_counter()
    sync_raw = sync_client.fetch_articles(KEYWORDS, DATE_FROM, DATE_TO)
    sync_rows = sync_client.to_rows(sync_raw, "Mehrere")
    t_sync = time.perf_counter() - t0
    print(f"  {len(sync_raw)} entries, {len(sync_rows)} rows in {t_sync:.2f}s")

    print("── async (httpx + feedparser via to_thread) ──")
    t0 = time.perf_counter()
    async_raw = await async_client.fetch_articles(KEYWORDS, DATE_FROM, DATE_TO)
    async_rows = async_client.to_rows(async_raw, "Mehrere")
    t_async = time.perf_counter() - t0
    await close_client()
    print(f"  {len(async_raw)} entries, {len(async_rows)} rows in {t_async:.2f}s")

    sync_urls  = {r["url"] for r in sync_rows}
    async_urls = {r["url"] for r in async_rows}
    only_sync  = sync_urls - async_urls
    only_async = async_urls - sync_urls
    if not only_sync and not only_async:
        print(f"── ✅ identisch ({len(sync_urls)} URLs)")
    else:
        intersection = sync_urls & async_urls
        union = sync_urls | async_urls
        overlap_pct = 100 * len(intersection) / len(union) if union else 0
        print(f"── ⚠️  nur sync={len(only_sync)}, nur async={len(only_async)}, Overlap {overlap_pct:.0f}%")

    speedup = t_sync / t_async if t_async else 0
    print(f"── Speedup ───────────── {speedup:.2f}x")


if __name__ == "__main__":
    asyncio.run(main())
