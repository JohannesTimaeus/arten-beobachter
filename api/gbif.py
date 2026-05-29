"""Async GBIF occurrence API client mit adaptivem Date-Range-Chunking.

Hintergrund: GBIFs Search-API kann offset > ~15 000 nicht zuverlässig
bedienen — Pages mit höherem Offset hängen bzw. liefern still leere
Antworten (empirisch verifiziert 2026-05-21 mit Vespa velutina,
count=41 974). Eine reine offset-Pagination cappt damit jede Anfrage
auf ~15 000 Records.

Strategie hier: rekursives Datums-Splitting. Pro Aufruf:
  1. ``count``-Peek (limit=1) für das Gesamtfenster.
  2. Wenn ``count <= _SAFE_COUNT``: alle Pages für das Fenster parallel
     holen.
  3. Sonst Fenster in der Mitte teilen (überlappungsfrei), Counts für
     beide Hälften parallel peeken, beide Hälften rekursiv abarbeiten.
  4. Rekursion endet bei 1-Tages-Fenstern. Ein einzelner Tag mit mehr
     als ``_SAFE_COUNT`` Records ist für unsere Arten unrealistisch,
     wird aber sauber als Warnung gemeldet.

Vorteil gegenüber der vorigen ``_MAX_PAGES=20``-Kappung: alle Daten,
die GBIF im Zeitraum vorhält, werden tatsächlich abgerufen — solange
sich das Fenster in Sub-Fenster mit jeweils < 15 000 Records zerlegen
lässt.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import httpx

from .http_client import get_client

_BASE = "https://api.gbif.org/v1/occurrence/search"
_PER_PAGE = 300

# Schwelle für Splitting. Bewusst tief unter der harten Offset-Grenze
# (~15 000), weil GBIFs offset-Pagination intern O(n) ist: ein Request
# mit offset=14 000 ist deutlich langsamer als einer mit offset=2 000.
# Mit _SAFE_COUNT=3 000 bleibt jeder Page-Request flach (max offset
# ~2 700) — mehr Chunks, aber jeder einzelne Request ist schnell und
# die Chunks laufen ohnehin parallel.
_SAFE_COUNT = 3_000

# Globaler Concurrency-Cap. 8 läuft mit Retry-Logik stabil und gibt
# nochmal Durchsatz gegenüber 6; höher triggert vermehrt 429/5xx.
_CONCURRENCY = 8

# Netzwerk-Fehlerklassen, bei denen Retry sinnvoll ist (transient).
_RETRYABLE_NET = (
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
    httpx.PoolTimeout,
    httpx.ConnectError,
    httpx.ReadTimeout,
    httpx.ConnectTimeout,
)
# HTTP-Statuscodes, bei denen Retry sinnvoll ist (Rate-Limit, transient
# 5xx). Andere 4xx werfen sofort.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _params(taxon_key: int, d_from: str, d_to: str, *, offset: int, limit: int) -> dict:
    return {
        "taxonKey":      taxon_key,
        "continent":     "EUROPE",
        "hasCoordinate": "true",
        "basisOfRecord": "HUMAN_OBSERVATION",
        "eventDate":     f"{d_from},{d_to}",
        "limit":         limit,
        "offset":        offset,
    }


async def _request(params: dict, sem: asyncio.Semaphore, max_retries: int = 4) -> dict:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            async with sem:
                resp = await asyncio.wait_for(
                    get_client().get(_BASE, params=params),
                    timeout=30.0,
                )
            if resp.status_code in _RETRYABLE_STATUS:
                last_exc = httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp,
                )
                if attempt < max_retries:
                    # Exponential backoff: 0.5, 1.5, 4.5, 13.5 s
                    await asyncio.sleep(0.5 * (3 ** attempt))
                    continue
                raise last_exc
            resp.raise_for_status()
            return resp.json()
        except _RETRYABLE_NET as e:
            last_exc = e
            if attempt < max_retries:
                await asyncio.sleep(0.5 * (3 ** attempt))
                continue
            raise
        except asyncio.TimeoutError as e:
            last_exc = e
            if attempt < max_retries:
                await asyncio.sleep(0.5 * (3 ** attempt))
                continue
            raise
    assert last_exc is not None  # für mypy
    raise last_exc


async def _count(taxon_key: int, d_from: str, d_to: str, sem: asyncio.Semaphore) -> int:
    """Billiger count-Peek via limit=1."""
    data = await _request(
        _params(taxon_key, d_from, d_to, offset=0, limit=1),
        sem,
    )
    return int(data.get("count", 0))


async def _fetch_window(
    taxon_key: int,
    d_from: str,
    d_to: str,
    count: int,
    sem: asyncio.Semaphore,
) -> list[dict]:
    """Alle Pages eines Fensters parallel holen.

    Voraussetzung: ``count`` ist die GBIF-Gesamtzahl für genau dieses
    Fenster und ``count <= _SAFE_COUNT`` — sonst wird intern auf
    ``_SAFE_COUNT`` gekürzt.
    """
    if count <= 0:
        return []
    effective = min(count, _SAFE_COUNT)
    pages = -(-effective // _PER_PAGE)

    async def _page(p: int) -> list[dict]:
        data = await _request(
            _params(taxon_key, d_from, d_to, offset=p * _PER_PAGE, limit=_PER_PAGE),
            sem,
        )
        return data.get("results", [])

    results = await asyncio.gather(
        *(_page(p) for p in range(pages)),
        return_exceptions=True,
    )
    rows: list[dict] = []
    for p, r in enumerate(results):
        if isinstance(r, BaseException):
            print(f"[GBIF] page {p} ({d_from}…{d_to}) "
                  f"{type(r).__name__}: {r!s}")
            continue
        rows.extend(r)
    return rows


def _midpoint(d_from: str, d_to: str) -> tuple[str, str]:
    """Zerlegt [d_from, d_to] in [d_from, mid] und [mid+1d, d_to]."""
    a = date.fromisoformat(d_from)
    b = date.fromisoformat(d_to)
    mid = a + (b - a) // 2
    return mid.isoformat(), (mid + timedelta(days=1)).isoformat()


async def _walk(
    taxon_key: int,
    d_from: str,
    d_to: str,
    count: int,
    sem: asyncio.Semaphore,
    warnings: list[str],
) -> list[dict]:
    """Rekursiver Walk mit Fehlertoleranz: einzelne Sub-Chunk-Fehler
    zerstören nicht die ganze Anfrage."""
    if count <= _SAFE_COUNT:
        try:
            return await _fetch_window(taxon_key, d_from, d_to, count, sem)
        except Exception as e:
            print(f"[GBIF] window fetch failed {d_from}…{d_to}: "
                  f"{type(e).__name__}: {e}")
            warnings.append(
                f"{d_from}…{d_to}: Sub-Chunk fehlgeschlagen ({type(e).__name__})"
            )
            return []

    if d_from == d_to:
        # 1-Tages-Fenster mit Überlauf — Rekursions-Ende.
        warnings.append(
            f"GBIF: {d_from} hat {count:,} Records, nur {_SAFE_COUNT:,} "
            "abrufbar (API-Offset-Limit)".replace(",", ".")
        )
        try:
            return await _fetch_window(taxon_key, d_from, d_to, _SAFE_COUNT, sem)
        except Exception as e:
            print(f"[GBIF] window fetch failed (1-day) {d_from}: "
                  f"{type(e).__name__}: {e}")
            return []

    mid, next_day = _midpoint(d_from, d_to)
    # Count-Peeks fehlertolerant: bei Fehler nehmen wir einen großen
    # Wert an, was zu weiterem Splitten führt — gibt der Anfrage eine
    # zweite Chance über kleinere Sub-Chunks.
    count_results = await asyncio.gather(
        _count(taxon_key, d_from, mid, sem),
        _count(taxon_key, next_day, d_to, sem),
        return_exceptions=True,
    )
    fallback_count = max(count, _SAFE_COUNT + 1)
    left_count = (
        fallback_count if isinstance(count_results[0], BaseException)
        else count_results[0]
    )
    right_count = (
        fallback_count if isinstance(count_results[1], BaseException)
        else count_results[1]
    )

    # Sub-Walks ebenfalls fehlertolerant — wenn eine Hälfte ausfällt,
    # liefern wir wenigstens die andere zurück statt komplett zu scheitern.
    sub_results = await asyncio.gather(
        _walk(taxon_key, d_from, mid, left_count, sem, warnings),
        _walk(taxon_key, next_day, d_to, right_count, sem, warnings),
        return_exceptions=True,
    )
    out: list[dict] = []
    for which, r in zip(("left", "right"), sub_results):
        if isinstance(r, BaseException):
            print(f"[GBIF] {which} walk failed {d_from}…{d_to}: "
                  f"{type(r).__name__}: {r}")
            warnings.append(f"{d_from}…{d_to} ({which}): {type(r).__name__}")
            continue
        out.extend(r)
    return out


async def fetch_observations(
    taxon_key: int,
    date_from: str,
    date_to: str,
) -> tuple[list[dict], int]:
    """Fetch GBIF occurrences mit adaptivem Date-Range-Chunking.

    Liefert ``(results, total_count)``:
      - ``results``: deduplizierte Records (nach gbifID).
      - ``total_count``: GBIFs eigene Gesamtzahl für das Gesamtfenster.
        Dashboard nutzt das, um bei Lücken (echten Limits, nicht
        Chunking-Restlücken) eine Warnung anzuzeigen.
    """
    sem = asyncio.Semaphore(_CONCURRENCY)
    warnings: list[str] = []

    try:
        total = await _count(taxon_key, date_from, date_to, sem)
    except Exception as e:
        print(f"[GBIF] count failed: {e}")
        return [], 0

    if total <= 0:
        return [], 0

    try:
        raw = await _walk(taxon_key, date_from, date_to, total, sem, warnings)
    except Exception as e:
        print(f"[GBIF] walk failed: {e}")
        return [], total

    # Dedupe via gbifID — Date-Windows sind überlappungsfrei, aber
    # GBIF kann denselben Record gelegentlich mehrfach zurückgeben.
    seen: set = set()
    deduped: list[dict] = []
    for r in raw:
        gid = r.get("gbifID") or r.get("key")
        if gid is None or gid in seen:
            if gid is None:
                deduped.append(r)
            continue
        seen.add(gid)
        deduped.append(r)

    for w in warnings:
        print(f"[GBIF] {w}")

    return deduped, total


_INAT_DATASET_KEY = "50c9509d-22c7-4a22-a47d-8c48425ef4a7"


def to_rows(observations: list[dict], species_key: str) -> list[dict]:
    """Normalise GBIF results to the shared schema.

    iNaturalist-Records werden ausgefiltert; sie laufen separat über api.inat.
    """
    rows = []
    for obs in observations:
        if obs.get("datasetKey") == _INAT_DATASET_KEY:
            continue

        lat = obs.get("decimalLatitude")
        lon = obs.get("decimalLongitude")
        if lat is None or lon is None:
            continue

        gbif_id     = obs.get("gbifID") or obs.get("key") or ""
        url         = f"https://www.gbif.org/occurrence/{gbif_id}" if gbif_id else ""
        event_date  = (obs.get("eventDate") or "")[:10]
        dataset     = obs.get("datasetName") or obs.get("institutionCode") or "GBIF"
        locality    = obs.get("locality") or ""
        state       = obs.get("stateProvince") or ""
        country     = obs.get("countryCode") or ""
        location    = locality or ", ".join(filter(None, [state, country]))
        sci_name    = obs.get("species") or obs.get("scientificName") or species_key

        rows.append({
            "title":          f"{sci_name} – {location}" if location else sci_name,
            "description":    obs.get("occurrenceRemarks") or "",
            "url":            url,
            "published_date": event_date,
            "source_name":    f"GBIF ({dataset})",
            "language":       "gbif",
            "species_key":    species_key,
            "lat":            float(lat),
            "lon":            float(lon),
            "location_name":  location,
            "data_source":    "gbif",
        })
    return rows
