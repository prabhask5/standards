import { useEffect, useMemo, useState } from "preact/hooks";
import { goes, type Detail, type Repo, type Run, useData } from "../api";
import { Link } from "../router";
import { Act, lasted, More, RunBody, short, Status, Time } from "../ui";
import { MODES, RunRow } from "./home";
import { Waiting } from "../loading";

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

const PAGE = 40;

/** Runs come newest first; each day is a heading over its own. */
function byDay(runs: Run[]): [string, Run[]][] {
  const today = new Date().toDateString();
  const yesterday = new Date(Date.now() - 86_400_000).toDateString();
  const out: [string, Run[]][] = [];
  for (const r of runs) {
    const at = new Date(r.created);
    const day =
      at.toDateString() === today
        ? "Today"
        : at.toDateString() === yesterday
          ? "Yesterday"
          : at.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    if (out.at(-1)?.[0] !== day) out.push([day, []]);
    out.at(-1)![1].push(r);
  }
  return out;
}

export function RunsPage() {
  const [repo, setRepo] = useState("");
  const [state, setState] = useState("");
  const [most, setMost] = useState(PAGE);
  const { data, error, again } = useData<{ total: number; runs: Run[] }>(`runs?repo=${repo}&state=${state}&most=${most}`, undefined, {
    keep: true,
  });
  useEffect(() => setMost(PAGE), [repo, state]);
  const days = useMemo(() => byDay(data?.runs ?? []), [data]);
  return (
    <>
      <header class="head">
        <h1>Runs</h1>
        <div class="acts">
          <RepoFilter value={repo} set={setRepo} />
          <select class="filter" aria-label="How they ended" value={state} onChange={(e) => setState(e.currentTarget.value)}>
            <option value="">Any result</option>
            <option value="failed">Failed</option>
            <option value="standards">Held up by standards</option>
            <option value="passed">Passed</option>
            <option value="running">Running</option>
          </select>
        </div>
      </header>
      {!data ? (
        <Waiting like="runs" error={error} again={again} />
      ) : data.runs.length === 0 ? (
        <p class="quiet">No run is like that.</p>
      ) : (
        <>
          {days.map(([day, runs]) => (
            <section class="day" key={day}>
              <h2>{day}</h2>
              <ul class="plate entries">
                {runs.map((r) => (
                  <RunRow run={r} key={r.repo + r.id} />
                ))}
              </ul>
            </section>
          ))}
          <More shown={data.runs.length} total={data.total} more={() => setMost((n) => Math.max(n, data.runs.length + PAGE))} />
        </>
      )}
    </>
  );
}

export function RunPage({ repo, id }: { repo: string; id: string }) {
  const { data: r, error, again, put } = useData<Detail>(`runs/${repo}/${id}`, (w) => w === `run:${repo}/${id}`, { going: goes });
  if (!r) return <Waiting like="run" error={error} again={again} />;
  const live = goes(r);
  const acted = (now: Run) => {
    put(({ jobs, failures, flakes, broken }) => ({ jobs, failures, flakes, broken, ...now }));
    again();
  };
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
        <div class="deck">
          <div class="states">
            <Status of={r.stopping ? "stopping" : r.state} />
            {r.ended && (
              <span class="small quiet">{`${lasted((new Date(r.ended).getTime() - new Date(r.created).getTime()) / 1000)}, ${Math.round(r.minutes ?? 0)} runner minutes`}</span>
            )}
          </div>
          <div class="acts">
            {live ? (
              <Act
                path={`${at}/cancel`}
                doing="Cancelling…"
                done="It is being cancelled."
                off={r.stopping ? "It is being cancelled" : undefined}
                after={acted}
                ask="Its jobs stop where they are. It can be run again."
                kind="danger"
              >
                Cancel run
              </Act>
            ) : (
              <>
                <Act path={`${at}/rerun`} doing="Asking GitHub…" done="All of it runs again." after={acted}>
                  Run everything again
                </Act>
                {r.state !== "passed" && (
                  <Act path={`${at}/rerun-failed`} doing="Asking GitHub…" done="The failed jobs run again." after={acted} kind="main">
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
