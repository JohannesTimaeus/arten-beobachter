"""Quick benchmark for the chunked GBIF client."""
import asyncio, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.gbif import fetch_observations
from api.http_client import close_client


async def run(label, taxon, d_from, d_to):
    t0 = time.perf_counter()
    rows, total = await fetch_observations(taxon, d_from, d_to)
    dt = time.perf_counter() - t0
    print(f"{label}: total={total} rows={len(rows)} {dt:.1f}s", flush=True)


async def main():
    await run("Vespa velutina Nov 2025", 1311477, "2025-11-01", "2025-11-30")
    await close_client()


if False:
    pass


if __name__ == "__main__":
    asyncio.run(main())
