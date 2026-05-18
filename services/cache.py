"""Parquet-basierter Disk-Cache für Artikel-DataFrames.

API-kompatibel zu ``src/media_cache.py`` — gleiches Pfad-Schema, gleicher
Schlüssel. Bewusst synchron: nur lokales Datei-I/O, blockiert den
Event-Loop für 1-2 ms.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

_CACHE_DIR = Path(__file__).parent.parent / "data" / "articles"


def _cache_path(
    species_key: str,
    date_from: str,
    date_to: str,
    languages: list[str],
) -> Path:
    lang_str = "-".join(sorted(languages))
    safe_key = (
        species_key.replace(" ", "_")
                   .replace("ä", "ae")
                   .replace("ö", "oe")
                   .replace("ü", "ue")
    )
    return _CACHE_DIR / f"{safe_key}_{date_from}_{date_to}_{lang_str}.parquet"


def cache_exists(species_key: str, date_from: str, date_to: str, languages: list[str]) -> bool:
    return _cache_path(species_key, date_from, date_to, languages).exists()


def load_articles(
    species_key: str,
    date_from: str,
    date_to: str,
    languages: list[str],
) -> pd.DataFrame | None:
    path = _cache_path(species_key, date_from, date_to, languages)
    if not path.exists():
        return None
    return pd.read_parquet(path)


def save_articles(
    df: pd.DataFrame,
    species_key: str,
    date_from: str,
    date_to: str,
    languages: list[str],
) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(species_key, date_from, date_to, languages)
    df.to_parquet(path, index=False)


def list_cached_queries() -> list[str]:
    """Return human-readable descriptions of all cached queries."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return [p.stem for p in sorted(_CACHE_DIR.glob("*.parquet"))]
