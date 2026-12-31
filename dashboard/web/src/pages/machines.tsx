// The machines that stay (../../../machines.go, command.go): which there are, what runs on each and what it left, and a
// command for one. The command is what one asks for: the machine is the one that is there, or a new one.
import { useEffect, useState } from "preact/hooks";
import {
  call,
  type Command,
  type CommandAt,
  type Machine,
  type MachinePage,
  type Place,
  type Places,
  type Printed,
  type Repo,
  type Room,
  type Mac,
  type Source,
  useData,
} from "../api";
import { Waiting } from "../loading";
import { go, Link, useAsked } from "../router";
import { Act, Dotted, Empty, Entries, Entry, lasted, Press, Status, Time, toast } from "../ui";
import { ICONS } from "../icons";
import { dayOf } from "./iphone";
import { MacStands, macSays } from "./mac";

const STANDS: Record<Exclude<Machine["state"], "queued">, [lamp: string, text: string]> = {
  waits: ["queued", "Waiting for GitHub"],
  preparing: ["running", "Getting ready"],
  works: ["running", "At work"],
  idle: ["none", "Idle"],
  elsewhere: ["running", "In use"],
  asleep: ["none", "Asleep"],
  waking: ["running", "Waking up"],
  stopping: ["cancelled", "Ending"],
  ended: ["none", "Ended"],
};
const SINCE: Record<Machine["state"], string> = {
  queued: "Requested",
  waits: "Requested",
  preparing: "Requested",
  works: "Began",
  idle: "Last used",
  elsewhere: "Requested",
  asleep: "Last used",
  waking: "Requested",
  stopping: "Requested",
  ended: "Ended",
};
const hears = (what: string) => what === "machines";
const SYSTEM = { linux: "Linux", macos: "Mac" };
export const SERVICE: Record<Source["name"], string> = { freestyle: "Freestyle", instabox: "InstaBox" };
const what = (m: Machine) => (m.mac ? "Your Mac" : m.on ? `${SYSTEM[m.system]}, ${SERVICE[m.on]}` : SYSTEM[m.system]);
export const clock = (at: string) => new Date(at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
export const place = (m: { repo: string; run: number }) => `/machines/${m.repo}/${m.run}`;
const MAC_HEARS = (what: string) => what === "mac";
const minutesTo = (at: string) => Math.max(1, Math.round((new Date(at).getTime() - Date.now()) / 60_000));

const Stands = ({ of: m }: { of: Machine & { place?: Place } }) => {
  if (m.state === "queued") {
    const n = m.place?.number ?? 1;
    return <Status of="queued" text={n === 1 ? "Next in line" : `Number ${n} in line`} />;
  }
  const [lamp, text] = STANDS[m.state];
  if (m.rests) return <Status of="queued" text={`Rests until ${clock(m.rests)}`} />;
  if (m.state !== "idle" || !m.held) return <Status of={lamp} text={text} />;
  const n = minutesTo(m.held);
  return <Status of="none" text={n === 1 ? "Held for a minute" : `Held for ${n} minutes`} />;
};
const Stop = ({ of: m, after, children }: { of: Machine; after: () => void; children: string }) => (
  <Act
    path={`machines/${m.repo}/${m.run}/stop`}
    kind="danger"
    doing="Ending…"
    done="It is ending. Whoever used it knows."
    after={after}
    off={m.state === "stopping" ? "It is ending already" : undefined}
    ask="What runs on it ends now, and files that are only there are gone. An agent that uses it is told that you ended it, and may ask for another."
  >
    {children}
  </Act>
);
const ports = (m: Machine) => m.ports?.length && (m.ports.length === 1 ? `Port ${m.ports[0]} open` : `Ports ${m.ports.join(", ")} open`);

const MachineRow = ({ of: m, after }: { of: Machine; after: () => void }) => (
  <Entry
    {...(m.page ? { to: place(m) } : { href: m.url })}
    title={m.repo}
    lines={[
      <Dotted>
        {what(m)}
        {m.branch && <code>{m.branch}</code>}
      </Dotted>,
      (m.commands ?? 0) > 1 ? `${m.commands} commands running` : m.what && (m.state === "preparing" ? m.what : <code>{m.what}</code>),
      ports(m),
      m.until && `Kept until ${dayOf(m.until)}`,
    ]}
    when={
      <>
        {SINCE[m.state]} <Time at={m.since} />
      </>
    }
    state={<Stands of={m} />}
    act={
      m.state !== "ended" && (
        <Stop of={m} after={after}>
          Stop
        </Stop>
      )
    }
  />
);

/** Which one it is, as one says it. */
const turn = ({ number }: Place) => (number === 1 ? "Next" : `Number ${number}`);

/** Whoever waits for a machine: who that is, what for, and what the owner may do about it. */
export const PlaceEntry = ({ of: p, after }: { of: Place; after: () => void }) => (
  <Entry
    {...(p.run ? { to: place({ repo: p.repo, run: p.run }) } : {})}
    title={p.repo}
    lines={[
      <Dotted>
        {SYSTEM[p.system]}
        {p.branch && <code>{p.branch}</code>}
      </Dotted>,
      p.what && <code>{p.what}</code>,
      ...p.for,
    ]}
    when={
      <>
        Requested <Time at={p.since} />
      </>
    }
    state={<Status of="queued" text={turn(p)} />}
    act={
      <span class="both">
        {p.number > 1 && (
          <Act path={`machines/line/${p.id}/front`} doing="Moving…" done={`${p.repo} is next.`} after={after}>
            To the front
          </Act>
        )}
        <Act
          path={`machines/line/${p.id}/out`}
          kind="danger"
          doing="Taking out…"
          done="It does not wait any more."
          after={after}
          ask="Whoever waits is told that you took them out, and may ask again."
        >
          Take out
        </Act>
      </span>
    }
  />
);

const PlaceRow = ({ name, says, of: p }: { name: string; says: string; of: Places }) => (
  <div class="row">
    <div>
      <p class="title">{name}</p>
      <p class="under">
        <span>{says}</span>
        <span>{`${p.going.length} of ${p.most} in use`}</span>
      </p>
    </div>
    {p.room ? (
      <Status of="passed" text="Available" />
    ) : p.waits ? (
      <Status of="queued" text={p.waits === 1 ? "A CI job goes first" : `${p.waits} CI jobs go first`} />
    ) : (
      <Status of="none" text="All in use" />
    )}
  </div>
);

/** What is left of a month's hours, as one reads it. */
export const hoursLeft = ({ left, of }: NonNullable<Source["hours"]>) =>
  left < 1 ? "No free hours left" : `${Math.floor(left)} of ${of} free hours left`;

const SourceRow = ({ of: x }: { of: Source }) => (
  <div class="row">
    <div>
      <p class="title">{x.title}</p>
      <p class="under">
        <span>{`Linux, ${x.size}, for days if it has to be`}</span>
        <span>{`${x.going.length} of ${x.most} in use`}</span>
      </p>
      {x.hours && (
        <div class={`fuel ${x.hours.left < x.hours.of / 5 ? "low" : ""}`}>
          <i style={{ translate: `${(100 * x.hours.left) / x.hours.of - 100}%` }} />
        </div>
      )}
    </div>
    {x.hours ? (
      <Status of={x.hours.left < 1 ? "failed" : "passed"} text={hoursLeft(x.hours)} />
    ) : (
      <Status of={x.room ? "passed" : "none"} text={x.room ? "Available" : "All in use"} />
    )}
  </div>
);

export function MachinesPage() {
  const { data, error, again } = useData<Room>("machines", hears);
  const yours = useData<Mac>("mac", MAC_HEARS);
  if (!data) return <Waiting like="machines" error={error} again={again} />;
  const going = [data.linux, data.macos, ...data.sources].flatMap((p) => p.going).sort((a, b) => b.created.localeCompare(a.created));
  const all = [...going, ...data.ended];
  const mac = yours.data;
  const { left, included, again: anew } = data.minutes;
  return (
    <>
      <header class="head">
        <div>
          <h1>Machines</h1>
          <p>Free machines for big jobs, yours and your agents'. CI's machines are not shown here.</p>
        </div>
        <div class="acts">
          <Link to="/machines/new" class="button main">
            Run a command
          </Link>
        </div>
      </header>
      <section>
        {all.length === 0 && !data.line.length ? (
          <Empty title="No machine is in use">
            Run a command, and one starts for it. An agent gets one with <code>standards machine run</code>. It ends by itself when nobody
            uses it.
          </Empty>
        ) : (
          <Entries>
            {all.map((m) => (
              <MachineRow of={m} after={again} key={`${m.repo}/${m.run}`} />
            ))}
          </Entries>
        )}
      </section>
      {data.line.length > 0 && (
        <section>
          <h2>Waiting</h2>
          <Entries>
            {data.line.map((p) => (
              <PlaceEntry of={p} after={again} key={p.id} />
            ))}
          </Entries>
        </section>
      )}
      <section>
        <h2>Free time left</h2>
        <div class="plate">
          <PlaceRow name="Linux" says="4 cores and 16 GB, for up to 5 h 50 min" of={data.linux} />
          <PlaceRow name="Mac" says="Xcode and a Simulator, for up to 5 h 50 min" of={data.macos} />
          {data.sources.map((x) => (
            <SourceRow of={x} key={x.name} />
          ))}
          <div class="row">
            <div>
              <p class="title">Private repositories</p>
              <p class="under">
                <span>{`Free minutes start over on ${dayOf(anew)}. A Mac uses ten a minute, and public repositories use none.`}</span>
              </p>
              <div class={`fuel ${left < included / 5 ? "low" : ""}`}>
                <i style={{ translate: `${(100 * left) / included - 100}%` }} />
              </div>
            </div>
            {left ? (
              <Status of="passed" text={`${left.toLocaleString("en")} of ${included.toLocaleString("en")} free minutes left`} />
            ) : (
              <Status of="failed" text="No free minutes left" />
            )}
          </div>
          <Link to={mac?.connected ? "/machines/mac" : "/settings/mac"} class="row plain">
            <div>
              <p class="title">Your Mac</p>
              <p class="under">
                {!mac && !yours.error ? (
                  <span class="bone soon" />
                ) : (
                  <span>{mac?.connected ? macSays(mac) : "Agents can try things on its iPhones"}</span>
                )}
              </p>
            </div>
            {mac?.connected ? <MacStands of={mac} /> : ICONS["after"]}
          </Link>
          {data.sources.length < Object.keys(SERVICE).length && (
            <div class="row">
              <div>
                <p class="title">More free machines</p>
                <p class="under">
                  <span>Other services have some too, for jobs that take longer than GitHub allows</span>
                </p>
              </div>
              <Link to="/settings/machines" class="button">
                Connect
              </Link>
            </div>
          )}
        </div>
      </section>
    </>
  );
}

export const WENT: Record<Command["state"], [lamp: string, text: string]> = {
  waits: ["queued", "Waiting"],
  runs: ["running", "Running"],
  passed: ["passed", "Passed"],
  failed: ["failed", "Failed"],
  stopped: ["cancelled", "Stopped"],
};
const bytes = (n: number) => (n < 1e5 ? `${Math.max(1, Math.round(n / 1000))} KB` : `${(n / 1e6).toFixed(1)} MB`);

/** What a command prints, as it comes. */
function Output({ at, of: c }: { at: string; of: Command }) {
  const { data, error, again } = useData<Printed>(`${at}/commands/${c.number}`, hears);
  const going = c.state === "runs";
  useEffect(() => {
    if (!going) return;
    const often = window.setInterval(() => document.hidden || void again(), 2000);
    return () => window.clearInterval(often);
  }, [going, again]);
  return (
    <section>
      <h2>
        Output of <code>{c.run}</code>
      </h2>
      {data?.lost && <p class="quiet">This is its end. What came before is not kept.</p>}
      {data?.text ? (
        <pre class="output said">{data.text}</pre>
      ) : (
        <p class="quiet">{error || (c.state === "waits" ? "It has not begun yet." : going ? "Nothing yet." : "It printed nothing.")}</p>
      )}
    </section>
  );
}

export function MachineView({ repo, run }: { repo: string; run: string }) {
  const at = `machines/${repo}/${run}`;
  const { data: m, error, gone, again, put } = useData<MachinePage>(at, hears);
  const [asked, choose] = useAsked("command");
  if (!m) return <Waiting like="machine" error={error} again={again} gone={gone && "This machine is not here any more"} />;
  const now = (to: MachinePage) => put(() => to);
  const shown = m.all.find((c) => String(c.number) === asked) ?? m.all.find((c) => c.state === "runs" && !c.port) ?? m.all[0];
  const over = m.state === "ended";
  const queued = m.state === "queued";
  return (
    <>
      <header class="head">
        <div>
          <h1>{repo}</h1>
          <p>
            <Dotted>
              {what(m)}
              {m.branch && <code>{m.branch}</code>}
            </Dotted>
          </p>
        </div>
        <div class="acts">
          {!m.mac && (
            <Link to={`/machines/new?repo=${repo}&branch=${encodeURIComponent(m.branch ?? "")}&system=${m.system}`} class="button main">
              Run a command
            </Link>
          )}
          {!over && (
            <Stop of={m} after={again}>
              {queued ? "Stop waiting" : m.mac ? "End all of it" : "Stop machine"}
            </Stop>
          )}
        </div>
      </header>
      <dl class="plate facts">
        <div>
          <dt>State</dt>
          <dd>
            <Stands of={m} />
          </dd>
        </div>
        <div>
          <dt>{over ? "Ran for" : queued ? "Waiting for" : "Running for"}</dt>
          <dd>{lasted(Math.max(1, (new Date(over ? m.since : Date.now()).getTime() - new Date(m.began).getTime()) / 1000))}</dd>
        </div>
        {!!m.hold_for && (
          <div>
            <dt>Held</dt>
            <dd>{`${Math.round(m.hold_for / 60)} min after each command`}</dd>
          </div>
        )}
        {over ? (
          <div>
            <dt>Kept until</dt>
            <dd>{dayOf(m.until!)}</dd>
          </div>
        ) : queued ? (
          <div>
            <dt>What it waits for</dt>
            <dd>
              {m.place?.for.map((x) => (
                <span key={x} style={{ display: "block" }}>
                  {x}
                </span>
              ))}
            </dd>
          </div>
        ) : m.mac ? (
          <div>
            <dt>Without work</dt>
            <dd>What it left there goes after a day</dd>
          </div>
        ) : m.on ? (
          <div>
            <dt>Without work</dt>
            <dd>It sleeps, and ends after three days</dd>
          </div>
        ) : (
          <div>
            <dt>Ends at the latest</dt>
            <dd>{clock(m.ends)}</dd>
          </div>
        )}
      </dl>
      <section>
        <h2>Commands</h2>
        {m.all.length ? (
          <Entries>
            {m.all.map((c) => (
              <Entry
                key={c.number}
                pick={() => choose(String(c.number))}
                picked={c === shown}
                title={c.run}
                lines={[
                  c.state === "waits" || c.state === "runs" ? (
                    <>
                      {c.state === "runs" ? "Began" : "Requested"} <Time at={c.began} />
                    </>
                  ) : (
                    `Took ${lasted(c.seconds)}`
                  ),
                  !!c.port && `Port ${c.port}${c.state === "runs" ? " open" : ""}`,
                  c.says,
                ]}
                state={<Status of={WENT[c.state][0]} text={c.code ? `Failed, exit code ${c.code}` : WENT[c.state][1]} />}
                act={
                  over ? undefined : c.state === "runs" || c.state === "waits" ? (
                    <Act path={`${at}/commands/${c.number}/stop`} kind="danger" doing="Stopping…" done="It is told to stop." after={now}>
                      Stop
                    </Act>
                  ) : (
                    c.again && (
                      <Act path={`${at}/commands/${c.number}/again`} doing="Starting…" done="It runs again." after={now}>
                        Run again
                      </Act>
                    )
                  )
                }
              />
            ))}
          </Entries>
        ) : (
          <Empty title="No command yet">Whoever asked for this machine has not used it.</Empty>
        )}
      </section>
      {shown && <Output key={shown.number} at={at} of={shown} />}
      {m.pictures.length > 0 && (
        <section>
          <h2>Screenshots</h2>
          <div class="plate pad shots">
            {[...m.pictures].reverse().map((p) => (
              <a href={p.src} target="_blank" rel="noreferrer" key={p.src + p.at}>
                <img src={p.src} alt={p.path} loading="lazy" />
                <span>{p.path.split("/").at(-1)}</span>
                <span class="quiet">
                  <Time at={p.at} />
                </span>
              </a>
            ))}
          </div>
        </section>
      )}
      {m.kept.length > 0 && (
        <section>
          <h2>Files to keep</h2>
          <div class="plate">
            {[...m.kept].reverse().map((k) => (
              <div class="row" key={k.of + k.at}>
                <div>
                  <p class="title">{k.paths.join(", ")}</p>
                  <p class="under">
                    <span>
                      {!k.size
                        ? `Not here: ${k.says}`
                        : `${k.files} ${k.files === 1 ? "file" : "files"}, ${bytes(k.size)}${k.says ? `. ${k.says}` : ""}`}
                    </span>
                  </p>
                </div>
                {k.size > 0 && (
                  <a class="button" href={`/api/v1/${at}/files/${k.of}`} download>
                    Download
                  </a>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  );
}

/** A command for a machine. */
export function RunCommand({ at }: { at: URL }) {
  const repos = useData<Repo[]>("repos");
  const room = useData<Room>("machines", hears);
  const from = at.searchParams;
  const [it, setIt] = useState({
    repo: from.get("repo") ?? "",
    branch: from.get("branch") ?? "",
    system: (from.get("system") as Machine["system"] | null) ?? "linux",
    command: "",
    keep: "",
    tell: true,
    /** Which machine: "" for the one that suits, "new", or a new one of a service. */
    on: "" as "" | "new" | Source["name"],
    long: false,
  });
  const set = (more: Partial<typeof it>) => setIt((had) => ({ ...had, ...more }));
  if (!repos.data || !room.data)
    return <Waiting like="hire" error={repos.error || room.error} again={() => (repos.again(), room.again())} />;
  const some = repos.data.filter((r) => r.pipeline !== "none");
  const repo = some.find((r) => r.name === it.repo) ?? some[0];
  if (!repo)
    return (
      <>
        <header class="head">
          <h1>Run a command</h1>
        </header>
        <Empty title="No repository runs standards yet">A machine is started by a repository's own CI file.</Empty>
      </>
    );
  const branch = it.branch.trim() || repo.default;
  const linux = it.system === "linux";
  const places = room.data[it.system];
  const sources = linux ? room.data.sources : [];
  const { on, long } = it;
  const there =
    !on &&
    [places, ...sources]
      .flatMap((p) => p.going)
      .find((m) => m.repo === repo.name && m.branch === branch && m.page && m.state !== "stopping" && (!long || m.on));
  const open = (x: Source) => x.room && (x.private || !repo.private);
  const source = sources.find((x) => (on && on !== "new" ? x.name === on : (long || !places.room) && open(x)));
  const says = there
    ? there.state === "asleep"
      ? "The one that is already there for this branch. It wakes up in seconds"
      : "The one that is already there for this branch"
    : source
      ? !source.room
        ? source.why?.startsWith("this month")
          ? `None can start: ${source.why}`
          : "None is free now. It waits in line, and starts by itself"
        : open(source)
          ? `A new one from ${source.title}. It takes a minute or more to come`
          : `Private repositories do not go to ${source.title}. You can allow it in Settings`
      : long
        ? "None is free now. It waits in line, and starts by itself"
        : places.room && !room.data.line.some((p) => p.system === it.system)
          ? "A new one from GitHub. It takes a minute or more to come"
          : places.waits
            ? "CI goes first now. It waits in line, and starts by itself"
            : "None is free now. It waits in line, and starts by itself";
  const run = async () => {
    if (!it.command.trim()) return toast("Say what to run.");
    const to = await call<CommandAt>("POST", "machines", {
      repo: repo.name,
      branch,
      system: it.system,
      command: it.command,
      keep: it.keep
        .split(",")
        .map((k) => k.trim())
        .filter(Boolean),
      tell: it.tell,
      new: !!on,
      on: on === "new" ? "" : on,
      long,
    });
    go(`${place(to)}?command=${to.number}`, true); // (back from there is to where this form was opened)
    window.scrollTo(0, 0);
  };
  return (
    <>
      <header class="head">
        <div>
          <h1>Run a command</h1>
          <p>It goes on when you close this page.</p>
        </div>
      </header>
      <form class="stack form" onSubmit={(e) => e.preventDefault()}>
        <div class="pair">
          <label class="field">
            Repository
            <select value={repo.name} onChange={(e) => set({ repo: e.currentTarget.value, branch: "" })}>
              {some.map((r) => (
                <option key={r.name}>{r.name}</option>
              ))}
            </select>
          </label>
          <label class="field">
            Branch
            <input
              value={it.branch}
              placeholder={repo.default}
              autocapitalize="off"
              autocomplete="off"
              spellcheck={false}
              onInput={(e) => set({ branch: e.currentTarget.value })}
            />
          </label>
        </div>
        <label class="field">
          Command
          <input
            class="mono"
            value={it.command}
            placeholder="make fuzz"
            autocapitalize="off"
            autocomplete="off"
            spellcheck={false}
            onInput={(e) => set({ command: e.currentTarget.value })}
          />
        </label>
        <fieldset class="field">
          <legend>System</legend>
          <div class="pick">
            {(["linux", "macos"] as const).map((s) => (
              <label key={s}>
                <input type="radio" name="system" checked={it.system === s} onChange={() => set({ system: s, on: "", long: false })} />
                {SYSTEM[s]}
              </label>
            ))}
          </div>
        </fieldset>
        <label class="field">
          Machine
          <select value={on} onChange={(e) => set({ on: e.currentTarget.value as typeof on })}>
            <option value="">Choose for me</option>
            <option value="new">A new one</option>
            {sources.map((x) => (
              <option value={x.name} key={x.name}>{`A new one from ${x.title}`}</option>
            ))}
          </select>
          <small>{says}</small>
        </label>
        {linux && sources.length > 0 && (
          <label class="check">
            <input type="checkbox" checked={long} onChange={(e) => set({ long: e.currentTarget.checked })} />
            It may take longer than 5 hours
          </label>
        )}
        <label class="field">
          Files to keep
          <input
            value={it.keep}
            autocapitalize="off"
            autocomplete="off"
            spellcheck={false}
            onInput={(e) => set({ keep: e.currentTarget.value })}
          />
          <small>Folders or files to download when it has ended, with a comma between them</small>
        </label>
        <label class="check">
          <input type="checkbox" checked={it.tell} onChange={(e) => set({ tell: e.currentTarget.checked })} />
          Notify me when it ends
        </label>
        <div class="acts">
          <Press go={run} doing="Starting…" kind="main">
            Run
          </Press>
          <Link to="/machines" over class="button">
            Cancel
          </Link>
        </div>
      </form>
    </>
  );
}
