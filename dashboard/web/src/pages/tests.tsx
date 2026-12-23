import { useState } from "preact/hooks";
import { type TestLine, useData } from "../api";
import { Link } from "../router";
import { Act, lasted, short, Status, Time, Waiting } from "../ui";
import { RepoFilter } from "./runs";

const keyOf = (t: TestLine) => `${t.suite}::${t.id}`;

export function TestsPage() {
  const [repo, setRepo] = useState("");
  const [find, setFind] = useState("");
  const [sort, setSort] = useState<"trouble" | "slow">("trouble");
  const { data, error, again } = useData<TestLine[]>(`tests?repo=${repo}`);
  const value = (t: TestLine) => (sort === "slow" ? t.seconds : (t.held ? 1000 : 0) + t.flakes * 3 + t.failures);
  const shown = (data ?? [])
    .filter((t) => (t.name + t.suite).toLowerCase().includes(find.toLowerCase()))
    .sort((a, b) => value(b) - value(a));
  return (
    <>
      <header class="head">
        <div>
          <h1>Tests</h1>
          <p>{repo ? "Every test of the last runs." : "Of every repository, the tests that made trouble and the slowest ones."}</p>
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
          <select class="filter" aria-label="Order" value={sort} onChange={(e) => setSort(e.currentTarget.value as typeof sort)}>
            <option value="trouble">Most trouble first</option>
            <option value="slow">Slowest first</option>
          </select>
        </div>
      </header>
      {!data ? (
        <Waiting error={error} again={again} />
      ) : shown.length === 0 ? (
        <p class="quiet">{find ? "No test has that in its name." : "No test has been recorded yet."}</p>
      ) : (
        <ul class="plate">
          {shown.slice(0, 200).map((t) => (
            <li class="row" key={t.repo + keyOf(t)}>
              <div>
                <Link to={`/tests/${t.repo}?test=${encodeURIComponent(keyOf(t))}`} class="plain title">
                  {t.name}
                </Link>
                <p class="under">
                  <span>{`${short(t.repo)}, ${t.suite}`}</span>
                  <span>{lasted(t.seconds)}</span>
                  <span>
                    Last ran <Time at={t.last} />
                  </span>
                </p>
              </div>
              <TestState t={t} />
            </li>
          ))}
        </ul>
      )}
      {shown.length > 200 && (
        <p class="small quiet">{`The first 200 of ${shown.length.toLocaleString()} are shown. Type part of a name to find another.`}</p>
      )}
    </>
  );
}

function TestState({ t }: { t: TestLine }) {
  if (t.held) return <Status of="quarantined" />;
  if (t.flakes) return <Status of="flaky" text={`Flaky in ${t.flakes} of ${t.runs}`} />;
  if (t.failures) return <Status of="failed" text={`Failed in ${t.failures} of ${t.runs}`} />;
  return <Status of="passed" />;
}

export function TestPage({ repo, test }: { repo: string; test: string }) {
  const { data: t, error, again } = useData<TestLine>(`tests/${repo}?test=${encodeURIComponent(test)}`, (w) => w === `repo:${repo}`);
  if (!t) return <Waiting error={error} again={again} />;
  const marks = (t.trail ?? []).slice(-90);
  const bad = marks.filter((m) => m.message).reverse();
  return (
    <>
      <header class="head">
        <div>
          <h1>{t.name}</h1>
          <p class="small">
            {`${short(repo)}, ${t.suite}, usually ${lasted(t.seconds)}`}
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
        <div class="row">
          <div>
            <TestState t={t} />
            {t.held && (
              <p class="under">
                {t.held.since
                  ? `Since ${new Date(t.held.since).toLocaleDateString()}. It runs without deciding, and comes back after ${t.held.needs} clean runs in a row; it has ${t.held.clean}.`
                  : "Put there by hand. It runs without deciding until you let it decide again."}
              </p>
            )}
          </div>
          {t.held ? (
            <Act path={`tests/${repo}`} body={{ test, held: false }} done="It decides again from the next run on." after={again}>
              Let it decide again
            </Act>
          ) : (
            <Act
              path={`tests/${repo}`}
              body={{ test, held: true }}
              done="Quarantined from the next run on."
              after={again}
              ask="It still runs and is still recorded, but its failure no longer stops a pull request. It comes back by itself once it has passed often enough."
            >
              Quarantine
            </Act>
          )}
        </div>
        <div class="pad">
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
