// Keeps the page for when there is no signal, and shows what it is told.
const KEPT = "get-1";
const FILES = [
  "get.js",
  "scene.js",
  "code.js",
  "get.css",
  "overpass.woff2",
  "icon.png",
].map((f) => `/get/${f}`);
const plain = (url) => new URL(url).origin + new URL(url).pathname;

self.addEventListener("install", (e) =>
  e.waitUntil(
    caches
      .open(KEPT)
      .then((c) => c.addAll(FILES))
      .then(() => self.skipWaiting()),
  ),
);
self.addEventListener("activate", (e) =>
  e.waitUntil(
    caches
      .keys()
      .then((all) =>
        Promise.all(
          all
            .filter((k) => k.startsWith("get-") && k !== KEPT)
            .map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  ),
);
self.addEventListener("fetch", (e) => {
  const at = new URL(e.request.url);
  if (
    e.request.method !== "GET" ||
    at.origin !== location.origin ||
    /\/(state|app\.webmanifest)$/.test(at.pathname)
  )
    return;
  // The newest where there is a signal, and what was here last where there is none.
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        if (r.ok) {
          const copy = r.clone();
          e.waitUntil(
            caches.open(KEPT).then((c) => c.put(plain(e.request.url), copy)),
          );
        }
        return r;
      })
      .catch(() =>
        caches.match(plain(e.request.url)).then((r) => r ?? Response.error()),
      ),
  );
});
self.addEventListener("push", (e) => {
  const x = e.data?.json() ?? {};
  e.waitUntil(
    self.registration.showNotification(x.title ?? "Apps", {
      body: x.text ?? "",
      icon: "/get/icon.png",
      tag: x.tag,
      data: { link: x.link },
    }),
  );
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const to = e.notification.data?.link ?? "";
  if (!to.startsWith("/get/")) return;
  e.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((all) => {
        const open = all.find((c) => new URL(c.url).pathname === to);
        return open ? open.focus() : self.clients.openWindow(to);
      }),
  );
});
