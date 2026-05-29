"""Sidebar (Drawer), KPI-Metriken und Error-Banner.

Filter-Drawer mit Art-Auswahl, Quellen-Checkboxen, Datum, Sprachen.
Zustand wird via ``app.storage.tab`` persistiert; Bindings sind 2-Wege.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing   import Awaitable, Callable

import pandas as pd
from nicegui import ui

from services.dashboard import SOURCE_LABELS
from species_config     import SPECIES, SUPPORTED_LANGUAGES

# Sprach-Auswahl für die UI: Klartextnamen als Labels, Codes als Werte.
# "all" → für Bluesky: kein lang-Filter; für andere Quellen unerheblich.
LANG_OPTIONS = {
    "all": "Alle Sprachen",
    "de":  "Deutsch",
    "en":  "Englisch",
    "fr":  "Französisch",
    "nl":  "Niederländisch",
    "it":  "Italienisch",
    "es":  "Spanisch",
    "pt":  "Portugiesisch",
    "sv":  "Schwedisch",
    "no":  "Norwegisch",
}


# ── State-Helper ───────────────────────────────────────────────────────────────


def init_state(storage: dict, env: dict[str, str]) -> dict:
    """Setze Defaults im ``app.storage.tab``-Dict, falls noch nicht vorhanden."""
    today = date.today()
    storage.setdefault("species",   None)
    storage.setdefault("sources",   {
        "inat":     True,
        "gbif":     True,
        "bluesky":  bool(env.get("BLUESKY_HANDLE")),
        "mastodon": True,
        "rss":      True,
        "kommunen": True,
        "guardian": bool(env.get("GUARDIAN_API_KEY")),
    })
    # 30 Tage als Default — der häufigste Use-Case ist „was läuft
    # gerade?". Längere Zeiträume bleiben dank persistentem Cache schnell.
    storage.setdefault("date_from", (today - timedelta(days=30)).isoformat())
    storage.setdefault("date_to",   today.isoformat())
    storage.setdefault("languages", ["de", "en"])
    return storage


# ── Filter-Drawer (linke Sidebar) ──────────────────────────────────────────────


def build_filter_drawer(
    storage:        dict,
    env:            dict[str, str],
    on_load:        Callable[[], Awaitable[None]],
) -> dict:
    """Linke Sidebar als ``ui.left_drawer`` mit allen Filtern.

    Liefert ein Dict mit Referenzen auf wichtige Elemente
    (``load_button``, ``progress``, ``status``).
    """
    refs: dict = {}
    drawer = ui.left_drawer(value=True, fixed=False).props("width=320 bordered").classes("bg-grey-2 p-3")
    refs["drawer"] = drawer
    with drawer:
        ui.label("📰 Arten in den Medien").classes("text-h6")
        ui.separator()

        # ── Art ────────────────────────────────────────────────────────────────
        ui.label("Art").classes("text-subtitle2 mt-2")
        ui.select(
            options=list(SPECIES.keys()),
            label="Art auswählen",
            value=storage.get("species"),
        ).bind_value(storage, "species").props(
            "clearable outlined dense"
        ).classes("w-full")

        ui.separator().classes("mt-3")

        # ── Fundortdatenbanken ─────────────────────────────────────────────────
        ui.label("🗺️ Fundortdatenbanken").classes("text-subtitle2 mt-2")
        _source_checkbox(storage, "inat",     "🔬 iNaturalist")
        _source_checkbox(storage, "gbif",     "🌍 GBIF")

        ui.separator().classes("mt-3")

        # ── Medienquellen ──────────────────────────────────────────────────────
        ui.label("📰 Medien & Soziale Netzwerke").classes("text-subtitle2 mt-2")
        _source_checkbox(storage, "bluesky",  "🦋 Bluesky",
                          enabled=bool(env.get("BLUESKY_HANDLE")),
                          disabled_hint="Bluesky-Zugangsdaten fehlen in .env")
        _source_checkbox(storage, "mastodon", "🐘 Mastodon")
        _source_checkbox(storage, "rss",      "📡 NGO-Feeds")
        _source_checkbox(storage, "kommunen", "🏛️ Kommunen & Behörden")
        _source_checkbox(storage, "guardian", "📰 The Guardian",
                          enabled=bool(env.get("GUARDIAN_API_KEY")),
                          disabled_hint="GUARDIAN_API_KEY fehlt in .env")

        ui.separator().classes("mt-3")

        # ── Zeitraum ───────────────────────────────────────────────────────────
        ui.label("Zeitraum").classes("text-subtitle2 mt-2")
        with ui.row().classes("w-full gap-2"):
            ui.date().bind_value(storage, "date_from").props("dense").classes("flex-1")
            ui.date().bind_value(storage, "date_to").props("dense").classes("flex-1")

        ui.separator().classes("mt-3")

        # ── Sprachen ───────────────────────────────────────────────────────────
        ui.label("Sprachen (für Medienquellen)").classes("text-subtitle2 mt-2")
        ui.select(
            options=LANG_OPTIONS,
            multiple=True,
            value=storage.get("languages", ["de", "en"]),
        ).bind_value(storage, "languages").props(
            "use-chips dense"
        ).classes("w-full")

        ui.separator().classes("mt-3")

        # ── Lade-Button + Progress ─────────────────────────────────────────────
        refs["load_button"] = (
            ui.button("📡 Abrufen", icon="cloud_download", on_click=on_load)
              .props("color=primary")
              .classes("w-full")
        )

        # ── Zwei deutlich sichtbare Phasen-Balken ──────────────────────────
        # Phase 1: Datenabruf von den APIs.
        # Phase 2: Geokodierung der Ortsangaben.
        # Beide Balken haben weiße Karten mit klarem Rahmen + sind 22 px hoch,
        # damit der Fortschritt auf einen Blick erkennbar ist.

        _BAR_HEIGHT = "22px"
        _BAR_STYLE  = (
            "border:1.5px solid #888; border-radius:6px; "
            "background:#f1f3f5; overflow:hidden"
        )

        # Phase 1 — Abruf
        with ui.column().classes("w-full mt-3 gap-1"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("📥 Abruf der Quellen").classes(
                    "text-body2 text-grey-9 font-medium"
                )
                refs["fetch_count"] = ui.label("0/0").classes(
                    "text-body2 text-grey-9 font-mono"
                )
            refs["fetch_bar"] = (
                ui.linear_progress(value=0, size=_BAR_HEIGHT, show_value=False)
                  .props("color=primary track-color=grey-4 rounded")
                  .classes("w-full").style(_BAR_STYLE)
            )

        # Phase 2 — Geokodierung
        with ui.column().classes("w-full mt-3 gap-1"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("📍 Geokodierung").classes(
                    "text-body2 text-grey-9 font-medium"
                )
                refs["geo_count"] = ui.label("–").classes(
                    "text-body2 text-grey-9 font-mono"
                )
            refs["geo_bar"] = (
                ui.linear_progress(value=0, size=_BAR_HEIGHT, show_value=False)
                  .props("color=positive track-color=grey-4 rounded")
                  .classes("w-full").style(_BAR_STYLE)
            )

        # Untere Statuszeile + Uhrzeit
        refs["status"]  = ui.label("Bereit.").classes("text-caption text-grey-8 mt-3")
        refs["elapsed"] = ui.label("").classes("text-caption text-grey-7")

        ui.separator().classes("mt-3")
        ui.label(
            "Quellen: iNaturalist · GBIF · Bluesky · Mastodon · NGO-Feeds · "
            "Kommunen · The Guardian · Nominatim"
        ).classes("text-caption text-grey-7")

    return refs


def _source_checkbox(
    storage: dict,
    key:     str,
    label:   str,
    enabled: bool = True,
    disabled_hint: str = "",
) -> None:
    """Binde eine Checkbox an ``storage['sources'][key]`` (Dict-Bindung)."""
    sources = storage["sources"]
    cb = ui.checkbox(label, value=sources.get(key, False))
    cb.on_value_change(lambda e, k=key: sources.__setitem__(k, e.value))
    if not enabled:
        cb.props("disable")
        if disabled_hint:
            cb.tooltip(disabled_hint)


# ── KPI-Row (Metriken) ─────────────────────────────────────────────────────────


def build_kpi_row() -> dict:
    """Container mit dynamischen KPI-Karten. ``update_kpis`` füllt sie."""
    refs: dict = {}
    refs["container"] = ui.row().classes(
        "w-full gap-3 px-4 pt-2 flex-wrap"
    )
    return refs


def update_kpis(refs: dict, df: pd.DataFrame) -> None:
    """Karten neu rendern (granular: nur dieser Container, nicht die ganze Seite)."""
    container = refs["container"]
    container.clear()

    src_icons = {"inat": "🔬", "gbif": "🌍", "bluesky": "🦋", "mastodon": "🐘",
                 "rss": "📡", "kommunen": "🏛️", "guardian": "📰"}

    with container:
        with ui.card().tight().classes("min-w-32"):
            with ui.card_section():
                ui.label("Gesamt").classes("text-caption text-grey-7")
                ui.label(str(len(df))).classes("text-h5 font-bold")

        if df.empty or "data_source" not in df.columns:
            return

        for src, cnt in df["data_source"].value_counts().items():
            with ui.card().tight().classes("min-w-32"):
                with ui.card_section():
                    icon = src_icons.get(src, "")
                    ui.label(f"{icon} {src}").classes("text-caption text-grey-7")
                    ui.label(str(int(cnt))).classes("text-h5 font-bold")


# ── Error-Banner ───────────────────────────────────────────────────────────────


def build_error_banner() -> dict:
    refs: dict = {}
    refs["container"] = (
        ui.element("div")
          .classes("w-full px-4 pt-2")
    )
    refs["container"].set_visibility(False)
    return refs


def update_error_banner(refs: dict, errors: list[str]) -> None:
    container = refs["container"]
    container.clear()
    if not errors:
        container.set_visibility(False)
        return
    container.set_visibility(True)
    with container:
        with ui.card().classes("w-full bg-orange-1 border border-orange-300"):
            with ui.card_section():
                ui.label(f"⚠️ Teilweise Probleme beim Laden ({len(errors)})").classes("font-bold")
                for e in errors:
                    ui.label(f"• {e}").classes("text-sm")


# ── Source-Label-Helper (Re-Export) ────────────────────────────────────────────

__all__ = [
    "init_state",
    "build_filter_drawer",
    "build_kpi_row",
    "update_kpis",
    "build_error_banner",
    "update_error_banner",
    "SOURCE_LABELS",
]
