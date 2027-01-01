// What the demo has beyond the recording: a run and a pull request for each way one can stand, and everything
// that can need somebody. No list has them unless a journey says so.
import { type Detail, type Failure, type File, type Job, type Pull, type PullPage, type State } from "../api";
import { said as review, undecided } from "./reviews";
import { type How, moved, type World } from "./world";

const HOUR = 3600_000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
export const REPO = "alex/atlas";
export const TOO_LONG =
  "Rebuild the whole importer around streaming rows so that a country with four hundred million addresses fits into the memory of a small server without giving up the order";

/** Runs no list has: one for each way a run can stand. The number is its address. */
export function runs(w: World): Record<string, number> {
  const ids: Record<string, number> = {};
  let id = 9000;
  const add = (name: string, d: Detail, to: Partial<Detail>) => {
    const made = { ...d, ...to, id: ++id };
    ids[name] = id;
    w.kind.run(made);
    return made;
  };
  const from = (d: Detail, back: number) => moved(d, Date.now() - back - Date.parse(d.created));
  const good = from(w.like(REPO, "main", "passed"), 2 * HOUR);
  const bad = from(w.like(REPO, "pr", "failed"), HOUR);
  const night = from(w.like(REPO, "nightly", "passed"), 9 * HOUR);
  const clean: Partial<Detail> = { failures: [], flakes: [], broken: [] };
  const begun = (d: Detail): Detail => {
    const { ended: _, tests: __, failed: ___, minutes: ____, flaky: _____, ...rest } = d;
    return { ...rest, recorded: false } as Detail;
  };
  const open = begun({
    ...good,
    created: ago(20_000),
    started: ago(20_000),
    mode: "pr",
    pull: 213,
    branch: "legend",
    title: "A legend for the map",
  });
  const stopped = (j: Job, i: number): Job => {
    if (i < 2) return j;
    const { suites: _, started, ended: __, ...rest } = j;
    return { ...rest, state: "cancelled", ...(i === 2 && started ? { started } : {}), ended: j.ended! };
  };

  add("before", open, {
    pull: undefined as never,
    ...clean,
    state: "running",
    jobs: [],
    mode: "main",
    branch: "main",
    title: "The run before it",
  });
  add("queued", open, { ...clean, state: "queued", jobs: [], title: "Waits for a machine" });
  add("held", open, {
    pull: undefined as never,
    ...clean,
    state: "queued",
    held: true,
    branch: "main",
    jobs: [],
    mode: "main",
    title: "Waits for the run before it",
  });
  const over = from(w.like(REPO, "pr", "passed"), 6 * 60_000);
  add("adding", over, {
    ...clean,
    state: "running",
    adding: true,
    ended: undefined as never,
    recorded: false,
    title: "Has passed, but for its report",
    jobs: over.jobs.map((j) => {
      const { started: _, ended: __, ...waits } = j;
      return /required/.test(j.name) ? { ...waits, state: "queued" as const } : j;
    }),
  });
  add("planned", open, { ...clean, state: "running", jobs: [], title: "Is being planned" });
  // (its first three jobs have just ended, and one has a machine and has said nothing yet)
  const three = Math.max(...bad.jobs.slice(0, 3).map((j) => Date.parse(j.ended!))) - Date.parse(bad.created) + 5000;
  add("stopping", begun(from(bad, three)), {
    ...clean,
    state: "running",
    stopping: true,
    title: "Is being cancelled",
    jobs: from(bad, three).jobs.map(
      (j, i) =>
        (i < 3
          ? j
          : {
              ...j,
              state: (i === 3 ? "running" : "queued") as State,
              suites: [],
              started: i === 3 ? ago(4000) : undefined,
              ended: undefined,
            }) as Job,
    ),
  });
  add("never began", good, { ...clean, state: "cancelled", jobs: [], recorded: false, title: "Was cancelled before anything ran" });
  add("cancelled", good, {
    ...clean,
    state: "cancelled",
    recorded: false,
    pull_is: "closed",
    jobs: good.jobs.map(stopped),
    title: "Was cancelled halfway",
  });
  add("nothing", good, { ...clean, state: "failed", jobs: [], recorded: false, title: "Ended without running anything" });
  add("unplanned", bad, {
    ...clean,
    state: "failed",
    recorded: false,
    title: "Could not be planned",
    jobs: bad.jobs.slice(0, 1).map(({ suites: _, ...j }) => ({ ...j, name: "ci / plan", state: "failed" })),
    unplanned: ["suite.unit.timeout: not a key; time limits come from each test's history"],
  });
  add("unexplained", bad, {
    ...clean,
    state: "failed",
    title: "Failed, and no test is named",
    jobs: bad.jobs.map((j) => ({
      ...j,
      suites: (j.suites ?? []).map((s) => ({ ...s, tests: s.tests.map((t) => ({ ...t, verdict: "passed" })) })),
    })),
  });
  add("unread", bad, {
    ...clean,
    state: "failed",
    recorded: false,
    title: "Failed, and was not read yet",
    jobs: bad.jobs.map(({ suites: _, ...j }) => j),
  });
  const one = bad.failures[0]!;
  const many: Failure[] = [
    {
      ...one,
      name: "a_test_with_a_name_so_long_that_it_does_not_fit_on_a_line_of_any_phone_there_is::and_goes_on::and_on::without_a_single_space",
      verdict: "timed-out",
      message: "It ran for 10 minutes, which is as long as a test may.",
    },
    {
      ...one,
      name: "says only one line",
      message: "expected 200, got 502",
      output: "",
      command: "standards run unit 'says only one line'",
    },
    { ...one, name: "says nothing at all", message: "", output: "", file: "", command: "" },
    ...Array.from({ length: 9 }, (_, i) => ({
      ...one,
      name: `import::case_${i + 1}`,
      output: Array.from({ length: 60 }, (_, n) => `row ${n}: worker ${n % 4} took it after ${n * 13} ms`).join("\n"),
    })),
  ];
  const verdicts = ["timed-out", "failed", "skipped"];
  const ended = (j: Job) => ({
    ...j,
    suites: j.suites?.map((s) => ({ ...s, tests: s.tests.map((t, i) => ({ ...t, verdict: verdicts[i] ?? t.verdict })) })) ?? [],
  });
  add("many", bad, {
    failures: many,
    failed: many.length,
    title: "Twelve tests failed",
    jobs: bad.jobs.map((j) => (/unit/.test(j.name) ? ended(j) : j)),
  });
  add("flaky", from(w.like(REPO, "pr", "passed"), 3 * HOUR), {
    flakes: many.slice(1, 3).map((f) => ({ ...f, verdict: "passed", attempts: 2 })),
    flaky: 2,
    title: "Two tests passed on the second try",
  });
  const heldUp = from(w.like(REPO, "pr", "standards"), 4 * HOUR);
  add("standards", heldUp, { title: "standards could not finish it", again: true });
  add("lost", heldUp, {
    title: "Two jobs without a machine",
    jobs: heldUp.jobs.map((j) => {
      if (/e2e/.test(j.name)) return { ...j, state: "cancelled" as State, suites: [] };
      if (!/unit/.test(j.name)) return j;
      const { started: _, suites: __, ...rest } = j;
      return { ...rest, state: "cancelled" as State };
    }),
  });
  const again = Date.now() - 6 * 60_000;
  add("again", bad, {
    ...clean,
    attempt: 3,
    state: "passed",
    title: "Passed at the third attempt",
    started: new Date(again).toISOString(),
    ended: ago(60_000),
    jobs: bad.jobs.map((j, i) =>
      j.state === "passed" && i !== 3
        ? { ...j, queued: new Date(again).toISOString() }
        : {
            ...moved(j, again - Date.parse(j.queued)),
            state: "passed" as State,
            suites: j.suites?.map((s) => ({ ...s, tests: s.tests.map((t) => ({ ...t, verdict: "passed" })) })) ?? [],
          },
    ),
  });
  add("night", night, {
    title: "A night with thirty jobs",
    jobs: Array.from({ length: 30 }, (_, i) => ({
      ...moved(night.jobs[i % night.jobs.length]!, (i % 7) * 40_000),
      id: 5000 + i,
      name: `ci / restore (${["ubuntu", "debian", "fedora", "rocky", "arch", "opensuse"][i % 6]!}, ${i + 1})`,
    })),
  });
  add("release", from(w.like(REPO, "release", "passed"), 30 * HOUR), {});
  add("one", good, { mode: "one", title: "One suite, static", jobs: good.jobs.slice(0, 1), tests: 4 });
  add("quiet", good, {
    title: "Suites that wrote nothing down",
    jobs: good.jobs.map((j, i) => ({
      ...j,
      suites:
        i % 2
          ? []
          : (j.suites ?? []).map((s) => ({
              ...s,
              tests: [],
              steps: i ? s.steps : [{ name: "set up the toolchain", seconds: 90, ok: false, error: "the download ended early" }],
            })),
    })),
  });
  add("long", good, { title: TOO_LONG, branch: "a-branch-whose-name-is-as-long-as-somebody-once-thought-would-be-helpful-to-everyone" });
  return ids;
}

/** Pull requests no list has: one for each way one can stand. */
export function pulls(w: World): Record<string, number> {
  const numbers: Record<string, number> = {};
  let number = 300;
  const ready = w.likePull("alex/harbor/41");
  const talked = w.likePull(`${REPO}/212`);
  const face = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><rect width="40" height="40" fill="#143a34"/><text x="20" y="27" text-anchor="middle" font-size="20" fill="#f3f8f5" font-family="sans-serif">a</text></svg>')}`;
  const add = (name: string, p: Partial<Pull>, page: Partial<PullPage> & { without?: boolean } = {}, files?: File[]) => {
    const { without, ...rest } = page;
    const made: PullPage = {
      ...ready,
      ...rest,
      pull: { ...ready.pull, repo: REPO, number: ++number, url: `https://github.com/${REPO}/pull/${number}`, ...p },
    };
    if (without) delete made.run;
    numbers[name] = number;
    w.kind.pull(made, files);
  };
  const said = talked.talk.map((s) => (s.kind === "comment" ? { ...s, avatar: face } : s));
  add("ready", { title: "Ready, and reviewed by agents", merge: "ready", ci: "passed", review: "reviewed" });
  add("due", { title: "Nobody has reviewed it yet", merge: "review", ci: "passed", review: "due" }, { talk: [], review: undefined });
  add(
    "late",
    { title: "Reviewed, and changed since", merge: "review", ci: "passed", review: "due" },
    { review: { ...ready.review!, current: false } },
  );
  add(
    "finding",
    { title: "Something was found that is yours to decide", merge: "finding", ci: "passed", review: "open", findings: 1 },
    { talk: [], review: review(ready.pull, { summary: "Exports carry the shop’s own time zone. I would not merge it yet." }, undecided()) },
  );
  add(
    "findings",
    { title: "Two findings are open", merge: "finding", ci: "passed", review: "open", findings: 2 },
    {
      talk: [],
      review: review(
        ready.pull,
        { agents: 1, summary: "Exports can be scheduled. Two things are open.", more: 5 },
        [...undecided(), ...undecided()].filter((f) => f.state === "open"),
      ),
    },
  );
  add(
    "waiting",
    { title: "Its CI is running", merge: "waiting", ci: "running", review: "due" },
    { review: { ...ready.review!, is: "due" } },
  );
  add("failing", { title: "Its CI failed", merge: "failing", ci: "failed", review: "reviewed" }, { ...talked, talk: said });
  add(
    "standards",
    { title: "standards could not finish its CI", merge: "standards", ci: "standards", review: "none" },
    { review: undefined, run: w.likePull(`${REPO}/211`).run! },
  );
  add("behind", { title: "Behind its base", merge: "behind", ci: "passed", review: "reviewed" });
  add(
    "conflicts",
    { title: "Conflicts with its base, so no CI began", merge: "conflicts", ci: "none", review: "none" },
    { review: undefined, without: true },
  );
  add("checking", { title: "GitHub is still working out whether it can be merged", merge: "checking", ci: "passed", review: "reviewed" });
  add("draft", { title: "A draft", merge: "draft", ci: "passed", review: "none", draft: true }, { review: undefined });
  add(
    "bot",
    {
      title: "Bump tokio from 1.40.0 to 1.41.0",
      merge: "ready",
      ci: "passed",
      review: "none",
      bot: true,
      author: "dependabot[bot]",
      branch: "dependabot/cargo/tokio-1.41.0",
    },
    { review: undefined },
  );
  add(
    "bare",
    { files: 0, title: "Without a word, without a comment", merge: "ready", ci: "passed", review: "none" },
    { body: "", talk: [], review: undefined },
    [],
  );
  add(
    "long",
    {
      title: TOO_LONG,
      merge: "waiting",
      ci: "running",
      review: "open",
      findings: 1,
      files: 41,
      added: 2874,
      removed: 1209,
      branch: "a-branch-whose-name-is-as-long-as-somebody-once-thought-would-be-helpful",
    },
    {
      talk: [
        ...said,
        ...said.map((s) => ({ ...s, at: ago(HOUR), url: `${s.url}#2`, kind: "review" as const, state: "approved" })),
        ...said.map((s) => ({ ...s, at: ago(HOUR / 2), url: `${s.url}#3`, kind: "review" as const, state: "changes_requested" })),
      ],
      body: `<h2>All that GitHub can write</h2><p>Words, <strong>strong ones</strong>, <em>others</em>, <code>code</code> and <a href="https://github.com">a link</a>.</p><ul class="contains-task-list"><li class="task-list-item"><input type="checkbox" checked disabled> Done</li><li class="task-list-item"><input type="checkbox" disabled> Not done</li></ul><table><thead><tr><th>What</th><th>Before</th><th>After</th></tr></thead><tbody><tr><td>A country</td><td>41 min</td><td>9 min</td></tr><tr><td>A town</td><td>12 s</td><td>3 s</td></tr></tbody></table><pre><code>let rows = import.read(path)?;\nassert_eq!(rows.len(), 400_000_000, "and a line that is too long for the page to hold without scrolling sideways");</code></pre><blockquote><p>Somebody said this before.</p></blockquote><details><summary>More of it</summary><p>What is folded away.</p></details><hr><ol><li>One</li><li>Two</li></ol>`,
    },
    files(),
  );
  add(
    "pictures",
    { title: "Its screens were photographed", merge: "ready", ci: "passed", review: "reviewed" },
    { talk: [...ready.talk, { ...said.find((s) => s.kind === "comment")!, avatar: face, at: ago(HOUR / 3), body: pictures() }] },
  );
  add("merged", { title: "Was merged", state: "merged", merge: "", ci: "passed", review: "reviewed", ended: ago(3 * HOUR) });
  add(
    "closed",
    { title: "Was closed", state: "closed", merge: "", ci: "failed", review: "none", ended: ago(26 * HOUR) },
    { without: true },
  );
  return numbers;
}

/** What `standards wait` writes of the pictures an agent took, as GitHub has it in HTML. */
function pictures(): string {
  const shot = (device: string, light: string, browser: string) => {
    const [w, h] = device === "phone" ? [390, 844] : [1280, 800];
    const [paper, ink, soft] = light === "day" ? ["#f4f7f5", "#16302b", "#cfdcd6"] : ["#0d1917", "#dcebe5", "#243a35"];
    const rows = Array.from(
      { length: 6 },
      (_, i) => `<rect x="24" y="${130 + i * 92}" width="${w - 48}" height="72" rx="12" fill="${soft}"/>`,
    );
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="100%" height="100%" fill="${paper}"/><text x="24" y="84" font-size="40" fill="${ink}" font-family="sans-serif">Import</text>${rows.join("")}</svg>`;
    return `<a href="https://github.com"><img src="data:image/svg+xml,${encodeURIComponent(svg)}" width="${device === "phone" ? 120 : 250}" alt="import ${device}-${light}-${browser}"></a>`;
  };
  const views = ["phone", "computer"].flatMap((d) => ["day", "night"].map((l) => [d, l] as const));
  const rows = ["chromium", "webkit"].map((b) => `<tr><td>${b}</td>${views.map(([d, l]) => `<td>${shot(d, l, b)}</td>`).join("")}</tr>`);
  return `<h3>What it looks like</h3><p><em>Taken at <code>4f1c9a2</code>. Each opens in its own size.</em></p><h4>import</h4><table><thead><tr><th></th>${views.map(([d, l]) => `<th>${d}, ${l}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
}

function files(): File[] {
  const big = Array.from(
    { length: 1400 },
    (_, i) => `${i % 5 === 1 ? "-" : i % 5 === 2 ? "+" : " "}    let row_${i} = clean(rows[${i}], "street ${i}")?; // the ${i}th`,
  ).join("\n");
  return [
    { filename: "src/import.rs", status: "modified", additions: 280, deletions: 280, patch: `@@ -1,1400 +1,1400 @@ impl Import {\n${big}` },
    { filename: "src/tiles/cache.rs", previous_filename: "src/cache.rs", status: "renamed", additions: 0, deletions: 0, patch: "" },
    { filename: "assets/pin.png", status: "added", additions: 0, deletions: 0, patch: "" },
    {
      filename: "web/map.ts",
      status: "added",
      additions: 4,
      deletions: 0,
      patch: `@@ -0,0 +1,4 @@\n+export const zoom = (at: Point, by: number): View => ({\n+  ...view,\n+  scale: view.scale * by, // around the pointer, and this is a line that goes on and on until it does not fit on any screen that anybody has\n+});`,
    },
    {
      filename: "config/old.toml",
      status: "removed",
      additions: 0,
      deletions: 3,
      patch: `@@ -1,3 +0,0 @@\n-[cache]\n-size = 512\n-keep = "7d"`,
    },
  ];
}

export function needs(w: World): NonNullable<How["needs"]> {
  const run = runs(w);
  const pull = (merge: string, title: string, number: number): Pull => ({
    repo: REPO,
    number,
    title,
    author: "alex",
    bot: false,
    draft: false,
    state: "open",
    branch: "x",
    base: "main",
    commit: "",
    created: ago(HOUR),
    updated: ago(HOUR),
    added: 1,
    removed: 1,
    files: 1,
    url: "",
    merge,
    ci: "passed",
    review: "none",
  });
  return [
    {
      kind: "red",
      repo: REPO,
      title: "Main is red",
      text: "The last run on the default branch failed.",
      link: `/runs/${REPO}/${run["many"]!}`,
      at: ago(HOUR),
    },
    {
      kind: "nightly",
      repo: REPO,
      title: "The nightly run failed",
      text: "Everything, on every system, once a night.",
      link: `/runs/${REPO}/${run["night"]!}`,
      at: ago(7 * HOUR),
    },
    {
      kind: "release",
      repo: REPO,
      title: "The release failed",
      text: "Release (minor)",
      link: `/runs/${REPO}/${run["release"]!}`,
      at: ago(30 * HOUR),
    },
    {
      kind: "merge",
      repo: "alex/harbor",
      title: "Retries wait longer each time",
      text: "Everything passed.",
      link: "/pulls/alex/harbor/41",
      pull: { ...pull("ready", "Retries wait longer each time", 41), repo: "alex/harbor" },
      at: ago(HOUR),
    },
    {
      kind: "merge",
      repo: REPO,
      title: "GitHub is still working out whether it can be merged",
      text: "Everything passed.",
      link: `/pulls/${REPO}/308`,
      pull: pull("checking", "", 308),
      at: ago(2 * HOUR),
    },
    {
      kind: "standards",
      repo: REPO,
      title: "Bump serde from 1.0.219 to 1.0.221",
      text: "Nothing of the change failed; standards could not finish.",
      link: `/pulls/${REPO}/211`,
      pull: pull("standards", "", 211),
      at: ago(3 * HOUR),
    },
  ];
}

export const NO_KEY = {
  title: "Apple’s key is missing",
  text: "Apple signs apps only for members of its Developer Program, for 99 dollars a year. Join there. Then a terminal asks for the key: standards setup iphone.",
  link: "https://developer.apple.com/programs/enroll",
  again: false,
};
export const TERMS = {
  title: "Apple wants new terms accepted",
  text: "Nothing can be signed until then.",
  link: "https://developer.apple.com/account",
  again: false,
};
export const hasOlder = (w: World, repo: string) => {
  const a = w.app(repo);
  Object.assign(a.installed[0]!, { version: a.earlier[0]!.version, newer: true, since: ago(12 * 24 * HOUR) });
};
export const runsOut = (w: World, repo: string, days: number) =>
  Object.assign(w.app(repo).installed[0]!, { ends: new Date(Date.now() + days * 24 * HOUR).toISOString().slice(0, 10), newer: true });
export const signsNow = (w: World) => {
  w.app("alex/lantern").making = { version: "1.6.0", state: "signing", step: 9, of: 26, at: ago(40_000) };
  Object.assign(w.previews.get("alex/harbor/41")!, { state: "waiting", making: { state: "waiting", step: 0, of: 26, at: ago(9000) } });
};
