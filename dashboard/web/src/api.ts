// The server's answers (../../model.go and api.go) and how a page gets and keeps them current.
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

export type State = "queued" | "running" | "passed" | "failed" | "standards" | "cancelled" | "none";

/** What became of a night that failed: its suites are `name`, or `name@system`. */
export interface After {
  state: "failed" | "checking" | "fixed";
  /** The check that goes on, else the run that said this. */
  run?: number;
  left: string[];
  fixed: { suite: string; run: number }[];
  gone: string[];
  held?: boolean;
  /** Why what is left cannot be checked now. */
  off?: string;
}

export interface Run {
  repo: string;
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
  recorded: boolean;
  /** It was asked to stop, and still goes on. */
  stopping?: boolean;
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
  review: "reviewed" | "due" | "none";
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
  kind: "comment" | "review" | "line" | "standards" | "agent-review";
  state?: string;
  body: string;
  file?: string;
  line?: number;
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
  kind: "merge" | "red" | "release" | "nightly" | "standards" | "apple" | "app" | "renew";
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
export interface Phones {
  /** Where they are installed from; empty until there is such a page. */
  page: string;
  phones: { id: string; name: string; state: "new" | "checking" | "signing" | "ready"; added: string }[];
  apps: PhoneApp[];
  trouble?: Trouble;
  membership?: string;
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
/** One of GitHub's machines that an agent has. */
export interface Machine {
  repo: string;
  run: number;
  system: "linux" | "macos";
  created: string;
  state: "waits" | "preparing" | "works" | "idle" | "elsewhere" | "stopping" | "ended";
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
export interface MachinePage extends Machine {
  began: string;
  ends: string;
  hold_for?: number;
  why?: string;
  all: Command[];
  kept: { of: number; paths: string[]; files: number; size: number; at: string; says?: string }[];
  pictures: { path: string; src: string; at: string }[];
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
export interface Room {
  minutes: { used: number; included: number; left: number; again: string };
  linux: Places;
  macos: Places;
  /** Those that left something to look at. */
  ended: Machine[];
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
  url: string;
  token: string;
  rules: Record<string, "instant" | "batched" | "off">;
  quiet: boolean;
  from: string;
  to: string;
  zone: string;
  minutes: number;
}
export interface Prefs {
  notify: Notify;
  has_token: boolean;
  auto_patch: boolean;
  /** One machine of the agents comes also while CI waits. */
  merge_anyway: boolean;
  app: string;
  app_id: number;
  address: string;
}
/** An app that was let in. */
export interface Device {
  id: string;
  name: string;
  made: string;
  seen: string;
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
  ) {
    super(message);
  }
}

/** How the server is asked, and how it says what changed. The demo puts itself in its place. */
export const wire = {
  ask: (path: string, how: RequestInit): Promise<Response> => fetch(path, how),
  line: (): Line => new EventSource("/api/v1/events"),
};
export type Line = Pick<EventSource, "onmessage" | "onerror" | "onopen" | "readyState" | "close">;

/** `path` is under /api/v1, or begins with a slash: /auth is what only the owner's browser does. */
export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await wire.ask(path.startsWith("/") ? path : `/api/v1/${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Refused(0, "The dashboard cannot be reached.");
  }
  const said = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) {
    if (res.status === 401 && path !== "/auth/session") window.dispatchEvent(new Event("signed-out"));
    throw new Refused(res.status, said.error ?? `The dashboard answered ${res.status}.`);
  }
  return said;
}

// One connection for the whole page. Whoever shows something listens for its name. The server says
// something every fifteen seconds, so a connection that is silent for longer is dead, whatever the browser
// thinks: a phone that slept, a network that changed.
const ears = new Set<(what: string) => void>();
const SILENCE = 40_000;
let line: Line | undefined;
let heard = 0;
let up = false;
const lookers = new Set<(up: boolean) => void>();
function say(now: boolean): void {
  if (up !== now) lookers.forEach((f) => f(now));
  up = now;
}
const tell = (what: string) => ears.forEach((f) => f(what));

// The program this page came from, and whether another one answers by now: a deployment.
const from = document.querySelector<HTMLMetaElement>('meta[name="build"]')?.content;
const newer = new Set<() => void>();
let replaced = false;
function answers(build: string): void {
  if (!from || build === from) return;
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

function connect(): void {
  line?.close();
  heard = Date.now();
  const mine = (line = wire.line());
  mine.onmessage = (e: MessageEvent<string>) => {
    heard = Date.now();
    if (e.data.startsWith("build:")) answers(e.data.slice(6));
    else if (e.data !== "here") tell(e.data);
  };
  mine.onerror = () => say(false);
  mine.onopen = () => {
    heard = Date.now();
    if (!up) tell("all"); // what was missed meanwhile
    say(true);
  };
}

let watched = false;
export function listen(): void {
  connect();
  if (watched) return;
  watched = true;
  window.setInterval(() => {
    if (!document.hidden && Date.now() - heard > SILENCE) {
      say(false);
      connect();
    }
  }, 5000);
  let left = 0;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) left = Date.now();
    else if (line?.readyState !== EventSource.OPEN || Date.now() - heard > SILENCE / 2) {
      say(false);
      connect();
    } else if (Date.now() - left > 5000) tell("all");
  });
  window.addEventListener("online", connect);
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
  replaced = false;
}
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
