import { useState } from "preact/hooks";
import { type Repo, type Run, useData } from "../api";
import { Link } from "../router";
import { Act, lasted, short, Status, Time, Waiting } from "../ui";
import { RunRow } from "./home";

export function ReposPage() {
  const { data, error, again } = useData<Repo[]>("repos");
  if (!data) return <Waiting error={error} again={again} />;
  const on = data.filter((r) => r.pipeline !== "none");
  const off = data.filter((r) => r.pipeline === "none");
  return (
    <>
      <header class="head">
        <h1>Repositories</h1>
      </header>
      <ul class="plate">
        {on.map((r) => (
          <li class="row" key={r.name}>
            <div>
              <Link to={`/repos/${r.name}`} class="plain title">
                {short(r.name)}
              </Link>
              <p class="under">
                {r.release ? (
                  <span>{`${r.release.tag}${r.since ? `, ${r.since} ${r.since === 1 ? "commit" : "commits"} since` : ""}`}</span>
                ) : (
                  r.releases && <span>No release yet</span>
                )}
                {r.nightly && <Status of={r.nightly} text={r.nightly === "passed" ? "Nightly passed" : "Nightly failed"} />}
                {r.pipeline === "v1" && <span>Still on version 1</span>}
                {r.open_pulls > 0 && <span>{r.open_pulls === 1 ? "1 pull request" : `${r.open_pulls} pull requests`}</span>}
              </p>
            </div>
            <Status of={r.main || "none"} />
          </li>
        ))}
      </ul>
      {off.length > 0 && (
        <section>
          <h2>Without standards</h2>
          <p class="quiet">{off.map((r) => short(r.name)).join(", ")}</p>
        </section>
      )}
    </>
  );
}

const TIERS = ["At once", "On every pull request", "On every pull request", "On main and at night", "At night"];

export function RepoPage({ repo }: { repo: string }) {
  const { data, error, again } = useData<Repo[]>("repos");
  const runs = useData<Run[]>(`runs?repo=${repo}`);
  const [kind, setKind] = useState("minor");
  const r = data?.find((x) => x.name === repo);
  if (!r)
    return data ? <p class="quiet">That repository is not among those the dashboard can read.</p> : <Waiting error={error} again={again} />;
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
          <Act path={`repos/${repo}/reconcile`} done="Its settings are being checked against the standard.">
            Check its settings
          </Act>
          <Act path={`repos/${repo}/nightly`} done="The nightly run starts." after={again}>
            Run the nightly now
          </Act>
        </div>
      </header>
      <div class="plate">
        <div class="row">
          <p class="title">{r.default}</p>
          <Status of={r.main || "none"} />
        </div>
        {r.nightly && (
          <div class="row">
            <p class="title">Nightly</p>
            {r.night_run ? (
              <Link to={`/runs/${repo}/${r.night_run}`} class="plain">
                <Status of={r.nightly} />
              </Link>
            ) : (
              <Status of={r.nightly} />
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
            </div>
            <div class="acts">
              {r.release && (
                <Act
                  path={`repos/${repo}/withdraw`}
                  body={{ tag: r.release.tag }}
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
                  <select class="filter" aria-label="Which number goes up" value={kind} onChange={(e) => setKind(e.currentTarget.value)}>
                    <option value="patch">Patch</option>
                    <option value="minor">Minor</option>
                    <option value="major">Major</option>
                    <option value="pre">Pre-release</option>
                  </select>
                  <Act
                    path={`repos/${repo}/release`}
                    body={{ kind }}
                    done="The release run starts."
                    after={again}
                    kind="main"
                    ask={`Everything on ${r.default} is checked, built and published as the next ${kind === "pre" ? "pre-release" : `${kind} version`}. A failed check publishes nothing.`}
                  >
                    Release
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
      {r.suites.length > 0 && (
        <section>
          <h2>Suites</h2>
          <div class="plate">
            <table class="list">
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
      <section>
        <h2>Its last runs</h2>
        <ul class="plate">
          {(runs.data ?? []).slice(0, 15).map((x) => (
            <RunRow run={x} key={x.id} />
          ))}
        </ul>
      </section>
    </>
  );
}
