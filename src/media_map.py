from pathlib import Path
from functools import lru_cache

import folium
import geopandas as gpd
import pandas as pd
import shapely
from folium.plugins import HeatMap
from shapely.geometry import Point

_NE_DIR = Path(__file__).parent.parent / "data" / "boundaries" / "natural_earth"
_COUNTRIES_SHP = "ne_10m_admin_0_countries.shp"

_EUROPEAN_ISO2 = {
    "AL", "AD", "AT", "BY", "BE", "BA", "BG", "HR", "CY", "CZ", "DK",
    "EE", "FI", "FR", "DE", "GR", "HU", "IS", "IE", "IT", "XK", "LV",
    "LI", "LT", "LU", "MT", "MD", "MC", "ME", "NL", "MK", "NO", "PL",
    "PT", "RO", "SM", "RS", "SK", "SI", "ES", "SE", "CH", "TR", "UA",
    "GB",
}

_SPECIES_COLORS = {
    "Europäischer Biber": "#8B4513",
    "Kanadagans": "#2c5f2e",
    "Eurasischer Luchs": "#C8860A",
    "Iberischer Luchs": "#B05A1A",
    "Wolf": "#607D8B",
    "Asiatische Hornisse": "#E8A000",
}

_SOURCE_LABELS = {
    "inat":     "iNaturalist",
    "gbif":     "GBIF",
    "bluesky":  "Bluesky",
    "mastodon": "Mastodon",
    "gdelt":    "GDELT",
    "newsapi":  "NewsAPI",
    "guardian": "The Guardian",
    "rss":      "NGO-Feeds",
    "kommunen": "Kommunen",
}


@lru_cache(maxsize=1)
def _load_europe_boundaries() -> gpd.GeoDataFrame | None:
    shp = _NE_DIR / _COUNTRIES_SHP
    if not shp.exists():
        return None
    gdf = gpd.read_file(shp)
    if gdf.crs and gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")
    iso_col = "ISO_A2" if "ISO_A2" in gdf.columns else "ADM0_A3"
    gdf = gdf[gdf[iso_col].str.upper().isin(_EUROPEAN_ISO2)].copy()
    gdf["geometry"] = shapely.make_valid(gdf["geometry"])
    gdf["geometry"] = gdf["geometry"].simplify(0.01, preserve_topology=True)
    return gdf


def _popup_html(row: pd.Series) -> str:
    title     = row.get("title") or ""
    source    = row.get("source_name") or ""
    dsrc      = _SOURCE_LABELS.get(row.get("data_source", ""), row.get("data_source", ""))
    date      = str(row.get("published_date") or "")[:10]
    url       = row.get("url") or "#"
    loc       = row.get("location_name") or ""
    desc      = str(row.get("description") or "")[:200]
    photo_url = row.get("photo_url") or ""

    loc_row   = f"<tr><td><b>Ort</b></td><td>{loc}</td></tr>" if loc else ""
    desc_row  = f"<tr><td colspan='2' style='padding-top:4px;color:#555'>{desc}</td></tr>" if desc else ""
    photo_html = (
        f"<img src='{photo_url}' style='width:100%;max-width:300px;border-radius:4px;margin-top:6px' "
        f"onerror=\"this.style.display='none'\" />"
        if photo_url else ""
    )
    title_html = (
        f"<a href='{url}' target='_blank' style='color:#1a4a8a;text-decoration:none'>"
        f"<b>{title[:100]}</b></a>"
        if url and url != "#" else f"<b>{title[:100]}</b>"
    )
    return (
        f"<div style='font-size:12px;max-width:320px'>"
        f"{title_html}"
        f"<table style='margin-top:5px;width:100%'>"
        f"<tr><td><b>Quelle</b></td><td>{dsrc} · {source}</td></tr>"
        f"<tr><td><b>Datum</b></td><td>{date}</td></tr>"
        f"{loc_row}{desc_row}"
        f"</table>"
        f"{photo_html}"
        f"</div>"
    )


def _make_geojson(grp: pd.DataFrame) -> dict:
    """Build a compact GeoJSON FeatureCollection from a group DataFrame."""
    features = []
    for _, row in grp.iterrows():
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
            "properties": {
                "popup": _popup_html(row),
                "tooltip": str(row.get("title", ""))[:80],
            },
        })
    return {"type": "FeatureCollection", "features": features}


def build_article_map(df: pd.DataFrame) -> folium.Map:
    """Build a Folium map with per-source-type marker styling.

    Uses GeoJson layers instead of individual CircleMarkers to keep HTML
    size manageable for large datasets (each CircleMarker costs ~2 KB JS).

    iNaturalist/GBIF: species colour, full opacity.
    Media sources: blue, semi-transparent.
    """
    m = folium.Map(location=(51.0, 10.0), zoom_start=4, tiles="CartoDB positron")

    europe_gdf = _load_europe_boundaries()
    if europe_gdf is not None and not europe_gdf.empty:
        folium.GeoJson(
            europe_gdf.__geo_interface__,
            style_function=lambda _: {"color": "#555", "weight": 0.8, "fillOpacity": 0},
            name="Ländergrenzen",
        ).add_to(m)

    plotted = df.dropna(subset=["lat", "lon"]).copy()
    if "data_source" not in plotted.columns:
        plotted["data_source"] = "newsapi"

    _OCCURRENCE_SOURCES = {"inat", "gbif"}
    _MEDIA_BLUE = "#1565c0"

    occ_df   = plotted[plotted["data_source"].isin(_OCCURRENCE_SOURCES)]
    media_df = plotted[~plotted["data_source"].isin(_OCCURRENCE_SOURCES)]

    # Occurrence DBs: species colour, full opacity, precise location
    if not occ_df.empty:
        for (dsrc, species_key), grp in occ_df.groupby(["data_source", "species_key"]):
            color = _SPECIES_COLORS.get(species_key, "#1a7a4a")
            label = f"{_SOURCE_LABELS.get(dsrc, dsrc)} · {species_key}"
            layer = folium.FeatureGroup(name=label).add_to(m)
            folium.GeoJson(
                _make_geojson(grp),
                marker=folium.CircleMarker(
                    radius=5, color="white", weight=1.5,
                    fill=True, fill_color=color, fill_opacity=1.0,
                ),
                popup=folium.GeoJsonPopup(fields=["popup"], labels=False, max_width=360),
                tooltip=folium.GeoJsonTooltip(fields=["tooltip"], labels=False),
            ).add_to(layer)

    # Media sources: blue, semi-transparent, one layer per (source, species)
    if not media_df.empty:
        for (dsrc, species_key), grp in media_df.groupby(["data_source", "species_key"]):
            label = f"{_SOURCE_LABELS.get(dsrc, dsrc)} · {species_key}"
            layer = folium.FeatureGroup(name=label).add_to(m)
            folium.GeoJson(
                _make_geojson(grp),
                marker=folium.CircleMarker(
                    radius=7, color=_MEDIA_BLUE, weight=1,
                    fill=True, fill_color=_MEDIA_BLUE, fill_opacity=0.55,
                ),
                popup=folium.GeoJsonPopup(fields=["popup"], labels=False, max_width=360),
                tooltip=folium.GeoJsonTooltip(fields=["tooltip"], labels=False),
            ).add_to(layer)

    # Heatmap layer for occurrence DBs (off by default)
    occ_points = plotted[plotted["data_source"].isin(_OCCURRENCE_SOURCES)][["lat", "lon"]].dropna()
    if not occ_points.empty:
        heat_group = folium.FeatureGroup(name="🌡️ Heatmap (Fundorte)", show=False)
        HeatMap(
            occ_points[["lat", "lon"]].values.tolist(),
            radius=18, blur=20, min_opacity=0.35,
        ).add_to(heat_group)
        heat_group.add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)
    return m


def assign_countries(df: pd.DataFrame) -> pd.DataFrame:
    """Add 'country_name' and 'country_iso2' columns via spatial join with NE boundaries.

    Rows without coordinates or outside Europe get empty strings.
    """
    df = df.copy()
    df["country_name"] = ""
    df["country_iso2"] = ""

    gdf_countries = _load_europe_boundaries()
    if gdf_countries is None or gdf_countries.empty:
        return df

    has_coords = df["lat"].notna() & df["lon"].notna()
    if not has_coords.any():
        return df

    pts = df[has_coords].copy()
    pts_gdf = gpd.GeoDataFrame(
        pts,
        geometry=[Point(lon, lat) for lat, lon in zip(pts["lat"], pts["lon"])],
        crs="EPSG:4326",
    )

    iso_col  = "ISO_A2" if "ISO_A2" in gdf_countries.columns else "ADM0_A3"
    name_col = next((c for c in ("NAME", "NAME_EN", "SOVEREIGNT") if c in gdf_countries.columns), iso_col)

    joined = gpd.sjoin(
        pts_gdf[["geometry"]],
        gdf_countries[[iso_col, name_col, "geometry"]],
        how="left",
        predicate="within",
    )
    # deduplicate (point on border could match two polygons)
    joined = joined[~joined.index.duplicated(keep="first")]

    df.loc[has_coords, "country_name"] = joined[name_col].fillna("").values
    df.loc[has_coords, "country_iso2"] = joined[iso_col].fillna("").values
    return df
