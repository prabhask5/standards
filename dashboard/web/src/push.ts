// Whether this browser rings, and switching that on and off (../../push.go).
import { call, Refused, type Ringing } from "./api";
import { registration } from "./worker";

/** What stands in the way of notifications here. */
export type Way = "ready" | "home" | "refused" | "none";

export const iPhone = () => /iPhone|iPad/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const fromHome = () =>
  matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
export const inSafari = () => iPhone() && !fromHome() && !/CriOS|FxiOS|EdgiOS/.test(navigator.userAgent);

const key = (text: string) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

/** The device's own part. The demo puts itself in its place: it asks no device for anything. */
export const bell = {
  home: fromHome,
  way: (): Way => {
    if (iPhone() && !fromHome()) return "home";
    if (!("Notification" in window) || !("PushManager" in window) || !("serviceWorker" in navigator)) return "none";
    return Notification.permission === "denied" ? "refused" : "ready";
  },
  /** Asks the system, and gives the address. Nothing where the owner said no. */
  on: async (server: string): Promise<unknown> => {
    if ((await Notification.requestPermission()) !== "granted") return undefined;
    const worker = await registration();
    if (!worker) throw new Error("This browser keeps no service worker, so nothing can ring here.");
    await navigator.serviceWorker.ready;
    const had = await worker.pushManager.getSubscription();
    const same =
      had?.options.applicationServerKey &&
      btoa(String.fromCharCode(...new Uint8Array(had.options.applicationServerKey))) === btoa(String.fromCharCode(...key(server)));
    if (had && !same) await had.unsubscribe(); // (of a dashboard whose data directory is gone)
    if (had && same) return had.toJSON();
    const fresh = worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key(server) });
    return (
      await fresh.catch((e: Error) => {
        console.warn("no address to ring at:", e);
        throw new Refused(1, "This device got no address to ring at. Its push service may be out of reach.");
      })
    ).toJSON();
  },
  off: async (): Promise<void> => void (await (await (await registration())?.pushManager.getSubscription())?.unsubscribe()),
  /** The address as it is now, where the owner has said yes. */
  now: async (): Promise<unknown> =>
    "Notification" in window && Notification.permission === "granted"
      ? (await (await registration())?.pushManager?.getSubscription())?.toJSON()
      : undefined,
};

export async function ringHere(server: string): Promise<Ringing | undefined> {
  const at = await bell.on(server);
  return at ? await call<Ringing>("PUT", "push", at) : undefined;
}
export async function hushHere(): Promise<Ringing> {
  const now = await call<Ringing>("DELETE", "push/this");
  await bell.off().catch(() => undefined);
  return now;
}
/** A browser may give itself another address while nothing of it runs: what the server has is set right as the app opens. */
export async function sameBell(): Promise<void> {
  const at = await bell.now().catch(() => undefined);
  if (!at) return;
  const mark = JSON.stringify(at);
  try {
    if (localStorage.getItem("standards-bell") === mark) return;
    if ((await call<Ringing>("GET", "push")).on) await call("PUT", "push", at);
    localStorage.setItem("standards-bell", mark);
  } catch {
    // the next time, then
  }
}
