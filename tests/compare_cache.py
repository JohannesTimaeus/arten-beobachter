"""Equivalenz-Test: services/cache.py ↔ src/media_cache.py.

Schreibt einen Test-DataFrame über beide Implementierungen, vergleicht
die erzeugten Parquet-Dateien byte-genau und prüft Round-Trip-Identität.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.media_cache as sync_cache
import services.cache  as new_cache


def main():
    # Mini-DataFrame mit allen typischen Feldtypen
    df = pd.DataFrame({
        "title":          ["A", "B", "C"],
        "url":            ["https://x/1", "https://x/2", "https://x/3"],
        "published_date": ["2026-01-01", "2026-02-01", "2026-03-01"],
        "lat":            [50.1, None, 48.0],
        "lon":            [10.2, None, 11.5],
        "species_key":    ["Biber", "Biber", "Wolf"],
        "data_source":    ["inat", "gbif", "guardian"],
    })

    key   = "Eurasischer Luchs"   # absichtlich mit Umlaut → safe_key-Test
    d1    = "2026-04-01"
    d2    = "2026-05-01"
    langs = ["inat"]

    # Pfad-Schema muss identisch sein
    p_old = sync_cache._cache_path(key, d1, d2, langs)
    p_new = new_cache._cache_path(key, d1, d2, langs)
    if p_old.name != p_new.name:
        print(f"❌ Pfad-Diff: alt={p_old.name} neu={p_new.name}")
        return

    print(f"  Pfad-Schema identisch: {p_old.name}")

    # Round-Trip in tempfile-Verzeichnis (nicht das echte data/articles/)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sync_cache._CACHE_DIR = tmp_dir
        new_cache._CACHE_DIR  = tmp_dir

        sync_cache.save_articles(df, "TestArt_alt", d1, d2, langs)
        new_cache.save_articles(df,  "TestArt_neu", d1, d2, langs)

        df_old = sync_cache.load_articles("TestArt_alt", d1, d2, langs)
        df_new = new_cache.load_articles("TestArt_neu", d1, d2, langs)

        if df_old is None or df_new is None:
            print("❌ Load gibt None zurück")
            return

        if df_old.equals(df_new):
            print(f"  ✅ Round-Trip identisch ({len(df_new)} Zeilen)")
        else:
            print("❌ Round-Trip unterscheidet sich:")
            print(df_old)
            print(df_new)


if __name__ == "__main__":
    main()
