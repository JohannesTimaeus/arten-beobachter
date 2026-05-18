"""End-to-End-Test: MediaDashboard.load() gegen echte APIs.

Ruft für eine Art mehrere Quellen parallel ab, einmal frisch (refresh=True)
und einmal aus dem Cache, und prüft:
- Anzahl Zeilen
- Fehler pro Quelle
- ``from_cache``-Flag beim zweiten Durchlauf
- ``total_duration_s`` zweite Runde deutlich schneller
- Live-Progress-Callback funktioniert
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.dashboard import MediaDashboard
from api.http_client    import close_client


# .env lesen
ENV: dict[str, str] = dict(os.environ)
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            ENV[k.strip()] = v.strip()


SPECIES   = ["Europäischer Biber"]
SOURCES   = ["inat", "gbif", "mastodon", "rss"]  # alle ohne Auth-Bedarf
LANGS     = ["de", "en"]
DATE_FROM = "2026-04-01"
DATE_TO   = "2026-05-15"


async def main():
    dash = MediaDashboard(ENV)

    # ── 1. Lauf: refresh, alles frisch ─────────────────────────────────────────
    print("── Lauf 1 (refresh=True) ─────────")
    progress_log: list[tuple[str, int, int]] = []
    async def progress(source: str, done: int, total: int):
        progress_log.append((source, done, total))

    data = await dash.load(
        species=SPECIES, sources=SOURCES,
        date_from=DATE_FROM, date_to=DATE_TO,
        languages=LANGS, refresh=True, progress=progress,
    )

    print(f"  Gesamt: {data.n_rows} Zeilen aus {len(data.sources)} Quellen")
    print(f"  Dauer:  {data.total_duration_s:.2f}s")
    print(f"  Counts: {data.counts_by_source()}")
    print(f"  Fehler: {len(data.errors)}")
    for e in data.errors:
        print(f"    - {e}")
    print(f"  Progress-Events: {len(progress_log)} (erwartet {len(SPECIES)*len(SOURCES)})")
    for r in data.per_source:
        cache = "🗂️ cache" if r.from_cache else "🌐 fresh"
        err   = f" [ERR: {r.error}]" if r.error else ""
        print(f"    {cache}  {r.label:25s}  {len(r.df):4d} rows  {r.duration_s:.2f}s{err}")

    t_fresh = data.total_duration_s

    # ── 2. Lauf: ohne refresh → Cache-Hits ─────────────────────────────────────
    print("\n── Lauf 2 (ohne refresh, Cache) ─────────")
    data2 = await dash.load(
        species=SPECIES, sources=SOURCES,
        date_from=DATE_FROM, date_to=DATE_TO,
        languages=LANGS, refresh=False,
    )

    print(f"  Gesamt: {data2.n_rows} Zeilen")
    print(f"  Dauer:  {data2.total_duration_s:.2f}s")
    n_cache = sum(1 for r in data2.per_source if r.from_cache)
    print(f"  Cache-Hits: {n_cache}/{len(data2.per_source)}")

    if data.n_rows == data2.n_rows:
        print(f"  ✅ Zeilenzahl identisch ({data.n_rows})")
    else:
        print(f"  ❌ Zeilenzahl unterschiedlich ({data.n_rows} vs {data2.n_rows})")

    if data2.total_duration_s < t_fresh * 0.5:
        print(f"  ✅ Cache-Lauf {t_fresh/data2.total_duration_s:.1f}× schneller")
    else:
        print(f"  ⚠️  Cache-Lauf nicht deutlich schneller ({t_fresh:.2f}s → {data2.total_duration_s:.2f}s)")

    await close_client()


if __name__ == "__main__":
    asyncio.run(main())
