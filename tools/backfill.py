"""Standalone-Backfill für den persistenten (species × source)-Cache.

Geht pro Art × Quelle den angegebenen Datumsbereich in Jahres-Chunks
durch und lässt den normalen Dashboard-Pfad fetchen+persistieren. Da
``services.persistent_cache.compute_gaps`` schon bekannte Coverage-
Intervalle überspringt, ist das Skript **resume-friendly**: ein
Re-Run holt nur das, was beim ersten Lauf noch nicht im Cache war
(Abbrüche, Timeouts, neue Tage).

Beispiele
---------

  # alles, ab 2020:
  python tools/backfill.py

  # nur Kanadagans, letzte 2 Jahre:
  python tools/backfill.py --species "Kanadagans" \\
                            --from 2024-01-01 --to 2026-05-29

  # 6-Monats-Chunks für sehr dichte Arten (kürzere Save-Intervalle):
  python tools/backfill.py --year-chunk 0.5 --chunk-timeout 1200
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.http_client import close_client
from services.dashboard import MediaDashboard
from species_config import SPECIES


def date_chunks(d_from: str, d_to: str, chunk_years: float = 1.0):
    """Zerlege [d_from, d_to] in ~chunk_years lange Teilbereiche.

    Chunk-Grenzen liegen an Jahresenden, damit jeder Chunk semantisch
    ein Kalenderjahr (oder Halbjahr) abdeckt — leichter zu deuten
    und gut zu Persistent-Cache-Coverage zu mappen.
    """
    cur = date.fromisoformat(d_from)
    end = date.fromisoformat(d_to)
    days_per_chunk = max(1, int(round(chunk_years * 365)))
    while cur <= end:
        chunk_end = min(cur + timedelta(days=days_per_chunk - 1), end)
        # Auf das nächste Jahresende snappen, falls wir kurz davor sind:
        year_end = date(cur.year, 12, 31)
        if chunk_end < year_end and (year_end - chunk_end).days <= days_per_chunk // 4:
            chunk_end = min(year_end, end)
        yield cur.isoformat(), chunk_end.isoformat()
        cur = chunk_end + timedelta(days=1)


def load_env() -> dict:
    """Token aus Umgebung übernehmen. Backfill braucht sie typischerweise
    nicht (Default-Sources sind inat+gbif), aber falls Medienquellen
    explizit gewünscht sind, lesen wir die Keys mit."""
    env = {}
    for key in ("GUARDIAN_API_KEY", "BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD"):
        val = os.environ.get(key)
        if val:
            env[key] = val
    return env


async def backfill(
    species_list: list[str],
    sources: list[str],
    d_from: str,
    d_to: str,
    chunk_years: float,
    chunk_timeout: int,
) -> None:
    dash = MediaDashboard(load_env())
    chunks = list(date_chunks(d_from, d_to, chunk_years))
    total_start = time.perf_counter()
    grand_rows = 0

    print(f"plan: {len(species_list)} species × {len(chunks)} chunks "
          f"× {len(sources)} sources = {len(species_list) * len(chunks)} dashboard-calls")
    for cf, ct in chunks:
        print(f"  · {cf} … {ct}")
    print()

    for sp in species_list:
        sp_start = time.perf_counter()
        sp_rows = 0
        print(f"┌─ {sp}")
        for cf, ct in chunks:
            t0 = time.perf_counter()
            try:
                data = await dash.load(
                    species=[sp],
                    sources=sources,
                    date_from=cf, date_to=ct,
                    timeout_s=chunk_timeout,
                )
            except Exception as e:
                print(f"│  {cf}..{ct}: EXC {type(e).__name__}: {e}",
                      flush=True)
                continue
            dt = time.perf_counter() - t0
            n_rows = len(data.df)
            sp_rows += n_rows
            counts = data.counts_by_source()
            tag = "⏱TIMEOUT" if data.timed_out else "✓"
            err_n = len(data.errors)
            err_s = f" {err_n} err" if err_n else ""
            print(f"│  {cf}..{ct}: {tag} rows={n_rows} {counts} "
                  f"{dt:.0f}s{err_s}", flush=True)
        sp_dt = time.perf_counter() - sp_start
        grand_rows += sp_rows
        print(f"└─ {sp}: total visible rows {sp_rows} in {sp_dt:.0f}s\n")

    total_dt = time.perf_counter() - total_start
    print(f"=== Backfill fertig — {grand_rows} visible rows, {total_dt:.0f}s")
    await close_client()


def parse_args():
    today_iso = date.today().isoformat()
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--from", dest="d_from", default="2020-01-01",
                   help="Start-Datum (Default 2020-01-01)")
    p.add_argument("--to", dest="d_to", default=today_iso,
                   help=f"End-Datum (Default heute = {today_iso})")
    p.add_argument("--species", default="",
                   help='Komma-separierte species_keys (z.B. "Wolf,Kanadagans"). '
                        "Leer = alle 6.")
    p.add_argument("--sources", default="inat,gbif",
                   help='Komma-separiert. Default: "inat,gbif". '
                        "Medienquellen meiden — die persistieren nicht.")
    p.add_argument("--year-chunk", type=float, default=1.0,
                   help="Chunk-Größe in Jahren (Default 1.0). Kleinere "
                        "Werte = häufigere Save-Punkte = besser bei dichten Arten.")
    p.add_argument("--chunk-timeout", type=int, default=1800,
                   help="Hard-Timeout pro Chunk in Sekunden (Default 1800 = 30 min).")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    species_list = (
        [s.strip() for s in args.species.split(",") if s.strip()]
        if args.species else list(SPECIES.keys())
    )
    invalid = [s for s in species_list if s not in SPECIES]
    if invalid:
        print(f"unbekannte species_keys: {invalid}")
        print(f"verfügbar: {list(SPECIES.keys())}")
        return 2
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    if not sources:
        print("keine sources angegeben")
        return 2

    print(f"species: {species_list}")
    print(f"sources: {sources}")
    print(f"range:   {args.d_from} … {args.d_to}")
    print(f"chunk:   {args.year_chunk} years, timeout {args.chunk_timeout}s")
    print()

    asyncio.run(backfill(species_list, sources, args.d_from, args.d_to,
                          args.year_chunk, args.chunk_timeout))
    return 0


if __name__ == "__main__":
    sys.exit(main())
