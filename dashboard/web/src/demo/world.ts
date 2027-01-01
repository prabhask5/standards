// The server of the demo: the answers of the real one over an invented GitHub (story.json, which a Go test
// records), moved to the present, and what follows when something is pressed. Runs go by in a quarter of a minute.
import { PeopleWorld } from "./people";
import { AppsWorld } from "./apps";
import { MacWorld } from "./mac";
import {
  from,
  type Agent,
  type Detail,
  type Device,
  type Entry,
  type File,
  type Finding,
  type Going,
  type Hooks,
  type Job,
  connect,
  type Hears,
  type Making,
  type Need,
  type PhoneApp,
  type Phones,
  type Prefs,
  type Passkey,
  type Pull,
  type PullPage,
  type PullPhone,
  type Repo,
  type Review,
  type Command,
  type CommandAt,
  type Machine,
  type MachinePage,
  type Place,
  type Printed,
  type Places,
  type Room,
  type Source,
  type Run,
  type State,
  type TestLine,
  type Token,
  type Week,
} from "../api";
import type { FirstRead } from "../loading";
import { BASE } from "../mode";
import type { Home } from "../pages/home";
import type { Session } from "../pages/gate";
import type { Standard } from "../pages/standard";
import type { Way } from "../push";
import { dayOf } from "../pages/iphone";
import { reviewed, said } from "./reviews";
import raw from "./story.json?raw";

/** A notification, as it goes to a phone (../../../push.go). */
export interface Push {
  title: string;
  text: string;
  link: string;
  go?: { name: string; url: string };
  url?: string;
  tag?: string;
}
const TEST: Push = {
  title: "✅ standards reaches this device",
  text: "This is how good news looks.\n⚠️ is for what standards or GitHub could not finish.\n❌ is for what failed.",
  link: "/settings/notifications",
};
interface Commit {
  sha: string;
  title: string;
  at: string;
  current: boolean;
  newer: boolean;
}
interface Standards {
  channel: { tag: string; commit: string; behind: number; past: Commit[] } | null;
  incidents: Run[];
  repos: Record<string, number>;
  repository: string;
}

/** How the server behaves just now. A scene changes some of it; without one it is as below. */
export interface How {
  /** What takes its time: `slow` a few seconds, `never` until it is let go. */
  pace: "quick" | "slow" | "never";
  /** Which addresses `pace` is about, and which of them fail. All, unless it is said. */
  only?: RegExp;
  fails?: RegExp;
  /** The server is not there at all. */
  gone?: boolean;
  /** What answers with something no page can show. */
  odd?: RegExp;
  /** This device has no signal. */
  lost?: boolean;
  /** What every press is refused with. */
  refuse?: string;
  /** A press is never answered. */
  busy?: boolean;
  /** Nor is this one, and whoever pressed stops waiting for it, sooner here than for a real one. */
  late?: boolean;
  /** A press does not get there, though the server is. */
  loses?: boolean;
  session?: Partial<Session>;
  first?: FirstRead;
  /** Nothing has happened yet. */
  empty?: boolean;
  /** The lists hold one of each kind there is. */
  each?: boolean;
  /** GitHub was last read long ago. */
  stale?: boolean;
  deaf?: string;
  /** The events do not arrive. */
  cut?: boolean;
  needs?: Need[];
  repo?: Partial<Repo>;
  standards?: Partial<Standards>;
  hooks?: Hooks;
  settings?: Partial<Prefs>;
  log?: string;
  held?: number;
  /** No update of a dependency is open. */
  people?: boolean;
  measured?: "nothing" | "little" | "stopped";
  /** The same for one repository. */
  measuredOf?: Record<string, "nothing" | "little" | "stopped">;
  /** GitHub makes the App, as if somebody had pressed Create there. */
  makesApp?: boolean;
  /** Nobody has an iPhone app. */
  noApps?: boolean;
}
const narrow = () => window.matchMedia("(max-width: 56.24rem), (max-width: 999px) and (max-height: 500px) and (pointer: coarse)").matches;
const NORMAL: How = { pace: "quick" };

const HOUR = 3600_000;
const DAY = 24 * HOUR;
export const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

export class No extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly code = status === 404 ? "not_there" : "github_down",
    readonly wait = 0,
  ) {
    super(message);
  }
}

/** The recording, with every time in it as long ago as it was then. */
function present(): { answers: Record<string, unknown>; pushes: Push[] } {
  // (what the server writes the dashboard's own address into)
  const story = JSON.parse(raw.replaceAll("https://ci.example.com", location.origin)) as {
    at: string;
    answers: Record<string, unknown>;
    pushes: Push[];
  };
  const then = Date.parse(story.at);
  const by = Date.now() - then;
  const midnight = new Date().setHours(0, 0, 0, 0);
  const move = (x: unknown, key = ""): unknown => {
    if (typeof x === "string") {
      if (/^(since|ends|membership)$/.test(key) && /^\d{4}-\d\d-\d\d$/.test(x))
        return new Date(Date.parse(x) + by).toISOString().slice(0, 10);
      if (!/^2\d{3}-\d\d-\d\dT[\d:.]+Z$/.test(x)) return x;
      // A day or a week of the metrics begins at the reader's midnight.
      if (key === "start") return new Date(midnight - Math.floor(then / DAY) * DAY + Date.parse(x) + HOUR).toISOString();
      return new Date(Date.parse(x) + by).toISOString();
    }
    if (Array.isArray(x)) return x.map((y) => move(y));
    if (x && typeof x === "object") {
      const at = (x as { t?: unknown; m?: unknown }).t;
      return Object.fromEntries(
        Object.entries(x).map(([k, v]) => [k, k === "t" && typeof at === "number" && "m" in x ? at + by / 1000 : move(v, k)]),
      );
    }
    return x;
  };
  return { answers: move(story.answers) as Record<string, unknown>, pushes: story.pushes };
}

/** A run that goes by: another one's jobs over a quarter of a minute, from a moment on. */
interface Playing {
  run: Run;
  like: Detail;
  from: number;
  /** Jobs that are not run again. */
  kept: Job[];
  /** It goes on for as long as the journey is about something else. */
  stays?: boolean;
  then: () => void;
}
const TICK = 400;
const WAITS = 1500;
const PLANS = 2500;
const RUNS = 14_000;
const SETUP = [
  { name: "set up the toolchain", seconds: 6.2, ok: true },
  { name: "JavaScript packages", seconds: 12, ok: true },
  { name: "browsers (chromium)", seconds: 18, ok: true },
];
const ends = (j: Job) => Date.parse(j.ended ?? j.started ?? j.queued);

export class World {
  how: How = NORMAL;
  readonly pushes: Push[];
  private readonly answers: Record<string, unknown>;
  private readonly runs: Run[];
  private readonly details = new Map<string, Detail>();
  private readonly pulls: Pull[];
  private readonly pages = new Map<string, PullPage>();
  private readonly files = new Map<string, File[]>();
  private readonly past: Pull[];
  readonly repos: Repo[];
  private readonly tests: TestLine[];
  /** The iPhone apps, and what each pull request makes of one. */
  readonly phones: Phones;
  readonly previews = new Map<string, PullPhone>();
  /** Those agents have, the jobs of CI that wait for one, and the minutes that are left. */
  readonly machines: Machine[] = [];
  /** The owner's own. */
  readonly mac = new MacWorld(this);
  /** The iPhone this is on. */
  readonly apps = new AppsWorld(this);
  readonly people = new PeopleWorld(this);
  /** What the owner's repositories are held to. */
  held: Standard = {
    repo: "alex/standards",
    version: "2026.12.29",
    updates: "by itself",
    may_write: [],
    repos: [],
  };
  /** The terminal that wants to give the dashboard an App. */
  offers?: { app: string; from: string; said: "" | "yes" | "no"; now: string };
  /** The repository over which a chat asks that reaches only GitHub. */
  post: Room["post"];
  sources: Source[] = [
    { name: "freestyle", title: "Freestyle", most: 3 },
    { name: "instabox", title: "InstaBox", most: 1 },
  ].map((x) => ({
    ...(x as Pick<Source, "name" | "title" | "most">),
    size: "4 cores and 8 GB",
    connected: false,
    ready: false,
    trying: false,
    checks: [],
    private: false,
    kvm: false,
    hours: null,
    going: [],
    room: false,
  }));
  readonly endedMachines: Machine[] = [];
  /** What was done on each, by its run. */
  readonly done = new Map<number, Pick<MachinePage, "all" | "kept" | "pictures" | "hold_for"> & { said: Map<number, Printed> }>();
  readonly waits = { linux: 0, macos: 0 };
  /** Who waits for one of them. */
  line: Place[] = [];
  minutes = 1872;
  private readonly kinds = { runs: new Map<string, Detail>(), pulls: new Map<string, PullPage>() };
  private standards: Standards;
  private settings: Prefs;
  private devices: Device[];
  private audit: Entry[] = [];
  private passcode = "";
  private wrong = 0;
  /** When a passcode is looked at again. */
  until = 0;
  /** What this server lets in, beside the browser that shows this. */
  passkeys: Passkey[] = [];
  tokens: Token[] = [];
  agents: Agent[] = [];
  private signedIn = true;
  private connected = true;
  private set = true;
  private readonly playing = new Map<string, Playing>();
  private waiting: (() => void)[] = [];
  private asked = 0;
  private readonly clock: number;
  private lines = new Set<DemoLine>();
  private next = 8000;
  private number = 400;

  constructor() {
    const { answers, pushes } = present();
    this.answers = answers;
    this.pushes = pushes;
    this.runs = this.got<{ runs: Run[] }>("runs?most=400").runs;
    this.pulls = this.got<Pull[]>("pulls");
    this.past = this.got<{ pulls: Pull[] }>("pulls/past?most=100").pulls;
    this.repos = this.got<Repo[]>("repos");
    this.tests = this.got<{ tests: TestLine[] }>("tests?most=5000").tests;
    this.standards = this.got<Standards>("standards");
    this.phones = this.got<Phones>("iphone");
    for (const a of this.phones.apps) a.icon = drawn(icon(a.name));
    for (const [path, x] of Object.entries(answers)) {
      if (/^pulls\/.*\/iphone$/.test(path)) this.previews.set(path.slice("pulls/".length, -"/iphone".length), looks(x as PullPhone));
      const id = path.split("/").slice(1).join("/");
      if (path.startsWith("runs/")) this.details.set(id, x as Detail);
      if (/^pulls\/.*\/files$/.test(path)) this.files.set(id.replace("/files", ""), x as File[]);
      else if (/^pulls\/.*\/\d+$/.test(path)) this.pages.set(id, x as PullPage);
    }
    for (const p of this.past) p.files ||= 2;
    for (const p of this.pulls) this.pages.get(`${p.repo}/${p.number}`)!.pull = p;
    this.looksAt(
      "alex/atlas/212",
      { did: "read the code, used it in 11 ways", summary: "Rows are read on every core. I would merge it once the order is right." },
      [
        {
          kind: "bug",
          state: "open",
          text: "The rows come back in the order the workers finish.",
          file: "src/import.rs",
          line: 48,
          how: "A file of 200,000 rows, on four cores.",
        },
      ],
    );
    this.looksAt(
      "alex/harbor/41",
      {
        agents: 3,
        did: "read the code, used it in 14 ways, looked at 8 pictures",
        summary: "Retries wait longer each time. I would merge it.",
      },
      reviewed(),
    );
    this.settings = {
      ...this.got<Prefs>("settings"),
      app: "alex-standards",
      app_id: 1234567,
      merge_anyway: true,
      review: true,
      address: location.origin,
    };
    // Every repository's rule lets the App through, as the reconciler writes it down.
    const asked = this.repos.find((r) => r.standard.length)!.standard.map(({ name }) => ({ name, ok: true }));
    for (const r of this.repos.filter((x) => x.pipeline !== "none")) {
      if (!r.standard.length) r.standard = asked;
      this.letThrough(r, true);
    }
    this.settings.notify = { ...this.settings.notify, quiet: true };
    this.devices = [
      { id: "1", name: narrow() ? "Safari on iPhone" : "Chrome on Mac", seen: ago(0), this: true },
      { id: "2", name: narrow() ? "Chrome on Mac" : "Safari on iPhone", seen: ago(26 * HOUR), this: false },
    ];
    this.audit = [
      { at: ago(3 * HOUR), action: "merge", target: "alex/atlas#210" },
      { at: ago(26 * HOUR), action: "release", target: "alex/atlas minor" },
      { at: ago(27 * HOUR), action: "rerun-failed", target: "alex/harbor/7628", error: "GitHub: This workflow run cannot be retried" },
    ];
    this.clock = window.setInterval(() => this.tick(), TICK);
    this.onAMac("alex/harbor", this.pages.get("alex/harbor/41")!.run!.id);
    // The run that goes on when the demo is opened is somewhere in its middle, and ends.
    const going = this.runs.find((r) => r.state === "running");
    if (going) this.play(going, this.passed(going.repo, "pr"), () => this.settled(going), Date.now() - WAITS - PLANS - RUNS / 3);
  }

  /** What fresh agents wrote that looked at a pull request. */
  private looksAt(pull: string, says: Partial<Review>, findings: Finding[]): void {
    const page = this.pages.get(pull)!;
    page.review = said(page.pull, says, findings);
    page.pull.review = page.review.is === "open" ? "open" : "reviewed";
    page.pull.findings = findings.filter((f) => f.state === "open").length;
  }

  /** The suites of an iPhone app, on a run of a repository that has one. */
  private onAMac(repo: string, id: number): void {
    const d = this.details.get(`${repo}/${id}`);
    const like = d?.jobs[0];
    if (!d || !like) return;
    const suite = (name: string, n: number, runner_seconds: number) => ({
      id: name,
      suite: name,
      tier: 2,
      runner_seconds,
      steps: [],
      tests: Array.from({ length: n }, (_, i) => ({
        name: `${name} ${i + 1}`,
        seconds: runner_seconds / n,
        verdict: "passed",
        attempts: 1,
      })),
    });
    d.jobs = [
      ...d.jobs,
      {
        ...like,
        id: like.id + 900,
        name: "ci / iphone",
        runner: "xcode-27",
        suites: [suite("iphone-build", 1, 170), suite("iphone-unit", 96, 110), suite("iphone-ui", 31, 280), suite("iphone-look", 8, 60)],
      },
    ];
  }

  private got = <T>(path: string) => this.answers[path] as T;

  /** Another world takes its place. */
  end(): void {
    window.clearInterval(this.clock);
    this.asked++;
    this.soon.forEach((x) => window.clearTimeout(x.timer));
    this.soon.clear();
    this.over = true;
  }
  private over = false;
  /** The page is opened anew. */
  restart = (): void => undefined;

  // ---- time ----------------------------------------------------------------------------------------

  /** Nothing takes any time: a journey is brought to one of its steps. */
  fast = false;
  private soon = new Set<{ timer: number; at: number; f: () => void }>();
  /** Does something in a while. */
  after(ms: number, f: () => void): void {
    if (this.over) return;
    const it = { timer: 0, at: Date.now() + ms, f };
    const now = () => {
      this.soon.delete(it);
      f();
    };
    this.soon.add(it);
    it.timer = window.setTimeout(now, this.fast ? 0 : ms);
  }
  private later = (ms: number) => new Promise<void>((go) => (this.fast ? go() : window.setTimeout(go, ms)));
  /** Whether something goes on by itself: a run, a signature, what follows a press. */
  get busy(): boolean {
    return this.soon.size > 0 || [...this.playing.values()].some((p) => !p.run.stopping && !p.stays);
  }
  /** Brings what goes on to its end. */
  finish(): void {
    for (let i = 0; i < 200 && this.busy; i++) {
      const next = [...this.soon].sort((a, b) => a.at - b.at)[0];
      if (next) {
        window.clearTimeout(next.timer);
        this.soon.delete(next);
        next.f();
        continue;
      }
      for (const p of [...this.playing.values()])
        if (!p.run.stopping && !p.stays) {
          p.from = Date.now() - WAITS - PLANS - RUNS - 1;
          p.run[p.run.attempt > 1 ? "started" : "created"] = new Date(p.from).toISOString();
          this.frame(p);
        }
    }
    this.tell("all");
    this.tell("iphone");
  }

  // ---- the line ------------------------------------------------------------------------------------

  live = (hears: Hears): (() => void) => {
    const l = new DemoLine(hears, (x) => this.lines.delete(x), this.dead());
    this.lines.add(l);
    return () => l.close();
  };
  tell(...what: string[]): void {
    this.lines.forEach((l) => l.say(what));
  }
  /** Another version of the dashboard is live. */
  deployed(): void {
    this.lines.forEach((l) => l.version("2027.01.02-made-up"));
  }
  private dead = () => !!(this.how.cut || this.how.gone || this.how.lost);
  /** Whether this device rings, what stands in the way of it, and who else does. */
  readonly bell = {
    way: "ready" as Way,
    home: false,
    on: true,
    gone: false,
    devices: [{ id: "2", name: narrow() ? "Chrome on Mac" : "Safari on iPhone" }],
  };
  ringing = () => ({ key: "", on: this.bell.on, gone: this.bell.gone, devices: this.bell.devices });
  bells(how: Partial<World["bell"]>): void {
    Object.assign(this.bell, how);
    document.dispatchEvent(new Event("visibilitychange")); // (whoever was in the system's settings comes back)
    this.tell("push");
  }
  /** A notification arrives; one about the same thing takes the place of the one that is there. */
  onRing: (p: Push | undefined) => void = () => undefined;
  rings(which: Push | string, as: Partial<Push> = {}): void {
    const p = typeof which === "string" ? this.pushes.find((x) => x.title.includes(which)) : which;
    if (!p) throw new Error(`no notification says “${String(which)}”`);
    this.onRing({ ...p, ...as });
  }
  /** Changes how the server behaves. What was asked before is never answered: whoever asked is gone. */
  be(how: Partial<How>): void {
    this.how = { ...NORMAL, ...how };
    this.asked++;
    this.waiting = [];
    this.lines.forEach((l) => l.cut(this.dead()));
  }
  /** Answers what waits, and everything from now on. */
  release(): void {
    const { pace: _, busy: __, fails: ___, gone: ____, refuse: _____, cut: ______, lost: _______, ...rest } = this.how;
    this.how = { ...rest, ...NORMAL };
    if (______ || _______) connect(); // (the page would try by itself, a little later)
    const all = this.waiting;
    this.waiting = [];
    all.forEach((f) => f());
  }

  // ---- answering -----------------------------------------------------------------------------------

  ask = async (path: string, init: RequestInit): Promise<Response> => {
    const at = new URL(path, "http://demo");
    const method = init.method ?? "GET";
    const body = typeof init.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {};
    const mine = this.asked;
    if (this.how.late && method !== "GET")
      return new Promise((_, no) => init.signal?.addEventListener("abort", () => no(new TypeError("nobody waits any more"))));
    if (this.how.loses && method !== "GET") throw new TypeError("it did not get there");
    await this.pause(method, at.pathname);
    // (The page itself asks once who is there, as it opens, and that may be the moment somebody presses Next.)
    if (mine !== this.asked && at.pathname !== "/api/v1/session") return new Promise<Response>(() => undefined);
    const { how } = this;
    if (how.gone || how.lost) throw new TypeError("nobody is there");
    try {
      if (!this.signedIn && !/^\/api\/v1\/(session|passcode|passkeys\/ask)/.test(at.pathname))
        throw new No(401, "Sign in first.", "signed_out");
      if (method === "GET" && how.fails?.test(at.pathname))
        throw new No(502, "GitHub did not answer in time. It is asked again by itself.");
      if (method !== "GET" && how.refuse && !at.pathname.startsWith("/api/v1/session")) throw new No(422, how.refuse);
      if (method === "GET" && how.odd?.test(at.pathname)) return answered(200, { odd: true });
      if (at.pathname.endsWith("/picture")) return this.mac.picture(at.pathname);
      return answered(200, await this.answer(method, at, body));
    } catch (e) {
      if (e instanceof No) return answered(e.status, { error: { code: e.code, message: e.message } }, e.wait);
      throw e;
    }
  };

  private async pause(method: string, path: string): Promise<void> {
    const { pace, only, busy } = this.how;
    const meant = method === "GET" ? !only || only.test(path) : false;
    const held = method === "GET" ? pace === "never" && meant : busy;
    if (held) await new Promise<void>((go) => this.waiting.push(go));
    else await this.later(method === "GET" ? (pace === "slow" && meant ? 2500 : 60) : 700);
  }

  private answer(method: string, at: URL, body: Record<string, unknown>): unknown {
    const [kind = "", owner = "", name = "", id = "", ...more] = at.pathname.split("/").slice(3).map(decodeURIComponent);
    const way = this.wayIn(method, [kind, owner], body);
    if (way !== undefined) return way;
    const repo = `${owner}/${name}`;
    const q = (n: string) => at.searchParams.get(n) ?? "";
    const most = Number(q("most")) || 100;
    const { how } = this;
    if (method === "GET")
      switch (kind) {
        case "home":
          return this.home();
        case "repos":
          return this.shownRepos();
        case "pulls":
          if (more[0] === "iphone") return this.preview(repo, id);
          if (id) return more[0] === "files" ? this.filesOf(repo, id) : this.pullPage(repo, id);
          if (owner === "past") return this.pastPulls(q("repo"), most);
          return how.empty
            ? []
            : how.each
              ? [...this.kinds.pulls.values()].map((p) => p.pull).filter((p) => p.state === "open")
              : how.people
                ? this.pulls.filter((p) => !p.bot)
                : this.pulls;
        case "runs":
          if (id) return this.runAnswer(repo, id, more);
          return this.runList(q("repo"), q("state"), most);
        case "tests":
          return name ? this.test(repo, q("test")) : this.testList(q("repo"), q("find"), q("order"), most);
        case "metrics":
          return this.metrics(q("repo"), Number(q("days")) || 30);
        case "machines":
          if (!id) return this.room();
          if (more[0] === "commands") return this.done.get(Number(id))?.said.get(Number(more[1])) ?? { text: "", lost: false };
          return this.machinePage(repo, Number(id));
        case "mac":
          return owner === "log" ? this.mac.log(q("repo"), Number(q("from")) || 0, q("until")) : this.mac.page();
        case "sources":
          return this.sourcesNow();
        case "standards":
          return how.empty ? { channel: null, incidents: [], repos: {}, repository: "" } : { ...this.standards, ...how.standards };
        case "iphone":
          return how.empty || how.noApps ? { page: "", phones: [], apps: [], people: [], used: 0, most: 100 } : this.apps.all();
        case "settings":
          return owner === "hooks"
            ? (how.hooks ?? { app: true, heard: ago(40_000), checks: true, every: 7 })
            : { ...this.settings, ...how.settings };
        case "audit":
          return how.empty ? [] : this.audit;
      }
    else {
      if (kind === "machines" && more[0] === "commands") return this.onCommand(repo, Number(id), Number(more[1]), more[2] ?? "");
      if (kind === "machines" && owner === "line") {
        if (name.startsWith("mac")) return (this.mac.moves(name, id === "front"), this.room());
        const p = this.line.find((x) => x.id === name)!;
        this.writes(id === "front" ? "move to the front of the line" : "take out of the line", `${p.repo}: ${p.what ?? ""}`);
        this.line = this.line.filter((x) => x !== p);
        if (id === "front") this.line = [{ ...p, moved: true }, ...this.line];
        this.lined();
        return this.room();
      }
      if (kind === "machines" && !id) return this.runsCommand(body);
      if (kind === "mac") return this.mac.does(method, at.pathname, body);
      if (kind === "sources") return this.onSource(method, owner as Source["name"], name ?? "", body);
      const done = this.act(method, kind, owner, repo, id, more[0] ?? "", body);
      if (done !== undefined) return done;
    }
    throw new No(404, "It is not there, or this dashboard may not see it.");
  }

  writes(action: string, target: string): void {
    this.audit = [{ at: ago(0), action, target }, ...this.audit];
  }

  /** Who may come in. */
  private wayIn(method: string, [what = "", one = ""]: string[], body: Record<string, unknown>): unknown {
    switch (`${method} ${what}${one && `/${one}`}`) {
      case "GET instance":
        return { name: "standards", version: from ?? "", api_version: 1, configured: true };
      case "GET session":
        return this.session();
      case "POST session":
        this.looks(String(body["passcode"]), 6);
        this.enter();
        return this.session();
      case "DELETE session":
        this.signedIn = false;
        return { ok: true };
      case "POST session/key":
        if (!String(body["key"]).startsWith("demo")) throw new No(401, "That is not the key in the server's log.", "wrong");
        return { ok: true };
      case "PUT passcode":
        if (this.set && !this.how.session?.choose) this.looks(String(body["now"]), 6);
        this.passcode = String(body["passcode"]);
        this.set = true;
        this.writes("set the passcode", "the dashboard");
        this.enter();
        return this.session();
      case "POST passcode/check":
        this.looks(String(body["passcode"]), 6);
        return { ok: true };
      case "POST passkeys/ask":
        return { challenge: "", host: "", name: "", user: "", algorithms: [], known: [] };
      case "POST session/passkey":
        this.enter();
        this.passkeys = this.passkeys.map((p, i) => (i ? p : { ...p, seen: ago(0) }));
        return this.session();
      case "GET standard":
        return this.standard();
      case "PUT standard": {
        const s = this.standard();
        const r = s.repos.find((x) => x.name === body["repo"]);
        if (body["updates"]) s.updates = body["updates"] as Standard["updates"];
        if (body["may_write"]) {
          const wrong = (body["may_write"] as string[]).find((n) => !/^[a-z0-9][a-z0-9-]*(\[bot\])?$/i.test(n));
          if (wrong) throw new No(400, `"${wrong}" is no name at GitHub.`, "bad_request");
          s.may_write = body["may_write"] as string[];
        }
        if (r && body["held"] !== undefined) r.held = !!body["held"];
        if (r && body["nightly"] !== undefined) r.nightly = !!body["nightly"];
        this.held = structuredClone(s);
        this.writes(
          r
            ? `${r.name.split("/")[1]} ${r.held ? (r.nightly ? "is held to the standard" : "has no nightly run") : "is not held to the standard"}`
            : "change the standard",
          s.repo,
        );
        return this.held;
      }
      case "POST standard/take": {
        const { newer: version, ...now } = this.standard();
        this.after(4000, () => {
          this.held = { ...now, version: version ?? now.version! };
          this.tell("standard");
        });
        this.writes("take the new version of standards", now.repo);
        return { ok: true };
      }
      case "GET github/given":
        if (!this.offers) throw new No(404, "Nobody asks for this any more. Run `standards setup dashboard` again.", "not_found");
        return this.offers;
      case "POST github/given":
        this.offers = { ...this.offers!, said: body["yes"] ? "yes" : "no" };
        if (body["yes"]) {
          this.settings = { ...this.settings, app: this.offers.app.replaceAll(" ", "-") };
          this.after(1500, () => this.tell("settings"));
        }
        return this.offers;
      case "GET passkeys":
        return this.passkeys;
      case "POST passkeys":
        this.writes("add a passkey", narrow() ? "iPhone" : "Mac");
        this.passkeys = [...this.passkeys, { id: `p${Date.now()}`, name: narrow() ? "iPhone" : "Mac", made: ago(0), seen: null }];
        return this.passkeys;
      case `DELETE passkeys/${one}`:
        this.writes("remove a passkey", this.passkeys.find((p) => p.id === one)!.name);
        return (this.passkeys = this.passkeys.filter((p) => p.id !== one));
      case "GET push":
        return this.ringing();
      case "PUT push":
        Object.assign(this.bell, { on: true, gone: false });
        return this.ringing();
      case "DELETE push/this":
        this.bell.on = false;
        return this.ringing();
      case `DELETE push/${one}`:
        this.bell.devices = this.bell.devices.filter((d) => d.id !== one);
        return this.ringing();
      case "POST push/test":
        this.after(900, () => this.rings(TEST));
        return { ok: true };
      case "GET devices":
        return this.devices;
      case "DELETE devices":
        this.signedIn = false;
        return { ok: true };
      case `DELETE devices/${one}`:
        this.writes("sign out", this.devices.find((d) => d.id === one)!.name);
        this.bell.devices = this.bell.devices.filter((d) => d.id !== one);
        return (this.devices = this.devices.filter((d) => d.id !== one));
      case "GET agents":
        return this.agents;
      case "POST agents/asks": {
        if (body["yes"] === undefined && !body["client_id"])
          throw new No(404, "This program is not known here any more. Connect it again from its side.", "not_there");
        if (body["yes"] === undefined) return { id: "claude", name: "Claude", host: "claude.ai" };
        if (body["yes"]) {
          const a = {
            id: "claude",
            name: "Claude",
            host: "claude.ai",
            made: ago(0),
            seen: ago(0),
            daily: !!body["daily"],
            lasting: !!body["lasting"],
          };
          this.agents = [a, ...this.agents.filter((x) => x.id !== a.id)];
          this.writes("connect an agent", a.name);
        }
        return { to: `${location.origin}${BASE}/settings/agents` };
      }
      case `PUT agents/${one}`:
        this.agents = this.agents.map((a) => (a.id === one ? { ...a, daily: !!body["daily"], lasting: !!body["lasting"] } : a));
        return this.agents;
      case `DELETE agents/${one}`:
        this.writes("disconnect an agent", this.agents.find((a) => a.id === one)!.name);
        return (this.agents = this.agents.filter((a) => a.id !== one));
      case "GET tokens":
        return this.tokens;
      case "POST tokens": {
        if (!String(body["name"]).trim()) throw new No(400, "Say what it is for.", "bad_request");
        const t = { id: `t${Date.now()}`, name: String(body["name"]).trim(), begin: "st_8Kq2", made: ago(0), seen: null };
        this.tokens = [t, ...this.tokens];
        this.writes("make a token", t.name);
        return { ...t, token: "st_8Kq2vTn6Yw3bLx9RdE5mHs7J-made-up", address: "https://ci.example.com" };
      }
      case `DELETE tokens/${one}`:
        this.writes("stop a token", this.tokens.find((t) => t.id === one)!.name);
        return (this.tokens = this.tokens.filter((t) => t.id !== one));
      case "GET github":
        if (!this.how.makesApp)
          throw new No(409, "The demo does not go to GitHub. There you would name the App and press Create, and come back here.");
        this.after(1200, () => {
          this.connected = true;
          this.reads();
          window.dispatchEvent(new Event("left")); // (as the page does that GitHub comes back to)
        });
        return new Promise(() => undefined);
      case "POST github":
        if (!String(body["key"]).includes("PRIVATE KEY"))
          throw new No(400, "That is not a private key as GitHub gives it: it begins with -----BEGIN.");
        this.connected = true;
        return { ok: true };
      case "PUT settings/review": {
        const on = !!body["on"];
        this.settings = { ...this.settings, review: on };
        this.audit = [{ at: ago(0), action: on ? "turn on" : "turn off", target: "Review before merging" }, ...this.audit];
        this.after(50, () => this.tell("log"));
        return { ...this.settings, ...this.how.settings };
      }
      case "PUT settings/merge-anyway": {
        const on = !!body["on"];
        this.settings = { ...this.settings, merge_anyway: on };
        this.audit = [{ at: ago(0), action: on ? "turn on" : "turn off", target: "Merge anyway" }, ...this.audit];
        this.repos
          .filter((r) => r.pipeline !== "none")
          .forEach((r, i) =>
            this.after(2500 + i * 1200, () => {
              if (this.settings.merge_anyway !== on) return; // it was turned back meanwhile
              this.letThrough(r, on);
              this.tell(`repo:${r.name}`);
            }),
          );
        this.after(50, () => this.tell("log"));
        return { ...this.settings, ...this.how.settings };
      }
    }
    return undefined;
  }

  /** A new version of standards is out. */
  newer(version: string): void {
    this.held = { ...this.standard(), newer: version };
    this.tell("standard");
  }

  private standard(): Standard {
    if (!this.held.repos.length)
      this.held.repos = this.repos
        .filter((r) => r.name !== this.held.repo)
        .map((r) => ({ name: r.name, private: r.private, held: r.pipeline !== "none", nightly: true, skips: [] }))
        .sort((a, b) => a.name.localeCompare(b.name));
    return this.held;
  }

  /** What opens it. */
  get code(): string {
    return this.passcode || "123456";
  }
  private session(): Session {
    const { set, passcode } = this;
    return {
      passcode: set,
      digits: set ? passcode.length || 6 : 0,
      signed_in: this.signedIn,
      choose: false,
      github: this.connected,
      passkey: this.passkeys.length > 0,
      wait: Math.max(0, Math.ceil((this.until - Date.now()) / 1000)),
      ...this.how.session,
    };
  }
  /** Whether it is the passcode. After five that are not nobody is let in for a while. */
  private looks(code: string, most: number): void {
    const { wait } = this.session();
    if (wait) throw new No(429, `Too many wrong tries. Try again in ${wait} seconds.`, "wait", wait);
    if (code === this.code) return void (this.wrong = 0);
    if (++this.wrong < most - 1) throw new No(401, "Not that one.", "wrong");
    this.until = Date.now() + 30_000;
    throw new No(429, "Too many wrong tries. Try again in 30 seconds.", "wait", 30);
  }

  private letThrough(r: Repo, on: boolean): void {
    r.standard = r.standard.map((x) => (x.name === "What the default branch takes" ? { ...x, apps: on ? [this.settings.app_id] : [] } : x));
  }

  private enter(): void {
    this.signedIn = true;
    this.wrong = 0;
    this.until = 0;
    const { passcode: _, signed_in: __, choose: ___, ...left } = this.how.session ?? {};
    this.how = { ...this.how, session: left };
  }

  // ---- reading -------------------------------------------------------------------------------------

  private home(): Home {
    const { how } = this;
    const deaf = how.deaf ? { deaf: how.deaf } : {};
    const first = how.first ? { first: how.first } : {};
    const synced = ago(how.stale ? 47 * 60_000 : 30_000);
    const week = this.got<Home>("home").week;
    if (how.empty || !this.connected) return { needs: [], going: [], signing: [], repos: [], week: [], synced, ...deaf, ...first };
    if (how.first) return { needs: [], going: [], signing: [], repos: [], week: [], synced, ...first };
    const repos = this.shownRepos();
    const needs: Need[] = how.noApps ? [] : this.phoneNeeds();
    for (const r of repos) {
      const run = this.runs.find((x) => x.id === r.main_run);
      if (r.main === "failed" && run)
        needs.push({
          kind: "red",
          repo: r.name,
          title: "Main is red",
          text: "The last run on the default branch failed.",
          link: `/runs/${r.name}/${run.id}`,
          at: run.created,
        });
      const a = r.after;
      const night = this.runs.find((x) => x.id === (a?.run ?? r.night_run));
      if (r.nightly === "failed" && night && (!a || a.state === "failed"))
        needs.push({
          kind: "nightly",
          repo: r.name,
          title: "The nightly run failed",
          text: a?.held
            ? `Nothing new failed, but standards could not finish the check of ${a.left.join(", ")}.`
            : a?.run
              ? `Still to pass: ${a.left.join(", ")}.`
              : "Everything, on every system, once a night.",
          link: `/runs/${r.name}/${night.id}`,
          at: night.created,
        });
    }
    for (const p of this.pulls) {
      const link = `/pulls/${p.repo}/${p.number}`;
      if (p.merge === "review" || p.merge === "finding")
        needs.push({
          kind: "review",
          repo: p.repo,
          title: p.title,
          text: p.merge === "finding" ? "1 finding is open" : "It waits for a review",
          link,
          pull: p,
          at: p.updated,
        });
      if (p.merge === "ready" || p.merge === "checking")
        needs.push({ kind: "merge", repo: p.repo, title: p.title, text: "Everything passed.", link, pull: p, at: p.updated });
      if (p.merge === "standards")
        needs.push({
          kind: "standards",
          repo: p.repo,
          title: p.title,
          text: "Nothing of the change failed; standards could not finish.",
          link,
          pull: p,
          at: p.updated,
        });
    }
    return {
      needs: how.needs ?? needs,
      going: this.runs.filter((r) => !r.ended && r.state !== "cancelled"),
      signing: how.noApps ? [] : this.signing(),
      repos,
      week,
      synced,
      ...deaf,
      ...first,
    };
  }

  private shownRepos(): Repo[] {
    if (this.how.empty) return [];
    for (const r of this.repos) r.open_pulls = this.pulls.filter((p) => p.repo === r.name).length;
    return this.repos.map((r) => (this.how.repo && r.name === "alex/atlas" ? { ...r, ...this.how.repo } : r));
  }

  private runList(repo: string, state: string, most: number) {
    if (this.how.empty) return { total: 0, runs: [] };
    const from = this.how.each
      ? [...this.kinds.runs.values()].map(({ jobs: _, failures: __, flakes: ___, broken: ____, ...r }) => r)
      : this.runs;
    const all = from.filter((r) => (!repo || r.repo === repo) && (!state || r.state === state));
    return { total: all.length, runs: all.slice(0, most) };
  }

  private pastPulls(repo: string, most: number) {
    if (this.how.empty) return { total: 0, pulls: [], repos: [] };
    const all = this.past.filter((p) => !repo || p.repo === repo);
    return { total: all.length, pulls: all.slice(0, most), repos: [...new Set(this.past.map((p) => p.repo))] };
  }

  private pullPage(repo: string, number: string): PullPage {
    const at = `${repo}/${number}`;
    const page = this.kinds.pulls.get(at) ?? this.pages.get(at);
    if (page) return { ...page, ...(page.run ? { run: this.detail(page.run.repo, page.run.id) ?? page.run } : {}) };
    const past = this.past.find((p) => p.repo === repo && p.number === Number(number));
    if (!past) throw new No(404, "It is not there, or this dashboard may not see it.");
    const run = this.runs.find((r) => r.repo === repo && r.title === past.title && r.mode === "pr");
    const all = { pull: past, body: `<p>It was ${past.state} a while ago. What it changed is in the last tab.</p>`, talk: [] };
    return run ? { ...all, run: this.detail(repo, run.id)! } : all;
  }

  private filesOf(repo: string, number: string): File[] {
    return this.files.get(`${repo}/${number}`) ?? this.files.get("alex/atlas/212")!;
  }

  /** A run with its jobs. Of most only the line is recorded: they have the jobs of one like them. */
  detail(repo: string, id: number): Detail | undefined {
    const at = `${repo}/${id}`;
    const had = this.kinds.runs.get(at) ?? this.details.get(at);
    if (had) return had;
    const run = this.runs.find((r) => r.repo === repo && r.id === id);
    if (!run) return undefined;
    const like =
      [...this.details.values()].find((d) => d.repo === repo && d.state === run.state && d.mode === run.mode) ??
      this.passed(repo, run.mode);
    const by = Date.parse(run.created) - Date.parse(like.created);
    const made = { ...moved(like, by), ...run };
    this.details.set(at, made);
    return made;
  }

  private passed(repo: string, mode: Run["mode"]): Detail {
    const all = [...this.details.values()].filter((d) => d.repo === repo && d.state === "passed" && !this.playing.has(at(d)));
    return all.find((d) => d.mode === mode) ?? all.find((d) => d.mode === "main") ?? this.details.get("alex/atlas/7675")!;
  }

  private runAnswer(repo: string, id: string, [what = "", job = ""]: string[]): unknown {
    const run = this.detail(repo, Number(id));
    if (!run) throw new No(404, "It is not there, or this dashboard may not see it.");
    if (what === "live") return this.liveOf(run);
    if (what === "jobs") {
      if (this.how.log !== undefined) return { text: this.how.log, cut: false };
      const j = run.jobs.find((x) => String(x.id) === job);
      const name = j?.name.split(" / ").at(-1) ?? "unit";
      return { text: logOf(name, j?.suites?.flatMap((s) => s.tests) ?? [], j?.state === "failed"), cut: true };
    }
    const r = this.repos.find((x) => x.name === repo);
    return r?.after && r.night_run === run.id ? { ...run, after: r.after } : run;
  }

  /** What the tests of the jobs that run have said by now. */
  private liveOf(run: Detail): Going[] {
    const p = this.playing.get(at(run));
    if (!p) return [];
    const now = Date.now();
    return this.lanes(p)
      .filter((x) => now >= x.started && now < x.ended)
      .map((x) => {
        const [first, ...others] = x.like.suites?.flatMap((s) => s.tests) ?? [];
        const wrong = (t: { verdict: string }) => t.verdict === "failed" || t.verdict === "timed-out";
        // What fails is early among them: there is time to see it said before the suite has ended.
        const tests = [...(first ? [first] : []), ...others.filter(wrong), ...others.filter((t) => !wrong(t))];
        const done = tests.slice(0, Math.floor(((now - x.started) / (x.ended - x.started)) * (tests.length + 1)));
        const line = (t: (typeof tests)[number]) => ({ name: t.name, verdict: t.verdict, seconds: t.seconds });
        const bad = done.filter(wrong);
        const name = x.like.name.split(" / ").at(-1)!;
        // What it sets up comes one after the other in the time before its first test ends.
        const recorded = x.like.suites?.[0]?.steps ?? [];
        const setup = recorded.length > 2 ? recorded : [...recorded, ...SETUP.slice(recorded.length)];
        const ready = Math.min(
          setup.length - 1,
          Math.floor(((now - x.started) / (x.ended - x.started)) * (tests.length + 1) * setup.length),
        );
        return {
          job: name,
          suite: x.like.suites?.[0]?.suite ?? name,
          passed: done.length - bad.length,
          failed: bad.length,
          skipped: 0,
          ended: false,
          doing: done.length ? "" : setup[ready]!.name,
          steps: done.length ? setup : setup.slice(0, ready),
          last: done.slice(-6).reverse().map(line),
          broken: bad.map(line),
        };
      });
  }

  private testList(repo: string, find: string, order: string, most: number) {
    if (this.how.empty) return { total: 0, held: 0, tests: [] };
    const words = find.toLowerCase().split(/\s+/).filter(Boolean);
    const all = this.tests.filter(
      (t) => (!repo || t.repo === repo) && words.every((w) => `${t.repo} ${t.suite} ${t.name}`.toLowerCase().includes(w)),
    );
    if (order === "slow") all.sort((a, b) => b.seconds - a.seconds);
    const held = this.how.held ?? this.tests.filter((t) => t.held && (!repo || t.repo === repo)).length;
    return { total: all.length, held, tests: all.slice(0, most) };
  }

  /** Whoever opened a pull request closes it. */
  gives(repo: string, number: number): void {
    this.onPull(repo, number, "close");
    this.tell("all");
  }
  /** What a pull request made of an app is no longer kept, and its pictures are main's now. */
  dayLater(pull: string): void {
    const p = this.previews.get(pull)!;
    p.state = "none";
    delete p.making;
    if (p.pictures) Object.assign(p.pictures, { changed: 0, steps: [], gone: [] });
    this.tell("iphone");
  }

  /** Tests are put aside, on another screen. */
  aside(...names: string[]): void {
    for (const t of this.tests) if (names.includes(t.name)) t.held = { test: `${t.suite}::${t.id}`, since: "", clean: 0, needs: 20 };
  }

  private test(repo: string, test: string): TestLine {
    const { [`tests/${repo}?test=${encoded(test)}`]: page } = this.answers;
    const line = this.tests.find((t) => t.repo === repo && `${t.suite}::${t.id}` === test);
    if (test === "unit::nobody runs it any more")
      return {
        repo,
        suite: "unit",
        id: "nobody runs it any more",
        name: "nobody runs it any more",
        runs: 0,
        failures: 0,
        flakes: 0,
        clean: 0,
        seconds: 0,
        last: ago(90 * DAY),
      };
    if (!page || !line) throw new No(404, "No run that is kept has this test.");
    const { held: _, ...rest } = page as TestLine;
    return { ...rest, ...(line.held ? { held: line.held } : {}) };
  }

  private metrics(repo: string, days: number): unknown {
    const all = this.got<{ runs: unknown[]; weeks: Week[] }>(`metrics?repo=${repo}&days=${days}`) ?? this.got(`metrics?repo=&days=${days}`);
    const measured = this.how.measuredOf?.[repo] ?? this.how.measured;
    if (this.how.empty || measured === "nothing") return { ...all, runs: [], weeks: [] };
    if (measured === "stopped") {
      // Every run of it was cancelled, on main too: there are some, and nothing in them to draw.
      const week = (w: Week) => ({ ...w, passed: 0, failed: 0, standards: 0, whole: null, slow: null, minutes: 0, checks: 0, runs: 3 });
      const runs = (all.runs as { m: string }[]).filter((r) => r.m === "main").slice(-3);
      return { ...all, again: [], suites: [], tiers: [], runs: runs.map((r) => ({ ...r, s: "cancelled" })), weeks: all.weeks.map(week) };
    }
    if (measured === "little") {
      const before = Object.fromEntries(Object.keys((all as unknown as { before: object }).before).map((k) => [k, null]));
      return { ...all, again: [], suites: [], runs: all.runs.slice(-3), weeks: all.weeks.slice(-1), before };
    }
    return all;
  }

  // ---- what is pressed -----------------------------------------------------------------------------

  private act(method: string, kind: string, owner: string, repo: string, id: string, what: string, body: Record<string, unknown>): unknown {
    const write = (action: string, target: string) => {
      this.writes(action, target);
      this.after(50, () => this.tell("all"));
    };
    switch (kind) {
      case "pulls":
        write(what, `${repo}#${id}`);
        return this.onPull(repo, Number(id), what);
      case "runs":
        write(what, `${repo}/${id}`);
        return this.onRun(repo, Number(id), what);
      case "repos":
        write(id, repo + (body["suite"] ? ` ${String(body["suite"])}` : body["kind"] ? ` ${String(body["kind"])}` : ""));
        return this.onRepo(repo, id, body);
      case "tests": {
        const some = this.tests.filter((t) =>
          owner ? t.repo === repo && `${t.suite}::${t.id}` === body["test"] : t.held && (!body["repo"] || t.repo === body["repo"]),
        );
        for (const t of some)
          if (body["held"]) t.held = { test: `${t.suite}::${t.id}`, since: "", clean: 0, needs: 20 };
          else delete t.held;
        write(body["held"] ? "quarantine" : "release-test", owner ? `${repo} ${String(body["test"])}` : "every test");
        return { ok: true };
      }
      case "iphone": {
        const what = repo.split("/")[1]!;
        return what === "install" ? this.apps.install(owner, Number(body["pull"] ?? 0)) : this.onApp(owner, what, body, write);
      }
      case "people":
        return this.people.does(method, owner, repo.split("/")[1] ?? "", body, write);
      case "iphones":
        return method === "POST" ? this.apps.invite() : this.apps.change(owner, method, body);
      case "machines": {
        const m = this.machines.find((x) => x.repo === repo && x.run === Number(id));
        if (!m) throw new No(404, "It is not there any more.");
        this.hired(m, { state: "stopping", what: undefined });
        write("stop a machine", `${repo} run ${id}`);
        this.after(3500, () => this.ended(m));
        return this.room();
      }
      case "standards": {
        const c = this.standards.channel!;
        const to = c.past.findIndex((x) => x.sha === body["commit"]);
        this.standards = {
          ...this.standards,
          channel: {
            ...c,
            commit: String(body["commit"]),
            behind: to,
            past: c.past.map((x, i) => ({ ...x, current: i === to, newer: i < to })),
          },
        };
        write("move", `v2 to ${String(body["commit"]).slice(0, 7)}`);
        return { ok: true };
      }
      case "settings":
        if (method === "PUT") {
          const now = body as Partial<Prefs>;
          this.settings = {
            ...this.settings,
            auto_patch: now.auto_patch ?? this.settings.auto_patch,
            auto_minor: now.auto_minor ?? this.settings.auto_minor,
            notify: now.notify ?? this.settings.notify,
          };
          write("settings", "changed");
          return this.settings;
        }
        return { ok: true };
    }
    return undefined;
  }

  private onPull(repo: string, number: number, what: string): Pull {
    const key = `${repo}/${number}`;
    const p =
      this.pulls.find((x) => x.repo === repo && x.number === number) ??
      this.past.find((x) => x.repo === repo && x.number === number) ??
      this.kinds.pulls.get(key)?.pull;
    if (!p) throw new No(404, "It is not there.");
    const leaves = (state: "merged" | "closed") => {
      p.state = state;
      p.ended = p.updated = ago(0);
      this.drop(this.pulls, p);
      this.drop(this.past, p);
      this.past.unshift(p);
    };
    const page = this.kinds.pulls.get(key) ?? this.pages.get(key);
    const again = (title = p.title) => {
      p.merge = "waiting";
      p.ci = "running";
      const old = page?.run;
      const run = old && what === "rerun" ? this.rerun(old, true) : this.start(repo, "pr", title, p.branch, number);
      if (page) page.run = this.detail(repo, run.id)!;
    };
    switch (what) {
      case "merge":
      case "merge-anyway":
      case "merge-unreviewed":
        leaves("merged");
        this.after(1500, () => this.onMain(repo, p.title));
        break;
      case "close":
        leaves("closed");
        break;
      case "reopen":
        p.state = "open";
        delete p.ended;
        [p.merge, p.ci, p.review] = ["ready", "passed", "none"];
        this.drop(this.past, p);
        this.pulls.unshift(p);
        break;
      case "rerun":
      case "update":
        again();
        break;
      case "revert": {
        const back: Pull = {
          ...p,
          number: ++this.number,
          title: `Revert “${p.title}”`,
          state: "open",
          branch: `revert-${number}`,
          created: ago(0),
          updated: ago(0),
          merge: "waiting",
          ci: "running",
          review: "none",
          bot: false,
        };
        delete back.ended;
        this.pulls.unshift(back);
        const run = this.start(repo, "pr", back.title, back.branch, back.number);
        this.pages.set(`${repo}/${back.number}`, {
          pull: back,
          body: `<p>Takes back #${number}.</p>`,
          talk: [],
          run: this.detail(repo, run.id)!,
        });
        break;
      }
    }
    return p;
  }

  private onRun(repo: string, id: number, what: string): Run {
    const d = this.detail(repo, id);
    if (!d) throw new No(404, "It is not there.");
    if (what === "cancel") {
      this.change(d, { stopping: true });
      this.after(4000, () => {
        this.playing.delete(at(d));
        const now = this.detail(repo, id)!;
        const jobs = now.jobs.map((j) => (j.ended ? j : { ...j, state: "cancelled" as State, ended: ago(0) }));
        this.change({ ...now, jobs }, { stopping: false, state: "cancelled", ended: ago(0) });
        this.tell(`run:${at(d)}`);
      });
      return this.lineOf(d);
    }
    return this.rerun(d, what === "rerun-failed");
  }

  private onRepo(repo: string, what: string, body: Record<string, unknown>): unknown {
    const r = this.repos.find((x) => x.name === repo)!;
    const soon = (f: () => void) => this.after(2500, f);
    switch (what) {
      case "nightly":
        soon(() => this.start(repo, "nightly", "Nightly", r.default));
        break;
      case "fix":
        if (!r.after || r.after.state !== "failed") throw new No(409, "no nightly run is left that failed");
        soon(() => this.checks(r));
        break;
      case "suite":
        soon(() => this.start(repo, "one", `One suite, ${String(body["suite"])}`, String(body["ref"] || r.default)));
        break;
      case "release":
        if (r.releasing) throw new No(409, "a release of it is being made already");
        r.releasing = true;
        soon(() => {
          const run = this.start(repo, "release", `Release (${String(body["kind"])})`, r.default, undefined, () => {
            r.releasing = false;
            delete r.making_run;
            const [a = 0, b = 0, c = 0] = (r.release?.tag ?? "v0.0.0").slice(1).split(/[.-]/).map(Number);
            const tag =
              { major: `v${a + 1}.0.0`, minor: `v${a}.${b + 1}.0`, patch: `v${a}.${b}.${c + 1}`, pre: `v${a}.${b + 1}.0-pre.1` }[
                String(body["kind"])
              ] ?? `v${a}.${b + 1}.0`;
            r.release = { id: ++this.next, tag, published: ago(0), url: `https://github.com/${repo}/releases/tag/${tag}` };
            r.since = 0;
          });
          r.making_run = run.id;
        });
        break;
      case "withdraw":
        r.release = { id: 1, tag: "v1.3.2", published: ago(12 * DAY), url: `https://github.com/${repo}/releases/tag/v1.3.2` };
        r.since = 9;
    }
    return { ok: true };
  }

  // ---- iPhone apps ---------------------------------------------------------------------------------

  app = (repo: string): PhoneApp => this.phones.apps.find((a) => a.repo === repo)!;

  private preview(repo: string, number: string): PullPhone {
    const it = this.previews.get(`${repo}/${number}`);
    if (!it || this.how.noApps) return { state: "none" };
    const app = this.phones.apps.find((a) => a.repo === repo);
    return { ...it, ...(app ? { app: this.apps.app(app) } : {}) };
  }

  private phoneNeeds(): Need[] {
    const out: Need[] = this.people.needs();
    const its = this.phones.apps.find((a) => a.trouble && !a.trouble.again);
    const wrong = this.phones.trouble ?? its?.trouble;
    if (wrong)
      out.push({
        kind: "apple",
        repo: this.phones.trouble ? "" : its!.repo,
        title: wrong.title,
        text: wrong.text,
        link: this.phones.trouble ? "/apps" : `/repos/${its!.repo}`,
        ...(wrong.link ? { url: wrong.link } : {}),
        at: ago(20 * 60_000),
      });
    for (const a of this.phones.apps) {
      const has = a.installed.find((x) => x.newer) ?? a.installed[0];
      if (!has && a.newest && this.phones.phones.length && Date.now() - Date.parse(a.newest.released) < 7 * DAY)
        out.push({
          kind: "app",
          repo: a.repo,
          title: `${a.name} ${a.newest.version} is ready`,
          text: "It is on no iPhone yet.",
          link: `/repos/${a.repo}`,
          url: a.page,
          at: a.newest.released,
        });
      if (!has?.newer || !a.newest) continue;
      // (from day to day, as the server counts: from this moment on it would be one less in the afternoon)
      const days = Math.max(0, Date.parse(has.ends ?? "2099-01-01") / DAY - Math.floor(Date.now() / DAY));
      const all = { repo: a.repo, link: `/repos/${a.repo}`, url: a.page, at: a.newest.released };
      if (has.version !== a.newest.version)
        out.push({
          ...all,
          kind: "app",
          title: `${a.name} ${a.newest.version} is ready`,
          text: this.phones.phones.length > 1 ? `${has.name} has ${has.version}.` : `You have ${has.version}.`,
        });
      else if (days <= 30)
        out.push({
          ...all,
          kind: "renew",
          title: `${a.name} opens until ${dayOf(has.ends!)}`,
          text: "Signed again. Install it once.",
          days,
        });
    }
    return out;
  }

  private signing(): Home["signing"] {
    const of = (a: PhoneApp, name: string, link: string, making: Making | undefined) =>
      making ? [{ app: a.id, name, repo: a.repo, link, making }] : [];
    return [
      ...this.phones.apps.flatMap((a) => of(a, `${a.name} ${a.making?.version ?? ""}`.trim(), `/repos/${a.repo}`, a.making)),
      ...[...this.previews].flatMap(([key, x]) => {
        const [owner, name, number] = key.split("/");
        const a = this.phones.apps.find((y) => y.repo === `${owner}/${name}`);
        return a ? of(a, `${a.name} #${number}`, `/pulls/${key}`, x.making) : [];
      }),
    ];
  }

  /** A signature, step by step in some seconds. */
  sign(show: (it: Making | undefined) => void, version: string | undefined, then: () => void): void {
    const base = { ...(version ? { version } : {}), of: 26, at: ago(0) };
    const step = (n: number) => {
      show(n < 26 ? { ...base, state: n < 0 ? "waiting" : "signing", step: Math.max(0, n) } : undefined);
      if (n >= 26) then();
      else this.after(n < 0 ? 2500 : 260, () => step(n + 1));
      this.tell("iphone");
    };
    step(-1);
  }

  /** A version is signed, and is on the page. */
  comesOut(app: PhoneApp, version: string, notes: string[]): void {
    this.sign(
      (it) => (it ? (app.making = it) : delete app.making),
      version,
      () => {
        if (app.newest) app.earlier = [app.newest, ...app.earlier];
        app.newest = {
          version,
          released: ago(0),
          ends: new Date(Date.now() + 364 * DAY).toISOString().slice(0, 10),
          size: 18_000_000,
          notes,
        };
        app.changes = 0;
        for (const h of app.installed) h.newer = true;
      },
    );
  }

  private onApp(id: string, what: string, body: Record<string, unknown>, write: (action: string, target: string) => void): PhoneApp {
    const a = this.phones.apps.find((x) => x.id === id);
    if (!a) throw new No(404, "It is not there.");
    const [, minor = 0, patch = 0] = (a.newest?.version ?? "1.0.0").split(".").map(Number);
    switch (what) {
      case "try": {
        const key = `${a.repo}/${String(body["pull"])}`;
        const p = this.previews.get(key)!;
        write("try", `${a.repo}#${String(body["pull"])}`);
        this.sign(
          (it) => {
            if (it) Object.assign(p, { making: it, state: it.state });
            else delete p.making;
          },
          undefined,
          () => Object.assign(p, { state: "ready", size: 18_000_000 }),
        );
        break;
      }
      case "back":
        write("back", `${a.name} ${String(body["version"])}`);
        this.comesOut(a, `1.${minor}.${patch + 1}`, [`${String(body["version"])} again`]);
        break;
      case "withdraw":
        write("withdraw", `${a.name} ${String(body["version"])}`);
        this.after(2500, () => {
          const [first, ...rest] = a.earlier;
          if (first) Object.assign(a, { newest: { ...a.newest, ...first }, earlier: rest });
          for (const h of a.installed) h.newer = h.version !== a.newest?.version;
          this.tell("iphone");
        });
        break;
      case "release": {
        write("release", `${a.name} ${String(body["kind"])}`);
        const version = body["kind"] === "patch" ? `1.${minor}.${patch + 1}` : `1.${minor + 1}.0`;
        this.after(2500, () => {
          this.start(a.repo, "main", "CI", "main", undefined, () => this.comesOut(a, version, ["What was merged since"]));
        });
        break;
      }
      case "send":
        this.after(900, () =>
          this.rings({
            title: `✅ ${a.name} ${a.newest?.version ?? ""}`,
            text: "Press to install it on this iPhone.",
            link: `/apps/${a.id}`,
          }),
        );
        break;
      case "pushes":
        a.pushes = !!body["on"];
        write(a.pushes ? "pushes on" : "pushes off", a.name);
    }
    this.tell("iphone");
    return this.apps.app(a);
  }

  // ---- a night that failed ---------------------------------------------------------------------------

  /** Last night two suites of atlas failed, one of them on fedora alone. Nothing was merged since. */
  badNight(): Repo {
    const r = this.repo("alex/atlas");
    const was = this.like(r.name, "nightly", "passed");
    const good = moved(was, Date.now() - 5 * HOUR - Date.parse(was.created));
    const id = ++this.next;
    const jobs = [...good.jobs.slice(0, 3), ...["browser", "restore@fedora"].map((s, i) => this.jobOf(good, s, 900 + i, true))];
    const night: Detail = { ...good, id, title: "Nightly", state: "failed", failed: 2, jobs, failures: failuresOf(jobs), flakes: [] };
    this.details.set(at(night), night);
    this.runs.unshift(this.lineOf(night));
    this.runs.sort((a, b) => Date.parse(b.created) - Date.parse(a.created));
    r.nightly = "failed";
    r.night_run = id;
    r.after = {
      state: "failed",
      left: ["browser", "restore@fedora"],
      fixed: [],
      gone: [],
      off: "Nothing was merged since. The same code passing now would be a flaky test, not a fix.",
    };
    return r;
  }
  /** It is found that a night failed only because standards has a newer version. */
  whose(r: Repo): void {
    const { off: _, ...a } = r.after!;
    r.after = { ...a, state: "standards", ours: a.left };
    const night = this.runs.find((x) => x.id === r.night_run)!;
    Object.assign(night, { ours: true });
    Object.assign(this.details.get(at(night))!, { ours: true });
    this.tell("all");
  }
  /** What is left of the night runs again, alone. `fails` are the suites that fail once more; `held` is one GitHub has no
   *  machine for; `lost` one that is no suite any more. */
  checks(r: Repo, fails: string[] = [], held = false): Run {
    const a = r.after!;
    const like = this.like(r.name, "nightly", "passed");
    const jobs = a.left.map((s, i) => this.jobOf(like, s, 950 + i, fails.includes(s), i));
    const state = fails.length ? "failed" : held ? "standards" : "passed";
    const title = `Nightly fix: ${a.left.join(", ")}`;
    const run = this.start(
      r.name,
      "one",
      title,
      r.default,
      undefined,
      () => {
        if (r.after?.run !== run.id) return;
        const { off: _, ...was } = r.after;
        const passed = held ? [] : was.left.filter((s) => !fails.includes(s));
        r.after = {
          ...was,
          state: held || fails.length ? "failed" : "fixed",
          left: was.left.filter((s) => !passed.includes(s)),
          fixed: [...was.fixed, ...passed.map((suite) => ({ suite, run: run.id }))],
          ...(held ? { held } : {}),
        };
        this.tell(`run:${r.name}/${r.night_run!}`);
      },
      { ...like, state, failed: fails.length, jobs, failures: failuresOf(jobs), flakes: [], broken: [], minutes: 2 },
    );
    run.checks = r.night_run!;
    const { off: _, held: __, ...rest } = a;
    r.after = { ...rest, state: "checking", run: run.id };
    this.tell(`repo:${r.name}`);
    this.tell(`run:${r.name}/${r.night_run!}`);
    return run;
  }
  /** A job for one suite, from one that was recorded. */
  private jobOf(d: Detail, suite: string, id: number, fails: boolean, late = 0): Job {
    const like = structuredClone(d.jobs.find((j) => (j.suites?.[0]?.tests.length ?? 0) > 2) ?? d.jobs.at(-1)!);
    const [name = "", on] = suite.split("@");
    const said = SAYS[name] ?? ["It works"];
    const tests = said.map((text, i) => ({
      ...like.suites![0]!.tests[0]!,
      id: `${name}-${i}`,
      name: text,
      seconds: 4 + i * 3,
      verdict: (fails && i === said.length - 1 ? "failed" : "passed") as "failed" | "passed",
      ...(fails && i === said.length - 1
        ? { message: "expected 200, received 503", file: `tests/${name}.rs`, line: 41, command: `standards run ${name}` }
        : {}),
    }));
    const suites = [{ ...like.suites![0]!, id: on ? `${name}-${on}` : name, suite: name, tests }];
    const back = (t: string | undefined) => new Date(Date.parse(t!) + late * 30_000).toISOString();
    return {
      ...like,
      id,
      name: `ci / ${on ? `${name}-${on}` : name}`,
      state: fails ? "failed" : "passed",
      started: back(like.started),
      ended: back(like.ended),
      suites,
    };
  }

  // ---- runs that go by -----------------------------------------------------------------------------

  /** Main of a repository runs, as after a merge. */
  onMain(repo: string, title: string, fails = false): Run {
    const r = this.repos.find((x) => x.name === repo)!;
    const like = fails ? [...this.details.values()].find((d) => d.repo === repo && d.mode === "main" && d.state === "failed") : undefined;
    const run = this.start(
      repo,
      "main",
      title,
      r.default,
      undefined,
      () => {
        r.main = fails ? "failed" : "passed";
        r.main_run = run.id;
        // What is merged of an app comes out as its next version.
        const app = this.app(repo) as PhoneApp | undefined;
        const [, minor = 0] = (app?.newest?.version ?? "1.0.0").split(".").map(Number);
        if (app && !fails) this.comesOut(app, `1.${minor + 1}.0`, [title]);
      },
      like,
    );
    r.pushed = ago(0);
    r.since++;
    return run;
  }

  start(
    repo: string,
    mode: Run["mode"],
    title: string,
    branch: string,
    pull?: number,
    then: () => void = () => undefined,
    like = this.passed(repo, mode),
  ): Run {
    const id = ++this.next;
    const commit = Array.from({ length: 40 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
    const run: Run = {
      repo,
      id,
      attempt: 1,
      title,
      branch,
      commit,
      event: "push",
      mode,
      state: "queued",
      created: ago(0),
      started: ago(0),
      url: `https://github.com/${repo}/actions/runs/${id}`,
      recorded: false,
      ...(pull ? { pull } : {}),
    };
    this.runs.unshift(run);
    this.play(run, like, () => {
      this.settled(run);
      then();
    });
    return run;
  }

  private rerun(old: Run, onlyFailed: boolean): Run {
    const d = this.detail(old.repo, old.id)!;
    const run = this.runs.find((r) => r.repo === old.repo && r.id === old.id) ?? this.lineOf(d);
    const now = ago(0);
    const good = onlyFailed ? d.jobs.filter((j) => j.state === "passed").map((j) => ({ ...j, queued: now })) : [];
    Object.assign(run, { attempt: d.attempt + 1, started: now, state: "queued", recorded: false });
    for (const k of ["ended", "failed", "tests", "flaky", "minutes", "incidents", "stopping", "held"] as const) delete run[k];
    const all = this.passed(run.repo, run.mode);
    const names = new Set(good.map((j) => j.name));
    this.play(run, { ...all, jobs: all.jobs.filter((j) => !names.has(j.name)) }, () => this.settled(run), Date.now(), good);
    return run;
  }

  private settled(run: Run): void {
    const its = (x: Pull) => x.repo === run.repo && x.number === run.pull;
    const p = this.pulls.find(its) ?? [...this.kinds.pulls.values()].map((x) => x.pull).find(its);
    if (p) {
      p.ci = run.state;
      p.merge = run.state === "passed" ? "ready" : "failing";
      p.updated = ago(0);
    }
    const r = this.repos.find((x) => x.name === run.repo);
    if (r && run.mode === "nightly") [r.nightly, r.night_run] = [run.state, run.id];
    if (r && r.main_run === run.id) {
      r.main = run.state;
      if (run.state === "passed") r.issues = [];
    }
  }

  private play(run: Run, like: Detail, then: () => void, from = Date.now(), kept: Job[] = []): void {
    this.playing.set(at(run), { run, like, from, kept, then });
    this.frame(this.playing.get(at(run))!);
  }

  /** When each job is asked for, starts and ends. */
  private lanes({ like, from }: Playing) {
    const zero = Math.min(...like.jobs.map((j) => Date.parse(j.queued)));
    const scale = RUNS / Math.max(1, Math.max(...like.jobs.map(ends)) - zero);
    const when = (t: string | undefined) => from + WAITS + PLANS + (Date.parse(t!) - zero) * scale;
    return like.jobs.map((j) => ({
      like: j,
      queued: when(j.queued),
      started: when(j.started ?? j.queued),
      ended: when(j.ended ?? j.queued),
    }));
  }

  /** What a run is by now, kept where its page and the lists read it. */
  private frame(p: Playing): void {
    const now = Date.now();
    const iso = (t: number) => new Date(t).toISOString();
    const lanes = this.lanes(p);
    const over = lanes.every((x) => now >= x.ended);
    const { ended: _, ...line } = p.run;
    const run = Object.assign(p.run, line, { state: over ? p.like.state : now < p.from + WAITS ? "queued" : "running" });
    if (over) {
      Object.assign(run, { ended: ago(0), recorded: true, minutes: (p.like.minutes ?? 6) as number });
      for (const k of ["tests", "failed", "flaky", "incidents"] as const)
        if (p.like[k] !== undefined) Object.assign(run, { [k]: p.like[k] });
    }
    const jobs: Job[] = lanes
      .filter((x) => now >= x.queued)
      .map((x, i) => {
        const { suites, ended: __, started: ___, ...j } = x.like;
        const done = now >= x.ended;
        return {
          ...j,
          id: run.id * 100 + run.attempt * 20 + i,
          queued: iso(x.queued),
          state: done ? x.like.state : now >= x.started ? "running" : "queued",
          ...(now >= x.started ? { started: iso(x.started) } : {}),
          ...(done ? { ended: iso(x.ended), ...(suites ? { suites } : {}) } : {}),
        };
      });
    const all = jobs.length || p.kept.length ? [...p.kept, ...jobs] : [];
    const said = new Set(jobs.flatMap((j) => j.suites?.map((s) => s.suite) ?? []));
    this.details.set(at(run), {
      ...run,
      jobs: now < p.from + WAITS ? p.kept : all,
      failures: p.like.failures.filter((f) => said.has(f.suite)),
      flakes: p.like.flakes.filter((f) => said.has(f.suite)),
      broken: over ? p.like.broken : [],
    });
    if (over) {
      this.playing.delete(at(run));
      p.then();
    }
  }

  /** What runs does not end now: somebody still reads what comes before that. */
  holds = false;
  private seen = new Map<string, string>();
  private tick(): void {
    for (const [key, p] of this.playing) {
      if (p.run.stopping || p.stays) continue;
      // (to the moment, not by a tick: a slow browser has fewer of those, and the run would end all the same)
      if (this.holds) p.from = Math.max(p.from, Date.now() - WAITS - PLANS - RUNS * 0.6);
      this.frame(p);
      const d = this.details.get(key)!;
      const looks = d.state + d.jobs.map((j) => j.state).join();
      if (this.seen.get(key) !== looks) {
        this.seen.set(key, looks);
        this.tell(`run:${key}`);
        if (p.run.pull) this.tell(`pull:${p.run.repo}#${p.run.pull}`);
        if (!this.playing.has(key)) this.tell(`repo:${p.run.repo}`);
      }
      this.tell(`live:${key}`);
    }
  }

  private change(d: Detail, to: Partial<Run>): void {
    const line = this.runs.find((r) => at(r) === at(d));
    if (line) Object.assign(line, to);
    this.details.set(at(d), { ...d, ...to });
  }
  private lineOf({ jobs: _, failures: __, flakes: ___, broken: ____, ...run }: Detail): Run {
    return run;
  }
  private drop(list: Pull[], p: Pull): void {
    const i = list.indexOf(p);
    if (i >= 0) list.splice(i, 1);
  }

  // ---- for the scenes ------------------------------------------------------------------------------

  /** Something no list has, with a page of its own. */
  kind = {
    run: (d: Detail) => void this.kinds.runs.set(at(d), d),
    pull: (p: PullPage, files?: File[]) => {
      this.kinds.pulls.set(`${p.pull.repo}/${p.pull.number}`, p);
      if (files) this.files.set(`${p.pull.repo}/${p.pull.number}`, files);
    },
  };
  /** One that was recorded, to make others from. */
  like(repo: string, mode: Run["mode"], state: State): Detail {
    const d = [...this.details.values()].find((x) => x.repo === repo && x.mode === mode && x.state === state) ?? this.passed(repo, mode);
    return structuredClone(d);
  }
  likePull = (at: string) => structuredClone(this.pages.get(at)!);
  /** What of this is asked from now on is not answered, until `mend`. */
  hold(what: RegExp): void {
    this.how = { ...this.how, pace: "never", only: what };
  }
  /** It is answered that it cannot be read; what waits too. */
  fail(what: RegExp): void {
    const { pace: _, only: __, ...rest } = this.how;
    this.how = { ...rest, pace: "quick", fails: what };
    this.answerAll();
  }
  /** Everything is answered again. `how` is what stays of it. */
  mend(how: Partial<How> = {}): void {
    const { each, people } = this.how;
    this.how = { ...NORMAL, ...(each ? { each } : {}), ...(people ? { people } : {}), ...how };
    this.lines.forEach((l) => l.cut(this.dead()));
    this.answerAll();
  }
  private answerAll(): void {
    const all = this.waiting;
    this.waiting = [];
    all.forEach((f) => f());
  }
  /** Everything that runs is brought some way through: 0 is where its first suite begins, 1 its end. */
  through(share: number): void {
    for (const x of [...this.soon].sort((a, b) => a.at - b.at)) {
      window.clearTimeout(x.timer);
      this.soon.delete(x);
      x.f();
    }
    for (const p of [...this.playing.values()])
      if (!p.run.stopping && !p.stays) {
        p.from = Math.min(p.from, Date.now() - WAITS - PLANS - RUNS * share);
        this.frame(p);
      }
    this.tell("all");
  }
  /** How many wrong passcodes there have been in a row. */
  tried(n: number): void {
    this.wrong = n;
  }
  /** A repository was compared with the standard, and has all of it. */
  compared(repo: string): void {
    this.repo(repo).standard = this.repo("alex/atlas").standard.map(({ name }) => ({ name, ok: true }));
    this.tell(`repo:${repo}`);
  }
  /** A pull request waits for its owner: no agent came to review it. */
  unreviewed(): void {
    const page = this.pages.get("alex/harbor/41")!;
    delete page.review;
    Object.assign(page.pull, { merge: "review", review: "due", findings: 0, updated: ago(65 * 60_000) });
    const run = page.run && this.details.get(`${page.run.repo}/${page.run.id}`);
    if (run) run.ended = ago(65 * 60_000);
    this.tell("all");
  }
  anyway(on: boolean): void {
    this.settings = { ...this.settings, merge_anyway: on };
    this.repos.forEach((r) => this.letThrough(r, on));
  }
  /** The newest version of an app is on every iPhone that had one. */
  installs(repo: string): void {
    const a = this.app(repo);
    for (const h of a.installed) Object.assign(h, { version: a.newest!.version, since: ago(0), newer: false });
    this.tell("iphone");
  }
  private room(): Room {
    const now = new Date();
    const places = (system: Machine["system"], most: number): Places => {
      const going = this.machines.filter((m) => m.system === system && !m.on && m.state !== "queued");
      const waits = this.waits[system];
      return { going, most, waits, room: !waits && going.length < most };
    };
    return {
      minutes: {
        used: 2000 - this.minutes,
        included: 2000,
        left: this.minutes,
        again: new Date(now.getFullYear(), now.getMonth() + 1, 1, 12).toISOString(),
      },
      linux: places("linux", 10),
      macos: places("macos", 3),
      sources: this.sourcesNow().filter((x) => x.ready),
      line: this.line,
      ended: this.endedMachines,
      ...(this.post ? { post: this.post } : {}),
    };
  }
  private sourcesNow(): Source[] {
    return this.sources.map((x) => {
      const going = this.machines.filter((m) => m.on === x.name);
      const why =
        x.hours && x.hours.left < 1
          ? "this month's free hours are used up"
          : going.filter((m) => m.state !== "asleep").length >= x.most
            ? "as many as there may be at once are there"
            : undefined;
      return { ...x, going, room: x.ready && !why, why };
    });
  }
  /** Somebody finds no machine, and waits for one. */
  queues(repo: string, more: Partial<Place> = {}): Place {
    const p: Place = { id: `p${this.next++}`, repo, system: "linux", since: ago(0), number: 0, for: [], moved: false, ...more };
    this.line = [...this.line, p];
    this.lined();
    return p;
  }
  /** What they wait for, and which one each is. */
  lined(why?: string[]): void {
    this.line = this.line.map((p, i) => ({ ...p, number: i + 1, for: why ?? p.for }));
    this.tell("machines");
  }
  /** One of them goes: it was its turn, or it was taken out. */
  unqueued(p: Place | undefined): void {
    this.line = this.line.filter((x) => x.id !== p?.id);
    this.lined();
  }
  source(name: Source["name"], how: Partial<Source>): void {
    this.sources = this.sources.map((x) => (x.name === name ? { ...x, ...how } : x));
    this.tell("machines");
  }
  /** Everything is tried there, one after the other. `lacks` is what goes wrong. */
  connecting(name: Source["name"], lacks?: { name: string; says: string }): void {
    const SAYS: Record<string, string> = { start: "4 s", tools: "4 cores, 8 GB of memory, 27 GB of disk free", sleep: "back in 2 s" };
    const names = ["key", "start", "reach", "tools", "kvm", "sleep", "remove"] as const;
    const checks: Source["checks"] = names.map((n) => ({ name: n, state: "waits" }));
    const put = (more: Partial<Source> = {}) => this.source(name, { checks: checks.map((c) => ({ ...c })), ...more });
    put({ connected: true, ready: false, trying: true });
    const step = (i: number) => {
      const c = checks[i];
      if (!c)
        return put({
          trying: false,
          ready: true,
          hours: name === "freestyle" ? { used: 0.1, of: 50, left: 47.4, again: this.room().minutes.again } : null,
        });
      c.state = "running";
      put();
      this.after(900, () => {
        if (lacks?.name === c.name) {
          Object.assign(c, { state: "failed", says: lacks.says });
          for (const x of checks) if (x.state === "waits") x.state = "skipped";
          return put({ trying: false });
        }
        Object.assign(c, { state: c.name === "kvm" && name === "freestyle" ? "without" : "passed", says: SAYS[c.name] });
        step(i + 1);
      });
    };
    step(0);
  }
  private onSource(method: string, name: Source["name"], what: string, body: Record<string, unknown>): Source[] {
    const x = this.sources.find((s) => s.name === name)!;
    if (method === "DELETE") {
      this.writes("disconnect a service", x.title);
      for (const m of this.machines.filter((m) => m.on === name)) this.ended(m);
      this.source(name, { connected: false, ready: false, checks: [], hours: null, private: false });
    } else if (typeof body["private"] === "boolean") {
      this.writes("change a service", x.title);
      this.source(name, { private: body["private"] });
    } else {
      if (what !== "check" && !String(body["key"] ?? "").trim()) throw new No(400, "Paste the key.");
      this.writes(what === "check" ? "check a service" : "connect a service", x.title);
      this.connecting(name, String(body["key"]).includes("wrong") ? { name: "key", says: "the key is not accepted" } : undefined);
    }
    return this.sourcesNow();
  }
  private machinePage(repo: string, run: number): MachinePage {
    const m = [...this.machines, ...this.mac.sessions, ...this.endedMachines].find((x) => x.repo === repo && x.run === run);
    if (!m) throw new No(404, "It is not there, or this dashboard may not see it.");
    const { said: _, ...did } = this.did(m);
    const began = new Date(m.created).getTime();
    return {
      ...m,
      ...did,
      place: this.line.find((p) => p.run === run),
      began: m.created,
      ends: new Date(began + 350 * 60_000).toISOString(),
    };
  }
  private did(m: Machine) {
    const had = this.done.get(m.run) ?? { all: [], kept: [], pictures: [], said: new Map<number, Printed>() };
    this.done.set(m.run, had);
    return had;
  }
  /** A command on a machine, and what it has printed. */
  commands(m: Machine, run: string, more: Partial<Command> = {}, text = "", lost = false): Command {
    const { all, said } = this.did(m);
    const c: Command = { number: all.length + 1, run, state: "runs", code: 0, began: ago(0), seconds: 0, again: true, ...more };
    all.unshift(c);
    said.set(c.number, { text, lost });
    this.counts(m);
    return c;
  }
  /** How it goes on, and what it says by then. */
  commanded(m: Machine, c: Command, how: Partial<Command>, text?: string): void {
    Object.assign(c, how);
    if (text !== undefined) this.did(m).said.set(c.number, { text, lost: false });
    this.counts(m);
  }
  private counts(m: Machine): void {
    const going = this.did(m).all.filter((c) => c.state === "runs");
    const work = going.filter((c) => !c.port);
    m.commands = work.length;
    m.ports = going.flatMap((c) => c.port ?? []);
    if (m.state === "works" || m.state === "idle") m.state = work.length ? "works" : "idle";
    if (work.length) Object.assign(m, { what: work[0]!.run, since: work[0]!.began, held: undefined });
    this.tell("machines");
  }
  private onCommand(repo: string, run: number, number: number, what: string): MachinePage {
    const m = [...this.machines, ...this.mac.sessions].find((x) => x.repo === repo && x.run === run);
    const c = m && this.did(m).all.find((x) => x.number === number);
    if (!m || !c) throw new No(404, "It is not there any more.");
    if (what === "again") this.commands(m, c.run, { port: c.port });
    else this.commanded(m, c, { state: "stopped", seconds: (Date.now() - new Date(c.began).getTime()) / 1000 });
    return this.machinePage(repo, run);
  }
  private runsCommand(body: Record<string, unknown>): CommandAt {
    const [repo, branch, system, run] = ["repo", "branch", "system", "command"].map((k) => String(body[k])) as [
      string,
      string,
      "linux",
      string,
    ];
    const long = !!body["long"];
    let m = this.machines.find((x) => x.page && x.repo === repo && x.branch === branch && x.system === system && (!long || x.on));
    const fresh = !m || !!body["new"];
    const on = (body["on"] as Source["name"]) || (long ? this.sourcesNow().find((x) => x.room)?.name : undefined);
    const { linux, macos } = this.room();
    const none = !on && !(system === "linux" ? linux : macos).room;
    if (fresh)
      m = this.hires(repo, system, { branch, page: true, ...(on ? { on, url: "" } : none ? { state: "queued" as const, url: "" } : {}) });
    if (fresh && none) this.queues(repo, { branch, system, what: run, run: m!.run, for: this.line[0]?.for ?? ["GitHub: 10 of 10 in use"] });
    const asleep = m!.state === "asleep";
    if (asleep) m!.state = "waking";
    const c = this.commands(m!, run, fresh || asleep ? { state: "waits" } : {});
    return { repo, run: m!.run, number: c.number, new: fresh };
  }
  /** An agent asks for a machine. */
  hires(repo: string, system: Machine["system"], more: Partial<Machine> = {}): Machine {
    const run = this.next++;
    const m: Machine = {
      repo,
      run,
      system,
      created: ago(0),
      state: "waits",
      since: ago(0),
      url: `https://github.com/${repo}/actions/runs/${run}`,
      ...more,
    };
    this.machines.push(m);
    this.tell("machines");
    return m;
  }
  /** What it does from now on. */
  hired(m: Machine | undefined, how: Partial<Machine>): void {
    if (m) Object.assign(m, { since: ago(0) }, how);
    this.tell("machines");
  }
  ended(m: Machine): void {
    if (this.machines.includes(m)) this.machines.splice(this.machines.indexOf(m), 1);
    if (this.did(m).kept.length) {
      for (const c of this.did(m).all) if (c.state === "runs") Object.assign(c, { state: "stopped", says: "the machine is gone: exit" });
      Object.assign(m, {
        state: "ended",
        since: ago(0),
        until: new Date(Date.now() + 7 * DAY).toISOString(),
        commands: 0,
        ports: [],
        held: undefined,
      });
      this.endedMachines.unshift(m);
    }
    this.tell("machines");
  }

  /** Nothing is open and nothing is red. */
  calm(): void {
    this.pulls.splice(0);
    for (const p of this.playing.values()) p.stays = false;
    this.playing.clear();
    for (const r of this.runs) if (!r.ended) Object.assign(r, { state: "passed", ended: ago(HOUR), recorded: true, tests: 17 });
    for (const r of this.repos) if (r.main === "failed") Object.assign(r, { main: "passed", issues: [] });
  }

  /** Somebody else's browser, or a new day. */
  signOut(): void {
    this.signedIn = false;
  }
  /** Nobody has been here: no passcode, no App. */
  fresh(): void {
    this.signedIn = this.connected = this.set = false;
    this.bell.on = false;
    this.bell.devices = [];
  }
  repo = (name: string): Repo => this.repos.find((r) => r.name === name)!;
  pull = (repo: string, number: number): Pull | undefined => this.pulls.find((p) => p.repo === repo && p.number === number);
  /** The run that goes on when the demo is opened: it stays, or ends now. */
  going(stays: boolean): void {
    for (const p of this.playing.values()) p.stays = stays;
  }
  /** The newest run there is. */
  newest = (): Run => this.runs[0]!;
  /** What is told from outside: somebody's pull request, a night's run. */
  letIn(name: string): void {
    this.devices = [...this.devices, { id: String(Date.now()), name, seen: ago(0), this: false }];
    this.tell("devices");
    this.rings("New sign-in", { text: `${name} signed in to standards. If that was not you, sign it out in Settings.` });
  }
  /** An agent did something. */
  agentDid(action: string, target: string, error?: string): void {
    this.audit = [{ at: ago(0), action, target, by: "Claude", ...(error ? { error } : {}) }, ...this.audit];
    this.agents = this.agents.map((a) => (a.name === "Claude" ? { ...a, seen: ago(0) } : a));
    this.tell("log");
    this.tell("agents");
  }
  /** A program shows its token. */
  uses(name: string): void {
    this.tokens = this.tokens.map((t) => (t.name === name ? { ...t, seen: ago(0) } : t));
    this.tell("tokens");
  }
  /** GitHub is read for the first time, one repository after the other. */
  reads(): void {
    const names = ["alex/atlas", "alex/lantern", "alex/harbor", "alex/standards", "alex/recipes", "alex/almanac", "alex/post-office"];
    const step = (read: number) => {
      const { first: _, ...rest } = this.how;
      this.how = read > names.length ? rest : { ...rest, first: { repos: names.map((name, i) => ({ name, read: i < read })) } };
      this.tell("first");
      if (read <= names.length) this.after(1800, () => step(read + 1));
    };
    step(0);
  }
}

const SAYS: Record<string, string[]> = {
  browser: ["The map opens at the last place", "A search moves it there", "It works offline"],
  restore: ["A server is made again from its backup", "It answers after a restart"],
};
const failuresOf = (jobs: Job[]): Detail["failures"] =>
  jobs.flatMap((j) =>
    (j.suites ?? []).flatMap((s) => s.tests.filter((t) => t.verdict === "failed").map((t) => ({ ...t, suite: s.suite }))),
  );
const at = (r: { repo: string; id: number }) => `${r.repo}/${r.id}`;
const answered = (status: number, body: unknown, wait = 0) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...(wait ? { "Retry-After": String(wait) } : {}) },
  });
/** As Go writes a query. */
const encoded = (s: string) =>
  encodeURIComponent(s)
    .replace(/%20/g, "+")
    .replace(/'/g, "%27")
    .replace(/\(/g, "%28")
    .replace(/\)/g, "%29")
    .replace(/!/g, "%21")
    .replace(/\*/g, "%2A");

export const drawn = (svg: string) => `data:image/svg+xml,${encodeURIComponent(svg)}`;
/** What the invented apps have for an icon. */
const icon = (name: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 90 90"><rect width="90" height="90" fill="${name === "Harbor" ? "#0f4c5c" : "#f2b544"}"/>${
    name === "Harbor"
      ? '<path d="M18 58h54l-9 14H27z" fill="#fff"/><path d="M43 18v34H24zM49 26v26h16z" fill="#9ad1d4"/>'
      : '<path d="M33 30h24l6 34H27z" fill="#3a2a12"/><circle cx="45" cy="48" r="8" fill="#fff3d0"/><path d="M36 30a9 9 0 0 1 18 0" fill="none" stroke="#3a2a12" stroke-width="5"/>'
  }</svg>`;
/** A screen of the invented app: a list, and at its end what the pull request adds to it. */
const screen = (night: boolean, now: boolean, rows: number) => {
  const [ground, plate, ink, soft] = night ? ["#0b1416", "#162427", "#dfe9ea", "#5d7276"] : ["#eef4f4", "#ffffff", "#16292c", "#a9bcbf"];
  const row = (i: number) => {
    const y = 210 + i * 120;
    const late = now && i === 1;
    return `<rect x="24" y="${y}" width="342" height="104" rx="18" fill="${plate}"/><rect x="44" y="${y + 24}" width="${150 + ((i * 53) % 90)}" height="16" rx="8" fill="${ink}"/><rect x="44" y="${y + 58}" width="${late ? 120 : 90}" height="12" rx="6" fill="${late ? "#d8762a" : soft}"/>${late ? `<rect x="270" y="${y + 50}" width="76" height="30" rx="15" fill="#d8762a"/>` : ""}`;
  };
  return drawn(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 390 844"><rect width="390" height="844" fill="${ground}"/><rect x="24" y="96" width="190" height="34" rx="10" fill="${ink}"/><rect x="24" y="150" width="130" height="14" rx="7" fill="${soft}"/>${Array.from({ length: rows }, (_, i) => row(i)).join("")}<rect x="130" y="826" width="130" height="5" rx="2.5" fill="${ink}"/></svg>`,
  );
};
/** The pictures of a recording are nowhere: they are drawn. */
function looks(it: PullPhone): PullPhone {
  it.pictures?.steps.forEach((s, i) => {
    for (const light of ["day", "night"] as const) {
      const shot = s[light];
      if (!shot) continue;
      shot.now = screen(light === "night", true, 4 - i);
      if (shot.before) shot.before = screen(light === "night", false, 4 - i);
    }
  });
  return it;
}

/** The same thing at another time. */
export function moved<T>(x: T, by: number): T {
  return JSON.parse(JSON.stringify(x), (_, v: unknown) =>
    typeof v === "string" && /^2\d{3}-\d\d-\d\dT[\d:.]+Z$/.test(v) ? new Date(Date.parse(v) + by).toISOString() : v,
  ) as T;
}

function logOf(name: string, tests: { name: string; seconds: number; verdict: string }[], failed: boolean): string {
  let t = Date.now() - 600_000;
  const line = (s: string) => `${new Date((t += 900)).toISOString().replace("Z", "0000Z")} ${s}`;
  return [
    line(`standards: ${name} on ubuntu-24.04, 4 cores`),
    line("tools: from the cache, 2.1 s"),
    ...tests.map((x) =>
      line(
        x.verdict === "passed"
          ? `\u001b[32mok\u001b[0m    ${x.name} (${x.seconds} s)`
          : `\u001b[31mFAIL\u001b[0m  ${x.name} (${x.seconds} s)`,
      ),
    ),
    line(failed ? `\u001b[31m${name} failed\u001b[0m` : `${name} passed`),
    line("what it found is written down for the dashboard"),
  ].join("\n");
}

/** Stands in for the live stream. */
class DemoLine {
  private open = false;
  private over = false;
  private readonly timers: number[];
  constructor(
    private readonly hears: Hears,
    private readonly gone: (l: DemoLine) => void,
    dead: boolean,
  ) {
    this.timers = [window.setTimeout(() => this.cut(dead), 50), window.setInterval(() => this.open && hears.beat(), 20_000)];
  }
  say(names: string[]): void {
    if (this.open) this.hears.names(names);
  }
  /** Another version of the dashboard answers. */
  version(v: string): void {
    this.hears.ready(v);
  }
  cut(dead: boolean): void {
    if (this.over || this.open !== dead) return;
    if (!dead) {
      this.open = true;
      this.hears.ready(from ?? ""); // (the one this page is of)
      return;
    }
    this.close();
    this.hears.over();
  }
  close(): void {
    this.over = true;
    this.open = false;
    this.timers.forEach((t) => window.clearTimeout(t));
    this.gone(this);
  }
}
