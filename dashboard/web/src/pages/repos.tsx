import { useId, useState } from "preact/hooks";
import { type Phones, type Pull, type Repo, type Run, useData } from "../api";
import { Link } from "../router";
import { Act, Empty, Entries, Entry, lasted, Named, short, Status, Time } from "../ui";
import { RunRow } from "./home";
import { AppSections } from "./iphone";
import { Reading, Waiting } from "../loading";

export function ReposPage() {
  const { data, error, again } = useData<Repo[]>("repos");
  if (!data) return <Waiting like="repos" error={error} again={again} />;
  const on = data.filter((r) => r.pipeline !== "none");
  const off = data.filter((r) => r.pipeline === "none");
  return (
    <>
      <header class="head">
        <h1>Repositories</h1>
      </header>
      {!on.length && (
        <Empty title="No repository uses standards yet">
          One shows here once its workflow calls standards. If one is missing, the dashboard's GitHub App may not be allowed to see it:{" "}
          <Link to="/settings/github">Settings</Link>, Choose repositories.
        </Empty>
      )}
      <Entries hidden={!on.length}>
        {on.map((r) => (
          <Entry
            key={r.name}
            to={`/repos/${r.name}`}
            title={short(r.name)}
            lines={[
              r.release
                ? `${r.release.tag}${r.since ? `, ${r.since} ${r.since === 1 ? "commit" : "commits"} since` : ""}`
                : r.releases && "No release yet",
              r.open_pulls > 0 && (r.open_pulls === 1 ? "1 pull request" : `${r.open_pulls} pull requests`),
              <>
                Pushed <Time at={r.pushed} />
              </>,
            ]}
            state={
              <>
                <Status of={r.main || "none"} />
                {r.nightly && <Night repo={r} says="Nightly " />}
              </>
            }
          />
        ))}
      </Entries>
      {off.length > 0 && (
        <section>
          <h2>Without standards</h2>
          <p class="quiet">{off.map((r) => short(r.name)).join(", ")}</p>
        </section>
      )}
    </>
  );
}

/** How a repository's night stands: as it ended, or how its fix goes. */
function Night({ repo: r, says = "" }: { repo: Repo; says?: string }) {
  if (r.after?.state === "checking") return <Status of="running" text="Checking the fix" />;
  if (r.after?.state === "fixed") return <Status of="passed" text="Nightly fixed" />;
  if (r.after?.state === "standards") return <Status of="standards" text="Nightly: standards has to mend it" />;
  return <Status of={r.nightly!} text={says ? `${says}${r.nightly === "passed" ? "passed" : "failed"}` : undefined} />;
}

const TIERS = ["At once", "On every pull request", "On every pull request", "On main and at night", "At night"];

export function RepoPage({ repo }: { repo: string }) {
  const { data, error, again } = useData<Repo[]>("repos");
  const phones = useData<Phones>("iphone", (w) => w === "iphone");
  const runs = useData<{ runs: Run[] }>(`runs?repo=${repo}&most=15`);
  const pulls = useData<Pull[]>("pulls").data ?? [];
  const [kind, setKind] = useState("minor");
  // What a release goes out without, if nobody says so: a dependency's newer version that waits to be merged.
  const updates = pulls.filter((p) => p.repo === repo && p.bot && p.state === "open").map((p) => p.title);
  const r = data?.find((x) => x.name === repo);
  if (!r || !(phones.data || phones.error))
    return data && !r ? (
      <>
        <header class="head">
          <h1>{short(repo)}</h1>
        </header>
        <Empty title="The dashboard cannot see this repository">
          It was renamed or deleted, or the dashboard's GitHub App is not allowed to see it: <Link to="/settings/github">Settings</Link>,
          Choose repositories.
        </Empty>
      </>
    ) : (
      <Waiting like="repo" error={error} again={again} />
    );
  return (
    <>
      <header class="head">
        <div>
          <h1>{short(repo)}</h1>
          <p class="small">
            <a href={`https://github.com/${repo}`}>{repo}</a>, pushed <Time at={r.pushed} />
          </p>
        </div>
        <div class="acts">
          <Act path={`repos/${repo}/reconcile`} doing="Asking GitHub…" done="Its settings are being checked against the standard.">
            Check its settings
          </Act>
          <Act
            path={`repos/${repo}/nightly`}
            doing="Starting…"
            done="The nightly starts. It is among its last runs in a moment."
            after={again}
          >
            Run the nightly now
          </Act>
        </div>
      </header>
      {phones.data && <AppSections repo={r} all={phones.data} again={phones.again} />}
      {phones.data?.apps.some((a) => a.repo === repo) && <h2 class="after-app">The repository</h2>}
      <div class="plate">
        <div class="row">
          <p class="title">{r.default}</p>
          <Status of={r.main || "none"} />
        </div>
        {r.nightly && (
          <div class="row">
            <p class="title">Nightly</p>
            {r.night_run ? (
              <Link to={`/runs/${repo}/${r.after?.state === "checking" ? r.after.run : r.night_run}`} class="plain">
                <Night repo={r} />
              </Link>
            ) : (
              <Night repo={r} />
            )}
          </div>
        )}
        {(r.releases || r.release) && (
          <div class="row">
            <div>
              <p class="title">{r.release ? r.release.tag : "No release yet"}</p>
              {r.release && (
                <p class="under">
                  <span>
                    Released <Time at={r.release.published} />
                  </span>
                  <span>{r.since ? `${r.since} ${r.since === 1 ? "commit" : "commits"} since` : "Nothing merged since"}</span>
                  <a href={r.release.url}>Its notes</a>
                </p>
              )}
              {r.releasing && (
                <p class="under">
                  <span>The next one is being made</span>
                  {!!r.making_run && <Link to={`/runs/${repo}/${r.making_run}`}>Its run</Link>}
                </p>
              )}
            </div>
            <div class="acts">
              {r.release && (
                <Act
                  path={`repos/${repo}/withdraw`}
                  body={{ tag: r.release.tag }}
                  doing="Withdrawing…"
                  done={`${r.release.tag} is withdrawn.`}
                  after={again}
                  kind="danger"
                  ask={`${r.release.tag} becomes a draft on GitHub: installers and updates see the release before it. Who has it already keeps it, and a published package stays published.`}
                >
                  Withdraw
                </Act>
              )}
              {r.releases && (
                <>
                  <select
                    class="filter"
                    aria-label="Which number goes up"
                    disabled={r.releasing}
                    value={kind}
                    onChange={(e) => setKind(e.currentTarget.value)}
                  >
                    <option value="patch">Patch</option>
                    <option value="minor">Minor</option>
                    <option value="major">Major</option>
                    <option value="pre">Pre-release</option>
                  </select>
                  <Act
                    path={`repos/${repo}/release`}
                    body={{ kind }}
                    doing="Starting…"
                    done="The release starts. It is among its last runs in a moment."
                    after={again}
                    kind="main"
                    off={r.releasing ? "A release is being made. The next one can start when it has ended." : undefined}
                    ask={`Everything on ${r.default} is checked, built and published as the next ${kind === "pre" ? "pre-release" : `${kind} version`}. A failed check publishes nothing.${updates.length ? ` Not in it, because ${updates.length === 1 ? "it is" : "they are"} not merged yet: ${updates.join("; ")}.` : ""}`}
                  >
                    {r.releasing ? "Releasing…" : "Release"}
                  </Act>
                </>
              )}
            </div>
          </div>
        )}
        {r.issues.map((i) => (
          <div class="row" key={i.number}>
            <a href={i.url}>{i.title}</a>
            <span class="small quiet">
              <Time at={i.created} />
            </span>
          </div>
        ))}
      </div>
      {!r.suites.length && r.pipeline === "standards" && (
        <section>
          <h2>Suites</h2>
          <Empty title="Its suites are not known yet">
            They are read from its first run on {r.default} that ends. After that, one can be started by itself from here.
          </Empty>
        </section>
      )}
      {r.suites.length > 0 && (
        <section>
          <h2>Suites</h2>
          <OneSuite repo={r} />
          <div class="plate">
            <table class="list suites">
              <thead>
                <tr>
                  <th>Suite</th>
                  <th>Runs</th>
                  <th class="num">Checks</th>
                  <th class="num">Takes</th>
                </tr>
              </thead>
              <tbody>
                {r.suites.map((s) => (
                  <tr key={s.name}>
                    <td>{s.name}</td>
                    <td class="quiet">{TIERS[s.tier] ?? ""}</td>
                    <td class="num">{s.tests.toLocaleString()}</td>
                    <td class="num">{lasted(s.seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {r.standard?.length > 0 ? (
        <Standard repo={r} />
      ) : (
        <section>
          <h2>Its settings and files</h2>
          <Empty title="They have not been compared with the standard yet">
            That happens every night. Check its settings, above, does it now.
          </Empty>
        </section>
      )}
      <section>
        <h2>Its last runs</h2>
        {!runs.data ? (
          runs.error ? (
            <Empty title="Its runs cannot be read">{runs.error}</Empty>
          ) : (
            <Reading rows={4} />
          )
        ) : runs.data.runs.length === 0 ? (
          <Empty title="It has not run yet">Its first push or pull request starts a run, which shows here.</Empty>
        ) : (
          <Entries>
            {runs.data.runs.map((x) => (
              <RunRow run={x} key={x.id} />
            ))}
          </Entries>
        )}
      </section>
    </>
  );
}

/** One suite by itself, on the default branch or on a pull request's. */
function OneSuite({ repo }: { repo: Repo }) {
  const pulls = (useData<Pull[]>("pulls").data ?? []).filter((p) => p.repo === repo.name && p.state === "open");
  const [what, setWhat] = useState("");
  const [ref, setRef] = useState("");
  const all = repo.suites.flatMap((s) => (s.systems?.length ? s.systems.map((x) => [s.name, x] as const) : [[s.name, ""] as const]));
  const [suite, system] = all.find((x) => x.join("@") === what) ?? all[0]!;
  return (
    <div class="plate pad one-suite">
      <label class="field">
        Run one suite
        <select aria-label="Which suite" value={`${suite}@${system}`} onChange={(e) => setWhat(e.currentTarget.value)}>
          {all.map(([s, x]) => (
            <option key={s + x} value={`${s}@${x}`}>
              {x ? `${s} on ${x}` : s}
            </option>
          ))}
        </select>
      </label>
      <label class="field">
        On the branch
        <select aria-label="On which branch" value={ref} onChange={(e) => setRef(e.currentTarget.value)}>
          <option value="">{repo.default}</option>
          {pulls.map((p) => (
            <option key={p.number} value={p.branch}>{`#${p.number} ${p.title}`}</option>
          ))}
        </select>
      </label>
      <Act
        path={`repos/${repo.name}/suite`}
        body={{ suite, system, ref }}
        doing="Starting…"
        done={`The suite ${suite} starts. It is among the runs in a moment.`}
        kind="main"
      >
        Run it
      </Act>
    </div>
  );
}

/** One thing the standard asks. What there is to say of it shows when it is pointed at, tabbed to or tapped. */
function Asked({ name, ok, says }: { name: string; ok: boolean; says: string | undefined }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const state = <Status of={ok ? "passed" : "failed"} text={name} />;
  if (!says)
    return (
      <li>
        <span class="cell">{state}</span>
      </li>
    );
  return (
    <li>
      <button
        type="button"
        class="cell"
        aria-describedby={id}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      >
        {state}
      </button>
      <span class="tip" role="tooltip" id={id}>
        {says}
      </span>
    </li>
  );
}

/** What the standard asks of a repository, and whether it is so. */
function Standard({ repo }: { repo: Repo }) {
  const good = repo.standard.filter((x) => x.ok).length;
  const pulls = [...new Set(repo.standard.filter((x) => !x.ok).flatMap((x) => x.pulls ?? []))];
  return (
    <section>
      <h2>Its settings and files</h2>
      <p class="quiet lead">
        {good === repo.standard.length
          ? "Everything is as the standard asks."
          : `${good} of ${repo.standard.length} are as the standard asks. standards puts settings right by itself; a file comes with a pull request`}
        {good < repo.standard.length && (
          <>
            {pulls.length > 0 && ": "}
            <Named repo={repo.name} text={pulls.map((n) => `#${n}`).join(", ")} pulls={pulls} />.
          </>
        )}
      </p>
      <ul class="asked">
        {repo.standard
          .toSorted((a, b) => Number(a.ok) - Number(b.ok))
          .map((x) => (
            <Asked key={x.name} name={x.name} ok={x.ok} says={x.says && x.says[0]!.toUpperCase() + x.says.slice(1)} />
          ))}
      </ul>
    </section>
  );
}
