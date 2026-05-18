"""Karten-Placeholder für Phase 4.

In Phase 5 wird hier ``ui.leaflet`` mit GeoJSON-Layern für Fundort- und
Mediendaten implementiert. Bis dahin nur eine Info-Box mit der Anzahl
verorteter Einträge.
"""

from __future__ import annotations

import pandas as pd
from nicegui import ui


def build_map_placeholder() -> dict:
    """Erzeuge einen Container und Status-Label-Referenzen."""
    refs: dict = {}
    with ui.card().classes("w-full"):
        ui.label("🗺️ Karte").classes("text-h6")
        ui.label(
            "Wird in Phase 5 durch ein interaktives Leaflet-Widget ersetzt "
            "(Marker für Fundortdaten, Cluster für Mediendaten, "
            "Ländergrenzen aus Natural Earth)."
        ).classes("text-sm text-grey-7")
        refs["status"] = ui.label("—").classes("text-sm mt-2")
    return refs


def update_map(refs: dict, df: pd.DataFrame) -> None:
    if df.empty or "lat" not in df.columns:
        refs["status"].set_text("Keine Einträge.")
        return
    n_geo   = int(df["lat"].notna().sum())
    n_total = len(df)
    refs["status"].set_text(
        f"{n_geo}/{n_total} Einträge verortet "
        f"({n_total - n_geo} ohne Koordinaten)."
    )
