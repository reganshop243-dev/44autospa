const CACHE='44-auto-spa-customer-v1';
const SHELL=['/customer/install/','/static/wash/icons/icon-192.png','/static/wash/icons/icon-512.png'];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{const r=e.request,u=new URL(r.url);if(r.method!=='GET'||u.origin!==location.origin)return;if(u.pathname.startsWith('/customer/') && u.pathname!='/customer/status.json'){e.respondWith(fetch(r).catch(()=>caches.match('/customer/install/')));}});
