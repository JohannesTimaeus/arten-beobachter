"""Equivalenz-Test: services/geocoding.py ↔ alte _add_locations()-Logik
aus app.py.

Konstruiert einen DataFrame mit fehlenden Koordinaten und Ortshinweisen in
verschiedenen Sprachen, jagt ihn durch beide Implementierungen und prüft,
ob die zugewiesenen lat/lon (und Centroid-Fallbacks) konsistent sind.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Alte sync-Pipeline (Kopie der Logik aus app.py)
from src.geocoder       import geocode_first as sync_geocode_first
from src.text_extractor import extract_location_hints
from species_config     import LANGUAGE_CENTROIDS

# Neue async-Service-Pipeline
from services.geocoding import add_locations as async_add_locations
from api.http_client    import close_client


def sync_add_locations(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    needs_geo = df[df["lat"].isna()].index.tolist()
    for idx in needs_geo:
        row = df.loc[idx]
        text = f"{row['title']} {row.get('description', '')}"
        hints = extract_location_hints(text)
        if hints:
            result = sync_geocode_first(hints)
            if result:
                df.at[idx, "lat"] = result[0]
                df.at[idx, "lon"] = result[1]
                df.at[idx, "location_name"] = result[2]
                continue
        lang = str(row.get("language") or "").lower()[:2]
        centroid = LANGUAGE_CENTROIDS.get(lang)
        if centroid:
            df.at[idx, "lat"] = centroid[0]
            df.at[idx, "lon"] = centroid[1]
    return df


async def main():
    df = pd.DataFrame({
        "title": [
            "Sichtung in Berlin am Rhein",       # DE → "Berlin", "Rhein"
            "Beaver near Munich seen yesterday",  # EN → "Munich"
            "Nothing geocodable here",            # → DE-Centroid Fallback
            "Castor à Lyon repéré",               # FR → "Lyon"
            "Already located",                    # → bleibt vorbelegt
        ],
        "description":   ["", "", "", "", ""],
        "language":      ["de", "en", "de", "fr", "en"],
        "lat":           [np.nan, np.nan, np.nan, np.nan, 50.0],
        "lon":           [np.nan, np.nan, np.nan, np.nan, 10.0],
        "location_name": [None, None, None, None, "preset"],
    })

    print("── sync (alt) ──")
    df_old = sync_add_locations(df)
    print(df_old[["title", "lat", "lon", "location_name"]].to_string())

    print("── async (services/geocoding) ──")
    df_new = await async_add_locations(df)
    await close_client()
    print(df_new[["title", "lat", "lon", "location_name"]].to_string())

    print("── Diff ──")
    same = True
    for i in df_old.index:
        old_lat = df_old.at[i, "lat"]
        new_lat = df_new.at[i, "lat"]
        old_lon = df_old.at[i, "lon"]
        new_lon = df_new.at[i, "lon"]
        # Beide NaN → ok; beide gesetzt → muss matchen (Toleranz 0.5°)
        if pd.isna(old_lat) and pd.isna(new_lat):
            print(f"  ✅ row {i}: beide ohne Koordinaten")
            continue
        if pd.isna(old_lat) != pd.isna(new_lat):
            print(f"  ❌ row {i}: NaN-Diff (alt={old_lat}, neu={new_lat})")
            same = False
            continue
        if abs(old_lat - new_lat) < 0.5 and abs(old_lon - new_lon) < 0.5:
            print(f"  ✅ row {i}: {df_old.at[i,'title'][:30]:30s} → ({new_lat:.2f}, {new_lon:.2f})")
        else:
            print(f"  ❌ row {i}: alt=({old_lat}, {old_lon}) neu=({new_lat}, {new_lon})")
            same = False

    if same:
        print("── ✅ geocoding-Pipeline konsistent")


if __name__ == "__main__":
    asyncio.run(main())
