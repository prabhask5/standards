// The page's side of the service worker (../sw/worker.ts).
import { BASE } from "./mode";

const has = () => "serviceWorker" in navigator && window.isSecureContext;
let touched = false; // somebody has done something on the page
let mine: Promise<ServiceWorkerRegistration | undefined> | undefined;

/** Keeps the app in this browser, and goes where a notification that is tapped leads. */
export function startWorker(go: (to: string) => void): void {
  if (!has() || import.meta.env.DEV) return;
  navigator.serviceWorker.addEventListener("message", (m) => {
    const to = (m.data as { go?: string } | null)?.go;
    if (to) go(to);
  });
  for (const how of ["pointerdown", "keydown"]) window.addEventListener(how, () => (touched = true), { once: true, capture: true });
  // (after the page is there: it fetches what the page is fetching)
  const begin = () => {
    mine = navigator.serviceWorker.register(`${BASE}/sw.js`, { scope: BASE || "/" }).catch(() => undefined);
    if (BASE) void mine.then((r) => r && newest(r));
  };
  if (document.readyState === "complete") void begin();
  else window.addEventListener("load", () => void begin(), { once: true });
}

/** The demo is looked at to see how it is now, and nothing in it can be lost: a new version is loaded as soon as it is
 *  here, for as long as nobody has touched the page. After that it comes the next time. */
function newest(r: ServiceWorkerRegistration): void {
  if (!navigator.serviceWorker.controller) return; // (the first one that is kept is the one on the page)
  const take = () => {
    if (touched || !r.waiting) return;
    navigator.serviceWorker.addEventListener("controllerchange", () => location.reload(), { once: true });
    r.waiting.postMessage({ take: true });
  };
  const watch = (w: ServiceWorker | null) => w?.addEventListener("statechange", take);
  watch(r.installing);
  r.addEventListener("updatefound", () => watch(r.installing));
  take();
}

export const registration = async () => (has() ? ((await mine) ?? (await navigator.serviceWorker.getRegistration())) : undefined);

const wait = (ms: number) => new Promise<void>((done) => window.setTimeout(done, ms));

/** Loads the newest version. Its files are fetched first, so that the page is not empty meanwhile. Where they cannot be
 *  had (a sign-in in front of the dashboard has run out), the page is loaded past the worker, through that sign-in. */
async function renew(): Promise<void> {
  const now = await registration();
  const next = await Promise.race([
    (async () => {
      if (!now) return undefined;
      if (!now.waiting && !now.installing) await now.update();
      const w = now.waiting ?? now.installing;
      if (w && w.state !== "installed")
        await new Promise<void>((done) => w.addEventListener("statechange", () => /installed|redundant/.test(w.state) && done()));
      return now.waiting ?? undefined;
    })().catch(() => undefined),
    wait(12_000).then(() => undefined),
  ]);
  if (next) {
    const taken = new Promise<void>((done) => navigator.serviceWorker.addEventListener("controllerchange", () => done(), { once: true }));
    next.postMessage({ take: true });
    await Promise.race([taken, wait(3000)]);
    return location.reload();
  }
  if (!now) return location.reload();
  const to = new URL(location.href);
  to.searchParams.set("fresh", "1");
  location.replace(to);
}
/** (the demo puts itself in its place) */
export const app = {
  renew,
  badge: (n: number) => void (n ? navigator.setAppBadge?.(n) : navigator.clearAppBadge?.())?.catch(() => undefined),
};
/** The address was only for that. */
export function wasRenewed(): void {
  const at = new URL(location.href);
  if (!at.searchParams.has("fresh")) return;
  at.searchParams.delete("fresh");
  history.replaceState(history.state, "", at);
}

/** What a notification was about is on the page: it leaves the Lock Screen, too. */
export async function seen(path: string): Promise<void> {
  const all = (await (await registration())?.getNotifications?.()) ?? [];
  for (const n of all) if ((n.data as { link?: string } | null)?.link === path) n.close();
}
