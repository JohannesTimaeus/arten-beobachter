"""Parquet-basierter Disk-Cache für Medienquellen-DataFrames.

Bewusst synchron: nur lokales Datei-I/O, blockiert den Event-Loop für
1-2 ms. Für iNat/GBIF nutzt das Dashboard stattdessen den persistenten
(species × source)-Cache in ``services/persistent_cache.py``.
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
    """Lade einen Cache-Eintrag. Bei korrupten Parquet-Dateien gibt es
    einen Cache-Miss zurück und die defekte Datei wird beiseite geräumt,
    damit der nächste Save sauber neu schreiben kann.
    """
    path = _cache_path(species_key, date_from, date_to, languages)
    if not path.exists():
        return None
    try:
        return pd.read_parquet(path)
    except Exception as e:
        # Datei könnte durch abgebrochene Schreibvorgänge defekt sein.
        # Wir verschieben sie in eine .corrupt-Datei (kein Verlust) und
        # liefern einen Cache-Miss, sodass die Pipeline neu fetcht.
        print(f"[cache] korrupter Eintrag {path.name}: {e}")
        try:
            path.rename(path.with_suffix(path.suffix + ".corrupt"))
        except Exception:
            pass
        return None


def save_articles(
    df: pd.DataFrame,
    species_key: str,
    date_from: str,
    date_to: str,
    languages: list[str],
) -> None:
    """Atomarer Schreibzugriff: erst in .tmp schreiben, dann umbenennen.

    So bleibt nie eine halbgeschriebene Parquet-Datei zurück, selbst wenn
    der Server während des Schreibens abbricht.
    """
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(species_key, date_from, date_to, languages)
    tmp  = path.with_suffix(path.suffix + ".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(path)              # atomarer Move auf POSIX


def list_cached_queries() -> list[str]:
    """Return human-readable descriptions of all cached queries."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return [p.stem for p in sorted(_CACHE_DIR.glob("*.parquet"))]
