"""End-to-end Test: cold backfill + warm hit für persistent cache.

Räumt das persistent_cache-Verzeichnis auf, lädt einmal kalt (voller
Backfill für den Zeitraum), dann sofort nochmal warm. Erwartung:
warm <<< cold, gleiche Daten.

Default-Lauf: Asiatische Hornisse + GBIF + 1 Monat. Schnell genug für
schnelle Iteration. Mit --large läuft 6 Monate.
"""
import argparse, asyncio, shutil, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.http_client import close_client
from services.dashboard import MediaDashboard
from services.persistent_cache import _CACHE_DIR


async def run(species, sources, date_from, date_to, label):
    dash = MediaDashboard()
    t0 = time.perf_counter()
    data = await dash.load(
        species=[species], sources=sources,
        date_from=date_from, date_to=date_to,
        timeout_s=900,
    )
    dt = time.perf_counter() - t0
    counts = data.counts_by_source()
    src_durations = {r.source: r.duration_s for r in data.per_source}
    print(f"{label}: {dt:.1f}s | counts={counts} | "
          f"per-source={src_durations} | errors={len(data.errors)}",
          flush=True)
    if data.errors:
        for e in data.errors:
            print(f"  ! {e}")
    return data


async def main(large: bool):
    if _CACHE_DIR.exists():
        shutil.rmtree(_CACHE_DIR)
        print(f"cleared {_CACHE_DIR}")

    species = "Asiatische Hornisse"
    sources = ["gbif"]
    if large:
        d_from, d_to = "2025-05-22", "2025-11-22"
        label = "6 Monate"
    else:
        d_from, d_to = "2025-11-01", "2025-11-30"
        label = "1 Monat"

    print(f"\n=== COLD ({label}) ===")
    cold = await run(species, sources, d_from, d_to, "cold")

    print(f"\n=== WARM ({label}) ===")
    warm = await run(species, sources, d_from, d_to, "warm")

    print("\n--- Vergleich ---")
    print(f"cold rows: {len(cold.df)}   warm rows: {len(warm.df)}")
    if len(cold.df) != len(warm.df):
        print(f"⚠ Zeilenanzahl unterschiedlich!")
    else:
        print("✓ identische Zeilenzahl")

    await close_client()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--large", action="store_true", help="6-Monats-Lauf statt 1-Monats")
    args = p.parse_args()
    asyncio.run(main(args.large))
