import { useEffect, useState } from "preact/hooks";
import { type TestLine, useData } from "../api";
import { Link, useAsked } from "../router";
import { Act, Asking, Dotted, Empty, Entries, Entry, lasted, More, short, Soft, Status, Time } from "../ui";
import { dayOf } from "./iphone";
import { RepoFilter } from "./runs";
import { Waiting } from "../loading";

const PAGE = 60;
const STEADY = 20; // clean runs after which a test is no trouble any more
const keyOf = (t: TestLine) => `${t.suite}::${t.id}`;

export function TestsPage() {
  const [repo, setRepo] = useAsked("repo");
  const [sort, setSort] = useAsked("order", "trouble");
  const [asked, setAsked] = useAsked("find");
  const [find, setFind] = useState(asked);
  const [most, setMost] = useState(PAGE);
  // The server searches every test there is; it is asked once the typing pauses.
  useEffect(() => {
    const t = window.setTimeout(() => setAsked(find.trim()), 120);
    return () => window.clearTimeout(t);
  }, [find]);
  useEffect(() => setMost(PAGE), [repo, asked, sort]);
  const { data, error, again, old } = useData<{ total: number; held: number; tests: TestLine[] }>(
    `tests?repo=${repo}&find=${encodeURIComponent(asked)}&order=${sort}&most=${most}`,
    undefined,
    { keep: true },
  );
  const shown = data?.tests ?? [];
  return (
    <>
      <header class="head">
        <div>
          <h1>Tests</h1>
          <p>{repo || asked ? "Every test of the last runs." : "What makes trouble, and the slowest. Search finds every test."}</p>
        </div>
        <div class="acts">
          <input
            class="filter"
            type="search"
            placeholder="Find a test"
            aria-label="Find a test"
            value={find}
            onInput={(e) => setFind(e.currentTarget.value)}
          />
          <RepoFilter value={repo} set={setRepo} />
          <select class="filter" aria-label="Order" value={sort} onChange={(e) => setSort(e.currentTarget.value)}>
            <option value="trouble">Most trouble</option>
            <option value="slow">Slowest</option>
          </select>
        </div>
      </header>
      {!data ? (
        <Waiting like="list" error={error} again={again} />
      ) : shown.length === 0 ? (
        <Asking {...{ old, error, again }}>
          {asked ? (
            <Empty title="No test has that in its name">
              {`Every test${repo ? ` of ${short(repo)}` : ""} that ran lately was searched for “${asked}”. A part of a word is enough; try fewer.`}
            </Empty>
          ) : (
            <Empty title="No test has been recorded yet">
              Tests are known from the runs that recorded them. They show here once a run {repo ? `of ${short(repo)} ` : ""}has ended.
            </Empty>
          )}
        </Asking>
      ) : (
        <Asking {...{ old, error, again }}>
          {data.held > 0 && !asked && (
            <div class="plate apart">
              <p>
                {data.held === 1
                  ? "1 test is in quarantine: it runs without deciding, and comes back by itself after 20 clean runs of main."
                  : `${data.held} tests are in quarantine: they run without deciding, and each comes back by itself after 20 clean runs of main.`}
              </p>
              <div class="acts">
                <Act
                  path="tests"
                  body={repo ? { repo } : {}}
                  doing="Letting go…"
                  done="They decide again from the next run on."
                  after={again}
                  ask="Right once what made them flaky is fixed. Their old flakes are forgotten; one that flakes twice again is back in quarantine."
                >
                  {data.held === 1 ? "Let it decide again" : "Let all decide again"}
                </Act>
              </div>
            </div>
          )}
          {(asked || repo) && <p class="small quiet found">{`${data.total.toLocaleString()} ${data.total === 1 ? "test" : "tests"}`}</p>}
          <Entries>
            {shown.map((t) => (
              <Entry
                key={t.repo + keyOf(t)}
                to={`/tests/${t.repo}?test=${encodeURIComponent(keyOf(t))}`}
                title={t.name}
                lines={[
                  <Dotted>
                    {`${short(t.repo)}, ${t.suite}`}
                    {lasted(t.seconds)}
                  </Dotted>,
                  <>
                    Last ran <Time at={t.last} />
                  </>,
                ]}
                state={<TestState t={t} />}
              />
            ))}
          </Entries>
          <More shown={shown.length} total={data.total} more={() => setMost((n) => Math.max(n, shown.length + PAGE))} busy={old} />
        </Asking>
      )}
    </>
  );
}

function TestState({ t }: { t: TestLine }) {
  if (t.held) return <Status of="quarantined" />;
  if (!t.runs) return <Status of="none" text="Not run lately" />;
  if (t.clean >= STEADY) return <Status of="passed" />;
  const since = t.clean > 1 ? `, not in the last ${t.clean}` : "";
  if (t.flakes) return <Status of="flaky" text={`Flaky in ${t.flakes} of ${t.runs}${since}`} />;
  if (t.failures) return <Status of={t.clean ? "flaky" : "failed"} text={`Failed in ${t.failures} of ${t.runs}${since}`} />;
  return <Status of="passed" />;
}

export function TestPage({ repo, test }: { repo: string; test: string }) {
  const { data: t, error, gone, again } = useData<TestLine>(`tests/${repo}?test=${encodeURIComponent(test)}`, (w) => w === `repo:${repo}`);
  if (!t) return <Waiting like="test" error={error} again={again} gone={gone && "This test is gone"} />;
  const marks = (t.trail ?? []).slice(-90);
  const bad = marks.filter((m) => m.message).reverse();
  return (
    <>
      <header class="head">
        <div>
          <h1>
            <Soft text={t.name} />
          </h1>
          <p class="small">
            {`${short(repo)}, ${t.suite}${t.runs ? `, usually ${lasted(t.seconds)}` : ""}`}
            {t.id !== t.name && (
              <>
                {", "}
                <code>{t.id}</code>
              </>
            )}
          </p>
        </div>
      </header>
      <div class="plate">
        <div class="deck">
          <div>
            <TestState t={t} />
            {t.held && (
              <p class="under">
                {t.held.since
                  ? `Since ${dayOf(t.held.since)}. It runs without deciding, and comes back after ${t.held.needs} clean runs in a row; it has ${t.held.clean}.`
                  : "Put there by hand. It runs without deciding until you let it decide again."}
              </p>
            )}
          </div>
          <div class="acts">
            {t.held ? (
              <Act
                path={`tests/${repo}`}
                body={{ test, held: false }}
                doing="Letting go…"
                done="It decides again from the next run on."
                after={again}
              >
                Let it decide again
              </Act>
            ) : (
              <Act
                path={`tests/${repo}`}
                body={{ test, held: true }}
                doing="Quarantining…"
                done="Quarantined from the next run on."
                after={again}
                ask="It still runs and is still recorded, but its failure no longer stops a pull request. It comes back by itself once it has passed often enough."
              >
                Quarantine
              </Act>
            )}
          </div>
        </div>
        {!marks.length && <p class="pad quiet">None of the runs that are kept has it. It shows its runs again once one has.</p>}
        <div class="pad" hidden={!marks.length}>
          <div class="trail">
            {marks.map((m) => (
              <Link
                key={m.run}
                to={`/runs/${repo}/${m.run}`}
                class={`is-${m.verdict}`}
                title={`${m.verdict}, ${lasted(m.seconds)}, ${new Date(m.at).toLocaleString()}`}
                aria-label={`${m.verdict}, ${new Date(m.at).toLocaleString()}`}
              >
                {""}
              </Link>
            ))}
          </div>
          <p class="small quiet" style={{ marginTop: "0.5rem" }}>{`The last ${marks.length} runs it was in, newest at the right.`}</p>
        </div>
      </div>
      {!bad.length && marks.length > 0 && (
        <section>
          <h2>What it said</h2>
          <Empty title="It has not failed">In none of these runs. When it does, what it said is kept here.</Empty>
        </section>
      )}
      {bad.length > 0 && (
        <section>
          <h2>What it said</h2>
          <div class="plate">
            {bad.slice(0, 10).map((m) => (
              <div class="failure" key={m.run}>
                <p class="small quiet">
                  <Link to={`/runs/${repo}/${m.run}`}>
                    <Time at={m.at} />
                  </Link>
                </p>
                <pre>{m.message}</pre>
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
