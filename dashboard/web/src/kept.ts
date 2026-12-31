// What the pages showed last, for a start with no signal. It is about the owner's server, so it goes when whoever was here
// signs out, or is signed out from elsewhere.
import { BASE } from "./mode";

const NAME = "standards-kept";
const HEARD = "standards-heard";
/** What is large, changes by itself or opens something is not kept. */
const NOT = /\/log$|\/files$|\/live$|\/pictures\/|^(push|instance|tokens|agents|passkeys|openapi)/;
const LONGEST = 14 * 24 * 3600_000;

/** The demo keeps nothing: it is made up anew each time. */
const open = async () => (BASE || !("caches" in window) ? undefined : await caches.open(NAME));
const at = (path: string) => `/kept/${encodeURIComponent(path)}`;

export function keep(path: string, answer: unknown): void {
  if (NOT.test(path)) return;
  void open()
    .then((c) => c?.put(at(path), new Response(JSON.stringify(answer), { headers: { "x-at": String(Date.now()) } })))
    .catch(() => undefined); // (a browser that keeps nothing begins empty)
}
/** What was there last, and when that was. */
export async function kept<T>(path: string): Promise<{ answer: T; at: number } | undefined> {
  try {
    const r = await (await open())?.match(at(path));
    return r && { answer: (await r.json()) as T, at: Number(r.headers.get("x-at")) };
  } catch {
    return undefined;
  }
}
export async function tidyKept(): Promise<void> {
  const c = await open().catch(() => undefined);
  for (const r of (await c?.keys()) ?? []) if (Date.now() - Number((await c!.match(r))?.headers.get("x-at")) > LONGEST) await c!.delete(r);
}
export function dropKept(): void {
  here = 0;
  if (BASE) return;
  void window.caches?.delete(NAME).catch(() => undefined);
  try {
    localStorage.removeItem(HEARD);
  } catch {
    // then there is none
  }
}

/** When the server answered last: how old everything is that is shown without it. */
let here = 0;
export const heardAt = {
  put: () => {
    here = Date.now();
    try {
      if (!BASE) localStorage.setItem(HEARD, String(Date.now()));
    } catch {
      // then what is shown says nothing of its age
    }
  },
  get: () => {
    try {
      return here || Number(localStorage.getItem(HEARD)) || Date.now();
    } catch {
      return Date.now();
    }
  },
};
