/* Custom Leaflet helpers for species_in_media.
 *
 * Wird via additional_resources in ui.leaflet() geladen. Da Funktions-
 * Callbacks (pointToLayer, onEachFeature) nicht durch JSON-Serialisierung
 * von Python aus überleben, hängen wir hier zwei Methoden direkt an die
 * L.Map-Prototype an. Python ruft sie via run_map_method(':smXxx', json)
 * auf und liefert die Daten als JSON-Argument.
 */

/**
 * Popup-HTML aus minimalen Properties bauen.
 * Wird nur ON DEMAND aufgerufen, wenn der User auf einen Marker klickt.
 * Server schickt nur die rohen Felder mit (~150 Bytes statt 600 Bytes
 * HTML pro Record).
 */
function smEscape(s) {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(/>/g, '&gt;').replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}
const SM_SOURCE_LABELS = {
    inat:     'iNaturalist 🔬',
    gbif:     'GBIF 🌍',
    bluesky:  'Bluesky 🦋',
    mastodon: 'Mastodon 🐘',
    guardian: 'The Guardian 📰',
    rss:      'NGO-Feeds 📡',
    kommunen: 'Kommunen 🏛️',
};

function smBuildPopup(p) {
    const title = smEscape(p.t || '').slice(0, 100);
    const url   = smEscape(p.u || '');
    const titleHtml = url
        ? `<a href="${url}" target="_blank" rel="noopener" style="color:#1a4a8a;text-decoration:none"><b>${title}</b></a>`
        : `<b>${title}</b>`;
    const dsLabel = SM_SOURCE_LABELS[p.ds] || smEscape(p.ds || '');
    const source  = smEscape(p.s || '');
    const date    = smEscape(p.d || '');
    const loc     = smEscape(p.l || '');
    const desc    = smEscape(p.x || '');
    const photo   = smEscape(p.p || '');

    const locRow  = loc  ? `<tr><td><b>Ort</b></td><td>${loc}</td></tr>` : '';
    const descRow = desc ? `<tr><td colspan="2" style="padding-top:4px;color:#555">${desc}</td></tr>` : '';
    const photoHtml = photo
        ? `<img src="${photo}" style="width:100%;max-width:300px;border-radius:4px;margin-top:6px" onerror="this.style.display='none'"/>`
        : '';
    return (
        `<div style="font-size:12px;max-width:320px">${titleHtml}` +
        `<table style="margin-top:5px;width:100%">` +
        `<tr><td><b>Quelle</b></td><td>${dsLabel} · ${source}</td></tr>` +
        `<tr><td><b>Datum</b></td><td>${date}</td></tr>` +
        `${locRow}${descRow}</table>${photoHtml}</div>`
    );
}

L.Map.include({
    /**
     * Baut alle Datenebenen neu auf.
     * payload: { mode: "cluster" | "canvas",
     *            layers: [{name, style, geojson}, ...] }
     *
     * - cluster: jeder Layer wird in einen L.markerClusterGroup gepackt,
     *   chunkedLoading verteilt das Einsortieren über viele Frames.
     *   Beste Performance + Übersicht bei sehr großen Datensätzen.
     * - canvas: jeder Layer rendert auf ein gemeinsames <canvas>-Element
     *   statt SVG. Punkte bleiben einzeln (kein Aggregat), Tooltips
     *   funktionieren nicht (Leaflet-Canvas-Limit), Popups schon.
     */
    smRebuildOverlays: function (payload) {
        // 1. alte Overlays + Control entfernen
        if (this._smOverlays) {
            for (const layer of Object.values(this._smOverlays)) {
                this.removeLayer(layer);
            }
        }
        if (this._smLayerControl) {
            this.removeControl(this._smLayerControl);
            this._smLayerControl = null;
        }
        // Geteilter Canvas-Renderer — wird nur im canvas-Mode genutzt,
        // aber einmal erzeugt und für alle Layer geteilt.
        if (!this._smCanvasRenderer) {
            this._smCanvasRenderer = L.canvas({ padding: 0.5 });
        }

        // Backward-Compat: ältere Aufrufer übergeben ein Array statt Payload-Objekt.
        let mode = 'cluster';
        let specs = [];
        if (Array.isArray(payload)) {
            specs = payload;
        } else if (payload && typeof payload === 'object') {
            mode = payload.mode || 'cluster';
            specs = payload.layers || [];
        }

        const hasCluster = typeof L.markerClusterGroup === 'function';
        const useCanvas = mode === 'canvas';
        const useCluster = mode === 'cluster' && hasCluster;
        const canvasRenderer = this._smCanvasRenderer;

        // Marker als flaches Array bauen — markerClusterGroup.addLayers([])
        // unterstützt chunkedLoading nur für Arrays, nicht für eine
        // einzelne LayerGroup. So lädt der Browser den Cluster wirklich
        // nicht-blockierend auf.
        function buildMarkers(spec) {
            const style = spec.style || {};
            const markerOpts = useCanvas
                ? Object.assign({ renderer: canvasRenderer }, style)
                : style;
            const features = (spec.geojson && spec.geojson.features) || [];
            const out = [];
            for (let i = 0; i < features.length; i++) {
                const f = features[i];
                if (!f.geometry || !f.geometry.coordinates) continue;
                const c = f.geometry.coordinates;
                const m = L.circleMarker([c[1], c[0]], markerOpts);
                const p = f.properties || {};
                // Lazy-Popup: HTML erst beim Klick bauen.
                m.bindPopup(
                    function () { return smBuildPopup(p); },
                    { maxWidth: 360, autoPan: true }
                );
                if (p.t && !useCanvas) {
                    m.bindTooltip(String(p.t).slice(0, 80));
                }
                out.push(m);
            }
            return out;
        }

        const overlays = {};
        let totalMarkers = 0;
        for (const spec of specs) {
            const markers = buildMarkers(spec);
            totalMarkers += markers.length;
            let layer;
            if (useCluster) {
                layer = L.markerClusterGroup({
                    chunkedLoading: true,
                    chunkInterval: 100,
                    chunkDelay: 30,
                    showCoverageOnHover: false,
                    spiderfyOnMaxZoom: true,
                    disableClusteringAtZoom: 12,
                    maxClusterRadius: 60,
                });
                layer.addLayers(markers);
            } else {
                if (mode === 'cluster' && !hasCluster) {
                    console.warn('Leaflet.markercluster not loaded; rendering plain layer');
                }
                layer = L.layerGroup(markers);
            }
            layer.addTo(this);
            overlays[spec.name] = layer;
        }
        this._smOverlays = overlays;
        console.log('[sm] rebuilt overlays:', specs.length, 'layers,',
                    totalMarkers, 'markers, mode=', mode);

        // 3. Layer-Control rechts oben
        if (Object.keys(overlays).length > 0) {
            this._smLayerControl = L.control
                .layers(null, overlays, { collapsed: false, position: 'topright' })
                .addTo(this);
        }
    },

    /**
     * Ländergrenzen einmalig setzen.
     */
    smSetBoundaries: function (geojson) {
        if (this._smBoundaryLayer) {
            this.removeLayer(this._smBoundaryLayer);
        }
        this._smBoundaryLayer = L.geoJSON(geojson, {
            style: { color: '#555', weight: 0.8, fill: false, opacity: 0.7 },
            interactive: false,
        }).addTo(this);
    },

    /**
     * Vollbild-Button (Leaflet-Control links oben unter +/-).
     * Idempotent: zweiter Aufruf macht nichts.
     */
    smAddFullscreenControl: function () {
        if (this._smFullscreenControl) return;
        const map = this;
        const ctrl = L.control({ position: 'topleft' });
        ctrl.onAdd = function () {
            const container = L.DomUtil.create(
                'div',
                'leaflet-bar leaflet-control sm-fullscreen-ctrl'
            );
            const btn = L.DomUtil.create('a', '', container);
            btn.href = '#';
            btn.title = 'Vollbild';
            btn.innerHTML = '⛶';
            btn.style.cssText =
                'font-size:18px;line-height:26px;text-align:center;' +
                'width:30px;height:30px;display:block;color:#333;' +
                'text-decoration:none;font-weight:bold';
            L.DomEvent.disableClickPropagation(container);
            L.DomEvent.on(btn, 'click', function (e) {
                L.DomEvent.preventDefault(e);
                const el = map.getContainer();
                if (!document.fullscreenElement) {
                    el.requestFullscreen()
                        .then(() => {
                            btn.innerHTML = '✕';
                            btn.title = 'Vollbild beenden';
                        })
                        .catch((err) => console.warn('fullscreen failed', err));
                } else {
                    document.exitFullscreen();
                }
            });
            document.addEventListener('fullscreenchange', function () {
                if (!document.fullscreenElement) {
                    btn.innerHTML = '⛶';
                    btn.title = 'Vollbild';
                }
                setTimeout(() => map.invalidateSize(), 200);
            });
            return container;
        };
        ctrl.addTo(this);
        this._smFullscreenControl = ctrl;
    },
});
