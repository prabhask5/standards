import { type Need, type Repo, type Run, useData, type Week } from "../api";
import { Link } from "../router";
import { Act, lasted, short, Status, Time, Waiting } from "../ui";

export interface Home {
  needs: Need[];
  going: Run[];
  repos: Repo[];
  week: Week[];
  synced: string;
}

const KIND: Record<Need["kind"], string> = { merge: "ready", red: "failed", release: "failed", nightly: "failed", standards: "standards" };

function headline(needs: number, first: boolean): string {
  if (first) return "Nothing is watched yet";
  if (!needs) return "The line is clear";
  return needs === 1 ? "One thing needs you" : `${needs} things need you`;
}

export function HomePage() {
  const { data, error, again } = useData<Home>("home");
  if (!data) return <Waiting error={error} again={again} />;
  const watched = data.repos.filter((r) => r.pipeline !== "none");
  const red = watched.filter((r) => r.main === "failed").length;
  const week = data.week.at(-1);
  return (
    <>
      <header class="head">
        <div>
          <h1>{headline(data.needs.length, !watched.length)}</h1>
          <p>
            {!watched.length
              ? "The repositories that call standards show here once GitHub has been read."
              : red
                ? `Main is red in ${red} of ${watched.length} repositories.`
                : `Main is green in all ${watched.length} repositories.`}
            {week?.main != null && ` This week ${Math.round(week.main * 100)}% of main's runs passed.`}
          </p>
        </div>
        <p class="small quiet">
          Read <Time at={data.synced} />
        </p>
      </header>
      {data.needs.length > 0 && (
        <ul class="plate">
          {data.needs.map((n) => (
            <li class="row" key={n.link + n.kind}>
              <div>
                <Link to={n.link} class="plain title">
                  {n.title}
                </Link>
                <p class="under">
                  <span>{short(n.repo) + (n.pull ? ` #${n.pull.number}` : "")}</span>
                  <Status of={KIND[n.kind]} text={n.text} />
                  <Time at={n.at} />
                </p>
              </div>
              <div class="acts">
                {n.kind === "merge" && n.pull ? (
                  <Act
                    path={`pulls/${n.repo}/${n.pull.number}/merge`}
                    done={`Merged ${short(n.repo)} #${n.pull.number}.`}
                    after={again}
                    kind="main"
                  >
                    Merge
                  </Act>
                ) : (
                  <Link to={n.link} class="button">
                    {n.kind === "standards" ? "Decide" : "See what failed"}
                  </Link>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <section>
        <h2>Running now</h2>
        {data.going.length === 0 ? (
          <p class="quiet">Nothing is running.</p>
        ) : (
          <ul class="plate">
            {data.going.map((r) => (
              <RunRow run={r} key={r.id} />
            ))}
          </ul>
        )}
      </section>
      {watched.length > 0 && (
        <section>
          <h2>Main, everywhere</h2>
          <ul class="plate">
            {watched.map((r) => (
              <li class="row" key={r.name}>
                <div>
                  <Link to={`/repos/${r.name}`} class="plain title">
                    {short(r.name)}
                  </Link>
                  <p class="under">
                    <span>
                      Pushed <Time at={r.pushed} />
                    </span>
                    {r.open_pulls > 0 && <span>{r.open_pulls === 1 ? "1 pull request" : `${r.open_pulls} pull requests`}</span>}
                  </p>
                </div>
                <Link to={r.main_run ? `/runs/${r.name}/${r.main_run}` : `/repos/${r.name}`} class="plain">
                  <Status of={r.main || "none"} />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

export const MODES: Record<string, string> = { pr: "Pull request", main: "Main", nightly: "Nightly", release: "Release" };

export function RunRow({ run }: { run: Run }) {
  const long = ((run.ended ? new Date(run.ended).getTime() : Date.now()) - new Date(run.created).getTime()) / 1000;
  return (
    <li class="row">
      <div>
        <Link to={`/runs/${run.repo}/${run.id}`} class="plain title">
          {run.title}
        </Link>
        <p class="under">
          <span>{short(run.repo)}</span>
          <span>{run.mode === "pr" && run.pull ? `Pull request #${run.pull}` : MODES[run.mode]}</span>
          <Time at={run.created} />
          <span>{lasted(long)}</span>
          {run.recorded && <span>{`${(run.tests ?? 0).toLocaleString()} checks`}</span>}
        </p>
      </div>
      <Status of={run.state} text={run.failed ? `${run.failed} failed` : undefined} />
    </li>
  );
}
