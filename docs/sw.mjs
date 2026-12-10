const scope = new URL(self.registration.scope);
const prefix = 'acnl-translation-app:' + scope.pathname + ':';
const cacheKey = prefix + '3';
const paths = ['', 'index.html', 'api.html', 'assets/style.css', 'assets/app.mjs', 'assets/worker.mjs', 'assets/client.mjs', 'assets/hybrid.mjs'];
const shell = new Set(paths.map(path => new URL(path, scope).href));

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheKey).then(cache => cache.addAll([...shell])).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith(prefix) && key !== cacheKey)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});

self.addEventListener('fetch', event => {
  const { request } = event;
  if (request.method !== 'GET' || !shell.has(request.url)) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheKey);
    try {
      const response = await fetch(request);
      if (!response.ok) throw new Error('Application files are unavailable');
      await cache.put(request, response.clone()).catch(() => {});
      return response;
    } catch {
      return await cache.match(request) ?? Response.error();
    }
  })());
});
