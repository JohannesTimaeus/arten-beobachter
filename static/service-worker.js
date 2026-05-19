/* Minimaler Service-Worker für PWA-Installierbarkeit.
 *
 * Wir machen hier bewusst kein aggressives Caching, weil die App immer
 * frische Daten von externen APIs braucht. Der Service-Worker liefert
 * nur den Mindeststandard, damit Chrome/Edge/Firefox den
 * „App installieren"-Hinweis anbieten: er installiert sich, übernimmt
 * sofort, und stellt einen einfachen Offline-Fallback bereit.
 */

const CACHE_NAME = 'arten-beobachter-v1';
const OFFLINE_PAGE = '/';

self.addEventListener('install', (event) => {
    self.skipWaiting();
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) =>
            cache.addAll([
                '/static/icons/icon-192.png',
                '/static/icons/icon-512.png',
            ]).catch(() => null)
        )
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(
                keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
            )
        ).then(() => self.clients.claim())
    );
});

// Network-first für Navigation-Requests; Fallback auf Cache nur, wenn offline.
self.addEventListener('fetch', (event) => {
    const req = event.request;
    if (req.mode === 'navigate') {
        event.respondWith(
            fetch(req).catch(() =>
                caches.open(CACHE_NAME).then((cache) => cache.match(OFFLINE_PAGE))
            )
        );
    }
});
