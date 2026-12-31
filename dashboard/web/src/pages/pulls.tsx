import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { goes, type Prefs, type Pull, type PullPage, type PullPhone, useData } from "../api";
import { Diff } from "../diff";
import {
  Act,
  Asking,
  Dotted,
  Empty,
  Entries,
  Entry,
  More,
  Named,
  Prose,
  RunBody,
  short,
  Status,
  Tabbed,
  Tabs,
  Time,
  useSteady,
} from "../ui";
import { go, Link, useAsked } from "../router";
import { Waiting } from "../loading";
import words from "../words.json";
import { AppTab } from "./iphone";
import { MergeUnreviewed, ReviewPart, SeeFinding, Stands } from "./review";
import { byDay, RepoFilter } from "./runs";

const PAST = "/pulls?show=past";

/** The open ones, and those that were merged or closed. Which of the two, and of which repository, is in the
 *  address: whoever comes back from one of them finds the list as it was. */
export function PullsPage({ at }: { at: URL }) {
  const past = at.searchParams.get("show") === "past";
  return past ? <Past repo={at.searchParams.get("repo") ?? ""} /> : <Open />;
}

const Top = ({ past, children }: { past: boolean; children: ComponentChildren }) => (
  <>
    <header class="head">
      <h1>Pull requests</h1>
      {children}
    </header>
    <Tabs
      of={[
        ["open", "Open"],
        ["past", "Merged and closed"],
      ]}
      now={past ? "past" : "open"}
      choose={(to) => go(to === "past" ? PAST : "/pulls", true)}
    />
  </>
);

function Open() {
  const { data, error, again } = useData<Pull[]>("pulls");
  const [who, setWho] = useAsked("whose", "all");
  const all = (data ?? []).filter((p) => who === "all" || p.bot === (who === "bots"));
  const shown =
    useSteady(
      data && all,
      (p) => `${p.repo}#${p.number}`,
      who,
      (n) => (n === 1 ? "1 new pull request." : `${n} new pull requests.`),
    ) ?? [];
  return (
    <>
      <Top past={false}>
        <select class="filter" aria-label="Whose" value={who} onChange={(e) => setWho(e.currentTarget.value)}>
          <option value="all">Everyone's</option>
          <option value="people">People's and agents'</option>
          <option value="bots">Dependency updates</option>
        </select>
      </Top>
      <Tabbed>
        {!data ? (
          <Waiting like="pulls" error={error} again={again} />
        ) : shown.length === 0 ? (
          <Empty title={who === "bots" ? "No dependency update is open" : "No pull request is open"}>
            {who !== "all" && data.length > 0
              ? `${data.length === 1 ? "One pull request is" : `${data.length} pull requests are`} open, but not of that kind.`
              : "One shows here as soon as it is opened in any of your repositories. Once it is merged or closed, it is in the other tab."}
          </Empty>
        ) : (
          <Entries wide>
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
                state={<Stands p={p} />}
                act={
                  p.merge === "finding" ? (
                    <SeeFinding p={p} />
                  ) : p.merge === "review" ? (
                    <MergeUnreviewed p={p} again={again} />
                  ) : (
                    <Merge p={p} again={again} />
                  )
                }
              />
            ))}
          </Entries>
        )}
      </Tabbed>
    </>
  );
}

const PAGE = 40;

/** The one that was merged or closed last comes first, whatever was written under the others since. */
function Past({ repo }: { repo: string }) {
  const [most, setMost] = useState(PAGE);
  useEffect(() => setMost(PAGE), [repo]);
  const { data, error, again, old } = useData<{ total: number; pulls: Pull[]; repos: string[] }>(
    `pulls/past?repo=${repo}&most=${most}`,
    (w) => w.startsWith("pull:"),
    { keep: true },
  );
  const days = useMemo(() => byDay(data?.pulls ?? [], (p) => p.ended ?? p.updated), [data]);
  return (
    <>
      <Top past>
        <RepoFilter value={repo} set={(r) => go(r ? `${PAST}&repo=${r}` : PAST, true)} of={data?.repos ?? []} />
      </Top>
      <Tabbed>
        {!data ? (
          <Waiting like="runs" error={error} again={again} />
        ) : (
          <Asking {...{ old, error, again }}>
            {data.pulls.length === 0 && (
              <Empty title={`No pull request${repo ? ` of ${short(repo)}` : ""} has been merged or closed yet`}>
                One moves here from the open ones the moment it is merged or closed. From its page a merged one can be reverted, and a
                closed one reopened.
              </Empty>
            )}
            {days.map(([day, pulls]) => (
              <section class="day" key={day}>
                <h2>{day}</h2>
                <Entries>
                  {pulls.map((p) => (
                    <Entry
                      key={p.repo + p.number}
                      to={`/pulls/${p.repo}/${p.number}`}
                      title={p.title}
                      lines={[
                        <>
                          {`${short(p.repo)} #${p.number}`}, {p.state} <Time at={p.ended} />, opened by {p.author}
                        </>,
                      ]}
                      state={<Status of={p.state} />}
                    />
                  ))}
                </Entries>
              </section>
            ))}
            <More
              shown={data.pulls.length}
              total={data.total}
              more={() => setMost((n) => Math.max(n, data.pulls.length + PAGE))}
              busy={old}
            />
          </Asking>
        )}
      </Tabbed>
    </>
  );
}

// Why a pull request cannot be merged now.
const NOT_YET: Record<string, string> = words.not_yet;

/** Always in its place, and greyed out while the pull request cannot be merged. */
function Merge({ p, again }: { p: Pull; again: (now: Pull) => void }) {
  return (
    <Act
      path={`pulls/${p.repo}/${p.number}/merge`}
      body={{ commit: p.commit }}
      doing="Merging…"
      done={`Merged ${short(p.repo)} #${p.number}.`}
      after={again}
      kind="main"
      off={p.merge === "ready" ? undefined : (NOT_YET[p.merge] ?? "It cannot be merged yet")}
    >
      Merge
    </Act>
  );
}

type Tab = "talk" | "ci" | "diff" | "iphone";

export function PullPageView({ repo, number }: { repo: string; number: string }) {
  const { data, error, gone, again, put } = useData<PullPage>(
    `pulls/${repo}/${number}`,
    (w) => w === `pull:${repo}#${number}` || (run.current ? w === `run:${repo}/${run.current}` : w.startsWith(`run:${repo}/`)),
    { going: (d) => goes(d.run) || d.pull.merge === "checking" },
  );
  const run = useRef<number | undefined>(undefined);
  run.current = data?.run?.id;
  const [asked, setTab] = useAsked("tab", "talk");
  const phone = useData<PullPhone>(`pulls/${repo}/${number}/iphone`, (w) => w === "iphone" || w === `pull:${repo}#${number}`);
  if (!data) return <Waiting like="pull" error={error} again={again} gone={gone && "This pull request is not here"} />;
  const p = data.pull;
  const acted = (now: Pull) => {
    put((d) => ({ ...d, pull: now }));
    again();
  };
  const at = `pulls/${repo}/${number}`;
  const failed = data.run?.failures.length ?? 0;
  const tabs: [Tab, string][] = [
    ["talk", "Conversation"],
    ["ci", failed ? `CI, ${failed} failed` : "CI"],
    ["diff", `${p.files} changed ${p.files === 1 ? "file" : "files"}`],
  ];
  // Only where the pull request makes something of an app: the server alone changes most of what has one.
  if (phone.data && (phone.data.state !== "none" || phone.data.pictures)) tabs.push(["iphone", "iPhone"]);
  const tab = tabs.find(([id]) => id === asked)?.[0] ?? "talk";
  return (
    <>
      <header class="head">
        <div>
          <h1>
            <Named repo={repo} text={p.title} pulls={data.pulls} />
          </h1>
          <p class="small">
            <a href={p.url}>{`${short(repo)} #${number}`}</a> by {p.author}, from <code>{p.branch}</code>, opened <Time at={p.created} />
          </p>
        </div>
      </header>
      <div class="plate">
        <div class="deck">
          <div class="states">
            <Status of={p.state} />
            {p.state === "open" && <Stands p={p} all />}
          </div>
          <PullActs p={p} at={at} acted={acted} />
        </div>
      </div>
      <Tabs of={tabs} now={tab} choose={setTab} />
      <Tabbed key={tab}>
        {tab === "talk" && <Talk data={data} />}
        {tab === "ci" && (data.run ? <RunBody run={data.run} /> : <NoRun p={p} />)}
        {tab === "diff" && <Diff at={at} />}
        {tab === "iphone" && phone.data && <AppTab it={phone.data} p={p} run={data.run} again={phone.again} />}
      </Tabbed>
    </>
  );
}

/** A pull request without a run: what that means depends on whether one can still come. */
const NoRun = ({ p }: { p: Pull }) =>
  p.state === "open" ? (
    <Empty title="Its CI has not begun">
      GitHub starts a run for the last commit within a minute, and it shows here by itself. None comes while the branch conflicts with its
      base, because there is nothing GitHub could check then. One that was cancelled is under <Link to="/runs">Runs</Link>, where it can be
      started again.
    </Empty>
  ) : (
    <Empty title="No run is known for its last commit">
      It was merged or closed before the dashboard was there to see one, or the run is older than what is kept. GitHub may still have it.
    </Empty>
  );

function PullActs({ p, at, acted }: { p: Pull; at: string; acted: (now: Pull) => void }) {
  if (p.state === "merged")
    return (
      <div class="acts">
        <Act
          path={`${at}/revert`}
          doing="Reverting…"
          done="A pull request that takes it back is open."
          after={acted}
          ask="This opens a pull request that undoes the change. Nothing changes until that one is merged."
        >
          Revert
        </Act>
        <Drop p={p} at={at} acted={acted} />
      </div>
    );
  if (p.state === "closed")
    return (
      <div class="acts">
        <Act path={`${at}/reopen`} doing="Reopening…" done="Reopened." after={acted}>
          Reopen
        </Act>
        <Drop p={p} at={at} acted={acted} />
      </div>
    );
  return (
    <div class="acts">
      <Act
        path={`${at}/close`}
        doing="Closing…"
        done={`${short(p.repo)} #${p.number} closed.`}
        after={acted}
        undo={{ path: `${at}/reopen` }}
        kind="danger"
      >
        Close
      </Act>
      {(p.merge === "failing" || p.merge === "standards") && (
        <Act path={`${at}/rerun`} doing="Asking GitHub…" done="The failed jobs run again." after={acted}>
          Run failed jobs again
        </Act>
      )}
      {p.merge === "behind" && (
        <Act path={`${at}/update`} doing="Updating…" done="The branch is being updated." after={acted}>
          Update branch
        </Act>
      )}
      {p.merge === "standards" && <Anyway p={p} at={at} acted={acted} />}
      {(p.merge === "review" || p.merge === "finding") && <MergeUnreviewed p={p} again={acted} />}
      {!["standards", "review", "finding"].includes(p.merge) && <Merge p={p} again={acted} />}
    </div>
  );
}

/** Where it is off, the way to turn it on. */
function Anyway({ p, at, acted }: { p: Pull; at: string; acted: (now: Pull) => void }) {
  const { data } = useData<Prefs>("settings", (w) => w === "settings");
  if (data?.app && !data.merge_anyway)
    return (
      <Link class="button" to="/settings/merging">
        Merge anyway is off
      </Link>
    );
  return (
    <Act
      path={`${at}/merge-anyway`}
      body={{ commit: p.commit }}
      doing="Merging…"
      done="Merged."
      after={acted}
      ask="Nothing of this change failed, but not everything was checked, because standards or GitHub could not finish. The merge is written into the log."
    >
      Merge anyway
    </Act>
  );
}

const Drop = ({ p, at, acted }: { p: Pull; at: string; acted: (now: Pull) => void }) => (
  <Act
    path={`${at}/delete-branch`}
    doing="Deleting…"
    done="The branch is deleted."
    after={acted}
    ask={`${p.branch} is deleted on GitHub.`}
    kind="danger"
  >
    Delete branch
  </Act>
);

const WHO: Record<string, string> = { standards: "standards", "agent-review": "The agent's review" };
const SAID: Record<string, string> = { approved: "approved", changes_requested: "asked for changes" };

function Talk({ data: { pull, body, talk, review, run } }: { data: PullPage }) {
  return (
    <>
      <ReviewPart p={pull} review={review} passed={run?.ended} />
      <section class="first">
        <h2>Description</h2>
        <div class="plate pad">{body ? <Prose html={body} /> : <p class="quiet">Whoever opened it wrote no description.</p>}</div>
      </section>
      <section>
        <h2>
          Comments <span class="quiet">{talk.length || ""}</span>
        </h2>
        {talk.length === 0 ? (
          <Empty title="Nobody has said anything yet">Comments, reviews and what standards reports about its CI show here.</Empty>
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
