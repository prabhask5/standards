// What the demo has of its own while nothing plays: a sign, which is folded into one small dot at the side of the page.
// The dot is in the page's margin, so nothing is ever under it, and the page is never told that any of this is there.
import type { ComponentChildren } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { still } from "../motion";
import { leaveDemo, sign } from "../mode";
import { FOLDS, Key } from "./bar";
import { keep, read } from "./store";

/** It was folded once in this tab, and is a dot since, on every page. */
const FOLDED = "standards-demo-sign";
const GROW_MS = 260;
const EASE = "cubic-bezier(0.2, 0.7, 0.2, 1)";

/** The passcode the page asks for just now. (Where a new one is chosen, there is none to tell.) */
export function useCode(code: () => string): string {
  const [asked, setAsked] = useState("");
  useEffect(() => {
    const look = () => {
      const pad = document.querySelector("#app .keypad");
      setAsked(pad && !/^(Choose|Once more)/.test(document.querySelector("#app h1")?.textContent ?? "") ? code() : "");
    };
    look();
    const eye = new MutationObserver(look);
    eye.observe(document.getElementById("app")!, { childList: true, subtree: true });
    return () => eye.disconnect();
  }, []);
  return asked;
}

export function Sign({ listed, list, code }: { listed: boolean; list: (is: boolean) => void; code: string }) {
  const [open, setOpen] = useState(() => !read(FOLDED, false));
  const pill = useRef<HTMLDivElement>(null);
  const shown = open || !!code;
  const fold = () => {
    keep(FOLDED, true);
    setOpen(false);
  };
  useEffect(() => {
    sign.open = () => {
      list(false);
      setOpen(true);
    };
  }, []);
  // The first tap or letter on the page folds it, and does there what it was meant to do. (It folds once the tap is
  // over: where something moves between a finger's coming down and the click, iOS takes the tap for a look and
  // presses nothing.)
  useLayoutEffect(() => {
    if (!open) return;
    const elsewhere = (e: Event) => !(e.target as Element).closest?.(".demo-layer");
    let soon: ReturnType<typeof setTimeout> | undefined;
    const tapped = (e: Event) => elsewhere(e) && fold();
    const letGo = (e: Event) => elsewhere(e) && (soon = setTimeout(fold, 500)); // (iOS clicks nothing where nothing can be pressed)
    const typed = (e: KeyboardEvent) => (e.key === "Escape" || (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey)) && fold();
    window.addEventListener("click", tapped, true);
    window.addEventListener("pointercancel", tapped, true); // it became a scroll
    window.addEventListener("pointerup", letGo, true);
    window.addEventListener("keydown", typed, true);
    return () => {
      clearTimeout(soon);
      window.removeEventListener("click", tapped, true);
      window.removeEventListener("pointercancel", tapped, true);
      window.removeEventListener("pointerup", letGo, true);
      window.removeEventListener("keydown", typed, true);
    };
  }, [open]);

  // It grows out of the dot, and goes back into it.
  const was = useRef(false);
  useLayoutEffect(() => {
    const e = pill.current!;
    if (was.current === shown) return;
    was.current = shown;
    if (still() || code) return;
    const dot = document.querySelector<HTMLElement>(".demo-dot i")!.getBoundingClientRect();
    const { offsetWidth: w, offsetHeight: h } = e;
    const [side, over] = [(h - dot.height) / 2, w - dot.width];
    const small = {
      clipPath: `inset(${side}px 0px ${side}px ${over}px round ${dot.height / 2}px)`,
      transform: `translateX(${8 - (innerWidth - dot.right)}px)`,
    };
    const whole = { clipPath: `inset(0px 0px 0px 0px round ${h / 2}px)`, transform: "none" };
    e.style.visibility = "visible";
    const moves = e.animate(shown ? [small, whole] : [whole, small], { duration: GROW_MS, easing: EASE });
    moves.onfinish = moves.oncancel = () => (e.style.visibility = "");
    return () => moves.cancel();
  }, [shown]);

  return (
    <>
      <Dot name="Open the demo's sign" off={shown || listed} press={() => setOpen(true)} />
      <div
        class={`demo-sign ${code ? "asks" : ""}`}
        role="region"
        aria-label="The demo"
        ref={pill}
        inert={!shown || listed}
        data-on={(shown && !listed) || undefined}
      >
        <span>Demo</span>
        {code && <span class="code">{`Passcode ${code}`}</span>}
        <button type="button" onClick={() => (fold(), list(true))}>
          Journeys
        </button>
        <button type="button" onClick={leaveDemo}>
          Exit
        </button>
        {!code && <Key name="Fold the sign" sign={FOLDS} does={fold} />}
      </div>
    </>
  );
}

/** All there is of the demo when it is folded. What takes a finger for it is taller than the dot, and no wider than the
 *  margin it is in. */
export function Dot({ name, off, press, children }: { name: string; off: boolean; press: () => void; children?: ComponentChildren }) {
  return (
    <button type="button" class="demo-dot" aria-label={name} inert={off} data-on={!off || undefined} onClick={press}>
      <i>{children}</i>
    </button>
  );
}
