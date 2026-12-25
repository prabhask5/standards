// The demo: the whole interface over made-up data (world.ts), under a bar that shows, one after the other,
// everything it can look like (scenes.ts).
import { type ComponentType, render } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { forget, wire } from "../api";
import { ICONS } from "../icons";
import { enterDemo, leaveDemo } from "../mode";
import { go } from "../router";
import { Status, toast } from "../ui";
import "./demo.css";
import { look, type Motion, type Theme } from "./look";
import { type Group, scenes } from "./scenes";
import { type How, World } from "./world";

const SEEN = "standards-demo-seen";
const seenBefore = (): string[] => {
  try {
    return JSON.parse(localStorage.getItem(SEEN) ?? "[]") as string[];
  } catch {
    return [];
  }
};

/** /demo while the mode is off. */
export function Switch() {
  return (
    <main class="gate">
      <div class="stack asks">
        <h1>Look around</h1>
        <p>
          This is a dashboard for the CI of a few invented repositories. Press everything: nothing here is real, nothing is saved, and
          nothing reaches GitHub.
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
  render(<Demo App={App} />, root);
}

/** Everything is as it was at the beginning, whatever was pressed since. */
function begin(before?: World) {
  before?.end();
  const world = new World();
  wire.ask = world.ask;
  wire.line = world.line;
  const groups = scenes(world);
  return { world, groups, all: groups.flatMap((g) => g.scenes.map((s) => ({ ...s, key: `${g.name}: ${s.name}` }))) };
}

function Demo({ App }: { App: ComponentType }) {
  const [{ world, groups, all }, setState] = useState(() => begin());
  const [now, setNow] = useState(-1);
  const [turn, setTurn] = useState(0);
  const [listed, setListed] = useState(false);
  const [held, setHeld] = useState(false);
  const [seen, setSeen] = useState(seenBefore);
  const scene = all[now];

  const show = (i: number) => {
    document.querySelector<HTMLDialogElement>("dialog[open]")?.close();
    const next = begin(world);
    const s = next.all[i]!;
    const w = next.world;
    w.be(s.how ?? {});
    s.first?.(w);
    forget();
    setState(next);
    setListed(false);
    setNow(i);
    setTurn((n) => n + 1);
    go(s.to ?? "/");
    window.scrollTo(0, 0);
    setHeld(holds(w.how));
    // (once the page of the scene before is gone, whose buttons may have the same words)
    window.setTimeout(() => void Promise.resolve(s.then?.(w)).then(() => setHeld(holds(w.how))), 60);
    setSeen((had) => {
      const all = had.includes(s.key) ? had : [...had, s.key];
      try {
        localStorage.setItem(SEEN, JSON.stringify(all));
      } catch {
        // then it is known until the page is closed
      }
      return all;
    });
  };
  /** The page stays where it is, and behaves again. */
  const end = () => {
    setNow(-1);
    setListed(false);
    setHeld(false);
    world.signIn();
    world.be({});
    forget();
    setTurn((n) => n + 1);
  };

  // What stands below the bar has to know how tall it is.
  const bar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const eye = new ResizeObserver(() => document.documentElement.style.setProperty("--over", `${bar.current?.offsetHeight ?? 0}px`));
    eye.observe(bar.current!);
    return () => eye.disconnect();
  }, []);

  const label = world.how.pace === "never" || world.how.busy ? "Let it arrive" : "Mend it";
  return (
    <>
      <div class="demo" ref={bar}>
        <div class="demo-bar">
          {scene ? (
            <>
              <button type="button" class="demo-step" aria-label="The one before" disabled={now === 0} onClick={() => show(now - 1)}>
                {ICONS["before"]}
              </button>
              <button type="button" class="demo-name" aria-expanded={listed} onClick={() => setListed(!listed)}>
                <span class="num">{`${now + 1}/${all.length}`}</span>
                <span>{scene.name}</span>
              </button>
              <button
                type="button"
                class="demo-step"
                aria-label="The next one"
                disabled={now === all.length - 1}
                onClick={() => show(now + 1)}
              >
                {ICONS["after"]}
              </button>
            </>
          ) : (
            <p class="demo-word">
              <strong>Demo</strong>
              <span>made-up data, nothing is saved</span>
            </p>
          )}
          {!scene && (
            <button type="button" class="demo-press" aria-expanded={listed} onClick={() => setListed(!listed)}>
              Show…
            </button>
          )}
          <button type="button" class="demo-press" onClick={leaveDemo}>
            Exit
          </button>
        </div>
        {scene && (
          <p class="demo-says">
            {scene.says && <span>{scene.says}</span>}
            {held && (
              <button
                type="button"
                onClick={() => {
                  setHeld(false);
                  world.release();
                }}
              >
                {label}
              </button>
            )}
            <button type="button" onClick={() => show(now)}>
              Again
            </button>
            <button type="button" onClick={end}>
              Look around freely
            </button>
          </p>
        )}
      </div>
      {listed && (
        <List groups={groups} now={now} seen={seen} show={(s) => show(all.findIndex((x) => x.key === s))} close={() => setListed(false)} />
      )}
      <App key={turn} />
      {scene?.shows === "pushes" && <Pushes key={turn} world={world} />}
    </>
  );
}

/** Whether a scene holds something back that can be let go. */
const holds = (how: How) => how.pace === "never" || !!how.busy || !!how.fails || !!how.gone || !!how.refuse || !!how.cut;

function List({
  groups,
  now,
  seen,
  show,
  close,
}: {
  groups: Group[];
  now: number;
  seen: string[];
  show: (key: string) => void;
  close: () => void;
}) {
  let n = 0;
  useEffect(() => {
    document.querySelector(".demo-list [aria-current]")?.scrollIntoView({ block: "center" });
    const on = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  return (
    <aside class="demo-list" aria-label="What there is to see">
      <Looks />
      <p class="small quiet">
        Everything the dashboard can look like. Choose one, or go through them with the arrows. A lit lamp was looked at.
      </p>
      {groups.map((g) => (
        <section key={g.name}>
          <h2>{g.name}</h2>
          <ol>
            {g.scenes.map((s) => {
              const i = n++;
              const key = `${g.name}: ${s.name}`;
              return (
                <li key={key}>
                  <button type="button" aria-current={i === now} onClick={() => show(key)}>
                    <Status of={seen.includes(key) ? "passed" : "none"} text={s.name} />
                    <span class="num small quiet">{i + 1}</span>
                  </button>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </aside>
  );
}

let chosen: { theme: Theme; motion: Motion } = { theme: "", motion: "" };
function Looks() {
  const [now, setNow] = useState(chosen);
  const set = (to: Partial<typeof chosen>) => {
    chosen = { ...now, ...to };
    look(chosen.theme, chosen.motion);
    setNow(chosen);
  };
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

const SIGNS: Record<string, string> = { white_check_mark: "✅", warning: "⚠️", x: "❌" };
/** The pushes as ntfy's app lists them. */
function Pushes({ world }: { world: World }) {
  const at = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    at.current?.showModal();
    at.current?.scrollTo(0, 0); // (the browser goes to the first button)
  }, []);
  return (
    <dialog ref={at} class="pushes">
      <h2>On your phone</h2>
      <ul>
        {world.pushes.map((p) => (
          <li key={p.title}>
            <p class="title">{`${(p.tags ?? []).map((t) => SIGNS[t] ?? t).join("")} ${p.title}`}</p>
            <p class="push">{p.message}</p>
            <p class="links">
              {p.actions.map((a) => (
                <span key={a.label}>{a.label}</span>
              ))}
            </p>
          </li>
        ))}
      </ul>
      <div class="acts">
        <button type="button" class="button" onClick={() => at.current?.close()}>
          Close
        </button>
      </div>
    </dialog>
  );
}
