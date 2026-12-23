import { useState } from "preact/hooks";
import { type Pull, type PullPage, type Said, useData } from "../api";
import { Diff } from "../diff";
import { Act, Dotted, Entry, Prose, RunBody, short, Status, Time } from "../ui";
import { Waiting } from "../loading";

export function PullsPage() {
  const { data, error, again } = useData<Pull[]>("pulls");
  const [who, setWho] = useState<"all" | "people" | "bots">("all");
  if (!data) return <Waiting like="pulls" error={error} again={again} />;
  const shown = data.filter((p) => who === "all" || p.bot === (who === "bots"));
  return (
    <>
      <header class="head">
        <h1>Pull requests</h1>
        <select class="filter" aria-label="Whose" value={who} onChange={(e) => setWho(e.currentTarget.value as typeof who)}>
          <option value="all">Everyone's</option>
          <option value="people">People's and agents'</option>
          <option value="bots">Dependency updates</option>
        </select>
      </header>
      {shown.length === 0 ? (
        <p class="quiet">No pull request is open.</p>
      ) : (
        <ul class="plate entries">
          {shown.map((p) => (
            <Entry
              key={p.repo + p.number}
              to={`/pulls/${p.repo}/${p.number}`}
              title={p.title}
              lines={[
                <>
                  {`${short(p.repo)} #${p.number}`}, opened <Time at={p.created} /> by {p.author}
                </>,
              ]}
              state={
                <>
                  <Status of={p.merge} />
                  {p.review === "due" && <Status of="due" />}
                </>
              }
              act={<Merge p={p} again={again} />}
            />
          ))}
        </ul>
      )}
    </>
  );
}

// Why a pull request cannot be merged now.
const NOT_YET: Record<string, string> = {
  conflicts: "It conflicts with its base",
  failing: "Its CI failed",
  behind: "It is behind its base",
  waiting: "Its CI is running",
  standards: "Standards could not finish its CI",
  draft: "It is a draft",
};

/** Always in its place, and greyed out while the pull request cannot be merged. */
function Merge({ p, again }: { p: Pull; again: () => void }) {
  return (
    <Act
      path={`pulls/${p.repo}/${p.number}/merge`}
      done={`Merged ${short(p.repo)} #${p.number}.`}
      after={again}
      kind="main"
      off={p.merge === "ready" ? undefined : (NOT_YET[p.merge] ?? "It cannot be merged yet")}
    >
      Merge
    </Act>
  );
}

type Tab = "talk" | "ci" | "diff";

export function PullPageView({ repo, number }: { repo: string; number: string }) {
  const { data, error, again } = useData<PullPage>(
    `pulls/${repo}/${number}`,
    (w) => w === `pull:${repo}#${number}` || w.startsWith(`run:${repo}/`),
  );
  const [tab, setTab] = useState<Tab>("talk");
  if (!data) return <Waiting like="pull" error={error} again={again} />;
  const p = data.pull;
  const at = `pulls/${repo}/${number}`;
  const failed = data.run?.failures.length ?? 0;
  const tabs: [Tab, string][] = [
    ["talk", "Conversation"],
    ["ci", failed ? `CI, ${failed} failed` : "CI"],
    ["diff", `${p.files} changed ${p.files === 1 ? "file" : "files"}`],
  ];
  return (
    <>
      <header class="head">
        <div>
          <h1>{p.title}</h1>
          <p class="small">
            <a href={p.url}>{`${short(repo)} #${number}`}</a> by {p.author}, from <code>{p.branch}</code>, opened <Time at={p.created} />
          </p>
        </div>
      </header>
      <div class="plate">
        <div class="deck">
          <div class="states">
            <Status of={p.state === "open" ? p.merge : p.state} />
            {p.state === "open" && (
              <Status of={p.review === "none" ? "queued" : p.review} text={p.review === "none" ? "No agent has reviewed it" : undefined} />
            )}
          </div>
          <PullActs p={p} at={at} again={again} />
        </div>
      </div>
      <div class="tabs" role="tablist">
        {tabs.map(([id, name]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>
            {name}
          </button>
        ))}
      </div>
      {tab === "talk" && <Talk body={data.body} talk={data.talk} />}
      {tab === "ci" && (data.run ? <RunBody run={data.run} /> : <p class="quiet">There is no run for the last commit yet.</p>)}
      {tab === "diff" && <Diff at={at} />}
    </>
  );
}

function PullActs({ p, at, again }: { p: Pull; at: string; again: () => void }) {
  if (p.state === "merged")
    return (
      <div class="acts">
        <Act
          path={`${at}/revert`}
          done="A pull request that takes it back is open."
          after={again}
          ask="This opens a pull request that undoes the change. Nothing changes until that one is merged."
        >
          Revert
        </Act>
        <Drop p={p} at={at} again={again} />
      </div>
    );
  if (p.state === "closed")
    return (
      <div class="acts">
        <Act path={`${at}/reopen`} done="Reopened." after={again}>
          Reopen
        </Act>
        <Drop p={p} at={at} again={again} />
      </div>
    );
  return (
    <div class="acts">
      <Act path={`${at}/close`} done="Closed." after={again} ask="It can be reopened for as long as its branch is there." kind="danger">
        Close
      </Act>
      {(p.merge === "failing" || p.merge === "standards") && (
        <Act path={`${at}/rerun`} done="The failed jobs run again." after={again}>
          Run failed jobs again
        </Act>
      )}
      {p.merge === "behind" && (
        <Act path={`${at}/update`} done="The branch is being updated." after={again}>
          Update branch
        </Act>
      )}
      {p.merge === "standards" && (
        <Act
          path={`${at}/merge-anyway`}
          done="Merged."
          after={again}
          ask="Nothing of this change failed, but not everything was checked, because standards or GitHub could not finish. The merge is written into the log."
        >
          Merge anyway
        </Act>
      )}
      {p.merge !== "standards" && <Merge p={p} again={again} />}
    </div>
  );
}

const Drop = ({ p, at, again }: { p: Pull; at: string; again: () => void }) => (
  <Act path={`${at}/delete-branch`} done="The branch is deleted." after={again} ask={`${p.branch} is deleted on GitHub.`} kind="danger">
    Delete branch
  </Act>
);

const WHO: Record<string, string> = { standards: "standards", "agent-review": "The agent's review" };
const SAID: Record<string, string> = { approved: "approved", changes_requested: "asked for changes" };

function Talk({ body, talk }: { body: string; talk: Said[] }) {
  return (
    <>
      <section class="first">
        <h2>Description</h2>
        <div class="plate pad">{body ? <Prose html={body} /> : <p class="quiet">It has no description.</p>}</div>
      </section>
      <section>
        <h2>
          Comments <span class="quiet">{talk.length || ""}</span>
        </h2>
        {talk.length === 0 ? (
          <p class="quiet">Nobody has said anything yet.</p>
        ) : (
          <div class="plate">
            {talk.map((s) => (
              <article class="said" key={s.url + s.at}>
                <header class="small">
                  {s.avatar && !WHO[s.kind] && <img src={s.avatar} alt="" loading="lazy" />}
                  <Dotted>
                    <strong>{WHO[s.kind] ?? s.author}</strong>
                    {s.kind === "review" && s.state && (SAID[s.state.toLowerCase()] ?? "reviewed")}
                    {s.file && <code>{s.file + (s.line ? `:${s.line}` : "")}</code>}
                    <a href={s.url} class="plain quiet">
                      <Time at={s.at} />
                    </a>
                  </Dotted>
                </header>
                {s.body && <Prose html={s.body} />}
              </article>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
