import type { ComponentChildren, JSX } from "preact";
import { useEffect, useState } from "preact/hooks";
import { BASE } from "./mode";
import { type Goes, letsGo, moving, stays, turning } from "./motion";
import { PLACES } from "./places";

const moved = "moved";
/** A page of this dashboard, as the browser has to be told it. */
export const address = (to: string) => BASE + to;
export const shown = () => (location.pathname.slice(BASE.length) || "/") + location.search;

/** Each place of the history knows how far in it is, and which page it was opened from. */
interface Stop {
  at: number;
  from?: string;
  /** It was opened out of another page, by a link in it, and not from the bar. */
  within?: boolean;
}
const stop = (): Stop => (history.state as { stop?: Stop } | null)?.stop ?? { at: 0 };
let here = stop().at;
/** How far down each page was when it was left. */
const left = new Map<number, number>();
history.scrollRestoration = "manual";

/** Whether an address is one thing of a place (a run), and not the place itself. */
export const deep = (to: string) => to.split("?")[0]!.split("/").filter(Boolean).length > 1;

const tell = () => void window.dispatchEvent(new Event(moved));
/** The address is the next page's already, and the page before still shows. */
const ahead = "ahead";
const announce = () => void window.dispatchEvent(new Event(ahead));

/** Goes to a page. `instead` is for the same page asked something else: it stays where it is, and going back does
 *  not stop there. */
export function go(to: string, instead = false, how: Goes = "in") {
  const from = shown();
  if (to === from) return;
  if (instead) {
    try {
      history.replaceState(history.state, "", address(to));
    } catch {
      return; // Safari takes a hundred of them in half a minute
    }
    stays();
    return tell();
  }
  left.set(here, window.scrollY);
  here++;
  history.pushState({ stop: { at: here, from, within: how === "in" } }, "", address(to));
  within = how === "in";
  announce();
  moving(how, () => {
    turning();
    letsGo();
    tell();
    window.scrollTo(0, 0);
  });
}

/** Back to where this page was opened from, or to the place it belongs to. */
export function back(): void {
  if (stop().at > 0 && stop().from) history.back();
  else go(`/${shown().split("/")[1] ?? ""}`, false, "out");
}
/** Whether there is something to go back to: the page is one thing of a place, or was opened out of another page. */
export const inside = () => deep(shown()) || !!stop().within;
/** What `back` goes to, by its name. */
export function behind(): string {
  const from = stop().from ?? `/${shown().split("/")[1] ?? ""}`;
  return deep(from) ? "Back" : (PLACES.find(([to]) => to === from.split("?")[0])?.[1] ?? "Back");
}

let from = shown();
let within = !!stop().within;
window.addEventListener(moved, () => (from = shown()));
window.addEventListener("popstate", (e) => {
  if (shown() === from) return; // only a place in the same page
  const to = stop().at;
  left.set(here, window.scrollY);
  const goes: Goes = to < here ? (within ? "out" : "over") : stop().within ? "in" : "over";
  here = to;
  within = !!stop().within;
  const y = left.get(to) ?? 0;
  // Safari shows the page slide away under the finger by itself.
  const shownAlready = (e as PopStateEvent & { hasUAVisualTransition?: boolean }).hasUAVisualTransition;
  announce();
  moving(shownAlready ? "" : goes, () => {
    turning();
    letsGo();
    tell();
    // (what is drawn from memory is there at once; a page that is read first grows until it is long enough)
    const until = Date.now() + 1500;
    const down = () => {
      if (here !== to) return;
      window.scrollTo(0, y);
      if (Math.abs(window.scrollY - y) > 2 && Date.now() < until) window.setTimeout(down, 50);
    };
    queueMicrotask(down);
  });
});

/** The place that shows. `early` is for the bar, which says where one goes before the page moves. */
export function usePlace(early = false) {
  const [place, setPlace] = useState(shown);
  useEffect(() => {
    const on = () => setPlace(shown());
    on();
    window.addEventListener(moved, on);
    if (early) window.addEventListener(ahead, on);
    return () => {
      window.removeEventListener(moved, on);
      window.removeEventListener(ahead, on);
    };
  }, [early]);
  return new URL(place, location.origin);
}

/** What a page is asked, kept in its address: whoever comes back to a list finds it as it was. */
export function useAsked(name: string, otherwise = "") {
  const now = usePlace().searchParams.get(name) ?? otherwise;
  const set = (to: string) => {
    const at = new URL(shown(), location.origin);
    if (to === otherwise) at.searchParams.delete(name);
    else at.searchParams.set(name, to);
    go(at.pathname + at.search, true);
  };
  return [now, set] as const;
}

/** A click that is to open something here, and not in another tab or window. */
export const inHere = (e: MouseEvent) => !(e.metaKey || e.ctrlKey || e.shiftKey || e.button);

export function Link({
  to,
  over = false,
  children,
  ...rest
}: { to: string; over?: boolean; children: ComponentChildren } & Omit<JSX.IntrinsicElements["a"], "href" | "onClick" | "role">) {
  return (
    <a
      {...rest}
      href={address(to)}
      onClick={(e: MouseEvent) => {
        if (!inHere(e)) return;
        e.preventDefault();
        go(to, false, over ? "over" : "in");
      }}
    >
      {children}
    </a>
  );
}
