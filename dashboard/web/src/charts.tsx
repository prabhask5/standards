// The drawings of the metrics page. Each draws itself once, when it comes on the screen, and again when it is
// about something else; with reduced motion it is simply there.
import type { ComponentChildren, JSX } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { play } from "./cast";

export const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** An element's width, and whether it has been on the screen. */
export function useStage() {
  const at = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [seen, setSeen] = useState(false);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const el = at.current!;
    const size = new ResizeObserver(() => setWidth(el.clientWidth));
    const eye = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && setSeen(true), { threshold: 0.2 });
    // Ten charts at once are a long moment for a browser: one is drawn when the reader comes near it.
    const soon = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && setNear(true), { rootMargin: "400px 0px" });
    size.observe(el);
    soon.observe(el);
    eye.observe(el);
    return () => {
      size.disconnect();
      soon.disconnect();
      eye.disconnect();
    };
  }, []);
  return { at, width: near ? width : 0, seen };
}

/** A number that counts up to what it is. */
export function Count({ to, as, go }: { to: number; as: (v: number) => string; go: boolean }) {
  const at = useRef<HTMLSpanElement>(null);
  // Written straight into the page: nothing else of it has to be worked out for each step.
  useLayoutEffect(() => {
    const say = (v: number) => (at.current!.textContent = as(v));
    if (still()) return void say(to);
    if (!go) return void say(0);
    const began = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - began) / 1100);
      say(to * (1 - (1 - t) ** 4));
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [to, go]);
  // The number itself for who cannot see it move, and room for all of it from the start.
  return (
    <span class="count-up">
      <span class="sr">{as(to)}</span>
      <span aria-hidden="true" class="ghost">
        {as(to)}
      </span>
      <span aria-hidden="true" ref={at} />
    </span>
  );
}

export function Card({
  title,
  says,
  wide,
  children,
  key_,
}: {
  title: string;
  says?: string;
  wide?: boolean;
  children: ComponentChildren;
  key_?: [string, string][];
}) {
  return (
    <figure class={`chart plate pad ${wide ? "across" : ""}`}>
      <figcaption>
        <strong>{title}</strong>
        {says && <span class="small quiet">{says}</span>}
      </figcaption>
      {key_ && (
        <p class="legend small">
          {key_.map(([state, name]) => (
            <span key={name} class={`is-${state}`}>
              <i />
              {name}
            </span>
          ))}
        </p>
      )}
      {children}
    </figure>
  );
}

export interface Tipped {
  x: number;
  y: number;
  text: string;
}
/** A drawing with its room, and the words of what the pointer is over. */
export function Stage({
  height,
  label,
  tip,
  none,
  children,
  ...rest
}: {
  height: number;
  label: string;
  tip?: Tipped | undefined;
  /** What to say in place of a chart that would have nothing in it. */
  none?: string | false;
  children: (width: number) => ComponentChildren;
} & Omit<JSX.IntrinsicElements["svg"], "children" | "height" | "label">) {
  const { at, width, seen } = useStage();
  const drawing = useRef<SVGSVGElement>(null);
  const [cast, setCast] = useState<"waits" | "stands">(still() ? "stands" : "waits");
  const ready = seen && width > 0 && !none;
  // Its many marks come on once; after that they are the drawing's own, whatever changes in it.
  useLayoutEffect(() => {
    if (ready && cast === "waits") return play(drawing.current!, () => setCast("stands"));
  }, [ready]);
  const side = tip ? Math.min(Math.max(tip.x, 70), Math.max(70, width - 70)) : 0;
  return (
    <div ref={at} class={`stage ${seen ? "in" : ""} cast-${cast}`} style={{ height: `${height}px` }}>
      {none ? (
        <p class="none">{none}</p>
      ) : (
        width > 0 && (
          <svg {...rest} ref={drawing} width={width} height={height} role="img" aria-label={label}>
            {children(width)}
          </svg>
        )
      )}
      {tip && (
        <p class="tip" style={{ left: `${side}px`, top: `${tip.y}px` }}>
          {tip.text}
        </p>
      )}
    </div>
  );
}

/** Round numbers up an axis, three or four of them. */
export function ticks(most: number): number[] {
  const raw = most / 3;
  const size = 10 ** Math.floor(Math.log10(raw || 1));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * size).find((n) => n >= raw) ?? raw;
  return Array.from({ length: Math.floor(most / step + 1e-9) + 1 }, (_, i) => i * step);
}

const smooth = (n: number) => Math.round(n * 10) / 10;

/** A line over the weeks. Weeks that have nothing are bridged by a faint line, never drawn as zero. */
export function lines(values: (number | null)[], x: (i: number) => number, y: (v: number) => number) {
  let solid = "";
  const bridges: string[] = [];
  let last = -1;
  values.forEach((v, i) => {
    if (v === null) return;
    const at = `${smooth(x(i))} ${smooth(y(v))}`;
    if (last === i - 1 && last >= 0) solid += `L${at}`;
    else {
      if (last >= 0) bridges.push(`M${smooth(x(last))} ${smooth(y(values[last]!))}L${at}`);
      solid += `M${at}`;
    }
    last = i;
  });
  return { solid, bridges };
}
