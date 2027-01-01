import { goes, type Need, type Repo, type Run, type Signing, useData, useLine, type Week } from "../api";
import { Link } from "../router";
import { Act, Dotted, Empty, Entries, Entry, lasted, short, Status, Time, took } from "../ui";
import { type FirstRead, Waiting } from "../loading";
import words from "../words.json";
import { daysLeft, Signs } from "./iphone";

export interface Home {
  needs: Need[];
  going: Run[];
  /** iPhone apps that are being signed. */
  signing: Signing[];
  repos: Repo[];
  week: Week[];
  synced: string;
  /** Why GitHub's webhooks do not arrive, where they do not. */
  deaf?: string;
  /** Only while GitHub is read for the first time. */
  first?: FirstRead;
}

const KIND: Record<Need["kind"], string> = {
  merge: "ready",
  red: "failed",
  release: "failed",
  nightly: "failed",
  standards: "standards",
  apple: "failed",
  app: "ready",
  renew: "none",
  person: "due",
  review: "due",
};

function headline(needs: number, first: boolean): string {
  if (first) return "Nothing is watched yet";
  if (!needs) return "The line is clear";
  return needs === 1 ? "One thing needs you" : `${needs} things need you`;
}

const FRESH = 7 * 60_000; // GitHub is read whole every five minutes, and asked for changes far more often

/** Whether what is on the page is how GitHub has it. */
function Now({ synced }: { synced: string }) {
  const line = useLine();
  if (!line) return <Status of="queued" text="Connecting again" />;
  if (Date.now() - new Date(synced).getTime() < FRESH) return <Status of="passed" text="Live" />;
  return (
    <p class="small quiet">
      GitHub was last read <Time at={synced} />
    </p>
  );
}

/** Read again when anything on it changes, and when GitHub was read: it says how current it is. */
export const useHome = () => useData<Home>("home", (w) => /^(pull|run|repo):|^(github|first|iphone)$/.test(w));

export function HomePage() {
  const { data, error, again } = useHome();
  if (!data) return <Waiting like="home" error={error} again={again} />;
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
            {week?.main != null && ` Since Monday ${Math.round(week.main * 100)}% of main's runs passed.`}
          </p>
        </div>
        <Now synced={data.synced} />
      </header>
      {data.deaf && (
        <p class="note">
          {data.deaf} Until then GitHub is asked every few seconds instead. <Link to="/settings/github">Settings</Link>
        </p>
      )}
      {data.needs.length > 0 && (
        <Entries>
          {data.needs.map((n) => (
            <Entry
              key={n.link + n.kind}
              {...(n.link === "/" ? {} : { to: n.link })}
              title={n.title}
              lines={[
                n.repo
                  ? short(n.repo) + (n.pull ? ` #${n.pull.number}` : "")
                  : n.kind === "person"
                    ? "iPhone apps"
                    : "For every iPhone app",
                n.days !== undefined && daysLeft(n.days),
              ]}
              state={<Status of={KIND[n.kind]} text={n.text} />}
              when={n.days === undefined && <Time at={n.at} />}
              act={
                n.kind === "app" || n.kind === "renew" ? (
                  <Link to="/apps" class={`button ${n.kind === "app" ? "main" : ""}`}>
                    Install
                  </Link>
                ) : n.kind === "person" ? (
                  <Link to={n.link} class="button main">
                    See it
                  </Link>
                ) : n.url ? (
                  <a class="button" href={n.url}>
                    Open Apple
                  </a>
                ) : n.kind === "merge" && n.pull ? (
                  <Act
                    path={`pulls/${n.repo}/${n.pull.number}/merge`}
                    body={{ commit: n.pull.commit }}
                    doing="Merging…"
                    off={n.pull.merge === "checking" ? "GitHub is working out whether it can be merged" : undefined}
                    done={`Merged ${short(n.repo)} #${n.pull.number}.`}
                    after={again}
                    kind="main"
                  >
                    Merge
                  </Act>
                ) : (
                  <Link to={n.link} class="button">
                    {n.kind === "standards" || n.kind === "review" ? "Decide" : "See what failed"}
                  </Link>
                )
              }
            />
          ))}
        </Entries>
      )}
      <section>
        <h2>Running now</h2>
        {data.going.length + data.signing.length === 0 ? (
          <Empty title="Nothing" />
        ) : (
          <Entries>
            {data.signing.map((s) => (
              <Entry
                key={s.name}
                to={s.link}
                title={`Signing ${s.name}`}
                lines={[
                  short(s.repo),
                  <>
                    {s.making.state === "waiting" ? "Asked for" : "Began"} <Time at={s.making.at} />
                  </>,
                ]}
                state={<Signs it={s.making} />}
              />
            ))}
            {data.going.map((r) => (
              <RunRow run={r} key={r.id} />
            ))}
          </Entries>
        )}
      </section>
      {watched.length > 0 && (
        <section>
          <h2>Main, everywhere</h2>
          <Entries>
            {watched.map((r) => (
              <Entry
                key={r.name}
                to={`/repos/${r.name}`}
                title={short(r.name)}
                lines={[
                  <>
                    Pushed <Time at={r.pushed} />
                  </>,
                  r.open_pulls > 0 && (r.open_pulls === 1 ? "1 pull request" : `${r.open_pulls} pull requests`),
                ]}
                state={
                  <Link to={r.main_run ? `/runs/${r.name}/${r.main_run}` : `/repos/${r.name}`} class="plain">
                    <Status of={r.main || "none"} />
                  </Link>
                }
              />
            ))}
          </Entries>
        </section>
      )}
    </>
  );
}

export const MODES: Record<string, string> = words.mode;

/** How a run stands, in one word: also what GitHub calls queued and is not waiting for a machine. */
export const standing = (r: Run) =>
  r.stopping ? "stopping" : r.adding && goes(r) ? "passed" : r.held && r.state === "queued" ? "held" : r.ours ? "standards" : r.state;

/** What to say of a run's pull request behind its number: that it was closed, or merged while the run still goes on. */
export const became = (r: Run) => (r.pull_is && (r.pull_is === "closed" || goes(r)) ? `, ${r.pull_is}` : "");

export function RunRow({ run }: { run: Run }) {
  const long = took(run);
  const live = goes(run);
  const checks = (run.tests ?? 0).toLocaleString();
  return (
    <Entry
      to={`/runs/${run.repo}/${run.id}`}
      title={run.title}
      lines={[
        <Dotted>
          {short(run.repo)}
          {run.mode === "pr" && run.pull ? `Pull request #${run.pull}${became(run)}` : run.checks ? "Check of a nightly" : MODES[run.mode]}
        </Dotted>,
        run.state === "queued" ? (
          <>
            Asked for <Time at={run.created} />, not started yet
          </>
        ) : run.adding && live ? (
          <>
            Started <Time at={run.created} />, and only its report is to come
          </>
        ) : (
          <>
            Started <Time at={run.created} />, {live ? "running" : "ran"} for {lasted(long)}
            {run.recorded && `, with ${checks} ${checks === "1" ? "check" : "checks"}`}
          </>
        ),
      ]}
      state={<Status of={standing(run)} text={run.failed && !run.ours ? `${run.failed} failed` : undefined} />}
    />
  );
}
