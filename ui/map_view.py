"""Leaflet-Karte für species_in_media (NiceGUI ``ui.leaflet``).

Aufbau wie in der Streamlit/Folium-Version:
- TileLayer: CartoDB Positron
- Ländergrenzen-Overlay aus Natural Earth (services/countries)
- Pro (Quelle × Art) ein eigener Overlay-Layer
  - Fundortdaten (iNat/GBIF): Art-Farbe, kleine Punkte
  - Mediendaten: blau, größer, halbtransparent
- Layer-Control rechts oben zum Ein-/Ausschalten
- Vollbild-Control links oben
- Popup mit Titel-Link, Quelle, Datum, Ort, optional Foto

Die GeoJSON-Layer + Controls werden via ``run_map_method`` an die in
``static/sm_leaflet_helpers.js`` registrierten Map-Prototype-Methoden
delegiert. Diese Methoden tragen Funktions-Callbacks (``pointToLayer``,
``onEachFeature``) auf JS-Seite, wo sie überleben.
"""

from __future__ import annotations

import html
import json

import pandas as pd
from nicegui import ui

from services.countries import load_europe_boundaries
from species_config     import SPECIES

_COORD_SOURCES = {"inat", "gbif"}
_MEDIA_BLUE = "#1565c0"
_FALLBACK_SPECIES_COLOR = "#1a7a4a"

_CARTO_TILES = "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"
_CARTO_OPTIONS = {
    "attribution": "© OpenStreetMap · © CARTO",
    "maxZoom":     19,
    "subdomains":  "abcd",
}

_SOURCE_LABELS_LONG = {
    "inat":     "iNaturalist 🔬",
    "gbif":     "GBIF 🌍",
    "bluesky":  "Bluesky 🦋",
    "mastodon": "Mastodon 🐘",
    "guardian": "The Guardian 📰",
    "rss":      "NGO-Feeds 📡",
    "kommunen": "Kommunen 🏛️",
}

# Pfad zum benutzerdefinierten JS-Helper; muss in app_nicegui.py via
# app.add_static_files("/static", ...) ausgeliefert werden.
HELPER_URL = "/static/sm_leaflet_helpers.js"


# ── Karte initialisieren ───────────────────────────────────────────────────────


def build_article_map() -> dict:
    """Erzeuge die Karte. Refs zurück, mit ``update_map(refs, df)`` befüllen."""
    refs: dict = {}
    with ui.card().classes("w-full p-0"):
        with ui.row().classes("w-full items-center px-3 py-2 bg-grey-2"):
            ui.icon("map").classes("text-primary")
            ui.label("Karte").classes("text-h6")
            ui.space()
            refs["status"] = ui.label("").classes("text-caption text-grey-7")

        m = (
            ui.leaflet(
                center=(51.0, 10.0),
                zoom=4,
                additional_resources=[HELPER_URL],
            )
            .classes("w-full")
            .style("height: 600px")
        )
        # Default-OSM-TileLayer durch CartoDB Positron ersetzen (heller, neutraler).
        m.clear_layers()
        m.tile_layer(url_template=_CARTO_TILES, options=_CARTO_OPTIONS)

        refs["map"] = m
        refs["fullscreen_added"]  = False
        refs["boundaries_loaded"] = False

    return refs


# ── Update-Pipeline ────────────────────────────────────────────────────────────


def update_map(refs: dict, df: pd.DataFrame) -> None:
    """Befülle die Karte mit Overlay-Layern aus df."""
    m: ui.leaflet = refs["map"]

    # Vor neuem Datenstand: alte Layer raus, Tile-Layer neu setzen
    # (clear_layers entfernt auch unsere Tile).
    m.clear_layers()
    m.tile_layer(url_template=_CARTO_TILES, options=_CARTO_OPTIONS)
    # Ländergrenzen werden bei jedem Update neu gezogen, da clear_layers
    # sie ebenfalls entfernt hätte – wir merken sie nur in der Helper-
    # Methode, die idempotent ist.
    refs["boundaries_loaded"] = False

    # Ländergrenzen + Vollbild-Button nur beim ersten Update setzen
    if not refs["boundaries_loaded"]:
        europe_gdf = load_europe_boundaries()
        if europe_gdf is not None and not europe_gdf.empty:
            boundary_geojson = json.loads(europe_gdf.to_json())
            m.run_map_method(":smSetBoundaries", json.dumps(boundary_geojson))
        refs["boundaries_loaded"] = True

    if not refs["fullscreen_added"]:
        m.run_map_method("smAddFullscreenControl")
        refs["fullscreen_added"] = True

    # Marker
    if df.empty or "lat" not in df.columns:
        refs["status"].set_text("Keine Einträge.")
        m.run_map_method(":smRebuildOverlays", "[]")
        return

    plotted = df.dropna(subset=["lat", "lon"]).copy()
    if plotted.empty:
        refs["status"].set_text("Keine verorteten Einträge.")
        m.run_map_method(":smRebuildOverlays", "[]")
        return

    if "data_source" not in plotted.columns:
        plotted["data_source"] = "unknown"

    specs = _build_layer_specs(plotted)
    m.run_map_method(":smRebuildOverlays", json.dumps(specs))

    refs["status"].set_text(
        f"{len(plotted)}/{len(df)} verortet · {len(specs)} Layer"
    )


# ── Layer-Specs für JS-Helper ──────────────────────────────────────────────────


def _build_layer_specs(plotted: pd.DataFrame) -> list[dict]:
    """Pro (Quelle × Art) ein Spec für smRebuildOverlays."""
    specs: list[dict] = []

    occ_df   = plotted[plotted["data_source"].isin(_COORD_SOURCES)]
    media_df = plotted[~plotted["data_source"].isin(_COORD_SOURCES)]

    # Sortierung: Fundortdaten zuerst, dann Medien — passend zur Legenden-Reihenfolge
    for (dsrc, species_key), grp in occ_df.groupby(["data_source", "species_key"]):
        color = SPECIES.get(species_key, {}).get("color", _FALLBACK_SPECIES_COLOR)
        specs.append({
            "name":    f"{_SOURCE_LABELS_LONG.get(dsrc, dsrc)} · {species_key} ({len(grp)})",
            "style":   {
                "radius":      5,
                "fillColor":   color,
                "color":       "white",
                "weight":      1.5,
                "fillOpacity": 1.0,
                "opacity":     1.0,
            },
            "geojson": _make_geojson(grp),
        })

    for (dsrc, species_key), grp in media_df.groupby(["data_source", "species_key"]):
        specs.append({
            "name":    f"{_SOURCE_LABELS_LONG.get(dsrc, dsrc)} · {species_key} ({len(grp)})",
            "style":   {
                "radius":      7,
                "fillColor":   _MEDIA_BLUE,
                "color":       _MEDIA_BLUE,
                "weight":      1,
                "fillOpacity": 0.55,
                "opacity":     1.0,
            },
            "geojson": _make_geojson(grp),
        })

    return specs


# ── Popup-HTML + GeoJSON-Feature ───────────────────────────────────────────────


def _popup_html(row: pd.Series) -> str:
    title     = html.escape(str(row.get("title") or ""))[:200]
    source    = html.escape(str(row.get("source_name") or ""))
    dsrc      = _SOURCE_LABELS_LONG.get(row.get("data_source", ""), row.get("data_source", ""))
    date      = str(row.get("published_date") or "")[:10]
    url       = html.escape(str(row.get("url") or ""), quote=True)
    loc       = html.escape(str(row.get("location_name") or ""))
    desc      = html.escape(str(row.get("description") or ""))[:200]
    photo_url = html.escape(str(row.get("photo_url") or ""), quote=True)

    loc_row   = f"<tr><td><b>Ort</b></td><td>{loc}</td></tr>" if loc else ""
    desc_row  = (
        f"<tr><td colspan='2' style='padding-top:4px;color:#555'>{desc}</td></tr>"
        if desc else ""
    )
    photo_html = (
        f"<img src='{photo_url}' style='width:100%;max-width:300px;"
        f"border-radius:4px;margin-top:6px' "
        f"onerror=\"this.style.display='none'\" />"
        if photo_url else ""
    )
    title_html = (
        f"<a href='{url}' target='_blank' rel='noopener' "
        f"style='color:#1a4a8a;text-decoration:none'>"
        f"<b>{title[:100]}</b></a>"
        if url else f"<b>{title[:100]}</b>"
    )
    return (
        f"<div style='font-size:12px;max-width:320px'>"
        f"{title_html}"
        f"<table style='margin-top:5px;width:100%'>"
        f"<tr><td><b>Quelle</b></td><td>{html.escape(dsrc)} · {source}</td></tr>"
        f"<tr><td><b>Datum</b></td><td>{date}</td></tr>"
        f"{loc_row}{desc_row}"
        f"</table>"
        f"{photo_html}"
        f"</div>"
    )


def _make_geojson(grp: pd.DataFrame) -> dict:
    features = []
    for _, row in grp.iterrows():
        title = str(row.get("title", ""))[:80]
        features.append({
            "type": "Feature",
            "geometry": {
                "type":        "Point",
                "coordinates": [float(row["lon"]), float(row["lat"])],
            },
            "properties": {
                "popup":   _popup_html(row),
                "tooltip": title,
            },
        })
    return {"type": "FeatureCollection", "features": features}
