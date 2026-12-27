// Shows the page as another device would: dark or light, with or without motion. The page asks the browser with
// media queries, so those are answered here, in its style sheets and where the scripts ask.
import { keep, read, tab } from "./store";

export type Theme = "" | "light" | "dark";
export type Motion = "" | "full" | "less";

const real = window.matchMedia.bind(window);
const first = new WeakMap<CSSMediaRule, string>();
let theme: Theme = "";
let motion: Motion = "";

/** What a query is by the choices, or undefined where they say nothing about it. */
function chosen(query: string): boolean | undefined {
  const scheme = /prefers-color-scheme:\s*(dark|light)/.exec(query)?.[1];
  if (scheme && theme) return scheme === theme;
  const less = /prefers-reduced-motion:\s*(reduce|no-preference)/.exec(query)?.[1];
  if (less && motion) return (less === "reduce") === (motion === "less");
  return undefined;
}

function each(rules: CSSRuleList): void {
  for (const r of rules) {
    if (r instanceof CSSMediaRule) {
      const was = first.get(r) ?? r.media.mediaText;
      first.set(r, was);
      const is = chosen(was);
      r.media.mediaText = is === undefined ? was : is ? "all" : "not all";
    }
    if ("cssRules" in r) each((r as CSSGroupingRule).cssRules);
  }
}

function look(t: Theme, m: Motion): void {
  theme = t;
  motion = m;
  for (const s of document.styleSheets) if (!s.href || s.href.startsWith(location.origin)) each(s.cssRules);
  for (const meta of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) {
    const was = (meta.dataset["media"] ??= meta.media);
    const is = chosen(was);
    meta.media = is === undefined ? was : is ? "all" : "not all";
  }
  window.matchMedia = (query) => {
    const is = chosen(query);
    return is === undefined ? real(query) : real(is ? "all" : "not all");
  };
}

const LOOKS = "standards-demo-looks";
/** What whoever looks has chosen. */
let chosenNow = read<{ theme: Theme; motion: Motion }>(tab, LOOKS, { theme: "", motion: "" });
export const choice = () => chosenNow;
export function dress(to: Partial<typeof chosenNow>) {
  chosenNow = { ...chosenNow, ...to };
  keep(tab, LOOKS, chosenNow);
  look(chosenNow.theme, chosenNow.motion);
  return chosenNow;
}
/** It gets dark, or light again, for as long as a journey says so. */
export const wear = (t: Theme) => look(t, chosenNow.motion);
export const undress = () => (chosenNow.theme || chosenNow.motion || theme || motion) && look(chosenNow.theme, chosenNow.motion);
undress();
