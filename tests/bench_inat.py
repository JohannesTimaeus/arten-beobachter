"""Benchmark for iNat cursor pagination."""
import asyncio, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.inat import fetch_observations
from api.http_client import close_client


async def run(label, taxon_name, taxon_id, d_from, d_to):
    t0 = time.perf_counter()
    raw = await fetch_observations(taxon_name, d_from, d_to, taxon_id=taxon_id)
    dt = time.perf_counter() - t0
    # iNat returns 'total_results' on first page — but with id_above cursor
    # that's the count after id_above. Best signal: number of distinct IDs.
    ids = {r.get("id") for r in raw}
    print(f"{label}: rows={len(raw)} unique_ids={len(ids)} {dt:.1f}s", flush=True)


async def main():
    # Wolf (taxon 42048) — bekannt dichter Datensatz
    await run("Canis lupus 12 Monate", "Canis lupus", 42048, "2024-11-22", "2025-11-22")
    # Vespa velutina — Vergleich zur GBIF-Dichte
    await run("Vespa velutina 6 Monate", "Vespa velutina", 119019,
              "2025-05-22", "2025-11-22")
    await close_client()


if __name__ == "__main__":
    asyncio.run(main())
