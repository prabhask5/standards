import DOMPurify from "dompurify";
import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { address, go, here, Link } from "./router";
import { call, type Detail, type Failure, type Going, type Job, type Run, type State, useData, useNewer } from "./api";
import { Reading } from "./loading";
import words from "./words.json";

export const short = (repo: string) => repo.slice(repo.lastIndexOf("/") + 1);

const WORDS: Record<string, string> = words.state;

export function Status({ of, text }: { of: State | string; text?: string }) {
  return (
    <span class={`state is-${of}`}>
      <span class="lamp" aria-hidden="true" />
      <span>{text ?? WORDS[of] ?? of}</span>
    </span>
  );
}

const units = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
export function ago(when: string | undefined): string {
  if (!when || when.startsWith("0001")) return "never";
  const s = (new Date(when).getTime() - Date.now()) / 1000;
  const steps: [number, Intl.RelativeTimeFormatUnit][] = [
    [60, "second"],
    [3600, "minute"],
    [86400, "hour"],
    [86400 * 30, "day"],
    [86400 * 365, "month"],
  ];
  const sizes = [1, 60, 3600, 86400, 86400 * 30, 86400 * 365];
  const i = steps.findIndex(([most]) => Math.abs(s) < most);
  const at = i < 0 ? 5 : i;
  if (at === 0) return "just now";
  return units.format(Math.round(s / sizes[at]!), i < 0 ? "year" : steps[at]![1]);
}

export function lasted(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 90) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const m = Math.round(seconds / 60);
  return m < 90 ? `${m} min` : `${(m / 60).toFixed(1)} h`;
}

export function Time({ at }: { at: string | undefined }) {
  if (!at || at.startsWith("0001")) return null;
  return (
    <time dateTime={at} title={new Date(at).toLocaleString()}>
      {ago(at)}
    </time>
  );
}

let tell: (text: string) => void = () => undefined;
export const toast = (text: string) => tell(text);
/** What the page says by itself, at its foot: what was done, and that a newer version of it is live. */
export function Toast() {
  const newer = useNewer();
  const [text, setText] = useState("");
  useEffect(() => {
    let timer = 0;
    tell = (t) => {
      setText(t);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setText(""), 6000);
    };
  }, []);
  return (
    <div class="says" role="status" aria-live="polite">
      {text && <p class="toast">{text}</p>}
      {newer && (
        <p class="toast newer">
          A new version is live.
          <button type="button" onClick={() => location.reload()}>
            Reload
          </button>
        </p>
      )}
    </div>
  );
}

/** Where something would be and is not: what that means, and what makes it come. A page is never blank, because
 *  a blank page looks broken. */
export function Empty({ title, children }: { title: string; children?: ComponentChildren }) {
  return (
    <div class="plate pad empty">
      <p class="title">{title}</p>
      {children && <p class="quiet">{children}</p>}
    </div>
  );
}

/** A list that is asked another question keeps what it had, and shows at once that the answer is on its way. */
export function Asking({ old, error, again, children }: { old: boolean; error: string; again: () => void; children: ComponentChildren }) {
  return (
    <>
      {old && error && (
        <div class="note bad">
          <p>{error}</p>
          <Press go={async () => again()} doing="Asking…">
            Try again
          </Press>
        </div>
      )}
      <div class={old && !error ? "asking" : undefined} aria-busy={old && !error}>
        {children}
      </div>
    </>
  );
}

/** A button whose work takes a moment: it says so from the press on, and cannot be pressed twice. */
export function Press({
  go,
  doing,
  kind = "",
  children,
}: {
  go: () => Promise<unknown>;
  doing: string;
  kind?: "main" | "danger" | "";
  children: ComponentChildren;
}) {
  const [busy, setBusy] = useState(false);
  const press = async () => {
    setBusy(true);
    try {
      await go();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" class={`button ${kind} ${busy ? "busy" : ""}`} disabled={busy} aria-busy={busy} onClick={() => void press()}>
      {busy ? doing : children}
    </button>
  );
}

/** A button that does something on GitHub: asks first where that cannot be taken back, says that it is being
 *  done and what happened, and cannot be pressed twice. */
export function Act<T>({
  path,
  body,
  method = "POST",
  doing,
  done,
  ask,
  yes,
  after,
  kind = "",
  off,
  children,
}: {
  path: string;
  body?: unknown;
  method?: string;
  /** What the button says until GitHub has answered. */
  doing: string;
  /** What is said once it is done. */
  done: string;
  /** What will happen, when that is worth a second look. */
  ask?: ComponentChildren;
  /** What the button of that says, where it is not what this one says. */
  yes?: string;
  /** Gets what the dashboard answered: how the thing is now. */
  after?: (now: T) => void;
  kind?: "main" | "danger" | "";
  /** Why it cannot be pressed now: it stays in its place, greyed out. */
  off?: string;
  children: ComponentChildren;
}) {
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const go = async () => {
    dialog.current?.close();
    setBusy(true);
    try {
      const now = await call<T>(method, path, body);
      toast(done);
      after?.(now);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button
        type="button"
        class={`button ${kind} ${busy ? "busy" : ""}`}
        disabled={busy || !!off}
        aria-busy={busy}
        title={off}
        onClick={() => (ask ? dialog.current?.showModal() : void go())}
      >
        {busy ? doing : children}
      </button>
      {ask && (
        <dialog ref={dialog}>
          <h2>{children}?</h2>
          <div style={{ marginTop: "0.5rem" }}>{ask}</div>
          <div class="acts">
            <button type="button" class="button" onClick={() => dialog.current?.close()}>
              Not now
            </button>
            <button type="button" class={`button ${kind || "main"}`} onClick={() => void go()}>
              {yes ?? children}
            </button>
          </div>
        </dialog>
      )}
    </>
  );
}

/** A text of a repository that may name pull requests (#7): those of them the dashboard shows are links. */
export function Named({ repo, text, pulls = [] }: { repo: string; text: string; pulls?: number[] }) {
  if (!pulls.length) return <>{text}</>;
  return (
    <>
      {text
        .split(/(?<![\w/&#-])#(\d+)\b/)
        .map((part, i) =>
          i % 2 === 0 ? part : pulls.includes(+part) ? <Link to={`/pulls/${repo}/${part}`}>{`#${part}`}</Link> : `#${part}`,
        )}
    </>
  );
}

/** What somebody wrote on GitHub, as GitHub renders it: links, pictures, tables, task lists. The server has
 *  put the dashboard's own address on what it has a page for: that opens here, and the rest in another tab. */
export function Prose({ html }: { html: string }) {
  const clean = useMemo(
    () =>
      DOMPurify.sanitize(html, {
        FORBID_TAGS: ["style", "form"],
        FORBID_ATTR: ["id", "name"],
        ADD_ATTR: ["target"],
        RETURN_DOM_FRAGMENT: true,
      }),
    [html],
  );
  const at = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const copy = clean!.cloneNode(true) as DocumentFragment;
    copy.querySelectorAll("a").forEach((a) => {
      if (a.origin === location.origin && !a.hash && /^\/(pulls|runs|repos)\//.test(a.pathname)) {
        const to = a.pathname + a.search;
        a.href = location.origin + address(to);
        a.removeAttribute("target");
        a.onclick = (e) => {
          if (!here(e)) return;
          e.preventDefault();
          go(to);
        };
      } else Object.assign(a, { target: "_blank", rel: "noreferrer" });
    });
    copy.querySelectorAll("img").forEach((i) => (i.loading = "lazy"));
    copy.querySelectorAll("input").forEach((i) => (i.disabled = true));
    at.current?.replaceChildren(copy);
  }, [clean]);
  return <div class="prose" ref={at} />;
}

/** One thing of a list, laid out the same wherever it is: what it is, where it belongs, how it stands,
 *  what can be done, and when. On a wide screen how it stands and what can be done have columns of their own. */
export function Entry({
  to,
  href,
  title,
  lines,
  state,
  act,
  when,
}: {
  to?: string;
  href?: string;
  title: string;
  /** What is said under the title: beside each other on a wide screen, a line each on a phone. */
  lines: ComponentChildren[];
  state?: ComponentChildren;
  act?: ComponentChildren;
  /** Comes last on a phone, below what can be done. */
  when?: ComponentChildren;
}) {
  return (
    <li class={`entry ${act ? "has-act" : ""}`}>
      <div class="what">
        {to ? (
          <Link to={to} class="plain title">
            {title}
          </Link>
        ) : href ? (
          <a href={href} class="plain title">
            {title}
          </a>
        ) : (
          <p class="title">{title}</p>
        )}
        <p class="under">
          {lines.filter(Boolean).map((l, i) => (
            <span key={i}>{l}</span>
          ))}
          {when && <span class="wide-only">{when}</span>}
        </p>
      </div>
      {state && <div class="how">{state}</div>}
      {act && <div class="act">{act}</div>}
      {when && <p class="when narrow-only">{when}</p>}
    </li>
  );
}

/** The end of a list that has more: it is asked for before the reader gets there. */
export function More({ shown, total, more, busy }: { shown: number; total: number; more: () => void; busy: boolean }) {
  const at = useRef<HTMLButtonElement>(null);
  const next = useRef(more);
  next.current = more;
  useEffect(() => {
    if (shown >= total || !at.current) return;
    const eye = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && next.current(), { rootMargin: "800px 0px" });
    eye.observe(at.current);
    return () => eye.disconnect();
  }, [shown, total]);
  if (shown >= total) return null;
  return (
    <p class="more">
      <button type="button" class={`button ${busy ? "busy" : ""}`} aria-busy={busy} ref={at} onClick={more}>
        {busy ? "Reading more…" : `Show more: ${(total - shown).toLocaleString()} left`}
      </button>
    </p>
  );
}

/** Words beside each other with a small dot between them. */
export const Dotted = ({ children }: { children: ComponentChildren[] }) => (
  <span class="dotted">
    {children.filter(Boolean).map((c, i) => (
      <span key={i}>{c}</span>
    ))}
  </span>
);

export function Command({ text }: { text: string }) {
  return (
    <div class="command">
      <code>{text}</code>
      <button
        type="button"
        class="button"
        onClick={() =>
          navigator.clipboard.writeText(text).then(
            () => toast("Copied."),
            () => toast("This browser does not let the page copy."),
          )
        }
      >
        Copy
      </button>
    </div>
  );
}

const jobName = (name: string) => name.slice(name.lastIndexOf(" / ") + 1).replace(/^\/? ?/, "");

/** A job of an earlier attempt that did not run again: GitHub lists it once more, made after it had ended. */
const kept = (j: Job) => !!j.ended && new Date(j.ended) < new Date(j.queued);

/** How a job stands, the same in the line and in its own row. GitHub knows only its end: what its suites wrote
 *  down says whether a test failed or standards could not go on. In a run that standards held up, nothing of
 *  the repository's failed: a job of it that ended badly was held up too. */
export function jobStands(j: Job, run: State): State {
  const suites = j.suites ?? [];
  if (suites.some((s) => s.tests.some((t) => t.verdict === "failed" || t.verdict === "timed-out"))) return "failed";
  if (suites.some((s) => s.steps.some((x) => !x.ok))) return "standards";
  return run === "standards" && (j.state === "failed" || j.state === "cancelled") ? "standards" : j.state;
}

/** How long a run took, or has taken so far. One that was started again is timed from then on. */
export function took(r: Run): number {
  const from = new Date(r.attempt > 1 ? r.started : r.created).getTime();
  return ((r.ended ? new Date(r.ended).getTime() : Date.now()) - from) / 1000;
}

/** The line: each job over the run's time. A thin rail while it waits for a runner, a train while it
 *  runs. What a person sees at once is where the time went, and where it stopped. */
export function Line({ jobs: all, of, live, tall = false }: { jobs: Job[]; of: State; live: boolean; tall?: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!live) return;
    const t = window.setInterval(() => setNow(Date.now()), 2000);
    return () => window.clearInterval(t);
  }, [live]);
  const jobs = all.filter((j) => !kept(j)); // they were before the time that is drawn
  if (!jobs.length) return null;
  const at = (s: string | undefined) => (s ? new Date(s).getTime() : now);
  const from = Math.min(...jobs.map((j) => at(j.queued)));
  const to = Math.max(from + 60_000, ...jobs.map((j) => at(j.ended)));
  const rowH = tall ? 22 : 9;
  const narrow = window.innerWidth < 768;
  const left = tall ? (narrow ? 90 : 150) : 0;
  const W = narrow ? 360 : 1000;
  const x = (t: number) => left + ((t - from) / (to - from)) * (W - left);
  const H = jobs.length * rowH;
  const minutes = (to - from) / 60_000;
  const step = [1, 2, 5, 10, 15, 30, 60].find((s) => minutes / s <= (narrow ? 4 : 8)) ?? 120;
  return (
    <svg
      class="line"
      viewBox={`0 0 ${W} ${H + (tall ? 22 : 0)}`}
      role="img"
      aria-label={`${jobs.length} jobs over ${lasted((to - from) / 1000)}`}
    >
      {jobs.map((j, i) => {
        const y = i * rowH + rowH / 2;
        // One that ended without a machine has waited all its time: a hollow bar.
        const never = !j.started && !!j.ended;
        const start = j.started ? at(j.started) : never ? at(j.queued) : now;
        const end = at(j.ended);
        const stands = jobStands(j, of);
        return (
          <g key={j.id} class={`is-${stands}`}>
            {tall && (
              <text x="0" y={y + 4} style={{ fill: "var(--ink)" }}>
                {jobName(j.name).slice(0, narrow ? 14 : 22)}
              </text>
            )}
            <line class="wait" x1={x(at(j.queued))} x2={x(start)} y1={y} y2={y} />
            {(j.started || never) && (
              <rect
                class={never ? "job never" : "job"}
                x={x(start)}
                y={y - (tall ? 6 : 3)}
                width={Math.max(3, x(end) - x(start))}
                height={tall ? 12 : 6}
                rx={tall ? 3 : 2}
              >
                <title>{`${jobName(j.name)}: ${WORDS[stands] ?? stands}, ${never ? "" : `waited ${lasted((start - at(j.queued)) / 1000)}, `}${never ? "never got a machine in" : "ran"} ${lasted((end - start) / 1000)}`}</title>
              </rect>
            )}
          </g>
        );
      })}
      {live && <line class="now" x1={x(now)} x2={x(now)} y1="0" y2={H} />}
      {tall &&
        Array.from({ length: Math.floor(minutes / step) + 1 }, (_, i) => (
          <text
            key={i}
            x={Math.min(x(from + i * step * 60_000), W)}
            y={H + 16}
            text-anchor={x(from + i * step * 60_000) > W - 40 ? "end" : "start"}
          >
            {i === 0 ? "0" : `${i * step} min`}
          </text>
        ))}
    </svg>
  );
}

export function Failures({ list }: { list: Failure[] }) {
  return (
    <div class="plate">
      {list.map((f, i) => (
        <article class="failure" key={i}>
          <h3>{f.name}</h3>
          <p class="small quiet">
            {f.suite}
            {f.file && (
              <>
                {", "}
                <code>
                  {f.file}
                  {f.line ? `:${f.line}` : ""}
                </code>
              </>
            )}
          </p>
          {f.message && <pre>{f.message}</pre>}
          {f.output && f.output !== f.message && (
            <details>
              <summary class="small">Output</summary>
              <pre class="output">{f.output}</pre>
            </details>
          )}
          {f.command && <Command text={f.command} />}
        </article>
      ))}
    </div>
  );
}

/** What a run did, for its own page and for a pull request's. */
const NOTHING: Going[] = [];
export function RunBody({ run }: { run: Detail }) {
  const live = run.state === "running" || run.state === "queued";
  const at = `${run.repo}/${run.id}`;
  const now = useData<Going[]>(`runs/${at}/live`, (w) => live && w === `live:${at}`).data ?? NOTHING;
  const known = new Set(run.failures.map((f) => f.name));
  const early = live ? now.flatMap((g) => g.broken.map((b) => ({ ...b, suite: g.suite }))).filter((b) => !known.has(b.name)) : [];
  if (!run.jobs.length) return <NoJobs run={run} />;
  const before = run.jobs.filter(kept).length;
  const why = run.failures.length || run.broken.length || run.state !== "failed";
  return (
    <>
      <div class="plate pad">
        <Line jobs={run.jobs} of={run.state} live={live} tall />
        {before > 0 && (
          <p class="small quiet" style={{ marginTop: "0.75rem" }}>
            {before === 1 ? "One job passed in an earlier attempt and was" : `${before} jobs passed in an earlier attempt and were`} not run
            again.
          </p>
        )}
      </div>
      {!why && (
        <section>
          <Empty title="It failed, and no test is named for it">
            {run.recorded
              ? "Something around the tests failed. Open the job below that is marked Failed: the end of its log says what."
              : "What its suites found has not been read yet, or they never got to write it down. Open the job below that is marked Failed: the end of its log says what happened."}
          </Empty>
        </section>
      )}
      {early.length > 0 && (
        <section>
          <h2>{early.length === 1 ? "One test has failed so far" : `${early.length} tests have failed so far`}</h2>
          <ul class="plate entries">
            {early.map((b, i) => (
              <Entry key={i} title={b.name} lines={[b.suite, lasted(b.seconds)]} state={<Status of="failed" />} />
            ))}
          </ul>
          <p class="small quiet found-out">Each runs once more by itself before it counts. What it said is here when its suite ends.</p>
        </section>
      )}
      {run.failures.length > 0 && (
        <section>
          <h2>{run.failures.length === 1 ? "One failure" : `${run.failures.length} failures`}</h2>
          <Failures list={run.failures} />
        </section>
      )}
      {run.broken.length > 0 && (
        <section>
          <h2>Not this repository's to fix</h2>
          <ul class="plate">
            {run.broken.map((b, i) => (
              <li key={i}>
                <p class="title">{b.name}</p>
                {b.error && <pre class="quiet">{b.error}</pre>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {run.flakes.length > 0 && (
        <section>
          <h2>Failed once, then passed by itself</h2>
          <Failures list={run.flakes} />
        </section>
      )}
      <section>
        <h2>Suites</h2>
        <Suites run={run} now={now} />
      </section>
    </>
  );
}

/** A run that has nothing to show: why, and what comes next. */
function NoJobs({ run }: { run: Detail }) {
  const github = (
    <a href={run.url} target="_blank" rel="noreferrer">
      GitHub's page of it
    </a>
  );
  if (run.state === "queued" && run.held) return <Held run={run} />;
  if (run.state === "queued")
    return (
      <Empty title="It has not started yet">
        It is waiting for GitHub to give it a machine, which usually takes less than a minute. Its suites show here as soon as it has one.
      </Empty>
    );
  if (run.state === "running")
    return (
      <Empty title="It is being planned">
        Standards looks at what changed and works out which suites have to run. They show here in a moment.
      </Empty>
    );
  if (run.state === "cancelled")
    return (
      <Empty title="It was stopped before anything ran">
        So there are no suites and no results, and nothing failed. Somebody cancelled it, or a newer run of the same branch took its place:
        GitHub keeps only the newest one waiting, and that one checks everything this one would have.
      </Empty>
    );
  return (
    <Empty title="It ended without running anything">
      GitHub did not start a single job of it. That is mostly a mistake in the workflow file, or a limit of the account. {github} says
      which.
    </Empty>
  );
}

/** Runs of one branch go one after the other. Which one this waits for, where that is known. */
function Held({ run }: { run: Detail }) {
  const going = useData<{ runs: Run[] }>(`runs?repo=${run.repo}&state=running&most=20`).data?.runs ?? [];
  const first = going.find((r) => r.id < run.id && r.branch === run.branch && r.mode !== "one" && r.state === "running");
  return (
    <Empty title="It waits for the run before it">
      Runs of the same branch go one after the other, so that each finds things as the one before left them. It starts by itself once{" "}
      {first ? <Link to={`/runs/${first.repo}/${first.id}`}>{first.title}</Link> : "that one"} has ended. If a newer one comes meanwhile,
      that one takes its place.
    </Empty>
  );
}

/** A suite that runs: how many of its tests have ended, and the newest of them. */
function Moving({ job, now }: { job: Job; now: Going }) {
  const ran = now.passed + now.failed;
  return (
    <details class="file">
      <summary class="suite">
        <span class="title">{jobName(job.name)}</span>
        <span class="quiet small">
          {ran
            ? `${ran.toLocaleString()} ${ran === 1 ? "test" : "tests"} so far`
            : now.doing
              ? `Getting ready: ${now.doing}`
              : "Getting ready"}
        </span>
        <Status of={now.failed ? "failed" : "running"} text={now.failed ? `${now.failed} failed` : undefined} />
      </summary>
      {!now.last.length && (
        <p class="pad quiet">No test of it has ended yet. First its machine is set up: tools, packages, and what the tests need running.</p>
      )}
      {!now.last.length && now.steps.length > 0 && (
        <ul class="newest" aria-label="What is ready">
          {now.steps.map((s, i) => (
            <li key={i} class={i === now.steps.length - 1 ? "arrives" : ""}>
              <Status of={s.ok ? "passed" : "standards"} text={s.ok ? "Ready" : undefined} />
              <span class="name">{s.name}</span>
              <span class="num small quiet">{lasted(s.seconds)}</span>
            </li>
          ))}
        </ul>
      )}
      <ul class="newest" aria-label="The newest tests">
        {now.last.map((t, i) => (
          <li key={`${ran + now.skipped - i}`} class={i === 0 ? "arrives" : ""}>
            <Status of={t.verdict} />
            <span class="name">{t.name}</span>
            <span class="num small quiet">{lasted(t.seconds)}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function Suites({ run, now }: { run: Detail; now: Going[] }) {
  const all = run.jobs.flatMap((j) => (j.suites ?? []).map((s) => ({ ...s, job: j })));
  const shown = run.jobs.filter((j) => !j.suites?.length);
  return (
    <div class="plate">
      {all.map((s) => {
        const ran = s.tests.filter((t) => t.verdict !== "skipped");
        const bad = ran.filter((t) => t.verdict === "failed" || t.verdict === "timed-out").length;
        return (
          <details key={s.id} class="file">
            <summary class="suite">
              <span class="title">{s.id}</span>
              <span class="quiet small">{`${ran.length} ${ran.length === 1 ? "check" : "checks"} in ${lasted(s.runner_seconds)}`}</span>
              <Status
                of={
                  bad
                    ? "failed"
                    : s.steps.some((x) => !x.ok)
                      ? "standards"
                      : s.job.suites!.length > 1
                        ? "passed"
                        : jobStands(s.job, run.state)
                }
                text={bad ? `${bad} failed` : undefined}
              />
            </summary>
            {!s.tests.length && (
              <p class="pad quiet">
                {s.steps.some((x) => !x.ok)
                  ? "It never got to its tests: standards could not get its machine ready."
                  : "It wrote down no checks of its own. Its log has what it did."}
              </p>
            )}
            <table class="list">
              <tbody>
                {s.tests.map((t, i) => (
                  <tr key={i}>
                    <td style={{ overflowWrap: "anywhere" }}>{t.name}</td>
                    <td class="num small">{lasted(t.seconds)}</td>
                    <td>
                      <Status of={t.verdict} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div class="pad log">
              <Log repo={run.repo} run={run.id} job={s.job} />
            </div>
          </details>
        );
      })}
      {shown.map((j) => {
        const going = !j.ended && now.find((g) => g.job === jobName(j.name));
        return going ? <Moving key={j.id} job={j} now={going} /> : <Quiet key={j.id} run={run} job={j} />;
      })}
    </div>
  );
}

function Quiet({ run, job: j }: { run: Detail; job: Job }) {
  return (
    <details class="file">
      <summary class="suite">
        <span class="title">{jobName(j.name)}</span>
        <span class="quiet small">{j.started && j.ended ? lasted((+new Date(j.ended) - +new Date(j.started)) / 1000) : ""}</span>
        <Status of={jobStands(j, run.state)} />
      </summary>
      <div class="pad log">
        <Log repo={run.repo} run={run.id} job={j} />
      </div>
    </details>
  );
}

/** What a job printed. It is read when somebody asks for it, which can take GitHub a few seconds. */
function Log({ repo, run, job }: { repo: string; run: number; job: Job }) {
  const [text, setText] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (job.state === "cancelled" && !job.started)
    return <span class="small quiet">It was cancelled before it started, so there is no log.</span>;
  if (!job.ended)
    return (
      <span class="small quiet">
        {job.started
          ? "It is running. GitHub gives its log out once it has ended."
          : "It has not started yet. Its log is here once it has ended."}
      </span>
    );
  if (text !== undefined)
    return text.trim() ? (
      <pre class="output">{text}</pre>
    ) : (
      <span class="small quiet">Its log is empty: it ended without printing anything.</span>
    );
  const read = async () => {
    setBusy(true);
    setError("");
    try {
      const l = await call<{ text: string; cut: boolean }>("GET", `runs/${repo}/${run}/jobs/${job.id}/log`);
      setText((l.cut ? "… (its end)\n" : "") + l.text.replace(/^\S+Z /gm, "").replace(/\u001b\[[0-9;]*m/g, ""));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" class={`button ${busy ? "busy" : ""}`} disabled={busy} aria-busy={busy} onClick={() => void read()}>
        {busy ? "Reading the log…" : error ? "Try again" : "Show the log"}
      </button>
      {error && <span class="small bad-word">{error}</span>}
      {busy && <Reading lines={6} />}
    </>
  );
}
