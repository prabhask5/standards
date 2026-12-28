// The lock of this device: off until the owner wants it. It asks for the passcode after a while out of sight, and opens
// with no signal, because what it compares with is kept here: not the passcode, but what 600,000 rounds make of it.
import { useEffect, useState } from "preact/hooks";
import { call, Refused } from "./api";
import { BASE } from "./mode";

interface Kept {
  /** Minutes out of sight. */
  after: number;
  digits: number;
  salt: string;
  made: string;
  wrong: number;
  until: number;
  /** When the page was last seen. */
  left: number;
  /** There is a passkey for this address, too. */
  passkey?: boolean;
}
const KEY = `standards-lock${BASE}`;
const ROUNDS = 600_000;
const FREE = 5;

function read(): Kept | undefined {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "null") ?? undefined;
  } catch {
    return undefined;
  }
}
const heard = new Set<() => void>();
function write(k: Kept | undefined): void {
  try {
    if (k) localStorage.setItem(KEY, JSON.stringify(k));
    else localStorage.removeItem(KEY);
  } catch {
    // a browser that keeps nothing has no lock
  }
  heard.forEach((f) => f());
}

const hex = (b: ArrayBuffer | Uint8Array) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
async function make(code: string, salt: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(code), "PBKDF2", false, ["deriveBits"]);
  return hex(
    await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: new TextEncoder().encode(salt), iterations: ROUNDS }, key, 256),
  );
}

/** Switches it on, or changes how soon it asks. The passcode was looked at by the server before. */
export async function keepLock(after: number, code: string): Promise<void> {
  const salt = hex(crypto.getRandomValues(new Uint8Array(16)));
  write({ ...read(), after, digits: code.length, salt, made: await make(code, salt), wrong: 0, until: 0, left: Date.now() });
}
export const soonness = (after: number) => {
  const k = read();
  if (k) write({ ...k, after });
};
export const lockKnows = (passkey: boolean) => {
  const k = read();
  if (k && !!k.passkey !== passkey) write({ ...k, passkey });
};
export const dropLock = () => write(undefined);

/** Minutes until it asks, or nothing while it is off. */
export function useLock(): number | undefined {
  const [now, setNow] = useState(() => read()?.after);
  useEffect(() => {
    const on = () => setNow(read()?.after);
    on();
    heard.add(on);
    return () => void heard.delete(on);
  }, []);
  return now;
}

/** Tries a passcode against what is kept here. One that was changed on another device is asked of the server. */
export async function unlock(code: string): Promise<void> {
  const k = read();
  if (!k) return;
  const wait = Math.ceil((k.until - Date.now()) / 1000);
  if (wait > 0) throw new Refused(429, "", "wait", wait);
  if ((await make(code, k.salt)) !== k.made) {
    const known = await call("POST", "passcode/check", { passcode: code }).then(
      () => true,
      (e: Refused) => {
        if (e.wait) throw e;
        return false;
      },
    );
    if (known) return keepLock(k.after, code);
    const wrong = k.wrong + 1;
    const over = wrong - FREE;
    const seconds = over < 0 ? 0 : Math.min(3600, 30 * 2 ** over);
    write({ ...k, wrong, until: seconds ? Date.now() + seconds * 1000 : 0 });
    throw new Refused(401, "Not that one.", "wrong", seconds);
  }
  write({ ...k, wrong: 0, until: 0, left: Date.now() });
}
export const lockState = () => read();

/** Whether the page is locked, and what opens it. */
export function useLocked(): [boolean, () => void] {
  const due = () => {
    const k = read();
    return !!k && Date.now() - k.left >= k.after * 60_000;
  };
  const [locked, setLocked] = useState(due);
  useEffect(() => {
    let away = document.hidden;
    const seen = () => {
      const k = read();
      if (k) localStorage.setItem(KEY, JSON.stringify({ ...k, left: Date.now() }));
    };
    const on = () => {
      if (document.hidden) {
        if (!away) seen();
        away = true;
        // (at once: what the system photographs for its list of apps is the lock and not the page)
        if (read()?.after === 0) setLocked(true);
      } else {
        away = false;
        if (due()) setLocked(true);
      }
    };
    // A page that is ended without a word was last seen half a minute ago at most.
    const t = window.setInterval(() => !document.hidden && seen(), 30_000);
    const now = () => setLocked(!!read());
    document.addEventListener("visibilitychange", on);
    window.addEventListener("pagehide", on);
    window.addEventListener("lock-now", now); // (the demo does not go out of sight)
    return () => {
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", on);
      window.removeEventListener("pagehide", on);
      window.removeEventListener("lock-now", now);
    };
  }, []);
  return [
    locked,
    () => {
      const k = read();
      if (k) localStorage.setItem(KEY, JSON.stringify({ ...k, left: Date.now() }));
      setLocked(false);
    },
  ];
}
