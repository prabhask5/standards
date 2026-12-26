// Everything the page can look like that does not come by just pressing around, each as one step of the demo.
// Whoever adds a state to a page adds it here: this list is how the look of the dashboard is checked.
import { type Detail, type Failure, type File, type Job, type Pull, type PullPage, type State } from "../api";
import { go } from "../router";
import { toast } from "../ui";
import { type How, moved, type World } from "./world";

export interface Scene {
  name: string;
  /** What to try or to look for. */
  says?: string;
  to?: string;
  how?: Partial<How>;
  /** Once the page is there. */
  then?: (w: World) => void | Promise<void>;
  /** Before it is there. */
  first?: (w: World) => void;
  /** Drawn over the page by the demo itself. */
  shows?: "pushes";
}
export interface Group {
  name: string;
  scenes: Scene[];
}

const HOUR = 3600_000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
const REPO = "alex/atlas";
const TEST = `/tests/${REPO}?test=${encodeURIComponent("unit::import::keeps_the_order")}`;
const TOO_LONG =
  "Rebuild the whole importer around streaming rows so that a country with four hundred million addresses fits into the memory of a small server without giving up the order";

const wait = (ms: number) => new Promise<void>((go) => window.setTimeout(go, ms));
/** Presses what has these words on it, as soon as it is there. */
async function press(words: string | RegExp, among = "button, a, summary, [role=tab]"): Promise<HTMLElement | undefined> {
  for (let i = 0; i < 60; i++) {
    const all = [...document.querySelectorAll<HTMLElement>(among)].filter(
      (e) => !e.closest(".demo, .demo-list") && e.offsetParent !== null,
    );
    const it = all.find((e) => (typeof words === "string" ? e.textContent?.trim() === words : words.test(e.textContent ?? "")));
    if (it) {
      it.click();
      return it;
    }
    await wait(50);
  }
  return undefined;
}
/** Waits until the page is there, and not what is shown before it. */
async function page(): Promise<void> {
  for (let i = 0; i < 100 && (!document.querySelector(".says") || document.querySelector(".waiting")); i++) await wait(50);
  await wait(200);
}
const choose = async (label: string, value: string) => {
  for (let i = 0; i < 60; i++) {
    const it = document.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`);
    if (it && [...it.options].some((o) => o.value === value)) {
      it.value = value;
      it.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    await wait(50);
  }
};
const scrollTo = async (words: string) => {
  for (let i = 0; i < 60; i++) {
    const it = [...document.querySelectorAll("h2")].find((e) => e.textContent?.startsWith(words));
    if (it) return void it.scrollIntoView({ block: "start" });
    await wait(50);
  }
};

const PAGES: [string, string][] = [
  ["Home", "/"],
  ["Pull requests, open", "/pulls"],
  ["Pull requests, merged and closed", "/pulls?show=past"],
  ["A pull request", `/pulls/${REPO}/212`],
  ["Runs", "/runs"],
  ["A run", `/runs/${REPO}/7675`],
  ["Tests", "/tests"],
  ["A test", TEST],
  ["Metrics", "/metrics"],
  ["Repositories", "/repos"],
  ["A repository", `/repos/${REPO}`],
  ["Standards", "/standards"],
  ["Settings", "/settings"],
];

/** Runs no list has: one for each way a run can stand. The number is its address. */
function runs(w: World): Record<string, number> {
  const ids: Record<string, number> = {};
  let id = 9000;
  const add = (name: string, d: Detail, to: Partial<Detail>) => {
    const made = { ...d, ...to, id: ++id };
    ids[name] = id;
    w.specimen.run(made);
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

  add("queued", open, { ...clean, state: "queued", jobs: [], title: "Waits for a machine" });
  add("held", open, {
    pull: undefined as never,
    ...clean,
    state: "queued",
    held: true,
    jobs: [],
    mode: "main",
    title: "Waits for the run before it",
  });
  add("planned", open, { ...clean, state: "running", jobs: [], title: "Is being planned" });
  add("stopping", begun(from(bad, 150_000)), {
    ...clean,
    state: "running",
    stopping: true,
    title: "Is being cancelled",
    jobs: from(bad, 150_000).jobs.map(
      (j, i) => (i < 3 ? j : { ...j, state: "queued" as State, suites: [], started: undefined, ended: undefined }) as Job,
    ),
  });
  add("never began", good, { ...clean, state: "cancelled", jobs: [], recorded: false, title: "Was cancelled before anything ran" });
  add("cancelled", good, { ...clean, state: "cancelled", recorded: false, jobs: good.jobs.map(stopped), title: "Was cancelled halfway" });
  add("nothing", good, { ...clean, state: "failed", jobs: [], recorded: false, title: "Ended without running anything" });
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
  add("many", bad, { failures: many, failed: many.length, title: "Twelve tests failed" });
  add("flaky", from(w.like(REPO, "pr", "passed"), 3 * HOUR), {
    flakes: many.slice(1, 3).map((f) => ({ ...f, verdict: "passed", attempts: 2 })),
    flaky: 2,
    title: "Two tests passed on the second try",
  });
  const heldUp = from(w.like(REPO, "pr", "standards"), 4 * HOUR);
  add("standards", heldUp, { title: "Standards could not finish it" });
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
function pulls(w: World): Record<string, number> {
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
    w.specimen.pull(made, files);
  };
  const said = talked.talk.map((s) => (s.kind === "comment" ? { ...s, avatar: face } : s));
  add("ready", { title: "Ready, and reviewed by an agent", merge: "ready", ci: "passed", review: "reviewed" });
  add("due", { title: "Ready, and its review is due", merge: "ready", ci: "passed", review: "due" });
  add("waiting", { title: "Its CI is running", merge: "waiting", ci: "running", review: "none" });
  add("failing", { title: "Its CI failed", merge: "failing", ci: "failed", review: "reviewed" }, { ...talked, talk: said });
  add(
    "standards",
    { title: "Standards could not finish its CI", merge: "standards", ci: "standards", review: "none" },
    { run: w.likePull(`${REPO}/211`).run! },
  );
  add("behind", { title: "Behind its base", merge: "behind", ci: "passed", review: "reviewed" });
  add("conflicts", { title: "Conflicts with its base, so no CI began", merge: "conflicts", ci: "none", review: "none" }, { without: true });
  add("checking", { title: "GitHub is still working out whether it can be merged", merge: "checking", ci: "passed", review: "reviewed" });
  add("draft", { title: "A draft", merge: "draft", ci: "passed", review: "none", draft: true });
  add("bot", {
    title: "Bump tokio from 1.40.0 to 1.41.0",
    merge: "ready",
    ci: "passed",
    review: "none",
    bot: true,
    author: "dependabot[bot]",
    branch: "dependabot/cargo/tokio-1.41.0",
  });
  add(
    "bare",
    { files: 0, title: "Without a word, without a comment", merge: "ready", ci: "passed", review: "none" },
    { body: "", talk: [] },
    [],
  );
  add(
    "long",
    {
      title: TOO_LONG,
      merge: "waiting",
      ci: "running",
      review: "due",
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

export function scenes(w: World): Group[] {
  const run = runs(w);
  const pull = pulls(w);
  const at = (name: string) => `/runs/${REPO}/${run[name]!}`;
  const pr = (name: string) => `/pulls/${REPO}/${pull[name]!}`;
  const PAIR = `/pair?name=DevRex&challenge=${"k3Jd9xQ2".padEnd(43, "a")}`;

  return [
    {
      name: "Start and sign in",
      scenes: [
        {
          name: "The page starts",
          says: "The first thing there is, for as long as the server has not answered. It stays until you go on.",
          to: "/",
          how: { pace: "never", only: /\/auth\/session/ },
        },
        {
          name: "Signed in, and the first page arrives",
          says: "From the start to the first page, at the pace of a slow phone.",
          to: "/",
          how: { pace: "slow" },
        },
        { name: "The server is not there", to: "/", how: { gone: true } },
        {
          name: "The very first visit",
          says: "The setup key begins with “demo”; any other is refused. Then a passcode twice; two different ones begin again.",
          to: "/",
          how: { session: { passcode: false, signed_in: false, github: false } },
        },
        {
          name: "Sign in",
          says: "The passcode is 123456. Any other shakes the keypad, and after five there is a wait.",
          to: "/",
          how: { session: { signed_in: false } },
        },
        {
          name: "Signing in, not answered yet",
          to: "/",
          how: { session: { signed_in: false }, busy: true },
          then: async () => {
            for (const k of ["1", "2", "3", "4", "5", "6"]) await press(k);
            await press("Sign in");
          },
        },
        {
          name: "Connect GitHub",
          says: "What every page shows until an App is connected. An App that exists is behind the line at the bottom: any number, and a key with PRIVATE KEY in it.",
          to: "/",
          how: { session: { github: false } },
          then: () => void press("I have an App for this dashboard already"),
        },
        {
          name: "GitHub is read for the first time",
          says: "The train stops at each repository, and the first page follows.",
          to: "/",
          first: (x) => readFirst(x),
        },
        {
          name: "The session ends while a page is open",
          says: "The next answer asks for the passcode, 123456.",
          to: "/runs",
          then: async () => {
            await wait(1200);
            w.signOut();
            w.tell("all");
            window.dispatchEvent(new Event("signed-out"));
          },
        },
        { name: "An app asks to be let in", to: `${PAIR}&back=devrex://paired` },
        { name: "An app on another device asks", says: "It compares six signs.", to: PAIR },
        { name: "An app was let in", to: `${PAIR}&back=devrex://paired`, then: () => void press("Let it in") },
        { name: "An app was not let in", to: `${PAIR}&back=devrex://paired`, then: () => void press("Not now") },
        { name: "An app that asks wrongly", to: "/pair?name=DevRex&back=devrex://paired", then: () => void press("Let it in") },
      ],
    },
    {
      name: "While it is read",
      scenes: [
        ...PAGES.map(([name, to]): Scene => ({
          name,
          says: "“Let it arrive”, above, shows how the words take its place.",
          to,
          how: { pace: "never", only: /\/api\// },
        })),
        {
          name: "The changes of a pull request",
          to: `/pulls/${REPO}/212`,
          how: { pace: "never", only: /\/files$/ },
          then: () => void press(/changed files?$/),
        },
        { name: "Parts of Settings", to: "/settings", how: { pace: "never", only: /hooks|audit|devices/ } },
        {
          name: "The last runs of a repository",
          to: `/repos/${REPO}`,
          how: { pace: "never", only: /\/runs$/ },
          then: () => scrollTo("Its last runs"),
        },
        { name: "A job's log", to: at("many"), how: { pace: "never", only: /\/log$/ }, then: openLog },
        {
          name: "A list that is asked something else",
          says: "What was there stays, paler, until the answer comes.",
          to: "/runs",
          then: async () => {
            await wait(700);
            w.how = { ...w.how, pace: "never", only: /\/runs$/ };
            await choose("How they ended", "failed");
          },
        },
        {
          name: "A button that works",
          says: "It says what it does, and cannot be pressed twice.",
          to: "/pulls",
          how: { busy: true, each: true },
          then: () => void press("Merge"),
        },
      ],
    },
    {
      name: "When something fails",
      scenes: [
        { name: "A page cannot be read", says: "“Try again” works once you press “Mend it”.", to: "/runs", how: { fails: /runs/ } },
        { name: "A page with parts that cannot be read", to: "/settings", how: { fails: /hooks|audit|devices/ } },
        { name: "The last runs of a repository", to: `/repos/${REPO}`, how: { fails: /\/runs$/ }, then: () => scrollTo("Its last runs") },
        {
          name: "The changes of a pull request",
          to: `/pulls/${REPO}/212`,
          how: { fails: /\/files$/ },
          then: () => void press(/changed files?$/),
        },
        { name: "A job's log", to: at("many"), how: { fails: /\/log$/ }, then: openLog },
        {
          name: "A list that is asked something else",
          to: "/runs",
          then: async () => {
            await wait(700);
            w.how = { ...w.how, fails: /\/runs$/ };
            await choose("How they ended", "failed");
          },
        },
        {
          name: "GitHub refuses what was pressed",
          to: "/pulls",
          how: { refuse: "GitHub: Base branch was modified. Review and try the merge again." },
          then: () => void press("Merge"),
        },
        {
          name: "The line is cut",
          says: "At the right above it says so. “Mend it”, and it is live again by itself.",
          to: "/",
          how: { cut: true },
        },
        { name: "GitHub was last read long ago", to: "/", how: { stale: true } },
        {
          name: "GitHub's webhooks do not arrive",
          to: "/",
          how: { deaf: "GitHub's webhooks do not arrive: the dashboard's address answered GitHub with 403." },
        },
        {
          name: "Webhooks, in Settings",
          to: "/settings",
          how: {
            hooks: {
              app: true,
              heard: ago(5 * HOUR),
              trouble: "The dashboard's address answered GitHub with 403. Is a sign-in in front of /hooks?",
              every: 7,
            },
          },
        },
        {
          name: "GitHub sent the owner back with an error",
          to: "/settings?error=GitHub%20did%20not%20make%20the%20App%3A%20the%20code%20was%20used%20already.",
        },
        { name: "The tag of standards cannot be read", to: "/standards", how: { standards: { channel: null } } },
        { name: "A page there is not", to: "/nothing-here" },
        { name: "A repository it cannot see", to: "/repos/alex/gone" },
        { name: "A run that is gone", to: `/runs/${REPO}/1` },
        { name: "A test that is gone", to: `/tests/${REPO}?test=unit::gone` },
      ],
    },
    {
      name: "When there is nothing",
      scenes: [
        ...PAGES.filter(([, to]) => !new RegExp(`${REPO}|gone`).test(to)).map(([name, to]): Scene => ({ name, to, how: { empty: true } })),
        { name: "Nothing needs you", to: "/", how: { needs: [] } },
        { name: "A search that finds nothing", to: "/tests", then: () => type("Find a test", "zebra") },
        {
          name: "A choice that finds nothing",
          to: "/runs",
          then: async () => {
            await choose("Repository", "alex/harbor");
            await choose("How they ended", "standards");
          },
        },
        { name: "No pull request of that kind", to: "/pulls", how: { people: true }, then: () => choose("Whose", "bots") },
        { name: "A pull request that changes nothing", to: pr("bare"), then: () => void press(/changed files?$/) },
        { name: "A pull request without words", to: pr("bare") },
        { name: "The pictures an agent took of its screens", to: pr("pictures") },
        { name: "A pull request whose CI has not begun", to: pr("conflicts"), then: () => void press("CI") },
        { name: "A closed one whose run is not known", to: pr("closed"), then: () => void press("CI") },
        { name: "A log that is empty", to: at("many"), how: { log: "" }, then: openLog },
        { name: "A test nothing has any more", to: `/tests/${REPO}?test=${encodeURIComponent("unit::nobody runs it any more")}` },
      ],
    },
    {
      name: "Pull requests, however they stand",
      scenes: [
        { name: "All of them in the list", to: "/pulls", how: { each: true } },
        { name: "Ready to merge", to: pr("ready") },
        { name: "The review is due", to: pr("due") },
        { name: "CI is running", to: pr("waiting") },
        { name: "CI failed", to: pr("failing") },
        { name: "CI failed, its CI tab", to: pr("failing"), then: () => void press(/^CI, /) },
        { name: "Held up by standards", to: pr("standards") },
        { name: "Held up, and Merge anyway is off", to: pr("standards"), how: { settings: { merge_anyway: false } } },
        { name: "Behind its base", to: pr("behind") },
        { name: "Conflicts", to: pr("conflicts") },
        { name: "GitHub is checking", to: pr("checking") },
        { name: "A draft", to: pr("draft") },
        { name: "A dependency's update", to: pr("bot") },
        { name: "Merged", to: pr("merged") },
        { name: "Closed", to: pr("closed") },
        { name: "Everything long, and all GitHub can write", to: pr("long") },
        {
          name: "A large change",
          says: "1,400 lines, a moved file, a picture, a new file and a deleted one.",
          to: pr("long"),
          then: () => void press(/changed files?$/),
        },
      ],
    },
    {
      name: "Runs, however they stand",
      scenes: [
        { name: "All of them in the list", to: "/runs", how: { each: true } },
        { name: "It waits for a machine", to: at("queued") },
        { name: "It waits for the run before it", to: at("held") },
        { name: "It is being planned", to: at("planned") },
        { name: "It is being cancelled", to: at("stopping") },
        { name: "Cancelled before anything ran", to: at("never began") },
        { name: "Cancelled halfway", to: at("cancelled") },
        { name: "It ended without running anything", to: at("nothing") },
        { name: "Twelve tests failed", to: at("many") },
        { name: "Failed, and no test is named", to: at("unexplained") },
        { name: "Failed, and was not read yet", to: at("unread") },
        { name: "Tests that passed the second time", to: at("flaky") },
        { name: "Standards could not finish it", to: at("standards") },
        {
          name: "Machines that never came",
          says: "One was lost while it worked, and the hollow bar never got one. GitHub calls both cancelled.",
          to: at("lost"),
        },
        { name: "The third attempt", says: "Only what ran again is drawn.", to: at("again") },
        { name: "A night with thirty jobs", to: at("night") },
        { name: "A release", to: at("release") },
        { name: "One suite", to: at("one") },
        { name: "Suites that wrote nothing down", to: at("quiet") },
        { name: "Everything long", to: at("long") },
        { name: "A job's log", to: at("many"), then: openLog },
      ],
    },
    {
      name: "Home, repositories, tests, settings",
      scenes: [
        { name: "Everything that can need you", to: "/", how: { needs: needs(run) } },
        { name: "One thing needs you", to: "/", how: { needs: needs(run).slice(0, 1) } },
        { name: "A release is being made, no run yet", to: `/repos/${REPO}`, how: { repo: { releasing: true } } },
        { name: "A release is being made", to: `/repos/${REPO}`, how: { repo: { releasing: true, making_run: run["release"]! } } },
        { name: "No release yet", to: `/repos/${REPO}`, how: { repo: { release: undefined as never } } },
        {
          name: "Main and the nightly are red",
          to: `/repos/${REPO}`,
          how: {
            repo: {
              main: "failed",
              nightly: "failed",
              issues: [1, 2].map((n) => ({
                repo: REPO,
                number: 90 + n,
                title: n === 1 ? "CI on main: 3 failures" : "The nightly run: 1 failure",
                url: `https://github.com/${REPO}/issues/${90 + n}`,
                created: ago(n * 5 * HOUR),
              })),
            },
          },
        },
        { name: "Suites and settings are not known yet", to: `/repos/${REPO}`, how: { repo: { suites: [], standard: [] } } },
        {
          name: "Everything is as the standard asks",
          to: `/repos/${REPO}`,
          how: {
            repo: {
              standard: ["How pull requests are merged", "Alerts and secret scanning", "README.md", "LICENSE", "tests/ci.toml"].map(
                (name) => ({ name, ok: true }),
              ),
            },
          },
          then: () => scrollTo("Its settings"),
        },
        { name: "Release asks first", to: `/repos/${REPO}`, then: () => void press("Release") },
        { name: "Withdraw asks first", to: `/repos/${REPO}`, then: () => void press("Withdraw") },
        { name: "A test in quarantine", to: `/tests/${REPO}?test=${encodeURIComponent("e2e::map > zooms where the pointer is")}` },
        { name: "A test that failed", to: TEST },
        { name: "Many tests in quarantine", to: "/tests", how: { held: 14 } },
        { name: "GitHub by a token, not an App", to: "/settings", how: { settings: { app: "", app_id: 0 } } },
        {
          name: "Merge anyway is off",
          says: "Turn it on: standards changes the rule of one repository after the other.",
          to: "/settings",
          then: async () => {
            await scrollTo("Merge anyway");
            await press("Turn off");
          },
        },
        {
          name: "Merge anyway is being turned on",
          says: "The App is another than the one the rules let through.",
          to: "/settings",
          how: { settings: { app_id: 7654321 } },
          then: () => scrollTo("Merge anyway"),
        },
        {
          name: "Many apps",
          to: "/settings",
          how: {
            devices: [
              "DevRex on iPhone",
              "DevRex on iPad",
              "An app with a name that somebody made much longer than any list has room for",
              "A script",
            ].map((name, i) => ({ id: String(i), name, made: ago((i + 1) * 80 * HOUR), seen: ago(i * 30 * HOUR) })),
          },
          then: () => scrollTo("Apps"),
        },
        {
          name: "A code for an app",
          says: "It is used up after twelve seconds here, and the app is in the list.",
          to: "/settings",
          then: async () => {
            await scrollTo("Apps");
            await press("Make a code for an app");
          },
        },
        { name: "Go back to an earlier standards", to: "/standards", then: () => void press("Use this version", "button:not(:disabled)") },
      ],
    },
    {
      name: "Metrics",
      scenes: [
        {
          name: "The charts draw themselves",
          says: "Scroll: each one draws when it is seen. The step again draws them again.",
          to: "/metrics",
        },
        { name: "Seven days", to: "/metrics", then: () => choose("How far back", "7") },
        { name: "Twelve weeks", to: "/metrics", then: () => choose("How far back", "84") },
        { name: "One repository", to: "/metrics", then: () => choose("Repository", "alex/lantern") },
        { name: "As numbers", to: "/metrics", then: () => void press("Show numbers") },
        { name: "The first day", says: "Hardly anything has been measured.", to: "/metrics", how: { measured: "little" } },
        { name: "Nothing in this time", to: "/metrics", how: { measured: "nothing" } },
      ],
    },
    {
      name: "As it happens",
      scenes: [
        {
          name: "A run from its beginning to its end",
          says: "Half a minute: waiting, planned, its jobs, their tests, passed.",
          then: () => follow(w, false),
        },
        { name: "A run that fails", says: "Main turns red, and the first page counts it.", then: () => follow(w, true) },
        {
          name: "A pull request becomes ready",
          says: "The number beside Home goes up as it does.",
          to: `/pulls/${REPO}/212`,
          then: async () => {
            await press("Run failed jobs again");
            await press("CI");
          },
        },
        {
          name: "A merge, and what follows",
          says: "Main runs, and is on the first page from the start.",
          to: "/",
          then: () => void press("Merge"),
        },
        {
          name: "A release is made",
          says: "The row of the release says so, until the new version is there.",
          to: `/repos/${REPO}`,
          then: async () => {
            await press("Release");
            await wait(700);
            await press("Release", "dialog button");
          },
        },
        {
          name: "A run is cancelled",
          to: "/",
          says: "Once its first jobs run.",
          then: async () => {
            await follow(w, false);
            await wait(9000);
            await press("Cancel run");
            await wait(700);
            await press("Cancel run", "dialog button");
          },
        },
        {
          name: "Many things at once",
          to: "/",
          then: () => {
            for (const [i, t] of ["Roads have names", "Tiles come from the disk", "A search in the map"].entries())
              window.setTimeout(() => {
                w.start(REPO, "pr", t, `topic-${i}`);
                w.tell("all");
              }, i * 900);
          },
        },
        {
          name: "A new version is live",
          says: "“Reload” begins the demo again.",
          then: async () => {
            await page();
            w.tell("build:another");
          },
        },
        {
          name: "Something was done",
          then: async () => {
            await page();
            toast("Merged atlas #212.");
          },
        },
        {
          name: "Something long is said",
          then: async () => {
            await page();
            toast(
              "GitHub: At least 1 approving review is required by reviewers with write access. The base branch requires all commits to be signed, and one of them is not.",
            );
          },
        },
      ],
    },
    {
      name: "iPhone apps",
      scenes: [
        {
          name: "Everything an app can need you for",
          says: "Apple wants something, a version is new, and one opens for 24 days more.",
          to: "/",
          first: (x) => {
            hasOlder(x, "alex/lantern");
            runsOut(x, "alex/harbor", 24);
            x.phones.trouble = TERMS;
          },
        },
        { name: "Two are being signed", to: "/", first: (x) => signsNow(x) },
        { name: "A repository with an app", to: "/repos/alex/lantern", first: (x) => (x.app("alex/lantern").changes = 1) },
        { name: "Everything merged is in its version", to: "/repos/alex/lantern" },
        { name: "The iPhone has an older version", to: "/repos/alex/lantern", first: (x) => hasOlder(x, "alex/lantern") },
        { name: "Its next version is being signed", to: "/repos/alex/lantern", first: (x) => signsNow(x) },
        {
          name: "It could not be signed",
          to: "/repos/alex/lantern",
          first: (x) =>
            (x.app("alex/lantern").trouble = {
              title: "Apple has to allow NFC",
              text: "[iphone] rights asks for it. Ask Apple for it once, or take it out.",
              link: "https://developer.apple.com/contact/request/nfc",
              again: false,
            }),
        },
        {
          name: "Signing is tried again by itself",
          to: "/repos/alex/lantern",
          first: (x) =>
            (x.app("alex/lantern").trouble = { title: "Signing did not finish", text: "Apple did not answer in time.", again: true }),
        },
        {
          name: "Two iPhones",
          to: "/repos/alex/lantern",
          first: (x) => {
            x.phones.phones.push({ id: "phone-2", name: "iPhone Air", state: "ready", added: ago(3 * HOUR) });
            const a = x.app("alex/lantern");
            a.installed.push({ ...a.installed[0]!, phone: "phone-2", name: "iPhone Air", version: "1.4.0", newer: true });
          },
        },
        {
          name: "An app nobody has installed, and no version before it",
          to: "/repos/alex/lantern",
          first: (x) => Object.assign(x.app("alex/lantern"), { installed: [], earlier: [] }),
        },
        {
          name: "An app without a version",
          to: "/repos/alex/lantern",
          first: (x) => {
            const a = x.app("alex/lantern");
            delete a.newest;
            Object.assign(a, { installed: [], earlier: [] });
          },
        },
        { name: "Go back asks first", to: "/repos/alex/lantern", then: () => void press("Go back") },
        {
          name: "Withdraw is among it",
          to: "/repos/alex/lantern",
          then: async () => {
            await press("Go back");
            await choose("To which version", "none");
          },
        },
        {
          name: "An earlier version comes out again",
          says: "Some seconds: it waits for a Mac, is signed, and is the newest.",
          to: "/repos/alex/lantern",
          then: async () => {
            await press("Go back");
            await wait(500);
            await press("Go back", "dialog button");
          },
        },
        {
          name: "Release asks first",
          to: "/repos/alex/lantern",
          first: (x) => (x.app("alex/lantern").changes = 2),
          then: () => void press("Release"),
        },
        { name: "A pull request that can be tried", to: "/pulls/alex/harbor/41", then: () => void press("iPhone") },
        {
          name: "It is made ready, and can be installed",
          says: "From the press to the button, as it goes: here in eight seconds, else in about a minute.",
          to: "/pulls/alex/harbor/41",
          then: async () => {
            await press("iPhone");
            await press("Try it");
          },
        },
        {
          name: "It can be installed",
          to: "/pulls/alex/harbor/41",
          first: (x) => Object.assign(x.previews.get("alex/harbor/41")!, { state: "ready", size: 18_000_000 }),
          then: () => void press("iPhone"),
        },
        {
          name: "It is on the iPhone",
          to: "/pulls/alex/harbor/41",
          first: (x) => Object.assign(x.previews.get("alex/harbor/41")!, { state: "installed", size: 18_000_000 }),
          then: () => void press("iPhone"),
        },
        {
          name: "It could not be signed",
          to: "/pulls/alex/harbor/41",
          first: (x) => Object.assign(x.previews.get("alex/harbor/41")!, { trouble: TERMS }),
          then: () => void press("iPhone"),
        },
        {
          name: "Nothing looks different",
          to: "/pulls/alex/harbor/41",
          first: (x) => Object.assign(x.previews.get("alex/harbor/41")!.pictures!, { changed: 0, steps: [], gone: [] }),
          then: () => void press("iPhone"),
        },
        {
          name: "Pictures, and it is not built yet",
          to: "/pulls/alex/harbor/41",
          first: (x) => (x.previews.get("alex/harbor/41")!.state = "none"),
          then: () => void press("iPhone"),
        },
        { name: "Nobody has an app", to: "/repos/alex/lantern", how: { noApps: true } },
      ],
    },
    {
      name: "On your phone",
      scenes: [{ name: "How each push looks", shows: "pushes" }],
    },
  ];
}

function needs(run: Record<string, number>): NonNullable<How["needs"]> {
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
      repo: "alex/lantern",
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
      title: "The release main failed",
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

const TERMS = {
  title: "Apple wants new terms accepted",
  text: "Nothing can be signed until then.",
  link: "https://developer.apple.com/account",
  again: false,
};
const hasOlder = (w: World, repo: string) => {
  const a = w.app(repo);
  Object.assign(a.installed[0]!, { version: a.earlier[0]!.version, newer: true, since: ago(12 * 24 * HOUR) });
};
const runsOut = (w: World, repo: string, days: number) =>
  Object.assign(w.app(repo).installed[0]!, { ends: new Date(Date.now() + days * 24 * HOUR).toISOString().slice(0, 10), newer: true });
const signsNow = (w: World) => {
  w.app("alex/lantern").making = { version: "1.6.0", state: "signing", step: 9, of: 26, at: ago(40_000) };
  Object.assign(w.previews.get("alex/harbor/41")!, { state: "waiting", making: { state: "waiting", step: 0, of: 26, at: ago(9000) } });
};

let reading = 0;
/** GitHub is read for the first time: one repository after the other, then the page is there. */
function readFirst(w: World): void {
  window.clearInterval(reading);
  const names = ["alex/atlas", "alex/lantern", "alex/harbor", "alex/standards", "alex/recipes", "alex/almanac", "alex/post-office"];
  let read = 0;
  const now = () => ({ repos: names.map((name, i) => ({ name, read: i < read })) });
  w.how = { ...w.how, first: now() };
  let mine = w.how;
  reading = window.setInterval(() => {
    if (w.how !== mine) return window.clearInterval(reading); // another scene
    read++;
    const { first: _, ...rest } = w.how;
    w.how = mine = read > names.length ? rest : { ...rest, first: now() };
    w.tell("first");
    if (read > names.length) window.clearInterval(reading);
  }, 1800);
}

async function openLog(): Promise<void> {
  await scrollTo("Suites");
  const suites = [...document.querySelectorAll<HTMLElement>("details.file > summary")];
  suites[1]?.click();
  await wait(100);
  await press("Show the log");
}

async function type(label: string, text: string): Promise<void> {
  for (let i = 0; i < 60; i++) {
    const it = document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
    if (it) {
      it.value = text;
      it.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    await wait(50);
  }
}

/** Starts a run of main and shows its page. */
async function follow(w: World, fails: boolean): Promise<void> {
  const run = w.onMain(REPO, fails ? "Tiles are read twice" : "A legend for the map", fails);
  w.tell("all");
  go(`/runs/${run.repo}/${run.id}`);
}
