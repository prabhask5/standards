// How things move: from page to page, sheets that rise, parts that fold, lists that close a gap. All of it is quick,
// can be interrupted by the next thing, and is left out for whoever asked the device for less motion.

let hurried = false;
/** Nothing moves for a while: the demo goes to one of its steps. */
export const hurry = (on: boolean) => void (hurried = on);
export const hurries = () => hurried;
export const still = () => hurried || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
/** Whether a page is on its way. */
export const underWay = () => !!now;
const narrow = () => window.matchMedia("(max-width: 56.24rem)").matches;
/** As iOS moves a page: fast at first, and a long way to rest. */
export const EASE = "cubic-bezier(0.32, 0.72, 0, 1)";

/** Into a thing, out of it again, or over to another place. Nothing: at once. */
export type Goes = "in" | "out" | "over" | "";

/** Changes the page. On a phone the new one slides over the old, or the old one off the new (style.css). */
export function moving(goes: Goes, change: () => void): void {
  if (!goes || !narrow() || still() || document.hidden || !("startViewTransition" in document)) return change();
  const root = document.documentElement;
  root.dataset["goes"] = goes;
  const t = document.startViewTransition(async () => {
    change();
    await new Promise((drawn) => window.setTimeout(drawn, 0));
  });
  const over = () => {
    if (now !== t) return;
    now = undefined;
    delete root.dataset["goes"];
  };
  now = t;
  t.ready.catch(() => undefined); // another one began
  t.finished.then(over, over);
}
let now: ViewTransition | undefined;

/** An element goes from one height to the one it has now, and what is under it moves along. */
export function glide(el: HTMLElement, from: number, to = el.offsetHeight): Animation | undefined {
  if (still() || Math.abs(from - to) < 2) return undefined;
  el.getAnimations().forEach((a) => a.id === "glide" && a.cancel());
  const long = 160 + Math.min(180, Math.abs(from - to) * 0.3);
  return el.animate(
    [
      { height: `${from}px`, overflow: "clip" },
      { height: `${to}px`, overflow: "clip" },
    ],
    { id: "glide", duration: long, easing: EASE },
  );
}

/** The sheet of More goes back into the bar. */
export async function sinks(sheet: HTMLElement | null, shade: HTMLElement | null): Promise<void> {
  if (still() || !sheet) return;
  const how = { duration: 130, easing: "ease-in", fill: "forwards" } as const;
  shade?.animate({ opacity: 0 }, how);
  await sheet.animate({ opacity: 0, scale: 0.94, translate: "0 0.375rem" }, how).finished.catch(() => undefined);
}

/** What was asked for came further down than one can see: the page goes there. */
export const showIt = (el: Element | null) => el?.scrollIntoView({ block: "nearest", behavior: still() ? "auto" : "smooth" });

/** Every part of the page that opens and closes does so in one movement. */
export function folds(): void {
  document.addEventListener("click", (e) => {
    const summary = (e.target as Element).closest?.("summary");
    const it = summary?.parentElement;
    if (!(it instanceof HTMLDetailsElement) || e.defaultPrevented || still()) return;
    e.preventDefault();
    const was = it.offsetHeight;
    if (it.open && !it.dataset["folds"]) {
      const { paddingTop, paddingBottom, borderTopWidth } = getComputedStyle(it);
      const closed = summary!.offsetHeight + parseFloat(paddingTop) + parseFloat(paddingBottom) + parseFloat(borderTopWidth);
      it.dataset["folds"] = "";
      const a = glide(it, was, closed);
      const done = () => {
        if (!("folds" in it.dataset)) return;
        delete it.dataset["folds"];
        it.open = false;
      };
      if (a) a.onfinish = done;
      else done();
    } else {
      delete it.dataset["folds"];
      it.getAnimations().forEach((a) => a.id === "glide" && a.cancel());
      it.open = true;
      glide(it, was);
    }
  });
}

// A thumb that presses twice means it once. What came where the first press was is not what the second was for: a
// question that opened under it was gone again before anybody read it.
const TWICE = 350; // ms
const NEAR = 24; // px
let pressed = { at: -TWICE, x: 0, y: 0, on: undefined as Element | undefined };
export function once(): void {
  document.addEventListener(
    "click",
    (e) => {
      const it = e.target as Element;
      if (!e.isTrusted || !e.detail || it.closest(".keypad")) return; // (keys, and a passcode, are as fast as somebody likes)
      const on = it.closest("button, a, summary, label, select, input") ?? it;
      const soon = e.timeStamp - pressed.at < TWICE && Math.hypot(e.clientX - pressed.x, e.clientY - pressed.y) < NEAR;
      // (a label presses its field by itself, in the same moment)
      const its = [...((on as HTMLInputElement).labels ?? [])].includes(pressed.on as HTMLLabelElement);
      if (soon && on !== pressed.on && !its) {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      pressed = { at: e.timeStamp, x: e.clientX, y: e.clientY, on };
    },
    true,
  );
  // (somebody who chose or wrote something since then has read what is there)
  for (const what of ["change", "keydown"]) document.addEventListener(what, () => (pressed.at = -TWICE), true);
}

// Whether somebody goes by the keyboard: only they need to see where they are after a question.
let keys = false;
window.addEventListener("keydown", () => (keys = true), true);
window.addEventListener("pointerdown", () => (keys = false), true);

/** Opens a question: a sheet from below on a phone, a box in the middle elsewhere (style.css). */
export function raise(d: HTMLDialogElement): void {
  d.style.translate = "";
  d.showModal();
  d.focus(); // (else the browser rings the first thing in it)
}
/** Lets it sink again, from wherever a finger has pulled it to. */
export function lower(d: HTMLDialogElement | null | undefined): void {
  if (!d?.open || d.dataset["leaves"] !== undefined) return;
  const over = () => {
    delete d.dataset["leaves"];
    d.style.translate = "";
    d.close();
    if (!keys) (document.activeElement as HTMLElement | null)?.blur();
  };
  if (still()) return over();
  d.dataset["leaves"] = "";
  const to = narrow() ? { translate: "0 110%" } : { opacity: 0, scale: 0.97 };
  const a = d.animate([{ translate: d.style.translate || "0 0" }, to], {
    duration: narrow() ? 230 : 120,
    easing: "cubic-bezier(0.4, 0, 1, 1)",
    fill: "forwards",
  });
  a.onfinish = () => {
    over();
    a.cancel();
  };
}
/** A sheet can be pulled down by its head. */
export function pulls(e: PointerEvent): void {
  const head = e.currentTarget as HTMLElement;
  const d = head.closest("dialog");
  if (!d || !narrow() || (e.target as Element).closest("select, input, button, a")) return;
  const from = e.clientY;
  let last = { y: from, t: e.timeStamp };
  let speed = 0;
  head.setPointerCapture(e.pointerId);
  const move = (m: PointerEvent) => {
    speed = (m.clientY - last.y) / Math.max(1, m.timeStamp - last.t);
    last = { y: m.clientY, t: m.timeStamp };
    const by = m.clientY - from;
    d.style.translate = `0 ${by > 0 ? by : by / 8}px`;
  };
  const end = (up: PointerEvent) => {
    head.removeEventListener("pointermove", move);
    head.removeEventListener("pointerup", end);
    head.removeEventListener("pointercancel", end);
    if (up.type === "pointerup" && (last.y - from > d.offsetHeight / 3 || (speed > 0.5 && last.y > from))) return lower(d);
    const was = d.style.translate;
    d.style.translate = "";
    if (was) d.animate([{ translate: was }, { translate: "0 0" }], { duration: 280, easing: EASE });
  };
  head.addEventListener("pointermove", move);
  head.addEventListener("pointerup", end);
  head.addEventListener("pointercancel", end);
}
