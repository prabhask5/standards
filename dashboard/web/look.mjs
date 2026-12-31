// Goes through every page of a dashboard as a person on an iPhone and on a computer sees it, and says what is wrong with
// any: ../look.py starts it.
import { mkdirSync } from "node:fs";
import { chromium, devices, webkit } from "@playwright/test";

const [address, to] = process.argv.slice(2);
mkdirSync(to, { recursive: true });
const get = async (path) => (await fetch(`${address}/api/v1/${path}`)).json();
const enc = encodeURIComponent;

const [home, pulls, past, runs, tests, repos, machines, apps] = await Promise.all(
  ["home", "pulls", "pulls/past?repo=&most=12", "runs?most=60", "tests?most=40", "repos", "machines", "iphone"].map((p) =>
    get(p).catch(() => undefined),
  ),
);
const list = (x, ...names) => (Array.isArray(x) ? x : (names.map((n) => x?.[n]).find(Array.isArray) ?? []));
/** One of each kind, and not forty that look alike. */
const kinds = (all, of, most = 1) => {
  const had = new Map();
  return all.filter((x) => {
    const n = had.get(of(x)) ?? 0;
    had.set(of(x), n + 1);
    return n < most;
  });
};
const some = [...list(pulls), ...kinds(list(past, "pulls"), (p) => p.repo)].slice(0, 16);
const ran = kinds(list(runs, "runs"), (r) => `${r.mode} ${r.state}`);
const pages = [
  "/",
  "/pulls",
  "/pulls?show=past",
  "/runs",
  "/tests",
  "/metrics",
  "/repos",
  "/apps",
  "/apps/add",
  "/machines",
  "/machines/new",
  "/machines/mac",
  "/standards",
  "/settings",
  ...[
    "notifications",
    "passcode",
    "devices",
    "tokens",
    "github",
    "merging",
    "repositories",
    "machines",
    "machines/freestyle",
    "machines/instabox",
    "mac",
    "log",
    "about",
  ].map((x) => `/settings/${x}`),
  ...list(repos, "repos").map((r) => `/repos/${r.name}`),
  ...some.flatMap((p, i) => [
    `/pulls/${p.repo}/${p.number}`,
    ...(i < 5 ? [`/pulls/${p.repo}/${p.number}?tab=ci`, `/pulls/${p.repo}/${p.number}?tab=diff`] : []),
  ]),
  ...ran.map((r) => `/runs/${r.repo}/${r.id}`),
  ...list(tests, "tests")
    .slice(0, 8)
    .map((t) => `/tests/${t.repo}?test=${enc(`${t.suite}::${t.id}`)}`),
  ...list(machines?.ended)
    .filter((m) => m.page)
    .slice(0, 3)
    .map((m) => `/machines/${m.repo}/${m.run}`),
  ...list(apps, "apps").map((a) => `/apps/${a.id}`),
];
console.log(`${pages.length} pages; ${list(home?.needs).length} things need the owner, ${list(home?.going).length} runs go on`);

let wrong = 0;
for (const [name, kind, how] of [
  ["phone", webkit, { ...devices["iPhone 15 Pro"], colorScheme: "light" }],
  ["wide", chromium, { viewport: { width: 1280, height: 800 }, colorScheme: "dark" }],
]) {
  const browser = await kind.launch();
  const page = await browser.newPage({ ...how, serviceWorkers: "block" });
  const said = [];
  page.on("pageerror", (e) => said.push(`broke: ${e.message}`));
  await page.addInitScript(() => {
    sessionStorage.setItem("standards-opened", "1");
    localStorage.setItem("standards-home-said", "1");
  });
  for (const [i, at] of pages.entries()) {
    const began = Date.now();
    await page.goto(address + at);
    const came = await page
      .waitForFunction(() => document.querySelector("main h1")?.textContent && !document.querySelector(".waiting"), null, {
        timeout: 45_000,
      })
      .then(
        () => true,
        () => false,
      );
    const took = Date.now() - began;
    await page.waitForTimeout(350);
    if (!came) said.push("it never came");
    else if (took > 4000) said.push(`it took ${(took / 1000).toFixed(1)} s`);
    said.push(
      ...(await page.evaluate(() => {
        const out = [];
        const over = document.documentElement.scrollWidth - innerWidth;
        if (over > 0) out.push(`${over}px wider than the screen`);
        // (what a person or an agent wrote, and code, may say anything)
        const page = document.querySelector("main")?.cloneNode(true);
        page?.querySelectorAll("pre, code, table, .one-file, .written").forEach((e) => e.remove());
        const text = page?.textContent ?? "";
        for (const odd of [/undefined|NaN|\[object|Invalid Date/, /cannot be read|This page broke|is not here|nothing like that/i])
          if (odd.test(text)) out.push(`it says "${odd.exec(text)[0]}"`);
        for (const e of document.querySelectorAll("main :is(button, a, select, .state, h1, h2, .title)")) {
          const r = e.getBoundingClientRect();
          if (r.width && (r.right > innerWidth + 1 || r.left < -1) && !e.closest(".tabs, pre, .diff, svg, [class*=scroll]"))
            out.push(`off the screen: ${e.textContent.trim().slice(0, 50)}`);
        }
        return out.slice(0, 4);
      })),
    );
    const file = `${name}-${String(i).padStart(3, "0")}.png`;
    await page.screenshot({ path: `${to}/${file}` });
    if (said.length) console.log(`${name} ${at} (${file}): ${said.join("; ")}`);
    wrong += said.length;
    said.length = 0;
  }
  await browser.close();
}
console.log(wrong ? `${wrong} to look at` : "nothing is wrong with any");
process.exit(wrong ? 1 : 0);
