"""Test der Bug-Reproduktion: zwei disjunkte Lade-Aufrufe dürfen
keine Phantom-Coverage erzeugen.

Schritt 1: 1 Woche im Nov 2025 laden.
Schritt 2: 1 Woche im Mai 2026 laden.
Schritt 3: Komplettbereich Jan-Mai 2026 anfragen. Coverage muss erkennen,
           dass Dez-Apr fehlt, und das Gap fetchen.

Wir nutzen kleine Zeitfenster, damit der Test in <2 min läuft.
"""
import asyncio, shutil, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.http_client import close_client
from services.dashboard import MediaDashboard
from services.persistent_cache import _CACHE_DIR, load


async def step(dash, label, d_from, d_to):
    t0 = time.perf_counter()
    data = await dash.load(
        species=["Asiatische Hornisse"], sources=["gbif"],
        date_from=d_from, date_to=d_to, timeout_s=900,
    )
    dt = time.perf_counter() - t0
    state = load("Asiatische Hornisse", "gbif")
    print(f"{label} [{d_from}..{d_to}]: visible_rows={len(data.df)} "
          f"cache_rows={len(state.df)} coverage={state.coverage} {dt:.1f}s",
          flush=True)
    if data.errors:
        for e in data.errors:
            print(f"  ! {e}")
    return data, state


async def main():
    if _CACHE_DIR.exists():
        shutil.rmtree(_CACHE_DIR)
        print(f"cleared {_CACHE_DIR}\n")

    dash = MediaDashboard()

    # Schritt 1: kurzes Fenster in Nov 2025
    await step(dash, "S1: Nov-2025-Woche", "2025-11-01", "2025-11-07")

    # Schritt 2: kurzes Fenster in Mai 2026 (disjoint!)
    await step(dash, "S2: Mai-2026-Woche", "2026-05-12", "2026-05-18")

    # Schritt 3: kompletter Bereich. Coverage hat jetzt zwei disjunkte
    # Intervalle — Gap-Logik muss Dez-Apr als echte Lücke erkennen.
    print("\n--- Coverage-Stand vor S3:")
    state_pre = load("Asiatische Hornisse", "gbif")
    print(f"    coverage={state_pre.coverage}")
    from services.persistent_cache import compute_gaps
    gaps = compute_gaps("2026-01-01", "2026-05-26", state_pre)
    print(f"    expected gaps for [2026-01-01..2026-05-26]: {gaps}")
    print()

    data, state = await step(
        dash, "S3: Jan-Mai-2026", "2026-01-01", "2026-05-26",
    )

    print("\n--- Erwartung ---")
    print("S3.visible_rows sollte >> 7 sein (echte Frühjahrs-Vespa-Daten gefetcht).")
    print(f"S3.visible_rows = {len(data.df)}")
    print(f"S3.cache.coverage sollte zusammenhängend sein oder zumindest Jan-Mai enthalten:")
    print(f"  {state.coverage}")

    await close_client()


if __name__ == "__main__":
    asyncio.run(main())
