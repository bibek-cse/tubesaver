// Network first, with the last good copy of the page as a fallback.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const copy = r.clone(); e.waitUntil(caches.open('page').then(c => c.put('./', copy))); }
    return r;
  }).catch(() => caches.match('./').then(r => r || Response.error())));
});
