// What the dashboard shows of the owner's iPhone apps (../../../iphone.go): on the page of a repository, on a
// pull request, and on the first page.
import { useState } from "preact/hooks";
import { call, type Detail, type Making, type PhoneApp, type Phones, type Pull, type PullPhone, type Repo, type Shot } from "../api";
import { Act, Empty, lasted, refused, Status, Time, useOff } from "../ui";

/** A day as people write it, with its year where it is not this one's or a near one. */
export function dayOf(at: string): string {
  const day = new Date(at.length === 10 ? `${at}T12:00:00` : at);
  const near = Math.abs(day.getTime() - Date.now()) < 200 * 86400_000;
  return day.toLocaleDateString("en-GB", { day: "numeric", month: "long", ...(near ? {} : { year: "numeric" }) });
}
export const daysLeft = (n: number) => (n === 0 ? "The last day" : n === 1 ? "One day left" : `${n} days left`);
const megabytes = (n: number) => `${Math.max(1, Math.round(n / 1e6))} MB`;

export const Signs = ({ it }: { it: Making }) =>
  it.state === "waiting" ? <Status of="queued" text="Waiting for a Mac" /> : <Status of="running" text={`Step ${it.step} of ${it.of}`} />;

const Icon = ({ of }: { of: PhoneApp }) =>
  of.icon ? <img class="app-icon" src={of.icon} alt="" width="44" height="44" /> : <span class="app-icon" aria-hidden="true" />;

/** The rows of a repository that has an app: its version, what each iPhone has, and what Apple says of it. */
export function AppRows({ repo, all, again }: { repo: Repo; all: Phones; again: () => void }) {
  const app = all.apps.find((a) => a.repo === repo.name);
  if (!app) return null;
  const v = app.newest;
  const phones = all.phones.filter((p) => p.state === "ready");
  return (
    <>
      <div class="row">
        <div class="with-icon">
          <Icon of={app} />
          <div>
            <p class="title">{v ? `iPhone app ${v.version}` : "iPhone app, no version yet"}</p>
            <p class="under">
              {v && (
                <>
                  <span>
                    Released <Time at={v.released} />
                  </span>
                  <span>{app.changes ? `${app.changes} ${app.changes === 1 ? "change" : "changes"} since` : "Nothing merged since"}</span>
                  {v.ends && <span>Opens until {dayOf(v.ends)}</span>}
                </>
              )}
              <a href={app.page}>Its page</a>
            </p>
          </div>
        </div>
        {v && <AppActs app={app} v={v.version} again={again} main={repo.default} />}
      </div>
      {app.making && (
        <div class="row">
          <p>{app.making.version && app.making.version !== v?.version ? `${app.making.version} is being signed` : "It is being signed"}</p>
          <Signs it={app.making} />
        </div>
      )}
      {(app.trouble ?? all.trouble) && <TroubleRow of={(app.trouble ?? all.trouble)!} />}
      {app.installed.map((h) => (
        <div class="row" key={h.phone}>
          <p class="title">{phones.length > 1 ? `On ${h.name}` : "On your iPhone"}</p>
          <Status
            of={h.newer ? "behind" : "passed"}
            text={`${h.version}, since ${dayOf(h.since)}${h.newer ? ". A newer one can be installed" : ""}`}
          />
        </div>
      ))}
      {!app.installed.length && v && (
        <div class="row">
          <p class="title">On your iPhone</p>
          <Status of="none" text={phones.length ? "Not yet" : "No iPhone is added yet"} />
        </div>
      )}
      <Pushes app={app} again={again} />
    </>
  );
}

const TroubleRow = ({ of }: { of: NonNullable<PhoneApp["trouble"]> }) => (
  <div class="row">
    <div>
      <p class="title">{of.title}</p>
      <p class="under">
        <span>{of.text}</span>
      </p>
    </div>
    {of.link ? (
      <div class="acts">
        <a class="button" href={of.link}>
          {/\.apple\.com\//.test(of.link) ? "Open Apple" : "Open it"}
        </a>
      </div>
    ) : (
      <Status of={of.again ? "standards" : "failed"} text={of.again ? "Tried again by itself" : "It cannot be signed"} />
    )}
  </div>
);

function AppActs({ app, v, again, main }: { app: PhoneApp; v: string; again: () => void; main: string }) {
  const [kind, setKind] = useState("minor");
  const [to, setTo] = useState("");
  const back = app.earlier.find((x) => x.version === to)?.version ?? app.earlier[0]?.version;
  const only = to === "none";
  const next = v.replace(/\d+$/, (n) => String(+n + 1));
  return (
    <div class="acts">
      <Act
        path={`iphone/${app.id}/${only ? "withdraw" : "back"}`}
        body={{ version: only ? v : back }}
        doing="Asking…"
        done={only ? `${v} is withdrawn.` : `${back} comes out again, as ${next}.`}
        after={again}
        off={!app.earlier.length ? "There is no version before it" : app.making ? "It is being signed" : undefined}
        yes={only ? "Withdraw" : "Go back"}
        ask={
          <>
            <label class="field">
              To
              <select aria-label="To which version" value={only ? "none" : back} onChange={(e) => setTo(e.currentTarget.value)}>
                {app.earlier.map((x) => (
                  <option key={x.version} value={x.version}>{`${x.version}, of ${dayOf(x.released)}`}</option>
                ))}
                <option value="none">{`To nothing: only stop offering ${v}`}</option>
              </select>
            </label>
            <p style={{ marginTop: "0.75rem" }}>
              {only
                ? `Its page offers ${app.earlier[0]?.version ?? "the one before"} instead. Whoever has ${v} keeps it.`
                : `The app of then comes out as ${next}, about two minutes from now, and you install it like any version. ${main} stays as it is, and its next merge comes out after it.`}
            </p>
          </>
        }
      >
        Go back
      </Act>
      <select
        class="filter"
        aria-label="Which number of the app goes up"
        disabled={!app.changes}
        value={kind}
        onChange={(e) => setKind(e.currentTarget.value)}
      >
        <option value="patch">Patch</option>
        <option value="minor">Minor</option>
      </select>
      <Act
        path={`iphone/${app.id}/release`}
        body={{ kind }}
        doing="Starting…"
        done={`${main} is tested. Once that has passed, the version is signed.`}
        after={again}
        kind="main"
        off={app.changes ? undefined : `Everything that was merged is in ${v}`}
        ask={`A merge comes out by itself once ${main} is green. This tests ${main} again, and what is not in ${v} comes out as the next ${kind} version.`}
      >
        Release
      </Act>
    </div>
  );
}

function Pushes({ app, again }: { app: PhoneApp; again: () => void }) {
  const [now, setNow] = useState<boolean>();
  const on = now ?? app.pushes;
  const turn = async () => {
    setNow(!on);
    try {
      await call("POST", `iphone/${app.id}/pushes`, { on: !on });
      again();
    } catch (e) {
      refused(e, () => void turn());
    }
    setNow(undefined);
  };
  const off = useOff();
  return (
    <label class="row">
      <span class="title">Notifications about this app</span>
      <input type="checkbox" role="switch" class="switch" checked={on} disabled={!!off} onChange={() => void turn()} />
    </label>
  );
}

// ---- On a pull request -------------------------------------------------------------------------------

export function AppTab({ it, p, run, again }: { it: PullPhone; p: Pull; run: Detail | undefined; again: () => void }) {
  return (
    <>
      <section class="first">
        <Try it={it} p={p} again={again} />
      </section>
      <Looks it={it} />
      <Suites run={run} />
    </>
  );
}

function Try({ it, p, again }: { it: PullPhone; p: Pull; again: () => void }) {
  const app = it.app;
  if (!app || it.state === "none")
    return (
      <Empty title="It is not built yet">
        {p.state === "open"
          ? "It can be tried here once its checks have built it."
          : "A pull request that has ended is kept for a day. What was merged is in the app's next version."}
      </Empty>
    );
  const says: Record<string, string> = {
    installed: `It is on your iPhone, beside ${app.name}`,
    ready: `Goes next to ${app.name}, with nothing of yours in it`,
    try: `Goes next to ${app.name}, with nothing of yours in it`,
  };
  return (
    <div class="plate">
      <div class="deck">
        <div class="with-icon">
          <Icon of={app} />
          <div>
            <p class="title">Try it on your iPhone</p>
            <p class="under">
              <span>{it.trouble ? `${it.trouble.title}. ${it.trouble.text}` : (says[it.state] ?? "It takes about a minute")}</span>
              {!!it.size && it.state !== "try" && <span>{megabytes(it.size)}</span>}
            </p>
          </div>
        </div>
        <div class="acts">
          {it.making ? (
            <Signs it={it.making} />
          ) : it.state === "try" ? (
            <Act
              path={`iphone/${app.id}/try`}
              body={{ pull: p.number }}
              doing="Asking…"
              done="It is signed for your iPhone. That takes about a minute."
              after={again}
              kind="main"
            >
              Try it
            </Act>
          ) : (
            <a class={`button ${it.state === "ready" ? "main" : ""}`} href={it.page}>
              {it.state === "ready" ? "Install preview" : "Its page"}
            </a>
          )}
        </div>
      </div>
    </div>
  );
}

const LIGHTS = [
  ["day", ""],
  ["night", " by night"],
] as const;

function Looks({ it }: { it: PullPhone }) {
  const all = it.pictures;
  if (!all) return null;
  return (
    <section>
      <h2>What looks different</h2>
      <p class="quiet lead">
        {all.changed
          ? `${all.changed} of ${all.taken} pictures changed, by day and by night. They are the steps of the app’s own demo.`
          : `All ${all.taken} pictures look as they do on main.`}
        {all.gone.length > 0 &&
          ` ${all.gone.length === 1 ? "One step is" : `${all.gone.length} steps are`} not in the demo any more: ${all.gone.join(", ")}.`}
      </p>
      {all.steps.length > 0 && (
        <div class="plate pad looks">
          {all.steps.flatMap((s) =>
            LIGHTS.filter(([light]) => s[light]).map(([light, words]) => (
              <figure key={s.name + light}>
                <Screens of={s[light]!} name={s.name + words} />
                <figcaption>{`${s.name}${words}, ${s[light]!.before ? "before and now" : "new"}`}</figcaption>
              </figure>
            )),
          )}
        </div>
      )}
    </section>
  );
}

const Screens = ({ of, name }: { of: Shot; name: string }) => (
  <div>
    {of.before && (
      <a href={of.before} target="_blank" rel="noreferrer">
        <img src={of.before} alt={`${name}, before`} loading="lazy" />
      </a>
    )}
    <a href={of.now} target="_blank" rel="noreferrer">
      <img src={of.now} alt={`${name}, now`} loading="lazy" />
    </a>
  </div>
);

function Suites({ run }: { run: Detail | undefined }) {
  const all = (run?.jobs ?? []).flatMap((j) => (j.suites ?? []).filter((s) => s.suite.startsWith("iphone-")).map((s) => ({ s, j })));
  if (!all.length) return null;
  const bad = (x: (typeof all)[number]) =>
    x.s.tests.some((t) => t.verdict === "failed" || t.verdict === "timed-out") || x.s.steps.some((t) => !t.ok);
  return (
    <section>
      <h2>Checks for the app</h2>
      <div class="plate">
        <table class="list">
          <thead>
            <tr>
              <th>Suite</th>
              <th>Result</th>
              <th class="num">Checks</th>
              <th class="num">Takes</th>
            </tr>
          </thead>
          <tbody>
            {all.map((x) => (
              <tr key={x.s.id}>
                <td>{x.s.suite}</td>
                <td>
                  <Status of={bad(x) ? "failed" : "passed"} />
                </td>
                <td class="num">{x.s.tests.length.toLocaleString()}</td>
                <td class="num">{lasted(x.s.runner_seconds)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
