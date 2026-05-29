---
title: Arten-Beobachter
emoji: 🦫
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: Europäische Wildtierarten in Medien und Citizen Science
---

# Arten-Beobachter

> Wo werden europäische Wildtierarten beobachtet und in den Medien erwähnt?

[![Live Demo](https://img.shields.io/badge/🤗-Live%20Demo-blue)](https://huggingface.co/spaces/Sueamit/Arten-Beobachter)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Diese App kombiniert **Fundortdaten** aus iNaturalist und GBIF mit
**Medien- und Social-Media-Posts** aus The Guardian, Bluesky, Mastodon,
NGO-Feeds und deutschsprachigen Kommunal- und Behördenmeldungen. Sechs
Arten stehen zur Auswahl:

- 🦫 Europäischer Biber (*Castor fiber*)
- 🪿 Kanadagans (*Branta canadensis*)
- 🐱 Eurasischer Luchs (*Lynx lynx*)
- 🐆 Iberischer Luchs (*Lynx pardinus*)
- 🐺 Wolf (*Canis lupus*)
- 🐝 Asiatische Hornisse (*Vespa velutina*)

Pro Auswahl werden alle Datenquellen parallel via `httpx.AsyncClient`
abgefragt, geokodiert und auf einer Leaflet-Karte mit bis zu 100 000+
Punkten visualisiert. Tabs für Zeitverlauf, Liste und Länder ergänzen
die Karte.

## Features

- **Vollständige Daten** trotz GBIF-Offset-Limit (15 000 Records) und
  iNat-Pagination-Cap (10 000 Records): adaptives Date-Range-Chunking
  für GBIF, Cursor-Pagination via `id_above` für iNaturalist
- **Persistenter Cache** pro (Art × Quelle) mit expliziten Coverage-
  Intervallen — eine bereits abgefragte Zeitspanne kostet beim
  Re-Request nur einen kurzen Tail-Refresh
- **HuggingFace Hub Dataset** als Off-Site-Speicher: der HF Space
  zieht den aktuellen Cache beim Container-Start aus
  `Sueamit/arten-beobachter-cache`
- **GitHub Actions Daily-Refresh** hält das HF Dataset wartungsfrei
  aktuell, auch wenn die App tagelang ungenutzt bleibt
- **Karten-Renderer** mit Toggle zwischen Punktteppich (Canvas) und
  Marker-Clustering — beide skalieren auf 70 000+ Punkte
- **PWA-Hülle** — auf dem Handy „Zum Startbildschirm hinzufügen"

## Architektur

```
                    ┌─────────────────────────────────────────┐
                    │ HuggingFace Hub Dataset                 │
                    │ Sueamit/arten-beobachter-cache (~50 MB) │
                    └─────────────────────────────────────────┘
                          ▲ push (manuell + Daily Cron)
                          ▼ pull (App-Start)
   ┌──────────────────────────────────────────────────────┐
   │ HuggingFace Docker Space                             │
   │                                                      │
   │   ┌──────────┐    ┌──────────────────┐    ┌────────┐ │
   │   │ ui/      │ ◄─ │ services/        │ ◄─ │ api/   │ │
   │   │ NiceGUI  │    │ dashboard,       │    │ async  │ │
   │   │ Drawer + │    │ persistent_cache,│    │ httpx  │ │
   │   │ Leaflet  │    │ hub_cache,       │    │ to 7   │ │
   │   │ Karte    │    │ geocoding        │    │ Quellen│ │
   │   └──────────┘    └──────────────────┘    └────────┘ │
   │                                                      │
   └──────────────────────────────────────────────────────┘
                                  │
                                  ▼  HTTP (httpx[http2])
            ┌──────────────────────────────────────────────┐
            │ iNat · GBIF · Guardian · Bluesky · Mastodon  │
            │ NGO-RSS · Google-News (Kommunal-Meldungen)   │
            └──────────────────────────────────────────────┘
```

## Lokal starten

```bash
pip install -r requirements.txt
python app_nicegui.py
```

Lauscht auf Port 7860 (HuggingFace Spaces) bzw. 8088 (lokal).

### Optionale Secrets

| Variable | Wirkung wenn nicht gesetzt |
|---|---|
| `GUARDIAN_API_KEY` | Guardian-Quelle wird übersprungen |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | Bluesky-Quelle wird übersprungen |
| `HF_TOKEN` (oder `huggingface_token.txt`) | Persistent-Cache-Sync deaktiviert |
| `STORAGE_SECRET` | unsicherer Default `dev-secret-change-me` |

## Projektstruktur

```
species_in_media/
├── app_nicegui.py            # Entry-Point: ui.run + Lifecycle-Hooks
├── api/                      # Async HTTP-Clients pro Datenquelle
│   ├── gbif.py               # Adaptives Date-Range-Chunking
│   ├── inat.py               # Cursor-Pagination via id_above
│   └── …                     # bluesky, guardian, mastodon, rss, kommunen, geocoder
├── services/                 # Orchestrierung + Cache
│   ├── dashboard.py          # MediaDashboard: paralleles Fetchen aller Quellen
│   ├── persistent_cache.py   # (Art × Quelle) Parquet mit Coverage-Intervallen
│   ├── hub_cache.py          # HF Hub Dataset Pull/Push
│   ├── cache.py              # Request-basierter Cache für Medienquellen
│   ├── geocoding.py          # Photon-Geokodierung mit Sprach-Centroid-Fallback
│   ├── countries.py          # Natural-Earth-Ländergrenzen
│   └── text_extractor.py     # Regex-NER für Ortshinweise in Artikeltexten
├── ui/                       # NiceGUI-Komponenten
│   ├── pages.py              # @ui.page-Setup + Lade-Aktion
│   ├── components.py         # Sidebar-Drawer + Header
│   ├── map_view.py           # Leaflet-Karte (Canvas / Cluster Toggle)
│   ├── list_view.py          # aggrid-Tabelle
│   ├── timeline_view.py      # echart Stacked Bar
│   └── country_view.py       # echart Top-20-Länder
├── tools/
│   ├── backfill.py           # Standalone-Backfill historischer Daten
│   └── push_cache.py         # Manueller Push zum HF Hub Dataset
├── static/                   # PWA-Manifest, Service-Worker, Leaflet-Helper
├── tests/                    # Unit-Tests + Performance-Benchmarks
├── species_config.py         # Arten-Definitionen mit Taxon-IDs
└── .github/workflows/        # Daily-Refresh-Workflow
```

## Deployment

Die App läuft als Docker Space auf HuggingFace
([Sueamit/Arten-Beobachter](https://huggingface.co/spaces/Sueamit/Arten-Beobachter)).
Push auf den `main`-Branch des Space-Repos triggert automatischen
Rebuild. Secrets werden in den Space-Settings konfiguriert.

Der **GitHub-Workflow** `.github/workflows/daily-refresh.yml` läuft
täglich um 03:00 UTC, fetched die Delta-Daten der letzten 30 Tage und
pusht den aktualisierten Cache ins HF Hub Dataset. Dadurch hat ein
Container-Restart nie einen veralteten Stand.

---

## English summary

**Arten-Beobachter** (German for „species observer") is a dashboard
that combines occurrence data from iNaturalist and GBIF with media
posts from The Guardian, Bluesky, Mastodon, NGO RSS feeds and German
municipal announcements. Six European wildlife species are tracked:
European beaver, Canada goose, Eurasian lynx, Iberian lynx, grey wolf,
Asian hornet.

Technical highlights:

- **Complete data** beyond API pagination caps: adaptive date-range
  chunking for GBIF (15k offset limit), cursor pagination via
  `id_above` for iNat (10k offset limit)
- **Persistent (species × source) cache** with explicit coverage
  intervals, synced to a HuggingFace Hub Dataset
- **Daily GitHub Actions refresh** keeps the dataset current
- **Map renderer** scales to 70k+ points via Canvas mode or
  Leaflet.markercluster

Stack: NiceGUI 3.12 (Vue + Quasar), httpx with HTTP/2, pandas/pyarrow
for the cache, Leaflet via `ui.leaflet`, Photon for geocoding.

[Live demo](https://huggingface.co/spaces/Sueamit/Arten-Beobachter)

## Lizenz / License

MIT — siehe [LICENSE](LICENSE).
