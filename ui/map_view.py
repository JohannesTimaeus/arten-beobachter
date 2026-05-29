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

import json

import pandas as pd
from nicegui import ui

from services.countries import load_europe_boundaries
from species_config     import SPECIES

_COORD_SOURCES = {"inat", "gbif"}
_MEDIA_BLUE = "#1565c0"
_FALLBACK_SPECIES_COLOR = "#1a7a4a"

# Notfall-Cap pro Layer: nur falls Marker-Clustering im Browser
# komplett versagt. Mit Leaflet.markercluster + chunkedLoading sind
# realistisch 100 000+ Punkte handhabbar; bis dorthin greift dieser
# Cap nicht. Liste/Country-View nutzen weiterhin den vollen Datensatz.
_MAX_MARKERS_PER_LAYER = 200_000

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
# Versions-Suffix im DATEINAMEN (Firefox cached static files aggressiv,
# Query-Strings verträgt NiceGUIs Resource-Loader nicht). Bei einer
# inkompatiblen Schema-Änderung im Helper: Datei kopieren auf
# sm_leaflet_helpers_v{N+1}.js und hier den Pfad bumpen.
HELPER_URL = "/static/sm_leaflet_helpers_v2.js"

# Leaflet.markercluster (CDN, gepinnte Version) — Plugin liefert
# L.markerClusterGroup mit chunkedLoading, das selbst >100 000 Punkte
# nicht-blockierend einsortiert. Reihenfolge: CSS zuerst, dann JS, dann
# unser Helper, damit smRebuildOverlays L.markerClusterGroup vorfindet.
_CLUSTER_VERSION = "1.5.3"
_CLUSTER_CSS = f"https://unpkg.com/leaflet.markercluster@{_CLUSTER_VERSION}/dist/MarkerCluster.css"
_CLUSTER_CSS_DEFAULT = f"https://unpkg.com/leaflet.markercluster@{_CLUSTER_VERSION}/dist/MarkerCluster.Default.css"
_CLUSTER_JS = f"https://unpkg.com/leaflet.markercluster@{_CLUSTER_VERSION}/dist/leaflet.markercluster.js"


# ── Karte initialisieren ───────────────────────────────────────────────────────


def build_article_map() -> dict:
    """Erzeuge die Karte. Refs zurück, mit ``update_map(refs, df)`` befüllen."""
    refs: dict = {}
    refs["render_mode"] = "canvas"  # "cluster" | "canvas"
    refs["last_df"] = None

    def _on_mode_change(e):
        refs["render_mode"] = e.value
        if refs.get("last_df") is not None:
            update_map(refs, refs["last_df"])

    with ui.card().classes("w-full p-0"):
        with ui.row().classes("w-full items-center px-3 py-2 bg-grey-2"):
            ui.icon("map").classes("text-primary")
            ui.label("Karte").classes("text-h6")
            ui.space()
            ui.toggle(
                {"canvas": "Punktteppich", "cluster": "Cluster"},
                value="canvas",
                on_change=_on_mode_change,
            ).props("dense").classes("text-caption")
            refs["status"] = ui.label("").classes("text-caption text-grey-7")

        m = (
            ui.leaflet(
                center=(51.0, 10.0),
                zoom=4,
                additional_resources=[
                    _CLUSTER_CSS,
                    _CLUSTER_CSS_DEFAULT,
                    _CLUSTER_JS,
                    HELPER_URL,
                ],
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
    # Den letzten df merken, damit der Render-Mode-Toggle ohne neuen
    # Daten-Fetch umschalten kann.
    refs["last_df"] = df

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
    mode = refs.get("render_mode", "cluster")
    payload = {"mode": mode, "layers": specs}
    m.run_map_method(":smRebuildOverlays", json.dumps(payload))

    refs["status"].set_text(
        f"{len(plotted)}/{len(df)} verortet · {len(specs)} Layer"
    )


# ── Layer-Specs für JS-Helper ──────────────────────────────────────────────────


def _sample_for_map(grp: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Downsample über _MAX_MARKERS_PER_LAYER. Liefert (df, n_total)."""
    total = len(grp)
    if total <= _MAX_MARKERS_PER_LAYER:
        return grp, total
    return grp.sample(n=_MAX_MARKERS_PER_LAYER, random_state=42), total


def _layer_name(prefix: str, n_shown: int, n_total: int) -> str:
    if n_shown < n_total:
        return f"{prefix} ({n_shown:,} von {n_total:,})".replace(",", ".")
    return f"{prefix} ({n_total:,})".replace(",", ".")


def _build_layer_specs(plotted: pd.DataFrame) -> list[dict]:
    """Pro (Quelle × Art) ein Spec für smRebuildOverlays.

    Über ``_MAX_MARKERS_PER_LAYER`` wird zufällig downsampelt — sonst
    erstickt Leaflet/Browser an zu vielen SVG-Knoten.
    """
    specs: list[dict] = []

    occ_df   = plotted[plotted["data_source"].isin(_COORD_SOURCES)]
    media_df = plotted[~plotted["data_source"].isin(_COORD_SOURCES)]

    # Sortierung: Fundortdaten zuerst, dann Medien — passend zur Legenden-Reihenfolge
    for (dsrc, species_key), grp in occ_df.groupby(["data_source", "species_key"]):
        color = SPECIES.get(species_key, {}).get("color", _FALLBACK_SPECIES_COLOR)
        shown, total = _sample_for_map(grp)
        prefix = f"{_SOURCE_LABELS_LONG.get(dsrc, dsrc)} · {species_key}"
        specs.append({
            "name":    _layer_name(prefix, len(shown), total),
            "style":   {
                "radius":      5,
                "fillColor":   color,
                "color":       "white",
                "weight":      1.5,
                "fillOpacity": 1.0,
                "opacity":     1.0,
            },
            "geojson": _make_geojson(shown),
        })

    for (dsrc, species_key), grp in media_df.groupby(["data_source", "species_key"]):
        shown, total = _sample_for_map(grp)
        prefix = f"{_SOURCE_LABELS_LONG.get(dsrc, dsrc)} · {species_key}"
        specs.append({
            "name":    _layer_name(prefix, len(shown), total),
            "style":   {
                "radius":      7,
                "fillColor":   _MEDIA_BLUE,
                "color":       _MEDIA_BLUE,
                "weight":      1,
                "fillOpacity": 0.55,
                "opacity":     1.0,
            },
            "geojson": _make_geojson(shown),
        })

    return specs


# ── Popup-HTML + GeoJSON-Feature ───────────────────────────────────────────────


def _popup_data(row: pd.Series) -> dict:
    """Minimale Popup-Daten pro Record. Das HTML baut der Browser
    erst beim Klick (siehe ``smBuildPopup`` in sm_leaflet_helpers.js).

    Wir kürzen Title/Description aggressiv, damit der Gesamtpayload bei
    70 000+ Records nicht explodiert. URL bleibt voll erhalten, weil
    Klick-Ziel.
    """
    return {
        "t":   str(row.get("title", "") or "")[:120],
        "s":   str(row.get("source_name", "") or ""),
        "ds":  str(row.get("data_source", "") or ""),
        "d":   str(row.get("published_date", "") or "")[:10],
        "u":   str(row.get("url", "") or ""),
        "l":   str(row.get("location_name", "") or ""),
        "x":   str(row.get("description", "") or "")[:160],
        "p":   str(row.get("photo_url", "") or ""),
    }


def _make_geojson(grp: pd.DataFrame) -> dict:
    """Schlanke GeoJSON-Repräsentation: pro Feature nur die rohen Daten,
    Popup-HTML wird im Browser gebaut. Reduziert Payload um Faktor ~5
    gegenüber pre-gerendertem HTML."""
    features = []
    for _, row in grp.iterrows():
        features.append({
            "type": "Feature",
            "geometry": {
                "type":        "Point",
                "coordinates": [float(row["lon"]), float(row["lat"])],
            },
            "properties": _popup_data(row),
        })
    return {"type": "FeatureCollection", "features": features}
