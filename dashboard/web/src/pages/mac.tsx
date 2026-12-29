// The owner's own Mac (../../../mac.go). Its page shows everything that happens on it, and is where one stops it; what it
// may be used for is under Settings.
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { call, type Mac, type MacCommand, type MacSettings, shot, useData } from "../api";
import { Waiting } from "../loading";
import { lower, raise } from "../motion";
import { Link } from "../router";
import { Act, Command, Empty, Entries, Entry, lasted, More, Press, Sheet, Status, Time, toast, untell } from "../ui";
import { clock, place, PlaceEntry, WENT } from "./machines";
import { Part, Row } from "./settings";

export const useMac = () => useData<Mac>("mac", (w) => w === "mac");

const NOW: Record<Mac["state"], [lamp: string, text: string]> = {
  none: ["none", "Not connected"],
  idle: ["passed", "Awake, nobody uses it"],
  works: ["running", "At work"],
  paused: ["queued", "Paused"],
  asleep: ["none", "Asleep"],
  off: ["none", "Off"],
  broken: ["failed", "Does nothing until this is mended"],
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

const Command_ = ({ of: c, after }: { of: MacCommand; after: () => void }) => (
  <Entry
    to={`${place({ repo: c.repo, run: c.session })}?command=${c.number}`}
    title={c.repo}
    lines={[<code>{c.run}</code>, c.branch && <code>{c.branch}</code>, !!c.port && `Port ${c.port}`, c.says]}
    when={
      <>
        {c.state === "runs" ? "Began" : `Took ${lasted(c.seconds)},`} <Time at={c.began} />
      </>
    }
    state={<Status of={WENT[c.state][0]} text={c.code ? `Failed, exit code ${c.code}` : WENT[c.state][1]} />}
    act={
      c.state === "runs" && (
        <Act
          path={`machines/${c.repo}/${c.session}/commands/${c.number}/stop`}
          kind="danger"
          doing="Stopping…"
          done="It is told to stop."
          after={after}
        >
          Stop
        </Act>
      )
    }
  />
);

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

const Note = ({ of, title, children }: { of: "bad" | "caution"; title: string; children: ComponentChildren }) => (
  <div class={`plate pad note ${of}`}>
    <p class="title">{title}</p>
    {children}
  </div>
);

export function MacPage() {
  const { data: m, error, again, put } = useMac();
  const [asked, setAsked] = useState("");
  const [most, setMost] = useState(10);
  if (!m) return <Waiting like="machines" error={error} again={again} />;
  const now = (to: Mac) => put(() => to);
  if (!m.connected) return <MacSettingsPage />;
  const s = m.says;
  const away = m.state === "asleep" || m.state === "off";
  const past = m.past.filter((c) => !asked || c.repo === asked);
  return (
    <>
      <header class="head">
        <div>
          <h1>Your Mac</h1>
          <p>Agents try things on its iPhones. Nothing runs on it that is not on this page.</p>
        </div>
        <div class="acts">
          {m.state === "broken" ? (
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
          ) : (
            <Pause of={m} put={now} />
          )}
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
            Its settings
          </Link>
        </div>
      </header>
      {m.state === "broken" && (
        <Note of="bad" title={s.trouble!.replace(/^./, (c) => c.toUpperCase())}>
          <p>{`${s.do ? `${s.do} ` : ""}Nothing is done on it until then, and whoever asks is told why.`}</p>
        </Note>
      )}
      {!!s.wants?.length && (
        <Note of="caution" title="A new version may do more on your Mac">
          <p>It adds {s.wants.map((w, i) => [i > 0 && ", ", <code>{w}</code>])}. Until you say yes it does what the version before did.</p>
          <div class="acts">
            <Act<Mac> path="mac/allow" kind="main" doing="Allowing…" done="It may do that now." after={now}>
              Allow it
            </Act>
          </div>
        </Note>
      )}
      <dl class="plate facts">
        <div>
          <dt>Now</dt>
          <dd>
            <MacStands of={m} />
            {since(m)}
          </dd>
        </div>
        <div>
          <dt>Locked</dt>
          <dd>
            {s.tried.ways ? (
              <Status
                of={s.tried.worked.length ? "failed" : "passed"}
                text={
                  s.tried.worked.length
                    ? `${s.tried.worked.length} of ${s.tried.ways} ways out worked`
                    : `${s.tried.ways} ways out tried, none worked`
                }
              />
            ) : (
              <Status of="none" text="Not tried yet" />
            )}
          </dd>
        </div>
        <div>
          <dt>Power</dt>
          <dd>{s.battery < 0 ? "Plugged in" : `${s.plugged ? "Plugged in" : "Battery"}, ${s.battery} %`}</dd>
        </div>
        <div>
          <dt>In use</dt>
          <dd>{away ? "Nothing" : `Processor ${s.load} %, memory ${gb(s.used)} of ${gb(s.memory)}`}</dd>
        </div>
        <div>
          <dt>Disk</dt>
          <dd>{`${gb(s.free)} free, ${gb(s.ours)} are standards'`}</dd>
        </div>
        <div>
          <dt>Has</dt>
          <dd>{`macOS ${s.macos}, Xcode ${s.xcode || "missing"}, iOS ${s.ios || "missing"}`}</dd>
        </div>
      </dl>
      <section>
        <h2>iPhones that are on</h2>
        {m.phones.length ? (
          <div class="plate pad phones">
            {m.phones.map((p) => (
              <Phone of={p} after={now} key={`${p.repo}/${p.run}`} />
            ))}
          </div>
        ) : (
          <Empty title={away ? "Your Mac is not awake" : "None is on"}>
            {away
              ? "What agents ask for waits, and begins when it wakes up. You are not notified of that."
              : "One is turned on when an agent asks for it, and off again after ten minutes without a tap."}
          </Empty>
        )}
      </section>
      {m.works.length > 0 && (
        <section>
          <h2>At work</h2>
          <Entries>
            {m.works.map((c) => (
              <Command_ of={c} after={again} key={`${c.session}/${c.number}`} />
            ))}
          </Entries>
        </section>
      )}
      {m.line.length > 0 && (
        <section>
          <h2>Waiting</h2>
          <Entries>
            {m.line.map((p) => (
              <PlaceEntry of={p} after={again} key={p.id} />
            ))}
          </Entries>
        </section>
      )}
      {m.week.length > 0 && (
        <section>
          <h2>The past week</h2>
          <div class="plate">
            {m.week.map((w) => (
              <button
                type="button"
                class="row plain"
                aria-pressed={asked === w.repo}
                onClick={() => {
                  setAsked(asked === w.repo ? "" : w.repo);
                  setMost(10);
                }}
                key={w.repo}
              >
                <div class="share">
                  <p class="title">{w.repo}</p>
                  <p class="under">
                    <span>{`${lasted(w.seconds)}, ${several(w.commands, "command")}`}</span>
                  </p>
                  <div class="fuel">
                    <i style={{ width: `${100 * w.part}%` }} />
                  </div>
                </div>
                <span>{`${Math.round(100 * w.part)} %`}</span>
              </button>
            ))}
          </div>
          {past.length > 0 && (
            <>
              <h3>{asked ? `What was done for ${asked}` : "What was done"}</h3>
              <Entries>
                {past.slice(0, most).map((c) => (
                  <Command_ of={c} after={again} key={`${c.session}/${c.number}`} />
                ))}
              </Entries>
              <More shown={Math.min(most, past.length)} total={past.length} more={() => setMost(most + 20)} busy={false} />
            </>
          )}
        </section>
      )}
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
        <ul class="plate settings">
          <Row
            name="What agents can do there"
            says="Use a simulated iPhone, and build and serve an app with pnpm, npm and node. There is no way to run another command"
          />
          <Row
            name="What an app cannot do there"
            says="Read your files or your Keychain, write outside its own folder, start a program of yours, or reach anything but npm. macOS locks it in, and your Mac tries every way out each time it starts"
          />
          <Row name="How it goes away again" says="Disconnect it here, or paste the same line with remove. All of it is in one folder" />
        </ul>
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
    call<Mac>("PUT", "mac/settings", to).then(now, (e: Error) => {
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
      <ul class="plate settings">
        <Row name="What happens on it" says={<MacStands of={m} />} to="/machines/mac" />
        <Row name="iPhones at once" says={`Suggested: ${m.suggested}, for ${gb(s.memory)} of memory`}>
          <span class="count">
            <button
              type="button"
              class="button"
              aria-label="One less"
              disabled={m.set.phones < 2}
              onClick={() => set({ phones: m.set.phones - 1 })}
            >
              −
            </button>
            <b>{m.set.phones}</b>
            <button
              type="button"
              class="button"
              aria-label="One more"
              disabled={m.set.phones > 11}
              onClick={() => set({ phones: m.set.phones + 1 })}
            >
              +
            </button>
          </span>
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
      </ul>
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
        <ul class="plate settings">
          {m.repos.map((r) => {
            const off = m.set.off.includes(r);
            return <Row key={r} name={r} on={!off} flip={() => set({ off: off ? m.set.off.filter((x) => x !== r) : [...m.set.off, r] })} />;
          })}
        </ul>
      </section>
      <section>
        <h2>What may happen on it</h2>
        <p class="quiet">The Mac has this list itself. A longer one comes only with a new version, and waits for your yes.</p>
        <ul class="plate settings">
          {Object.entries(MAY)
            .filter(([w]) => s.list.includes(w))
            .map(([w, says]) => (
              <Row key={w} name={says} />
            ))}
          {other.map((w) => (
            <Row key={w} name={w} />
          ))}
        </ul>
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
