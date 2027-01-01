// The demo's journeys (src/demo/journeys.ts) are how a person looks at all of this interface. So each is played here to
// its end, and all of them together have to show every sentence the interface can say, every word beside a lamp and every
// movement: what is added to the interface and to no journey fails the last test.
import { readdirSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { expect, type Page, test } from "@playwright/test";
import ts from "typescript";
import { started } from "./enter";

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
  "when I say so": "the word for it in the API, which a switch shows",
  "This browser does not let the page copy.": "the browser's own refusal",
  "new pull requests.": "“1 new run.” is shown, which is the same sentence",
  "Send the link": "the phone's own sheet, which only a browser that has one is offered",
  ", for your iPhone": "what is written in that sheet",
  "One pull request is": "“3 pull requests are” is shown, which is the same sentence",
  "One job passed in an earlier attempt and was": "“2 jobs passed” is shown, which is the same sentence",
};

/** Every sentence and longer label in the interface's source; of one that is put together, its parts. */
function sentences(): string[] {
  const out = new Set<string>();
  for (const f of under(SRC).filter((f) => f.endsWith(".tsx") && !f.includes("/demo/"))) {
    const see = (n: ts.Node) => {
      if (ts.isCallExpression(n) && /^console\.|\bclosest$|^useGlides$/.test(n.expression.getText())) return; // nothing the page shows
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

/** Every notification there is (../../demo_test.go records one of each). */
const RINGS = (JSON.parse(read("demo/story.json")) as { pushes: { title: string }[] }).pushes.map((p) => p.title);
/** Whichever pull request or version it is about. */
const kind = (title: string) =>
  title
    .replace(/\w+ #\d+/, "#")
    .replace(/\w+ \d+\.\d+\.\d+/, "an app")
    .replace(/\w+ (?=opened your link|took their iPhone|has a new iPhone)/, "somebody ");

const seen = { says: new Set<string>(), lamps: new Set<string>(), moves: new Set<string>(), rings: new Set<string>() };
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
          "rings",
          [...app.querySelectorAll(".rings b")]
            .filter((e) => {
              const bar = document.querySelector(".demo-bar .face:not([inert])"); // (it lies over the page)
              return e.getBoundingClientRect().top >= (bar?.getBoundingClientRect().bottom ?? 0);
            })
            .map((e) => e.textContent!),
        );
        saw(
          "moves",
          document.getAnimations().flatMap((a) => (a instanceof CSSAnimation ? [a.animationName] : [])),
        );
      }
    };
    // (Whatever is on the page, however shortly: a busy machine may not get to a clock in time.)
    new MutationObserver(look).observe(document, {
      subtree: true,
      childList: true,
      characterData: true,
      attributeFilter: ["class", "aria-label"],
    });
    window.setInterval(look, 25);
    look();
  }, SAYS);
}

/** Plays one journey to its end, six times as fast as it is meant. */
async function plays(page: Page, i: number, name: string) {
  const wrong: string[] = [];
  page.on("pageerror", (e) => wrong.push(String(e)));
  page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  await started(page);
  await watch(page);
  await page.goto("/demo");
  await page.waitForFunction(() => window.journeys);
  await page.evaluate((i) => {
    window.journeysPace(6);
    window.journeys.start(i);
  }, i);
  const at = () =>
    page.evaluate((i) => {
      const { playing, missed } = window.journeys;
      const says = document.querySelector(".demo-bar p span")!;
      return {
        over: playing?.journey !== i,
        step: playing?.step,
        missed: [...missed],
        wide: document.documentElement.scrollWidth - innerWidth,
        lines: says ? says.getBoundingClientRect().height / 17 : 0,
      };
    }, i);
  for (;;) {
    const is = await at();
    const where = `“${name}”, step ${(is.step ?? 0) + 1}`;
    expect([...wrong, ...is.missed], where).toEqual([]);
    if (is.over) break;
    expect(is.wide, `${where}: fits the screen`).toBeLessThanOrEqual(0);
    expect(is.lines, `${where}: its sentence has two lines at most`).toBeLessThan(2.5);
    await page.waitForTimeout(150);
  }
}

test("no two movements have the same name", () => {
  // The later one counts in the whole page, and the other is never seen.
  expect(MOVES.filter((name, i) => MOVES.indexOf(name) !== i)).toEqual([]);
});

test("a journey has four to eight parts, and the line was cut by how long they really take", () => {
  const lengths = JSON.parse(read("demo/lengths.json")) as Record<"phone" | "computer", Record<string, number[]>>;
  const source = read("demo/journeys.ts");
  const each = source.split(/^ {4}id: "/m).slice(1);
  for (const j of each) {
    const id = j.slice(0, j.indexOf('"'));
    const parts = [...j.matchAll(/\bpart: "/g)].length;
    expect(parts, `the parts of ${id}`).toBeGreaterThanOrEqual(4);
    expect(parts, `the parts of ${id}`).toBeLessThanOrEqual(8);
    const steps = [...j.matchAll(/(?:^ +|\{ |", )says:|\barrives\(/gm)].length - 1; // (its own line)
    for (const size of ["phone", "computer"] as const)
      expect(lengths[size][id]?.length, `${id} on a ${size}: measure it again (src/demo/lengths.mjs)`).toBe(steps);
  }
});

test("the journeys play to their ends, and show everything the interface has", async ({ browser }, info) => {
  test.setTimeout(1_200_000);
  // Everything moves on the phone; on the desktop it is played as for somebody who wants less of that.
  const less = info.project.name === "desktop";
  // (a journey asks no server for anything, so four are played beside each other)
  const left = [...JOURNEYS.entries()];
  const lane = async () => {
    for (let it = left.shift(); it; it = left.shift()) {
      const context = await browser.newContext({ ...info.project.use, ...(less ? { reducedMotion: "reduce" as const } : {}) });
      const page = await context.newPage();
      try {
        await plays(page, ...it);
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
      notifications: missing(RINGS.map(kind), new Set([...seen.rings].map(kind))),
    },
    "each of these belongs in a journey (src/demo/journeys.ts)",
  ).toEqual({ sentences: [], "words beside a lamp": [], movements: [], notifications: [] });
});
