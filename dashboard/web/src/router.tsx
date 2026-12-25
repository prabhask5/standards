import type { ComponentChildren, JSX } from "preact";
import { useEffect, useState } from "preact/hooks";
import { BASE } from "./mode";

const moved = "moved";
/** A page of this dashboard, as the browser has to be told it. */
export const address = (to: string) => BASE + to;
const shown = () => (location.pathname.slice(BASE.length) || "/") + location.search;
/** Goes to a page. `instead` is for the same page asked something else: going back does not stop there. */
export function go(to: string, instead = false) {
  if (to === shown()) return;
  history[instead ? "replaceState" : "pushState"](null, "", address(to));
  window.dispatchEvent(new Event(moved));
  window.scrollTo(0, 0);
}

export function usePlace() {
  const [place, setPlace] = useState(shown);
  useEffect(() => {
    const on = () => setPlace(shown());
    window.addEventListener("popstate", on);
    window.addEventListener(moved, on);
    return () => {
      window.removeEventListener("popstate", on);
      window.removeEventListener(moved, on);
    };
  }, []);
  return new URL(place, location.origin);
}

/** A click that is to open something here, and not in another tab or window. */
export const here = (e: MouseEvent) => !(e.metaKey || e.ctrlKey || e.shiftKey || e.button);

export function Link({
  to,
  children,
  ...rest
}: { to: string; children: ComponentChildren } & Omit<JSX.IntrinsicElements["a"], "href" | "onClick" | "role">) {
  return (
    <a
      {...rest}
      href={address(to)}
      onClick={(e: MouseEvent) => {
        if (!here(e)) return;
        e.preventDefault();
        go(to);
      }}
    >
      {children}
    </a>
  );
}
