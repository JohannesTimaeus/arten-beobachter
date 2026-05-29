"""Geocoding-Pipeline: extrahiert Ortsangaben aus Artikeltexten und
geokodiert sie über Nominatim mit Sprach-Centroid als Fallback.

Wrapper um:
- ``api.geocoder.geocode_first`` (HTTP-Call mit Cache + Rate-Limit)
- ``services.text_extractor.extract_location_hints`` (Regex-NER)
- ``species_config.LANGUAGE_CENTROIDS`` (Sprach-Centroid-Fallback)

**Wichtig (Phase 7 Fix):** Nominatim ist auf 1 Request/Sekunde gedrosselt
und alle aufrufenden Tasks teilen sich denselben Lock. Bei 800 neuen
Adressen wartet die App über 13 Minuten. Daher arbeitet diese Pipeline
mit einem **Budget**: nach ``max_new_geocodes`` echten Nominatim-Calls
fällt sie für den Rest sofort auf den Sprach-Centroid zurück.

Cache-Hits zählen nicht gegen das Budget — der Geocache wächst über
viele Runs hinweg und holt Geocoding-Hits langfristig "kostenlos".
"""

from __future__ import annotations

from typing import Awaitable, Callable

import pandas as pd

from api.geocoder import _cache as _geocache  # nur zum Cache-Check, kein Schreiben
from api.geocoder import geocode_first
from services.text_extractor import extract_location_hints

from species_config import LANGUAGE_CENTROIDS

# Pro-Run-Limit für echte Photon-Calls (Cache-Hits sind frei).
# Mit Photons ~200 ms Mindestabstand sind das ca. 40 s Worst-Case;
# der Cache füllt sich über mehrere Runs schnell auf.
DEFAULT_MAX_NEW_GEOCODES = 200

# Callback(stage, done, total) — wird bei jedem geocodeten Eintrag aufgerufen
ProgressCallback = Callable[[int, int], None | Awaitable[None]]


def _cache_lookup(candidates: list[str]) -> tuple[float, float, str] | None:
    """Reiner Cache-Lookup ohne Lock/HTTP — gibt nur Hits zurück."""
    for name in candidates:
        key = name.lower().strip()
        val = _geocache.get(key)
        if val:                              # Liste [lat, lon]
            return float(val[0]), float(val[1]), name
        # Negativer Cache (None) bedeutet: schon mal probiert, kein Hit
    return None


async def add_locations(
    df: pd.DataFrame,
    progress: ProgressCallback | None = None,
    max_new_geocodes: int = DEFAULT_MAX_NEW_GEOCODES,
) -> pd.DataFrame:
    """Geocode rows without coordinates.

    Strategie:
      1. **Pass A (Cache only):** durchlaufe alle Zeilen, hole nur
         Cache-Hits. Kostet keinen einzigen Nominatim-Call.
      2. **Pass B (Live, gedeckelt):** für die noch fehlenden Zeilen
         werden bis zu ``max_new_geocodes`` echte Anfragen gemacht.
      3. **Fallback:** alles, was danach noch ohne Koordinaten ist,
         bekommt den Sprach-Centroid.

    Damit kostet kein einzelner Run mehr als ~90 Sekunden Geocoding,
    egal wie viele Medien-Posts hereinkommen.
    """
    df = df.copy()
    needs_geo = df[df["lat"].isna()].index.tolist()
    total = len(needs_geo)
    if total == 0:
        return df

    # ── Pass A: Cache-only ────────────────────────────────────────────────────
    cache_hits = 0
    still_need: list[int] = []
    for idx in needs_geo:
        row   = df.loc[idx]
        text  = f"{row['title']} {row.get('description', '')}"
        hints = extract_location_hints(text)
        hit   = _cache_lookup(hints) if hints else None
        if hit:
            df.at[idx, "lat"]           = hit[0]
            df.at[idx, "lon"]           = hit[1]
            df.at[idx, "location_name"] = hit[2]
            cache_hits += 1
        else:
            still_need.append(idx)

    # ── Pass B: Live, mit Budget ──────────────────────────────────────────────
    live_done   = 0
    live_budget = max_new_geocodes
    total_b     = len(still_need)
    # Progress-Drosselung: nur jede ~5 % oder am Ende melden, damit der
    # WebSocket nicht von 1000+ kleinen Updates überflutet wird.
    notify_every = max(1, total_b // 20)

    for i, idx in enumerate(still_need):
        is_last     = (i == total_b - 1)
        should_emit = progress is not None and (i % notify_every == 0 or is_last)
        if should_emit:
            res = progress(i + 1, total_b)
            if hasattr(res, "__await__"):
                await res

        if live_budget <= 0:
            # Budget aufgebraucht → direkt Centroid-Fallback
            _set_centroid(df, idx)
            continue

        row   = df.loc[idx]
        text  = f"{row['title']} {row.get('description', '')}"
        hints = extract_location_hints(text)
        if not hints:
            _set_centroid(df, idx)
            continue

        result = await geocode_first(hints)
        live_budget -= 1                # Counter ist konservativ: jeder
                                        # geocode_first-Aufruf verbraucht eins,
                                        # auch wenn die Kandidaten im Cache lagen
        live_done  += 1
        if result:
            df.at[idx, "lat"]           = result[0]
            df.at[idx, "lon"]           = result[1]
            df.at[idx, "location_name"] = result[2]
        else:
            _set_centroid(df, idx)

    return df


def _set_centroid(df: pd.DataFrame, idx: int) -> None:
    """Setze die Koordinaten auf den Sprach-Centroid, wenn vorhanden."""
    lang = str(df.at[idx, "language"] or "").lower()[:2] if "language" in df.columns else ""
    centroid = LANGUAGE_CENTROIDS.get(lang)
    if centroid:
        df.at[idx, "lat"] = centroid[0]
        df.at[idx, "lon"] = centroid[1]
