# Migrationsplan: Streamlit → NiceGUI

**Branch:** `feature/nicegui-migration`
**Stand:** 2026-05-18
**Briefing:** `info for NiceGui/BRIEFING.md`

---

## Phase 0 — Vorbereitung

- Branch `feature/nicegui-migration` anlegen
- Sandbox-Test: Briefing-`app.py` lokal mit Beispiel-Endpoints zum Laufen bringen, NiceGUI-Konzepte verifizieren (`ui.leaflet`, `ui.echart`, `ui.aggrid`, `app.storage.tab`)
- Aktuelle NiceGUI-Doku abrufen (https://nicegui.io/documentation)
- **Open Issue klären:** HuggingFace Spaces unterstützt NiceGUI nur als **Docker Space** (nicht als Streamlit-Space). Falls Deploy-Kontinuität wichtig ist → neuer Space nötig oder Render/Fly.io als Alternative

## Phase 1 — Backend asynchron machen

Die bestehenden Clients in `src/` verwenden `requests` (synchron). Async-Umstellung ist Voraussetzung für NiceGUI:

| Datei | Migration |
|-------|-----------|
| `src/inat_client.py` | `requests` → `httpx.AsyncClient` |
| `src/gbif_client.py` | dito (5 parallele Pagination-Calls schon vorhanden — perfekt für `asyncio.gather`) |
| `src/bluesky_client.py` | dito + async Auth-Token |
| `src/guardian_client.py` | dito (Sektionen parallel statt sequentiell) |
| `src/mastodon_client.py` | dito |
| `src/rss_client.py` | `feedparser` ist sync — entweder in Threadpool via `asyncio.to_thread()` oder `aiohttp` + manuelles Parsing |
| `src/kommunen_client.py` | dito |
| `src/geocoder.py` | Nominatim-Calls async |

Tests pro Modul: alte und neue Version geben identische Datensätze zurück.

## Phase 2 — Neue Ordnerstruktur

```
species_in_media/
├── app.py                    # nur ui.run()
├── api/
│   ├── http_client.py        # geteilter httpx.AsyncClient
│   ├── inat.py               # (aus src/inat_client.py)
│   ├── gbif.py
│   ├── bluesky.py
│   ├── guardian.py
│   ├── mastodon.py
│   ├── rss.py
│   └── kommunen.py
├── services/
│   ├── dashboard.py          # orchestriert alle Quellen parallel
│   ├── geocoding.py          # bestehend, async
│   └── cache.py              # Parquet-Disk-Cache bleibt
├── ui/
│   ├── pages.py              # @ui.page('/')
│   ├── components.py         # Karten, Filter, Banner
│   ├── map_view.py           # ui.leaflet-Wrapper
│   ├── timeline_view.py      # ui.echart-Wrapper
│   ├── list_view.py          # ui.aggrid-Wrapper
│   └── country_view.py
└── species_config.py         # unverändert
```

## Phase 3 — Service-Layer

Klasse `MediaDashboard` mit `load(species, sources, date_from, date_to, languages)`:
- ruft alle aktiven Quellen via `asyncio.gather(..., return_exceptions=True)` parallel ab
- aggregiert Fehler in `errors: list[str]` (statt `st.warning` pro Quelle)
- liefert `DashboardData`-Dataclass mit verarbeiteten DataFrames

Disk-Cache (`media_cache.py`) bleibt — wird vom Service-Layer benutzt, **bevor** API-Calls feuern. Zusätzlich `cachetools.TTLCache` als In-Memory-Schicht im API-Layer.

## Phase 4 — UI-Migration

**Mapping Streamlit → NiceGUI:**

| Streamlit | NiceGUI |
|-----------|---------|
| `st.sidebar.checkbox` etc. | `ui.drawer()` mit `ui.checkbox`, mobile-klappbar |
| `st.date_input` | `ui.date` |
| `st.button` | `ui.button` mit `loading`-State während Fetch |
| `st.tabs([...])` | `ui.tabs` + `ui.tab_panels` |
| `streamlit.components.v1.html(folium_html)` | **`ui.leaflet`** (native, kein HTML-Injection nötig) |
| Altair Bar Chart | `ui.echart` (oder `ui.plotly`) |
| Markdown-Liste (`for row in df`) | `ui.aggrid` mit Pagination |
| `st.session_state` | `app.storage.tab` |
| `st.spinner` | `load_btn.props('loading')` + `ui.notify` |

**Responsive Layout** (Briefing-Pflicht):
- Mobile: `flex flex-col`, Sidebar als `ui.drawer` mit Burger-Toggle
- Desktop: `flex flex-row` mit fixer linker Spalte
- Karten-Grid: `grid-cols-1 md:grid-cols-2 xl:grid-cols-3`

## Phase 5 — Folium → ui.leaflet

Größte technische Hürde. NiceGUIs `ui.leaflet`:
- direkt JavaScript-Leaflet, kein Folium-Wrapper
- Marker via `m.marker(latlng=..., options={...})`
- GeoJSON via `m.generic_layer('geoJSON', {...})`
- Natural Earth Layer kann als GeoJSON eingebunden werden (Shapefile vorher konvertieren oder dynamisch via geopandas)
- Vollbild-Button: Leaflet hat natives `L.control.fullscreen()` via Plugin

`media_map.py` wird neu geschrieben — die `assign_countries()`-Logik aus geopandas bleibt.

## Phase 6 — PWA + Deployment

- `ui.run(pwa=True, title=..., favicon=...)`
- Icons (192×192, 512×512) generieren — aus 🦋/🦫 als PNG
- Manifest-Theme-Color setzen
- Dockerfile für HuggingFace Docker Space schreiben
- Secrets-Handling: `os.environ` weiter via `app.on_startup`

## Phase 7 — Validierung & Migration-Cutover

- Parallel-Test: beide Versionen mit gleichem Datensatz, Diff prüfen
- Browser-Test auf Mobile (echte Geräte oder Chrome DevTools)
- HF-Deploy auf separatem Space (`species-noticias-nicegui`), erst nach Bewährung in `main` mergen
- Streamlit-`app.py` als `app_streamlit_legacy.py` archivieren (falls Rollback nötig)

---

## Geschätzte Gesamtzeit
**12–17 produktive Sitzungen** — abhängig davon, wie tief wir bei einzelnen Quellen reingehen.

## Risiken / offene Fragen

1. **Folium-Feature-Parität:** Cluster-Marker, GeoJsonPopup, Natural-Earth-Boundaries — alles muss in Leaflet nachgebaut werden
2. **HuggingFace-Deploy:** Docker-Space-Setup ist neu; eventuell auf Render/Fly.io ausweichen
3. **`feedparser` ist synchron:** entweder via `asyncio.to_thread` (pragmatisch) oder ersetzen
4. **Streamlit-Caches (`@st.cache_data`)** existieren nicht — falls vorhanden, müssen wir die abdecken

---

## Phase-7-Ergebnisse (2026-05-29)

**Cutover abgeschlossen.** NiceGUI-Variante ist seit ~10 Tagen produktiv
auf `Sueamit/Arten-Beobachter` (HF Docker Space), die ursprüngliche
Streamlit-Variante bleibt unangetastet als separater Space
`Sueamit/species-noticias`.

Wir haben uns gegen das ``app_streamlit_legacy.py``-Archivieren
entschieden und stattdessen klar geschnitten:

- ``app.py`` (Streamlit-Entry-Point) gelöscht
- ``src/`` (alle synchronen Datenquellen-Clients + `media_cache.py` +
  `media_map.py` + `geocoder.py`) gelöscht
- ``src/text_extractor.py`` als einzige weiter genutzte Datei in
  ``services/text_extractor.py`` umgezogen
- ``tests/compare_*.py`` (Phase-1-Equivalenz-Tests, haben ihren Zweck
  erfüllt) gelöscht
- ``requirements.txt`` um ``streamlit``, ``folium``, ``altair``,
  ``requests`` bereinigt — Docker-Image deutlich schlanker
- Rollback bei Bedarf via ``git revert`` möglich, da Phase 7 als ein
  Commit angelegt ist

---

## Datenpipeline-Härtung (2026-05-21)

Nach Browser-Tests von Phase 6 fielen mehrere schwerwiegende Probleme auf:
„Bar klebt bei 95 %", „keine Daten obwohl Quellen fertig", „GBIF-Timeout",
„iNat/GBIF-Zahlen konstant trotz längerem Zeitraum". Diese Runde:

**UI-Klarheit**
- Drawer hat jetzt **zwei separate Progress-Balken** (Abruf + Geokodierung),
  je 22 px hoch mit Rahmen; diskrete `done/total`-Zähler statt Zeit-
  Schätzungen, die häufig daneben lagen. Bar bleibt nie mehr bei 95 % kleben
- „Art auswählen" als floating-label im Dropdown
- Bei Timeout zeigt UI den **echten Stand**, nicht „100 % fertig"

**Robustheit**
- `services/cache.py` liest defensiv: korrupte Parquet-Dateien werden zu
  `.corrupt` umbenannt, kein Crash mehr
- `services/cache.py` schreibt **atomar** via `tmp → replace`, abgebrochene
  Schreibvorgänge hinterlassen keine halben Dateien mehr
- `dashboard.load()` liefert **Teilergebnisse bei Timeout** (300 s Cap)
  inkl. Banner welche Quellen gefehlt haben

**Geocoding 4× schneller**
- Nominatim → **Photon** (komoot-hosted, OSM-Daten, ~200 ms statt 1.1 s
  Mindestabstand). 200 Live-Calls dauern ~40 s statt 220 s
- Geocoding aus dem Per-Source-Pfad **rausgezogen**: globaler Pass mit
  gemeinsamem Budget nach allen Fetches
- Cache-First: bei jedem Run werden zuerst alle Treffer aus
  `data/geocache.json` (~3 400 Einträge) ohne API-Call eingetragen
- Disk-Cache wird beim Shutdown explizit geflusht
  (`api.geocoder.flush_cache` in `on_shutdown`)

**Datenmengen**
| Quelle | vorher | jetzt | Mechanismus |
|--------|--------|-------|-------------|
| iNat | 600 | bis 10 000 | 50 Pages sequentiell, break bei `total_results` |
| GBIF | 1 500 | bis 6 000 + Warnung | erste Page liefert `count`, Rest parallel mit Sem(5), Cap weil API > Offset 15 000 hängt |
| Bluesky | 100/Term | bis 1 000/Term | Cursor-Pagination eingebaut (war komplett gefehlt!) |
| Guardian | 400/Section | bis 2 000/Section | `max_pages` 2 → 10 |
| Mastodon | 200/Tag | bis 1 000/Tag | `_MAX_PAGES` 5 → 25 |
| RSS/Kommunen | feed-abhängig | unverändert | natürliche Limits |

**GBIF-Cap-Warnung**
GBIFs Search-API kann Offsets über ~15 000 nicht effizient bedienen
(empirisch verifiziert mit Vespa velutina, count=41 974). Daher Cap bei
6 000 mit explizitem Banner-Hinweis im UI wenn `total > geladen + 100`:
„GBIF: 6 000 von 41 974 verfügbaren Records geladen (14 %) — Zeitraum
verkürzen für vollständigere Daten."

**Beispiel-Performance** (Wolf 6 Monate, leerer Geocache):
| | vorher | jetzt |
|--|-------|------|
| Laufzeit | 341 s | **63 s** |
| Zeilen | 1 372 | **3 092** |
| Geokodiert | 1 345 | **3 047** |

## Offene Punkte für die nächste Sitzung

**Strategien für vollständige Jahresdaten:**

GBIFs Offset-Limit verhindert das Holen aller Records in einem Schritt
sobald `count > ~15 000`. Mögliche Lösungen für lange Zeiträume:

1. **Date-Range-Chunking** — Anfrage in z. B. 2-Wochen-Stücke splitten,
   pro Chunk bleibt `count` unter 15 000. Bei „Wolf 1 Jahr" wären das
   26 Chunks à 1-2 s = ~30-60 s + Geocoding.
2. **Inkrementelles Caching** — pro `(Art × Quelle)` den letzten
   erfolgreich abgerufenen Datumsbereich speichern; bei jedem Lauf nur
   den neuen Zeitraum nachfetchen und mit dem bestehenden Cache mergen.
3. **GBIF Occurrence-Download-API** (asynchron, dauert 1-5 min pro Job
   serverseitig): für sehr große Anfragen ein eigener Pfad mit
   Job-Polling. Für interaktive UI wahrscheinlich zu langsam.
4. **Pre-fetch beim App-Start** — typische Anfragen (jede Art × letzte
   12 Monate) im Hintergrund vorhalten und beim ersten User-Klick sofort
   liefern.

→ Hier morgen die Optionen abwägen und entscheiden.

---

## Phase-6-Ergebnisse (2026-05-19)

PWA-Hülle gebaut, Docker-Deployment auf HuggingFace vorbereitet.

**PWA-Bausteine** (alle unter `static/`):
- `manifest.json` — Name „Arten-Beobachter", Theme-Color `#1565c0`,
  Standalone-Display, Hintergrund-Farbe `#0a1635` (passend zum Icon)
- `service-worker.js` — minimal, kein aggressives Caching (Daten sollen
  frisch sein); installiert sich, übernimmt sofort, Network-First
- `icons/icon-{180,192,512}.png` + maskable-Varianten 192/512 +
  Favicons 32/64 — aus 1024 × 1024-Bild zugeschnitten
- `app_nicegui.py` → `ui.add_head_html(shared=True)` hängt Manifest-Link,
  Theme-Meta, Apple-Touch-Icon, Favicons und SW-Registrierung in jeden
  Page-Head; Favicon-URL über `/static/icons/favicon-64.png` an `ui.run`

**Docker-Bausteine:**
- `Dockerfile` — python:3.13-slim, libgeos/libproj/libgdal, User 1000,
  Port 7860, CMD `python app_nicegui.py`
- `.dockerignore` — schließt Caches, Tests, Docs aus
- `README.md` — neuer YAML-Frontmatter mit `sdk: docker`, `app_port: 7860`

**HuggingFace-Space:** `Sueamit/Arten-Beobachter` (Docker SDK), separater
Space neben der bestehenden Streamlit-Variante `Sueamit/species-noticias`.

**NiceGUI-3.x-Detail:**
- `ui.add_head_html` muss `shared=True` haben, wenn parallel `@ui.page`
  benutzt wird; sonst RuntimeError beim Start.

---

## Phase-5-Ergebnisse (2026-05-18)

Folium → ``ui.leaflet`` ersetzt. Browser-Test bestätigt: Karte rendert,
Marker erscheinen, Popups klickbar, Ländergrenzen sichtbar.

**Architektur-Entscheidung:**
- GeoJSON-Layer mit ``pointToLayer`` + ``onEachFeature`` als Roh-JS via
  ``run_map_method(':addLayer', expr)`` — Funktions-Callbacks überleben
  die JSON-Serialisierung von Python aus sonst nicht.
- ``clear_layers()`` löscht beim Update auch den TileLayer → nach jedem
  ``update_map()`` Tile-Layer neu anlegen.
- Pro (data_source × species) ein eigener GeoJSON-Layer; Vorbereitung
  für späteren Layer-Switch.

**Verifiziert im Browser:**
- TileLayer CartoDB Positron lädt
- Natural-Earth-Ländergrenzen werden gezeichnet
- iNat/GBIF-Marker: Art-Farbe, 5 px Radius, weiße Kontur
- Medienmarker: blau #1565c0, 7 px, 55 % Opazität
- Popups öffnen sich mit Titel-Link, Quelle, Datum, Ort, Foto (wenn vorhanden)
- Tooltip auf Hover

---

## Phase-4-Ergebnisse (2026-05-18)

NiceGUI-UI komplett bis auf die Karte. Browser-Smoke-Test bestanden.

**Neue Module:**
- `app_nicegui.py` — Entry-Point mit `ui.run()`, Lifecycle-Hooks für httpx-Client
- `ui/components.py` — Filter-Drawer, KPI-Row, Error-Banner; State via `app.storage.tab`
- `ui/pages.py` — `@ui.page('/')` verdrahtet Drawer + Header + Tabs + Lade-Aktion
- `ui/timeline_view.py` — `ui.echart` Stacked Bar (Tag × Art)
- `ui/list_view.py` — `ui.aggrid` mit Pagination + HTML-Hyperlinks
- `ui/country_view.py` — `ui.echart` horizontaler Bar-Chart Top-20 Länder
- `ui/map_view.py` — Placeholder (echte Leaflet-Karte in Phase 5)
- `services/countries.py` — `assign_countries` aus `src/media_map.py` extrahiert

**Sidebar-Korrekturen aus Smoke-Test:**
- Sprach-Auswahl mit Klartextnamen + „Alle Sprachen"-Option
- Progress-Bar 12 px hoch (statt Default 4 px) mit Prozentanzeige
- Drawer-Referenz korrekt an Header-Burger-Button durchgereicht

**Was funktioniert:**
- Drawer auf/zu, alle Filter binden auf `app.storage.tab`
- Lade-Button mit Loading-State und Live-Progress (Callback aus MediaDashboard)
- Tabs: Karte (Placeholder), Zeitverlauf, Liste, Länder — alle gefüllt nach Abruf
- Fehler-Banner statt `ui.notify`-Spam
- Cache: zweiter Abruf der gleichen Kombination erscheint sofort

---

## Phase-3-Ergebnisse (2026-05-18)

`services/dashboard.py` mit `MediaDashboard.load(...)` orchestriert alle
(Art × Quelle)-Kombinationen parallel über `asyncio.as_completed` (Live-
Progress), Cache-First, mit Geocoding-Pass für Medienquellen, fehler-
tolerant via `return_exceptions=True`-Pattern (pro Quelle, nicht global).

**Datenstrukturen:**
- `SourceResult` — pro (Art × Quelle): df, error, from_cache, duration_s
- `DashboardData` — aggregiert: df (dedupliziert nach URL), per_source,
  errors, fetched_at, counts_by_source()

**End-to-End-Test** (`tests/test_dashboard.py`, 1 Art × 4 Quellen):

| Lauf | Zeilen | Dauer | Bemerkung |
|------|--------|-------|-----------|
| refresh=True (fresh) | 1818 | 8.78 s | 4 Quellen parallel, iNat war Bottleneck |
| refresh=False (cache) | 1818 | 0.02 s | **554× schneller**, 4/4 Cache-Hits |

Counts: GBIF 1174 · iNat 600 · Mastodon 42 · RSS 2. 0 Fehler.

**Cache-Schlüssel-Kompatibilität:** identisches Schema zu `app.py:_cache_langs`
→ vorhandene `data/articles/*.parquet`-Dateien aus der Streamlit-Version
funktionieren auch in der neuen Architektur.

---

## Phase-2-Ergebnisse (2026-05-18)

Ordnerstruktur etabliert. `src/` weiterhin unangetastet → Streamlit funktioniert.

```
species_in_media/
├── api/                      # async HTTP-Layer (Phase 1) ✅
├── services/                 # ✅ neu
│   ├── cache.py              # API-kompatibel zu src/media_cache.py
│   └── geocoding.py          # async add_locations(df, progress=...)
├── ui/                       # ✅ Stubs angelegt (Phase 4/5 füllen)
│   ├── pages.py
│   ├── components.py
│   ├── map_view.py
│   ├── timeline_view.py
│   ├── list_view.py
│   └── country_view.py
├── tests/                    # ✅ Equivalenz-Tests
└── src/                      # ⏸ Streamlit-Bestand, intakt
```

**Equivalenz-Tests bestanden:**

| Service | Test-Ergebnis |
|---------|---------------|
| `services/cache.py` | ✅ Pfad-Schema + Round-Trip identisch zu `src/media_cache.py` |
| `services/geocoding.py` | ✅ alle 5 Testfälle (Geocoding-Treffer, Centroid-Fallback, Preset) konsistent |

**Service-Layer-Klasse `MediaDashboard` folgt in Phase 3.**

---

## Phase-1-Ergebnisse (2026-05-18)

Alle 7 Datenquellen + Geocoder async portiert nach `api/`. `src/` unverändert,
beide Versionen parallel verfügbar.

| Quelle | URLs sync ↔ async | Speedup | Bemerkung |
|--------|-------------------|---------|-----------|
| iNaturalist | 6 ↔ 6 ✅ | 1.24× | Sequentielle Pagination beibehalten |
| GBIF | 72 ↔ 72 ✅ | 1.91× | 5 Pages parallel |
| Guardian | 1 ↔ 1 ✅ | 2.87× | 3 Sektionen parallel |
| Bluesky | 213 ↔ 213 ✅ | **4.86×** | 6 Streams parallel (3 Terms × 2 Sprachen) |
| Mastodon | 42 ↔ 42 ✅ | **15.43×** | 6 Streams parallel (2 Instanzen × 3 Tags) |
| RSS | 9 ↔ 9 ✅ | 6.35× | 5 Feeds parallel, feedparser via `to_thread` |
| Kommunen | 91 ↔ 91 ✅ | 9.27× | 3 Google-News-Queries parallel |
| Geocoder | konsistent ✅ | n/a | Bewusst sequentiell (Nominatim 1 req/s) |

**Gesamtbild:** Bei der echten App, die alle Quellen für eine Art kombiniert,
wird der Speedup nochmal größer, weil dann auch die Quellen *untereinander*
parallel laufen (in Phase 3 / Service-Layer).

Vergleichs-Skripte unter `tests/compare_*.py`.

---

## Phase-0-Erkenntnisse (2026-05-18)

### NiceGUI 3.12.0 installiert (Briefing erwartete 2.x)

**Breaking Changes gegenüber Briefing:**
- `ui.run(pwa=True)` existiert **nicht mehr**. PWA-Setup muss in Phase 6 via eigenem `manifest.json` und Service-Worker erfolgen.
- `app.storage.tab` erfordert in `@ui.page`-Funktionen **vor** dem Zugriff: `await ui.context.client.connected()`

**Verifiziert:**
- `ui.leaflet(center=..., zoom=..., options=..., additional_resources=...)` mit Methoden `marker()`, `tile_layer()`, `generic_layer()`, `image_overlay()`, `wms_layer()` — passt für unsere Map-Migration
- Marker-API: `m.marker(latlng=(lat, lng), options={...})`
- Briefing-`app.py` läuft nach den zwei Fixes oben: HTTP 200, Server stabil, Page rendert (API-Calls schlagen erwartungsgemäß fehl, da Beispiel-Endpoints `example.com`)

### HuggingFace Docker Space

- NiceGUI lässt sich als Docker Space deployen
- **Wichtig:** Default-Port muss `7860` sein (oder `app_port: 7860` in `README.md`-YAML)
- Secrets via `os.environ.get()` zur Runtime → bestehende `_load_env()`-Logik kompatibel
- **Persistenz-Problem:** Parquet-Cache in `data/articles/` überlebt Container-Restart nicht. Optionen:
  - `/data`-Volume (kostenpflichtig)
  - Hub-Dataset als Speicher (kostenlos, via `huggingface_hub`)
  - In-Memory-Cache akzeptieren, Daten bei Bedarf neu fetchen
- Neuer Space: `species-noticias-nicegui` (Docker SDK), alter Streamlit-Space bleibt bestehen
