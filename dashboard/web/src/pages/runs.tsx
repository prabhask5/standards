import { useState } from "preact/hooks";
import { type Detail, type Repo, type Run, useData } from "../api";
import { Link } from "../router";
import { Act, lasted, RunBody, short, Status, Time, Waiting } from "../ui";
import { MODES, RunRow } from "./home";

export function RepoFilter({ value, set, all = "Every repository" }: { value: string; set: (v: string) => void; all?: string }) {
  const { data } = useData<Repo[]>("repos");
  return (
    <select class="filter" aria-label="Repository" value={value} onChange={(e) => set(e.currentTarget.value)}>
      <option value="">{all}</option>
      {(data ?? [])
        .filter((r) => r.pipeline !== "none")
        .map((r) => r.name)
        .sort()
        .map((r) => (
          <option key={r} value={r}>
            {short(r)}
          </option>
        ))}
    </select>
  );
}

export function RunsPage() {
  const [repo, setRepo] = useState("");
  const [state, setState] = useState("");
  const { data, error, again } = useData<Run[]>(`runs?repo=${repo}&state=${state}`);
  return (
    <>
      <header class="head">
        <h1>Runs</h1>
        <div class="acts">
          <RepoFilter value={repo} set={setRepo} />
          <select class="filter" aria-label="How they ended" value={state} onChange={(e) => setState(e.currentTarget.value)}>
            <option value="">However they ended</option>
            <option value="failed">Failed</option>
            <option value="standards">Held up by standards</option>
            <option value="passed">Passed</option>
            <option value="running">Running</option>
          </select>
        </div>
      </header>
      {!data ? (
        <Waiting error={error} again={again} />
      ) : data.length === 0 ? (
        <p class="quiet">No run is like that.</p>
      ) : (
        <ul class="plate">
          {data.map((r) => (
            <RunRow run={r} key={r.id} />
          ))}
        </ul>
      )}
    </>
  );
}

export function RunPage({ repo, id }: { repo: string; id: string }) {
  const { data: r, error, again } = useData<Detail>(`runs/${repo}/${id}`, (w) => w === `run:${repo}/${id}` || w === `repo:${repo}`);
  if (!r) return <Waiting error={error} again={again} />;
  const live = r.state === "running" || r.state === "queued";
  const at = `runs/${repo}/${id}`;
  return (
    <>
      <header class="head">
        <div>
          <h1>{r.title}</h1>
          <p class="small">
            <a href={r.url}>{`${short(repo)}, ${MODES[r.mode]!.toLowerCase()}`}</a>
            {r.pull && (
              <>
                {" for "}
                <Link to={`/pulls/${repo}/${r.pull}`}>{`#${r.pull}`}</Link>
              </>
            )}
            {" at "}
            <code>{r.commit.slice(0, 7)}</code>, <Time at={r.created} />
            {r.attempt > 1 && `, attempt ${r.attempt}`}
          </p>
        </div>
      </header>
      <div class="plate">
        <div class="row">
          <div class="acts">
            <Status of={r.state} />
            {r.ended && (
              <span class="small quiet">{`${lasted((new Date(r.ended).getTime() - new Date(r.created).getTime()) / 1000)}, ${Math.round(r.minutes ?? 0)} runner minutes`}</span>
            )}
          </div>
          <div class="acts">
            {live ? (
              <Act
                path={`${at}/cancel`}
                done="It is being cancelled."
                after={again}
                ask="Its jobs stop where they are. It can be run again."
                kind="danger"
              >
                Cancel run
              </Act>
            ) : (
              <>
                <Act path={`${at}/rerun`} done="All of it runs again." after={again}>
                  Run everything again
                </Act>
                {r.state !== "passed" && (
                  <Act path={`${at}/rerun-failed`} done="The failed jobs run again." after={again} kind="main">
                    Run failed jobs again
                  </Act>
                )}
              </>
            )}
          </div>
        </div>
      </div>
      <RunBody run={r} />
    </>
  );
}
