import type { ComponentChildren, JSX } from "preact";
import { useEffect, useState } from "preact/hooks";

const moved = "moved";
export function go(to: string) {
  if (to === location.pathname + location.search) return;
  history.pushState(null, "", to);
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
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
        e.preventDefault();
        go(to);
      }}
    >
      {children}
    </a>
  );
}
