// The drawings of the metrics page. Each draws itself once, when it comes on the screen, and again when it is
// about something else; with reduced motion it is simply there.
import { type ComponentChildren, createContext, type JSX, type RefObject } from "preact";
import { useContext, useEffect, useLayoutEffect, useReducer, useRef, useState } from "preact/hooks";
import { play } from "./cast";
import { glide, still } from "./motion";

/** What all the drawings are about: the time and the repository. When that changes each draws itself anew, in the place
 *  it has: nothing of the page is taken down for it. */
export const About = createContext("");

/** What an answer to another question makes higher or lower goes there in one movement. `at` holds the parts. */
export function useGlides<T extends HTMLElement>(parts: string) {
  const at = useRef<T>(null);
  const about = useContext(About);
  const was = useRef({ about, high: [] as number[] });
  const all = () => [...(at.current?.querySelectorAll<HTMLElement>(parts) ?? [])];
  // Measured before anything of the new answer is on the page, and once for all.
  if (was.current.about !== about) was.current = { about, high: still() ? [] : all().map((el) => el.offsetHeight) };
  useLayoutEffect(() => {
    const { high } = was.current;
    const now = high.length ? all().map((el) => [el, el.offsetHeight] as const) : [];
    if (now.length === high.length) now.forEach(([el, to], i) => glide(el, high[i]!, to));
    was.current.high = [];
  }, [about]);
  return at;
}

/** An element's width, and whether it has been on the screen. */
export function useStage() {
  const at = useRef<HTMLDivElement>(null);
  const about = useContext(About);
  const [width, setWidth] = useState(0);
  const [, again] = useReducer((n: number) => n + 1, 0);
  const here = useRef({ near: false, seen: false }); // where it is just now
  const been = useRef({ about, near: false, seen: false });
  // Of another question's answer only what is on the screen is drawn at once: the rest waits for its reader again.
  if (been.current.about !== about) been.current = { about, ...here.current };
  useEffect(() => {
    const el = at.current!;
    const size = new ResizeObserver(() => setWidth(el.clientWidth));
    const comes = (what: "near" | "seen", enough: number) => (e: IntersectionObserverEntry[]) => {
      const last = e.at(-1)!;
      here.current[what] = last.isIntersecting;
      if (been.current[what] || last.intersectionRatio < enough || !last.isIntersecting) return;
      been.current[what] = true;
      again(0);
    };
    const eye = new IntersectionObserver(comes("seen", 0.2), { threshold: [0, 0.2] });
    // Ten charts at once are a long moment for a browser: one is drawn when the reader comes near it.
    const soon = new IntersectionObserver(comes("near", 0), { rootMargin: "400px 0px" });
    size.observe(el);
    soon.observe(el);
    eye.observe(el);
    return () => {
      size.disconnect();
      soon.disconnect();
      eye.disconnect();
    };
  }, []);
  const { near, seen } = been.current;
  return { at, width: near ? width : 0, seen, been, here };
}

/** What was drawn goes softly while what is drawn now comes, so that no moment is empty. */
export function useGoes(drawing: RefObject<SVGSVGElement | null>, { been, here }: Pick<ReturnType<typeof useStage>, "been" | "here">) {
  useLayoutEffect(() => {
    const about = been.current.about;
    return () => {
      const old = drawing.current;
      if (!old || been.current.about === about || !here.current.seen || still()) return;
      const goes = old.cloneNode(true) as SVGSVGElement;
      goes.classList.add("goes");
      goes.ariaHidden = "true";
      old.parentElement!.append(goes);
      goes.animate({ opacity: [1, 0] }, { duration: 180, easing: "ease-out", fill: "forwards" }).onfinish = () => goes.remove();
    };
  }, []);
}

/** A number that counts up to what it is, and from there to what it is next. */
export function Count({ to, as, go }: { to: number; as: (v: number) => string; go: boolean }) {
  const at = useRef<HTMLSpanElement>(null);
  const shown = useRef(0);
  const begun = useRef(false);
  // Written straight into the page: nothing else of it has to be worked out for each step.
  useLayoutEffect(() => {
    const say = (v: number) => {
      shown.current = v;
      const text = as(v);
      if (at.current && at.current.textContent !== text) at.current.textContent = text; // (the page may be gone meanwhile)
    };
    if (still()) return void say(to);
    if (!go && !begun.current) return void say(0);
    const from = shown.current;
    const long = begun.current ? 500 : 1100;
    begun.current = true;
    if (from === to) return void say(to);
    const began = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - began) / long);
      say(t < 1 ? from + (to - from) * (1 - (1 - t) ** 4) : to);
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
  const stage = useStage();
  const { at, width, seen } = stage;
  const side = tip ? Math.min(Math.max(tip.x, 70), Math.max(70, width - 70)) : 0;
  return (
    <div ref={at} class={`stage ${seen ? "in" : ""}`} style={{ height: `${height}px` }}>
      {none ? (
        <p class="none">{none}</p>
      ) : (
        width > 0 && (
          <Drawing key={stage.been.current.about} {...rest} stage={stage} width={width} height={height} role="img" aria-label={label}>
            {children(width)}
          </Drawing>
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

function Drawing({
  stage,
  children,
  ...rest
}: { stage: ReturnType<typeof useStage>; children: ComponentChildren } & Omit<JSX.IntrinsicElements["svg"], "children">) {
  const drawing = useRef<SVGSVGElement>(null);
  const [cast, setCast] = useState<"waits" | "stands">(still() ? "stands" : "waits");
  useGoes(drawing, stage);
  // Its many marks come on once; after that they are the drawing's own, whatever changes in it.
  useLayoutEffect(() => {
    if (stage.seen && cast === "waits") return play(drawing.current!, () => setCast("stands"));
  }, [stage.seen]);
  return (
    <svg {...rest} ref={drawing} class={`drawing cast-${cast}`}>
      {children}
    </svg>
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
