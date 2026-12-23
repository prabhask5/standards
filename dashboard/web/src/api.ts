// The server's answers (../../model.go and api.go) and how a page gets and keeps them current.
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

export type State = "queued" | "running" | "passed" | "failed" | "standards" | "cancelled" | "none";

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
  last: { name: string; verdict: string; seconds: number }[];
  broken: { name: string; verdict: string; seconds: number }[];
}
export interface Failure extends Test {
  suite: string;
}
export interface Detail extends Run {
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
  release?: Release;
  since: number;
  issues: { repo: string; number: number; title: string; url: string; created: string }[];
  suites: { name: string; tier: number; tests: number; seconds: number; systems?: string[] }[];
  standard: { name: string; ok: boolean; says?: string }[];
  releases: boolean;
  open_pulls: number;
}
export interface Need {
  kind: "merge" | "red" | "release" | "nightly" | "standards";
  repo: string;
  title: string;
  text: string;
  link: string;
  pull?: Pull;
  at: string;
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
  app: string;
  app_id: number;
  address: string;
}

export class Refused extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/v1/${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Refused(0, "The dashboard cannot be reached.");
  }
  const said = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) {
    if (res.status === 401 && path !== "session") window.dispatchEvent(new Event("signed-out"));
    throw new Refused(res.status, said.error ?? `The dashboard answered ${res.status}.`);
  }
  return said;
}

// One connection for the whole page. Whoever shows something listens for its name.
const ears = new Set<(what: string) => void>();
let line: EventSource | undefined;
export function listen(): void {
  line?.close();
  line = new EventSource("/api/v1/events");
  let was = true;
  line.onmessage = (e: MessageEvent<string>) => ears.forEach((f) => f(e.data));
  line.onerror = () => (was = false);
  line.onopen = () => {
    if (!was) ears.forEach((f) => f("all")); // what was missed meanwhile
    was = true;
  };
}

const known = new Map<string, unknown>();

/** What an address answers, shown at once as it was last seen, and read again when a name it
 *  depends on is told. With `keep`, what is there stays until the answer to another question comes: for a
 *  list that is searched or grows. */
export function useData<T>(path: string, on: (what: string) => boolean = (what) => !what.startsWith("live:"), keep = false) {
  const [data, setData] = useState<T | undefined>(known.get(path) as T | undefined);
  const [error, setError] = useState("");
  const latest = useRef(path);
  latest.current = path;
  const again = useCallback(async () => {
    try {
      const got = await call<T>("GET", path);
      known.set(path, got);
      if (latest.current === path) {
        setData(got);
        setError("");
      }
    } catch (e) {
      if (latest.current === path) setError((e as Error).message);
    }
  }, [path]);
  useEffect(() => {
    const had = known.get(path) as T | undefined;
    if (had !== undefined || !keep) setData(had);
    setError("");
    void again();
    let timer = 0;
    const ear = (what: string) => {
      if (what !== "all" && !on(what)) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => void again(), 400); // events come in bursts
    };
    ears.add(ear);
    return () => {
      ears.delete(ear);
      window.clearTimeout(timer);
    };
  }, [path, again]);
  return { data, error, again };
}
