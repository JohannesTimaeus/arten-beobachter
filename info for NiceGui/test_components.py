"""Phase-0-Test: ui.aggrid + ui.echart mit realistischen Mock-Daten.

Datenstruktur ähnelt unseren echten Artikeln (species_in_media):
title, source_name, published_date, species_key, lat, lon, url.
"""

from __future__ import annotations
import random
from datetime import date, timedelta

from nicegui import ui

# ── Mock-Daten: 50 Artikel, 4 Arten, 8 Quellen, 90 Tage ────────────────────────
SPECIES_KEYS = ["Biber", "Wolf", "Luchs", "Kanadagans"]
SOURCES = ["iNaturalist", "GBIF", "Bluesky", "Mastodon",
           "NGO-Feeds", "Kommunen", "The Guardian"]

random.seed(42)
today = date.today()

articles = []
for i in range(50):
    sp = random.choice(SPECIES_KEYS)
    src = random.choice(SOURCES)
    d = today - timedelta(days=random.randint(0, 89))
    articles.append({
        "datum": d.isoformat(),
        "art": sp,
        "quelle": src,
        "titel": f"{sp}-Sichtung in Region {i+1}",
        "lat": round(random.uniform(45.0, 55.0), 4),
        "lon": round(random.uniform(5.0, 15.0), 4),
    })

# ── Zeitreihe: Aggregation pro Tag und Art ────────────────────────────────────
from collections import Counter
counts: dict[tuple[str, str], int] = Counter()
for a in articles:
    counts[(a["datum"], a["art"])] += 1

all_dates = sorted({a["datum"] for a in articles})
echart_series = []
for sp in SPECIES_KEYS:
    echart_series.append({
        "name": sp,
        "type": "bar",
        "stack": "total",
        "data": [counts.get((d, sp), 0) for d in all_dates],
    })


@ui.page("/")
async def index():
    await ui.context.client.connected()

    ui.label("Phase-0-Test: aggrid + echart").classes("text-h5 m-4")

    # ── ECharts Stacked Bar ────────────────────────────────────────────────
    with ui.card().classes("w-full m-4"):
        ui.label("Zeitverlauf (gestapelt nach Art)").classes("text-h6")
        ui.echart({
            "tooltip": {"trigger": "axis"},
            "legend": {"data": SPECIES_KEYS},
            "xAxis": {"type": "category", "data": all_dates,
                      "axisLabel": {"rotate": -45}},
            "yAxis": {"type": "value", "name": "Einträge"},
            "series": echart_series,
            "grid": {"left": 50, "right": 20, "top": 50, "bottom": 80},
        }).classes("w-full h-96")

    # ── AG-Grid Tabelle ────────────────────────────────────────────────────
    with ui.card().classes("w-full m-4"):
        ui.label(f"Artikel ({len(articles)})").classes("text-h6")
        ui.aggrid({
            "columnDefs": [
                {"headerName": "Datum", "field": "datum", "sortable": True,
                 "filter": True, "width": 120},
                {"headerName": "Art", "field": "art", "sortable": True,
                 "filter": True, "width": 130},
                {"headerName": "Quelle", "field": "quelle", "sortable": True,
                 "filter": True, "width": 150},
                {"headerName": "Titel", "field": "titel", "sortable": True,
                 "filter": True, "flex": 1},
                {"headerName": "Lat", "field": "lat", "width": 100},
                {"headerName": "Lon", "field": "lon", "width": 100},
            ],
            "rowData": articles,
            "pagination": True,
            "paginationPageSize": 10,
            "defaultColDef": {"resizable": True},
        }).classes("w-full h-96")


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(
        title="Phase-0-Test",
        port=8081,
        reload=False,
        storage_secret="test",
        show=False,
    )
