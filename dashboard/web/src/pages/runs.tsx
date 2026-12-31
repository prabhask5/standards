import { useEffect, useMemo, useState } from "preact/hooks";
import { type After, goes, type Detail, type Repo, type Run, useData } from "../api";
import { Link, useAsked } from "../router";
import { Act, Asking, Empty, Entries, lasted, More, Named, RunBody, short, Status, Time, took, useSteady } from "../ui";
import { became, MODES, RunRow, standing } from "./home";
import { Waiting } from "../loading";

export function RepoFilter({
  value,
  set,
  all = "Every repository",
  of,
}: {
  value: string;
  set: (v: string) => void;
  all?: string;
  /** Which there are to choose from, where it is not those standards runs in. */
  of?: string[];
}) {
  const { data } = useData<Repo[]>("repos");
  const names = of ?? (data ?? []).filter((r) => r.pipeline !== "none").map((r) => r.name);
  return (
    <select class="filter" aria-label="Repository" value={value} onChange={(e) => set(e.currentTarget.value)}>
      <option value="">{all}</option>
      {[...new Set(value ? [value, ...names] : names)].sort().map((r) => (
        <option key={r} value={r}>
          {short(r)}
        </option>
      ))}
    </select>
  );
}

const PAGE = 40;
const ENDED: Record<string, string> = { failed: "failed", standards: "was held up by standards", passed: "passed", running: "is running" };

/** What comes newest first, with each day as a heading over its own. */
export function byDay<T>(all: T[], when: (x: T) => string): [string, T[]][] {
  const today = new Date().toDateString();
  const yesterday = new Date(Date.now() - 86_400_000).toDateString();
  const out: [string, T[]][] = [];
  for (const x of all) {
    const at = new Date(when(x));
    const day =
      at.toDateString() === today
        ? "Today"
        : at.toDateString() === yesterday
          ? "Yesterday"
          : at.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    if (out.at(-1)?.[0] !== day) out.push([day, []]);
    out.at(-1)![1].push(x);
  }
  return out;
}

export function RunsPage() {
  const [repo, setRepo] = useAsked("repo");
  const [state, setState] = useAsked("state");
  const [most, setMost] = useState(PAGE);
  const { data, error, again, old } = useData<{ total: number; runs: Run[] }>(`runs?repo=${repo}&state=${state}&most=${most}`, undefined, {
    keep: true,
  });
  useEffect(() => setMost(PAGE), [repo, state]);
  const runs = useSteady(
    data?.runs,
    (r) => `${r.repo}/${r.id}`,
    `${repo} ${state}`,
    (n) => (n === 1 ? "1 new run." : `${n} new runs.`),
  );
  const days = useMemo(() => byDay(runs ?? [], (r) => r.created), [runs?.map((r) => r.id).join(), data]);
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
      ) : (
        <Asking {...{ old, error, again }}>
          {data.runs.length === 0 &&
            (repo || state ? (
              <Empty title="No run is like that">
                {`None of the last runs${repo ? ` of ${short(repo)}` : ""} ${ENDED[state] ?? "is here"}. Choose another repository or result above.`}
              </Empty>
            ) : (
              <Empty title="No run has been seen yet">
                Every CI run of your repositories shows here, from the first push or pull request on.
              </Empty>
            ))}
          {days.map(([day, runs]) => (
            <section class="day" key={day}>
              <h2>{day}</h2>
              <Entries>
                {runs.map((r) => (
                  <RunRow run={r} key={r.repo + r.id} />
                ))}
              </Entries>
            </section>
          ))}
          <More shown={data.runs.length} total={data.total} more={() => setMost((n) => Math.max(n, data.runs.length + PAGE))} busy={old} />
        </Asking>
      )}
    </>
  );
}

/** What became of a night that failed: its suites have to pass on newer code. */
function AfterNight({ repo, night, after: a, done }: { repo: string; night: number; after: After; done: () => void }) {
  const run = (id: number, says: string) => <Link to={`/runs/${repo}/${id}`}>{says}</Link>;
  return (
    <div class="deck">
      <div>
        {a.state === "fixed" ? (
          <Status of="passed" text="Nightly fixed" />
        ) : a.state === "checking" ? (
          <Status of="running" text="Checking the fix" />
        ) : a.state === "standards" ? (
          <Status of="standards" text="standards has to mend it" />
        ) : (
          <Status of={a.held ? "standards" : "failed"} text={`Still to pass: ${a.left.filter((x) => !a.ours?.includes(x)).join(", ")}`} />
        )}
        <p class="under">
          {a.state === "fixed" && "Everything that failed has passed on newer code. "}
          {a.state === "checking" && <>What is left of it runs again on main: {a.left.join(", ")}. </>}
          {a.state === "failed" &&
            (a.held
              ? "Nothing new failed, but standards could not finish the check. "
              : a.off || "A merge that can matter to it has it checked by itself. ")}
          {a.state !== "fixed" &&
            !!a.run &&
            a.run !== night &&
            run(a.run, a.state === "checking" ? "Watch the check" : "See the last check")}
        </p>
        {!!a.ours?.length && (
          <p class="under">
            {`${a.ours.join(", ")} ${a.ours.length > 1 ? "pass" : "passes"} with the version of standards from the last green night, on the same commit.`}{" "}
            So it is not this repository's failure, and it is checked again by itself once standards has mended it.
          </p>
        )}
        {a.fixed.map((x) => (
          <p class="under" key={x.suite}>
            {x.suite} has passed since: {run(x.run, "the run that proved it")}
          </p>
        ))}
        {a.gone.map((x) => (
          <p class="under" key={x}>
            {x} is no longer a suite of this repository, so there is nothing left to prove for it.
          </p>
        ))}
      </div>
      {a.state === "failed" && (
        <Act
          path={`repos/${repo}/fix`}
          doing="Starting…"
          done="The check starts. It is among the runs in a moment."
          off={a.off}
          after={done}
          kind="main"
        >
          Check the fix
        </Act>
      )}
    </div>
  );
}

export function RunPage({ repo, id }: { repo: string; id: string }) {
  const { data: r, error, gone, again, put } = useData<Detail>(`runs/${repo}/${id}`, (w) => w === `run:${repo}/${id}`, { going: goes });
  if (!r) return <Waiting like="run" error={error} again={again} gone={gone && "This run is gone"} />;
  const live = goes(r);
  const acted = (now: Run) => {
    put(({ pulls, jobs, failures, flakes, broken }) => ({ pulls, jobs, failures, flakes, broken, ...now }));
    again();
  };
  const at = `runs/${repo}/${id}`;
  return (
    <>
      <header class="head">
        <div>
          <h1>
            <Named repo={repo} text={r.title} pulls={r.pulls} />
          </h1>
          <p class="small">
            <a href={r.url}>{`${short(repo)}, ${r.checks ? "the check" : MODES[r.mode]!.toLowerCase()}`}</a>
            {r.checks && (
              <>
                {" of "}
                <Link to={`/runs/${repo}/${r.checks}`}>the nightly that failed</Link>
              </>
            )}
            {r.pull && (
              <>
                {" for "}
                <Link to={`/pulls/${repo}/${r.pull}`}>{`#${r.pull}`}</Link>
                {became(r) && `${became(r)},`}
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
            <Status of={standing(r)} />
            {r.ended && r.jobs.length > 0 && (
              <span class="small quiet">{`${lasted(took(r))}, ${Math.round(r.minutes ?? 0)} runner minutes${r.attempt > 1 ? " with the attempts before" : ""}`}</span>
            )}
            {r.adding && live && <span class="small quiet">Every suite passed. Only its report is to come.</span>}
            {r.again && <span class="small quiet">What is missing is started again by itself.</span>}
          </div>
          <div class="acts">
            {r.adding && live ? null : live ? (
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
                {r.state !== "passed" && r.jobs.length > 0 && (
                  <Act
                    path={`${at}/rerun-failed`}
                    doing="Asking GitHub…"
                    done="The failed jobs run again."
                    after={acted}
                    kind={r.after ? undefined : "main"}
                  >
                    Run failed jobs again
                  </Act>
                )}
              </>
            )}
          </div>
        </div>
        {r.after && <AfterNight repo={repo} night={r.id} after={r.after} done={again} />}
      </div>
      <RunBody run={r} />
    </>
  );
}
