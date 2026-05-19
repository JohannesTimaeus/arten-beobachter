"""AG-Grid-basierte Artikelliste mit Filtern, Sortierung, Hyperlinks."""

from __future__ import annotations

import html

import pandas as pd
from nicegui import ui

from species_config import SPECIES

_SRC_ICONS = {
    "inat":     "🔬",
    "gbif":     "🌍",
    "bluesky":  "🦋",
    "mastodon": "🐘",
    "rss":      "📡",
    "kommunen": "🏛️",
    "guardian": "📰",
}


def _safe(val) -> str:
    """pandas NaN/None → leerer String; alles andere → str(val)."""
    if val is None:
        return ""
    if isinstance(val, float) and pd.isna(val):
        return ""
    return str(val)


def _row_to_record(row: pd.Series) -> dict:
    species_key = _safe(row.get("species_key"))
    data_source = _safe(row.get("data_source"))

    icon     = SPECIES.get(species_key, {}).get("icon", "📰")
    src_icon = _SRC_ICONS.get(data_source, "")

    title_raw = _safe(row.get("title")) or "(kein Titel)"
    url       = _safe(row.get("url"))
    title_esc = html.escape(title_raw)
    url_esc   = html.escape(url, quote=True)

    if url:
        title_html = (
            f'<a href="{url_esc}" target="_blank" rel="noopener" '
            f'style="color:#1565c0;text-decoration:none">'
            f'{icon}{src_icon} {title_esc}</a>'
        )
    else:
        title_html = f"{icon}{src_icon} {title_esc}"

    return {
        "date":    _safe(row.get("published_date"))[:10],
        "species": species_key,
        "src":     data_source,
        "title":   title_html,
        "source":  _safe(row.get("source_name")),
        "place":   _safe(row.get("location_name")),
    }


def build_article_grid() -> ui.aggrid:
    """Erzeuge leeres AG-Grid. Mit ``update_grid(grid, df)`` befüllen.

    ``html_columns=[3]`` markiert die Titel-Spalte als HTML — NiceGUI setzt
    dafür intern einen Cell-Renderer. **Kein eigener cellRenderer** in der
    Column-Def, sonst überschreibt er den HTML-Renderer.
    """
    return ui.aggrid({
        "columnDefs": [
            {"headerName": "Datum",  "field": "date",    "width": 110,
             "sortable": True, "filter": True, "sort": "desc"},
            {"headerName": "Art",    "field": "species", "width": 160,
             "sortable": True, "filter": True},
            {"headerName": "Quelle", "field": "src",     "width": 110,
             "sortable": True, "filter": True},
            {"headerName": "Titel",  "field": "title",   "flex": 2,
             "filter": True, "wrapText": True, "autoHeight": True,
             "minWidth": 300},
            {"headerName": "Medium", "field": "source",  "width": 200,
             "sortable": True, "filter": True},
            {"headerName": "Ort",    "field": "place",   "width": 180,
             "sortable": True, "filter": True},
        ],
        "rowData":            [],
        "pagination":         True,
        "paginationPageSize": 25,
        "domLayout":          "normal",
        "animateRows":        False,
        "defaultColDef":      {"resizable": True, "sortable": True, "filter": True},
    }, html_columns=[3]).classes("w-full").style("height: 600px")


def update_grid(grid: ui.aggrid, df: pd.DataFrame) -> None:
    """Granulares Update der Tabelle."""
    if df.empty:
        grid.options["rowData"] = []
    else:
        grid.options["rowData"] = [_row_to_record(row) for _, row in df.iterrows()]
    grid.update()
