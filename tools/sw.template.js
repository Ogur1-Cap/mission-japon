// Mission Japon service worker: works offline, updates on next launch.
const CACHE = "mission-japon-__VERSION__";
const CORE = ["./", "index.html", "guide.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png", "icons/apple-touch-icon.png"];
// voix enregistrée (audio/*.mp3) : gardée d'une version à l'autre tant que les fichiers ne changent pas
const AUDIO_CACHE = "mission-japon-audio-__AUDIO_V__";
const AUDIO = __AUDIO__;
const audioFill = () => caches.open(AUDIO_CACHE).then(c => Promise.all(AUDIO.map(u => c.match(u).then(hit => hit || c.add(u).catch(() => {})))));
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(audioFill)); self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("mission-japon-") && k !== CACHE && k !== AUDIO_CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  const req = e.request; if (req.method !== "GET") return;
  const url = new URL(req.url);
  const sameOrigin = url.origin === location.origin;
  const fonts = /fonts\.(googleapis|gstatic)\.com$/.test(url.hostname) || (url.hostname === "www.gstatic.com" && url.pathname.startsWith("/firebasejs/"));
  if (!sameOrigin && !fonts) return;
  if (sameOrigin && (req.mode === "navigate" || url.pathname.endsWith("/") || url.pathname.endsWith("index.html"))) {
    // network first for the page, so a new version is picked up; cache as fallback offline
    e.respondWith(fetch(req).then(r => { const copy = r.clone(); caches.open(CACHE).then(c => c.put(req, copy)); return r; }).catch(() => caches.match(req).then(r => r || caches.match("index.html"))));
    return;
  }
  const store = sameOrigin && url.pathname.includes("/audio/") ? AUDIO_CACHE : CACHE;
  e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(r => { if (r.ok || r.type === "opaque") { const copy = r.clone(); caches.open(store).then(c => c.put(req, copy)); } return r; })));
});
