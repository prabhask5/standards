import DOMPurify from "dompurify";
import { type ComponentChildren, type JSX, toChildArray } from "preact";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import { ICONS } from "./icons";
import { heardAt } from "./kept";
import { BASE } from "./mode";
import { EASE, glide, hurries, lower, pulls, raise, still, useMelts } from "./motion";
import { address, back, behind, go, inHere, Link } from "./router";
import {
  call,
  type Detail,
  type Failure,
  type Going,
  type Job,
  type Refused,
  type Run,
  type State,
  useData,
  useNewer,
  useReach,
  hurryUp,
} from "./api";
import { Reading } from "./loading";
import words from "./words.json";
import { app } from "./worker";
import { narrow } from "./width";

export const short = (repo: string) => repo.slice(repo.lastIndexOf("/") + 1);

const WORDS: Record<string, string> = words.state;

export function Status({ of, text }: { of: State | string; text?: string }) {
  return (
    <span class={`state is-${of}`}>
      <span class="lamp" aria-hidden="true" />
      <span>{text ?? WORDS[of] ?? of}</span>
    </span>
  );
}

const units = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const UNITS: [Intl.RelativeTimeFormatUnit, number, number][] = [
  ["minute", 60, 60],
  ["hour", 3600, 24],
  ["day", 86400, 30],
  ["month", 86400 * 30, 12],
];
export function ago(when: string | undefined): string {
  if (!when || when.startsWith("0001")) return "never";
  const s = (new Date(when).getTime() - Date.now()) / 1000;
  if (Math.abs(s) < 60) return "just now";
  // (by what is said, and not by what it was made of: 59 minutes and a half are an hour and not 60 minutes)
  for (const [unit, size, most] of UNITS) {
    const n = Math.round(s / size);
    if (Math.abs(n) < most) return units.format(n, unit);
  }
  return units.format(Math.round(s / (86400 * 365)), "year");
}

export function lasted(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 90) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const m = Math.round(seconds / 60);
  return m < 90 ? `${m} min` : `${(m / 60).toFixed(1)} h`;
}

export function Time({ at }: { at: string | undefined }) {
  if (!at || at.startsWith("0001")) return null;
  return (
    <time dateTime={at} title={new Date(at).toLocaleString()}>
      {ago(at)}
    </time>
  );
}

/** A message at the foot of the page. */
export interface Says {
  t: string;
  /** One line more, smaller. */
  s?: string;
  /** What can be done about it. */
  a?: string;
  act?: () => unknown;
  /** What the button says meanwhile, where that takes a moment. */
  doing?: string;
  /** How long it stays; without it, until something is done or it is put away. */
  ms?: number;
  /** A line shows how long that is. */
  line?: boolean;
  /** It can be put away. */
  x?: boolean;
  lamp?: "lost" | "good" | "bad";
  /** There is one of these at most: a later one takes its place. */
  key?: string;
  /** What is said of how things are, and of nothing that was just done: every other one goes before it. */
  last?: boolean;
}
// (kept here: something can be said before there is a place for it)
let waiting: Said[] = [];
let draw: (all: Said[]) => void = () => undefined;
const hear = (change: (now: Said[]) => Said[]) => draw((waiting = change(waiting)));
interface Said extends Says {
  n: number;
}
let count = 0;
export const tell = (m: Says) =>
  hear((now) => {
    const others = now.filter((x) => (!m.key || x.key !== m.key) && !(hurries() && x.ms));
    return m.last ? [{ ...m, n: ++count }, ...others] : [...others, { ...m, n: ++count }];
  });
/** How many things were said by now. */
export const said = () => count;
/** Nothing is said any more; or, of the first so many, nothing that goes by itself. */
export const silence = (first?: number) => hear((now) => (first === undefined ? [] : now.filter((x) => !x.ms || x.n > first)));
export const untell = (key: string) => hear((now) => now.filter((x) => x.key !== key));
export const toast = (t: string) => tell({ t, ms: 4000 });
/** Something was refused, and is as it was. */
export const refused = (e: unknown, again?: () => unknown) =>
  tell({
    ...((e as Refused).code === "late"
      ? { t: "No answer yet.", s: "It may be done all the same. Look before you try again." }
      : { t: "That was not done.", s: (e as Refused).status ? (e as Error).message : "Nothing was changed." }),
    lamp: "bad",
    x: true,
    key: "refused",
    ...(again ? { a: "Try again", act: again } : { ms: 6000 }),
  });

/** One at a time; the next one waits. One that stays until something is done steps aside for one that does not. */
export function Toast() {
  const [all, setAll] = useState(waiting);
  const [leaves, setLeaves] = useState(0);
  const [works, setWorks] = useState(0);
  const newer = useNewer();
  useEffect(() => {
    draw = setAll;
    setAll(waiting);
    return () => void (draw = () => undefined);
  }, []);
  useEffect(() => {
    if (newer) tell({ t: "A new version is ready.", a: "Reload", doing: "Loading it…", act: app.renew, x: true, key: "version" });
    else untell("version");
  }, [newer]);
  const now = all.find((m) => m.ms) ?? all.at(-1);
  const gone = (m: Said) => hear((now) => now.filter((x) => x.n !== m.n));
  const did = useRef(0);
  const leave = (m: Said) => {
    setLeaves(m.n);
    window.setTimeout(() => gone(m), still() ? 0 : 180);
  };
  useEffect(() => {
    if (!now?.ms || works === now.n) return;
    const t = window.setTimeout(() => leave(now), now.ms);
    return () => window.clearTimeout(t);
  }, [now?.n, works]);
  return (
    <div class="messages" role="status" aria-live="polite">
      {now && (
        <div key={now.n} class={`toast ${now.lamp ?? ""} ${leaves === now.n ? "leaves" : ""}`}>
          <p>
            {now.t}
            {now.s && <small>{now.s}</small>}
          </p>
          {now.a && (
            <button
              type="button"
              class={`act ${works === now.n ? "busy" : ""}`}
              aria-busy={works === now.n}
              onClick={() => {
                if (did.current === now.n) return; // (one that is just leaving still counts)
                did.current = now.n;
                const work = now.act?.();
                if (!(work instanceof Promise)) return leave(now);
                setWorks(now.n);
                void work.catch(() => undefined).then(() => leave(now));
              }}
            >
              {works === now.n ? (now.doing ?? now.a) : now.a}
            </button>
          )}
          {now.x && works !== now.n && (
            <button type="button" class="off" aria-label="Put it away" onClick={() => leave(now)}>
              {ICONS["close"]}
            </button>
          )}
          {now.line && works !== now.n && <i class="runs-out" style={{ animationDuration: `${now.ms}ms` }} />}
        </div>
      )}
    </div>
  );
}

/** Where something would be and is not: what that means, and what makes it come. A page is never blank, because
 *  a blank page looks broken. */
export function Empty({ title, children }: { title: string; children?: ComponentChildren }) {
  return (
    <div class="empty">
      <p class="title">{title}</p>
      {children && <p class="quiet">{children}</p>}
    </div>
  );
}

/** A list that is asked another question keeps what it had, and shows at once that the answer is on its way. */
export function Asking({
  old,
  error,
  again,
  children,
}: {
  old: boolean;
  error: string;
  again: () => unknown;
  children: ComponentChildren;
}) {
  return (
    <>
      {old && error && (
        <div class="note bad">
          <p>{error}</p>
          <Press go={async () => again()} doing="Asking…">
            Try again
          </Press>
        </div>
      )}
      <div class={old && !error ? "answers asking" : "answers"} aria-busy={old && !error}>
        {children}
      </div>
    </>
  );
}

/** Once, in Safari on an iPhone: only from the Home Screen can it ring. */
export function offerHome(): void {
  const SAID = `standards-home-said${BASE}`;
  try {
    if (localStorage.getItem(SAID)) return;
    localStorage.setItem(SAID, "1");
    tell({ t: "Keep standards as an app.", s: "Share, then Add to Home Screen.", x: true, key: "home" });
  } catch {
    // a browser that keeps nothing would be told every time
  }
}

/** What is said while the server is not there, and how old everything is that is shown. */
export function Away() {
  const said = useRef<string>("here");
  const at = () => new Date(heardAt.get()).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  const say = (now: string) => {
    if (now === said.current) return;
    const before = said.current;
    said.current = now;
    untell("server");
    if (now === "lost")
      tell({
        t: "No signal.",
        s: `You see it as it was ${ago(new Date(heardAt.get()).toISOString()).replace("just now", "a moment ago")}.`,
        lamp: "lost",
        ms: 4000,
        key: "signal",
      });
    else if (now === "away")
      tell({
        t: "Your server isn’t answering.",
        s: `Nothing is lost. It keeps trying. This is from ${at()}.`,
        lamp: "lost",
        a: "Try now",
        doing: "Trying…",
        act: () => {
          hurryUp();
          said.current = "asked"; // (still nothing: it is said again)
          return call("GET", "instance").catch(() => say("away"));
        },
        key: "server",
        last: true,
      });
    else if (before !== "asked" || !document.hidden)
      tell({ t: "Back online.", s: "Everything is new again.", lamp: "good", ms: 4000, key: "signal" });
  };
  const reach = useReach();
  useEffect(() => say(reach), [reach]);
  useEffect(() => () => untell("server"), []);
  return reach === "lost" ? <p class="pill">No signal, as of {at()}</p> : null;
}

/** A list that somebody is reading does not move: what comes on top of it waits, and a message says so. */
export function useSteady<T>(all: T[] | undefined, id: (x: T) => string, about: string, more: (n: number) => string): T[] | undefined {
  const held = useRef<{ about: string; ids: string[] } | undefined>(undefined);
  const [, look] = useState(0);
  let shown = all;
  let waits = 0;
  if (all) {
    const h = held.current;
    if (h?.about === about && window.scrollY > TOP) {
      const now = new Map(all.map((x) => [id(x), x]));
      const had = new Set(h.ids);
      const older = all.slice(all.findLastIndex((x) => had.has(id(x))) + 1); // (asked for at the foot of it)
      shown = [...h.ids.flatMap((i) => now.get(i) ?? []), ...older];
      waits = all.length - shown.length;
    }
    held.current = { about, ids: shown!.map(id) };
  }
  const release = () => {
    held.current = undefined;
    look((n) => n + 1);
  };
  useEffect(() => {
    if (!waits) return untell("more");
    tell({
      t: more(waits),
      a: "Show",
      x: true,
      key: "more",
      act: () => {
        window.scrollTo({ top: 0, behavior: still() ? "auto" : "smooth" });
        release();
      },
    });
    const on = () => window.scrollY <= TOP && release();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, [waits]);
  useEffect(() => () => untell("more"), []);
  return shown;
}
const TOP = 120;

/** Why nothing can be pressed: what is sent later than it was meant is wrong. */
export function useOff(): string | undefined {
  const reach = useReach();
  return reach === "here" ? undefined : reach === "lost" ? "There is no signal." : "Your server isn’t answering.";
}

/** A button whose work takes a moment: it says so from the press on, and cannot be pressed twice. */
export function Press({
  go,
  doing,
  kind = "",
  off: not,
  children,
}: {
  go: () => Promise<unknown>;
  doing: string;
  kind?: "main" | "danger" | "wide" | "small" | "";
  /** Why it cannot be pressed yet. */
  off?: string | undefined;
  children: ComponentChildren;
}) {
  const [busy, setBusy] = useState(false);
  const press = async () => {
    untell("refused"); // (something else is done now)
    setBusy(true);
    try {
      await go();
    } catch (e) {
      refused(e, () => void press());
    } finally {
      setBusy(false);
    }
  };
  const none = useOff();
  const off = not ?? none;
  const said = useSaid(busy);
  return (
    <button
      type="button"
      class={`button ${kind} ${said ? "busy" : ""}`}
      disabled={busy || said || !!off}
      title={off}
      aria-busy={busy || said}
      onClick={() => void press()}
    >
      {said ? doing : children}
    </button>
  );
}

/** A button that does something on GitHub: asks first where that cannot be taken back, says that it is being
 *  done and what happened, and cannot be pressed twice. */
export function Act<T>({
  path,
  body,
  method = "POST",
  doing,
  done,
  title,
  ask,
  yes,
  after,
  undo,
  by,
  kind = "",
  small,
  off: not,
  children,
}: {
  path: string;
  body?: unknown;
  method?: string;
  /** What the button says until GitHub has answered. */
  doing: string;
  /** What is said once it is done, if anything. */
  done: string;
  /** The question, where the button's own words with a question mark are not enough. */
  title?: string;
  /** What will happen, where that cannot be undone. */
  ask?: ComponentChildren;
  /** What the button of that says, where it is not what this one says. */
  yes?: string;
  /** Gets what the dashboard answered: how the thing is now. */
  after?: (now: T) => void;
  /** What takes it back, where something does: then it is done at once, and can be undone for a moment. */
  undo?: { path: string; body?: unknown };
  /** How it is done, where that is not one call: then it works with no signal, too. */
  by?: () => Promise<unknown>;
  kind?: "main" | "danger" | "";
  small?: boolean;
  /** Why it cannot be pressed now: it stays in its place, greyed out. */
  off?: string;
  children: ComponentChildren;
}) {
  const [busy, setBusy] = useState(false);
  const said = useSaid(busy);
  const none = useOff();
  const off = not ?? (by ? undefined : none);
  const dialog = useRef<HTMLDialogElement>(null);
  // What was asked stays as it was while its sheet goes: the page may know the answer before that.
  const doingIt = useRef(false); // (at once, and not with the next drawing: a second press can come before that)
  const [asked, setAsked] = useState<{ ask: ComponentChildren; yes: ComponentChildren; title: ComponentChildren }>();
  const it = asked ?? { ask, yes: yes ?? children, title: title ?? <>{children}?</> };
  const go = async () => {
    if (doingIt.current) return;
    doingIt.current = true;
    untell("refused");
    setAsked(it);
    lower(dialog.current);
    setBusy(true);
    try {
      const now = by ? ((await by()) as T) : await call<T>(method, path, body);
      acted();
      if (undo)
        tell({
          t: done,
          a: "Undo",
          doing: "Undoing…",
          ms: 6000,
          line: true,
          act: () =>
            call<T>("POST", undo.path, undo.body).then(
              (now) => {
                acted();
                after?.(now);
              },
              (e) => refused(e),
            ),
        });
      else if (done) toast(done);
      after?.(now);
    } catch (e) {
      refused(e, () => void go());
    } finally {
      doingIt.current = false;
      setBusy(false);
    }
  };
  return (
    <>
      <button
        type="button"
        class={`button ${kind} ${small ? "small" : ""} ${said ? "busy" : ""}`}
        disabled={busy || said || !!off}
        aria-busy={busy || said}
        title={off}
        onClick={() => {
          setAsked(undefined);
          if (ask) raise(dialog.current!);
          else void go();
        }}
      >
        {said ? doing : children}
      </button>
      {ask && (
        <Sheet at={dialog} title={it.title}>
          {it.ask}
          <div class="acts">
            <button type="button" class="button sure" onClick={() => dialog.current?.dataset["leaves"] === undefined && void go()}>
              {it.yes}
            </button>
            <button type="button" class="button" onClick={() => lower(dialog.current)}>
              Stay
            </button>
          </div>
        </Sheet>
      )}
    </>
  );
}

/** What is asked before something happens: a sheet from below on a phone, which a finger can pull down again. */
export function Sheet({
  at,
  title,
  children,
}: {
  at: { current: HTMLDialogElement | null };
  title: ComponentChildren;
  children: ComponentChildren;
}) {
  return (
    <dialog
      ref={at}
      tabIndex={-1}
      onCancel={(e) => {
        e.preventDefault();
        lower(at.current);
      }}
      onClick={(e) => e.target === at.current && lower(at.current)}
    >
      <div class="in-sheet">
        <header onPointerDown={pulls}>
          <h2>{title}</h2>
        </header>
        {children}
      </div>
    </dialog>
  );
}

/** On a phone, out of a thing to where it was opened from. */
export function Back() {
  return (
    <button type="button" class="back" onClick={back}>
      {ICONS["before"]}
      <span>{behind()}</span>
    </button>
  );
}

// Where the line under each row of tabs is, so that it goes on from there on the page that takes the row over.
const under = new Map<string, { x: number; w: number }>();
/** Parts of a page beside each other. The line under the chosen one goes to the next. */
export function Tabs<T extends string>({ of, now, choose }: { of: [T, string][]; now: T; choose: (to: T) => void }) {
  const row = useRef<HTMLDivElement>(null);
  const which = of[0]![0];
  const [at, setAt] = useState(under.get(which));
  const names = of.map(([, name]) => name).join();
  useLayoutEffect(() => {
    const put = () => {
      const tab = row.current?.querySelector<HTMLElement>('[aria-selected="true"]');
      if (!tab) return;
      const to = { x: tab.offsetLeft, w: tab.offsetWidth };
      under.set(which, to);
      setAt(to);
    };
    put();
    void document.fonts.ready.then(put);
    window.addEventListener("resize", put);
    return () => window.removeEventListener("resize", put);
  }, [now, names]);
  return (
    <div class="tabs" role="tablist" ref={row}>
      {of.map(([id, name]) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={now === id}
          onClick={(e) => {
            e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
            if (now !== id) choose(id);
          }}
        >
          {name}
        </button>
      ))}
      {at && <i style={{ transform: `translateX(${at.x}px) scaleX(${at.w})` }} />}
    </div>
  );
}

const SOON = 200; // ms: what is done by then is not worth a word
const LONG = 450; // ms that a word stays, once it is there
/** Whether to say that something is being done. An answer that comes at once would only make the words flicker. */
export function useSaid(busy: boolean): boolean {
  const [said, setSaid] = useState(false);
  const since = useRef(0);
  useEffect(() => {
    if (busy === said) return;
    const wait = busy ? SOON : Math.max(0, LONG - (Date.now() - since.current));
    const timer = window.setTimeout(() => {
      since.current = Date.now();
      setSaid(busy);
    }, wait);
    return () => window.clearTimeout(timer);
  }, [busy, said]);
  return said;
}

/** What is there only while something is on: it makes its room in one movement, and gives it back so. */
export function Room({ when, children }: { when: boolean; children: ComponentChildren }) {
  const at = useRef<HTMLDivElement>(null);
  const [there, setThere] = useState(when);
  const was = useRef(when);
  const last = useRef(children);
  if (when) last.current = children;
  if (when && !there) setThere(true);
  useLayoutEffect(() => {
    if (was.current === when) return;
    was.current = when;
    const el = at.current;
    const moves = el && glide(el, when ? 0 : el.offsetHeight, when ? undefined : 0);
    if (when) return;
    const gone = () => {
      if (was.current) return; // (it was wanted again meanwhile)
      if (el) el.style.display = "none";
      setThere(false);
    };
    if (moves) moves.onfinish = gone;
    else gone();
  }, [when, there]);
  if (!there) return null;
  return (
    <div class="room" ref={at} inert={!when}>
      {last.current}
    </div>
  );
}

/** What the chosen tab holds. The next one is drawn under it while it goes. Its `key` says which it is. */
export function Tabbed({ children }: { children: ComponentChildren }) {
  const at = useRef<HTMLDivElement>(null);
  useMelts(at);
  return <div ref={at}>{children}</div>;
}

/** A part that is read by itself and may not be there at all, so that nothing is said while it is read: it comes softly.
 *  With `there` it was known already, and is simply there. */
export function Late({ there, children, ...rest }: { there: boolean; children: ComponentChildren } & JSX.IntrinsicElements["section"]) {
  const [had] = useState(there);
  if (!there) return null;
  return (
    <section {...rest} class={`${rest.class ?? ""} ${had ? "" : "late"}`}>
      {children}
    </section>
  );
}

/** The name of a test or a file, which breaks where it has a joint and not inside a word. */
export const Soft = ({ text }: { text: string }) => (
  <>
    {text.split(/(?<=::|[_/.])(?=[^_/.:\s])/).map((part, i) =>
      i ? (
        <>
          <wbr />
          {part}
        </>
      ) : (
        part
      ),
    )}
  </>
);

/** A text of a repository that may name pull requests (#7): those of them the dashboard shows are links. */
export function Named({ repo, text, pulls = [] }: { repo: string; text: string; pulls?: number[] }) {
  if (!pulls.length) return <>{text}</>;
  return (
    <>
      {text
        .split(/(?<![\w/&#-])#(\d+)\b/)
        .map((part, i) =>
          i % 2 === 0 ? part : pulls.includes(+part) ? <Link to={`/pulls/${repo}/${part}`}>{`#${part}`}</Link> : `#${part}`,
        )}
    </>
  );
}

/** What somebody wrote on GitHub, as GitHub renders it: links, pictures, tables, task lists. The server has
 *  put the dashboard's own address on what it has a page for: that opens here, and the rest in another tab. */
export function Prose({ html }: { html: string }) {
  const clean = useMemo(
    () =>
      DOMPurify.sanitize(html, {
        FORBID_TAGS: ["style", "form"],
        FORBID_ATTR: ["id", "name"],
        ADD_ATTR: ["target"],
        RETURN_DOM_FRAGMENT: true,
      }),
    [html],
  );
  const at = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const copy = clean!.cloneNode(true) as DocumentFragment;
    copy.querySelectorAll("a").forEach((a) => {
      if (a.origin === location.origin && !a.hash && /^\/(pulls|runs|repos)\//.test(a.pathname)) {
        const to = a.pathname + a.search;
        a.href = location.origin + address(to);
        a.removeAttribute("target");
        a.onclick = (e) => {
          if (!inHere(e)) return;
          e.preventDefault();
          go(to);
        };
      } else Object.assign(a, { target: "_blank", rel: "noreferrer" });
    });
    copy.querySelectorAll("img").forEach((i) => (i.loading = "lazy"));
    copy.querySelectorAll("input").forEach((i) => (i.disabled = true));
    at.current?.replaceChildren(copy);
  }, [clean]);
  return <div class="prose" ref={at} />;
}

/** One thing of a list, laid out the same wherever it is: what it is, where it belongs, how it stands,
 *  what can be done, and when. On a wide screen how it stands and what can be done have columns of their own. */
export function Entry({
  to,
  href,
  pick,
  picked,
  icon,
  title,
  lines,
  state,
  act,
  when,
}: {
  /** A picture before it. */
  icon?: ComponentChildren;
  to?: string;
  href?: string;
  /** It chooses what the page shows below. */
  pick?: () => void;
  picked?: boolean;
  title: string;
  /** What is said under the title: beside each other on a wide screen, a line each on a phone. */
  lines: ComponentChildren[];
  state?: ComponentChildren;
  act?: ComponentChildren;
  /** Comes last on a phone, below what can be done. */
  when?: ComponentChildren;
}) {
  const at = useRef<HTMLLIElement>(null);
  useGlow(at);
  return (
    <li ref={at} class={`entry ${act ? "has-act" : ""}`}>
      <div class={icon ? "what with-icon" : "what"}>
        {icon}
        <div>
          {to ? (
            <Link to={to} class="plain title">
              <Soft text={title} />
            </Link>
          ) : href ? (
            <a href={href} class="plain title">
              <Soft text={title} />
            </a>
          ) : pick ? (
            <button type="button" class="title" aria-pressed={picked} onClick={pick}>
              <Soft text={title} />
            </button>
          ) : (
            <p class="title">{title}</p>
          )}
          <p class="under">
            {lines.filter(Boolean).map((l, i) => (
              <span key={i}>{l}</span>
            ))}
            {when && <span class="wide-only">{when}</span>}
          </p>
        </div>
      </div>
      {state && <div class="how">{state}</div>}
      {act && <div class="act">{act}</div>}
      {when && <p class="when narrow-only">{when}</p>}
    </li>
  );
}

let mine = 0;
/** What changes on the page now was done here. */
const acted = () => (mine = Date.now());
/** What changes somewhere else says so in its place: the row fades in once. */
function useGlow(at: { current: HTMLElement | null }) {
  const was = useRef<string | undefined>(undefined);
  useEffect(() => {
    const now = at.current?.querySelector(".how")?.textContent ?? undefined;
    const before = was.current;
    was.current = now;
    if (before === undefined || now === before || Date.now() - mine < 4000 || still() || document.hidden) return;
    at.current!.classList.remove("glows");
    void at.current!.offsetWidth; // (so that it begins again)
    at.current!.classList.add("glows");
  });
}

const MANY = 60;
/** A list of them. When one goes, the others close the gap; what is new comes in. */
export function Entries({ children, hidden, wide }: { children: ComponentChildren; hidden?: boolean; wide?: boolean }) {
  const at = useRef<HTMLUListElement>(null);
  useGaps(at);
  return (
    <ul class={`plate entries${wide ? " wide-acts" : ""}`} ref={at} hidden={hidden}>
      {children}
    </ul>
  );
}
/** A list of settings, which moves the same way. It stays when its last row goes, so that this is seen, too; one that never had a row is not there. */
export function Rows({ children }: { children: ComponentChildren }) {
  const at = useRef<HTMLUListElement>(null);
  const any = useRef(false);
  any.current ||= toChildArray(children).length > 0;
  useGaps(at, true);
  if (!any.current) return null;
  return (
    <ul class="plate settings" ref={at}>
      {children}
    </ul>
  );
}
function useGaps(at: { current: HTMLUListElement | null }, empties = false): void {
  const was = useRef<{ tall: number; tops: Map<Element, number> } | undefined>(undefined);
  useLayoutEffect(() => {
    const list = at.current;
    if (!list) return;
    const all = [...list.children] as HTMLElement[];
    const before = was.current;
    const tops = new Map<Element, number>(all.map((e) => [e, e.offsetTop]));
    const tall = list.offsetHeight;
    was.current = { tall, tops };
    if (!before?.tall || (!tall && !empties) || still() || all.length > MANY || document.hidden) return;
    const same = all.length === before.tops.size && all.every((e) => before.tops.has(e));
    if (same) return;
    const kept = all.filter((e) => before.tops.has(e));
    if (!kept.length && !(empties && !all.length)) return; // another question was asked: it is another list
    if (Math.abs(tall - before.tall) < 900) glide(list, before.tall, tall);
    for (const e of all) {
      const from = before.tops.get(e);
      const by = from === undefined ? 0 : from - tops.get(e)!;
      if (from === undefined)
        e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, delay: 140, easing: "ease-out", fill: "backwards" });
      else if (by) e.animate([{ translate: `0 ${by}px` }, { translate: "0 0" }], { duration: 300, easing: EASE });
    }
  });
}

/** The end of a list that has more: it is asked for before the reader gets there. */
export function More({ shown, total, more, busy }: { shown: number; total: number; more: () => void; busy: boolean }) {
  const at = useRef<HTMLButtonElement>(null);
  const next = useRef(more);
  next.current = more;
  useEffect(() => {
    if (shown >= total || !at.current) return;
    const eye = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && next.current(), { rootMargin: "800px 0px" });
    eye.observe(at.current);
    return () => eye.disconnect();
  }, [shown, total]);
  if (shown >= total) return null;
  return (
    <p class="more">
      <button type="button" class={`button ${busy ? "busy" : ""}`} aria-busy={busy} ref={at} onClick={more}>
        {busy ? "Reading more…" : `Show more: ${(total - shown).toLocaleString()} left`}
      </button>
    </p>
  );
}

/** Words beside each other with a small dot between them. */
export const Dotted = ({ children }: { children: ComponentChildren[] }) => (
  <span class="dotted">
    {children.filter(Boolean).map((c, i) => (
      <span key={i}>{c}</span>
    ))}
  </span>
);

export function Command({ text }: { text: string }) {
  return (
    <div class="command">
      <code>
        <Soft text={text} />
      </code>
      <button
        type="button"
        class="button"
        onClick={() =>
          navigator.clipboard.writeText(text).then(
            () => toast("Copied."),
            () => toast("This browser does not let the page copy."),
          )
        }
      >
        Copy
      </button>
    </div>
  );
}

const jobName = (name: string) => name.slice(name.lastIndexOf(" / ") + 1).replace(/^\/? ?/, "");

/** A job of an earlier attempt that did not run again: GitHub lists it once more, made after it had ended. */
const kept = (j: Job) => !!j.ended && new Date(j.ended) < new Date(j.queued);

/** How a job stands, the same in the line and in its own row. GitHub knows only its end: what its suites wrote
 *  down says whether a test failed or standards could not go on. In a run that standards held up, nothing of
 *  the repository's failed: a job of it that ended badly was held up too. */
export function jobStands(j: Job, run: State): State {
  const suites = j.suites ?? [];
  if (suites.some((s) => s.tests.some((t) => t.verdict === "failed" || t.verdict === "timed-out"))) return "failed";
  if (suites.some((s) => s.steps.some((x) => !x.ok))) return "standards";
  return run === "standards" && (j.state === "failed" || j.state === "cancelled") ? "standards" : j.state;
}

/** How long a run took, or has taken so far. One that was started again is timed from then on. */
export function took(r: Run): number {
  const from = new Date(r.attempt > 1 ? r.started : r.created).getTime();
  return ((r.ended ? new Date(r.ended).getTime() : Date.now()) - from) / 1000;
}

/** A name that has no room: what is in its brackets tells it from the others (restore (fedora, 3)). */
function cut(name: string, most: number): string {
  if (name.length <= most) return name;
  const it = /\((.+)\)$/.exec(name)?.[1] ?? name;
  return it.length > most ? `${it.slice(0, most - 1).trimEnd()}…` : it;
}
const SEEN = 0.5; // pixels in a second that one sees moving
/** The line: each job over the run's time. A thin rail while it waits for a runner, a train while it
 *  runs. What a person sees at once is where the time went, and where it stopped. */
export function Line({ jobs: all, of, live, tall = false }: { jobs: Job[]; of: State; live: boolean; tall?: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!live) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [live]);
  const jobs = all.filter((j) => !kept(j)); // they were before the time that is drawn
  if (!jobs.length) return null;
  const at = (s: string | undefined) => (s ? new Date(s).getTime() : now);
  const from = Math.min(...jobs.map((j) => at(j.queued)));
  const to = Math.max(from + 60_000, ...jobs.map((j) => at(j.ended)));
  const rowH = tall ? 22 : 9;
  const small = narrow();
  const left = tall ? (small ? 90 : 150) : 0;
  const W = small ? 360 : 1000;
  const x = (t: number) => left + ((t - from) / (to - from)) * (W - left);
  const H = jobs.length * rowH;
  const minutes = (to - from) / 60_000;
  const step = [1, 2, 5, 10, 15, 30, 60].find((s) => minutes / s <= (small ? 4 : 8)) ?? 120;
  return (
    <svg
      class={(W - left) / ((to - from) / 1000) < SEEN ? "line slow" : "line"}
      viewBox={`0 0 ${W} ${H + (tall ? 22 : 0)}`}
      role="img"
      aria-label={`${jobs.length} jobs over ${lasted((to - from) / 1000)}`}
    >
      {jobs.map((j, i) => {
        const y = i * rowH + rowH / 2;
        // One that ended without a machine has waited all its time: a hollow bar.
        const never = !j.started && !!j.ended;
        const start = j.started ? at(j.started) : never ? at(j.queued) : now;
        const end = at(j.ended);
        const stands = jobStands(j, of);
        return (
          <g key={j.id} class={`is-${stands}`}>
            {tall && (
              <text x="0" y={y + 4} style={{ fill: "var(--ink)" }}>
                {cut(jobName(j.name), small ? 14 : 22)}
              </text>
            )}
            <line class="wait" x1={x(at(j.queued))} x2={x(start)} y1={y} y2={y} />
            {(j.started || never) && (
              <rect
                class={never ? "job never" : "job"}
                x={x(start)}
                y={y - (tall ? 6 : 3)}
                width={Math.max(3, x(end) - x(start))}
                height={tall ? 12 : 6}
                rx={tall ? 3 : 2}
              >
                <title>{`${jobName(j.name)}: ${WORDS[stands] ?? stands}, ${never ? "" : `waited ${lasted((start - at(j.queued)) / 1000)}, `}${never ? "never got a machine in" : "ran"} ${lasted((end - start) / 1000)}`}</title>
              </rect>
            )}
          </g>
        );
      })}
      {live && <line class="now" style={{ transform: `translateX(${x(now)}px)` }} y1="0" y2={H} />}
      {tall &&
        Array.from({ length: Math.floor(minutes / step) + 1 }, (_, i) => (
          <text
            key={i}
            x={Math.min(x(from + i * step * 60_000), W)}
            y={H + 16}
            text-anchor={x(from + i * step * 60_000) > W - 40 ? "end" : "start"}
          >
            {i === 0 ? "0" : `${i * step} min`}
          </text>
        ))}
    </svg>
  );
}

export function Failures({ list }: { list: Failure[] }) {
  return (
    <div class="plate">
      {list.map((f, i) => (
        <article class="failure" key={i}>
          <h3>
            <Soft text={f.name} />
          </h3>
          <p class="small quiet">
            {f.suite}
            {f.file && (
              <>
                {", "}
                <code>
                  {f.file}
                  {f.line ? `:${f.line}` : ""}
                </code>
              </>
            )}
          </p>
          {f.message && <pre>{f.message}</pre>}
          {f.output && f.output !== f.message && (
            <details>
              <summary class="small">Output</summary>
              <pre class="output">{f.output}</pre>
            </details>
          )}
          {f.command && <Command text={f.command} />}
        </article>
      ))}
    </div>
  );
}

/** What a run did, for its own page and for a pull request's. */
const NOTHING: Going[] = [];
export function RunBody({ run }: { run: Detail }) {
  const live = run.state === "running" || run.state === "queued";
  const at = `${run.repo}/${run.id}`;
  const now = useData<Going[]>(`runs/${at}/live`, (w) => live && w === `live:${at}`).data ?? NOTHING;
  const known = new Set(run.failures.map((f) => f.name));
  const early = live ? now.flatMap((g) => g.broken.map((b) => ({ ...b, suite: g.suite }))).filter((b) => !known.has(b.name)) : [];
  if (!run.jobs.length) return <NoJobs run={run} />;
  const before = run.jobs.filter(kept).length;
  const why = run.failures.length || run.broken.length || run.unplanned?.length || run.state !== "failed";
  return (
    <>
      <div class="plate pad">
        <Line jobs={run.jobs} of={run.state} live={live} tall />
        {before > 0 && (
          <p class="small quiet">
            {before === 1 ? "One job passed in an earlier attempt and was" : `${before} jobs passed in an earlier attempt and were`} not run
            again.
          </p>
        )}
      </div>
      {!why && (
        <section>
          <Empty title="It failed, and no test is named for it">
            {run.recorded
              ? "Something around the tests failed. Open the job below that is marked Failed: the end of its log says what."
              : "What its suites found has not been read yet, or they never got to write it down. Open the job below that is marked Failed: the end of its log says what happened."}
          </Empty>
        </section>
      )}
      {!!run.unplanned?.length && (
        <section>
          <h2>Why nothing was tested</h2>
          <div class="plate pad">
            <p class="title">What has to run could not be worked out</p>
            <pre class="quiet">{run.unplanned.join("\n")}</pre>
          </div>
        </section>
      )}
      {early.length > 0 && (
        <section>
          <h2>{early.length === 1 ? "One test has failed so far" : `${early.length} tests have failed so far`}</h2>
          <Entries>
            {early.map((b, i) => (
              <Entry key={i} title={b.name} lines={[b.suite, lasted(b.seconds)]} state={<Status of="failed" />} />
            ))}
          </Entries>
          <p class="small quiet found-out">Each runs once more by itself before it counts. What it said is here when its suite ends.</p>
        </section>
      )}
      {run.failures.length > 0 && (
        <section>
          <h2>{run.failures.length === 1 ? "One failure" : `${run.failures.length} failures`}</h2>
          <Failures list={run.failures} />
        </section>
      )}
      {run.broken.length > 0 && (
        <section>
          <h2>Not this repository's to fix</h2>
          <ul class="plate">
            {run.broken.map((b, i) => (
              <li key={i}>
                <p class="title">{b.name}</p>
                {b.error && <pre class="quiet">{b.error}</pre>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {run.flakes.length > 0 && (
        <section>
          <h2>Failed once, then passed by itself</h2>
          <Failures list={run.flakes} />
        </section>
      )}
      <section>
        <h2>Suites</h2>
        <Suites run={run} now={now} />
      </section>
    </>
  );
}

/** A run that has nothing to show: why, and what comes next. */
function NoJobs({ run }: { run: Detail }) {
  const github = (
    <a href={run.url} target="_blank" rel="noreferrer">
      GitHub's page of it
    </a>
  );
  if (run.state === "queued" && run.held) return <Held run={run} />;
  if (run.state === "queued")
    return (
      <Empty title="It has not started yet">
        It is waiting for GitHub to give it a machine, which usually takes less than a minute. Its suites show here as soon as it has one.
      </Empty>
    );
  if (run.state === "running")
    return (
      <Empty title="It is being planned">
        standards looks at what changed and works out which suites have to run. They show here in a moment.
      </Empty>
    );
  if (run.state === "cancelled")
    return (
      <Empty title="It was stopped before anything ran">
        So there are no suites and no results, and nothing failed. Somebody cancelled it, or a newer run of the same branch took its place:
        GitHub keeps only the newest one waiting, and that one checks everything this one would have.
      </Empty>
    );
  return (
    <Empty title="It ended without running anything">
      GitHub did not start a single job of it. That is mostly a mistake in the workflow file, or a limit of the account. {github} says
      which.
    </Empty>
  );
}

/** Runs of one branch go one after the other. Which one this waits for, where that is known. */
function Held({ run }: { run: Detail }) {
  const going = useData<{ runs: Run[] }>(`runs?repo=${run.repo}&state=running&most=20`).data?.runs ?? [];
  const first = going.find((r) => r.id < run.id && r.branch === run.branch && r.mode !== "one" && r.state === "running");
  return (
    <Empty title="It waits for the run before it">
      Runs of the same branch go one after the other, so that each finds things as the one before left them. It starts by itself once{" "}
      {first ? <Link to={`/runs/${first.repo}/${first.id}`}>{first.title}</Link> : "that one"} has ended. If a newer one comes meanwhile,
      that one takes its place.
    </Empty>
  );
}

/** A suite that runs: how many of its tests have ended, and the newest of them. */
type Folds = { open: boolean; onToggle: (e: Event) => void };
function Moving({ job, now, folds }: { job: Job; now: Going; folds: Folds }) {
  const ran = now.passed + now.failed;
  return (
    <details class="file" {...folds}>
      <summary class="suite">
        <span class="title">{jobName(job.name)}</span>
        <span class="quiet small">
          {ran
            ? `${ran.toLocaleString()} ${ran === 1 ? "test" : "tests"} so far`
            : now.doing
              ? `Getting ready: ${now.doing}`
              : "Getting ready"}
        </span>
        <Status of={now.failed ? "failed" : "running"} text={now.failed ? `${now.failed} failed` : undefined} />
      </summary>
      {!now.last.length && (
        <p class="pad quiet">No test of it has ended yet. First its machine is set up: tools, packages, and what the tests need running.</p>
      )}
      {!now.last.length && now.steps.length > 0 && (
        <ul class="newest" aria-label="What is ready">
          {now.steps.map((s, i) => (
            <li key={i} class={i === now.steps.length - 1 ? "arrives" : ""}>
              <Status of={s.ok ? "passed" : "standards"} text={s.ok ? "Ready" : undefined} />
              <span class="name">{s.name}</span>
              <span class="num small quiet">{lasted(s.seconds)}</span>
            </li>
          ))}
        </ul>
      )}
      <ul class="newest" aria-label="The newest tests">
        {now.last.map((t, i) => (
          <li key={`${ran + now.skipped - i}`} class={i === 0 ? "arrives" : ""}>
            <Status of={t.verdict} />
            <span class="name">{t.name}</span>
            <span class="num small quiet">{lasted(t.seconds)}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function Suites({ run, now }: { run: Detail; now: Going[] }) {
  // One that was opened while it ran is open when it has ended: then other things of it are shown.
  const open = useRef(new Set<string>());
  const folds = (name: string) => ({
    open: open.current.has(name),
    onToggle: (e: Event) => void open.current[(e.currentTarget as HTMLDetailsElement).open ? "add" : "delete"](name),
  });
  const all = run.jobs.flatMap((j) => (j.suites ?? []).map((s) => ({ ...s, job: j })));
  const shown = run.jobs.filter((j) => !j.suites?.length);
  return (
    <div class="plate">
      {all.map((s) => {
        const ran = s.tests.filter((t) => t.verdict !== "skipped");
        const bad = ran.filter((t) => t.verdict === "failed" || t.verdict === "timed-out").length;
        return (
          <details key={s.id} class="file" {...folds(jobName(s.job.name))}>
            <summary class="suite">
              <span class="title">{s.id}</span>
              <span class="quiet small">{`${ran.length} ${ran.length === 1 ? "check" : "checks"} in ${lasted(s.runner_seconds)}`}</span>
              <Status
                of={
                  bad
                    ? "failed"
                    : s.steps.some((x) => !x.ok)
                      ? "standards"
                      : s.job.suites!.length > 1
                        ? "passed"
                        : jobStands(s.job, run.state)
                }
                text={bad ? `${bad} failed` : undefined}
              />
            </summary>
            {!s.tests.length && (
              <p class="pad quiet">
                {s.steps.some((x) => !x.ok)
                  ? "It never got to its tests: standards could not get its machine ready."
                  : "It wrote down no checks of its own. Its log has what it did."}
              </p>
            )}
            <table class="list">
              <tbody>
                {s.tests.map((t, i) => (
                  <tr key={i}>
                    <td style={{ overflowWrap: "anywhere" }}>
                      <Soft text={t.name} />
                    </td>
                    <td class="num small">{lasted(t.seconds)}</td>
                    <td>
                      <Status of={t.verdict} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div class="pad log">
              <Log repo={run.repo} run={run.id} job={s.job} />
            </div>
          </details>
        );
      })}
      {shown.map((j) => {
        const going = !j.ended && now.find((g) => g.job === jobName(j.name));
        const its = folds(jobName(j.name));
        return going ? <Moving key={j.id} job={j} now={going} folds={its} /> : <Quiet key={j.id} run={run} job={j} folds={its} />;
      })}
    </div>
  );
}

function Quiet({ run, job: j, folds }: { run: Detail; job: Job; folds: Folds }) {
  return (
    <details class="file" {...folds}>
      <summary class="suite">
        <span class="title">{jobName(j.name)}</span>
        <span class="quiet small">{j.started && j.ended ? lasted((+new Date(j.ended) - +new Date(j.started)) / 1000) : ""}</span>
        <Status of={jobStands(j, run.state)} />
      </summary>
      <div class="pad log">
        <Log repo={run.repo} run={run.id} job={j} />
      </div>
    </details>
  );
}

/** What a job printed. It is read when somebody asks for it, which can take GitHub a few seconds. */
function Log({ repo, run, job }: { repo: string; run: number; job: Job }) {
  const [text, setText] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (job.state === "cancelled" && !job.started)
    return <span class="small quiet">It was cancelled before it started, so there is no log.</span>;
  if (!job.ended)
    return (
      <span class="small quiet">
        {job.started
          ? "It is running. GitHub gives its log out once it has ended."
          : "It has not started yet. Its log is here once it has ended."}
      </span>
    );
  if (text !== undefined)
    return text.trim() ? (
      <pre class="output">{text}</pre>
    ) : (
      <span class="small quiet">Its log is empty: it ended without printing anything.</span>
    );
  const read = async () => {
    setBusy(true);
    setError("");
    try {
      const l = await call<{ text: string; cut: boolean }>("GET", `runs/${repo}/${run}/jobs/${job.id}/log`);
      setText((l.cut ? "… (its end)\n" : "") + l.text.replace(/^\S+Z /gm, "").replace(/\u001b\[[0-9;]*m/g, ""));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" class={`button ${busy ? "busy" : ""}`} disabled={busy} aria-busy={busy} onClick={() => void read()}>
        {busy ? "Reading the log…" : error ? "Try again" : "Show the log"}
      </button>
      {error && <span class="small bad-word">{error}</span>}
      {busy && <Reading lines={6} />}
    </>
  );
}
