"""
NiceGUI Multi-API Dashboard – Starter-Skelett
==============================================

Architektur-Prinzipien:
1. Saubere Trennung: API-Layer / Service-Layer / UI-Layer
2. Async-first: alle API-Calls parallel via asyncio.gather
3. Caching mit TTL pro Datenquelle (cachetools)
4. Responsive Layout (Mobile + Desktop) via Tailwind-Klassen
5. Granulare UI-Updates statt Full-Rerun
6. PWA aktiviert für app-ähnliches Verhalten auf Mobile

Start:
    pip install nicegui httpx cachetools pandas
    python app.py
"""

from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
import pandas as pd
from cachetools import TTLCache
from nicegui import ui, app


# ─────────────────────────────────────────────────────────────
# 1. API-LAYER  –  Reine Datenbeschaffung, keine UI-Logik
# ─────────────────────────────────────────────────────────────

# Geteilter HTTP-Client (Connection-Pooling = deutlich schneller bei vielen Calls)
http_client: httpx.AsyncClient | None = None

# Caches mit TTL pro Quelle – Größe und Lebensdauer je nach Volatilität
cache_api1 = TTLCache(maxsize=128, ttl=300)   # 5 min
cache_api2 = TTLCache(maxsize=128, ttl=60)    # 1 min (volatiler)
cache_api3 = TTLCache(maxsize=64,  ttl=3600)  # 1 h (stabil)


async def _get_json(url: str, params: dict | None = None) -> Any:
    """Einheitlicher GET-Wrapper mit Timeout und Fehlerbehandlung."""
    assert http_client is not None
    r = await http_client.get(url, params=params, timeout=15.0)
    r.raise_for_status()
    return r.json()


async def fetch_api1(symbol: str) -> dict:
    if symbol in cache_api1:
        return cache_api1[symbol]
    data = await _get_json(f'https://api1.example.com/data/{symbol}')
    cache_api1[symbol] = data
    return data


async def fetch_api2(symbol: str) -> dict:
    if symbol in cache_api2:
        return cache_api2[symbol]
    data = await _get_json('https://api2.example.com/quote', {'s': symbol})
    cache_api2[symbol] = data
    return data


async def fetch_api3(symbol: str) -> dict:
    if symbol in cache_api3:
        return cache_api3[symbol]
    data = await _get_json(f'https://api3.example.com/meta/{symbol}')
    cache_api3[symbol] = data
    return data


# ─────────────────────────────────────────────────────────────
# 2. SERVICE-LAYER  –  Orchestriert mehrere APIs, transformiert Daten
# ─────────────────────────────────────────────────────────────

@dataclass
class DashboardData:
    symbol: str
    fundamentals: dict = field(default_factory=dict)
    quote: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    timeseries_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    fetched_at: datetime = field(default_factory=datetime.now)
    errors: list[str] = field(default_factory=list)


async def load_dashboard(symbol: str) -> DashboardData:
    """
    Lädt ALLE benötigten Daten PARALLEL.
    Einzelne Fehler stoppen nicht das ganze Dashboard.
    """
    data = DashboardData(symbol=symbol)

    results = await asyncio.gather(
        fetch_api1(symbol),
        fetch_api2(symbol),
        fetch_api3(symbol),
        return_exceptions=True,   # wichtig: keine Exception kippt alles
    )

    if isinstance(results[0], Exception):
        data.errors.append(f'API1: {results[0]}')
    else:
        data.fundamentals = results[0]

    if isinstance(results[1], Exception):
        data.errors.append(f'API2: {results[1]}')
    else:
        data.quote = results[1]

    if isinstance(results[2], Exception):
        data.errors.append(f'API3: {results[2]}')
    else:
        data.meta = results[2]
        # Beispiel: Zeitreihe in DataFrame umwandeln
        if 'series' in data.meta:
            data.timeseries_df = pd.DataFrame(data.meta['series'])

    return data


# ─────────────────────────────────────────────────────────────
# 3. UI-LAYER  –  Komponenten, Layout, Bindings
# ─────────────────────────────────────────────────────────────

# App-Lifecycle: HTTP-Client beim Start öffnen, beim Shutdown schließen
@app.on_startup
async def _startup():
    global http_client
    http_client = httpx.AsyncClient(http2=True)


@app.on_shutdown
async def _shutdown():
    if http_client:
        await http_client.aclose()


# Globaler State pro Tab/Session via app.storage.tab
def get_state():
    """Per-Tab State. Persistiert über Reloads hinweg innerhalb einer Tab-Session."""
    s = app.storage.tab
    s.setdefault('symbol', 'AAPL')
    s.setdefault('auto_refresh', False)
    return s


@ui.page('/')
async def index():
    # NiceGUI 3.x: app.storage.tab erfordert aktive Client-Verbindung
    await ui.context.client.connected()
    state = get_state()

    # ── Header (mobile-freundlich, kollabiert auf kleinen Screens) ──
    with ui.header(elevated=True).classes('items-center justify-between bg-primary'):
        ui.label('📊 Multi-API Dashboard').classes('text-h6 text-white')
        with ui.row().classes('items-center gap-2'):
            ui.icon('schedule').classes('text-white')
            time_label = ui.label('—').classes('text-white text-sm')

    # ── Steuerleiste ──
    # Responsive: auf Mobile vertikal (column), auf >=md horizontal (row)
    with ui.element('div').classes('w-full flex flex-col md:flex-row gap-3 p-4'):
        symbol_input = (
            ui.input('Symbol', value=state['symbol'])
            .classes('flex-grow')
            .bind_value(state, 'symbol')
        )
        load_btn = ui.button('Laden', icon='download').classes('md:w-32')
        refresh_switch = (
            ui.switch('Auto-Refresh (30s)')
            .bind_value(state, 'auto_refresh')
            .classes('md:w-48')
        )

    # ── Status-Banner (für Fehler) ──
    error_banner = ui.element('div').classes('w-full px-4').style('display:none')

    # ── Hauptbereich: Responsive Grid ──
    # 1 Spalte auf Mobile, 2 auf Tablet, 3 auf Desktop
    grid = ui.element('div').classes(
        'w-full grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 p-4'
    )

    # Karten als Slots im Grid – wir füllen sie später
    with grid:
        card_quote = _kpi_card('Quote', 'monitoring')
        card_fundamentals = _kpi_card('Fundamentals', 'analytics')
        card_meta = _kpi_card('Meta', 'info')

    # ── Chart-Bereich (volle Breite) ──
    chart_container = ui.element('div').classes('w-full p-4')
    with chart_container:
        chart_card = ui.card().classes('w-full')
        with chart_card:
            ui.label('Zeitreihe').classes('text-h6')
            chart = ui.echart({
                'xAxis': {'type': 'category', 'data': []},
                'yAxis': {'type': 'value'},
                'series': [{'type': 'line', 'data': [], 'smooth': True}],
                'tooltip': {'trigger': 'axis'},
                'grid': {'left': 40, 'right': 20, 'top': 30, 'bottom': 40},
            }).classes('w-full h-64 md:h-96')

    # ── Tabelle (z.B. für detaillierte Daten) ──
    table_container = ui.element('div').classes('w-full p-4')
    with table_container:
        with ui.card().classes('w-full'):
            ui.label('Detaildaten').classes('text-h6')
            # AG Grid skaliert auch bei vielen Zeilen problemlos
            grid_table = ui.aggrid({
                'columnDefs': [
                    {'headerName': 'Datum', 'field': 'date', 'sortable': True},
                    {'headerName': 'Wert',  'field': 'value', 'sortable': True,
                     'filter': 'agNumberColumnFilter'},
                ],
                'rowData': [],
                'pagination': True,
                'paginationPageSize': 20,
            }).classes('w-full h-96')

    # ── Lade-Logik ──
    async def reload():
        load_btn.disable()
        load_btn.props('loading')
        try:
            data = await load_dashboard(state['symbol'])
            _render_card(card_quote, data.quote)
            _render_card(card_fundamentals, data.fundamentals)
            _render_card(card_meta, data.meta)
            _render_chart(chart, data.timeseries_df)
            _render_table(grid_table, data.timeseries_df)
            _render_errors(error_banner, data.errors)
            time_label.set_text(data.fetched_at.strftime('%H:%M:%S'))
        except Exception as e:
            ui.notify(f'Fehler: {e}', type='negative')
        finally:
            load_btn.props(remove='loading')
            load_btn.enable()

    load_btn.on_click(reload)
    symbol_input.on('keydown.enter', reload)

    # Auto-Refresh via Timer – läuft nur, wenn der Switch an ist
    ui.timer(30.0, lambda: reload() if state['auto_refresh'] else None)

    # Initialer Load
    await reload()


# ─────────────────────────────────────────────────────────────
# Wiederverwendbare UI-Helfer
# ─────────────────────────────────────────────────────────────

def _kpi_card(title: str, icon: str):
    """Erzeugt eine Karte und gibt einen Container zurück, in den später Inhalt kommt."""
    with ui.card().classes('w-full') as card:
        with ui.row().classes('items-center gap-2'):
            ui.icon(icon).classes('text-primary')
            ui.label(title).classes('text-h6')
        content = ui.element('div').classes('w-full')
    card.content = content   # type: ignore[attr-defined]
    return card


def _render_card(card, payload: dict):
    container = card.content
    container.clear()
    with container:
        if not payload:
            ui.label('Keine Daten').classes('text-grey')
            return
        # Schlüssel-Wert-Anzeige, mobile-freundlich
        for k, v in list(payload.items())[:8]:
            with ui.row().classes('w-full justify-between border-b py-1'):
                ui.label(str(k)).classes('text-grey-7 text-sm')
                ui.label(str(v)).classes('font-medium text-sm')


def _render_chart(chart, df: pd.DataFrame):
    if df.empty or 'date' not in df.columns or 'value' not in df.columns:
        return
    chart.options['xAxis']['data'] = df['date'].astype(str).tolist()
    chart.options['series'][0]['data'] = df['value'].tolist()
    chart.update()


def _render_table(grid_table, df: pd.DataFrame):
    if df.empty:
        grid_table.options['rowData'] = []
    else:
        grid_table.options['rowData'] = df.to_dict('records')
    grid_table.update()


def _render_errors(banner, errors: list[str]):
    banner.clear()
    if not errors:
        banner.style('display:none')
        return
    banner.style('display:block')
    with banner:
        with ui.element('div').classes('bg-orange-100 border border-orange-300 rounded p-3'):
            ui.label('Teilweise Probleme beim Laden:').classes('font-bold')
            for e in errors:
                ui.label(f'• {e}').classes('text-sm')


# ─────────────────────────────────────────────────────────────
# 4. APP-START
# ─────────────────────────────────────────────────────────────

if __name__ in {'__main__', '__mp_main__'}:
    ui.run(
        title='Multi-API Dashboard',
        port=8080,
        reload=True,        # Hot-Reload während Entwicklung
        storage_secret='CHANGE_ME_IN_PROD',
        # pwa=True,         # NiceGUI 3.x: pwa-Parameter entfernt, später via manifest.json
        dark=None,          # respektiert Systemeinstellung
        favicon='📊',
    )
