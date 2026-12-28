// What a journey is made of, and the hand that goes through it: it finds what is meant on the page, goes there, and
// presses, types or chooses as a person would. It never does anything by itself: a step waits for whoever looks.
import { still, underWay } from "../motion";
import { shown } from "../router";
import type { World } from "./world";

/** Something on the page: by the words on it, or by a selector that begins with a point, a hash or a bracket. */
export type Find = string | RegExp | (() => Element | null | undefined | false);
export type Part =
  /** Presses it. `among` narrows where it is looked for; `soon` is for what comes only while something goes on;
   *  `leaves` for what loads the page again. */
  | { tap: Find; among?: string; leaves?: boolean; soon?: boolean }
  | { type: Find; text: string }
  | { choose: string; to: string }
  /** A passcode on the keypad. */
  | { pad: string }
  /** Goes down (or up) to it. */
  | { see: Find; soon?: boolean }
  /** Something that happens elsewhere: an answer, a push, a person at GitHub. */
  | { then: (w: World) => void };
export interface Step {
  says: string;
  /** What comes next: the first of it is marked on the page. */
  do?: Part | Part[];
  /** The word on the button, where it is not Next. */
  next?: string;
  /** Something goes on by itself while this is read: a run, a signature. Next waits for its end, or skips to it. */
  plays?: boolean;
  /** What the demo itself lays over the page. */
  shows?: "pushes";
}
export interface Journey {
  id: string;
  name: string;
  says: string;
  /** Where it begins, and how the world is then. */
  to?: string;
  first?: (w: World) => void;
  steps: Step[];
}
export const partsOf = (s: Step | undefined): Part[] => (s?.do ? (Array.isArray(s.do) ? s.do : [s.do]) : []);

const wait = (ms: number) => new Promise<void>((go) => window.setTimeout(go, ms));
const seen = (e: Element) => e.checkVisibility();
const PRESSED = "button, a, summary, [role=tab], select, label.check, label.row";

/** What the page has of it now. While a question is open, only that is asked. */
export function find(what: Find, among = ""): HTMLElement | undefined {
  if (typeof what === "function") return (what() as HTMLElement | null | false) || undefined;
  const asks = document.querySelector("dialog[open]:not(.demo-own)");
  const root = asks ?? document.getElementById("app")!;
  if (typeof what === "string" && /^[.#[]/.test(what)) return [...root.querySelectorAll<HTMLElement>(what)].find(seen);
  const places = among ? [...root.querySelectorAll<HTMLElement>(among)] : [root as HTMLElement];
  for (const place of places)
    for (const e of [...(place.matches(PRESSED) ? [place] : []), ...place.querySelectorAll<HTMLElement>(PRESSED)]) {
      if (!seen(e) || (e as HTMLButtonElement).disabled) continue;
      const words = (e.getAttribute("aria-label") ?? "").trim();
      const text = e.textContent?.trim() ?? "";
      if (typeof what === "string" ? text === what || words === what : what.test(text) || what.test(words)) return e;
    }
  return undefined;
}
/** A list's entry, a row or a part of the page with these words in it. */
export const having = (selector: string, words: string | RegExp) => () =>
  [...document.querySelectorAll<HTMLElement>(`#app ${selector}`)].find(
    (e) => seen(e) && (typeof words === "string" ? e.textContent?.includes(words) : words.test(e.textContent ?? "")),
  );
export const heading = (words: string) => () =>
  [...document.querySelectorAll<HTMLElement>("#app main :is(h1, h2, h3, figcaption strong)")].find((e) =>
    e.textContent?.trim().startsWith(words),
  );

export function field(what: Find): HTMLInputElement | HTMLSelectElement | undefined {
  if (typeof what !== "string" || /^[.#[]/.test(what)) return find(what) as HTMLInputElement;
  const root = document.querySelector("dialog[open]:not(.demo-own)") ?? document.getElementById("app")!;
  const all = [...root.querySelectorAll<HTMLInputElement>("input, select")];
  return all.find((e) => e.getAttribute("aria-label") === what || e.closest("label")?.textContent?.trim().startsWith(what));
}
export const targetOf = (p: Part | undefined): HTMLElement | undefined =>
  !p
    ? undefined
    : "tap" in p
      ? find(p.tap, p.among)
      : "type" in p
        ? field(p.type)
        : "choose" in p
          ? field(p.choose)
          : "pad" in p
            ? (document.querySelector<HTMLElement>("#app .keys") ?? undefined)
            : "see" in p
              ? find(p.see)
              : undefined;

/** How much of the screen the page has: what floats over it is taken off. */
export function room(for_?: Element): { top: number; foot: number } {
  const guide = document.querySelector<HTMLElement>(".guide")?.offsetHeight ?? 0;
  const own = !for_ || !for_.closest("dialog, .bar, .sheet, .says");
  const bar = own ? (document.querySelector<HTMLElement>("#app .bar")?.offsetHeight ?? 0) : 0;
  const wide = innerWidth >= 900;
  return { top: 8, foot: innerHeight - (wide ? 0 : guide + 8) - (bar ? bar + 12 : 0) };
}
export function inRoom(e: Element): boolean {
  const r = e.getBoundingClientRect();
  const { top, foot } = room(e);
  const g = document.querySelector(".guide")!.getBoundingClientRect();
  if (r.right > g.left && r.left < g.right && r.bottom > g.top && r.top < g.bottom) return false; // under the guide
  return r.top >= top - 4 && Math.min(r.bottom, r.top + 90) <= foot + 4;
}

export class Hand {
  constructor(
    private readonly w: () => World,
    private readonly finger: () => HTMLElement | null,
  ) {}
  /** Brought to a step: nothing is shown and nothing takes time. */
  private get fast() {
    return this.w().fast;
  }
  private async until(ok: () => boolean, most: number): Promise<boolean> {
    const end = Date.now() + most;
    while (!ok()) {
      if (Date.now() > end) return false;
      await wait(this.fast ? 4 : 30);
    }
    return true;
  }
  /** The page has come to rest: what was pressed is done, and what was asked for is there. */
  async rest(): Promise<void> {
    await wait(this.fast ? 4 : 120);
    const how = this.w().how;
    await this.until(
      () =>
        !underWay() &&
        (how.pace === "never" ||
          !!how.busy ||
          !document.querySelector("#app .waiting, #app .asking, #app .button.busy, #app .keypad[aria-busy='true'], dialog[data-leaves]")),
      this.fast ? 3000 : 6000,
    );
    await wait(this.fast ? 4 : 200);
  }
  private async scrollTo(e: HTMLElement, top?: number): Promise<void> {
    // What comes on the page on the way is drawn then, and can be higher than was thought: so until it is there.
    const end = Date.now() + 8000;
    let stuck = 0;
    while (Date.now() < end && stuck < 3) {
      const r = e.getBoundingClientRect();
      const box = room(e);
      const by =
        top !== undefined
          ? r.top - top
          : r.height > box.foot - box.top
            ? r.top - box.top - 60
            : r.top - (box.foot + box.top) / 2 + r.height / 2;
      if (Math.abs(by) < 3) return;
      const was = window.scrollY;
      // (a long way is mostly jumped)
      const far = Math.abs(by) - 2400;
      if (far > 9) window.scrollBy({ top: Math.sign(by) * far, behavior: "instant" });
      else window.scrollBy({ top: by, behavior: this.fast || still() ? "instant" : "smooth" });
      let last = -1;
      do {
        last = window.scrollY;
        await wait(this.fast ? 20 : 70);
      } while (Math.abs(window.scrollY - last) >= 0.5 && Date.now() < end);
      stuck = Math.abs(window.scrollY - was) < 1 ? stuck + 1 : 0; // (the end of the page, or not begun yet)
    }
  }
  /** The finger comes, and presses. */
  private async touch(e: HTMLElement, quick = false): Promise<void> {
    const f = this.finger();
    if (this.fast || !f) return;
    const r = e.getBoundingClientRect();
    const x = r.left + Math.min(r.width / 2, 170);
    const y = r.top + r.height / 2;
    const at = (dx: number, dy: number) => `${x + dx}px ${y + dy}px`;
    if (!quick && !still())
      await f.animate(
        [
          { translate: at(46, 90), opacity: 0, scale: 1.25 },
          { translate: at(0, 0), opacity: 1, scale: 1 },
        ],
        { duration: 480, easing: "cubic-bezier(0.3, 0.6, 0.2, 1)", fill: "forwards" },
      ).finished;
    await f.animate(
      [
        { translate: at(0, 0), opacity: 1, scale: 1 },
        { translate: at(0, 0), opacity: 1, scale: 0.72 },
      ],
      { duration: quick ? 60 : 130, easing: "ease-out", fill: "forwards" },
    ).finished;
    void f.animate(
      [
        { translate: at(0, 0), opacity: 1, scale: 0.72 },
        { translate: at(0, 0), opacity: 0, scale: 1.5 },
      ],
      { duration: quick ? 160 : 340, easing: "ease-out", fill: "forwards" },
    );
  }
  private put(e: HTMLInputElement | HTMLSelectElement, value: string, event: string): void {
    // (as the browser does it: the page listens to its own events)
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e) as object, "value")!.set!.call(e, value);
    e.dispatchEvent(new Event(event, { bubbles: true }));
  }

  /** Does one part. False where what it is about is not on the page. */
  async do(p: Part): Promise<boolean> {
    if ("then" in p) {
      p.then(this.w());
      return true;
    }
    const soon = ("tap" in p || "see" in p) && p.soon;
    // (on the way to a step nobody waits: what runs is brought on until it shows what is meant)
    for (let share = 0.05; soon && this.fast && share < 1 && !targetOf(p); share += 0.025) {
      this.w().through(share);
      await this.until(() => !!targetOf(p), 400);
    }
    if (!(await this.until(() => !!targetOf(p), soon ? 15_000 : this.fast ? 2500 : 1500))) return false;
    let e = targetOf(p)!;
    if ("see" in p) {
      // (the heading of a page is at the very top of it)
      await this.scrollTo(e, e.matches("main h1") ? e.getBoundingClientRect().top + window.scrollY : 24);
      return true;
    }
    if (!inRoom(e)) await this.scrollTo(e);
    e = targetOf(p) ?? e;
    if ("pad" in p) {
      // (what was typed before is looked at first, and the dots are empty again)
      await this.until(() => !document.querySelector("#app .keypad .on, #app .keypad[aria-busy='true']"), 3000);
      for (const [i, digit] of [...p.pad].entries()) {
        const key = [...document.querySelectorAll<HTMLElement>("#app .keys button")].find((k) => k.textContent === digit);
        if (!key) return false;
        await this.touch(key, i > 0);
        key.click();
        await wait(this.fast ? 1 : 90);
      }
      return true;
    }
    await this.touch(e);
    if ("tap" in p) e.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, composed: true }));
    else if ("choose" in p) {
      const s = e as HTMLSelectElement;
      const to = [...s.options].find((o) => o.value === p.to || o.text === p.to);
      if (!to) return false;
      this.put(s, to.value, "change");
    } else if ("type" in p) {
      const i = e as HTMLInputElement;
      if (i.type === "file") {
        const all = new DataTransfer();
        all.items.add(new File([p.text], "dashboard.private-key.pem"));
        i.files = all.files;
        i.dispatchEvent(new Event("change", { bubbles: true }));
      } else if (this.fast || !p.text) this.put(i, p.text, "input");
      else
        for (let n = 1; n <= p.text.length; n++) {
          this.put(i, p.text.slice(0, n), "input");
          await wait(60);
        }
    }
    return true;
  }
}

/** Where a page is, to know whether somebody went elsewhere. */
export const where = () => shown().split("?")[0]!;
