import type { ComponentChildren, JSX } from "preact";
import { useEffect, useState } from "preact/hooks";

const moved = "moved";
/** Goes to a page. `instead` is for the same page asked something else: going back does not stop there. */
export function go(to: string, instead = false) {
  if (to === location.pathname + location.search) return;
  history[instead ? "replaceState" : "pushState"](null, "", to);
  window.dispatchEvent(new Event(moved));
  window.scrollTo(0, 0);
}

export function usePlace() {
  const [place, setPlace] = useState(location.pathname + location.search);
  useEffect(() => {
    const on = () => setPlace(location.pathname + location.search);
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
      href={to}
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
