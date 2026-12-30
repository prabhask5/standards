// The bar of a journey: what is happening, the keys of a music player, and the line, which is how far it is. It lies
// over the page and takes no room of it. Folded it is the demo's dot (sign.tsx), with the line as a thin ring in it.
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { still } from "../motion";
import { real } from "./clock";
import { type Box, boxAt, cornerAt, ease, farAt, FOLD_MS, LINE_ROOM, partAt, pieces, type Shape } from "./line";
import type { Player, Playing } from "./player";
import { Dot } from "./sign";
import { keep, read } from "./store";

/** It stays as it was from one journey to the next. */
const FOLDED = "standards-demo-folded";
/** How quickly the line gets to where it should be, when it is somewhere else. */
const CATCH_UP_MS = 160;
/** At rest the line is a pixel further every second or so, and need not be drawn for every frame. */
const REST_MS = 90;

export function Bar({ player, playing, says }: { player: Player; playing: Playing; says: string }) {
  const root = useRef<HTMLDivElement>(null);
  const [folded, setFolded] = useState(() => read(FOLDED, false));
  /** The part under the finger that is drawn along the line. */
  const [under, setUnder] = useState<number>();
  /** Going back goes to the one before: only right after the beginning. */
  const [early, setEarly] = useState(true);
  const line = useRef({ fold: folded ? 1 : 0, to: folded ? 1 : 0, shown: -1, drag: undefined as number | undefined });
  const shape = useRef<Shape | undefined>(undefined);
  const { parts } = player;
  const part = player.part();

  useLayoutEffect(() => {
    line.current.to = folded ? 1 : 0;
    keep(FOLDED, folded);
  }, [folded]);

  useLayoutEffect(() => {
    const bar = root.current!;
    const box = bar.querySelector("rect")!;
    const face = bar.querySelector<HTMLElement>(".face")!;
    let last = 0;
    let before = real.now();
    let frame = 0;
    const measureUp = () => {
      const at = (what: string): Box => {
        const e = bar.querySelector<HTMLElement>(what)!;
        return { x: e.offsetLeft, y: e.offsetTop, w: e.offsetWidth, h: e.offsetHeight };
      };
      const dot = bar.querySelector(".demo-dot i")!.getBoundingClientRect();
      const { left, top } = bar.getBoundingClientRect();
      shape.current = { bar: at(".face"), ring: { x: dot.left - left, y: dot.top - top, w: dot.width, h: dot.height }, corner: 14 };
      last = 0;
    };
    const set = (e: Element, name: string, value: string) => e.getAttribute(name) !== value && e.setAttribute(name, value);
    const draw = () => {
      frame = real.frame(draw);
      const at = line.current;
      const time = real.now();
      const passed = time - before;
      before = time;
      const far = at.drag ?? player.far();
      if (at.shown < 0) at.shown = far;
      const apart = far - at.shown;
      const moves = at.fold !== at.to || at.drag !== undefined || Math.abs(apart) > 0.004;
      if (!moves && time - last < REST_MS) return;
      // (The last of the way at once, or it would be on its way for ever.)
      at.shown =
        at.drag ?? (Math.abs(apart) < 2e-4 ? far : at.shown + apart * (1 - Math.exp(-(moves ? passed : time - last) / CATCH_UP_MS)));
      last = time;
      const step = passed / FOLD_MS;
      at.fold = still() ? at.to : at.to > at.fold ? Math.min(at.to, at.fold + step) : Math.max(at.to, at.fold - step);
      const e = ease(at.fold);
      const form = shape.current!;
      const { x, y, w, h } = boxAt(form, e);
      for (const [name, value] of Object.entries({ x, y, width: w, height: h, rx: cornerAt(form, e) })) set(box, name, value.toFixed(2));
      face.style.opacity = String(Math.max(0, 1 - e * 4));
      face.style.visibility = e > 0.4 ? "hidden" : "";
      face.style.transform =
        e > 0 ? `translate(${x + w / 2 - form.bar.x - form.bar.w / 2}px,${y - form.bar.y}px) scale(${w / form.bar.w})` : "";
      const ends = player.ends();
      const held = at.drag === undefined ? -1 : partAt(ends, at.drag);
      const drawn = bar.querySelectorAll<SVGPathElement>(".line path");
      pieces(form, e, ends, at.shown).forEach(({ all, done }, i) => {
        const [below, above] = [drawn[i * 2], drawn[i * 2 + 1]];
        if (!below || !above) return;
        const thick = String((i === held ? 11 : 6) * (1 - e) + 1.5 * e);
        set(below, "d", all);
        set(above, "d", done);
        set(below, "stroke-width", thick);
        set(above, "stroke-width", thick);
      });
      const sign = bar.querySelector<SVGPathElement>(".stands")!;
      set(sign, "transform", `translate(${x + w / 2} ${y + h / 2}) scale(${form.ring.w / 50})`);
      sign.style.opacity = player.playing?.held && e > 0.9 ? "1" : "0";
      setEarly(player.early("journey"));
    };
    measureUp();
    draw();
    window.addEventListener("resize", measureUp);
    return () => {
      window.removeEventListener("resize", measureUp);
      real.cancel(frame);
    };
  }, []);
  // (Whoever uses the keyboard goes on with the bar where it is now.)
  const first = useRef(true);
  useEffect(() => {
    if (!first.current) root.current?.querySelector<HTMLElement>(folded ? ".demo-dot" : ".fold")?.focus({ preventScroll: true });
    first.current = false;
  }, [folded]);

  const drag = (e: PointerEvent) => {
    const far = farAt(shape.current!, e.clientX);
    line.current.drag = far;
    setUnder(partAt(player.ends(), far));
  };
  const letGo = (goes: boolean) => {
    const { drag } = line.current;
    line.current.drag = undefined;
    setUnder(undefined);
    if (goes && drag !== undefined) player.goTo(partAt(player.ends(), drag));
  };
  return (
    <div class="demo-bar" ref={root} role="region" aria-label="The journey">
      <svg aria-hidden="true">
        <rect />
        <g class="line">{parts.flatMap(({ name }) => [<path key={`${name}-all`} />, <path key={`${name}-done`} class="done" />])}</g>
        <path class="stands" d="M-3.5-7v14l10.5-7z" />
      </svg>
      <div class="face" inert={folded}>
        <div class="said-row">
          <p aria-live="polite">
            <span key={under === undefined ? `${playing.journey} ${player.at()}` : `part ${under}`}>
              {under === undefined ? says : parts[under]?.name}
            </span>
          </p>
          <Key name="Collapse" kind="fold" sign={FOLDS} does={() => setFolded(true)} />
          <Key name="Stop the journey" sign="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4M15 8l4 4-4 4M19 12H9" does={() => player.stop()} />
        </div>
        <div class="keys-row">
          <Key
            name="The journey before"
            sign="M5 5v14M19 5 9 12l10 7z"
            off={playing.journey === 0 && early}
            does={() => player.back("journey")}
          />
          <Key name="The part before" sign="M15 5l-7 7 7 7" off={part === 0} does={() => player.back("part")} />
          <Key
            name={playing.held ? "Go on" : "Stand still"}
            sign={playing.held ? "M8 5v14l11-7z" : "M8 5v14M16 5v14"}
            does={() => player.stand(!playing.held)}
          />
          <Key name="The next part" sign="M9 5l7 7-7 7" off={part + 1 >= parts.length} does={() => player.next("part")} />
          <Key name="The next journey" sign="M5 5l10 7-10 7zM19 5v14" off={player.isLast()} does={() => player.next("journey")} />
        </div>
        <div
          class="along"
          style={{ height: `${LINE_ROOM}px` }}
          role="slider"
          tabIndex={0}
          aria-label="Where the journey is"
          aria-valuemin={1}
          aria-valuemax={parts.length}
          aria-valuenow={part + 1}
          aria-valuetext={parts[part]?.name}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag(e);
          }}
          onPointerMove={(e) => line.current.drag !== undefined && drag(e)}
          onPointerUp={() => letGo(true)}
          onPointerCancel={() => letGo(false)}
          onKeyDown={({ key }) => {
            if (key === "ArrowLeft") player.goTo(Math.max(0, part - 1));
            if (key === "ArrowRight" && part + 1 < parts.length) player.next("part");
          }}
        />
      </div>
      <Dot name="Open the bar" off={!folded} press={() => setFolded(false)} />
    </div>
  );
}

/** Two arrows that go into each other. */
export const FOLDS = "M20 4l-6 6M14 5v5h5M4 20l6-6M10 19v-5H5";

export function Key({ name, sign, does, kind, off }: { name: string; sign: string; does: () => void; kind?: string; off?: boolean }) {
  return (
    <button type="button" class={kind} aria-label={name} title={name} disabled={off} onClick={does}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={sign} />
      </svg>
    </button>
  );
}
