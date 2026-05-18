"""Leaflet-Karte für species_in_media (NiceGUI ``ui.leaflet``).

Aufbau identisch zur Streamlit/Folium-Version:
- TileLayer: CartoDB Positron (heller, neutraler Hintergrund)
- Ländergrenzen-Layer aus Natural Earth (services/countries)
- Fundortdaten (iNat/GBIF): Art-Farbe, kleine gefüllte Kreise
- Mediendaten (Bluesky, Guardian, Mastodon, RSS, Kommunen): blau,
  größer und halbtransparent
- Popup pro Marker mit Titel-Link, Quelle, Datum, Ort, ggf. Foto

Die GeoJSON-Layer werden via ``run_map_method(':addLayer', ...)`` als
Roh-JS injiziert, weil Funktions-Callbacks (``pointToLayer``,
``onEachFeature``) die JSON-Serialisierung von Python aus nicht
überleben würden.
"""

from __future__ import annotations

import html
import json

import pandas as pd
from nicegui import ui

from services.countries import load_europe_boundaries
from species_config     import SPECIES

# Quellen mit präzisen GPS-Koordinaten (Fundortdaten); alle anderen sind Medien
_COORD_SOURCES = {"inat", "gbif"}

# Farbgebung
_MEDIA_BLUE = "#1565c0"
_FALLBACK_SPECIES_COLOR = "#1a7a4a"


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

        refs["map"] = (
            ui.leaflet(center=(51.0, 10.0), zoom=4)
              .classes("w-full")
              .style("height: 600px")
        )
    return refs


# ── Update-Pipeline ────────────────────────────────────────────────────────────


def update_map(refs: dict, df: pd.DataFrame) -> None:
    """Befülle die Karte mit Markern aus df. Bestehende Layer werden gelöscht."""
    m: ui.leaflet = refs["map"]

    # NiceGUI's clear_layers entfernt auch den TileLayer → danach neu anlegen
    m.clear_layers()
    m.tile_layer(
        url_template="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        options={
            "attribution": "© OpenStreetMap · © CARTO",
            "maxZoom": 19,
            "subdomains": "abcd",
        },
    )

    # ── Ländergrenzen (Natural Earth) ─────────────────────────────────────────
    europe_gdf = load_europe_boundaries()
    if europe_gdf is not None and not europe_gdf.empty:
        boundary_geojson = json.loads(europe_gdf.to_json())
        m.run_map_method(
            ":addLayer",
            f"L.geoJSON({json.dumps(boundary_geojson)}, "
            "{style: {color: '#555', weight: 0.8, fill: false, opacity: 0.7}, "
            "interactive: false})"
        )

    # ── Marker ────────────────────────────────────────────────────────────────
    if df.empty or "lat" not in df.columns:
        refs["status"].set_text("Keine Einträge.")
        return

    plotted = df.dropna(subset=["lat", "lon"]).copy()
    if plotted.empty:
        refs["status"].set_text("Keine verorteten Einträge.")
        return

    if "data_source" not in plotted.columns:
        plotted["data_source"] = "unknown"

    # In Gruppen aufteilen: jede Quelle × Art bekommt einen eigenen Layer,
    # damit später ein Layer-Switch möglich ist (Phase 6+).
    occ_df   = plotted[plotted["data_source"].isin(_COORD_SOURCES)]
    media_df = plotted[~plotted["data_source"].isin(_COORD_SOURCES)]

    n_occ_layers = 0
    for (dsrc, species_key), grp in occ_df.groupby(["data_source", "species_key"]):
        color = SPECIES.get(species_key, {}).get("color", _FALLBACK_SPECIES_COLOR)
        _add_circle_layer(m, grp, fill_color=color, radius=5, fill_opacity=1.0,
                          stroke_color="white", stroke_weight=1.5)
        n_occ_layers += 1

    n_media_layers = 0
    for (dsrc, species_key), grp in media_df.groupby(["data_source", "species_key"]):
        _add_circle_layer(m, grp, fill_color=_MEDIA_BLUE, radius=7, fill_opacity=0.55,
                          stroke_color=_MEDIA_BLUE, stroke_weight=1)
        n_media_layers += 1

    n_total = len(plotted)
    n_all   = len(df)
    refs["status"].set_text(
        f"{n_total}/{n_all} verortet · "
        f"{len(occ_df)} Fundorte · {len(media_df)} Mediendaten"
    )


# ── GeoJSON-Layer-Helper ───────────────────────────────────────────────────────


def _add_circle_layer(
    m: ui.leaflet,
    grp: pd.DataFrame,
    *,
    fill_color:     str,
    radius:         int,
    fill_opacity:   float,
    stroke_color:   str,
    stroke_weight:  float,
) -> None:
    """Füge einen GeoJSON-Layer mit Circle-Markern + Popups hinzu."""
    geojson = _make_geojson(grp)
    if not geojson["features"]:
        return

    # JS-Expression: L.geoJSON mit pointToLayer (CircleMarker) und
    # onEachFeature (Popup + Tooltip). Stil kommt aus den festen Werten,
    # die wir hier in den JS-Quelltext rein-formatieren.
    style_js = json.dumps({
        "radius":      radius,
        "fillColor":   fill_color,
        "color":       stroke_color,
        "weight":      stroke_weight,
        "fillOpacity": fill_opacity,
        "opacity":     1.0,
    })
    data_js = json.dumps(geojson)

    js_expr = (
        f"L.geoJSON({data_js}, {{"
        f"pointToLayer: function(f, ll) {{ return L.circleMarker(ll, {style_js}); }}, "
        f"onEachFeature: function(f, layer) {{"
        f"  if (f.properties && f.properties.popup) {{"
        f"    layer.bindPopup(f.properties.popup, {{maxWidth: 360, autoPan: true}});"
        f"  }}"
        f"  if (f.properties && f.properties.tooltip) {{"
        f"    layer.bindTooltip(f.properties.tooltip);"
        f"  }}"
        f"}}"
        f"}})"
    )
    m.run_map_method(":addLayer", js_expr)


# ── Popup-HTML + GeoJSON-Feature ───────────────────────────────────────────────


_SOURCE_LABELS_LONG = {
    "inat":     "iNaturalist",
    "gbif":     "GBIF",
    "bluesky":  "Bluesky",
    "mastodon": "Mastodon",
    "guardian": "The Guardian",
    "rss":      "NGO-Feeds",
    "kommunen": "Kommunen",
}


def _popup_html(row: pd.Series) -> str:
    """Identische Popup-Struktur wie in src/media_map._popup_html."""
    title     = html.escape(str(row.get("title") or ""))[:200]
    source    = html.escape(str(row.get("source_name") or ""))
    dsrc      = _SOURCE_LABELS_LONG.get(row.get("data_source", ""), row.get("data_source", ""))
    date      = str(row.get("published_date") or "")[:10]
    url       = html.escape(str(row.get("url") or ""))
    loc       = html.escape(str(row.get("location_name") or ""))
    desc      = html.escape(str(row.get("description") or ""))[:200]
    photo_url = html.escape(str(row.get("photo_url") or ""))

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
    """Kompaktes GeoJSON FeatureCollection für die Gruppe."""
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
