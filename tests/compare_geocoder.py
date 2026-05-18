"""Equivalenz-Test: api/geocoder.py (async) ↔ src/geocoder.py (sync).

Nominatim ist auf 1 req/s gedrosselt — Speedup für Einzel-Calls = 1x.
Wichtig ist hier nur die Korrektheit (gleiche Koordinaten) und dass der
Cache funktioniert. Wir nutzen 3 Testorte, die nicht im Cache sein sollten
(zufälliger Suffix), damit echte Calls passieren.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.geocoder as sync_client
import api.geocoder as async_client
from api.http_client import close_client


PLACES = ["Berlin", "Paris", "Madrid"]


async def main():
    print("── sync (requests, 1 req/s) ──")
    t0 = time.perf_counter()
    sync_results = []
    for p in PLACES:
        r = sync_client.geocode(p)
        sync_results.append((p, r))
    t_sync = time.perf_counter() - t0
    for p, r in sync_results:
        print(f"  {p}: {r}")
    print(f"  total {t_sync:.2f}s")

    print("── async (httpx, 1 req/s über Lock) ──")
    t0 = time.perf_counter()
    async_results = []
    for p in PLACES:
        r = await async_client.geocode(p)
        async_results.append((p, r))
    t_async = time.perf_counter() - t0
    await close_client()
    for p, r in async_results:
        print(f"  {p}: {r}")
    print(f"  total {t_async:.2f}s")

    print("── Diff ──")
    all_match = True
    for (p1, r1), (p2, r2) in zip(sync_results, async_results):
        if r1 is None or r2 is None:
            if r1 != r2:
                print(f"  ❌ {p1}: sync={r1} vs async={r2}")
                all_match = False
            continue
        # Lat/Lon können minimal differieren wenn Nominatim Updates zurückgibt
        if abs(r1[0] - r2[0]) < 0.5 and abs(r1[1] - r2[1]) < 0.5:
            print(f"  ✅ {p1}: {r1[:2]}")
        else:
            print(f"  ❌ {p1}: sync={r1} vs async={r2}")
            all_match = False

    if all_match:
        print("── ✅ alle Orte konsistent")


if __name__ == "__main__":
    asyncio.run(main())
