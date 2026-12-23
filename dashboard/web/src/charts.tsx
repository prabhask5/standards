// The drawings of the metrics page. Each draws itself once, when it comes on the screen, and again when it is
// about something else; with reduced motion it is simply there.
import type { ComponentChildren, JSX } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

export const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** An element's width, and whether it has been on the screen. */
export function useStage() {
  const at = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = at.current!;
    const size = new ResizeObserver(() => setWidth(el.clientWidth));
    const eye = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && setSeen(true), { threshold: 0.2 });
    size.observe(el);
    eye.observe(el);
    return () => {
      size.disconnect();
      eye.disconnect();
    };
  }, []);
  return { at, width, seen };
}

/** A number that counts up to what it is. */
export function Count({ to, as, go }: { to: number; as: (v: number) => string; go: boolean }) {
  const [v, setV] = useState(still() ? to : 0);
  useEffect(() => {
    if (!go || still()) return setV(to);
    const began = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - began) / 1100);
      setV(to * (1 - (1 - t) ** 4));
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
      <span aria-hidden="true">{as(v)}</span>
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
  children,
  ...rest
}: {
  height: number;
  label: string;
  tip?: Tipped | undefined;
  children: (width: number) => ComponentChildren;
} & Omit<JSX.IntrinsicElements["svg"], "children" | "height" | "label">) {
  const { at, width, seen } = useStage();
  const side = tip ? Math.min(Math.max(tip.x, 70), Math.max(70, width - 70)) : 0;
  return (
    <div ref={at} class={`stage ${seen ? "in" : ""}`} style={{ height: `${height}px` }}>
      {width > 0 && (
        <svg {...rest} width={width} height={height} role="img" aria-label={label}>
          {children(width)}
        </svg>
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
