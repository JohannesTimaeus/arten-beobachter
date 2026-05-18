# Briefing für Claude Code: Multi-API Dashboard mit NiceGUI

## Kontext
Wir migrieren ein Streamlit-Dashboard zu NiceGUI. Die App lädt Daten parallel
aus mehreren externen APIs und soll auf Desktop und Mobile eine sehr gute
User Experience bieten.

## Wichtig vor dem Start
**Hole dir die aktuelle NiceGUI-Dokumentation** (https://nicegui.io/documentation)
und prüfe insbesondere:
- aktuelle Signatur von `ui.aggrid` / `ui.echart` / `ui.plotly`
- `app.storage.tab` vs `app.storage.user` vs `app.storage.client`
- aktuelle Best Practices für `@ui.page` und async

## Architektur-Vorgaben (NICHT abweichen ohne Rückfrage)

1. **Drei-Schichten-Trennung:**
   - `api/` – nur HTTP-Calls, eine Funktion pro Endpoint
   - `services/` – orchestriert mehrere APIs, transformiert Daten
   - `ui/` – nur Layout und Bindings, keine Datenlogik

2. **Async-first.** Alle externen Calls über `httpx.AsyncClient` und
   `asyncio.gather(..., return_exceptions=True)`. Niemals `requests` oder
   synchrone Calls in UI-Handlern.

3. **Geteilter HTTP-Client** mit Connection-Pooling, geöffnet in
   `@app.on_startup`, geschlossen in `@app.on_shutdown`.

4. **Caching** über `cachetools.TTLCache` pro API-Quelle, TTL passend zur
   Datenvolatilität. Kein globaler "Alles-Cache".

5. **Responsive Layout** ausschließlich via Tailwind-Klassen
   (`flex flex-col md:flex-row`, `grid-cols-1 md:grid-cols-2 xl:grid-cols-3`).
   Keine festen Pixel-Breiten, keine Media-Queries in eigenem CSS.

6. **Granulare Updates.** UI-Komponenten werden gezielt mit `.set_text()`,
   `.update()`, `.options[...] = ...` aktualisiert. Niemals die ganze Seite neu
   bauen.

7. **PWA aktiviert** (`ui.run(pwa=True)`) für installierbare Mobile-Experience.

8. **Fehlertoleranz.** Wenn eine von drei APIs ausfällt, sollen die anderen
   trotzdem angezeigt werden. Fehler werden in einem Banner zusammengefasst,
   nicht über `ui.notify`-Spam.

## Was die App können soll (MVP)
- Symbol/Parameter über Eingabefeld wählen
- Auf "Laden"-Klick: Daten aus 3 APIs parallel holen
- Drei KPI-Karten anzeigen (eine pro API)
- Eine Zeitreihe als ECharts-Linienchart darstellen
- Detaildaten in AG-Grid-Tabelle (Pagination, Sortierung, Filter)
- Optional: Auto-Refresh alle 30 Sekunden
- Loading-State auf dem Button während Calls
- Letzter Aktualisierungs-Zeitpunkt im Header

## Was später kommt (nicht im MVP)
- Authentifizierung
- Persistenz in Datenbank
- Mehrere Tabs / Routing
- Export (CSV/Excel)

## Code-Stil
- Type-Hints überall (`from __future__ import annotations` oben)
- Dataclasses für strukturierte Daten zwischen Service- und UI-Layer
- Keine globalen Variablen außer Client und Caches
- Funktionen klein und benannt nach was sie tun

## Erste Aufgabe
Schau dir `app.py` an, das ist das funktionierende Grundgerüst.
Splitte es in die Struktur:
```
app.py              # nur ui.run() und Imports
api/clients.py      # http_client + fetch_*-Funktionen
services/dashboard.py
ui/pages.py
ui/components.py
```
und ersetze die Beispiel-Endpoints durch die echten APIs, die ich dir nenne.
Frag nach, wenn etwas an den Endpoints unklar ist.
