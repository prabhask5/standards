// The demo: the whole interface over made-up data (world.ts), and journeys through it (journeys.ts) with a guide at
// the foot of the screen. A journey is one story: what is done in it stays done, and it goes on when whoever looks
// presses Next, or does themselves what is marked.
import { dropLock } from "../lock";
import { type ComponentType, render } from "preact";
import { createPortal } from "preact/compat";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import { forget, wire } from "../api";
import { ICONS } from "../icons";
import { enterDemo, leaveDemo } from "../mode";
import { hurry } from "../motion";
import { keys } from "../passkey";
import { go, shown } from "../router";
import { toast } from "../ui";
import "./demo.css";
import { journeys } from "./journeys";
import { choice, dress, type Motion, type Theme, undress } from "./look";
import { Hand, inRoom, type Journey, type Part, partsOf, room, targetOf } from "./play";
import { always, keep, read, tab } from "./store";
import { World } from "./world";

/** No device is asked for a passkey here: it says yes after a moment. */
const device = () => new Promise<unknown>((yes) => window.setTimeout(() => yes({}), 700));
Object.assign(keys, { can: () => true, make: device, use: device, here: device });

/** /demo while the mode is off. */
export function Switch() {
  return (
    <main class="gate">
      <div class="stack asks">
        <h1>Look around</h1>
        <p>
          This is a dashboard for the CI of a few invented repositories. Walk through it step by step, or press everything yourself: nothing
          here is real, nothing is saved, and nothing reaches GitHub.
        </p>
        <p class="quiet">It stays on in this browser until you leave it: every page of the dashboard opens here meanwhile.</p>
        <div class="acts">
          <button type="button" class="button main" onClick={enterDemo}>
            Open the demo
          </button>
        </div>
      </div>
    </main>
  );
}

// ---- what is remembered ------------------------------------------------------------------------------

interface Kept {
  /** The step each journey was left at, and those that were gone through. */
  at: Record<string, number>;
  done: string[];
}
const KEPT = "standards-demo-journeys";
const NOW = "standards-demo-now"; // the journey that goes on in this tab, also after it is loaded again
// ---- the guide's own layer ---------------------------------------------------------------------------

/** Lies over everything, a question of the page too: whatever is under an open question cannot be pressed, so the
 *  layer goes into it for as long as it is open. */
const layer = document.createElement("div");
layer.className = "demo-layer";
layer.popover = "manual";
function lay(over: HTMLElement): void {
  if (layer.isConnected && layer.parentElement === over && layer.matches(":popover-open")) return;
  if (layer.isConnected && layer.matches(":popover-open")) layer.hidePopover();
  over.append(layer);
  layer.showPopover();
}
const home = () => document.querySelector<HTMLDialogElement>("dialog[open]") ?? document.body;

export function start(App: ComponentType, root: HTMLElement): void {
  // It has invented addresses only, some of which are somebody's on GitHub.
  document.addEventListener(
    "click",
    (e) => {
      const a = (e.target as Element).closest?.("a");
      if (!a?.href || a.origin === location.origin) return;
      e.preventDefault();
      toast(`The demo stays here. This opens ${a.host || "the app"}.`);
    },
    true,
  );
  // A press that the guide shows is none of a person's, and only those may copy.
  if (navigator.clipboard) navigator.clipboard.writeText = () => Promise.resolve();
  const open = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () {
    open.call(this);
    lay(this);
  };
  // What is pressed in the layer is not pressed in the question it lies in.
  for (const what of ["click", "pointerdown"] as const) layer.addEventListener(what, (e) => e.stopPropagation());
  render(<Demo App={App} />, root);
  lay(document.body);
}

const all = journeys();

interface Now {
  j: Journey;
  step: number;
  /** Which part of the step is next. */
  part: number;
}

function Demo({ App }: { App: ComponentType }) {
  const world = useRef<World>(undefined as unknown as World);
  const [turn, setTurn] = useState(0);
  const [now, setNow] = useState<Now>();
  const [busy, setBusy] = useState<"" | "hand" | "way">("");
  const [plays, setPlays] = useState(false);
  const [listed, setListed] = useState(false);
  const [kept, setKept] = useState(() => read<Kept>(always, KEPT, { at: {}, done: [] }));
  const finger = useRef<HTMLSpanElement>(null);
  const hand = useMemo(
    () =>
      new Hand(
        () => world.current,
        () => finger.current,
      ),
    [],
  );
  const latest = useRef({ now, busy });
  latest.current = { now, busy };

  /** Everything is as it was at the beginning, whatever was pressed since. */
  const anew = useCallback((j?: Journey, to = "/") => {
    world.current?.end();
    document.querySelectorAll<HTMLDialogElement>("dialog[open]").forEach((d) => d.close());
    const w = new World();
    world.current = w;
    wire.ask = w.ask;
    wire.live = w.live;
    undress();
    dropLock();
    w.restart = () => setTurn((n) => n + 1);
    if (j) w.going(true);
    j?.first?.(w);
    forget();
    go(j?.to ?? to, false, "over");
    window.scrollTo(0, 0);
    setTurn((n) => n + 1);
    return w;
  }, []);
  if (!world.current) {
    const w = new World();
    world.current = w;
    wire.ask = w.ask;
    wire.live = w.live;
  }

  const stand = (j: Journey, step: number) => {
    world.current.holds = !j.steps[step]!.plays;
    setNow({ j, step, part: 0 });
    latest.current.now = { j, step, part: 0 };
    keep(tab, NOW, { id: j.id, step });
    setKept((had) => {
      const last = step === j.steps.length - 1;
      const to = { at: { ...had.at, [j.id]: last ? 0 : step }, done: last && !had.done.includes(j.id) ? [...had.done, j.id] : had.done };
      keep(always, KEPT, to);
      return to;
    });
  };

  /** To a step of a journey, by the way that leads there: at once, and unseen. */
  const to = async (j: Journey, step: number) => {
    setListed(false);
    setBusy("way");
    latest.current.busy = "way";
    document.documentElement.dataset["demoWay"] = "";
    hurry(true);
    const w = anew(j);
    w.fast = true;
    if (step) {
      await hand.rest();
      for (let i = 0; i < step && world.current === w; i++) {
        for (const p of partsOf(j.steps[i])) {
          if ("tap" in p && p.leaves) continue;
          if (!(await hand.do(p))) console.error(`The way of “${j.name}” ends at step ${i + 1}: ${what(p)} is not there.`);
          await hand.rest();
        }
        if (j.steps[i + 1]?.plays && i + 1 < step) {
          w.finish();
          await hand.rest();
        }
      }
    }
    if (world.current !== w) return;
    w.fast = false;
    hurry(false);
    stand(j, step);
    delete document.documentElement.dataset["demoWay"];
    setBusy("");
    latest.current.busy = "";
  };

  /** What is left of this step is done, and the next one is there. */
  const on = async (from?: number, retried = false) => {
    const { now, busy } = latest.current;
    if (!now || busy) return;
    const { j, step } = now;
    const w = world.current;
    const parts = partsOf(j.steps[step]);
    setBusy("hand");
    latest.current.busy = "hand";
    if (j.steps[step]!.plays && w.busy && from === undefined) {
      w.finish(); // to its end, which is looked at before it goes on
      await hand.rest();
      setBusy("");
      latest.current.busy = "";
      return;
    }
    for (let i = from ?? now.part; i < parts.length; i++) {
      const p = parts[i]!;
      // Whoever does it themselves goes on doing so: only what happens elsewhere comes by itself.
      if (from !== undefined && !("then" in p)) {
        setNow({ j, step, part: i });
        setBusy("");
        latest.current = { now: { j, step, part: i }, busy: "" };
        return;
      }
      if ("tap" in p && p.leaves) keep(tab, NOW, { id: j.id, step: step + 1 });
      if (!(await hand.do(p))) {
        console.error(`“${j.name}”, step ${step + 1}: ${what(p)} is not there.`);
        // Somebody went elsewhere meanwhile: the way is gone once more, and then this.
        setBusy("");
        latest.current.busy = "";
        await to(j, step);
        if (!retried) await on(undefined, true);
        return;
      }
      if (world.current !== w) return;
      await hand.rest();
    }
    setBusy("");
    latest.current.busy = "";
    if (step + 1 < j.steps.length) stand(j, step + 1);
    else {
      // It is over: the list has the next one.
      keep(tab, NOW, null);
      setNow(undefined);
      setListed(true);
    }
  };
  const act = useRef(on);
  act.current = on;

  // Whoever does what is marked has gone on by that.
  useEffect(() => {
    let digits = 0;
    let told = false; // (a choice is told twice, as input and as change)
    const did = (is: (p: Part) => boolean) => {
      const { now, busy } = latest.current;
      if (!now || busy || told) return;
      const parts = partsOf(now.j.steps[now.step]);
      const i = parts.findIndex((p, n) => n >= now.part && is(p));
      if (i < 0) return;
      digits = 0;
      if ("tap" in parts[i]! && parts[i].leaves) keep(tab, NOW, { id: now.j.id, step: now.step + 1 });
      told = true;
      window.setTimeout(() => {
        told = false;
        void act.current(i + 1);
      }, 0);
    };
    const click = (e: MouseEvent) => {
      if (!e.isTrusted || layer.contains(e.target as Node)) return;
      const key = (e.target as Element).closest(".keys button");
      if (key && /^\d$/.test(key.textContent ?? "")) digits++;
      did((p) => ("tap" in p ? !!targetOf(p)?.contains(e.target as Node) : "pad" in p && digits >= p.pad.length));
    };
    const change = (e: Event) => {
      if (!e.isTrusted) return;
      const it = e.target as HTMLInputElement | HTMLSelectElement;
      did((p) =>
        "choose" in p
          ? targetOf(p) === it && [it.value, (it as HTMLSelectElement).selectedOptions?.[0]?.text].includes(p.to)
          : "type" in p && targetOf(p) === it && (it.type === "file" || it.value === p.text),
      );
    };
    // A page scrolls by itself, too, when it gets shorter: only what a hand, a wheel or a key set going counts.
    let own = 0;
    const moves = (e: Event) => e.isTrusted && !layer.contains(e.target as Node) && (own = Date.now());
    let resting = 0;
    const scroll = () => {
      if (Date.now() - own > 400) return;
      own = Date.now(); // (it glides on for a while)
      window.clearTimeout(resting);
      resting = window.setTimeout(() => {
        did((p) => {
          if (!("see" in p)) return false;
          const at = targetOf(p)?.getBoundingClientRect().top ?? -1;
          return at >= -8 && at < innerHeight * 0.4;
        });
      }, 160);
    };
    const popped = (e: PopStateEvent) => e.isTrusted && window.setTimeout(() => did((p) => "tap" in p && p.tap === ".back"), 0);
    document.addEventListener("click", click, true);
    document.addEventListener("change", change, true);
    document.addEventListener("input", change, true);
    const OWN = ["wheel", "touchmove", "pointerdown", "keydown"] as const;
    for (const what of OWN) window.addEventListener(what, moves, { passive: true, capture: true });
    window.addEventListener("scroll", scroll, { passive: true });
    window.addEventListener("popstate", popped);
    return () => {
      document.removeEventListener("click", click, true);
      document.removeEventListener("change", change, true);
      document.removeEventListener("input", change, true);
      for (const what of OWN) window.removeEventListener(what, moves, { capture: true });
      window.removeEventListener("scroll", scroll);
      window.removeEventListener("popstate", popped);
    };
  }, []);

  // Something goes on by itself: Next says when it has ended.
  const step = now?.j.steps[now.step];
  useEffect(() => {
    if (!step?.plays) return setPlays(false);
    setPlays(world.current.busy);
    const t = window.setInterval(() => setPlays(world.current.busy), 200);
    return () => window.clearInterval(t);
  }, [step, turn]);

  // The first time, and after the page was loaded again in the middle of one.
  useEffect(() => {
    const was = read<{ id: string; step: number } | null>(tab, NOW, null);
    const j = all.find((x) => x.id === was?.id);
    if (j && was) void to(j, Math.min(was.step, j.steps.length - 1));
    else if (shown() === "/") setListed(true);
  }, []);

  // A question that closed, or went away with its page, had the layer in it.
  useEffect(() => {
    const eye = new MutationObserver(() => {
      const it = layer.closest("dialog");
      if (!layer.isConnected || (it && !it.open)) lay(home());
    });
    eye.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["open"] });
    return () => eye.disconnect();
  }, []);

  const freely = () => {
    keep(tab, NOW, null);
    setListed(false);
    setNow(undefined);
    anew();
  };

  return (
    <>
      <App key={turn} />
      {createPortal(
        <>
          {now && !busy && !listed && step && <Mark part={partsOf(step)[now.part]} />}
          {step?.shows === "pushes" && !busy && !listed && <Pushes world={world.current} />}
          <span class="finger" ref={finger} />
          <Guide
            now={now}
            busy={busy}
            plays={plays}
            next={() => void on()}
            before={() => now && void to(now.j, now.step - 1)}
            again={() =>
              now &&
              void to(now.j, Math.max(0, now.step - 1)).then(() => {
                if (now.step > 0) window.setTimeout(() => void act.current(), 350);
              })
            }
            list={() => setListed(true)}
          />
          {listed && (
            <Journeys
              kept={kept}
              now={now}
              open={(j, n) => void to(j, n)}
              close={now ? () => setListed(false) : undefined}
              freely={freely}
            />
          )}
        </>,
        layer,
      )}
    </>
  );
}

const what = (p: Part): string => ("tap" in p ? String(p.tap) : JSON.stringify(p));

/** At the foot of the screen: what is to be seen, and on to the next. */
function Guide({
  now,
  busy,
  plays,
  next,
  before,
  again,
  list,
}: {
  now: Now | undefined;
  busy: string;
  plays: boolean;
  next: () => void;
  before: () => void;
  again: () => void;
  list: () => void;
}) {
  const at = useRef<HTMLElement>(null);
  const [folded, setFolded] = useState(false);
  useLayoutEffect(() => {
    const eye = new ResizeObserver(() => document.documentElement.style.setProperty("--guide", `${at.current?.offsetHeight ?? 0}px`));
    eye.observe(at.current!);
    return () => eye.disconnect();
  }, []);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (!now || (e.target as Element).closest?.("input, select, textarea")) return;
      if (e.key === "ArrowRight") next();
      if (e.key === "ArrowLeft" && now.step > 0 && !busy) before();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });
  if (!now)
    return (
      <aside class="guide free" ref={at} aria-label="Demo">
        <p>
          <strong>Demo</strong> <span>made-up data</span>
        </p>
        <button type="button" class="next" onClick={list}>
          Journeys
        </button>
        <button type="button" onClick={leaveDemo}>
          Exit
        </button>
      </aside>
    );
  const { j, step } = now;
  const s = j.steps[step]!;
  const last = step === j.steps.length - 1;
  return (
    <aside class={`guide ${folded ? "folded" : ""}`} ref={at} aria-label="Guide">
      <div class="way" style={{ "--way": (step + 1) / j.steps.length }} />
      {!folded && (
        <p key={`${j.id} ${step}`} class="says-now" aria-live="polite">
          {s.says}
        </p>
      )}
      <div class="does">
        <button type="button" aria-label="The step before" disabled={!step || !!busy} onClick={before}>
          {ICONS["before"]}
        </button>
        <button type="button" aria-label="Show it again" disabled={!step || !!busy} onClick={again}>
          {ICONS["again"]}
        </button>
        <button type="button" aria-label={folded ? "Show the words" : "Hide the words"} onClick={() => setFolded(!folded)}>
          {ICONS[folded ? "up" : "down"]}
        </button>
        <button type="button" class="which" onClick={list}>
          <span>{j.name}</span>
          <span class="num">{`${step + 1} of ${j.steps.length}`}</span>
        </button>
        <button type="button" class={`next ${plays ? "plays" : ""}`} disabled={!!busy} onClick={next}>
          {busy ? <i class="dots" aria-label="It goes on" /> : plays ? "Skip ahead" : (s.next ?? (last ? "Done" : "Next"))}
        </button>
      </div>
    </aside>
  );
}

/** Where the next step begins: a ring round it, or which way it lies. */
function Mark({ part }: { part: Part | undefined }) {
  const ring = useRef<HTMLSpanElement>(null);
  const [way, setWay] = useState<"" | "up" | "down">("");
  useEffect(() => {
    if (!part || "then" in part) return setWay("");
    let it: HTMLElement | undefined;
    let looked = 0;
    let frame = 0;
    const draw = (t: number) => {
      frame = requestAnimationFrame(draw);
      if (t - looked > 200) {
        looked = t;
        it = targetOf(part);
        if (it?.matches(".what > a")) it = it.closest<HTMLElement>(".entry")!; // all of it can be pressed
        const r = it?.getBoundingClientRect();
        const there = !!it && inRoom(it);
        const says = document.querySelector<HTMLElement>("#app .says .toast")?.offsetHeight ?? 0;
        document.documentElement.style.setProperty("--says", `${says && says + 10}px`);
        setWay(
          !it || !r || ("see" in part ? r.top >= 0 && r.top < innerHeight * 0.4 : there)
            ? ""
            : r.top < room().top
              ? "up"
              : "see" in part && scrollY + innerHeight > document.documentElement.scrollHeight - 4
                ? "" // it cannot come any higher
                : "down",
        );
      }
      const el = ring.current;
      if (!el) return;
      const on = !!it?.isConnected && !("see" in part) && inRoom(it);
      el.style.opacity = on ? "1" : "0";
      if (!on || !it) return;
      const r = it.getBoundingClientRect();
      const round = parseFloat(getComputedStyle(it).borderRadius) || 6;
      Object.assign(el.style, {
        translate: `${r.left - 5}px ${r.top - 5}px`,
        width: `${r.width + 10}px`,
        height: `${r.height + 10}px`,
        borderRadius: `${Math.min(round, r.height / 2) + 5}px`,
      });
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [part]);
  if (!part || "then" in part) return null;
  return (
    <>
      <span class="ring" ref={ring} />
      {way && (
        <span class="further" aria-hidden="true">
          {ICONS[way]}
          {way === "down" ? "Further down" : "Further up"}
        </span>
      )}
    </>
  );
}

function Journeys({
  kept,
  now,
  open,
  close,
  freely,
}: {
  kept: Kept;
  now: Now | undefined;
  open: (j: Journey, step: number) => void;
  close: (() => void) | undefined;
  freely: () => void;
}) {
  const [shown, setShown] = useState(now?.j.id ?? "");
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    document.documentElement.dataset["demoList"] = "";
    box.current?.querySelector('[aria-current="step"]')?.scrollIntoView({ block: "center" });
    const on = (e: KeyboardEvent) => e.key === "Escape" && close?.();
    window.addEventListener("keydown", on);
    return () => {
      delete document.documentElement.dataset["demoList"];
      window.removeEventListener("keydown", on);
    };
  }, []);
  const next = all.find((j) => !kept.done.includes(j.id));
  return (
    <section class="walks" ref={box} aria-label="Journeys">
      <div>
        <header>
          <h1>Walk through it</h1>
          <p>
            Each journey is one story. It goes on when you press Next, or when you press yourself what is marked. Everything the dashboard
            can show is in one of them.
          </p>
        </header>
        <ol>
          {all.map((j, i) => {
            const at = kept.at[j.id] ?? 0;
            const is = now?.j.id === j.id;
            return (
              <li key={j.id} class={is ? "is" : ""}>
                <div class="walk">
                  <span class={`lamp-of ${kept.done.includes(j.id) ? "done" : at ? "begun" : ""}`}>{i + 1}</span>
                  <div>
                    <h2>{j.name}</h2>
                    <p>{j.says}</p>
                  </div>
                </div>
                <p class="acts">
                  <button
                    type="button"
                    class={`button ${(now ? is : j === next) ? "main" : ""}`}
                    onClick={() => (is && close ? close() : open(j, at))}
                  >
                    {is ? "Go on" : at ? `Go on at step ${at + 1}` : kept.done.includes(j.id) ? "Walk it again" : "Begin"}
                  </button>
                  {(at > 0 || is) && (
                    <button type="button" class="button" onClick={() => open(j, 0)}>
                      From the start
                    </button>
                  )}
                  <button
                    type="button"
                    class="steps-of"
                    aria-expanded={shown === j.id}
                    onClick={() => setShown(shown === j.id ? "" : j.id)}
                  >
                    {`${j.steps.length} steps`}
                  </button>
                </p>
                {shown === j.id && (
                  <ol class="steps">
                    {j.steps.map((s, n) => (
                      <li key={n}>
                        <button type="button" aria-current={is && now?.step === n ? "step" : undefined} onClick={() => open(j, n)}>
                          <span class="num">{n + 1}</span>
                          <span>{s.says}</span>
                        </button>
                      </li>
                    ))}
                  </ol>
                )}
              </li>
            );
          })}
        </ol>
        <Looks />
        <p class="acts foot">
          <button type="button" class="button" onClick={freely}>
            Look around freely
          </button>
          <button type="button" class="button" onClick={leaveDemo}>
            Leave the demo
          </button>
        </p>
      </div>
      {close && (
        <button type="button" class="shut" aria-label="Close" onClick={close}>
          {ICONS["close"]}
        </button>
      )}
    </section>
  );
}

function Looks() {
  const [now, setNow] = useState(choice);
  const set = (to: Partial<typeof now>) => setNow(dress(to));
  return (
    <div class="pair">
      <label class="field">
        Colours
        <select value={now.theme} onChange={(e) => set({ theme: e.currentTarget.value as Theme })}>
          <option value="">As the device</option>
          <option value="light">Light</option>
          <option value="dark">Dark</option>
        </select>
      </label>
      <label class="field">
        Motion
        <select value={now.motion} onChange={(e) => set({ motion: e.currentTarget.value as Motion })}>
          <option value="">As the device</option>
          <option value="full">All of it</option>
          <option value="less">Less</option>
        </select>
      </label>
    </div>
  );
}

/** The pushes as the phone shows them. */
function Pushes({ world }: { world: World }) {
  return (
    <div class="pushes" role="region" aria-label="On your phone">
      <ul>
        {world.pushes.map((p, i) => (
          <li key={p.title} style={{ "--i": Math.min(i, 8) }}>
            <p class="title">{p.title}</p>
            <p class="push">{p.message}</p>
            <p class="links">
              {p.actions.map((a) => (
                <span key={a.label}>{a.label}</span>
              ))}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
