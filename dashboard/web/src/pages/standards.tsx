import { type Run, useData } from "../api";
import { Act, Dotted, Empty, Entries, Entry, Status, Time } from "../ui";
import { RunRow } from "./home";
import { Waiting } from "../loading";

interface Channel {
  tag: string;
  commit: string;
  behind: number;
  past: { sha: string; title: string; pull?: number; at: string; current: boolean; newer: boolean }[];
}
interface Standards {
  channel: Channel | null;
  incidents: Run[];
  repos: Record<string, number>;
  repository: string;
}

/** How many of them began in the seven days the metrics compare with those before. */
const week = (runs: Run[]) => runs.filter((r) => Date.now() - +new Date(r.created) < 7 * 86_400_000).length || "None";

export function StandardsPage() {
  const { data, error, again } = useData<Standards>("standards");
  if (!data) return <Waiting like="standards" error={error} again={again} />;
  const c = data.channel;
  return (
    <>
      <header class="head">
        <div>
          <h1>Standards</h1>
          <p>
            {data.repos.standards
              ? `${data.repos.standards} ${data.repos.standards === 1 ? "repository runs" : "repositories run"} the version the tag ${c?.tag ?? "v2"} points at`
              : "No repository calls standards yet"}
            {data.repos.v1 ? `, ${data.repos.v1} still the one before.` : "."}{" "}
            {c && (c.behind ? `Main is ${c.behind} ${c.behind === 1 ? "commit" : "commits"} ahead of it.` : "It is main's last commit.")}
          </p>
        </div>
      </header>
      <section>
        <h2>Runs it held up</h2>
        {data.incidents.length === 0 ? (
          <Empty title="None on record">
            A run counts here when it ended for a reason its repository could not fix: a download, a machine, GitHub itself.
          </Empty>
        ) : (
          <>
            <p class="quiet lead">{`${week(data.incidents)} in the last seven days. A run counts here, and in the metrics, when nothing of its repository failed.`}</p>
            <Entries>
              {data.incidents.map((r) => (
                <RunRow run={r} key={r.id} />
              ))}
            </Entries>
          </>
        )}
      </section>
      {!c && (
        <section>
          <h2>The version of standards in use</h2>
          <Empty title="The tag every repository follows cannot be read">
            {data.repository
              ? `The dashboard looked for it in ${data.repository}. If its GitHub App may not see that repository, allow it under Settings, Choose repositories.`
              : "No repository that calls standards has been read yet, so it is not known where standards itself is."}
          </Empty>
        </section>
      )}
      {c && (
        <section>
          <h2>The version of standards in use</h2>
          <p class="quiet lead">
            {`These are commits of the standards repository itself. Every repository's CI runs the one marked “In use”, which the tag ${c.tag} points at. A merge into standards moves it forward by itself once it is tested. If a new version breaks CI, go back to an earlier one here.`}
          </p>
          <Entries>
            {c.past.map((x) => (
              <Entry
                key={x.sha}
                to={x.pull ? `/pulls/${data.repository}/${x.pull}` : undefined}
                href={`https://github.com/${data.repository}/commit/${x.sha}`}
                title={x.title}
                lines={[
                  <Dotted>
                    {x.pull ? (
                      <a href={`https://github.com/${data.repository}/commit/${x.sha}`}>
                        <code>{x.sha.slice(0, 7)}</code>
                      </a>
                    ) : (
                      <code>{x.sha.slice(0, 7)}</code>
                    )}
                    <>
                      Merged <Time at={x.at} />
                    </>
                  </Dotted>,
                ]}
                state={
                  <Status
                    of={x.current ? "passed" : "none"}
                    text={x.current ? "In use" : x.newer ? "Newer, not in use yet" : "Earlier version"}
                  />
                }
                act={
                  <Act
                    path="standards/channel"
                    body={{ commit: x.sha }}
                    doing="Moving…"
                    done={`Every repository's CI runs ${x.sha.slice(0, 7)} from its next run on.`}
                    after={again}
                    off={x.current ? "It is in use" : undefined}
                    ask={
                      x.newer
                        ? `From its next run on, every repository's CI runs standards at ${x.sha.slice(0, 7)}, “${x.title}”, though that version's own tests may not have finished.`
                        : `From its next run on, every repository's CI runs standards as it was at ${x.sha.slice(0, 7)}, “${x.title}”. Your repositories' own code is not touched. The next merge into standards moves forward again, so fix what was wrong there first.`
                    }
                  >
                    Use this version
                  </Act>
                }
              />
            ))}
          </Entries>
        </section>
      )}
    </>
  );
}
