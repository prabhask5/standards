import type { ComponentChildren } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Coming } from "./coming";
import { ICONS } from "./icons";
import { still } from "./motion";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];
export const LEAST = 6;
export const MOST = 12;
/** How long whoever types a passcode whose length nobody knows is waited for, after its last digit. */
const PAUSE = 1200;

/** A passcode as the server looked at it: what was wrong, and how long none is looked at. */
export interface Tried {
  /** Goes up with each refusal: empties the pad and shakes it. */
  n: number;
  text: string;
  until: number;
}
export const NOTHING: Tried = { n: 0, text: "", until: 0 };

/** Seconds until a moment, counting down. */
function useLeft(until: number): number {
  const left = () => Math.max(0, Math.ceil((until - Date.now()) / 1000));
  const [now, setNow] = useState(left);
  useEffect(() => {
    setNow(left());
    if (until <= Date.now()) return;
    const t = window.setInterval(() => setNow(left()), 250);
    return () => window.clearInterval(t);
  }, [until]);
  return now;
}
const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

/** A passcode of digits: keys to tap, or the keyboard's own. The digits are never shown, and the last one sends it.
 *  `digits` is how many it has; 0 while nobody knows, for one from long ago, which may even have letters. */
export function Keypad({
  digits,
  tried,
  busy,
  longer,
  under,
  types,
  send,
}: {
  digits: number;
  tried: Tried;
  busy: boolean;
  /** Where one is chosen: makes it one digit longer. */
  longer?: () => void;
  /** Comes under the keys. */
  under?: ComponentChildren;
  /** How many are typed. */
  types?: (n: number) => void;
  send: (code: string) => void;
}) {
  const [code, setCode] = useState("");
  const [words, setWords] = useState(false);
  const left = useLeft(tried.until);
  const off = busy || left > 0;
  // Keys can come faster than the page draws: the next one builds on this, not on what was drawn.
  const now = useRef({ code, off, digits, send, types, pause: 0 });
  Object.assign(now.current, { off, digits, send, types });
  const put = (next: string) => {
    now.current.code = next;
    setCode(next);
    now.current.types?.(next.length);
  };
  // (before the next key: that one is the first of a new passcode)
  useLayoutEffect(() => {
    window.clearTimeout(now.current.pause);
    put("");
  }, [tried.n]);
  const go = () => {
    window.clearTimeout(now.current.pause);
    if (!now.current.off && now.current.code) now.current.send(now.current.code);
  };
  const press = (key: string) => {
    const s = now.current;
    if (s.off || (s.digits && s.code.length >= s.digits && key !== "back")) return;
    window.clearTimeout(s.pause);
    put(key === "back" ? s.code.slice(0, -1) : s.code + key);
    if (key === "back") return;
    if (s.code.length === s.digits) s.send(s.code);
    else if (!s.digits && s.code.length >= LEAST) s.pause = window.setTimeout(go, PAUSE);
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).tagName === "INPUT") return;
      if (e.key === "Enter" && !now.current.digits && (e.target as HTMLElement).tagName !== "BUTTON") return go();
      const key = e.key === "Backspace" ? "back" : /^\d$/.test(e.key) || (!now.current.digits && e.key.length === 1) ? e.key : "";
      if (!key || (key === " " && (e.target as HTMLElement).tagName === "BUTTON")) return;
      e.preventDefault();
      press(key);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  return (
    <div class="keypad" aria-busy={busy}>
      <div
        key={tried.n}
        class={`digits ${tried.n ? "shake" : ""}`}
        role="status"
        aria-label={`${code.length} ${code.length === 1 ? "digit" : "digits"} entered`}
      >
        {Array.from({ length: Math.max(digits || LEAST, code.length) }, (_, i) => (
          <span key={i} class={i < code.length ? "on" : ""} />
        ))}
      </div>
      <p role="alert" class="refusal">
        {left > 0 ? "Too many wrong tries." : code ? "" : tried.text}
        {left > 0 && <span class="num"> Again in {clock(left)}</span>}
      </p>
      {words ? (
        <form
          class="words"
          onSubmit={(e) => {
            e.preventDefault();
            go();
          }}
        >
          <input
            type="password"
            autocomplete="current-password"
            aria-label="Passcode"
            disabled={off}
            value={code}
            ref={(e) => e?.focus()}
            onInput={(e) => put(e.currentTarget.value)}
          />
        </form>
      ) : (
        <div class="keys" role="group" aria-label="Keypad">
          {KEYS.map((k) => (
            <button key={k} type="button" disabled={off} onClick={() => press(k)}>
              {k}
            </button>
          ))}
          {longer ? (
            <button type="button" class="bare" disabled={off || digits >= MOST} onClick={longer}>
              Longer
            </button>
          ) : digits ? (
            <span />
          ) : (
            <button type="button" class="bare" onClick={() => setWords(true)}>
              Letters
            </button>
          )}
          <button type="button" disabled={off} onClick={() => press("0")}>
            0
          </button>
          <button type="button" class="bare" disabled={off || !code} onClick={() => press("back")}>
            Delete
          </button>
        </div>
      )}
      {under}
    </div>
  );
}

const WIDE = window.matchMedia("(min-width: 900px) and (min-height: 501px), (min-width: 900px) and (pointer: fine)");
/** Whether there is room for the picture beside the keys. */
function useWide(): boolean {
  const [now, setNow] = useState(WIDE.matches);
  useEffect(() => {
    const on = () => setNow(WIDE.matches);
    WIDE.addEventListener("change", on);
    return () => WIDE.removeEventListener("change", on);
  }, []);
  return now;
}

/** How long the train takes to go by when it opens. */
export const OPENS = () => (still() ? 0 : 1650);

/** The page a passcode opens. It has no words: a picture, the dots, the keys, and the other way in if there is one. */
export function Door({
  digits,
  tried,
  busy,
  right,
  passkey,
  send,
}: {
  digits: number;
  tried: Tried;
  busy: boolean;
  /** It was right: the signal goes up and the train comes through. */
  right: boolean;
  passkey?: () => void;
  send: (code: string) => void;
}) {
  const wide = useWide();
  const [typed, setTyped] = useState(0);
  return (
    <main class={`door ${right ? "right" : ""}`}>
      <div class="view">
        <Coming wide={wide} near={Math.min(1, typed / (digits || LEAST))} />
      </div>
      <Keypad
        {...{ digits, tried, send }}
        busy={busy || right}
        types={(n) => (n || !right) && setTyped(n)}
        under={
          passkey && (
            <button type="button" class="button with-key" disabled={busy || right} onClick={passkey}>
              {ICONS["passkey"]}
              Use a passkey
            </button>
          )
        }
      />
    </main>
  );
}
