"""Equivalenz-Test: api/kommunen.py (parallel) ↔ src/kommunen_client.py."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.kommunen_client as sync_client
import api.kommunen        as async_client
from api.http_client import close_client

QUERIES = [
    {"q": "Biber Gemeinde OR Landratsamt OR Naturschutzbehörde", "lang": "de", "gl": "DE", "label": "Biber DE"},
    {"q": "Biber Gemeinde OR Kanton OR Naturschutz",             "lang": "de", "gl": "CH", "label": "Biber CH"},
    {"q": "Bever Gemeente OR Provincie OR Waterbeheer",          "lang": "nl", "gl": "NL", "label": "Bever NL"},
]
DATE_FROM = "2026-01-01"
DATE_TO   = "2026-05-18"


async def main():
    print("── sync (feedparser, sequentiell) ──")
    t0 = time.perf_counter()
    sync_raw = sync_client.fetch_articles(QUERIES, DATE_FROM, DATE_TO)
    sync_rows = sync_client.to_rows(sync_raw, "Biber")
    t_sync = time.perf_counter() - t0
    print(f"  {len(sync_raw)} entries, {len(sync_rows)} rows in {t_sync:.2f}s")

    print("── async (httpx + feedparser via to_thread) ──")
    t0 = time.perf_counter()
    async_raw = await async_client.fetch_articles(QUERIES, DATE_FROM, DATE_TO)
    async_rows = async_client.to_rows(async_raw, "Biber")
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
