import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { ICONS } from "./icons";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];
export const LEAST = 6;
const MOST = 12;

/** A passcode of digits: keys to tap, or the keyboard's own. The digits are never shown. `length` is how
 *  many it has when that is known, and then the last one sends it. */
export function Keypad({
  title,
  says,
  error,
  tries,
  busy,
  length,
  word,
  send,
}: {
  title: string;
  says?: string;
  error: string;
  /** Goes up with each refusal: empties the pad and shakes it. */
  tries: number;
  busy: boolean;
  length?: number;
  /** What the button says. */
  word: string;
  send: (code: string) => void;
}) {
  const [code, setCode] = useState("");
  // Keys can come faster than the page draws: the next one builds on this, not on what was drawn.
  const now = useRef({ code, busy, length, send });
  Object.assign(now.current, { busy, length, send });
  // (before the next key: that one is the first of a new passcode)
  useLayoutEffect(() => {
    now.current.code = "";
    setCode("");
  }, [tries]);
  const press = (key: string) => {
    const s = now.current;
    if (s.busy) return;
    if (key === "send") {
      if (s.code.length >= LEAST) s.send(s.code);
      return;
    }
    const next = key === "back" ? s.code.slice(0, -1) : (s.code + key).slice(0, MOST);
    if (next === s.code) return;
    s.code = next;
    setCode(next);
    if (key !== "back" && next.length === s.length) s.send(next);
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const key = /^\d$/.test(e.key) ? e.key : ({ Backspace: "back", Enter: "send" } as Record<string, string>)[e.key];
      if (!key || (e.key === "Enter" && (e.target as HTMLElement).tagName === "BUTTON")) return;
      e.preventDefault();
      press(key);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  return (
    <div class="keypad">
      <h1>{title}</h1>
      {says && <p class="quiet">{says}</p>}
      <div
        key={tries}
        class={`digits ${tries ? "shake" : ""}`}
        role="status"
        aria-label={`${code.length} ${code.length === 1 ? "digit" : "digits"} entered`}
      >
        {Array.from({ length: Math.max(length ?? LEAST, code.length) }, (_, i) => (
          <span key={i} class={i < code.length ? "on" : ""} />
        ))}
      </div>
      <p role="alert" class="refusal">
        {error}
      </p>
      <div class="keys" role="group" aria-label="Keypad">
        {KEYS.map((k) => (
          <button key={k} type="button" disabled={busy} onClick={() => press(k)}>
            {k}
          </button>
        ))}
        <span />
        <button type="button" disabled={busy} onClick={() => press("0")}>
          0
        </button>
        <button type="button" class="bare" aria-label="Delete" disabled={busy || !code} onClick={() => press("back")}>
          {ICONS["back"]}
        </button>
      </div>
      <button
        type="button"
        class={`button main ${busy ? "busy" : ""}`}
        aria-busy={busy}
        disabled={busy || code.length < LEAST}
        onClick={() => press("send")}
      >
        {busy ? "Checking…" : word}
      </button>
    </div>
  );
}
