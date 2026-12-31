// The owner's own Mac in the demo: who uses it, what stands on its iPhones, and what its bridge would say.
import type { Command, Mac, MacCommand, MacLog, MacLogged, MacSettings, Machine, Place } from "../api";
import type { World } from "./world";

const MINUTE = 60_000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
const LIST = [
  ...["on", "open", "tap", "type", "swipe", "home", "day", "night", "text", "motion", "signal", "picture", "record", "screen", "app"].map(
    (w) => `iphone ${w}`,
  ),
  ...["pnpm", "npm", "node", "get", "up", "show", "open", "reach registry.npmjs.org"],
];
const CHECKS: Mac["says"]["checks"] = [
  { name: "Xcode", ok: true, says: "27.2" },
  { name: "iOS for the Simulator", ok: true, says: "27.2" },
  { name: "Room on its disk", ok: true, says: "212 GB free" },
  { name: "The lock holds", ok: true, says: "17 ways out tried, none worked" },
  { name: "Node and pnpm, locked in", ok: true },
  { name: "An iPhone", ok: true, says: "iPhone 18 Pro, on in 9 s" },
  { name: "Safari, and a tap", ok: true },
];

/** What stands on an iPhone: a page or an app, before and after a tap. */
export type Shown = "notes" | "lamp" | "ferry";
const drawing: Record<Shown, (tapped: boolean) => string> = {
  notes: (t) =>
    `<rect width="402" height="874" fill="#fbf7ef"/><rect y="800" width="402" height="74" fill="#efe8da"/><rect x="86" y="815" width="230" height="34" rx="17" fill="#fff"/><text x="201" y="838" font-size="15" text-anchor="middle" fill="#6d6353">localhost</text><text x="28" y="128" font-size="40" font-weight="700" fill="#2b2419">Notes</text>${(t ? ["Call the ferry", "Bread, lamps, rope", "Paint for the boat"] : ["Bread, lamps, rope", "Paint for the boat"]).map((n, i) => `<rect x="24" y="${170 + i * 96}" width="354" height="80" rx="16" fill="#fff"/><text x="44" y="${218 + i * 96}" font-size="20" fill="#2b2419">${n}</text>`).join("")}<circle cx="330" cy="730" r="34" fill="#b4552d"/><path d="M330 714v32M314 730h32" stroke="#fff" stroke-width="5" stroke-linecap="round"/>`,
  lamp: (t) =>
    `<rect width="402" height="874" fill="${t ? "#f2b544" : "#201a10"}"/><path d="M146 360h110l34 170H112z" fill="${t ? "#3a2a12" : "#8d6a2a"}"/><circle cx="201" cy="456" r="34" fill="${t ? "#fff3d0" : "#4a3a1c"}"/><path d="M158 360a43 43 0 0 1 86 0" fill="none" stroke="${t ? "#3a2a12" : "#8d6a2a"}" stroke-width="12"/><text x="201" y="640" font-size="28" text-anchor="middle" fill="${t ? "#3a2a12" : "#e7d3a6"}">${t ? "On until midnight" : "Hall"}</text>`,
  ferry: () =>
    `<rect width="402" height="874" fill="#e7f0f2"/><rect width="402" height="280" fill="#0f4c5c"/><text x="28" y="140" font-size="34" font-weight="700" fill="#fff">Next ferry</text><text x="28" y="196" font-size="52" font-weight="700" fill="#9ad1d4">14:20</text>${[0, 1, 2, 3].map((i) => `<rect x="24" y="${316 + i * 88}" width="354" height="72" rx="14" fill="#fff"/><text x="44" y="${360 + i * 88}" font-size="20" fill="#16292c">${["15:05", "15:50", "16:35", "17:20"][i]}  Harbor</text>`).join("")}`,
};
const glass = (of: Shown, tapped: boolean) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 402 874" width="402" height="874" font-family="system-ui, sans-serif">${drawing[of](tapped)}<rect x="131" y="840" width="140" height="5" rx="2.5" fill="#000" opacity=".5"/><rect x="139" y="14" width="124" height="36" rx="18" fill="#000"/></svg>`;

export class MacWorld {
  readonly sessions: Machine[] = [];
  private is?: Omit<Mac, "phones" | "works" | "past" | "week" | "line" | "repos" | "suggested">;
  private readonly on = new Map<number, { shows: string; of: Shown; tapped: boolean; since: string }>();
  private waits: Place[] = [];
  private asked?: string;
  private events: NonNullable<MacLogged["event"]>[] = [];
  /** For how long the next line to paste is good. */
  good = 10 * MINUTE;

  constructor(private readonly w: World) {}

  /** It is connected, and has been for a while. */
  connects(checked = true): void {
    this.is = {
      connected: true,
      name: "Alex's MacBook Pro",
      since: checked ? ago(3 * 24 * 60 * MINUTE) : ago(0),
      state: "idle",
      set: { phones: 3, battery: false, disk: 20, off: [] },
      says: {
        version: "4f1c2ab",
        chip: "Apple M4 Pro",
        macos: "27.2",
        xcode: "27.2",
        ios: "27.2",
        memory: 24,
        used: 9.4,
        load: 6,
        free: 212,
        ours: checked ? 9 : 0.4,
        battery: 91,
        plugged: true,
        list: LIST,
        apps: false,
        tried: { at: ago(9 * MINUTE), ways: checked ? 16 : 0, worked: [] },
        checks: checked ? CHECKS : [],
        checking: !checked,
      },
    };
    this.tell();
  }
  /** One check after the other, and the last of them is how it went. */
  checks(n: number, bad?: { name: string; says: string }): void {
    const s = this.is!.says;
    const done = n >= CHECKS.length;
    s.checks = CHECKS.slice(0, n).map((c) => (bad?.name === c.name ? { ...c, ok: false, says: bad.says } : c));
    s.checking = !done;
    if (n > 3 && !bad) s.tried = { at: ago(0), ways: 17, worked: [] };
    this.tell();
  }
  says(more: Partial<Mac["says"]>, how: Partial<Pick<Mac, "state" | "when">> = {}): void {
    Object.assign(this.is!.says, more);
    Object.assign(this.is!, how);
    this.tell();
  }
  /** A checkout uses it. */
  uses(repo: string, branch: string, phone?: { shows: string; of: Shown }): Machine {
    const m: Machine = {
      repo,
      run: 9100 + this.sessions.length,
      system: "macos",
      created: ago(20 * MINUTE),
      state: "idle",
      since: ago(0),
      url: "",
      branch,
      page: true,
      mac: true,
    };
    this.sessions.push(m);
    if (phone) this.on.set(m.run, { ...phone, tapped: false, since: ago(12 * MINUTE) });
    this.tell();
    return m;
  }
  /** Something it did by no command. */
  happens(text: string, repo?: string, since = 0): void {
    this.events.push({ at: ago(since), text, repo });
    this.tell();
  }
  taps(m: Machine): void {
    const p = this.on.get(m.run);
    if (p) p.tapped = !p.tapped;
  }
  runs(m: Machine, run: string, more: Partial<Command> = {}, text = ""): Command {
    const c = this.w.commands(m, run, more, text);
    this.tell();
    return c;
  }
  waiting(repo: string, what: string, why: string, since = 0): void {
    this.waits = [
      ...this.waits,
      {
        id: `mac${this.waits.length}-${repo}`,
        repo,
        system: "macos",
        what,
        since: ago(since),
        number: this.waits.length + 1,
        for: [why],
        moved: false,
      },
    ];
    this.tell();
  }
  /** How a command goes on, and what it says by then. */
  goes(m: Machine, c: Command, how: Partial<Command>, text?: string): void {
    this.w.commanded(m, c, how, text);
    this.tell();
  }
  moves(id: string, front: boolean): void {
    const p = this.waits.find((x) => x.id === id)!;
    this.waits = [...(front ? [{ ...p, moved: true }] : []), ...this.waits.filter((x) => x !== p)];
    this.tell();
  }
  /** What everybody waits for now; nothing is that their turn has come. */
  why(text: string): void {
    this.waits = text ? this.waits.map((p) => ({ ...p, for: [text] })) : [];
    this.tell();
  }
  private tell(): void {
    this.w.tell("mac");
    this.w.tell("machines");
  }
  private all = (state: (c: Command) => boolean): MacCommand[] =>
    this.sessions
      .flatMap((m) =>
        (this.w.done.get(m.run)?.all ?? []).filter(state).map((c) => ({ ...c, repo: m.repo, branch: m.branch, session: m.run })),
      )
      .sort((a, b) => b.began.localeCompare(a.began));

  page(): Mac {
    const none: MacSettings = { phones: 3, battery: false, disk: 20, off: [] };
    const past = this.all((c) => c.state !== "runs" && c.state !== "waits");
    const works = this.all((c) => c.state === "runs");
    const week = new Map<string, { repo: string; commands: number; seconds: number; part: number }>();
    for (const c of [...past, ...works]) {
      const x = week.get(c.repo) ?? { repo: c.repo, commands: 0, seconds: 0, part: 0 };
      week.set(c.repo, {
        ...x,
        commands: x.commands + 1,
        seconds: x.seconds + (c.seconds || (Date.now() - new Date(c.began).getTime()) / 1000),
      });
    }
    const sum = [...week.values()].reduce((n, x) => n + x.seconds, 0) || 1;
    const rest = {
      phones: [] as Mac["phones"],
      works,
      line: this.waits.map((p, i) => ({ ...p, number: i + 1 })),
      past,
      week: [...week.values()].map((x) => ({ ...x, part: x.seconds / sum })).sort((a, b) => b.seconds - a.seconds),
      repos: this.w.repos.map((r) => r.name),
      suggested: 3,
      asked: this.asked,
    };
    if (!this.is) return { connected: false, state: "none", set: none, says: {} as Mac["says"], ...rest };
    const { state } = this.is;
    if (state !== "asleep" && state !== "off")
      rest.phones = this.sessions.flatMap((m) => {
        const p = this.on.get(m.run);
        return p ? [{ repo: m.repo, run: m.run, name: "iPhone 18 Pro", shows: p.shows, since: p.since }] : [];
      });
    return {
      ...this.is,
      set: { ...this.is.set },
      says: { ...this.is.says },
      state: state === "idle" && works.length ? "works" : state,
      ...rest,
    };
  }
  log(repo: string, from: number, until: string): MacLog {
    const its = (x: { repo?: string }) => !repo || x.repo === repo;
    const went = (c: MacCommand): MacLogged => ({ at: c.began, command: c });
    const works = this.all((c) => c.state === "runs");
    const done = this.all((c) => c.state !== "runs" && c.state !== "waits");
    const first: MacLogged[] = [
      ...works.filter(its).map(went),
      ...this.waits.map((p, i) => ({ at: p.since, waits: { ...p, number: i + 1 } })).filter((x) => its(x.waits)),
    ];
    const past = [...done.filter(its).map(went), ...this.events.filter(its).map((event) => ({ at: event.at, event }))]
      .filter((x) => !until || x.at <= until)
      .sort((a, b) => b.at.localeCompare(a.at));
    const to = from ? from + 10 : Math.max(10 - first.length, 1);
    const page = from ? 1 + Math.ceil(from / 10) : 1;
    return {
      page,
      pages: page + Math.ceil(Math.max(past.length - to, 0) / 10),
      next: to < past.length ? to : undefined,
      entries: [...(from ? [] : first), ...past.slice(from, to)],
      until: until || ago(0),
      repos: [...new Set([...works, ...done, ...this.waits, ...this.events].flatMap((x) => x.repo ?? []))].sort(),
    };
  }
  picture(path: string): Response {
    const p = this.on.get(Number(path.split("/").at(-2)));
    return p ? new Response(new Blob([glass(p.of, p.tapped)], { type: "image/svg+xml" })) : new Response(null, { status: 404 });
  }
  private ends(): void {
    for (const m of this.sessions)
      for (const c of this.w.done.get(m.run)?.all ?? [])
        if (c.state === "runs") this.w.commanded(m, c, { state: "stopped", seconds: 128, says: "you stopped it" });
  }

  does(method: string, path: string, body: Record<string, unknown>): unknown {
    const [what = "", repo = "", name = "", run = ""] = path.split("/").slice(4);
    if (what === "connect") {
      this.w.writes("make a line that connects a Mac", "good for ten minutes");
      this.asked = new Date(Date.now() + this.good).toISOString();
      this.good = 10 * MINUTE;
      return { line: "curl -fsSL https://ci.example.com/hooks/mac/K7QM-24XD | sh", until: this.asked };
    }
    const is = this.is!;
    if (what === "phones") {
      this.on.delete(Number(run));
      this.happens("Its iPhone was turned off, by you", `${repo}/${name}`);
    } else if (what === "settings") is.set = body as unknown as MacSettings;
    else if (what === "pause") {
      Object.assign(is, { state: "paused", when: ago(0) });
      this.happens("Paused");
      if (body["now"]) this.ends();
    } else if (what === "resume") {
      is.state = "idle";
      this.happens("Went on after the pause");
    } else if (what === "stop") {
      this.ends();
      this.happens("Everything was stopped");
    } else if (what === "allow") {
      is.says.list = [...is.says.list, ...(is.says.wants ?? [])];
      is.says.wants = [];
    } else if (what === "check") Object.assign(is.says, { checking: true, checks: [] });
    else if (what === "clean") is.says.ours = 1.8;
    else if (method === "DELETE") {
      this.is = undefined;
      this.on.clear();
      this.events = [];
      this.sessions.splice(0);
    }
    this.w.writes(
      { pause: "pause the Mac", resume: "let the Mac go on", stop: "stop everything on the Mac", allow: "allow more on the Mac" }[what] ??
        "change what the Mac may be used for",
      what === "phones" ? `${repo}/${name}` : "",
    );
    this.tell();
    return this.page();
  }
}
