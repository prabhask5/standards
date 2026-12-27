// The demo's journeys (src/demo/journeys.ts) are how a person looks at all of this interface. So each is walked here to
// its end, and all of them together have to show every sentence the interface can say, every word beside a lamp and every
// movement: what is added to the interface and to no journey fails the last test.
import { readdirSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { expect, type Page, test } from "@playwright/test";
import ts from "typescript";

const SRC = join(import.meta.dirname, "../src");
const read = (...at: string[]) => readFileSync(join(SRC, ...at), "utf8");
const under = (at: string): string[] =>
  readdirSync(at, { withFileTypes: true }).flatMap((f) => (f.isDirectory() ? under(join(at, f.name)) : [join(at, f.name)]));

const JOURNEYS = [...read("demo/journeys.ts").matchAll(/^ {4}name: "([^"]+)"/gm)].map((m) => m[1]!);
const LAMPS = Object.values(JSON.parse(read("words.json")).state as Record<string, string>);
const MOVES = under(SRC)
  .filter((f) => f.endsWith(".css"))
  .flatMap((f) => [...readFileSync(f, "utf8").matchAll(/@keyframes ([\w-]+)/g)].map((m) => m[1]!));

/** What no journey can show, each with the reason. */
const NOT_SHOWN: Record<string, string> = {
  "The dashboard answered": "something in front of the server spoke for it, which the demo has nothing of",
  "It cannot be merged yet": "GitHub has a new word for it that the interface does not know",
  "This browser does not let the page copy.": "the browser's own refusal",
  "One pull request is": "“3 pull requests are” is shown, which is the same sentence",
  "One job passed in an earlier attempt and was": "“2 jobs passed” is shown, which is the same sentence",
  "Everything here, with made-up data": "the way into the demo, which is not in it",
  "To show it to somebody, or to look at how a page, an animation or a push appears that is rarely seen. It is at /demo, and nothing in it reaches GitHub or your server. While it is on, every page opens there.":
    "the way into the demo, which is not in it",
  "Open the demo": "the way into the demo, which is not in it",
};

/** Every sentence and longer label in the interface's source; of one that is put together, its parts. */
function sentences(): string[] {
  const out = new Set<string>();
  for (const f of under(SRC).filter((f) => f.endsWith(".tsx") && !f.includes("/demo/"))) {
    const see = (n: ts.Node) => {
      let words = "";
      if (ts.isJsxText(n))
        words = n.text
          .split("\n")
          .map((l) => l.trim())
          .join(" ");
      else if (ts.isStringLiteralLike(n) || ts.isTemplateHead(n) || ts.isTemplateMiddleOrTemplateTail(n)) words = n.text;
      words = words.trim();
      // Three words or more, and not the names of classes, a selector or a drawing.
      if (/[a-z]{3}/.test(words) && /^[\s"“”.,:()]*[A-Za-z][^<>{}=/]*\s\S+\s\S/.test(words) && !/^[a-z-]+( [a-z-]+)*$/.test(words))
        out.add(words);
      ts.forEachChild(n, see);
    };
    see(ts.createSourceFile(basename(f), readFileSync(f, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX));
  }
  return [...out].filter((s) => !(s in NOT_SHOWN));
}
const SAYS = sentences();

const seen = { says: new Set<string>(), lamps: new Set<string>(), moves: new Set<string>() };
/** Writes down what shows, for as long as the page is open. */
async function watch(page: Page) {
  await page.exposeFunction("saw", (what: keyof typeof seen, all: string[]) => all.forEach((x) => seen[what].add(x)));
  await page.addInitScript((says) => {
    let left = says;
    const had = new Set<string>();
    const saw = (what: string, all: string[]) => {
      const now = all.filter((x) => !had.has(what + x));
      now.forEach((x) => had.add(what + x));
      if (now.length) (window as unknown as { saw: (a: string, b: string[]) => void }).saw(what, now);
    };
    const look = () => {
      const app = document.getElementById("app");
      if (app) {
        const named = [...app.querySelectorAll("[aria-label], [placeholder], [title]")].flatMap((e) =>
          ["aria-label", "placeholder", "title"].map((n) => e.getAttribute(n) ?? ""),
        );
        const all = [app.textContent!.replace(/\s+/g, " "), ...named].join("\n");
        const got = left.filter((x) => all.includes(x));
        left = left.filter((x) => !got.includes(x));
        saw("says", got);
        saw(
          "lamps",
          [...app.querySelectorAll(".state")].map((e) => e.textContent!.trim()),
        );
        saw(
          "moves",
          document.getAnimations().flatMap((a) => (a instanceof CSSAnimation ? [a.animationName] : [])),
        );
      }
      window.setTimeout(look, 25);
    };
    look();
  }, SAYS);
}

/** Walks one journey, and says where it was when something was wrong. */
async function walk(page: Page, i: number, name: string) {
  const wrong: string[] = [];
  page.on("pageerror", (e) => wrong.push(String(e)));
  page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  await watch(page);
  await page.goto("/demo");
  await page.getByRole("button", { name: "Open the demo" }).click();
  const card = page.locator(".walks > div > ol > li").nth(i);
  await expect(card.getByRole("heading", { name })).toBeVisible();
  const steps = parseInt(await card.locator(".steps-of").innerText());
  await card.getByRole("button", { name: "Begin" }).click();
  const next = page.locator(".guide .next");
  for (let n = 1; n <= steps; n++) {
    const at = `“${name}”, step ${n}`;
    await expect(page.locator(".guide .num"), `${at}: it goes on, one step at a time`).toHaveText(`${n} of ${steps}`, { timeout: 60_000 });
    await expect(next, at).toBeEnabled({ timeout: 60_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${at}: fits the screen`).toBeLessThanOrEqual(0);
    const [words, room] = await page.locator(".says-now").evaluate((e) => [e.scrollHeight, e.clientHeight]);
    expect(words!, `${at}: the words have room`).toBeLessThanOrEqual(room! + 1);
    if ((await next.innerText()) === "Skip ahead") {
      // What goes on by itself is looked at for a while, and a run in two of the journeys to its end.
      const ended = expect(next).not.toHaveText("Skip ahead", { timeout: /morning|busy/.test(name) ? 45_000 : 4000 });
      await ended.catch(() => next.click());
      await expect(next, at).not.toHaveText("Skip ahead", { timeout: 15_000 });
      await expect(next, at).toBeEnabled({ timeout: 60_000 });
    }
    expect(wrong, at).toEqual([]);
    await next.click();
  }
  await expect(card.getByRole("button", { name: "Walk it again" }), name).toBeVisible({ timeout: 15_000 });
  expect(wrong, name).toEqual([]);
}

test("the journeys go to their ends, and show everything the interface has", async ({ browser }, info) => {
  test.setTimeout(900_000);
  // Everything moves on the phone; on the desktop it is gone through as by somebody who wants less of that.
  const less = info.project.name === "desktop";
  // (a journey asks no server for anything, so four are walked beside each other)
  const left = [...JOURNEYS.entries()];
  const lane = async () => {
    for (let it = left.shift(); it; it = left.shift()) {
      const context = await browser.newContext({ ...info.project.use, ...(less ? { reducedMotion: "reduce" as const } : {}) });
      const page = await context.newPage();
      try {
        await walk(page, ...it);
      } catch (e) {
        await info.attach(it[1], { body: await page.screenshot(), contentType: "image/png" });
        throw e;
      }
      await context.close();
    }
  };
  await Promise.all([lane(), lane(), lane(), lane()]);

  const missing = (want: string[], had: Set<string>) => want.filter((x) => !had.has(x));
  expect(JOURNEYS.length).toBeGreaterThan(9);
  expect(SAYS.length).toBeGreaterThan(200);
  expect(
    {
      sentences: missing(SAYS, seen.says),
      "words beside a lamp": missing(LAMPS, seen.lamps),
      movements: less ? [] : missing(MOVES, seen.moves),
    },
    "each of these belongs in a journey (src/demo/journeys.ts)",
  ).toEqual({ sentences: [], "words beside a lamp": [], movements: [] });
});
