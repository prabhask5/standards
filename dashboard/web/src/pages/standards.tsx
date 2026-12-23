import { type Run, useData } from "../api";
import { Act, Time, Waiting } from "../ui";
import { RunRow } from "./home";

interface Channel {
  tag: string;
  commit: string;
  behind: number;
  past: { sha: string; title: string; at: string; current: boolean; newer: boolean }[];
}
interface Standards {
  channel: Channel | null;
  incidents: Run[];
  repos: Record<string, number>;
  repository: string;
}

export function StandardsPage() {
  const { data, error, again } = useData<Standards>("standards");
  if (!data) return <Waiting error={error} again={again} />;
  const c = data.channel;
  return (
    <>
      <header class="head">
        <div>
          <h1>Standards</h1>
          <p>
            {`${data.repos.standards ?? 0} repositories run the version the tag ${c?.tag ?? "v2"} points at`}
            {data.repos.v1 ? `, ${data.repos.v1} still the one before.` : "."}{" "}
            {c && (c.behind ? `Main is ${c.behind} ${c.behind === 1 ? "commit" : "commits"} ahead of it.` : "It is main's last commit.")}
          </p>
        </div>
      </header>
      <section>
        <h2>Runs it held up</h2>
        {data.incidents.length === 0 ? (
          <p class="quiet">None on record. A run counts here when it ended for a reason its repository could not fix.</p>
        ) : (
          <ul class="plate">
            {data.incidents.map((r) => (
              <RunRow run={r} key={r.id} />
            ))}
          </ul>
        )}
      </section>
      {c && (
        <section>
          <h2>What every repository runs</h2>
          <ul class="plate">
            {c.past.map((x) => (
              <li class="row" key={x.sha}>
                <div>
                  <a class="plain title" href={`https://github.com/${data.repository}/commit/${x.sha}`}>
                    {x.title}
                  </a>
                  <p class="under">
                    <code>{x.sha.slice(0, 7)}</code>
                    <Time at={x.at} />
                  </p>
                </div>
                {x.current ? (
                  <strong class="small">In use</strong>
                ) : (
                  <Act
                    path="standards/channel"
                    body={{ commit: x.sha }}
                    done={`${c.tag} is at ${x.sha.slice(0, 7)}.`}
                    after={again}
                    ask={
                      x.newer
                        ? "Every repository runs this commit from its next run on, though its own checks may not have finished."
                        : "Every repository goes back to this commit from its next run on. The next merge into standards moves it forward again, so fix what was wrong there first."
                    }
                  >
                    {x.newer ? "Move forward to this" : "Go back to this"}
                  </Act>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
