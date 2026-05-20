"""Service-Layer-Orchestrator für species_in_media.

``MediaDashboard.load(...)`` ruft alle aktivierten Datenquellen für eine
oder mehrere Arten **parallel** ab, prüft den Disk-Cache vorab, und
aggregiert Fehler statt sie zu werfen. Liefert ein ``DashboardData``-
Objekt für die UI.

Architektur (nach dem Phase-7-Fix):

  1. **Fetch parallel.** Jeder (Art × Quelle)-Job läuft als eigene Task.
     Geocoding passiert hier NICHT mehr — sonst blockiert Nominatims
     1-req/s-Limit alle Quellen gemeinsam.
  2. **Globaler Geocode-Pass.** Nach dem Fetch wird ein einziges
     ``add_locations`` über alle frisch geholten Medien-Zeilen
     ausgeführt, mit einem gemeinsamen Budget (Default 80 Live-Calls).
     Cache-Hits sind frei und werden vorgeschaltet.
  3. **Cache-Save** geschieht NACH dem Geocoding, damit der Disk-Cache
     die Koordinaten bereits enthält und der nächste Lauf nicht erneut
     geocoden muss.

Progress-Callback bekommt einen Stage-Tag (``"fetch"`` oder
``"geocode"``), so kann die UI zweistufig anzeigen.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Awaitable, Callable

import pandas as pd

from api import bluesky, gbif, guardian, inat, kommunen, mastodon, rss
from services import cache as cache_service
from services.geocoding import DEFAULT_MAX_NEW_GEOCODES, add_locations

from species_config import SPECIES

# Quellen, die bereits GPS-Koordinaten liefern → kein Geocoding nötig
_COORD_SOURCES = {"inat", "gbif"}

# Anzeige-Labels (auch von der UI verwendet)
SOURCE_LABELS = {
    "inat":     "iNaturalist 🔬",
    "gbif":     "GBIF 🌍",
    "bluesky":  "Bluesky 🦋",
    "guardian": "The Guardian 📰",
    "mastodon": "Mastodon 🐘",
    "rss":      "NGO-Feeds 📡",
    "kommunen": "Kommunen 🏛️",
}

# Hard-Limit für einen einzelnen load()-Lauf. Wird der überschritten, gibt
# es ein Teilergebnis + Fehler-Banner. 300 s ist großzügig genug für
# umfangreiche Anfragen (z. B. Asiatische Hornisse 6 Monate), aber kappt
# wirklich endlose Hänger.
DEFAULT_LOAD_TIMEOUT_S = 300

# (stage, label, done, total) — stage ∈ {"fetch", "geocode"}
ProgressCallback = Callable[[str, str, int, int], None | Awaitable[None]]


# ── Dataclasses ────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class SourceResult:
    species_key: str
    source:      str
    df:          pd.DataFrame = field(default_factory=pd.DataFrame)
    error:       str | None   = None
    warning:     str | None   = None   # nicht-fataler Hinweis (z. B. Cap erreicht)
    from_cache:  bool         = False
    duration_s:  float        = 0.0

    @property
    def label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source)


@dataclass(slots=True)
class DashboardData:
    species:          list[str]
    sources:          list[str]
    date_from:        str
    date_to:          str
    languages:        list[str]
    df:               pd.DataFrame
    per_source:       list[SourceResult]
    errors:           list[str]
    fetched_at:       datetime
    total_duration_s: float = 0.0
    timed_out:        bool  = False

    @property
    def n_rows(self) -> int:
        return len(self.df)

    def counts_by_source(self) -> dict[str, int]:
        if self.df.empty or "data_source" not in self.df.columns:
            return {}
        return self.df["data_source"].value_counts().to_dict()


# ── Cache-Schlüssel ────────────────────────────────────────────────────────────


def _cache_langs(source: str, languages: list[str]) -> list[str]:
    """Gleiches Schema wie app.py:_cache_langs."""
    if source in ("inat", "gbif", "guardian", "mastodon", "rss", "kommunen"):
        return [source]
    return [f"{source}_{l}" for l in sorted(languages)]


# ── Orchestrator ───────────────────────────────────────────────────────────────


class MediaDashboard:
    def __init__(self, env: dict[str, str] | None = None):
        env = env or {}
        self.guardian_key  = env.get("GUARDIAN_API_KEY")
        self.bsky_handle   = env.get("BLUESKY_HANDLE")
        self.bsky_password = env.get("BLUESKY_APP_PASSWORD")

    # ── ein Quellen-Abruf ──────────────────────────────────────────────────────

    async def _fetch_source(
        self,
        species_key: str,
        cfg: dict,
        source: str,
        date_from: str,
        date_to: str,
        languages: list[str],
    ) -> tuple[pd.DataFrame, str | None]:
        """Reiner API-Call → (DataFrame, optional warning). KEIN Geocoding hier."""
        warning: str | None = None
        if source == "inat":
            raw  = await inat.fetch_observations(
                cfg["inat_taxon"], date_from, date_to,
                taxon_id=cfg.get("inat_taxon_id"),
            )
            rows = inat.to_rows(raw, species_key)

        elif source == "gbif":
            raw, total = await gbif.fetch_observations(
                cfg["gbif_taxon_key"], date_from, date_to,
            )
            rows = gbif.to_rows(raw, species_key)
            # Warnung wenn GBIF mehr Records hätte. Wir checken jeden
            # nennenswerten Gap (>100 Records) — das erfasst sowohl
            # die Cap-Erschöpfung als auch stille Page-Verluste.
            if total > len(rows) + 100:
                ratio = 100 * len(rows) / max(total, 1)
                warning = (
                    f"GBIF: {len(rows):,} von {total:,} verfügbaren Records "
                    f"geladen ({ratio:.0f} %). "
                    "GBIF-Pagination hat ein API-Limit bei Offset >15 000 — "
                    "Zeitraum verkürzen für vollständigere Daten."
                ).replace(",", ".")

        elif source == "bluesky":
            raw  = await bluesky.fetch_posts(
                cfg["bluesky_terms"], date_from, date_to, languages,
                handle=self.bsky_handle, app_password=self.bsky_password,
            )
            rows = bluesky.to_rows(raw, species_key)

        elif source == "guardian":
            if not self.guardian_key:
                raise RuntimeError("GUARDIAN_API_KEY fehlt")
            query    = cfg.get("guardian_query") or cfg["newsapi_query"]
            sections = cfg.get("guardian_sections")
            raw  = await guardian.fetch_articles(
                self.guardian_key, query, date_from, date_to, sections=sections,
            )
            rows = guardian.to_rows(raw, species_key)

        elif source == "mastodon":
            raw  = await mastodon.fetch_posts(cfg.get("mastodon_tags", []), date_from, date_to)
            rows = mastodon.to_rows(raw, species_key)

        elif source == "rss":
            raw  = await rss.fetch_articles(cfg.get("rss_keywords", []), date_from, date_to)
            rows = rss.to_rows(raw, species_key)

        elif source == "kommunen":
            raw  = await kommunen.fetch_articles(cfg.get("kommunen_queries", []), date_from, date_to)
            rows = kommunen.to_rows(raw, species_key)

        else:
            raise ValueError(f"Unbekannte Quelle: {source}")

        return _to_df(rows), warning

    # ── ein Quellen-Job: Cache → Fetch (ohne Geocoding) ────────────────────────

    async def _run_one(
        self,
        species_key: str,
        source: str,
        date_from: str,
        date_to: str,
        languages: list[str],
        refresh: bool,
    ) -> SourceResult:
        t0 = time.perf_counter()
        cfg = SPECIES[species_key]
        clang = _cache_langs(source, languages)
        cache_key = f"{species_key}__{source}"

        # 1. Cache-Lookup (wenn nicht refresh)
        if not refresh:
            cached = cache_service.load_articles(cache_key, date_from, date_to, clang)
            if cached is not None:
                return SourceResult(
                    species_key=species_key,
                    source=source,
                    df=cached,
                    from_cache=True,
                    duration_s=time.perf_counter() - t0,
                )

        # 2. Fetch
        try:
            df, warning = await self._fetch_source(species_key, cfg, source, date_from, date_to, languages)
        except Exception as e:
            return SourceResult(
                species_key=species_key, source=source,
                error=f"{type(e).__name__}: {e}",
                duration_s=time.perf_counter() - t0,
            )

        # 3. Geocoding läuft jetzt GLOBAL nach allen Fetches → hier KEIN add_locations
        # 4. Cache schreiben passiert ebenfalls nach Geocoding (in load())

        return SourceResult(
            species_key=species_key, source=source, df=df,
            warning=warning,
            duration_s=time.perf_counter() - t0,
        )

    # ── Haupt-API ──────────────────────────────────────────────────────────────

    async def load(
        self,
        species:           list[str],
        sources:           list[str],
        date_from:         str,
        date_to:           str,
        languages:         list[str] | None = None,
        refresh:           bool = False,
        progress:          ProgressCallback | None = None,
        max_new_geocodes:  int  = DEFAULT_MAX_NEW_GEOCODES,
        timeout_s:         float = DEFAULT_LOAD_TIMEOUT_S,
    ) -> DashboardData:
        """Lade alle (Art × Quelle)-Kombinationen parallel, dann geocoden.

        Bei Timeout werden **Teilergebnisse** zurückgegeben: alle Quellen,
        die in der Zeit fertig wurden, sind im Ergebnis-DataFrame; die
        unfertigen Quellen tauchen als Fehler-Eintrag auf. So sieht der
        User nicht „0 Einträge", sondern „nur bluesky fehlt".
        """
        # Wir tracken die bisher fertigen Tasks in einem Container, den
        # das innere _load_inner befüllt. Bei Timeout greifen wir genau
        # darauf zu.
        partial: dict = {"results": [], "phase": "fetch"}
        languages = languages or []
        t0 = time.perf_counter()

        try:
            return await asyncio.wait_for(
                self._load_inner(species, sources, date_from, date_to,
                                  languages, refresh, progress,
                                  max_new_geocodes, partial=partial),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            # Teilergebnisse: alle Quellen, die schon zurückkamen.
            results: list[SourceResult] = partial.get("results", [])
            finished = {r.source for r in results}
            missing  = [s for s in sources if s not in finished]
            frames = [r.df for r in results if not r.df.empty]
            df_all = (
                pd.concat(frames, ignore_index=True)
                  .drop_duplicates(subset=["url"])
                  .reset_index(drop=True)
                if frames else pd.DataFrame()
            )
            errors = [
                f"{r.species_key} / {r.label}: {r.error}"
                for r in results if r.error
            ]
            phase = partial.get("phase", "fetch")
            errors.append(
                f"Timeout nach {timeout_s:.0f}s in Phase '{phase}' — "
                f"{len(results)}/{len(sources)} Quellen geladen, "
                f"fehlend: {', '.join(missing) if missing else '–'}"
            )
            return DashboardData(
                species=species, sources=sources,
                date_from=date_from, date_to=date_to,
                languages=languages,
                df=df_all,
                per_source=results,
                errors=errors,
                fetched_at=datetime.now(),
                total_duration_s=time.perf_counter() - t0,
                timed_out=True,
            )

    async def _load_inner(
        self,
        species:           list[str],
        sources:           list[str],
        date_from:         str,
        date_to:           str,
        languages:         list[str],
        refresh:           bool,
        progress:          ProgressCallback | None,
        max_new_geocodes:  int,
        partial:           dict | None = None,
    ) -> DashboardData:
        t0 = time.perf_counter()

        # ── Stage 1: Fetch parallel ───────────────────────────────────────────
        jobs: list[tuple[str, str]] = [(sp, src) for sp in species for src in sources]
        tasks = [
            self._run_one(sp, src, date_from, date_to, languages, refresh)
            for sp, src in jobs
        ]

        # Geteilte Liste, damit load() bei Timeout an Teilergebnisse kommt.
        results: list[SourceResult] = partial["results"] if partial is not None else []
        if partial is not None:
            partial["phase"] = "fetch"
        done = 0
        for coro in asyncio.as_completed(tasks):
            res = await coro
            results.append(res)
            done += 1
            if progress is not None:
                cb = progress("fetch", res.source, done, len(tasks))
                if hasattr(cb, "__await__"):
                    await cb

        # ── Stage 2: Globaler Geocode-Pass ─────────────────────────────────────
        # Nur frisch geholte Medienquellen mit fehlenden Koordinaten brauchen das.
        # Cached Daten enthalten bereits Koordinaten aus dem vorigen Lauf.
        media_results = [
            r for r in results
            if r.source not in _COORD_SOURCES
            and not r.from_cache
            and not r.df.empty
        ]

        if partial is not None:
            partial["phase"] = "geocode"

        if media_results:
            geo_progress = None
            if progress is not None:
                async def geo_progress(i: int, n: int):
                    cb = progress("geocode", "geocoding", i, n)
                    if hasattr(cb, "__await__"):
                        await cb

            # Wir hängen alle Media-DFs aneinander, geocoden einmal,
            # und schreiben die geocodeten Koordinaten zurück.
            big = pd.concat(
                [r.df.assign(_src_idx=i) for i, r in enumerate(media_results)],
                ignore_index=True,
            )
            big = await add_locations(
                big,
                progress=geo_progress,
                max_new_geocodes=max_new_geocodes,
            )
            # Pro Source die geocodeten Slices zurückschreiben
            for i, r in enumerate(media_results):
                r.df = (
                    big[big["_src_idx"] == i]
                    .drop(columns=["_src_idx"])
                    .reset_index(drop=True)
                )

        # ── Stage 3: Cache-Save für frische, nicht-leere Ergebnisse ────────────
        for r in results:
            if r.from_cache or r.error or r.df.empty:
                continue
            try:
                clang = _cache_langs(r.source, languages)
                cache_service.save_articles(
                    r.df,
                    f"{r.species_key}__{r.source}",
                    date_from, date_to, clang,
                )
            except Exception as e:
                print(f"[dashboard] cache save failed for {r.source}/{r.species_key}: {e}")

        # ── Aggregat ──────────────────────────────────────────────────────────
        frames = [r.df for r in results if not r.df.empty]
        df_all = (
            pd.concat(frames, ignore_index=True)
              .drop_duplicates(subset=["url"])
              .reset_index(drop=True)
            if frames else pd.DataFrame()
        )
        errors = [
            f"{r.species_key} / {r.label}: {r.error}"
            for r in results if r.error
        ]
        # Warnungen (z. B. GBIF-Cap erreicht) ebenfalls in die Errors-Liste —
        # die UI rendert beide im selben Banner.
        errors.extend(
            f"{r.species_key} / {r.label}: {r.warning}"
            for r in results if r.warning
        )

        return DashboardData(
            species=species,
            sources=sources,
            date_from=date_from,
            date_to=date_to,
            languages=languages,
            df=df_all,
            per_source=results,
            errors=errors,
            fetched_at=datetime.now(),
            total_duration_s=time.perf_counter() - t0,
        )


# ── Helper ─────────────────────────────────────────────────────────────────────


def _to_df(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "data_source" not in df.columns:
        df["data_source"] = "unknown"
    df = df.drop_duplicates(subset=["url"]).reset_index(drop=True)
    return df
