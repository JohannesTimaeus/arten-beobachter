"""Räumlicher Join Punkt → Europa-Land via Natural-Earth-Boundaries.

Extrahiert aus ``src/media_map.py`` für die UI-Country-View. Identische
Logik, identische Spaltennamen — Streamlit-Daten bleiben kompatibel.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import Point

_NE_DIR = Path(__file__).parent.parent / "data" / "boundaries" / "natural_earth"
_COUNTRIES_SHP = "ne_10m_admin_0_countries.shp"

EUROPEAN_ISO2 = {
    "AL", "AD", "AT", "BY", "BE", "BA", "BG", "HR", "CY", "CZ", "DK",
    "EE", "FI", "FR", "DE", "GR", "HU", "IS", "IE", "IT", "XK", "LV",
    "LI", "LT", "LU", "MT", "MD", "MC", "ME", "NL", "MK", "NO", "PL",
    "PT", "RO", "SM", "RS", "SK", "SI", "ES", "SE", "CH", "TR", "UA",
    "GB",
}


@lru_cache(maxsize=1)
def load_europe_boundaries() -> gpd.GeoDataFrame | None:
    """Lade europäische Ländergrenzen aus dem Natural-Earth-Shapefile.

    Wird einmal pro Prozess geladen (lru_cache). Fehlt das Shapefile,
    wird ``None`` zurückgegeben — die UI behandelt das als „kein Layer".
    """
    shp = _NE_DIR / _COUNTRIES_SHP
    if not shp.exists():
        return None
    gdf = gpd.read_file(shp)
    if gdf.crs and gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")
    iso_col = "ISO_A2" if "ISO_A2" in gdf.columns else "ADM0_A3"
    gdf = gdf[gdf[iso_col].str.upper().isin(EUROPEAN_ISO2)].copy()
    gdf["geometry"] = shapely.make_valid(gdf["geometry"])
    gdf["geometry"] = gdf["geometry"].simplify(0.01, preserve_topology=True)
    return gdf


def assign_countries(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``country_name`` und ``country_iso2`` per Spatial-Join.

    Zeilen ohne Koordinaten oder außerhalb Europas bekommen Leerstrings.
    """
    df = df.copy()
    df["country_name"] = ""
    df["country_iso2"] = ""

    gdf_countries = load_europe_boundaries()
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
    name_col = next(
        (c for c in ("NAME", "NAME_EN", "SOVEREIGNT") if c in gdf_countries.columns),
        iso_col,
    )

    joined = gpd.sjoin(
        pts_gdf[["geometry"]],
        gdf_countries[[iso_col, name_col, "geometry"]],
        how="left",
        predicate="within",
    )
    joined = joined[~joined.index.duplicated(keep="first")]

    df.loc[has_coords, "country_name"] = joined[name_col].fillna("").values
    df.loc[has_coords, "country_iso2"] = joined[iso_col].fillna("").values
    return df
