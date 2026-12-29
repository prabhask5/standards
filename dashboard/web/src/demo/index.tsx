// The demo: the whole interface over made-up data (world.ts), and journeys through it (journeys.ts) that play by
// themselves. It is a mode of this tab, and reaches nothing of the owner's.
import type { Question } from "./apps";
import { device as itsDevice } from "../pages/apps";
import { type ComponentType, render } from "preact";
import { createPortal } from "preact/compat";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { forget, wire } from "../api";
import { dropLock } from "../lock";
import { leaveDemo } from "../mode";
import { keys } from "../passkey";
import { bell } from "../push";
import { address, go, shown } from "../router";
import { silence, toast } from "../ui";
import { app } from "../worker";
import { Bar } from "./bar";
import { setPace, wind } from "./clock";
import "./demo.css";
import { journeys } from "./journeys";
import { undress, wear } from "./look";
import { Hand } from "./play";
import { Player } from "./player";
import { type Push, World } from "./world";

/** No device is asked for a passkey here: it says yes after a moment. */
const device = () => new Promise<unknown>((yes) => window.setTimeout(() => yes({}), 700));
Object.assign(keys, { can: () => true, make: device, use: device, here: device });
app.badge = () => undefined;

// ---- the demo's own layer ----------------------------------------------------------------------------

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
  wind();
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
  // A press of the finger is none of a person's, and only those may copy.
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

function Demo({ App }: { App: ComponentType }) {
  const [turn, setTurn] = useState(0);
  const [, draw] = useState(0);
  const [listed, setListed] = useState(shown() === "/");
  const finger = useRef<HTMLSpanElement>(null);
  const [rung, setRung] = useState<{ n: number; p: Push }>();
  const [asks, setAsks] = useState<Question & { answer: (yes: boolean) => void }>();
  const world = useRef<World | undefined>(undefined);

  /** The page asks this world, and what a device would do is done by it. */
  const take = useCallback((w: World) => {
    world.current?.end();
    world.current = w;
    wire.ask = w.ask;
    wire.live = w.live;
    wire.signal = () => !w.how.lost;
    w.onRing = (p) => setRung((had) => p && { n: (had?.n ?? 0) + 1, p });
    setRung(undefined);
    setAsks(undefined);
    bell.way = () => w.bell.way;
    bell.home = () => w.bell.home;
    const question = (q: Question) => new Promise<boolean>((done) => setAsks({ ...q, answer: (yes) => (setAsks(undefined), done(yes)) }));
    bell.on = async () => {
      const yes = await question(NOTIFY);
      if (!yes) w.bell.way = "refused";
      return yes ? {} : undefined;
    };
    itsDevice.iPhone = () => w.apps.iphone;
    itsDevice.profile = async () => {
      if (await question(PROFILE)) w.after(2600, () => w.apps.adds());
    };
    w.apps.asks = question;
    bell.off = () => Promise.resolve();
    bell.now = () => Promise.resolve(undefined);
    // The page is opened anew.
    w.restart = () => {
      forget();
      setTurn((n) => n + 1);
    };
    app.renew = () => Promise.resolve(w.restart());
  }, []);
  if (!world.current) take(new World());

  const player = useRef<Player | undefined>(undefined);
  player.current ??= new Player({
    journeys: all,
    hand: new Hand(
      () => world.current!,
      () => finger.current,
    ),
    /** Everything is as it was at the beginning, whatever was pressed since. */
    anew: (j) => {
      document.querySelectorAll<HTMLDialogElement>("dialog[open]").forEach((d) => d.close());
      const w = new World();
      take(w);
      wear("light");
      dropLock();
      silence();
      w.going(true);
      j.first?.(w);
      forget();
      go(j.to ?? "/", false, "over");
      window.scrollTo(0, 0);
      setTurn((n) => n + 1);
      return w;
    },
    changed: () => draw((n) => n + 1),
    ended: () => setListed(true),
  });
  const play = player.current;
  const now = play.playing;
  useEffect(() => {
    Object.assign(window, { journeys: play, journeysPace: setPace }); // (for the tests, and for lengths.mjs)
  }, []);
  useEffect(() => void (now ?? undress()), [!now]);

  // A question that closed, or went away with its page, had the layer in it.
  useEffect(() => {
    const eye = new MutationObserver(() => {
      const it = layer.closest("dialog");
      if (!layer.isConnected || (it && !it.open)) lay(home());
    });
    eye.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["open"] });
    return () => eye.disconnect();
  }, []);
  // What is typed meanwhile is not for the page: the space bar is a touch, and nothing else is anything.
  useEffect(() => {
    if (!now) return;
    const typed = (e: KeyboardEvent) => {
      if (!e.isTrusted || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Tab" || (e.target as Element).closest?.(".demo-bar")) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.key === " " && !e.repeat) play.stand(!play.playing?.held);
    };
    window.addEventListener("keydown", typed, true);
    return () => window.removeEventListener("keydown", typed, true);
  }, [!now]);

  const begin = (journey: number, part?: number) => {
    setListed(false);
    play.start(journey, part);
  };
  return (
    <>
      <App key={turn} />
      {rung && <Rings key={rung.n} p={rung.p} done={() => setRung(undefined)} />}
      {asks && <System key={asks.title} of={asks} />}
      {createPortal(
        <>
          <span class="finger" ref={finger} />
          {now ? (
            <>
              <button
                type="button"
                class="demo-pane"
                aria-label={now.held ? "Go on, on the page" : "Stand still, on the page"}
                tabIndex={-1}
                onClick={() => play.stand(!now.held)}
              >
                <span data-on={now.held || undefined}>Touch to go on</span>
              </button>
              <Card now={now.card} />
              <Bar player={play} playing={now} says={all[now.journey]!.steps[play.at()]!.says} />
            </>
          ) : (
            <>
              {listed && <List begin={begin} close={() => setListed(false)} />}
              <div class="demo-slip" role="region" aria-label="The demo">
                <span>Demo</span>
                <button type="button" class="show" aria-expanded={listed} onClick={() => setListed(!listed)}>
                  {listed ? "Close" : "Journeys"}
                </button>
                <button type="button" class="out" onClick={leaveDemo}>
                  Exit
                </button>
              </div>
            </>
          )}
        </>,
        layer,
      )}
    </>
  );
}

/** Lies over the page while it is brought to where it goes on, and for a moment longer. */
function Card({ now }: { now: { name: string; says: string } | undefined }) {
  const last = useRef(now);
  last.current = now ?? last.current; // (what it said is there while it goes)
  const it = last.current;
  return (
    <div class="demo-card" data-on={now ? "" : undefined} aria-hidden={!now}>
      {it && (
        <div>
          <h1>{it.name}</h1>
          <hr />
          <p>{it.says}</p>
        </div>
      )}
    </div>
  );
}

function List({ begin, close }: { begin: (journey: number, part?: number) => void; close: () => void }) {
  const at = useRef<HTMLElement>(null);
  const left = Player.left();
  useEffect(() => at.current?.focus({ preventScroll: true }), []);
  return (
    <section class="demo-list" ref={at} tabIndex={-1} aria-label="Journeys" onKeyDown={(e) => e.key === "Escape" && close()}>
      <h1>Journeys</h1>
      <p>All of standards, as you would come by it. They play by themselves. Touch the page, and it stands still.</p>
      <button type="button" class="button main" onClick={() => begin(0)}>
        Play all
      </button>
      {left && (
        <button type="button" class="button" onClick={() => begin(left.journey, left.part)}>
          {`Go on with ${left.journey + 1}, ${all[left.journey]!.name}`}
        </button>
      )}
      <ol class="plate">
        {all.map((j, i) => (
          <li key={j.id}>
            <button type="button" onClick={() => begin(i)}>
              <b>{i + 1}</b>
              <span>
                {j.name}
                <small>{j.says}</small>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** A notification as an iPhone shows it over whatever is open. It stays until it is tapped, or put away by the story. */
function Rings({ p, done }: { p: Push; done: () => void }) {
  return (
    <button
      type="button"
      class="rings"
      onClick={() => {
        done();
        if (p.go) toast(`The demo stays here. This opens ${new URL(p.go.url).host}.`);
        else go(p.link, false, "over");
      }}
    >
      <img src={address("/icon-192.png")} alt="" width="40" height="40" />
      <span>
        <b>{p.title}</b>
        <time>now</time>
        <span>{p.text}</span>
      </span>
    </button>
  );
}

const NOTIFY: Question = {
  title: "“standards” Would Like to Send You Notifications",
  text: "Notifications may include alerts, sounds, and icon badges.",
  no: "Don’t Allow",
  yes: "Allow",
};
const PROFILE: Question = {
  title: "This website is trying to download a configuration profile. Do you want to allow this?",
  no: "Ignore",
  yes: "Allow",
};

/** What the system asks. Here nobody asks it: it is drawn. */
function System({ of: { title, text, no, yes, answer } }: { of: Question & { answer: (yes: boolean) => void } }) {
  const at = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => at.current!.showModal(), []);
  return (
    <dialog class="system" ref={at} onCancel={(e) => (e.preventDefault(), answer(false))}>
      <h2>{title}</h2>
      {text && <p>{text}</p>}
      <div>
        <button type="button" onClick={() => answer(false)}>
          {no}
        </button>
        <button type="button" onClick={() => answer(true)}>
          {yes}
        </button>
      </div>
    </dialog>
  );
}
