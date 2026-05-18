"""ECharts-Zeitverlauf: gestapelte Bars pro Tag × Art.

Ersetzt den Altair-Chart aus der Streamlit-Version. Klickbare Legende,
Tooltip mit Datum + Art + Anzahl, Opacity nach Quelle.
"""

from __future__ import annotations

import pandas as pd
from nicegui import ui

from species_config import SPECIES


def build_timeline_chart() -> ui.echart:
    """Erzeuge leeres ECharts-Element. Mit ``update_timeline(chart, df)``
    befüllen, sobald Daten vorliegen."""
    return ui.echart({
        "tooltip":  {"trigger": "axis"},
        "legend":   {"data": [], "top": 0},
        "grid":     {"left": 50, "right": 20, "top": 40, "bottom": 60},
        "xAxis":    {"type": "category", "data": [], "axisLabel": {"rotate": -45}},
        "yAxis":    {"type": "value", "name": "Einträge"},
        "series":   [],
    }).classes("w-full h-72 md:h-96")


def update_timeline(chart: ui.echart, df: pd.DataFrame) -> None:
    """Aktualisiere den Chart granular: nur ``options`` setzen + update()."""
    if df.empty or "published_date" not in df.columns:
        chart.options["xAxis"]["data"] = []
        chart.options["series"] = []
        chart.options["legend"]["data"] = []
        chart.update()
        return

    df_t = df.copy()
    df_t["published_date"] = pd.to_datetime(df_t["published_date"], errors="coerce")
    df_t = df_t.dropna(subset=["published_date"])
    if df_t.empty:
        chart.options["xAxis"]["data"] = []
        chart.options["series"] = []
        chart.update()
        return

    df_t["date"] = df_t["published_date"].dt.strftime("%Y-%m-%d")
    daily = (
        df_t.groupby(["date", "species_key"])
            .size()
            .reset_index(name="count")
    )

    all_dates  = sorted(daily["date"].unique())
    all_species = [s for s in SPECIES if s in daily["species_key"].unique()]

    series = []
    for sp in all_species:
        sp_data = daily[daily["species_key"] == sp].set_index("date")["count"]
        series.append({
            "name":  sp,
            "type":  "bar",
            "stack": "total",
            "data":  [int(sp_data.get(d, 0)) for d in all_dates],
            "itemStyle": {"color": SPECIES[sp]["color"]},
            "emphasis":  {"focus": "series"},
        })

    chart.options["xAxis"]["data"]     = all_dates
    chart.options["series"]            = series
    chart.options["legend"]["data"]    = all_species
    chart.update()
