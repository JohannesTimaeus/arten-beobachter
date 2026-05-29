"""Per-(species, source) persistenter Disk-Cache.

Anders als ``services/cache.py`` (Request-basiert, Lifetime = 1 Anfrage)
hält dieser Cache **alle jemals geholten Records** pro (Art × Quelle) in
einer einzigen Parquet-Datei. Eine User-Anfrage wird daraus gefiltert;
fehlende Date-Ranges werden vom Dashboard als „Gap" erkannt und live
nachgezogen.

Scope: nur ``inat`` und ``gbif`` — bei diesen Quellen sind Records
historisch stabil und über `url` global eindeutig. Medien-Quellen
gehören weiter in ``services/cache.py``.

Coverage-Tracking
-----------------
Die Metadata führt eine **Liste expliziter Intervalle** mit, in denen
wir nachweislich gefetcht haben. Naives min/max wäre falsch sobald
zwei disjunkte Anfragen kombiniert werden (z. B. Nov-2025 plus
Mai-2026 → min/max würde Dec–Apr fälschlich als „abgedeckt" markieren).
``save()`` bekommt deshalb die tatsächlich erfolgreich gefetchten
Bereiche als Parameter und merged sie in die Coverage-Liste.

Refresh-Tail
------------
Bei jedem Zugriff werden die letzten ``REFRESH_TAIL_DAYS`` des
**am weitesten rechts gelegenen** Coverage-Intervalls innerhalb der
Anfrage erneut live geholt — sonst übersehen wir spät eingetragene
Records (z. B. ein Foto vom Vortag, das ein User heute auf iNat
hochlädt).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

_CACHE_DIR = Path(__file__).parent.parent / "data" / "persistent_cache"

REFRESH_TAIL_DAYS = 7
_DEDUPE_KEY = "url"

# Metadata-Schema-Version. Caches ohne diese Version stammen aus dem
# alten min/max-Schema (mit potentieller Phantom-Coverage) und werden
# als „leer" behandelt → erzwingt vollständiges Re-Fetch.
_META_VERSION = 2


def _safe_key(species_key: str) -> str:
    return (
        species_key.replace(" ", "_")
                   .replace("ä", "ae")
                   .replace("ö", "oe")
                   .replace("ü", "ue")
    )


def _paths(species_key: str, source: str) -> tuple[Path, Path]:
    base = _CACHE_DIR / f"{_safe_key(species_key)}__{source}"
    return base.with_suffix(".parquet"), base.with_suffix(".meta.json")


@dataclass(slots=True)
class CacheState:
    df: pd.DataFrame
    # Explizite Coverage-Intervalle als (ISO-Date-Start, ISO-Date-End).
    # Sortiert nach Start, überlappungsfrei.
    coverage: list[tuple[str, str]] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return self.df.empty


def _empty_state() -> CacheState:
    return CacheState(df=pd.DataFrame(), coverage=[])


def load(species_key: str, source: str) -> CacheState:
    """Lade kompletten Cache. Bei Fehlen/Korruption oder altem Schema:
    leerer State (was Re-Fetch erzwingt)."""
    p_parquet, p_meta = _paths(species_key, source)
    if not p_parquet.exists():
        return _empty_state()

    meta: dict = {}
    if p_meta.exists():
        try:
            meta = json.loads(p_meta.read_text())
        except Exception as e:
            print(f"[persistent_cache] meta corrupt: {p_meta.name}: {e}")

    # Altes Schema (Version 1, nur min_observed/max_observed) ist nicht
    # vertrauenswürdig — könnte Phantom-Coverage haben. Force Re-Fetch.
    if meta.get("meta_version") != _META_VERSION:
        print(f"[persistent_cache] {p_parquet.name}: altes Meta-Schema, "
              "Coverage wird zurückgesetzt (Re-Fetch erforderlich)")
        return _empty_state()

    try:
        df = pd.read_parquet(p_parquet)
    except Exception as e:
        print(f"[persistent_cache] korrupt: {p_parquet.name}: {e}")
        try:
            p_parquet.rename(p_parquet.with_suffix(".parquet.corrupt"))
        except Exception:
            pass
        return _empty_state()

    raw_coverage = meta.get("coverage", [])
    coverage = [(c[0], c[1]) for c in raw_coverage if len(c) == 2]
    return CacheState(df=df, coverage=coverage)


def save(
    species_key: str,
    source: str,
    df: pd.DataFrame,
    fetched_ranges: list[tuple[str, str]] | None = None,
    existing_coverage: list[tuple[str, str]] | None = None,
) -> CacheState:
    """Atomarer Schreibzugriff. Mergt ``fetched_ranges`` in die
    bestehende Coverage und schreibt Parquet + Metadata.

    Args:
      df: vollständiger DataFrame (alle Cache-Daten, nicht nur Delta).
      fetched_ranges: Date-Range-Tupel, die in diesem Lauf erfolgreich
        gefetcht wurden (z. B. die Gaps des aktuellen Requests). Werden
        in die Coverage gemerged.
      existing_coverage: Vorhandene Coverage aus dem CacheState. Wird
        mit fetched_ranges kombiniert.
    """
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p_parquet, p_meta = _paths(species_key, source)

    if df.empty and not fetched_ranges:
        # Komplett leerer State → Cache entfernen
        p_parquet.unlink(missing_ok=True)
        p_meta.unlink(missing_ok=True)
        return _empty_state()

    # Coverage berechnen
    coverage = list(existing_coverage or [])
    for r in (fetched_ranges or []):
        coverage = _merge_interval(coverage, r)

    # DataFrame atomar schreiben
    if not df.empty:
        tmp_p = p_parquet.with_suffix(".parquet.tmp")
        df.to_parquet(tmp_p, index=False)
        tmp_p.replace(p_parquet)
    else:
        p_parquet.unlink(missing_ok=True)

    meta = {
        "meta_version":   _META_VERSION,
        "species_key":    species_key,
        "source":         source,
        "coverage":       [[a, b] for (a, b) in coverage],
        "n_rows":         int(len(df)),
        "last_refreshed": pd.Timestamp.now().isoformat(timespec="seconds"),
    }
    tmp_m = p_meta.with_suffix(".meta.json.tmp")
    tmp_m.write_text(json.dumps(meta, indent=2))
    tmp_m.replace(p_meta)

    return CacheState(df=df, coverage=coverage)


def _merge_interval(
    coverage: list[tuple[str, str]],
    new: tuple[str, str],
) -> list[tuple[str, str]]:
    """Füge ein Intervall in eine sortierte, überlappungsfreie Liste ein.

    Intervalle, die sich berühren (z. B. [Mar-1, Mar-15] und [Mar-16, Mar-31])
    werden zusammengeführt zu [Mar-1, Mar-31].
    """
    ns = date.fromisoformat(new[0])
    ne = date.fromisoformat(new[1])
    if ns > ne:
        return coverage

    merged_start, merged_end = ns, ne
    untouched: list[tuple[date, date]] = []
    for a, b in coverage:
        cs, ce = date.fromisoformat(a), date.fromisoformat(b)
        if ce + timedelta(days=1) < merged_start or cs > merged_end + timedelta(days=1):
            untouched.append((cs, ce))
        else:
            merged_start = min(merged_start, cs)
            merged_end = max(merged_end, ce)

    untouched.append((merged_start, merged_end))
    untouched.sort()
    return [(s.isoformat(), e.isoformat()) for s, e in untouched]


def compute_gaps(
    request_from: str,
    request_to: str,
    state: CacheState,
    refresh_tail_days: int = REFRESH_TAIL_DAYS,
) -> list[tuple[str, str]]:
    """Date-Range-Intervalle, die live gefetcht werden müssen.

    Logik:
      1. Subtrahiere Coverage-Intervalle von [rf, rt] → echte Gaps.
      2. Finde das rechteste Coverage-Intervall, das in [rf, rt] endet,
         und füge einen Tail-Refresh-Bereich hinzu (immer neu fetchen
         für spät eingetragene Records).
      3. Merge & sortiere die resultierende Gap-Liste.
    """
    rf = date.fromisoformat(request_from)
    rt = date.fromisoformat(request_to)
    if rf > rt:
        return []

    if not state.coverage:
        return [(rf.isoformat(), rt.isoformat())]

    intervals = sorted(
        (date.fromisoformat(a), date.fromisoformat(b))
        for a, b in state.coverage
    )

    gaps: list[tuple[date, date]] = []
    cursor = rf
    for cs, ce in intervals:
        if ce < rf:
            continue
        if cs > rt:
            break
        # Lücke vor diesem Intervall (falls vorhanden)
        if cs > cursor:
            gaps.append((cursor, min(cs - timedelta(days=1), rt)))
        cursor = max(cursor, ce + timedelta(days=1))
        if cursor > rt:
            break
    if cursor <= rt:
        gaps.append((cursor, rt))

    # Tail-Refresh: letztes Coverage-Intervall, das in [rf, rt] hineinreicht
    last_overlap_end: date | None = None
    for cs, ce in intervals:
        if cs > rt or ce < rf:
            continue
        if last_overlap_end is None or ce > last_overlap_end:
            last_overlap_end = ce
    if last_overlap_end is not None:
        tail_start = max(last_overlap_end - timedelta(days=refresh_tail_days - 1), rf)
        tail_end = min(last_overlap_end, rt)
        if tail_start <= tail_end:
            gaps.append((tail_start, tail_end))

    # Mergen + sortieren
    if not gaps:
        return []
    gaps.sort()
    merged: list[tuple[date, date]] = [gaps[0]]
    for s, e in gaps[1:]:
        ls, le = merged[-1]
        if s <= le + timedelta(days=1):
            merged[-1] = (ls, max(le, e))
        else:
            merged.append((s, e))
    return [(s.isoformat(), e.isoformat()) for s, e in merged]


def filter_to_range(df: pd.DataFrame, date_from: str, date_to: str) -> pd.DataFrame:
    """Filtere Cache-DataFrame auf User-Range. Robust gegen NaN-Dates."""
    if df.empty or "published_date" not in df.columns:
        return df
    dates = pd.to_datetime(df["published_date"], errors="coerce")
    mask = (dates >= pd.Timestamp(date_from)) & (dates <= pd.Timestamp(date_to))
    return df[mask].reset_index(drop=True)


def merge_dedupe(
    existing: pd.DataFrame,
    new: pd.DataFrame,
    key: str = _DEDUPE_KEY,
) -> pd.DataFrame:
    """Merge zwei Frames, dedupe by ``key``. Neuer Eintrag gewinnt."""
    if existing.empty:
        return new.reset_index(drop=True) if not new.empty else new
    if new.empty:
        return existing
    combined = pd.concat([existing, new], ignore_index=True)
    if key in combined.columns:
        combined = combined.drop_duplicates(subset=[key], keep="last")
    return combined.reset_index(drop=True)
