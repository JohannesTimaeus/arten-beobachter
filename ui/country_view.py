"""ECharts horizontaler Bar-Chart der Top-N Länder, gestapelt nach Art."""

from __future__ import annotations

import pandas as pd
from nicegui import ui

from services.countries import assign_countries
from species_config     import SPECIES

_TOP_N = 20


def build_country_chart() -> ui.echart:
    return ui.echart({
        "tooltip":  {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "legend":   {"data": [], "top": 0},
        "grid":     {"left": 110, "right": 30, "top": 40, "bottom": 30},
        "xAxis":    {"type": "value", "name": "Einträge"},
        "yAxis":    {"type": "category", "data": []},
        "series":   [],
    }).classes("w-full h-96")


def update_country_chart(chart: ui.echart, df: pd.DataFrame) -> int:
    """Aktualisiere den Chart und liefere die Anzahl verorteter Einträge."""
    if df.empty or "lat" not in df.columns:
        chart.options["yAxis"]["data"] = []
        chart.options["series"]        = []
        chart.options["legend"]["data"] = []
        chart.update()
        return 0

    df_geo = assign_countries(df)
    country_data = df_geo[df_geo["country_name"] != ""].copy()
    if country_data.empty:
        chart.options["yAxis"]["data"] = []
        chart.options["series"]        = []
        chart.update()
        return 0

    top_n = country_data["country_name"].value_counts().head(_TOP_N).index.tolist()
    plot = (
        country_data[country_data["country_name"].isin(top_n)]
        .groupby(["country_name", "species_key"])
        .size()
        .reset_index(name="count")
    )

    # Reihenfolge: Land mit meisten Einträgen unten (ECharts y-Axis ist invertiert)
    countries_sorted = (
        plot.groupby("country_name")["count"].sum()
            .sort_values(ascending=True).index.tolist()
    )

    species_list = [s for s in SPECIES if s in plot["species_key"].unique()]
    series = []
    for sp in species_list:
        sp_data = plot[plot["species_key"] == sp].set_index("country_name")["count"]
        series.append({
            "name":  sp,
            "type":  "bar",
            "stack": "total",
            "data":  [int(sp_data.get(c, 0)) for c in countries_sorted],
            "itemStyle": {"color": SPECIES[sp]["color"]},
        })

    chart.options["yAxis"]["data"]   = countries_sorted
    chart.options["series"]          = series
    chart.options["legend"]["data"]  = species_list
    chart.update()
    return len(country_data)
