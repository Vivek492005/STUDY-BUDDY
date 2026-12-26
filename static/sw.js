/* STUDY-BUDDY service worker (UX-04).
 *
 * Served from /sw.js (the `service_worker` route in unified_app.py) and
 * registered with scope "/", so it controls every page. Until Dec 2026 it
 * was registered from /static/sw.js, which capped its scope at /static/:
 * it never controlled a page, so neither its cache nor its offline study
 * pages ever took effect.
 *
 * What it does, by request type:
 *  - /static/ URLs with ?v=<content hash> (every url_for('static') URL; see
 *    _version_static_urls): cache-first. The hash changes whenever the file
 *    does, so a cached copy is never stale. Storing a new version of a file
 *    deletes the older ones.
 *  - Other /static/ URLs (fonts referenced from CSS, manifest icons):
 *    stale-while-revalidate, so they work offline and refresh in the
 *    background.
 *  - Study pages (quizzes, flashcards) opened as full pages: network-first.
 *    The saved copy is used only when the network fails (offline revision).
 *    These pages belong to the signed-in user, so this cache is wiped on
 *    every request to login, logout or register (shared lab computers).
 *  - Everything else (other pages, /api/, POSTs, other sites): untouched,
 *    the browser handles it exactly as without a service worker.
 *
 * Only plain successful same-origin responses are stored: no redirects
 * (e.g. to /login), no errors, nothing marked no-store.
 */
const STATIC_CACHE = "sb-static-v3";
const PAGES_CACHE = "sb-pages-v1";
const OUR_CACHE = /^(studybuddy-|sb-)/; // v1/v2 used "studybuddy-static-vN"

// Real route prefixes (studybuddy/learn_routes.py, studybuddy/research_routes.py).
// tests/test_service_worker.py checks that each still matches a route.
const STUDY_PAGES = [/^\/learn\/quizzes(\/|$)/, /^\/research\/flashcards(\/|$)/];
const AUTH_PAGES = /^\/(login|logout|register)(\/|$)|^\/auth\/google\//;

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => OUR_CACHE.test(k) && k !== STATIC_CACHE && k !== PAGES_CACHE)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

function isStorable(res) {
  return (
    res &&
    res.ok &&
    res.type === "basic" &&
    !res.redirected &&
    !/no-store/i.test(res.headers.get("Cache-Control") || "")
  );
}

async function storeVersioned(request, res) {
  const cache = await caches.open(STATIC_CACHE);
  const path = new URL(request.url).pathname;
  const stale = (await cache.keys()).filter((k) => new URL(k.url).pathname === path);
  await Promise.all(stale.map((k) => cache.delete(k)));
  await cache.put(request, res);
}

async function cacheFirst(event) {
  const hit = await caches.match(event.request, { cacheName: STATIC_CACHE });
  if (hit) return hit;
  const res = await fetch(event.request);
  if (isStorable(res)) event.waitUntil(storeVersioned(event.request, res.clone()));
  return res;
}

async function staleWhileRevalidate(event) {
  const cache = await caches.open(STATIC_CACHE);
  const hit = await cache.match(event.request);
  const refresh = fetch(event.request).then((res) => {
    if (isStorable(res)) return cache.put(event.request, res.clone()).then(() => res);
    return res;
  });
  if (hit) {
    event.waitUntil(refresh.catch(() => {}));
    return hit;
  }
  return refresh;
}

async function networkFirstPage(event) {
  try {
    const res = await fetch(event.request);
    if (isStorable(res)) {
      const copy = res.clone();
      event.waitUntil(caches.open(PAGES_CACHE).then((c) => c.put(event.request, copy)));
    }
    return res;
  } catch (err) {
    const hit = await caches.match(event.request, { cacheName: PAGES_CACHE });
    if (hit) return hit;
    throw err; // nothing saved: let the browser show its offline page
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return; // never touch third parties

  if (AUTH_PAGES.test(url.pathname)) {
    // Signing in, out or up: drop the previous user's saved study pages.
    // No respondWith: the request itself goes to the network untouched.
    event.waitUntil(caches.delete(PAGES_CACHE));
    return;
  }
  if (request.method !== "GET" || request.headers.has("range")) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(url.searchParams.has("v") ? cacheFirst(event) : staleWhileRevalidate(event));
    return;
  }
  if (request.mode === "navigate" && STUDY_PAGES.some((re) => re.test(url.pathname))) {
    event.respondWith(networkFirstPage(event));
  }
});
