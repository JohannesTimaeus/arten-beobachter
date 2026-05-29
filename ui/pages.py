"""Hauptseite der NiceGUI-App.

``@ui.page('/')`` baut Header, Drawer (Filter), KPI-Row, Error-Banner und
die vier Tabs (Karte, Zeitverlauf, Liste, Länder). Lade-Button verbindet
zum ``MediaDashboard.load()``-Service.
"""

from __future__ import annotations

import time

from nicegui import app, ui

from services.dashboard  import MediaDashboard

# Zwei separate Balken: Fetch zählt fertige Quellen, Geocode zählt
# verarbeitete Adressen. Keine Zeitvorhersagen mehr — die lagen bei
# großen Datensätzen häufig daneben und der Balken klebte bei 95 %.
from ui.components       import (
    build_error_banner,
    build_filter_drawer,
    build_kpi_row,
    init_state,
    update_error_banner,
    update_kpis,
)
from ui.country_view     import build_country_chart, update_country_chart
from ui.info_view        import build_info_view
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
                t_info     = ui.tab("ℹ️ Info")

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
                with ui.tab_panel(t_info):
                    build_info_view()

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

            n_sources    = len(active_sources)
            drawer_refs["load_button"].props("loading")
            drawer_refs["load_button"].props("disable")
            drawer_refs["fetch_bar"].set_value(0)
            drawer_refs["fetch_bar"].props("stripe")             # animierte Streifen
            drawer_refs["fetch_count"].set_text(f"0/{n_sources}")
            drawer_refs["geo_bar"].set_value(0)
            drawer_refs["geo_bar"].props(remove="stripe")
            drawer_refs["geo_count"].set_text("wartet …")
            drawer_refs["status"].set_text("Starte Abruf …")
            drawer_refs["elapsed"].set_text("")

            start_t      = time.monotonic()
            ticker_alive = {"value": True}

            def tick_elapsed():
                if not ticker_alive["value"]:
                    return
                elapsed = time.monotonic() - start_t
                drawer_refs["elapsed"].set_text(f"⏱ {elapsed:.0f} s")

            ticker = ui.timer(0.5, tick_elapsed)

            geo_started = {"value": False}

            async def progress(stage_name: str, label: str, done: int, total: int):
                if stage_name == "fetch":
                    drawer_refs["fetch_bar"].set_value(done / max(total, 1))
                    drawer_refs["fetch_count"].set_text(f"{done}/{total}")
                    drawer_refs["status"].set_text(f"✓ {label} fertig")
                    if done == total:
                        drawer_refs["fetch_bar"].props(remove="stripe")
                elif stage_name == "geocode":
                    if not geo_started["value"]:
                        geo_started["value"] = True
                        drawer_refs["geo_bar"].props("stripe")
                    drawer_refs["geo_bar"].set_value(done / max(total, 1))
                    drawer_refs["geo_count"].set_text(f"{done}/{total}")
                    drawer_refs["status"].set_text(
                        f"Geokodiere Ortsangaben …  ({done}/{total})"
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
                ticker_alive["value"] = False
                ticker.deactivate()
                drawer_refs["fetch_bar"].props(remove="stripe")
                drawer_refs["geo_bar"].props(remove="stripe")
                ui.notify(f"Unerwarteter Fehler: {e}", type="negative")
                drawer_refs["load_button"].props(remove="loading disable")
                drawer_refs["status"].set_text("Fehler — siehe Banner.")
                return

            ticker_alive["value"] = False
            ticker.deactivate()
            elapsed = time.monotonic() - start_t

            drawer_refs["fetch_bar"].props(remove="stripe")
            drawer_refs["geo_bar"].props(remove="stripe")

            n_done_sources = len(data.per_source)

            if data.timed_out:
                # Echten Stand zeigen, keine Schönfärberei
                drawer_refs["fetch_bar"].set_value(n_done_sources / max(n_sources, 1))
                drawer_refs["fetch_count"].set_text(f"{n_done_sources}/{n_sources}")
                if geo_started["value"]:
                    # Geocoding war angefangen → Balken auf den letzten Stand
                    pass
                else:
                    drawer_refs["geo_count"].set_text("nicht erreicht")
                drawer_refs["status"].set_text(
                    f"⚠ Timeout nach {elapsed:.0f}s — Teilergebnis: {data.n_rows} Einträge"
                )
                drawer_refs["elapsed"].set_text(f"⏱ {elapsed:.0f} s · Timeout")
                ui.notify(
                    f"Timeout nach {elapsed:.0f}s — Anfrage zu umfangreich. "
                    "Bitte Zeitraum verkürzen oder weniger Quellen wählen.",
                    type="warning",
                    timeout=10000,
                )
            else:
                drawer_refs["fetch_bar"].set_value(1.0)
                drawer_refs["fetch_count"].set_text(f"{n_sources}/{n_sources}")
                drawer_refs["geo_bar"].set_value(1.0)
                if not geo_started["value"]:
                    drawer_refs["geo_count"].set_text("nicht nötig")
                drawer_refs["status"].set_text(f"Fertig: {data.n_rows} Einträge")
                drawer_refs["elapsed"].set_text(f"⏱ {elapsed:.0f} s gesamt")

            # ── UI aktualisieren ───────────────────────────────────────────────
            # Try/finally garantiert, dass der Lade-Button auch bei einem
            # Render-Fehler in einem der Update-Calls wieder freigegeben
            # wird (sonst bleibt die App optisch hängen, obwohl die Daten
            # da sind).
            try:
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
                drawer_refs["status"].set_text(
                    f"✓ {data.n_rows} Einträge · {len(data.errors)} Fehler"
                )
            except Exception as e:
                ui.notify(f"Render-Fehler: {type(e).__name__}: {e}",
                          type="negative", timeout=8000)
                drawer_refs["status"].set_text(
                    f"⚠ Daten geladen, aber Anzeige fehlerhaft: {type(e).__name__}"
                )
            finally:
                drawer_refs["load_button"].props(remove="loading disable")
