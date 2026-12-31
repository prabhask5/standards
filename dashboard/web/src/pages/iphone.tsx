// What the dashboard shows of an iPhone app (../../../iphone.go) where its repository is: on its page and on a pull
// request. All of them together, and the iPhones, are in apps.tsx.
import { useState } from "preact/hooks";
import { call, type Detail, type Making, type PhoneApp, type Phones, type Pull, type PullPhone, type Repo, type Shot } from "../api";
import { Link } from "../router";
import { Act, Empty, Entries, Entry, lasted, refused, Status, Time, useOff } from "../ui";
import { InstallOr, PreviewActs, PreviewLine } from "./apps";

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

export const AppIcon = ({ of, size = 44, pull }: { of: PhoneApp; size?: number; pull?: boolean }) => (
  <span class={`app-icon ${size > 60 ? "big" : ""} ${pull ? "of-pull" : ""}`}>
    {of.icon ? <img src={of.icon} alt="" width={size} height={size} /> : <span aria-hidden="true">{of.name[0]}</span>}
  </span>
);

/** The part of a repository's page that is about its app: what is on the iPhones, its versions, what can be tried. */
export function AppSections({ repo, all, again }: { repo: Repo; all: Phones; again: () => unknown }) {
  const app = all.apps.find((a) => a.repo === repo.name);
  if (!app) return null;
  const v = app.newest;
  const n = app.installed.filter((h) => !h.newer).length;
  const phones = all.phones.length;
  const trouble = app.trouble ?? all.trouble;
  return (
    <>
      <section class="first">
        <h2>On your iPhones</h2>
        <div class="plate">
          <div class="app-hero">
            <AppIcon of={app} size={84} />
            <div>
              <p class="title">
                {app.name} {v?.version}
              </p>
              <p class="quiet">
                {v
                  ? (v.notes?.[0] ?? `Released ${dayOf(v.released)}`)
                  : "Its first version comes with the first merge that has an app in it."}
              </p>
              {v && (
                <p>
                  {!phones ? (
                    <Status of="none" text="No iPhone is added yet" />
                  ) : (
                    <Status
                      of={!app.installed.length ? "none" : n ? "passed" : "queued"}
                      text={
                        phones > 1
                          ? `On ${n} of ${phones} iPhones`
                          : n
                            ? "On your iPhone"
                            : app.installed.length
                              ? "Your iPhone has an older one"
                              : "Not on your iPhone yet"
                      }
                    />
                  )}
                </p>
              )}
            </div>
            {v && (
              <div class="acts">
                {phones ? (
                  <InstallOr app={app} main again={again} />
                ) : (
                  <Link to="/apps/add" class="button main">
                    Add an iPhone
                  </Link>
                )}
              </div>
            )}
          </div>
          {app.making && (
            <div class="row">
              <p>
                {app.making.version && app.making.version !== v?.version ? `${app.making.version} is being signed` : "It is being signed"}
              </p>
              <Signs it={app.making} />
            </div>
          )}
          {trouble && <TroubleRow of={trouble} />}
          {app.installed.map((h) => (
            <div class="row" key={h.phone}>
              <p class="title">{h.name}</p>
              <Status
                of={h.newer ? "behind" : "passed"}
                text={`${h.version}, since ${dayOf(h.since)}${h.ends ? `. Opens until ${dayOf(h.ends)}` : ""}`}
              />
            </div>
          ))}
          {v && <NextVersion app={app} v={v.version} again={again} main={repo.default} />}
          <Pushes app={app} again={again} />
        </div>
      </section>
      {v && (
        <section>
          <h2>Versions</h2>
          <Entries>
            <Entry
              key={v.version}
              title={v.version}
              lines={v.notes?.length ? v.notes : ["Nothing was said of it"]}
              when={<Time at={v.released} />}
              state={<Status of="passed" text="Newest" />}
              act={<Withdraw app={app} v={v.version} again={again} />}
            />
            {app.earlier.map((x) => (
              <Entry
                key={x.version}
                title={x.version}
                lines={[]}
                when={<Time at={x.released} />}
                act={<GoBack app={app} to={x.version} v={v.version} again={again} main={repo.default} />}
              />
            ))}
          </Entries>
        </section>
      )}
      {app.previews.length > 0 && (
        <section>
          <h2>Pull requests to try</h2>
          <Entries>
            {app.previews.map((p) => (
              <PreviewLine key={p.pull} app={app} p={p} again={again} />
            ))}
          </Entries>
        </section>
      )}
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

const Withdraw = ({ app, v, again }: { app: PhoneApp; v: string; again: () => unknown }) => (
  <Act
    path={`iphone/${app.id}/withdraw`}
    body={{ version: v }}
    doing="Withdrawing…"
    done={`${v} is withdrawn.`}
    after={again}
    off={app.earlier.length ? undefined : "There is no version before it"}
    title={`Withdraw ${v}?`}
    ask={
      <p>
        {app.earlier[0]?.version ?? "The one before"} is offered instead. An iPhone that has {v} keeps it.
      </p>
    }
  >
    Withdraw
  </Act>
);

function GoBack({ app, to, v, again, main }: { app: PhoneApp; to: string; v: string; again: () => unknown; main: string }) {
  const next = v.replace(/\d+$/, (n) => String(+n + 1));
  return (
    <Act
      path={`iphone/${app.id}/back`}
      body={{ version: to }}
      doing="Asking…"
      done={`${to} comes out again, as ${next}.`}
      after={again}
      off={app.making ? "It is being signed" : undefined}
      title={`Go back to ${to}?`}
      yes="Go back"
      ask={
        <p>
          It is signed again as {next}, because iOS takes no lower number. What is in the app stays. {main} stays as it is, too, and its
          next merge comes out after it.
        </p>
      }
    >
      Go back to it
    </Act>
  );
}

/** A version comes by itself with every merge; this asks for one now. */
function NextVersion({ app, v, again, main }: { app: PhoneApp; v: string; again: () => unknown; main: string }) {
  const [kind, setKind] = useState("minor");
  return (
    <div class="row">
      <p class="title">{app.changes ? `${app.changes} ${app.changes === 1 ? "change" : "changes"} since` : `Nothing merged since ${v}`}</p>
      <div class="acts">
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
          off={app.changes ? undefined : `Everything that was merged is in ${v}`}
          title="Release the app?"
          ask={`A merge comes out by itself once ${main} is green. This tests ${main} again, and what is not in ${v} comes out as the next ${kind} version.`}
        >
          Release
        </Act>
      </div>
    </div>
  );
}

function Pushes({ app, again }: { app: PhoneApp; again: () => unknown }) {
  const [now, setNow] = useState<boolean>();
  const on = now ?? app.pushes;
  const turn = async () => {
    setNow(!on);
    try {
      await call("POST", `iphone/${app.id}/pushes`, { on: !on });
      await again(); // (else it would fall back to what it was, and turn again)
    } catch (e) {
      refused(e, () => void turn());
    }
    setNow(undefined);
  };
  const off = useOff();
  return (
    <button
      type="button"
      class="row"
      role="switch"
      aria-checked={on}
      aria-busy={now !== undefined}
      disabled={!!off || now !== undefined}
      onClick={() => void turn()}
    >
      <span class="title">Notifications about this app</span>
      <span class="switch" aria-hidden="true" />
    </button>
  );
}

// ---- On a pull request -------------------------------------------------------------------------------

export function AppTab({ it, p, run, again }: { it: PullPhone; p: Pull; run: Detail | undefined; again: () => unknown }) {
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

function Try({ it, p, again }: { it: PullPhone; p: Pull; again: () => unknown }) {
  const app = it.app;
  const mine = app?.previews.find((x) => x.pull === p.number);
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
          <AppIcon of={app} pull />
          <div>
            <p class="title">Try it on your iPhone</p>
            <p class="under">
              <span>{it.trouble ? `${it.trouble.title}. ${it.trouble.text}` : (says[it.state] ?? "It takes about a minute")}</span>
              {!!it.size && it.state !== "try" && <span>{megabytes(it.size)}</span>}
            </p>
          </div>
        </div>
        <div class="acts">{it.making ? <Signs it={it.making} /> : mine && <PreviewActs app={app} p={mine} again={again} main />}</div>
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
