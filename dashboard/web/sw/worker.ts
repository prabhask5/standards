// The service worker: the app opens from what this browser keeps of it, with a signal or not, and notifications arrive
// while nothing of it is open. What it shows of the owner's repositories is not kept here but by the page (src/kept.ts).
// The app and its demo have one each, with files of their own.

declare const self: ServiceWorkerGlobalScope;
export {};
/** Every file of the interface (vite.config.ts). `demo`: only the demo's; `rare`: fetched when it is needed. */
declare const FILES: [path: string, of: "all" | "demo" | "rare"][];
/** Which version of the dashboard this is: the program writes it in as it hands the file out (../../api.go). */
const VERSION = "__VERSION__";

const HOME = new URL(self.registration.scope).pathname.replace(/\/$/, "");
const PAGE = HOME || "/";
const OURS = `standards${HOME}-app-`;
const MINE = OURS + VERSION;
/** What the server answers itself, and what may stand in front of it. */
const NOT_OURS = HOME ? /^\/demo\/api\// : /^\/(api|hooks|health|setup|cdn-cgi|demo|get)(\/|$)/;

/** As it is on the server, and never a sign-in page that a request was sent on to. */
async function get(path: string): Promise<Response> {
  const r = await fetch(path, { cache: "no-cache", redirect: "error" });
  if (!r.ok) throw new Error(`${path} answered ${r.status}`);
  return r;
}

self.addEventListener("install", (e) => {
  e.waitUntil(
    (async () => {
      const cache = await caches.open(MINE);
      await Promise.all(
        FILES.filter(([, of]) => of === "all" || (HOME && of === "demo")).map(async ([file]) => {
          const path = `${HOME}/${file}`;
          // (a file of a build has its content in its name: the version before may have it already)
          const had = file.startsWith("assets/") ? await caches.match(path) : undefined;
          await cache.put(path, had ?? (await get(path)));
        }),
      );
      const page = await get(PAGE);
      if (!(await page.clone().text()).includes(`content="${VERSION}"`)) throw new Error("the page is of another version by now");
      await cache.put(PAGE, page);
    })(),
  );
});

// One that takes the place of another waits until the page says so, or until none is open: a page that is open goes on
// with the files it came with.
self.addEventListener("message", (e) => {
  if ((e.data as { take?: boolean } | null)?.take) void self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    (async () => {
      for (const name of await caches.keys()) if (name.startsWith(OURS) && name !== MINE) await caches.delete(name);
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (e) => {
  const at = new URL(e.request.url);
  if (e.request.method !== "GET" || at.origin !== self.location.origin || NOT_OURS.test(at.pathname)) return;
  if (e.request.mode === "navigate") {
    if (!at.searchParams.has("fresh")) e.respondWith(kept(PAGE, e.request));
  } else e.respondWith(kept(at.pathname, e.request));
});

async function kept(path: string, request: Request): Promise<Response> {
  const cache = await caches.open(MINE);
  const had = await cache.match(path);
  if (had) return had;
  const r = await fetch(request);
  if (r.ok && !r.redirected && path.startsWith(`${HOME}/assets/`)) await cache.put(path, r.clone());
  return r;
}

// ---- notifications (../../push.go) ------------------------------------------------------------------------

interface Pushed {
  title: string;
  text: string;
  link: string;
  go?: { name: string; url: string };
  url?: string;
  tag?: string;
  silent?: boolean;
  badge: number;
}
const show = (n: Pushed) =>
  self.registration.showNotification(n.title, {
    body: n.text,
    ...(n.tag ? { tag: n.tag, renotify: !n.silent } : {}),
    silent: !!n.silent,
    icon: "/icons/any-192.png",
    badge: "/badge.png",
    data: n,
    actions: [
      { action: n.go ? "go" : "open", title: n.go?.name ?? "Open" },
      ...(n.url ? [{ action: "github", title: "On GitHub" }] : n.go ? [{ action: "open", title: "See it" }] : []),
    ],
  } as NotificationOptions);

self.addEventListener("push", (e) => {
  const n = e.data?.json() as Pushed | undefined;
  if (!n) return;
  // (the number is how many things need the owner now, not how many notifications there are)
  const mark = n.badge ? self.navigator.setAppBadge?.(n.badge) : self.navigator.clearAppBadge?.();
  e.waitUntil(Promise.all([show(n), mark?.catch(() => undefined)]));
});

// Nothing is asked of the server before the page is open: a sign-in in front of it may have run out.
self.addEventListener("notificationclick", (e) => {
  const n = e.notification.data as Pushed;
  e.notification.close();
  e.waitUntil(
    (async () => {
      const out = e.action === "github" ? n.url : e.action !== "open" ? n.go?.url : undefined;
      if (out) return void (await self.clients.openWindow(out));
      const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      const app = open.find((c) => !NOT_OURS.test(new URL(c.url).pathname)); // (one that shows the demo stays as it is)
      if (!app) return void (await self.clients.openWindow(n.link));
      await app.focus().catch(() => undefined);
      app.postMessage({ go: n.link });
    })(),
  );
});

// The browser gave itself another address.
self.addEventListener("pushsubscriptionchange", (event) => {
  const e = event as ExtendableEvent & { oldSubscription?: PushSubscription; newSubscription?: PushSubscription };
  e.waitUntil(
    (async () => {
      const now = e.newSubscription ?? (await self.registration.pushManager.subscribe(e.oldSubscription?.options));
      await fetch("/api/v1/push", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(now) });
    })(),
  );
});
