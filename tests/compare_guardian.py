"""Equivalenz-Test: api/guardian.py (async, parallele Sektionen)
↔ src/guardian_client.py (sync, sequentielle Sektionen)."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.guardian_client as sync_client
import api.guardian        as async_client
from api.http_client import close_client

# .env lesen
ENV_FILE = ROOT / ".env"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

GUARDIAN_KEY = os.environ.get("GUARDIAN_API_KEY")

QUERY     = '"European beaver" OR "Castor fiber" OR "beaver reintroduction"'
SECTIONS  = ["environment", "science", "world"]
DATE_FROM = "2026-01-01"
DATE_TO   = "2026-05-01"


async def main():
    if not GUARDIAN_KEY:
        print("❌ GUARDIAN_API_KEY fehlt — Test übersprungen")
        return

    print("── sync (requests, Sektionen sequentiell) ──")
    t0 = time.perf_counter()
    sync_raw = sync_client.fetch_articles(GUARDIAN_KEY, QUERY, DATE_FROM, DATE_TO, sections=SECTIONS)
    sync_rows = sync_client.to_rows(sync_raw, "Biber")
    t_sync = time.perf_counter() - t0
    print(f"  {len(sync_raw)} raw, {len(sync_rows)} rows in {t_sync:.2f}s")

    print("── async (httpx, Sektionen parallel) ───────")
    t0 = time.perf_counter()
    async_raw = await async_client.fetch_articles(GUARDIAN_KEY, QUERY, DATE_FROM, DATE_TO, sections=SECTIONS)
    async_rows = async_client.to_rows(async_raw, "Biber")
    t_async = time.perf_counter() - t0
    await close_client()
    print(f"  {len(async_raw)} raw, {len(async_rows)} rows in {t_async:.2f}s")

    print("── Diff (URL-Set) ──────────────────")
    sync_urls  = {r["url"] for r in sync_rows}
    async_urls = {r["url"] for r in async_rows}
    only_sync  = sync_urls - async_urls
    only_async = async_urls - sync_urls
    if not only_sync and not only_async:
        print(f"  ✅ identisch ({len(sync_urls)} URLs)")
    else:
        print(f"  ❌ Unterschied: nur sync={len(only_sync)}, nur async={len(only_async)}")
        for u in list(only_sync)[:3]:
            print(f"     - sync only: {u}")
        for u in list(only_async)[:3]:
            print(f"     - async only: {u}")

    speedup = t_sync / t_async if t_async else 0
    print(f"── Speedup ───────────── {speedup:.2f}x")


if __name__ == "__main__":
    asyncio.run(main())
