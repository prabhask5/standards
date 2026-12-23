import { useMemo, useState } from "preact/hooks";
import { type File, type Pull, type PullPage, type Said, useData } from "../api";
import { Link } from "../router";
import { Act, Prose, RunBody, short, Status, Time, Waiting } from "../ui";

export function PullsPage() {
  const { data, error, again } = useData<Pull[]>("pulls");
  const [who, setWho] = useState<"all" | "people" | "bots">("all");
  if (!data) return <Waiting error={error} again={again} />;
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
        <ul class="plate">
          {shown.map((p) => (
            <li class="row" key={p.repo + p.number}>
              <div>
                <Link to={`/pulls/${p.repo}/${p.number}`} class="plain title">
                  {p.title}
                </Link>
                <p class="under">
                  <span>{`${short(p.repo)} #${p.number}`}</span>
                  <span>{p.author}</span>
                  <Time at={p.updated} />
                  {p.review === "due" && <Status of="due" />}
                </p>
              </div>
              <div class="acts">
                <Status of={p.merge} />
                {p.merge === "ready" && (
                  <Act path={`pulls/${p.repo}/${p.number}/merge`} done={`Merged ${short(p.repo)} #${p.number}.`} after={again} kind="main">
                    Merge
                  </Act>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

type Tab = "talk" | "ci" | "diff";

export function PullPageView({ repo, number }: { repo: string; number: string }) {
  const { data, error, again } = useData<PullPage>(
    `pulls/${repo}/${number}`,
    (w) => w === `pull:${repo}#${number}` || w.startsWith(`run:${repo}/`),
  );
  const [tab, setTab] = useState<Tab>("talk");
  if (!data) return <Waiting error={error} again={again} />;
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
        <div class="row">
          <div class="acts">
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
      {tab === "diff" && <Diff files={data.files} />}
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
      {p.merge === "ready" && (
        <Act path={`${at}/merge`} done="Merged." after={again} kind="main">
          Merge
        </Act>
      )}
    </div>
  );
}

const Drop = ({ p, at, again }: { p: Pull; at: string; again: () => void }) => (
  <Act path={`${at}/delete-branch`} done="The branch is deleted." after={again} ask={`${p.branch} is deleted on GitHub.`} kind="danger">
    Delete branch
  </Act>
);

function Talk({ body, talk }: { body: string; talk: Said[] }) {
  const words: Record<string, string> = { standards: "standards", "agent-review": "The agent's review" };
  const verdicts: Record<string, string> = { approved: "approved", changes_requested: "asked for changes" };
  return (
    <div class="plate">
      <div class="pad">{body ? <Prose text={body} /> : <p class="quiet">It has no description.</p>}</div>
      {talk.map((s) => (
        <article class="said" key={s.url + s.at}>
          <header class="small">
            {s.avatar && !words[s.kind] && <img src={s.avatar} alt="" loading="lazy" />}
            <strong>{words[s.kind] ?? s.author}</strong>
            {s.kind === "review" && s.state && <span>{verdicts[s.state.toLowerCase()] ?? "reviewed"}</span>}
            {s.file && <code>{s.file + (s.line ? `:${s.line}` : "")}</code>}
            <a href={s.url} class="plain quiet">
              <Time at={s.at} />
            </a>
          </header>
          <Prose text={s.body} />
        </article>
      ))}
    </div>
  );
}

function Diff({ files }: { files: File[] }) {
  return (
    <div class="plate">
      {files.map((f) => (
        <details class="file" key={f.filename} open={files.length <= 12 && (f.patch?.length ?? 0) < 20_000}>
          <summary>
            <code>{f.previous_filename ? `${f.previous_filename} → ${f.filename}` : f.filename}</code>{" "}
            <span class="num small">
              <span class="plus">+{f.additions}</span> <span class="minus">−{f.deletions}</span>
            </span>
          </summary>
          {f.patch ? (
            <Patch text={f.patch} />
          ) : (
            <p class="pad quiet">GitHub shows no difference here: the file is binary, very large, or was only moved.</p>
          )}
        </details>
      ))}
    </div>
  );
}

const SIGN: Record<string, string> = { add: "+ ", del: "− ", hunk: "" };

function Patch({ text }: { text: string }) {
  const rows = useMemo(() => {
    let a = 0;
    let b = 0;
    return text.split("\n").map((l) => {
      const at = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(l);
      if (at) {
        a = Number(at[1]);
        b = Number(at[2]);
        return { kind: "hunk", a: "", b: "", text: l };
      }
      if (l.startsWith("\\")) return { kind: "", a: "", b: "", text: l };
      const kind = l[0] === "+" ? "add" : l[0] === "-" ? "del" : "";
      return { kind, a: kind === "add" ? "" : String(a++), b: kind === "del" ? "" : String(b++), text: l.slice(1) };
    });
  }, [text]);
  return (
    <div style={{ overflowX: "auto" }}>
      <table class="diff">
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} class={r.kind}>
              <td class="n">{r.a}</td>
              <td class="n">{r.b}</td>
              <td>{(SIGN[r.kind] ?? "  ") + r.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
