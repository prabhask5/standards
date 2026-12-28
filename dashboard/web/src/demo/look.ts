// Shows the page by day or by night, whatever the device has. The page asks the browser with media queries, so those
// are answered here, in its style sheets and where the scripts ask.
export type Theme = "" | "light" | "dark";

const real = window.matchMedia.bind(window);
const first = new WeakMap<CSSMediaRule, string>();
let theme: Theme = "";

/** What a query is by what is worn, or undefined where that says nothing about it. */
function chosen(query: string): boolean | undefined {
  const scheme = /prefers-color-scheme:\s*(dark|light)/.exec(query)?.[1];
  if (scheme && theme) return scheme === theme;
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

function look(t: Theme): void {
  theme = t;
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

/** It is day or night for as long as a journey says so, whatever the device has. */
export const wear = (to: Theme) => look(to);
export const undress = () => theme && look("");
