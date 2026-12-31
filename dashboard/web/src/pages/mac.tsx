// The owner's own Mac (../../../mac.go). Its page shows everything that happens on it, and is where one stops it; what it
// may be used for is under Settings.
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { call, type Mac, type MacCommand, type MacLog, type MacLogged, type MacSettings, type Place, shot, useData } from "../api";
import { Waiting } from "../loading";
import { lower, raise } from "../motion";
import { Link } from "../router";
import { Act, Command, Empty, Entries, Entry, lasted, Press, Rows, Sheet, Status, Time, toast, untell } from "../ui";
import { clock, place, WENT } from "./machines";
import { Part, Row } from "./settings";

export const useMac = () => useData<Mac>("mac", (w) => w === "mac");

const NOW: Record<Mac["state"], [lamp: string, text: string]> = {
  none: ["none", "Not connected"],
  idle: ["passed", "Awake, nobody uses it"],
  works: ["running", "At work"],
  paused: ["queued", "Paused"],
  asleep: ["none", "Asleep"],
  off: ["none", "Off"],
  broken: ["failed", "Stopped"],
};
export const MacStands = ({ of: m }: { of: Mac }) =>
  m.says.checking && m.state !== "asleep" && m.state !== "off" ? (
    <Status of="running" text="Being checked" />
  ) : (
    <Status of={NOW[m.state][0]} text={NOW[m.state][1]} />
  );
export const macSays = (m: Mac) => `${m.phones.length} of ${m.set.phones} iPhones on${m.line.length ? `, ${m.line.length} waiting` : ""}`;

const since = (m: Mac) => m.when && ["asleep", "off", "paused"].includes(m.state) && ` since ${clock(m.when)}`;
const gb = (n: number) => `${n < 10 ? Math.round(n * 10) / 10 : Math.round(n)} GB`;
const several = (n: number, one: string) => `${n.toLocaleString("en")} ${n === 1 ? one : `${one}s`}`;

/** How an iPhone looks now, again and again for as long as somebody sees it. */
function Live({ at, alt }: { at: string; alt: string }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    let on = true;
    let next = 0;
    const look = async () => {
      const now = document.hidden ? undefined : await shot(`mac/phones/${at}/picture`);
      if (!on) return;
      if (now) setSrc(now);
      next = window.setTimeout(look, 700);
    };
    void look();
    return () => {
      on = false;
      window.clearTimeout(next);
    };
  }, [at]);
  return src ? <img src={src} alt={alt} /> : <span class="quiet">Its picture is coming</span>;
}

function Phone({ of: p, after }: { of: Mac["phones"][number]; after: (m: Mac) => void }) {
  const large = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const at = `${p.repo}/${p.run}`;
  return (
    <figure>
      <button
        type="button"
        class="glass"
        aria-label={`The iPhone of ${p.repo}, large`}
        onClick={() => {
          setOpen(true);
          raise(large.current!);
        }}
      >
        <Live at={at} alt="" />
      </button>
      <figcaption>
        <Link to={place(p)}>{p.repo}</Link>
        <span>{p.shows}</span>
      </figcaption>
      <Sheet at={large} title={p.repo}>
        <p class="quiet">{`${p.name}, live. You can only look at it.`}</p>
        <div class="glass large">{open && <Live at={at} alt={`The iPhone of ${p.repo}`} />}</div>
        <div class="acts">
          <Act<Mac>
            path={`mac/phones/${at}/off`}
            kind="danger"
            doing="Turning off…"
            done="It is off. The next tap turns it on again."
            after={after}
          >
            Turn it off
          </Act>
          <button
            type="button"
            class="button"
            onClick={() => {
              lower(large.current);
              setOpen(false);
            }}
          >
            Close
          </button>
        </div>
      </Sheet>
    </figure>
  );
}

/** One command, in the one list of all there were. */
const Line = ({ of: c, after }: { of: MacCommand; after: () => void }) => (
  <li>
    <div class="what">
      <Link to={`${place({ repo: c.repo, run: c.session })}?command=${c.number}`} class="plain">
        <code title={c.run}>{c.run}</code>
      </Link>
      {c.says && <span title={c.says}>{c.says}</span>}
    </div>
    <span class="whose">{c.repo}</span>
    <Status
      of={WENT[c.state][0]}
      text={
        c.state === "runs"
          ? c.port
            ? `Running on port ${c.port}`
            : "Running"
          : c.code
            ? `Failed, exit code ${c.code}`
            : c.state === "passed"
              ? `Passed in ${lasted(c.seconds)}`
              : WENT[c.state][1]
      }
    />
    <span class="end">
      {c.state === "runs" ? (
        <Act
          path={`machines/${c.repo}/${c.session}/commands/${c.number}/stop`}
          kind="danger"
          doing="Stopping…"
          done="It is told to stop."
          after={after}
        >
          Stop
        </Act>
      ) : (
        <Time at={c.began} />
      )}
    </span>
  </li>
);

/** One that waits for a free iPhone, in the same list. */
const Waits = ({ of: p, after }: { of: Place; after: () => void }) => (
  <li>
    <div class="what">
      <code title={p.what}>{p.what}</code>
      <span>{p.for.map((x) => x.replace(/^Your Mac: /, "")).join(", ")}</span>
    </div>
    <span class="whose">{p.repo}</span>
    <Status of="queued" text={p.number === 1 ? "Waits, and is next" : `Waits, number ${p.number}`} />
    <span class="end">
      {p.number > 1 && (
        <Act path={`machines/line/${p.id}/front`} doing="Moving…" done={`${p.repo} is next.`} after={after}>
          To the front
        </Act>
      )}
      <Act
        path={`machines/line/${p.id}/out`}
        kind="danger"
        doing="Removing…"
        done="It does not wait any more."
        after={after}
        title="Remove it from the line?"
        ask="Whoever waits is told that you took them out, and may ask again."
      >
        Remove
      </Act>
    </span>
  </li>
);

/** What it did by no command: an iPhone went off, it slept, a new version came. */
const Happened = ({ of: e }: { of: NonNullable<MacLogged["event"]> }) => (
  <li>
    <div class="what">
      <p title={e.text}>{e.text}</p>
    </div>
    <span class="whose">{e.repo ?? "Your Mac"}</span>
    <span />
    <span class="end">
      <Time at={e.at} />
    </span>
  </li>
);

/** All that happened there in a week, ten at a time and always as high. The first page goes on by itself. An older one
 * stands still while more happens. */
function Log({ week, after }: { week: Mac["week"]; after: () => void }) {
  const [repo, setRepo] = useState("");
  const [at, setAt] = useState<{ from: number[]; until: string }>({ from: [], until: "" });
  const from = at.from.at(-1) ?? 0;
  const ask = new URLSearchParams({ ...(repo && { repo }), ...(from && { from: String(from), until: at.until }) }).toString();
  const { data, error, again } = useData<MacLog>(`mac/log${ask && `?${ask}`}`, (w) => w === "mac", { keep: true });
  const changed = () => (void again(), after());
  const repos = data?.repos ?? [];
  // (pressed again before the page came, it would go by what the one before said)
  const turned = useRef<MacLog | null>(null);
  const older = () => {
    if (turned.current === data) return;
    turned.current = data ?? null;
    setAt({ from: [...at.from, data!.next!], until: at.until || data!.until });
  };
  const newest = () => ((turned.current = null), setAt({ from: [], until: "" }));
  const newer = () => ((turned.current = null), at.from.length > 1 ? setAt({ ...at, from: at.from.slice(0, -1) }) : newest());
  return (
    <section>
      <div class="with-filter">
        <h2>What happened</h2>
        {(repos.length > 1 || repo) && (
          <select
            class="filter"
            aria-label="Repository"
            value={repo}
            onChange={(e) => {
              setRepo(e.currentTarget.value);
              newest();
            }}
          >
            <option value="">Every repository</option>
            {repos.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        )}
      </div>
      {!data ? (
        <Waiting like="mac" error={error} again={again} />
      ) : data.entries.length ? (
        <ul class={`plate commands ${data.pages > 1 ? "paged" : ""}`}>
          {data.entries.map((x) =>
            x.command ? (
              <Line of={x.command} after={changed} key={`${x.command.session}/${x.command.number}`} />
            ) : x.waits ? (
              <Waits of={x.waits} after={changed} key={x.waits.id} />
            ) : (
              <Happened of={x.event!} key={`${x.at} ${x.event!.text}`} />
            ),
          )}
        </ul>
      ) : (
        <Empty title="Nothing this week" />
      )}
      {data && data.pages > 1 && (
        <nav class="pages" aria-label="Pages">
          <button type="button" class="button" disabled={!from} onClick={newest}>
            Newest
          </button>
          <button type="button" class="button" disabled={!from} onClick={newer}>
            Newer
          </button>
          <span>{`Page ${data.page} of ${data.pages}`}</span>
          <button type="button" class="button" disabled={!data.next} onClick={older}>
            Older
          </button>
        </nav>
      )}
      {week.length > 0 && <p class="quiet below">{`This week: ${week.map((w) => `${w.repo} ${lasted(w.seconds)}`).join(", ")}.`}</p>}
    </section>
  );
}

/** Pausing asks one thing, where something runs: whether that may finish. */
function Pause({ of: m, put }: { of: Mac; put: (m: Mac) => void }) {
  const asks = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const pause = async (now: boolean) => {
    untell("refused");
    lower(asks.current);
    setBusy(true);
    try {
      put(await call<Mac>("POST", "mac/pause", { now }));
      toast(now ? "It is paused, and what ran is ending." : "It is paused. What runs may finish.");
    } finally {
      setBusy(false);
    }
  };
  if (m.state === "paused")
    return (
      <Act<Mac> path="mac/resume" kind="main" doing="Going on…" done="It goes on." after={put}>
        Go on
      </Act>
    );
  if (!m.works.length)
    return (
      <Act<Mac> path="mac/pause" body={{}} doing="Pausing…" done="It is paused. What is asked for waits." after={put}>
        Pause
      </Act>
    );
  return (
    <>
      <button type="button" class={`button ${busy ? "busy" : ""}`} disabled={busy} onClick={() => raise(asks.current!)}>
        {busy ? "Pausing…" : "Pause"}
      </button>
      <Sheet at={asks} title="Pause your Mac?">
        <p>{`${several(m.works.length, "command")} ${m.works.length === 1 ? "runs" : "run"} on it now. New ones wait until you go on.`}</p>
        <div class="acts">
          <Press kind="main" doing="Pausing…" go={() => pause(false)}>
            Let it finish
          </Press>
          <Press kind="danger" doing="Pausing…" go={() => pause(true)}>
            End it now
          </Press>
          <button type="button" class="button" onClick={() => lower(asks.current)}>
            Stay
          </button>
        </div>
      </Sheet>
    </>
  );
}

/** Something the owner has to see to: what it is, and the one button for it. */
const Problem = ({
  of,
  title,
  children,
  act,
}: {
  of: "failed" | "due";
  title: string;
  children: ComponentChildren;
  act: ComponentChildren;
}) => (
  <div class="plate pad problem">
    <div>
      <p class="title">
        <Status of={of} text={title} />
      </p>
      <p class="quiet">{children}</p>
    </div>
    {act}
  </div>
);

export function MacPage() {
  const { data: m, error, again, put } = useMac();
  if (!m) return <Waiting like="mac" error={error} again={again} />;
  const now = (to: Mac) => put(() => to);
  if (!m.connected) return <MacSettingsPage />;
  const s = m.says;
  const away = m.state === "asleep" || m.state === "off";
  return (
    <>
      <header class="head">
        <div>
          <h1>Your Mac</h1>
          <p class="stands">
            <MacStands of={m} />
            {away || m.state === "paused"
              ? `${since(m) || ""}. What agents ask for waits.`
              : `, ${s.battery < 0 || s.plugged ? "plugged in" : `on battery, ${s.battery}%`}. ${gb(s.used).replace(" GB", "")} of ${gb(s.memory)} memory in use, ${gb(s.free)} of disk free.`}
          </p>
        </div>
        <div class="acts">
          {m.state !== "broken" && <Pause of={m} put={now} />}
          {m.works.length > 0 && (
            <Act<Mac>
              path="mac/stop"
              kind="danger"
              doing="Stopping…"
              done="All of it is told to stop."
              after={now}
              ask="Every command and server on it ends now. Whoever asked for one is told that you stopped it, and may ask again."
            >
              Stop everything
            </Act>
          )}
          <Link to="/settings/mac" class="button">
            Settings
          </Link>
        </div>
      </header>
      {m.state === "broken" && (
        <Problem
          of="failed"
          title={s.trouble!.replace(/^./, (c) => c.toUpperCase())}
          act={
            <Act<Mac>
              path="mac/check"
              kind="main"
              doing="Checking…"
              done="Everything is tried again."
              after={now}
              off={s.checking ? "It is being checked" : undefined}
            >
              Check again
            </Act>
          }
        >
          {`${s.do ? `${s.do} ` : ""}Agents have to wait until then.`}
        </Problem>
      )}
      {!!s.wants?.length && (
        <Problem
          of="due"
          title={
            s.wants.length === 1 ? "The new version asks for one more command" : `The new version asks for ${s.wants.length} more commands`
          }
          act={
            <Act<Mac> path="mac/allow" kind="main" doing="Allowing…" done="It may do that now." after={now}>
              Allow
            </Act>
          }
        >
          {s.wants.map((w, i) => [i > 0 && ", ", <code>{w}</code>])}. Until you allow it, only what was allowed before can be done.
        </Problem>
      )}
      <section>
        <h2>{away || !m.phones.length ? "No iPhone is on" : `${m.phones.length} of ${m.set.phones} iPhones on`}</h2>
        {m.phones.length > 0 && (
          <div class="phones">
            {m.phones.map((p) => (
              <Phone of={p} after={now} key={`${p.repo}/${p.run}`} />
            ))}
          </div>
        )}
      </section>
      <Log week={m.week} after={again} />
    </>
  );
}

// ---- Settings → Your Mac ----------------------------------------------------------------------------------------------

/** How long a line to paste is still good. */
function Left({ until }: { until: string }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, []);
  const s = Math.max(0, Math.round((new Date(until).getTime() - Date.now()) / 1000));
  return s ? (
    <Status of="queued" text={`Good once, for ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`} />
  ) : (
    <Status of="failed" text="It is too old now" />
  );
}

function Connects({ again }: { again: () => void }) {
  const [line, setLine] = useState<{ line: string; until: string }>();
  const make = async () => {
    setLine(await call("POST", "mac/connect"));
    again();
  };
  return (
    <>
      <div class="plate pad note">
        {line ? (
          <>
            <p class="title">Paste this in the Mac's Terminal</p>
            <Command text={line.line} />
            <Left until={line.until} />
          </>
        ) : (
          <>
            <p class="title">No Mac is connected</p>
            <p>It needs Xcode and about 15 GB. It calls this dashboard, and nothing on it can be reached from outside.</p>
          </>
        )}
        <div class="acts">
          <Press kind={line ? "" : "main"} doing="Making a line…" go={make}>
            {line ? "Make a new line" : "Connect a Mac"}
          </Press>
        </div>
      </div>
      <section>
        <h2>What it is for</h2>
        <Rows>
          <Row
            name="What agents can do there"
            says="Use a simulated iPhone, and build and serve an app with pnpm, npm and node. There is no way to run another command"
          />
          <Row
            name="What an app cannot do there"
            says="Read your files or your Keychain, write outside its own folder, start a program of yours, or reach anything but npm. macOS locks it in, and your Mac tries every way out each time it starts"
          />
          <Row name="How it goes away again" says="Disconnect it here, or paste the same line with remove. All of it is in one folder" />
        </Rows>
      </section>
    </>
  );
}

/** What stands on the Mac's list, as one says it. */
const MAY: Record<string, string> = {
  pnpm: "Run pnpm, npm and node in a copy of the checkout, locked in",
  "iphone on": "Turn on a simulated iPhone of its own",
  "iphone open": "Open an address of localhost or a public one, or a link into its app",
  "iphone tap": "Tap, swipe, type, and go to the Home Screen",
  "iphone day": "Change day and night, text size and motion, and take its signal away",
  "iphone picture": "Take pictures and recordings of it, and read what is on its screen",
  "iphone app": "Build its iPhone app, open, test and close it, send it a notification, and read its log",
  get: "Fetch files of its own copy",
  show: "Open a port of its own computer at the same address there, and the other way round",
};
/** What goes with another word above. */
const WITH = /^(npm|node|up|open|iphone (type|swipe|home|night|text|motion|signal|record|screen))$/;

/** A number with a button at each side. */
function Count(at: {
  of: number;
  unit?: string;
  least: number;
  most: number;
  step: number;
  less: string;
  more: string;
  set: (to: number) => void;
}) {
  return (
    <span class="count">
      <button
        type="button"
        class="button"
        aria-label={at.less}
        disabled={at.of <= at.least}
        onClick={() => at.set(Math.max(at.least, at.of - at.step))}
      >
        −
      </button>
      <b>{`${at.of}${at.unit ?? ""}`}</b>
      <button
        type="button"
        class="button"
        aria-label={at.more}
        disabled={at.of >= at.most}
        onClick={() => at.set(Math.min(at.most, at.of + at.step))}
      >
        +
      </button>
    </span>
  );
}

export function MacSettingsPage() {
  const { data: m, error, again, put } = useMac();
  const how = useRef<HTMLDialogElement>(null);
  if (!m) return <Waiting like="settings" error={error} again={again} />;
  const now = (to: Mac) => put(() => to);
  if (!m.connected)
    return (
      <Part name="Your Mac" says="Agents can look at their work on an iPhone, and you see all of it.">
        <Connects again={again} />
      </Part>
    );
  const s = m.says;
  const set = (more: Partial<MacSettings>) => {
    const to = { ...m.set, ...more };
    put((x) => ({ ...x!, set: to }));
    return call<Mac>("PUT", "mac/settings", to).then(now, (e: Error) => {
      toast(e.message);
      again();
    });
  };
  const other = s.list.filter((w) => !(w in MAY) && !WITH.test(w) && !w.startsWith("reach "));
  return (
    <Part
      name="Your Mac"
      says={
        <>
          {m.name}, connected <Time at={m.since} />
        </>
      }
    >
      <Rows>
        <Row name="What happens on it" says={<MacStands of={m} />} to="/machines/mac" />
        <Row name="Versions" says={`macOS ${s.macos}, Xcode ${s.xcode || "missing"}, iOS ${s.ios || "missing"}`} />
        <Row name="iPhones at once" says={`Suggested: ${m.suggested}, for ${gb(s.memory)} of memory`}>
          <Count of={m.set.phones} least={1} most={12} step={1} less="One less" more="One more" set={(phones) => set({ phones })} />
        </Row>
        <Row name="Room on its disk" says={`${gb(s.ours)} used now. What nobody uses goes first`}>
          <Count
            of={m.set.disk}
            unit=" GB"
            least={5}
            most={1000}
            step={5}
            less="5 GB less"
            more="5 GB more"
            set={(disk) => set({ disk })}
          />
        </Row>
        {s.battery >= 0 && (
          <Row
            name="Only when plugged in"
            says="On battery, what is asked for waits"
            on={!m.set.battery}
            flip={() => set({ battery: !m.set.battery })}
          />
        )}
        <Row name="iPhone apps" says={s.apps ? "On. They can only be turned off at the Mac" : "Off. They can only be turned on at the Mac"}>
          <button type="button" class="button small" onClick={() => raise(how.current!)}>
            How
          </button>
        </Row>
      </Rows>
      <Sheet at={how} title="iPhone apps">
        <p>
          {s.apps
            ? "This, in the Mac's Terminal, turns them off. Web apps still work."
            : "An app of yours is then built there and runs on a simulated iPhone. macOS has no lock of its own for that, so standards puts one into the app, and tries every way out of it first. Paste this in the Mac's Terminal."}
        </p>
        <Command text={`~/.standards-mac/mac iphone-apps ${s.apps ? "off" : "on"}`} />
        <div class="acts">
          <button type="button" class="button" onClick={() => lower(how.current)}>
            Close
          </button>
        </div>
      </Sheet>
      <section>
        <h2>Repositories</h2>
        <p class="quiet">All of yours may use it. A fork, or somebody else's, never can.</p>
        <Rows>
          {m.repos.map((r) => {
            const off = m.set.off.includes(r);
            return <Row key={r} name={r} on={!off} flip={() => set({ off: off ? m.set.off.filter((x) => x !== r) : [...m.set.off, r] })} />;
          })}
        </Rows>
      </section>
      <section>
        <h2>What may happen on it</h2>
        <p class="quiet">The Mac has this list itself. A longer one comes only with a new version, and waits for your yes.</p>
        <Rows>
          {Object.entries(MAY)
            .filter(([w]) => s.list.includes(w))
            .map(([w, says]) => (
              <Row key={w} name={says} />
            ))}
          {other.map((w) => (
            <Row key={w} name={w} />
          ))}
        </Rows>
      </section>
      <section>
        <h2>What was checked</h2>
        <Entries>
          {s.checks.map((c) => (
            <Entry
              key={c.name}
              title={c.name}
              lines={[c.says]}
              state={<Status of={c.ok ? "passed" : "failed"} text={c.ok ? "Works" : "Does not work"} />}
            />
          ))}
          {s.checking ? <Entry title="And the rest" lines={[]} state={<Status of="running" text="Being checked" />} /> : undefined}
        </Entries>
        <div class="acts">
          <Act<Mac>
            path="mac/check"
            doing="Checking…"
            done="Everything is tried again."
            after={now}
            off={s.checking ? "It is being checked" : undefined}
          >
            Check again
          </Act>
          <Act<Mac>
            path="mac/clean"
            doing="Cleaning up…"
            done="What nobody uses is going."
            after={now}
            ask={`Builds, and tools nobody used for a week. ${gb(s.ours)} on it are standards'. The next build takes longer.`}
          >
            Clean up
          </Act>
          <Act<Mac>
            path="mac"
            method="DELETE"
            kind="danger"
            doing="Disconnecting…"
            done="It is disconnected."
            after={now}
            ask="Its key is worthless at once, what runs on it ends, and the Mac takes away everything standards put there. To connect it again you paste a new line."
          >
            Disconnect
          </Act>
        </div>
      </section>
    </Part>
  );
}
