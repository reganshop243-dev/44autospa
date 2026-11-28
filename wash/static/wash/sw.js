/* 44 Auto Spa PWA: cache the public app shell only. Never cache authenticated pages or financial data. */
const CACHE_NAME = '44-auto-spa-static-v3';
const STATIC_ASSETS = [
  '/static/wash/manifest.webmanifest',
  '/static/wash/offline.html',
  '/static/wash/icons/icon-192.png',
  '/static/wash/icons/icon-512.png',
  '/static/wash/images/44-auto-spa-logo.png',
  '/static/wash/images/44-auto-spa-car-logo.png'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(STATIC_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key.startsWith('44-auto-spa-') && key !== CACHE_NAME).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;

  /* HTML pages contain private business records: always request them from the server. */
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).catch(() => caches.match('/static/wash/offline.html'))
    );
    return;
  }

  /* Cache static files only. */
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      caches.match(request).then(cached => {
        const network = fetch(request).then(response => {
          if (response && response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then(cache => cache.put(request, copy));
          }
          return response;
        });
        return cached || network;
      })
    );
  }
});
