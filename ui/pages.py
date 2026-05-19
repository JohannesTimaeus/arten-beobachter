"""Hauptseite der NiceGUI-App.

``@ui.page('/')`` baut Header, Drawer (Filter), KPI-Row, Error-Banner und
die vier Tabs (Karte, Zeitverlauf, Liste, Länder). Lade-Button verbindet
zum ``MediaDashboard.load()``-Service.
"""

from __future__ import annotations

import time

from nicegui import app, ui

from services.dashboard  import MediaDashboard

# Erfahrungswerte aus Phase-1-Tests (in Sekunden, frisch ohne Cache).
# Cache-Hits bringen die Schätzung nicht durcheinander, weil die echte
# Source-Completion den geschätzten Fortschritt zurückzieht (max-Fusion).
_SOURCE_SECONDS = {
    "inat":     8.0,
    "gbif":     3.0,
    "guardian": 3.0,
    "bluesky":  4.0,
    "mastodon": 2.0,
    "rss":      2.0,
    "kommunen": 2.0,
}
_DEFAULT_WEIGHT = 2.0
from ui.components       import (
    build_error_banner,
    build_filter_drawer,
    build_kpi_row,
    init_state,
    update_error_banner,
    update_kpis,
)
from ui.country_view     import build_country_chart, update_country_chart
from ui.list_view        import build_article_grid, update_grid
from ui.map_view         import build_article_map, update_map
from ui.timeline_view    import build_timeline_chart, update_timeline


def register_pages(env: dict[str, str]) -> None:
    """Registriere ``@ui.page``-Routen. Wird aus app_nicegui.py aufgerufen."""

    dashboard = MediaDashboard(env)

    @ui.page("/")
    async def index():
        # NiceGUI 3.x: app.storage.tab benötigt Client-Connection
        await ui.context.client.connected()

        storage = init_state(app.storage.tab, env)

        # ── Drawer (zuerst, damit der Header-Button die Referenz bekommt) ──────
        async def on_load():
            await do_load()

        drawer_refs = build_filter_drawer(storage, env, on_load=on_load)

        # ── Header ──────────────────────────────────────────────────────────────
        with ui.header(elevated=True).classes("items-center bg-primary text-white"):
            ui.button(on_click=drawer_refs["drawer"].toggle,
                      icon="menu").props("flat color=white")
            ui.label("Arten in den Medien").classes("text-h6")
            ui.space()
            ui.icon("schedule")
            time_label = ui.label("—").classes("text-sm")

        # ── Body ────────────────────────────────────────────────────────────────
        with ui.column().classes("w-full"):
            ui.label("Wo werden europäische Wildtierarten beobachtet und in den "
                     "Medien erwähnt?").classes("text-body2 text-grey-8 px-4 pt-3")

            kpi_refs   = build_kpi_row()
            err_refs   = build_error_banner()
            query_caption = ui.label("").classes("text-caption text-grey-7 px-4 pt-1")

            with ui.tabs().classes("w-full") as tabs:
                t_map      = ui.tab("🗺️ Karte")
                t_timeline = ui.tab("📈 Zeitverlauf")
                t_list     = ui.tab("📋 Liste")
                t_country  = ui.tab("🌍 Länder")

            with ui.tab_panels(tabs, value=t_map).classes("w-full"):
                with ui.tab_panel(t_map):
                    map_refs = build_article_map()
                with ui.tab_panel(t_timeline):
                    timeline_chart = build_timeline_chart()
                with ui.tab_panel(t_list):
                    article_grid = build_article_grid()
                with ui.tab_panel(t_country):
                    country_chart = build_country_chart()
                    country_caption = ui.label("").classes("text-caption text-grey-7")

        # ── Lade-Aktion ────────────────────────────────────────────────────────

        async def do_load():
            """Click-Handler für den Abrufen-Button."""
            sources_dict = storage.get("sources", {})
            selected_species = storage.get("species")
            if not selected_species:
                ui.notify("Bitte eine Art auswählen.", type="warning")
                return
            active_sources = [s for s, on in sources_dict.items() if on]
            if not active_sources:
                ui.notify("Bitte mindestens eine Datenquelle aktivieren.", type="warning")
                return

            languages = storage.get("languages", [])
            # "Alle Sprachen" dominiert: kein Bedarf, zusätzliche Codes mitzuschleppen
            if "all" in languages:
                languages = ["all"]
            needs_lang = any(s in active_sources for s in ("bluesky", "guardian", "mastodon"))
            if needs_lang and not languages:
                ui.notify("Bitte mindestens eine Sprache wählen.", type="warning")
                return

            drawer_refs["load_button"].props("loading")
            drawer_refs["load_button"].props("disable")
            drawer_refs["progress"].set_value(0)
            drawer_refs["progress_label"].set_text("0 %")

            # ── Realistische Fortschrittsschätzung ─────────────────────────
            #
            # Idee: Wir kennen typische Laufzeiten pro Quelle (frisch). Der
            # Balken steigt ZEITBASIERT linear gegen 95 %; jeder fertige
            # Quellen-Aufruf legt sein Gewicht in die "abgeschlossene"
            # Schale. Der angezeigte Wert ist das Maximum aus beiden — so
            # bleibt der Balken bei schnellen Quellen nicht hängen und
            # springt bei langsamen nicht.
            weights = {s: _SOURCE_SECONDS.get(s, _DEFAULT_WEIGHT) for s in active_sources}
            total_weight = max(sum(weights.values()), 0.1)
            done_weight  = {"value": 0.0}
            start_t      = time.monotonic()
            est_total    = total_weight

            drawer_refs["status"].set_text(f"Starte Abruf… (~{est_total:.0f}s)")

            def tick():
                elapsed = time.monotonic() - start_t
                time_frac = min(elapsed / est_total, 0.95)
                done_frac = done_weight["value"] / total_weight
                frac = max(time_frac, done_frac)
                drawer_refs["progress"].set_value(frac)
                drawer_refs["progress_label"].set_text(
                    f"{int(frac * 100)} % · {elapsed:.0f}s / ~{est_total:.0f}s"
                )

            ticker = ui.timer(0.25, tick)

            async def progress(source: str, done: int, total: int):
                done_weight["value"] += weights.get(source, _DEFAULT_WEIGHT)
                drawer_refs["status"].set_text(
                    f"{done}/{total} · {source} ({weights.get(source, _DEFAULT_WEIGHT):.0f}s)"
                )

            try:
                data = await dashboard.load(
                    species=[selected_species],
                    sources=active_sources,
                    date_from=storage["date_from"],
                    date_to=storage["date_to"],
                    languages=languages,
                    progress=progress,
                )
            except Exception as e:
                ticker.deactivate()
                ui.notify(f"Unerwarteter Fehler: {e}", type="negative")
                drawer_refs["load_button"].props(remove="loading disable")
                drawer_refs["progress"].set_value(0)
                drawer_refs["progress_label"].set_text("0 %")
                return

            ticker.deactivate()
            drawer_refs["progress"].set_value(1.0)
            drawer_refs["progress_label"].set_text("100 %")

            # ── UI aktualisieren ───────────────────────────────────────────────
            time_label.set_text(data.fetched_at.strftime("%H:%M:%S"))
            query_caption.set_text(
                f"{data.date_from} – {data.date_to} · "
                f"{data.n_rows} Einträge in {data.total_duration_s:.1f}s · "
                f"{sum(1 for r in data.per_source if r.from_cache)}/{len(data.per_source)} aus Cache"
            )
            update_kpis(kpi_refs, data.df)
            update_error_banner(err_refs, data.errors)
            update_map(map_refs, data.df)
            update_timeline(timeline_chart, data.df)
            update_grid(article_grid, data.df)
            n_country = update_country_chart(country_chart, data.df)
            country_caption.set_text(
                f"{n_country} verortete Einträge auf Top-20-Ländern verteilt." if n_country
                else "Keine verorteten Einträge."
            )

            drawer_refs["load_button"].props(remove="loading disable")
            drawer_refs["progress"].set_visibility(False)
            drawer_refs["status"].set_text(
                f"✓ {data.n_rows} Einträge · {len(data.errors)} Fehler"
            )
