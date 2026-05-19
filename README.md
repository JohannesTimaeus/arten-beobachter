---
title: Arten-Beobachter
emoji: 🦫
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: Europäische Wildtierarten in Medien und Citizen Science
---

# Arten-Beobachter

Wo werden europäische Wildtierarten beobachtet und in den Medien erwähnt?

Diese App kombiniert **Fundortdaten** aus iNaturalist und GBIF mit **Medien-
und Social-Media-Posts** aus The Guardian, Bluesky, Mastodon, NGO-Feeds und
deutschsprachigen Kommunal-/Behördenmeldungen. Sechs Arten stehen zur Auswahl:

- 🦫 Europäischer Biber (*Castor fiber*)
- 🪿 Kanadagans (*Branta canadensis*)
- 🐱 Eurasischer Luchs (*Lynx lynx*)
- 🐆 Iberischer Luchs (*Lynx pardinus*)
- 🐺 Wolf (*Canis lupus*)
- 🐝 Asiatische Hornisse (*Vespa velutina*)

Pro Auswahl werden alle Datenquellen parallel via async httpx abgefragt,
geokodiert (Nominatim + Sprach-Centroid-Fallback) und auf einer Leaflet-Karte
visualisiert. Zusätzliche Tabs zeigen Zeitverlauf, Liste und Länder.

## Stack

- **Frontend & Backend:** [NiceGUI](https://nicegui.io) (Python + Vue + Quasar)
- **HTTP:** `httpx.AsyncClient` mit HTTP/2 und Connection-Pooling
- **Cache:** Parquet-Dateien für Wiederholungsabfragen
- **Karten:** Leaflet via `ui.leaflet` mit Natural-Earth-Ländergrenzen

## PWA

Die App ist als Progressive Web App ausgeliefert. Im Mobilbrowser unter
„Zum Startbildschirm hinzufügen" als App-Symbol verfügbar.

## Lokal starten

```bash
pip install -r requirements.txt
python app_nicegui.py
```

Lauscht auf Port 7860 (HuggingFace Spaces) bzw. 8088 (lokal).

## Secrets (HuggingFace-Space-Settings)

- `GUARDIAN_API_KEY` — [Open Platform](https://open-platform.theguardian.com/access/)
- `BLUESKY_HANDLE` und `BLUESKY_APP_PASSWORD` — Bluesky App-Passwort

Ohne diese Secrets sind die jeweiligen Quellen automatisch deaktiviert.

## Streamlit-Vorgänger

Die ursprüngliche Streamlit-Variante läuft weiterhin unter
[Sueamit/species-noticias](https://huggingface.co/spaces/Sueamit/species-noticias).
