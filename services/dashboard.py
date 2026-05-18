"""Service-Layer-Orchestrator für species_in_media.

``MediaDashboard.load(...)`` ruft alle aktivierten Datenquellen für eine
oder mehrere Arten **parallel** ab, prüft den Disk-Cache vorab, leitet
Mediendaten durch die Geocoding-Pipeline und aggregiert Fehler statt sie
zu werfen. Liefert ein ``DashboardData``-Objekt für die UI.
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
from services.geocoding import add_locations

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

ProgressCallback = Callable[[str, int, int], None | Awaitable[None]]


# ── Dataclasses ────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class SourceResult:
    """Ergebnis eines einzelnen (Art × Quelle)-Abrufs."""
    species_key: str
    source:      str
    df:          pd.DataFrame = field(default_factory=pd.DataFrame)
    error:       str | None   = None
    from_cache:  bool         = False
    duration_s:  float        = 0.0

    @property
    def label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source)


@dataclass(slots=True)
class DashboardData:
    """Aggregiertes Ergebnis aller (Art × Quelle)-Abrufe."""
    species:         list[str]
    sources:         list[str]
    date_from:       str
    date_to:         str
    languages:       list[str]
    df:              pd.DataFrame
    per_source:      list[SourceResult]
    errors:          list[str]
    fetched_at:      datetime
    total_duration_s: float = 0.0

    @property
    def n_rows(self) -> int:
        return len(self.df)

    def counts_by_source(self) -> dict[str, int]:
        if self.df.empty or "data_source" not in self.df.columns:
            return {}
        return self.df["data_source"].value_counts().to_dict()


# ── Cache-Schlüssel ────────────────────────────────────────────────────────────


def _cache_langs(source: str, languages: list[str]) -> list[str]:
    """Gleiches Schema wie app.py:_cache_langs, damit alte Cache-Dateien
    weiterverwendbar bleiben."""
    if source in ("inat", "gbif", "guardian", "mastodon", "rss", "kommunen"):
        return [source]
    return [f"{source}_{l}" for l in sorted(languages)]


# ── Orchestrator ───────────────────────────────────────────────────────────────


class MediaDashboard:
    """Holt + cacht Artikel- und Fundortdaten für eine oder mehrere Arten.

    Erwartet eine Env-Map (zumindest mit ``GUARDIAN_API_KEY``,
    ``BLUESKY_HANDLE`` und ``BLUESKY_APP_PASSWORD``, falls die jeweiligen
    Quellen aktiviert sein sollen).
    """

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
    ) -> pd.DataFrame:
        """Reiner API-Call → DataFrame. Wirft Exceptions an Orchestrator."""
        if source == "inat":
            raw  = await inat.fetch_observations(
                cfg["inat_taxon"], date_from, date_to,
                taxon_id=cfg.get("inat_taxon_id"),
            )
            rows = inat.to_rows(raw, species_key)

        elif source == "gbif":
            raw  = await gbif.fetch_observations(cfg["gbif_taxon_key"], date_from, date_to)
            rows = gbif.to_rows(raw, species_key)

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

        return _to_df(rows)

    # ── ein Quellen-Job: Cache → Fetch → Geocode → Save ────────────────────────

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
            df = await self._fetch_source(species_key, cfg, source, date_from, date_to, languages)
        except Exception as e:
            return SourceResult(
                species_key=species_key, source=source,
                error=f"{type(e).__name__}: {e}",
                duration_s=time.perf_counter() - t0,
            )

        if df.empty:
            return SourceResult(
                species_key=species_key, source=source, df=df,
                duration_s=time.perf_counter() - t0,
            )

        # 3. Geocoding für Medienquellen
        if source not in _COORD_SOURCES:
            try:
                df = await add_locations(df)
            except Exception as e:
                # Geocoding-Fehler ist nicht fatal — Zeilen behalten ohne Koords
                print(f"[dashboard] geocoding failed for {source}/{species_key}: {e}")

        # 4. Cache schreiben
        try:
            cache_service.save_articles(df, cache_key, date_from, date_to, clang)
        except Exception as e:
            print(f"[dashboard] cache save failed for {source}/{species_key}: {e}")

        return SourceResult(
            species_key=species_key, source=source, df=df,
            duration_s=time.perf_counter() - t0,
        )

    # ── Haupt-API ──────────────────────────────────────────────────────────────

    async def load(
        self,
        species:    list[str],
        sources:    list[str],
        date_from:  str,
        date_to:    str,
        languages:  list[str] | None = None,
        refresh:    bool = False,
        progress:   ProgressCallback | None = None,
    ) -> DashboardData:
        """Lade alle (Art × Quelle)-Kombinationen parallel.

        ``refresh=True`` umgeht den Cache und holt frisch.
        ``progress(source, done, total)`` wird (falls gesetzt) nach jedem
        fertigen Job aufgerufen — synchron oder async.
        """
        languages = languages or []
        t0 = time.perf_counter()

        jobs: list[tuple[str, str]] = [(sp, src) for sp in species for src in sources]
        tasks = [
            self._run_one(sp, src, date_from, date_to, languages, refresh)
            for sp, src in jobs
        ]

        # asyncio.as_completed um Progress live zu melden
        results: list[SourceResult] = []
        done = 0
        for coro in asyncio.as_completed(tasks):
            res = await coro
            results.append(res)
            done += 1
            if progress is not None:
                cb = progress(res.source, done, len(tasks))
                if hasattr(cb, "__await__"):
                    await cb

        # Aggregieren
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
