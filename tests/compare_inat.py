"""Equivalenz-Test: api/inat.py (async) ↔ src/inat_client.py (sync).

Holt für Lynx lynx (Eurasischer Luchs) im gleichen Zeitraum die Daten aus
beiden Implementierungen und vergleicht die URL-Sets. Bei identischer
Pipeline müssen die Mengen exakt gleich sein.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

# Pfad-Setup: Skript aus tests/ aufrufbar machen
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.inat_client as sync_client
import api.inat        as async_client
from api.http_client import close_client


TAXON_NAME = "Lynx lynx"
TAXON_ID   = 41979           # Eurasischer Luchs (verifiziert)
DATE_FROM  = "2026-04-01"
DATE_TO    = "2026-05-01"


async def main():
    print("── sync (requests) ────────────────")
    t0 = time.perf_counter()
    sync_raw = sync_client.fetch_observations(TAXON_NAME, DATE_FROM, DATE_TO, taxon_id=TAXON_ID)
    sync_rows = sync_client.to_rows(sync_raw, "Luchs")
    t_sync = time.perf_counter() - t0
    print(f"  {len(sync_raw)} raw, {len(sync_rows)} rows in {t_sync:.2f}s")

    print("── async (httpx) ───────────────────")
    t0 = time.perf_counter()
    async_raw = await async_client.fetch_observations(TAXON_NAME, DATE_FROM, DATE_TO, taxon_id=TAXON_ID)
    async_rows = async_client.to_rows(async_raw, "Luchs")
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
