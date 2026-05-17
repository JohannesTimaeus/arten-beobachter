from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

# ── API key ────────────────────────────────────────────────────────────────────
_ENV_FILE = Path(__file__).parent / ".env"

def _load_env() -> dict[str, str]:
    import os
    env: dict[str, str] = dict(os.environ)   # HF Spaces secrets come as env vars
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()   # local .env overrides env vars
    return env

# ── Source modules ─────────────────────────────────────────────────────────────
import src.inat_client      as _inat
import src.gbif_client      as _gbif
import src.bluesky_client   as _bsky
import src.guardian_client  as _guardian
import src.mastodon_client  as _mastodon
import src.rss_client       as _rss
import src.kommunen_client  as _kommunen

from species_config import SPECIES, SUPPORTED_LANGUAGES, LANGUAGE_CENTROIDS
from src.text_extractor import extract_location_hints
from src.geocoder       import geocode_first
from src.media_cache    import load_articles, save_articles
from src.media_map      import build_article_map, assign_countries

st.set_page_config(
    page_title="Arten in den Medien",
    page_icon="📰",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Shared helpers ─────────────────────────────────────────────────────────────

def _to_df(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "data_source" not in df.columns:
        df["data_source"] = "unknown"
    df = df.drop_duplicates(subset=["url"]).reset_index(drop=True)
    return df


def _add_locations(df: pd.DataFrame, bar=None) -> pd.DataFrame:
    """Geocode rows without coordinates via text extraction + Nominatim."""
    df = df.copy()
    needs_geo = df[df["lat"].isna()].index.tolist()
    total = len(needs_geo)
    for i, idx in enumerate(needs_geo):
        if bar:
            bar.progress((i + 1) / max(total, 1), text=f"Geokodierung {i+1}/{total}…")
        row  = df.loc[idx]
        text = f"{row['title']} {row.get('description', '')}"
        hints = extract_location_hints(text)
        if hints:
            result = geocode_first(hints)
            if result:
                df.at[idx, "lat"] = result[0]
                df.at[idx, "lon"] = result[1]
                df.at[idx, "location_name"] = result[2]
                continue
        # Language centroid fallback
        lang = str(row.get("language") or "").lower()[:2]
        centroid = LANGUAGE_CENTROIDS.get(lang)
        if centroid:
            df.at[idx, "lat"]  = centroid[0]
            df.at[idx, "lon"]  = centroid[1]
    return df


# ── Sidebar ────────────────────────────────────────────────────────────────────

def render_sidebar(bsky_handle: str | None = None, guardian_key: str | None = None):
    st.sidebar.title("📰 Arten in den Medien")
    st.sidebar.divider()

    # ── Species ────────────────────────────────────────────────────────────────
    st.sidebar.subheader("Art")
    species_options = ["— bitte wählen —"] + list(SPECIES.keys())
    species_choice = st.sidebar.selectbox(
        "Art", options=species_options, index=0,
        label_visibility="collapsed",
    )
    selected_species = [] if species_choice == "— bitte wählen —" else [species_choice]

    # ── Fundortdatenbanken ─────────────────────────────────────────────────────
    st.sidebar.divider()
    st.sidebar.subheader("🗺️ Fundortdatenbanken")
    use_inat = st.sidebar.checkbox("🔬 iNaturalist", value=True,
                                    help="Research-grade Beobachtungen, GPS-präzise (max. 600 pro Abruf)")
    use_gbif = st.sidebar.checkbox("🌍 GBIF", value=True,
                                    help="Aggregiert NABU naturgucker, Artportalen, iNat u. v. m. – max. 1500 Einträge")

    # ── Medienquellen ──────────────────────────────────────────────────────────
    st.sidebar.divider()
    st.sidebar.subheader("📰 Medien & Soziale Netzwerke")
    bsky_ready  = bool(bsky_handle)
    bsky_help   = ("Erfordert BLUESKY_HANDLE + BLUESKY_APP_PASSWORD in .env"
                   if not bsky_ready else "Bluesky-Account konfiguriert ✓")
    use_bluesky = st.sidebar.checkbox("🦋 Bluesky", value=bsky_ready, help=bsky_help)
    if use_bluesky and not bsky_ready:
        st.sidebar.caption("ℹ️ Bluesky: `BLUESKY_HANDLE` und `BLUESKY_APP_PASSWORD` in `.env` eintragen.")
        use_bluesky = False
    use_mastodon = st.sidebar.checkbox("🐘 Mastodon", value=True,
                                        help="Öffentliche Hashtag-Timelines (mastodon.social, mastodon.green)")
    use_rss      = st.sidebar.checkbox("📡 NGO-Feeds", value=True,
                                        help="Beaver Trust, Rewilding Europe, BirdLife, EEB, Europarc")
    use_kommunen = st.sidebar.checkbox("🏛️ Kommunen & Behörden", value=True,
                                        help="Google News – Landratsamt/Gemeinde-Pressemitteilungen (DE/CH/NL)")

    guardian_ready = bool(guardian_key)
    guardian_help  = ("Benötigt GUARDIAN_API_KEY in .env"
                      if not guardian_ready else "The Guardian API konfiguriert ✓")
    use_guardian = st.sidebar.checkbox("📰 The Guardian", value=guardian_ready, help=guardian_help)
    if use_guardian and not guardian_ready:
        st.sidebar.caption("ℹ️ Guardian: `GUARDIAN_API_KEY` in `.env` eintragen.")
        use_guardian = False

    # ── Date range ─────────────────────────────────────────────────────────────
    st.sidebar.divider()
    st.sidebar.subheader("Zeitraum")
    today = date.today()
    min_date     = today - timedelta(days=365 * 5)
    default_from = today - timedelta(days=180)

    date_from = st.sidebar.date_input("Von", value=default_from,
                                       min_value=min_date, max_value=today - timedelta(days=1))
    date_to   = st.sidebar.date_input("Bis", value=today,
                                       min_value=min_date, max_value=today)

    # ── Languages (media sources only) ─────────────────────────────────────────
    languages: list[str] = []
    if use_bluesky or use_guardian or use_mastodon:
        st.sidebar.divider()
        st.sidebar.subheader("Sprachen")
        selected_lang_labels = st.sidebar.multiselect(
            "Sprachen", options=list(SUPPORTED_LANGUAGES.keys()),
            default=["Deutsch (DE)", "Englisch (EN)"],
            label_visibility="collapsed",
        )
        languages = [SUPPORTED_LANGUAGES[l] for l in selected_lang_labels]

    # ── Fetch button ───────────────────────────────────────────────────────────
    st.sidebar.divider()
    any_source = use_inat or use_gbif or use_bluesky or use_guardian or use_mastodon or use_rss or use_kommunen
    fetch_disabled = not selected_species or not any_source or (
        (use_bluesky or use_guardian or use_mastodon) and not languages
    )
    fetch_clicked = st.sidebar.button(
        "📡 Abrufen",
        type="primary",
        use_container_width=True,
        disabled=fetch_disabled,
    )

    st.sidebar.divider()
    parts = []
    if use_inat:     parts.append("[iNaturalist](https://www.inaturalist.org)")
    if use_gbif:     parts.append("[GBIF](https://www.gbif.org)")
    if use_bluesky:  parts.append("[Bluesky](https://bsky.app)")
    if use_mastodon: parts.append("[Mastodon](https://mastodon.social)")
    if use_rss:      parts.append("NGO-Feeds")
    if use_kommunen: parts.append("Kommunen")
    if use_guardian: parts.append("[The Guardian](https://open-platform.theguardian.com)")
    st.sidebar.caption(" · ".join(parts) + " · [Nominatim](https://nominatim.org)")

    sources = {
        "inat":     use_inat,
        "gbif":     use_gbif,
        "bluesky":  use_bluesky,
        "mastodon": use_mastodon,
        "rss":      use_rss,
        "kommunen": use_kommunen,
        "guardian": use_guardian,
    }
    return selected_species, str(date_from), str(date_to), languages, sources, fetch_clicked


# ── Fetch one source for one species ──────────────────────────────────────────

def _fetch_source(source: str, species_key: str, cfg: dict,
                  date_from: str, date_to: str,
                  languages: list[str], api_key: str | None,
                  bsky_handle: str | None = None,
                  bsky_password: str | None = None,
                  guardian_key: str | None = None) -> pd.DataFrame:
    if source == "inat":
        raw  = _inat.fetch_observations(cfg["inat_taxon"], date_from, date_to,
                                         taxon_id=cfg.get("inat_taxon_id"))
        rows = _inat.to_rows(raw, species_key)

    elif source == "gbif":
        raw  = _gbif.fetch_observations(cfg["gbif_taxon_key"], date_from, date_to)
        rows = _gbif.to_rows(raw, species_key)

    elif source == "bluesky":
        raw  = _bsky.fetch_posts(cfg["bluesky_terms"], date_from, date_to, languages,
                                  handle=bsky_handle, app_password=bsky_password)
        rows = _bsky.to_rows(raw, species_key)

    elif source == "guardian" and guardian_key:
        gquery    = cfg.get("guardian_query") or cfg["newsapi_query"]
        gsections = cfg.get("guardian_sections")
        raw  = _guardian.fetch_articles(guardian_key, gquery, date_from, date_to, sections=gsections)
        rows = _guardian.to_rows(raw, species_key)

    elif source == "mastodon":
        tags = cfg.get("mastodon_tags", [])
        raw  = _mastodon.fetch_posts(tags, date_from, date_to)
        rows = _mastodon.to_rows(raw, species_key)

    elif source == "rss":
        keywords = cfg.get("rss_keywords", [])
        raw  = _rss.fetch_articles(keywords, date_from, date_to)
        rows = _rss.to_rows(raw, species_key)

    elif source == "kommunen":
        queries = cfg.get("kommunen_queries", [])
        raw  = _kommunen.fetch_articles(queries, date_from, date_to)
        rows = _kommunen.to_rows(raw, species_key)
    else:
        rows = []

    return _to_df(rows)


# ── Cache key per source ───────────────────────────────────────────────────────

def _cache_langs(source: str, languages: list[str]) -> list[str]:
    if source in ("inat", "gbif", "guardian", "mastodon", "rss", "kommunen"):
        return [source]
    return [f"{source}_{l}" for l in sorted(languages)]


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    env     = _load_env()
    api_key         = env.get("NEWSAPI_KEY")
    guardian_key    = env.get("GUARDIAN_API_KEY")
    bsky_handle     = env.get("BLUESKY_HANDLE")
    bsky_password   = env.get("BLUESKY_APP_PASSWORD")
    selected_species, date_from, date_to, languages, sources, fetch_clicked = render_sidebar(
        bsky_handle, guardian_key
    )

    st.title("📰 Arten in den Medien")
    st.caption(
        "Wo werden europäische Wildtierarten beobachtet und in den Medien erwähnt? "
        "Kombiniere Fundortdaten (iNaturalist, GBIF), Nachrichtenartikel und Social-Media-Posts."
    )

    if not selected_species:
        st.info("Bitte mindestens eine Art auswählen.")
        return

    active_sources = [s for s, enabled in sources.items() if enabled]
    if not active_sources:
        st.info("Bitte mindestens eine Datenquelle aktivieren.")
        return

    # ── Fetch ──────────────────────────────────────────────────────────────────
    if fetch_clicked:
        all_frames: list[pd.DataFrame] = []

        for species_key in selected_species:
            cfg = SPECIES[species_key]
            for source in active_sources:
                label = {"inat": "iNaturalist 🔬", "gbif": "GBIF 🌍",
                         "bluesky": "Bluesky 🦋", "mastodon": "Mastodon 🐘",
                         "rss": "NGO-Feeds 📡", "kommunen": "Kommunen 🏛️",
                         "guardian": "The Guardian 📰"}[source]
                with st.spinner(f"{label}: {cfg['icon']} {species_key}…"):
                    df = _fetch_source(source, species_key, cfg, date_from, date_to, languages,
                                       api_key, bsky_handle, bsky_password, guardian_key)

                if df.empty:
                    st.warning(f"Keine Daten: {label} / {species_key}")
                    continue

                if source not in ("inat", "gbif"):   # occurrence DBs already have coords
                    bar = st.progress(0, text="Geokodierung…")
                    df  = _add_locations(df, bar)
                    bar.empty()

                clang = _cache_langs(source, languages)
                save_articles(df, f"{species_key}__{source}", date_from, date_to, clang)
                all_frames.append(df)
                st.success(f"**{len(df)}** Einträge: {label} / **{species_key}**")

        if all_frames:
            st.session_state["articles_df"] = pd.concat(all_frames, ignore_index=True)
            st.session_state["query_label"] = (
                f"{date_from} – {date_to} | "
                + ", ".join({"inat": "iNaturalist", "gbif": "GBIF",
                              "bluesky": "Bluesky", "mastodon": "Mastodon",
                              "rss": "NGO-Feeds", "kommunen": "Kommunen",
                              "guardian": "The Guardian"}[s] for s in active_sources)
            )
        else:
            st.warning("Keine Daten gefunden.")
        st.rerun()

    # ── Load from cache ────────────────────────────────────────────────────────
    if "articles_df" not in st.session_state:
        frames: list[pd.DataFrame] = []
        for species_key in selected_species:
            for source in active_sources:
                clang = _cache_langs(source, languages)
                df = load_articles(f"{species_key}__{source}", date_from, date_to, clang)
                if df is not None:
                    frames.append(df)
        if frames:
            st.session_state["articles_df"] = pd.concat(frames, ignore_index=True)
            st.session_state["query_label"] = (
                f"{date_from} – {date_to} | "
                + ", ".join({"inat": "iNaturalist", "gbif": "GBIF",
                              "bluesky": "Bluesky", "mastodon": "Mastodon",
                              "rss": "NGO-Feeds", "kommunen": "Kommunen",
                              "guardian": "The Guardian"}[s] for s in active_sources)
                + " (Cache)"
            )

    # ── Display ────────────────────────────────────────────────────────────────
    if "articles_df" not in st.session_state:
        st.info(
            "Noch keine Daten.  \n"
            "Datenquellen auswählen und **Abrufen** klicken — iNaturalist und GDELT sind kostenlos.",
            icon="👈",
        )
        return

    df: pd.DataFrame = st.session_state["articles_df"]
    df = df[df["species_key"].isin(selected_species)].copy()
    if "data_source" not in df.columns:
        df["data_source"] = "unknown"

    if df.empty:
        st.warning("Keine Daten für die aktuelle Auswahl im Cache.")
        return

    query_label = st.session_state.get("query_label", "")

    # Metrics row
    _SRC_ICONS = {"inat": "🔬", "gbif": "🌍", "bluesky": "🦋", "mastodon": "🐘", "rss": "📡", "kommunen": "🏛️", "guardian": "📰"}
    src_counts = df["data_source"].value_counts().to_dict()
    metric_cols = st.columns(max(len(src_counts) + 1, 3))
    metric_cols[0].metric("Gesamt", len(df))
    for i, (src, cnt) in enumerate(src_counts.items(), start=1):
        if i < len(metric_cols):
            metric_cols[i].metric(f"{_SRC_ICONS.get(src,'')}{src}", cnt)
    st.caption(f"Abfrage: {query_label}")

    # ── Tabs ───────────────────────────────────────────────────────────────────
    tab_map, tab_timeline, tab_list, tab_countries = st.tabs(["🗺️ Karte", "📈 Zeitverlauf", "📋 Liste", "🌍 Länder"])

    with tab_map:
        n_geo = df["lat"].notna().sum()
        if n_geo == 0:
            st.warning("Keine verorteten Einträge vorhanden.")
        else:
            import streamlit.components.v1 as _components
            fmap = build_article_map(df)
            _FULLSCREEN_BTN = """
<style>
#fs-btn {
    position: fixed; top: 10px; right: 10px; z-index: 9999;
    background: rgba(255,255,255,0.92); border: 1px solid #bbb;
    border-radius: 6px; padding: 5px 10px; font-size: 18px;
    cursor: pointer; box-shadow: 0 1px 4px rgba(0,0,0,0.2);
    line-height: 1;
}
#fs-btn:hover { background: #fff; box-shadow: 0 2px 8px rgba(0,0,0,0.3); }
</style>
<button id="fs-btn" title="Vollbild" onclick="
  if (!document.fullscreenElement) {
    document.documentElement.requestFullscreen();
    this.textContent = '✕';
    this.title = 'Vollbild beenden';
  } else {
    document.exitFullscreen();
    this.textContent = '⛶';
    this.title = 'Vollbild';
  }
">&#x26f6;</button>
"""
            map_html = fmap.get_root().render().replace("</body>", _FULLSCREEN_BTN + "</body>")
            _components.html(map_html, height=640, scrolling=False)
            st.caption(
                f"{n_geo}/{len(df)} Einträge verortet. "
                "🔬 iNaturalist = präzise GPS-Koordinaten · "
                "📰 Medien = Textextraktion + Nominatim (Näherung)"
            )

    with tab_timeline:
        df_t = df.copy()
        df_t["published_date"] = pd.to_datetime(df_t["published_date"], errors="coerce")
        daily = (
            df_t.dropna(subset=["published_date"])
            .groupby(["published_date", "species_key", "data_source"])
            .size()
            .reset_index(name="count")
        )
        if not daily.empty:
            import altair as alt
            domain   = list(SPECIES.keys())
            range_   = [SPECIES[k]["color"] for k in domain]
            chart = alt.Chart(daily).mark_bar().encode(
                x=alt.X("published_date:T", title="Datum",
                         axis=alt.Axis(format="%d.%m.%y", labelAngle=-45)),
                y=alt.Y("count:Q", title="Einträge"),
                color=alt.Color("species_key:N", title="Art",
                                 scale=alt.Scale(domain=domain, range=range_)),
                opacity=alt.Opacity("data_source:N", title="Quelle",
                                     scale=alt.Scale(range=[0.5, 0.75, 0.9, 1.0])),
                tooltip=[
                    alt.Tooltip("published_date:T", title="Datum", format="%d.%m.%Y"),
                    alt.Tooltip("species_key:N",    title="Art"),
                    alt.Tooltip("data_source:N",    title="Quelle"),
                    alt.Tooltip("count:Q",          title="Einträge"),
                ],
            ).properties(height=320).interactive()
            st.altair_chart(chart, width="stretch")
        else:
            st.info("Keine Datumsangaben vorhanden.")

    with tab_countries:
        import altair as alt
        df_geo = assign_countries(df)
        country_data = df_geo[df_geo["country_name"] != ""].copy()
        if country_data.empty:
            st.info("Keine verorteten Einträge für Länderstatistik verfügbar.")
        else:
            src_filter = st.multiselect(
                "Quellen einschränken",
                options=list(country_data["data_source"].unique()),
                default=list(country_data["data_source"].unique()),
                key="country_src_filter",
            )
            country_data = country_data[country_data["data_source"].isin(src_filter)]

            top_n = country_data["country_name"].value_counts().head(20).index.tolist()
            plot_data = (
                country_data[country_data["country_name"].isin(top_n)]
                .groupby(["country_name", "species_key"])
                .size()
                .reset_index(name="count")
            )
            domain   = list(SPECIES.keys())
            range_   = [SPECIES[k]["color"] for k in domain]
            chart = alt.Chart(plot_data).mark_bar().encode(
                x=alt.X("count:Q", title="Einträge"),
                y=alt.Y("country_name:N", title="Land",
                         sort=alt.EncodingSortField(field="count", op="sum", order="descending")),
                color=alt.Color("species_key:N", title="Art",
                                 scale=alt.Scale(domain=domain, range=range_)),
                tooltip=[
                    alt.Tooltip("country_name:N", title="Land"),
                    alt.Tooltip("species_key:N",  title="Art"),
                    alt.Tooltip("count:Q",         title="Einträge"),
                ],
            ).properties(height=max(300, len(top_n) * 24)).interactive()
            st.altair_chart(chart, width="stretch")
            total_countries = country_data["country_name"].nunique()
            st.caption(f"{len(country_data)} verortete Einträge in {total_countries} Ländern.")

    with tab_list:
        n_sp = df["species_key"].nunique()
        if n_sp > 1:
            filt_sp = st.multiselect("Art", options=selected_species, default=selected_species)
        else:
            filt_sp = selected_species
        filt_src = st.multiselect(
            "Quelle", options=list(df["data_source"].unique()),
            default=list(df["data_source"].unique()),
        )
        view = df[df["species_key"].isin(filt_sp) & df["data_source"].isin(filt_src)].copy()
        sort_col = st.selectbox(
            "Sortieren",
            ["published_date", "species_key", "data_source", "source_name"],
            format_func=lambda c: {"published_date": "Datum", "species_key": "Art",
                                    "data_source": "Quelle", "source_name": "Medium"}[c],
        )
        view = view.sort_values(sort_col, ascending=(sort_col != "published_date"))

        for _, row in view.iterrows():
            icon     = SPECIES.get(row["species_key"], {}).get("icon", "📰")
            src_icon = _SRC_ICONS.get(row.get("data_source", ""), "")
            date_str = str(row.get("published_date") or "")[:10]
            loc      = f" · 📍 {row['location_name']}" if row.get("location_name") else ""
            desc     = row.get("description") or ""
            url      = row.get("url") or "#"
            title    = row.get("title") or "(kein Titel)"
            st.markdown(
                f"**{icon}{src_icon} [{title}]({url})**  \n"
                f"{row.get('source_name','')} · {date_str}{loc}"
                + (f"  \n{desc[:300]}" if desc else "")
            )
            st.divider()


if __name__ == "__main__":
    main()
