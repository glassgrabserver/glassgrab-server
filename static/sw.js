// يجعل التطبيق قابلاً للتثبيت ويفتح الواجهة حتى لو السيرفر نايم
const VERSION = "v3-20261226";
const CACHE = "app-shell-" + VERSION;
const SHELL = ["/", "/style.css", "/app.js", "/manifest.webmanifest"];

self.addEventListener("install", e => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).catch(() => {}));
});

self.addEventListener("activate", e => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/")) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok && SHELL.includes(u.pathname)) {
      const copy = r.clone();
      caches.open(CACHE).then(c => c.put(u.pathname, copy)).catch(() => {});
    }
    return r;
  }).catch(() => caches.match(u.pathname)));
});
