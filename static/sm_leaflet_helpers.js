/* Custom Leaflet helpers for species_in_media.
 *
 * Wird via additional_resources in ui.leaflet() geladen. Da Funktions-
 * Callbacks (pointToLayer, onEachFeature) nicht durch JSON-Serialisierung
 * von Python aus überleben, hängen wir hier zwei Methoden direkt an die
 * L.Map-Prototype an. Python ruft sie via run_map_method(':smXxx', json)
 * auf und liefert die Daten als JSON-Argument.
 */

L.Map.include({
    /**
     * Baut alle Datenebenen neu auf.
     * specs: [{name: "iNaturalist · Biber", style: {...}, geojson: {...}}, ...]
     */
    smRebuildOverlays: function (specs) {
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

        // 2. neue Overlays bauen
        const overlays = {};
        for (const spec of specs) {
            const style = spec.style || {};
            const layer = L.geoJSON(spec.geojson, {
                pointToLayer: function (feature, latlng) {
                    return L.circleMarker(latlng, style);
                },
                onEachFeature: function (feature, lyr) {
                    const p = feature.properties || {};
                    if (p.popup) {
                        lyr.bindPopup(p.popup, { maxWidth: 360, autoPan: true });
                    }
                    if (p.tooltip) {
                        lyr.bindTooltip(p.tooltip);
                    }
                },
            });
            layer.addTo(this);
            overlays[spec.name] = layer;
        }
        this._smOverlays = overlays;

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
