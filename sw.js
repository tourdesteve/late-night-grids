// Late Night Grids offline support: the app and the latest listings stay on the
// phone, so the grid still opens when cell service on Frenchmen gives out.
const CACHE = "lng-v9";
const CORE = ["./", "index.html", "shows.json", "manifest.webmanifest", "icons/icon-192.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  // the owner's stats page and the counter are never kept: a saved page would replace the offline app
  if (url.origin === location.origin && /^\/(stats|api)(\/|$)/.test(url.pathname)) return;
  const fonts = /fonts\.(googleapis|gstatic)\.com$/.test(url.hostname);
  if (url.origin !== location.origin && !fonts) return;
  if (fonts) {
    // fonts: cache first, refresh in the background
    e.respondWith(caches.open(CACHE).then(async c => {
      const hit = await c.match(req);
      const net = fetch(req).then(r => { if (r.ok || r.type === "opaque") c.put(req, r.clone()); return r; }).catch(() => hit);
      return hit || net;
    }));
    return;
  }
  // the page and listings: network first so updates show up, cache when offline
  const key = req.mode === "navigate" ? "index.html" : url.pathname.endsWith("/") ? "./" : req;
  e.respondWith(fetch(req).then(r => {
    if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(req.mode === "navigate" ? "index.html" : new Request(url.pathname), copy)); }
    return r;
  }).catch(async () => (await caches.match(key, { ignoreSearch: true })) || (await caches.match(new Request(url.pathname), { ignoreSearch: true })) || caches.match("index.html")));
});
