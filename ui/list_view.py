"""AG-Grid-basierte Artikelliste mit Filtern, Sortierung, Hyperlinks."""

from __future__ import annotations

import pandas as pd
from nicegui import ui

from species_config import SPECIES

# Symbol-Mapping (gleich wie in der Streamlit-Version)
_SRC_ICONS = {
    "inat":     "🔬",
    "gbif":     "🌍",
    "bluesky":  "🦋",
    "mastodon": "🐘",
    "rss":      "📡",
    "kommunen": "🏛️",
    "guardian": "📰",
}


def _row_to_record(row: pd.Series) -> dict:
    icon  = SPECIES.get(row.get("species_key", ""), {}).get("icon", "📰")
    src_icon = _SRC_ICONS.get(row.get("data_source", ""), "")
    title = row.get("title") or "(kein Titel)"
    url   = row.get("url") or ""
    title_html = (
        f'<a href="{url}" target="_blank" rel="noopener">{icon}{src_icon} {title}</a>'
        if url else f"{icon}{src_icon} {title}"
    )
    return {
        "date":   str(row.get("published_date") or "")[:10],
        "species": row.get("species_key", ""),
        "source": row.get("source_name", ""),
        "src":    row.get("data_source", ""),
        "title":  title_html,
        "place":  row.get("location_name") or "",
    }


def build_article_grid() -> ui.aggrid:
    """Erzeuge leeres AG-Grid. Mit ``update_grid(grid, df)`` befüllen."""
    return ui.aggrid({
        "columnDefs": [
            {"headerName": "Datum",  "field": "date",   "width": 110,
             "sortable": True, "filter": True},
            {"headerName": "Art",    "field": "species", "width": 140,
             "sortable": True, "filter": True},
            {"headerName": "Quelle", "field": "src",     "width": 110,
             "sortable": True, "filter": True},
            {"headerName": "Titel",  "field": "title",   "flex": 2,
             "filter": True, "wrapText": True, "autoHeight": True,
             # HTML-Renderer für anklickbare Links
             ":cellRenderer": "(p) => p.value"},
            {"headerName": "Medium", "field": "source",  "width": 180,
             "sortable": True, "filter": True},
            {"headerName": "Ort",    "field": "place",   "width": 150,
             "sortable": True, "filter": True},
        ],
        "rowData":            [],
        "pagination":         True,
        "paginationPageSize": 20,
        "domLayout":          "normal",
        "defaultColDef":      {"resizable": True},
    }, html_columns=[3]).classes("w-full h-96")


def update_grid(grid: ui.aggrid, df: pd.DataFrame) -> None:
    """Granulares Update der Tabelle ohne Rebuild."""
    if df.empty:
        grid.options["rowData"] = []
    else:
        records = [_row_to_record(row) for _, row in df.iterrows()]
        grid.options["rowData"] = records
    grid.update()
