// The server's answers (../../model.go and api.go) and how a page gets and keeps them current.
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { dropKept, heardAt, keep, kept } from "./kept";
import { BASE } from "./mode";

export type State = "queued" | "running" | "passed" | "failed" | "standards" | "cancelled" | "none";

/** What became of a night that failed: its suites are `name`, or `name@system`. */
export interface After {
  /** standards: all that is left fails because of a newer version of standards. */
  state: "failed" | "checking" | "fixed" | "standards";
  /** The check that goes on, else the run that said this. */
  run?: number;
  left: string[];
  /** Those of them that fail because of a newer version of standards. */
  ours?: string[];
  fixed: { suite: string; run: number }[];
  gone: string[];
  held?: boolean;
  /** Why what is left cannot be checked now. */
  off?: string;
}

export interface Run {
  repo: string;
  /** A night that failed only because standards has a newer version. */
  ours?: boolean;
  id: number;
  attempt: number;
  title: string;
  branch: string;
  commit: string;
  event: string;
  mode: "pr" | "main" | "nightly" | "release" | "one";
  state: State;
  created: string;
  started: string;
  ended?: string;
  url: string;
  pull?: number;
  /** What became of its pull request; nothing while that is open. */
  pull_is?: "closed" | "merged";
  recorded: boolean;
  /** It was asked to stop, and still goes on. */
  stopping?: boolean;
  /** Everything passed: only the job that adds it up waits for a machine. */
  adding?: boolean;
  /** It waits for another run of the same branch, not for a machine. */
  held?: boolean;
  /** Nothing in it failed, something is missing, and it is started again by itself. */
  again?: boolean;
  /** The failed nightly run whose suites it runs again, on newer code. */
  checks?: number;
  tests?: number;
  failed?: number;
  flaky?: number;
  minutes?: number;
  incidents?: string[];
}
export interface Test {
  id?: string;
  name: string;
  seconds: number;
  verdict: string;
  attempts: number;
  file?: string;
  line?: number;
  message?: string;
  output?: string;
  command?: string;
}
export interface Step {
  name: string;
  seconds: number;
  ok: boolean;
  error?: string;
}
export interface Suite {
  id: string;
  suite: string;
  tier: number;
  runner_seconds: number;
  tests: Test[];
  steps: Step[];
}
export interface Job {
  id: number;
  name: string;
  state: State;
  queued: string;
  started?: string;
  ended?: string;
  runner?: string;
  url: string;
  suites?: Suite[];
}
/** What the tests of a job that runs have done so far. */
export interface Going {
  job: string;
  suite: string;
  passed: number;
  failed: number;
  skipped: number;
  ended: boolean;
  /** The step it is at before its tests, or nothing. */
  doing: string;
  steps: Step[];
  last: { name: string; verdict: string; seconds: number }[];
  broken: { name: string; verdict: string; seconds: number }[];
}
export interface Failure extends Test {
  suite: string;
}
export interface Detail extends Run {
  /** Of a nightly that failed: how it stands since. */
  after?: After;
  /** The pull requests its title names that are here too. */
  pulls?: number[];
  jobs: Job[];
  failures: Failure[];
  flakes: Failure[];
  broken: Step[];
  /** Why nothing of it ran: what is wrong in tests/ci.toml. */
  unplanned?: string[];
}
export interface Pull {
  repo: string;
  number: number;
  title: string;
  author: string;
  bot: boolean;
  draft: boolean;
  state: "open" | "closed" | "merged";
  branch: string;
  base: string;
  commit: string;
  created: string;
  updated: string;
  /** When it was merged or closed. */
  ended?: string;
  added: number;
  removed: number;
  files: number;
  url: string;
  merge: string;
  ci: State;
  review: "reviewed" | "due" | "open" | "none";
  /** Findings of that review are open. */
  findings?: number;
}
export interface File {
  filename: string;
  previous_filename?: string;
  status: string;
  additions: number;
  deletions: number;
  patch?: string;
}
export interface Said {
  author: string;
  avatar: string;
  kind: "comment" | "review" | "line" | "standards";
  state?: string;
  body: string;
  file?: string;
  line?: number;
  at: string;
  url: string;
}
/** One thing fresh agents found, and what became of it. */
export interface Finding {
  kind?: string;
  severity?: string;
  state: "open" | "left" | "fixed";
  text: string;
  how?: string;
  why?: string;
  file?: string;
  line?: number;
  picture?: string;
}
/** What agents that did not write a change said of it. */
export interface Review {
  is: "done" | "open" | "due";
  commit: string;
  current: boolean;
  agents: number;
  agent: string;
  did: string;
  summary: string;
  /** Why it does not count, in the command's words. */
  why?: string;
  findings: Finding[];
  /** For which there was no room. */
  more?: number;
  at: string;
  url: string;
}
export interface PullPage {
  pull: Pull;
  /** Those its title names that are here too. */
  pulls?: number[];
  /** As GitHub renders it. */
  body: string;
  talk: Said[];
  review?: Review;
  run?: Detail;
}
export interface Release {
  id: number;
  tag: string;
  published: string;
  url: string;
}
export interface Repo {
  name: string;
  private: boolean;
  default: string;
  pushed: string;
  pipeline: "standards" | "none";
  main: State | "";
  main_run?: number;
  nightly?: State;
  night_run?: number;
  /** How that night stands since, where it failed. */
  after?: After;
  release?: Release;
  since: number;
  issues: { repo: string; number: number; title: string; url: string; created: string }[];
  suites: { name: string; tier: number; tests: number; seconds: number; systems?: string[] }[];
  /** `apps`: of the default branch's rule, the GitHub Apps it lets merge what is not green. */
  standard: { name: string; ok: boolean; says?: string; pulls?: number[]; apps?: number[] }[];
  releases: boolean;
  /** One is being made: no other can be asked for. `making_run` is its run, once GitHub has one. */
  releasing?: boolean;
  making_run?: number;
  open_pulls: number;
}
export interface Need {
  kind: "merge" | "red" | "release" | "nightly" | "standards" | "apple" | "app" | "renew" | "person" | "review";
  repo: string;
  title: string;
  text: string;
  link: string;
  pull?: Pull;
  at: string;
  /** Where it is done, when that is not here. */
  url?: string;
  /** That are left, before an app no longer opens. */
  days?: number;
}
/** A signature of an iPhone app that is being made. */
export interface Making {
  version?: string;
  state: "waiting" | "signing";
  step: number;
  of: number;
  at: string;
}
export interface Trouble {
  title: string;
  text: string;
  link?: string;
  again: boolean;
  since?: string;
}
export interface AppVersion {
  version: string;
  released: string;
  ends?: string;
  size?: number;
  notes?: string[];
}
export interface PhoneApp {
  id: string;
  name: string;
  repo: string;
  icon?: string;
  page: string;
  /** A link that opens it, on an iPhone that has it. */
  open?: string;
  /** How it stands on the iPhone this browser is on. */
  here?: OnThis;
  /** What open pull requests make of it, to try beside it. */
  previews: AppPreview[];
  newest?: AppVersion;
  /** That can come back, the newest first. */
  earlier: AppVersion[];
  /** On the default branch, and in no version yet. */
  changes: number;
  making?: Making;
  trouble?: Trouble;
  installed: { phone: string; name: string; version: string; since: string; ends?: string; newer: boolean }[];
  pushes: boolean;
}
/** What this iPhone has of an app, or gets now. */
export interface OnThis {
  state: "none" | "asked" | "stuck" | "sending" | "finishing" | "has";
  version?: string;
  ends?: string;
  /** There is a newer version, or a newer signature. */
  newer: boolean;
  /** How much of it is there, up to 1. */
  share?: number;
  since?: string;
}
export interface AppPreview {
  pull: number;
  title: string;
  at: string;
  /** It is signed as it is now; else it can be asked for. */
  ready: boolean;
  size?: number;
  making?: Making;
  trouble?: Trouble;
  open?: string;
  here?: OnThis;
}
export interface Phone {
  id: string;
  name: string;
  state: "new" | "checking" | "signing" | "ready";
  added: string;
  ios?: string;
  /** When it was last heard of. */
  seen?: string;
}
export interface Phones {
  /** Where they are installed from; empty until there is an app or an iPhone. */
  page: string;
  /** Which of the iPhones this browser is on. */
  this?: string;
  phones: Phone[];
  apps: PhoneApp[];
  trouble?: Trouble;
  membership?: string;
  /** Whom apps are shared with. */
  people: Person[];
  /** New iPhones in a year, theirs too, and how many Apple takes. */
  used: number;
  most: number;
}
/** Somebody apps are shared with. */
export interface Person {
  id: string;
  name: string;
  note?: string;
  link: string;
  state: "waiting" | "ended" | "checking" | "ready" | "asks" | "left";
  until?: string;
  phone?: string;
  ios?: string;
  since?: string;
  /** The iPhone that waits to be allowed. */
  new?: string;
  new_id?: string;
  apps: PersonApp[];
}
export interface PersonApp {
  id: string;
  name: string;
  state: "none" | "signing" | "taken" | "has" | "old" | "over";
  version?: string;
  newest?: string;
  seen?: string;
  ends?: string;
}
export interface Shot {
  before?: string;
  now: string;
}
/** What a pull request makes of the app of its repository. */
export interface PullPhone {
  app?: PhoneApp;
  state: "none" | "try" | "waiting" | "signing" | "ready" | "installed";
  page?: string;
  size?: number;
  making?: Making;
  trouble?: Trouble;
  pictures?: { commit: string; taken: number; changed: number; steps: { name: string; day?: Shot; night?: Shot }[]; gone: string[] };
}
export interface Signing {
  app: string;
  name: string;
  repo: string;
  link: string;
  making: Making;
}
/** A machine that stays and takes commands. */
export interface Machine {
  repo: string;
  run: number;
  system: "linux" | "macos";
  created: string;
  state: "queued" | "waits" | "preparing" | "works" | "idle" | "elsewhere" | "asleep" | "waking" | "stopping" | "ended";
  /** The service it is of; nothing for GitHub's. */
  on?: Source["name"];
  /** It is the owner's own Mac, and this a session on it. */
  mac?: boolean;
  /** It is to wake up, and its service lets it do so then. */
  rests?: string;
  branch?: string;
  /** The step it is at, or its command: the last one where it is idle. */
  what?: string;
  since: string;
  url: string;
  /** How many go on there, servers left out. */
  commands?: number;
  ports?: number[];
  /** Until when nobody takes it from whoever uses it. */
  held?: string;
  /** It has a page of its own. */
  page?: boolean;
  /** When what it left goes. */
  until?: string;
}
export interface Command {
  number: number;
  run: string;
  state: "waits" | "runs" | "passed" | "failed" | "stopped";
  code: number;
  began: string;
  seconds: number;
  port?: number;
  says?: string;
  again: boolean;
}
/** One machine and all that was done on it. */
/** Somebody who waits for a machine. */
export interface Place {
  id: string;
  repo: string;
  branch?: string;
  system: "linux" | "macos";
  what?: string;
  since: string;
  number: number;
  /** Why there is none now, one line for each of those that have machines. */
  for: string[];
  /** The owner put it to the front. */
  moved: boolean;
  /** It has a page: the owner asked for it here. */
  run?: number;
}
export interface MachinePage extends Machine {
  began: string;
  ends: string;
  hold_for?: number;
  why?: string;
  all: Command[];
  kept: { of: number; paths: string[]; files: number; size: number; at: string; says?: string }[];
  pictures: { path: string; src: string; at: string }[];
  /** It waits in line. */
  place?: Place;
}
export interface CommandAt {
  repo: string;
  run: number;
  number: number;
  new: boolean;
}
export interface Printed {
  text: string;
  lost: boolean;
}
export interface Places {
  going: Machine[];
  most: number;
  /** Jobs of CI that have no runner yet. */
  waits: number;
  room: boolean;
}
/** A service other than GitHub that has machines for nothing. */
export interface Source {
  name: "freestyle" | "instabox";
  title: string;
  size: string;
  connected: boolean;
  /** It went through everything that was tried. */
  ready: boolean;
  trying: boolean;
  checks: { name: "key" | "start" | "reach" | "tools" | "kvm" | "sleep" | "remove"; state: SourceState; says?: string }[];
  /** Private repositories' code may go there. */
  private: boolean;
  kvm: boolean;
  /** Of one machine in this month; null where there is no limit. */
  hours: { used: number; of: number; left: number; again: string } | null;
  going: Machine[];
  most: number;
  room: boolean;
  why?: string;
}
export type SourceState = "waits" | "running" | "passed" | "failed" | "without" | "skipped";
export interface Room {
  /** The repository standards-line, over which whoever reaches only GitHub asks. A public one is not used. */
  post?: "private" | "public";
  minutes: { used: number; included: number; left: number; again: string };
  linux: Places;
  macos: Places;
  /** The other services that are connected. */
  sources: Source[];
  /** Who waits for one, the next one first. */
  line: Place[];
  /** Those that left something to look at. */
  ended: Machine[];
}
/** The owner's own Mac. */
export interface Mac {
  connected: boolean;
  name?: string;
  since?: string;
  state: "none" | "idle" | "works" | "paused" | "asleep" | "off" | "broken";
  /** Since when it is so, where that says something. */
  when?: string;
  set: MacSettings;
  says: {
    version: string;
    chip: string;
    macos: string;
    xcode: string;
    ios: string;
    memory: number;
    used: number;
    load: number;
    free: number;
    ours: number;
    /** In percent; -1 where it has none. */
    battery: number;
    plugged: boolean;
    list: string[];
    /** What a new version adds, and does not do yet. */
    wants?: string[];
    apps: boolean;
    trouble?: string;
    do?: string;
    tried: { at: string; ways: number; worked: string[] };
    checks: { name: string; ok: boolean; says?: string }[];
    checking?: boolean;
  };
  phones: { repo: string; run: number; name: string; shows: string; since: string }[];
  works: MacCommand[];
  line: Place[];
  /** Of the last seven days, the newest first. */
  past: MacCommand[];
  week: { repo: string; commands: number; seconds: number; part: number }[];
  /** A line to paste is good until then. */
  asked?: string;
  repos: string[];
  suggested: number;
}
export interface MacSettings {
  phones: number;
  battery: boolean;
  /** GB of its disk that standards may take. */
  disk: number;
  off: string[];
}
export interface MacCommand extends Command {
  repo: string;
  branch?: string;
  /** Whose page has what it printed. */
  session: number;
}
/** One line of what happened on the Mac: a command, somebody who waits, or what it did by itself. */
export interface MacLogged {
  at: string;
  command?: MacCommand;
  waits?: Place;
  event?: { at: string; text: string; repo?: string };
}
export interface MacLog {
  page: number;
  pages: number;
  /** Where the page after it begins. */
  next?: number;
  entries: MacLogged[];
  repos: string[];
  /** What the pages after it are asked with: nothing later is in them. */
  until: string;
}
export interface Week {
  start: string;
  slow: number | null;
  queue: number | null;
  cached: number | null;
  checks: number | null;
  flaky: number;
  passed: number;
  failed: number;
  pulls: number;
  main: number | null;
  answer: number | null;
  whole: number | null;
  rounds: number | null;
  standards: number;
  minutes: number;
  runs: number;
}
export interface Held {
  test: string;
  since: string;
  clean: number;
  needs: number;
}
export interface TestLine {
  repo: string;
  suite: string;
  id: string;
  name: string;
  runs: number;
  failures: number;
  flakes: number;
  clean: number;
  seconds: number;
  last: string;
  held?: Held;
  trail?: { run: number; at: string; mode: string; verdict: string; seconds: number; message?: string }[];
}
export interface Notify {
  rules: Record<string, "instant" | "batched" | "off">;
  quiet: boolean;
  from: string;
  to: string;
  zone: string;
  minutes: number;
}
export interface Prefs {
  notify: Notify;
  auto_patch: boolean;
  auto_minor: boolean;
  /** One machine of the agents comes also while CI waits. */
  merge_anyway: boolean;
  /** Fresh agents review a change before it is merged. */
  review: boolean;
  app: string;
  app_id: number;
  address: string;
}
/** Which devices notifications come to. */
export interface Ringing {
  key: string;
  on: boolean;
  /** It rang here, until the push service said that the address is no more. */
  gone: boolean;
  /** The others. */
  devices: { id: string; name: string }[];
}
/** A browser that is signed in. */
export interface Device {
  id: string;
  name: string;
  seen: string;
  this: boolean;
}
/** One that is connected over the Model Context Protocol, and what it may do beside reading. */
export interface Agent {
  id: string;
  name: string;
  /** Where it is, as its address says. */
  host: string;
  made: string;
  seen: string;
  daily: boolean;
  lasting: boolean;
}
/** One that wants to be. */
export interface AgentAsking {
  id: string;
  name: string;
  host: string;
}
/** One line of what was done here. */
export interface Entry {
  at: string;
  action: string;
  target: string;
  from?: string;
  /** The token or the agent it was done with; nothing for this page. */
  by?: string;
  error?: string;
}
/** Lets a program in. What it is itself is only said when it is made. */
export interface Token {
  id: string;
  name: string;
  /** What it begins with. */
  begin: string;
  made: string;
  seen: string | null;
}
export interface Passkey {
  id: string;
  name: string;
  made: string;
  seen: string | null;
}
/** How GitHub's webhooks fare on their way here. */
export interface Hooks {
  app: boolean;
  heard?: string;
  trouble?: string;
  /** The App may write checks, so that a green pull request need not wait for its last job. */
  checks: boolean;
  every: number;
}

export class Refused extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** The word a program acts on. */
    readonly code = "",
    /** Seconds until asking again is of use. */
    readonly wait = 0,
  ) {
    super(message);
  }
}

/** Whoever listens to the server. */
export interface Hears {
  /** The stream is there; which version of the dashboard answers. */
  ready: (version: string) => void;
  /** Something changed: what to read again. */
  names: (all: string[]) => void;
  /** The connection lives. */
  beat: () => void;
  /** It ended, or never began. */
  over: () => void;
}
/** How the server is asked, and how it says what changed. The demo puts itself in its place. */
export const wire = {
  ask: (path: string, how: RequestInit): Promise<Response> => fetch(path, how),
  /** How long an answer is waited for. */
  limit: (ms: number) => ms,
  /** Whether the device has any signal at all. */
  signal: () => navigator.onLine,
  /** Listens until what it gives back is called. (Read by hand: an EventSource keeps to itself that the server still
   *  says something, and asks again when it likes.) */
  live: (hears: Hears): (() => void) => {
    const end = new AbortController();
    void (async () => {
      const res = await fetch("/api/v1/live", { signal: end.signal, headers: { Accept: "text/event-stream" }, cache: "no-store" });
      if (res.status === 401) window.dispatchEvent(new Event("signed-out")); // (another device ended this one)
      if (!res.ok || !res.body) throw new Error();
      const text = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let left = "";
      for (;;) {
        const { value, done } = await text.read();
        if (done) return;
        const all = (left + value).split("\n\n");
        left = all.pop()!;
        for (const one of all) {
          const says = (what: string) =>
            one
              .split("\n")
              .find((l) => l.startsWith(what))
              ?.slice(what.length) ?? "";
          if (one.startsWith(":")) hears.beat();
          else if (says("event: ") === "ready") hears.ready((JSON.parse(says("data: ")) as { version: string }).version);
          else if (says("event: ") === "change") hears.names((JSON.parse(says("data: ")) as { names: string[] }).names);
        }
      }
    })()
      .catch(() => undefined)
      .finally(() => end.signal.aborted || hears.over());
    return () => end.abort();
  },
};

// Whether the server answers. Without it the pages show what they had last, in gray, and nothing can be pressed: what
// would be sent an hour late is wrong.
export type Reach = "here" | "lost" | "away"; // lost: this device has no signal. away: it has, and the server does not answer
let reach: Reach = "here";
let doubt = 0;
const watchers = new Set<(now: Reach) => void>();
function reached(now: Reach): void {
  window.clearTimeout(doubt);
  doubt = 0;
  if (now === "here") heardAt.put();
  if (now === reach) return;
  reach = now;
  watchers.forEach((f) => f(now));
}
/** Something was not answered. One that is only being replaced answers again in a moment. */
export function missed(): void {
  if (!wire.signal()) reached("lost");
  else if (reach !== "here") reached("away");
  else if (doubt) return;
  else
    doubt = window.setTimeout(() => {
      doubt = -1; // (whoever asks now is not told to wait again)
      call("GET", "instance").catch(() => reached(wire.signal() ? "away" : "lost"));
    }, 2000);
}
export function useReach(on?: (now: Reach) => void): Reach {
  const [now, setNow] = useState(reach);
  const tell = useRef(on);
  tell.current = on;
  useEffect(() => {
    const f = (r: Reach) => {
      setNow(r);
      tell.current?.(r);
    };
    setNow(reach);
    watchers.add(f);
    return () => void watchers.delete(f);
  }, []);
  return now;
}

/** How long an answer may take, in seconds. A log is large, and GitHub is asked before something is said to be done. */
const patience = (method: string, path: string) => (path === "instance" ? 10 : method !== "GET" || path.endsWith("/log") ? 90 : 30);

/** Asks the server. `path` is under /api/v1. */
export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  const late = AbortSignal.timeout(wire.limit(patience(method, path) * 1000));
  try {
    res = await wire.ask(`/api/v1/${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: late,
    });
  } catch {
    missed();
    if (late.aborted && method !== "GET") throw new Refused(0, "There is no answer yet.", "late");
    throw new Refused(0, wire.signal() ? "Your server isn’t answering." : "There is no signal.");
  }
  const said = (await res.json().catch(() => undefined)) as (T & { error?: { code: string; message: string } }) | undefined;
  if (said === undefined) {
    // (what stands in front of the server says so in its own words)
    missed();
    throw new Refused(0, "Your server isn’t answering.");
  }
  reached("here");
  if (!res.ok) {
    const { code = "", message = `The dashboard answered ${res.status}.` } = said.error ?? {};
    if (code === "signed_out") window.dispatchEvent(new Event("signed-out"));
    throw new Refused(res.status, message, code, Number(res.headers.get("Retry-After")) || 0);
  }
  if (method === "GET") keep(path, said);
  return said;
}

/** A picture that is not kept anywhere, as an address for `src`; undefined where there is none yet. */
export async function shot(path: string): Promise<string | undefined> {
  try {
    const res = await wire.ask(`/api/v1/${path}`, { method: "GET" });
    if (!res.ok) return undefined;
    const reader = new FileReader();
    const read = new Promise<string>((done) => (reader.onload = () => done(reader.result as string)));
    reader.readAsDataURL(await res.blob());
    return await read;
  } catch {
    return undefined;
  }
}

// One connection for the whole page. Whoever shows something listens for its name. The server says something every
// twenty seconds, so a connection that is silent for longer is dead, whatever the browser thinks: a phone that slept,
// a network that changed.
const ears = new Set<(what: string) => void>();
const SILENCE = 45_000;
let end: (() => void) | undefined;
let heard = 0;
let up = false;
let tries = 0;
let retry = 0;
const lookers = new Set<(up: boolean) => void>();
function say(now: boolean): void {
  if (up !== now) lookers.forEach((f) => f(now));
  up = now;
}
const tell = (what: string) => ears.forEach((f) => f(what));

// The program this page came from, and whether another one answers by now: a deployment.
export const from = document.querySelector<HTMLMetaElement>('meta[name="version"]')?.content;
const newer = new Set<() => void>();
let replaced = false;
function answers(version: string): void {
  if (!from || version === from) return;
  replaced = true;
  newer.forEach((f) => f());
}
/** Whether a newer version than this page is live. */
export function useNewer(): boolean {
  const [now, setNow] = useState(replaced);
  useEffect(() => {
    const on = () => setNow(true);
    setNow(replaced);
    newer.add(on);
    return () => void newer.delete(on);
  }, []);
  return now;
}

/** Listens anew, at once. One that ends is begun again after a second, then after twice as long, up to thirty. */
export function connect(): void {
  window.clearTimeout(retry);
  end?.();
  heard = Date.now();
  const mine: () => void = (end = wire.live({
    ready: (version) => {
      heard = Date.now();
      tries = 0;
      reached("here"); // (what was asked with no signal may fail only now, and says nothing about the server)
      answers(version);
      tell("all"); // what was missed until now
      say(true);
    },
    names: (all) => {
      heard = Date.now();
      all.forEach(tell);
    },
    beat: () => void (heard = Date.now()),
    over: () => {
      if (end !== mine) return;
      say(false);
      retry = window.setTimeout(connect, Math.min(30_000, 1000 * 2 ** tries++));
      // (a deployment ends it too: whether nobody answers any more shows as soon as something is asked)
      void call("GET", "instance").catch(() => undefined);
    },
  }));
}
/** Asks again now, and not when it would by itself. */
export function hurryUp(): void {
  tries = 0;
  connect();
}

/** Whoever was here has left with no signal: this device knows nothing any more, and the server is told once it is there. */
const LEFT = `standards-left${BASE}`;
export const owes = {
  put: () => localStorage.setItem(LEFT, "1"),
  is: () => {
    try {
      return !!localStorage.getItem(LEFT);
    } catch {
      return false;
    }
  },
  pay: async () => {
    await call("DELETE", "session").catch((e: Refused) => {
      if (e.status !== 401) throw e;
    });
    localStorage.removeItem(LEFT);
  },
};
export async function signOut(): Promise<void> {
  try {
    await call("DELETE", "session");
  } catch (e) {
    if ((e as Refused).status) throw e;
    owes.put();
  }
}

/** Listens no more: whoever was here has signed out. */
export function hush(): void {
  window.clearTimeout(retry);
  end?.();
  end = undefined;
  up = false;
}

const HIDDEN = 30_000; // out of sight for so long, the stream is let go
const NET = 30_000; // so often an open page asks, in case something was not told
let watched = false;
export function listen(): void {
  tries = 0;
  connect();
  if (watched) return;
  watched = true;
  window.setInterval(() => {
    if (end && !document.hidden && Date.now() - heard > SILENCE) {
      say(false);
      connect();
    }
  }, 5000);
  window.setInterval(() => up && !document.hidden && tell("all"), NET);
  let left = 0;
  let letGo = 0;
  document.addEventListener("visibilitychange", () => {
    window.clearTimeout(letGo);
    if (document.hidden) {
      left = Date.now();
      letGo = window.setTimeout(() => {
        window.clearTimeout(retry);
        end?.();
        if (end) end = () => undefined; // (somebody is signed in still)
        say(false);
      }, HIDDEN);
    } else if (!end) return;
    else if (!up || Date.now() - heard > SILENCE / 2) {
      say(false);
      hurryUp();
    } else if (Date.now() - left > 5000) tell("all");
  });
  window.addEventListener("online", () => end && hurryUp());
  window.addEventListener("offline", () => end && missed());
}

/** Whether what changes reaches this page as it does. */
export function useLine(): boolean {
  const [now, setNow] = useState(up);
  useEffect(() => {
    setNow(up);
    lookers.add(setNow);
    return () => void lookers.delete(setNow);
  }, []);
  return now;
}

const known = new Map<string, unknown>();
/** Everything is read again as if for the first time. */
export function forget(): void {
  known.clear();
  dropKept();
  replaced = false;
}
/** What was read may be what broke a page: it is asked for anew, and not kept. */
export function distrust(): void {
  known.clear();
  dropKept();
}
/** Reads something before the page that shows it is there. */
export const warm = (path: string) =>
  void call("GET", path).then(
    (got) => known.set(path, got),
    () => undefined,
  );
const GAP = 300; // between two readings while events come in a burst
const LOOK = 10_000;

/** What an address answers, shown at once as it was last seen, and read again when a name it
 *  depends on is told. With `keep`, what is there stays until the answer to another question comes: for a
 *  list that is searched or grows. While `going` says so it is also read every few seconds: not everything a
 *  run does is told by GitHub. `put` shows something before it is read. `old` is true while what is there
 *  answers another question than the one that was asked last; `gone`, that there is nothing at that address. */
export function useData<T>(
  path: string,
  on: (what: string) => boolean = (what) => /^(pull|run|repo):|^(standards|first)$/.test(what),
  { keep = false, going }: { keep?: boolean; going?: (now: T) => boolean } = {},
) {
  const [data, setData] = useState<T | undefined>(known.get(path) as T | undefined);
  const [error, setError] = useState("");
  const [gone, setGone] = useState(false);
  const [answered, setAnswered] = useState(path);
  const latest = useRef(path);
  latest.current = path;
  // What it listens for can change while the page stays: a run that had ended runs again.
  const meant = useRef({ on, going });
  meant.current = { on, going };
  const asked = useRef(0);
  const again = useCallback(async () => {
    const mine = ++asked.current;
    try {
      const got = await call<T>("GET", path);
      if (mine < asked.current && known.has(path)) return; // a later question is on its way
      known.set(path, got);
      if (latest.current === path) {
        setData(got);
        setAnswered(path);
        setError("");
      }
    } catch (e) {
      if (latest.current !== path) return;
      if (!(e as Refused).status && !known.has(path)) {
        const had = await kept<T>(path); // as it was the last time
        if (latest.current !== path || mine < asked.current) return;
        if (had) {
          known.set(path, had.answer);
          setData(had.answer);
          setAnswered(path);
          return;
        }
      }
      if (!(e as Refused).status && known.has(path)) return; // (what is there stays, in gray)
      setError((e as Error).message);
      setGone((e as Refused).status === 404);
    }
  }, [path]);
  const put = useCallback(
    (change: (now: T) => T) => {
      const now = known.get(path) as T | undefined;
      if (now === undefined) return;
      asked.current++; // what is being read is from before
      known.set(path, change(now));
      if (latest.current === path) setData(change(now));
    },
    [path],
  );
  useEffect(() => {
    const had = known.get(path) as T | undefined;
    if (had !== undefined || !keep) {
      setData(had);
      setAnswered(path);
    }
    setError("");
    let timer = 0;
    let reading = false;
    let due = false;
    // The first event is acted on at once; what comes while it is read is taken together afterwards.
    const read = async () => {
      timer = 0;
      reading = true;
      due = false;
      await again();
      reading = false;
      if (due && ears.has(ear)) timer = window.setTimeout(() => void read(), GAP);
    };
    const ear = (what: string) => {
      if (what !== "all" && !meant.current.on(what)) return;
      if (reading) due = true;
      else if (!timer) void read();
    };
    ears.add(ear);
    void read();
    const look = window.setInterval(() => {
      const now = known.get(path) as T | undefined;
      if (now !== undefined && !document.hidden && meant.current.going?.(now)) ear("all");
    }, LOOK);
    return () => {
      ears.delete(ear);
      window.clearTimeout(timer);
      window.clearInterval(look);
    };
  }, [path, again]);
  return { data, error, gone, again, put, old: answered !== path };
}

export const goes = (r: { state: State } | undefined) => r?.state === "running" || r?.state === "queued";
