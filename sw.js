// Service worker: offline app shell + asset caching. Bump CACHE on releases
// that change cached static assets.
const CACHE = "pf-v50";
// The read-aloud voice (tts/py, asked for by content hash) and the Pyodide runtime (versioned URLs) are large and
// never change under the same URL: they live in a cache of their own that a new release does not empty.
const VOICE_CACHE = "pf-voice-v1";
// The OCR models (ocr/, also by content hash) and onnxruntime-web live there too.
const isVoice = url => (url.origin === location.origin && (url.pathname.startsWith("/tts/py/") || url.pathname.startsWith("/ocr/")) && url.searchParams.has("h"))
  || url.href.startsWith("https://cdn.jsdelivr.net/pyodide/") || url.href.startsWith("https://cdn.jsdelivr.net/npm/onnxruntime-web@");
const SHELL = [
  "/",
  "/manifest.webmanifest",
  "/icon-192.png",
  "/icon-512.png",
  "/apple-touch-icon.png",
  "/date.wasm",
  "/wasm_exec.js",
  "/library.js",
  "/workspace.js",
  "/virastar.js",
  "/reader.js",
  "/library.css",
  "/admin.js",
  "/admin.css",
  "/find.js",
  "/log.js",
  "/log.css",
  "/htmlview.js",
  "/htmlview.css",
  "/tts.js",
  "/tts.css",
  "/tts-worker.js",
  "/ocr.js",
  "/ocr.css",
  "/ocr-worker.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== VOICE_CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);

  // API calls always hit the network (never serve a stale share).
  if (url.origin === location.origin && url.pathname.startsWith("/api/")) return;

  // Navigations: network-first, fall back to the cached shell when offline.
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => caches.match("/")));
    return;
  }

  // The voice: from the cache once it is there, else fetched once and kept.
  if (isVoice(url)) {
    event.respondWith(
      caches.open(VOICE_CACHE).then((c) => c.match(req).then((cached) => cached || fetch(req).then((res) => {
        if (res && res.ok) c.put(req, res.clone());
        return res;
      })))
    );
    return;
  }

  // Everything else (static assets + CDN libs): stale-while-revalidate.
  event.respondWith(
    caches.match(req).then((cached) => {
      const network = fetch(req)
        .then((res) => {
          if (res && (res.ok || res.type === "opaque")) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});
