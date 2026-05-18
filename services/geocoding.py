"""Geocoding-Pipeline: extrahiert Ortsangaben aus Artikeltexten und
geokodiert sie über Nominatim mit Sprach-Centroid als Fallback.

Wrapper um:
- ``api.geocoder.geocode_first`` (HTTP-Call mit Cache + Rate-Limit)
- ``src.text_extractor.extract_location_hints`` (Regex-NER)
- ``species_config.LANGUAGE_CENTROIDS`` (Sprach-Centroid-Fallback)

Liefert eine asynchrone Variante von ``app.py:_add_locations`` aus der
alten Streamlit-Implementierung. Akzeptiert optional einen Progress-
Callback (z. B. für NiceGUI-``ui.linear_progress``).
"""

from __future__ import annotations

from typing import Awaitable, Callable

import pandas as pd

from api.geocoder import geocode_first
from src.text_extractor import extract_location_hints

from species_config import LANGUAGE_CENTROIDS

ProgressCallback = Callable[[int, int], None | Awaitable[None]]


async def add_locations(
    df: pd.DataFrame,
    progress: ProgressCallback | None = None,
) -> pd.DataFrame:
    """Geocode rows without coordinates via text extraction + Nominatim.

    Modifiziert eine Kopie von ``df``. Erwartet die Spalten ``lat``, ``lon``,
    ``title``, ``description``, ``language``. ``location_name`` wird neu
    gesetzt, wenn ein Treffer gefunden wurde.
    """
    df = df.copy()
    needs_geo = df[df["lat"].isna()].index.tolist()
    total = len(needs_geo)

    for i, idx in enumerate(needs_geo):
        if progress is not None:
            res = progress(i + 1, total)
            if hasattr(res, "__await__"):
                await res

        row  = df.loc[idx]
        text = f"{row['title']} {row.get('description', '')}"
        hints = extract_location_hints(text)
        if hints:
            result = await geocode_first(hints)
            if result:
                df.at[idx, "lat"] = result[0]
                df.at[idx, "lon"] = result[1]
                df.at[idx, "location_name"] = result[2]
                continue

        # Fallback: Sprach-Centroid
        lang = str(row.get("language") or "").lower()[:2]
        centroid = LANGUAGE_CENTROIDS.get(lang)
        if centroid:
            df.at[idx, "lat"] = centroid[0]
            df.at[idx, "lon"] = centroid[1]

    return df
