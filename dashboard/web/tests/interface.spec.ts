import { expect, type Page, test } from "@playwright/test";
import { enter, passcode, phone, tap } from "./enter";

const INSIDE = [
  "/pulls/alex/atlas/212",
  "/repos/alex/atlas",
  `/tests/alex/atlas?test=${encodeURIComponent("unit::import::keeps_the_order")}`,
];
const SETTINGS = ["passcode", "devices", "tokens", "notifications", "github", "merging", "log", "about"].map((p) => `/settings/${p}`);
const PLACES = ["Home", "Pull requests", "Runs", "Tests", "Metrics", "Repositories", "Machines", "Standards", "Settings"];
/** Goes to a place as a person does: from the side, or on a phone from the bar and what is behind More. */
async function to(page: Page, name: string) {
  const places = page.getByRole("navigation", { name: "Places" });
  if (phone(page) && PLACES.indexOf(name) > 3) await places.getByRole("button", { name: "More" }).click();
  await places.getByRole("link", { name: new RegExp(`^${name}`) }).click();
  // (By its own heading: right after the press the page before is still there, with one heading and nothing to read.)
  const heading = page.getByRole("heading", { level: 1 });
  if (name === "Home") await expect(heading).not.toHaveText(new RegExp(`^(${PLACES.join("|")}|\\s*)$`));
  else await expect(heading).toHaveText(name);
  await expect(page.getByText("Reading…")).toHaveCount(0);
}

/** What of the loading would make the browser paint while it runs: anything inside a drawing, and anything
 *  but moving and fading. More than a few dozen at once cost as much. */
const dear = (page: Page) =>
  page.evaluate(() => {
    const cheap = ["transform", "opacity", "scale", "rotate"];
    const all = document.getAnimations().filter((a) => a.effect?.getComputedTiming().iterations === Infinity);
    const out = all.flatMap((a) => {
      const effect = a.effect as KeyframeEffect;
      const what = effect
        .getKeyframes()
        .flatMap((k) => Object.keys(k).filter((x) => !/^(offset|computedOffset|easing|composite)$/.test(x)));
      const inside = effect.target instanceof SVGElement && effect.target.ownerSVGElement !== null;
      return inside || what.some((x) => !cheap.includes(x))
        ? [`${(a as CSSAnimation).animationName} of ${effect.target?.outerHTML.slice(0, 80)}`]
        : [];
    });
    return all.length > 45 ? [...out, `${all.length} at once`] : out;
  });

/** What stands off the middle by more than a pixel: words in what is pressed, and lamps beside their words. */
const offCentre = (page: Page) =>
  page.evaluate(() => {
    const middle = (r: DOMRect | undefined) => (r && r.height ? (r.top + r.bottom) / 2 : undefined);
    const words = (el: Element) => {
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      const range = document.createRange();
      for (let n = walk.nextNode(); n; n = walk.nextNode())
        if (n.textContent!.trim()) {
          range.selectNodeContents(n);
          return middle(range.getClientRects()[0]);
        }
      return undefined;
    };
    const off: string[] = [];
    const say = (el: Element, a?: number, b?: number) => {
      if (a !== undefined && b !== undefined && Math.abs(a - b) > 1) off.push(`${el.textContent}: ${(b - a).toFixed(1)}px`);
    };
    for (const el of document.querySelectorAll(".button, .keys button, .rail a, .sheet a, .asked .cell, [role=tab]"))
      say(el, middle(el.getBoundingClientRect()), words(el));
    // Words of another typeface beside others: on the same line, they stand on the same height.
    const foot = (el: Element) => {
      const mark = el.appendChild(document.createElement("span"));
      mark.style.cssText = "display:inline-block;width:0;height:0";
      const at = mark.getBoundingClientRect().bottom;
      mark.remove();
      return at;
    };
    for (const el of document.querySelectorAll("code"))
      if (el.parentElement?.parentElement?.matches(".dotted")) say(el, foot(el), foot(el.parentElement.parentElement.firstElementChild!));
    for (const el of document.querySelectorAll(".state")) say(el, middle(el.querySelector(".lamp")?.getBoundingClientRect()), words(el));
    return off;
  });

let wrong: string[] = [];
test.beforeEach(async ({ page }) => {
  wrong = [];
  page.on("pageerror", (e) => wrong.push(e.message));
  page.on("console", (m) => m.type() === "error" && !m.text().includes("status of 4") && wrong.push(m.text()));
  await enter(page);
});
test.afterEach(() => expect(wrong, "the page wrote no errors").toEqual([]));

test("every page opens, fits the screen, has one heading, and nothing in it is off centre", async ({ page }) => {
  for (const name of [...PLACES.slice(1), "Home"]) {
    await to(page, name);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      `${name} is not wider than the screen`,
    ).toBeLessThanOrEqual(0);
    expect(await offCentre(page), name).toEqual([]);
  }
  for (const path of INSIDE.slice(0, 2)) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    expect(await offCentre(page), path).toEqual([]);
  }
});

test("a word with no place to break it makes no page wider and is not cut", async ({ page }) => {
  const long = " a_branch_named_by_a_program_that_never_uses_a_space_or_a_hyphen_in_what_it_writes_down 🚂 مرحبا";
  const grow = (v: unknown, key = ""): unknown =>
    Array.isArray(v)
      ? v.map((x) => grow(x, key))
      : v && typeof v === "object"
        ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, grow(x, k)]))
        : typeof v === "string" && /^(title|text|summary|branch|author|says|name|device|suite)$/.test(key) && !v.includes("/")
          ? v + long
          : v;
  await page.route(/\/api\/v1\/(?!session|live|words)/, async (route) => {
    const got = route.request().method() === "GET" ? await route.fetch().catch(() => undefined) : undefined;
    if (!got) return route.continue().catch(() => undefined);
    if (!got.headers()["content-type"]?.includes("json")) return route.fulfill({ response: got });
    await route.fulfill({ response: got, json: grow(await got.json()) });
  });
  if (phone(page)) await page.setViewportSize({ width: 320, height: 568 }); // (the smallest iPhone, or a larger one's Display Zoom)
  const wide = page.viewportSize()!.width;
  const { runs } = await (await page.request.get("/api/v1/runs")).json();
  for (const path of [
    "/",
    "/pulls",
    "/pulls/alex/atlas/212",
    `/runs/${runs[0].repo}/${runs[0].id}`,
    "/tests",
    "/repos/alex/atlas",
    "/settings/devices",
  ]) {
    await page.goto(path);
    await expect(page.locator("main .waiting"), path).toHaveCount(0);
    await expect(
      page
        .getByText(/a_branch_named_by_a_program/)
        .filter({ visible: true })
        .first(),
      path,
    ).toBeVisible();
    const off = await page.evaluate((wide) => {
      const cut = [...document.querySelectorAll("main *")].filter((e) => {
        const s = getComputedStyle(e);
        return (
          /hidden|clip/.test(s.overflowX) &&
          s.textOverflow !== "ellipsis" &&
          !e.closest(".sr") &&
          !e.querySelector("canvas, svg") &&
          e.scrollWidth > e.clientWidth + 1
        );
      });
      return [
        document.documentElement.scrollWidth - wide,
        ...cut.map(
          (e) =>
            `${e.className}: ${[...e.querySelectorAll("*")].findLast((x) => x.getBoundingClientRect().right > e.getBoundingClientRect().right + 1)?.outerHTML}`,
        ),
      ];
    }, wide);
    expect(off, path).toEqual([0]);
  }
});

test("while it is read, every page shows its own shape, and what comes stands where that stood", async ({ page }) => {
  let hold = true;
  const held: (() => void)[] = [];
  await page.route(/\/api\/v1\/(?!session|events)/, async (route) => {
    if (hold) await new Promise<void>((go) => held.push(go));
    await route.continue().catch(() => undefined); // (the page may have gone on)
  });
  for (const path of [
    "/",
    "/pulls",
    "/pulls?show=past",
    "/runs",
    "/tests",
    "/metrics",
    "/repos",
    "/standards",
    "/settings",
    ...SETTINGS.filter((p) => !/passcode|about/.test(p)), // (nothing to wait for but a part)
    ...INSIDE,
  ]) {
    hold = true;
    await page.goto(path);
    const shape = page.locator("main .waiting");
    await expect(shape, path).toBeVisible();
    expect(await shape.locator(".bone").count(), path).toBeGreaterThan(5);
    expect(await dear(page), path).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), path).toBeLessThanOrEqual(0);
    const left = () => page.evaluate(() => document.querySelector("main :is(.plate, .asked, .column > *)")?.getBoundingClientRect().left);
    const before = await left();
    hold = false;
    held.splice(0).forEach((go) => go());
    await expect(shape, path).toHaveCount(0);
    expect(await left(), path).toBe(before);
  }
});

test("who wants less motion gets a page that stands still while it is read", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route(/\/api\/v1\/(?!session|events)/, () => undefined);
  await page.goto("/metrics");
  await expect(page.locator("main .waiting")).toBeVisible();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("the first reading of GitHub says how far it is, and makes way for the page", async ({ page }) => {
  let read = 1;
  await page.route("**/api/v1/home", async (route) => {
    const home = await (await route.fetch()).json();
    if (read < 3) home.first = { repos: ["alex/atlas", "alex/lantern", "alex/harbor"].map((name, i) => ({ name, read: i < read })) };
    await route.fulfill({ json: home });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Reading GitHub");
  await expect(page.getByText("lantern, 2 of 3.")).toBeVisible();
  expect(await dear(page)).toEqual([]);
  read = 3;
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).not.toHaveText("Reading GitHub");
});

/** Boxes with nothing in them, and headings with nothing under them: what looks like a mistake to a reader. */
const blank = (page: Page) =>
  page.evaluate(() => {
    const seen = (e: Element) => e.checkVisibility() && e.getBoundingClientRect().height > 0;
    const has = (e: Element) => (e as HTMLElement).innerText?.trim() || e.querySelector("svg, input, img, .bone");
    const boxes = [...document.querySelectorAll("main :is(.plate, ul, table, .stage, section, .pad)")].filter((e) => seen(e) && !has(e));
    const bare = [...document.querySelectorAll("main :is(h1, h2)")].filter((h) => {
      const next = (h.closest(".head") ?? h).nextElementSibling;
      return seen(h) && !(next && has(next));
    });
    return [...boxes, ...bare].map((e) => e.outerHTML.slice(0, 120));
  });

test("where there is nothing to show, the page says why", async ({ page }) => {
  const none: [RegExp, (j: any) => unknown][] = [
    [/\/home$/, (j) => ({ ...j, needs: [], going: [], repos: [] })],
    [/\/pulls$/, () => []],
    [/\/pulls\/past\?/, () => ({ total: 0, pulls: [], repos: [] })],
    [/\/runs\?/, () => ({ total: 0, runs: [] })],
    [/\/tests\?/, () => ({ total: 0, tests: [] })],
    [/\/metrics\?/, (j) => ({ ...j, runs: [], suites: [], again: [], tiers: [] })],
    [/\/standards$/, (j) => ({ ...j, channel: null, incidents: [] })],
    [/\/audit$/, () => []],
    [/\/(tokens|passkeys)$/, () => []],
    [/\/repos$/, (j) => j.map((r: any) => ({ ...r, suites: [], standard: [], nightly: undefined }))],
    [/\/files$/, () => []],
    [/\/pulls\/alex\/atlas\/\d+$/, (j) => ({ ...j, body: "", talk: [], run: undefined })],
    [/\/tests\/alex/, (j) => ({ ...j, trail: [] })],
  ];
  await page.route(/\/api\/v1\//, async (route) => {
    const how = none.find(([at]) => at.test(route.request().url()));
    if (!how) return route.continue();
    const res = await route.fetch();
    await route.fulfill({ json: how[1](await res.json()) });
  });
  for (const path of [
    "/",
    "/pulls",
    "/pulls?show=past",
    "/runs",
    "/tests",
    "/metrics",
    "/repos",
    "/standards",
    ...SETTINGS.filter((p) => /tokens|passcode/.test(p)),
    ...INSIDE,
  ]) {
    await page.goto(path);
    await expect(page.locator("main .waiting"), path).toHaveCount(0);
    await expect(page.locator("main :is(.empty, .quiet, .none)").first(), path).toBeVisible();
    expect(await blank(page), path).toEqual([]);
  }
  await page.goto(INSIDE.find((x) => x.startsWith("/pulls/"))!);
  await page.getByRole("tab", { name: "CI" }).click();
  await expect(page.locator("main .empty")).toBeVisible();
  await page.getByRole("tab", { name: /changed/ }).click();
  await expect(page.getByText("It changes nothing")).toBeVisible();
});

test("what was merged or closed has a tab of its own, the last first, for one repository too", async ({ page }) => {
  await to(page, "Pull requests");
  await page.getByRole("tab", { name: "Merged and closed" }).click();
  const titles = page.locator(".entry a.title");
  // (the other tests merge and close some, which come before these)
  const known = ["Drafts are kept offline", "Tiles are read once", "Workers stop when", "Bump rayon", "Roads that are closed"];
  const shown = async () => (await titles.allTextContents()).flatMap((t) => known.findIndex((k) => t.startsWith(k))).filter((i) => i >= 0);
  await expect.poll(shown).toEqual([0, 1, 2, 3, 4]);
  await expect(page.locator(".entry").filter({ hasText: "Bump rayon" }).locator(".state")).toHaveText("Closed");
  await expect(page.locator(".entry").filter({ hasText: "Drafts are" }).locator(".state")).toHaveText("Merged");
  const lamp = (row: string) =>
    page
      .locator(".entry")
      .filter({ hasText: row })
      .locator(".lamp")
      .evaluate((l) => getComputedStyle(l).backgroundColor);
  expect(await lamp("Drafts are"), "merged is GitHub's purple").toBe("rgb(130, 80, 223)");
  expect(await lamp("Bump rayon"), "closed is red").toBe("rgb(179, 38, 30)");
  expect(await offCentre(page)).toEqual([]);

  await page.getByLabel("Repository").selectOption({ label: "atlas" });
  await expect.poll(shown).toEqual([1, 3, 4]);
  await page.getByRole("link", { name: "Tiles are read once" }).click();
  await expect(page.getByRole("button", { name: "Revert" })).toBeVisible();
  await page.goBack();
  await expect(page.getByLabel("Repository")).toHaveValue("alex/atlas");
  await expect.poll(shown, "whoever comes back finds the list as it was").toEqual([1, 3, 4]);
});

test("a run with no suites says what that means, however it stands", async ({ page }) => {
  let how: object = {};
  await page.route(/\/api\/v1\/runs\/[^?]+\/\d+$/, async (route) => {
    const j = await (await route.fetch()).json();
    await route.fulfill({ json: { ...j, jobs: [], failures: [], flakes: [], broken: [], ended: undefined, ...how } });
  });
  await to(page, "Runs");
  const run = (await page.locator(".entry a.title").first().getAttribute("href"))!;
  for (const [now, says] of [
    [{ state: "queued", held: true }, "It waits for the run before it"],
    [{ state: "queued" }, "It has not started yet"],
    [{ state: "running" }, "It is being planned"],
    [{ state: "cancelled" }, "It was stopped before anything ran"],
    [{ state: "failed" }, "It ended without running anything"],
  ] as const) {
    how = now;
    await page.goto(run);
    await expect(page.getByText(says)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Suites" })).toHaveCount(0);
    expect(await blank(page), says).toEqual([]);
  }
});

test("a button that takes its time says so from the press on", async ({ page }) => {
  await to(page, "Runs");
  await page.getByLabel("How they ended").selectOption("failed");
  await page.locator(".entry a.title").first().click();
  let go = () => {};
  const held = new Promise<void>((r) => (go = r));
  await page.route(/\/log$|\/rerun$/, async (route) => {
    await held;
    if (route.request().method() === "GET") return route.continue();
    // (the run itself stays as the other tests find it)
    await route.fulfill({
      json: await (
        await page.request.get(
          route
            .request()
            .url()
            .replace(/\/rerun$/, ""),
        )
      ).json(),
    });
  });
  await page.locator("details.file summary").last().click();
  await page.getByRole("button", { name: "Show the log" }).last().click();
  const log = page.getByRole("button", { name: "Reading the log…" });
  await expect(log).toHaveAttribute("aria-busy", "true");
  await expect(page.locator(".log .waiting")).toBeVisible();
  await page.getByRole("button", { name: "Run everything again" }).click();
  await expect(page.getByRole("button", { name: "Asking GitHub…" })).toBeDisabled();
  go();
  await expect(log).toHaveCount(0);
  await expect(page.locator(".log .waiting")).toHaveCount(0);
});

test("a list that is asked something else shows that it is looking", async ({ page }) => {
  await to(page, "Runs");
  // There has to be a list first: until then the page waits for its first one, which looks otherwise.
  await expect(page.locator("section.day").first()).toBeVisible();
  let go = () => {};
  const held = new Promise<void>((r) => (go = r));
  await page.route(/\/runs\?.*state=failed/, async (route) => {
    await held;
    await route.continue();
  });
  await page.getByLabel("How they ended").selectOption("failed");
  await expect(page.locator(".asking")).toBeVisible();
  go();
  await expect(page.locator(".asking")).toHaveCount(0);
});

test("the letters stand in the middle of their line", async ({ page }) => {
  // The other test compares boxes; this one, where the font puts a capital in its box.
  const off = await page.evaluate(async () => {
    await document.fonts.ready;
    const c = document.createElement("canvas").getContext("2d")!;
    c.font = '600 100px "Overpass Variable"';
    const m = c.measureText("H");
    return (m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2 - m.actualBoundingBoxAscent / 2;
  });
  expect(Math.abs(off), "hundredths of the size").toBeLessThan(2);
});

test("on a phone what does not fit the bar is behind More", async ({ page }) => {
  test.skip(!phone(page), "a wide screen shows every place");
  const more = page.getByRole("button", { name: "More" });
  await expect(page.getByRole("link", { name: "Metrics" })).toHaveCount(0);
  await more.click();
  await expect(page.getByRole("link", { name: "Metrics" })).toBeVisible();
  await page.mouse.click(20, 200);
  await expect(page.getByRole("link", { name: "Metrics" })).toHaveCount(0);
});

/** What is fixed at the top of the screen and has a colour. iOS paints the ground of the clock with it, and goes on
 *  when it has gone (seen in 27.2, from the Home Screen); no browser of these tests does. */
const underTheClock = (page: Page) =>
  page.evaluate(() => {
    const seen = (s: CSSStyleDeclaration) => s.backgroundImage !== "none" || !/^(transparent|rgba\(.*, 0\))$/.test(s.backgroundColor);
    return [...document.querySelectorAll("body *")]
      .flatMap((e) => {
        const [s, box] = [getComputedStyle(e), e.getBoundingClientRect()];
        const out =
          s.position === "fixed" && box.top < 8 && box.width > innerWidth / 2 && box.height > 0 && seen(s)
            ? [e.className || e.tagName]
            : [];
        return e.matches("dialog[open]") && seen(getComputedStyle(e, "::backdrop")) ? [...out, "::backdrop"] : out;
      })
      .map(String);
  });

test("what dims the page dims the ground of the clock too, and leaves none of it there", async ({ page }) => {
  const ground = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const shade = () => page.evaluate(() => getComputedStyle(document.body, "::after").opacity);
  const before = await ground();
  if (phone(page)) {
    await page.getByRole("button", { name: "More" }).click();
    await expect.poll(ground).not.toBe(before);
    expect(await underTheClock(page)).toEqual([]);
    await page.mouse.click(20, 200);
    await expect.poll(ground).toBe(before);
  }
  await page.goto("/pulls/alex/atlas/212");
  await expect(page.getByRole("tab", { name: "2 changed files" })).toBeVisible();
  await page.evaluate(() => {
    const d = document.querySelector("#app main")!.appendChild(document.createElement("dialog"));
    d.textContent = "A question";
    d.showModal();
  });
  await expect.poll(ground).not.toBe(before);
  await expect.poll(shade).toBe("1");
  expect(await underTheClock(page)).toEqual([]);
  // It is as long as the page.
  expect(await page.evaluate(() => document.body.offsetHeight >= Math.max(innerHeight, document.getElementById("app")!.offsetHeight))).toBe(
    true,
  );
  await page.evaluate(() => document.querySelector("dialog[open]")!.setAttribute("data-leaves", ""));
  await expect.poll(ground).toBe(before);
  await expect.poll(shade).toBe("0");
});

test("a very large change opens at once and scrolls", async ({ page }) => {
  const lines = 100_000;
  const patch = `@@ -0,0 +1,${lines} @@\n${Array.from({ length: lines }, (_, i) => `+line ${i + 1}`).join("\n")}`;
  await page.route("**/api/v1/pulls/alex/atlas/212/files", (r) =>
    r.fulfill({ json: [{ filename: "data.txt", status: "added", additions: lines, deletions: 0, patch }] }),
  );
  await page.goto("/pulls/alex/atlas/212");
  await page.getByRole("tab", { name: "2 changed files" }).click();
  await expect(page.locator(".diff .add").first()).toContainText("line 1");
  const drawn = () => page.locator(".diff .line-of").count();
  expect(await drawn()).toBeLessThan(1000);
  await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
  await expect(page.getByText(`line ${lines}`, { exact: true })).toBeVisible();
  expect(await drawn(), "only what is near the screen is on the page").toBeLessThan(1000);
});

test("a change is coloured, by a program that is fetched only then", async ({ page }) => {
  const fetched: string[] = [];
  page.on("request", (r) => fetched.push(r.url()));
  await page.goto("/pulls/alex/atlas/212");
  await expect(page.getByRole("tab", { name: "2 changed files" })).toBeVisible();
  expect(fetched.filter((u) => /worker|rust/.test(u))).toEqual([]);
  await page.getByRole("tab", { name: "2 changed files" }).click();
  await expect(page.locator(".diff .add .c-word").first()).toHaveText("let");
  const [word, plain] = await page
    .locator(".diff .add .text")
    .first()
    .evaluate((el) => [getComputedStyle(el.querySelector(".c-word")!).color, getComputedStyle(el).color]);
  expect(word).not.toBe(plain);
  expect(
    fetched.filter((u) => /\/assets\/(go|python|swift)-/.test(u)),
    "only the grammars it needs",
  ).toEqual([]);
});

test("a change stays readable where it cannot be coloured", async ({ page }) => {
  await page.route("**/assets/worker-*.js", (r) => r.abort());
  await page.goto("/pulls/alex/atlas/212");
  await page.getByRole("tab", { name: "2 changed files" }).click();
  await expect(page.locator(".diff .add").first()).toContainText("let mut out: Vec<Row> = rows");
  await expect(page.locator(".diff .c-word")).toHaveCount(0);
});

test("the metrics are there as charts and as numbers", async ({ page }) => {
  await to(page, "Metrics");
  await expect(page.getByRole("figure")).toHaveCount(10);
  await expect(page.locator(".tile")).toHaveCount(8);
  await page.getByRole("button", { name: "Show numbers" }).click();
  await page.getByLabel("How far back").selectOption({ label: "Last 7 days" });
  await expect(page.getByRole("columnheader").first()).toHaveText("Day");
  await expect(page.getByRole("row")).toHaveCount(8);
  await page.getByRole("button", { name: "Show charts" }).click();
  await expect(page.getByRole("figure")).toHaveCount(10);
  await page.getByLabel("How far back").selectOption({ label: "Last 12 weeks" });
  await expect(page.getByText(/^[\d,]+ runs, by week$/)).toBeVisible();
});

test("another time or repository changes the drawings and nothing else of the page", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  // An answer takes its time, as it does over a line, and those of two times differ in how much there is of all.
  await page.route("**/api/v1/metrics**", async (route) => {
    const n = await (await route.fetch()).json();
    await new Promise((later) => setTimeout(later, 300));
    if (n.days === 7) n.suites = n.suites.slice(0, 1);
    await route.fulfill({ json: n });
  });
  await to(page, "Metrics");
  await page.waitForTimeout(1500);
  /** What each frame of a change had: the choices' places, the page's height, the drawings on the screen. */
  const watch = async (change: () => Promise<unknown>) => {
    await page.evaluate(() => {
      const seen: { places: string; high: number; drawings: number; same: boolean }[] = [];
      const tiles = [...document.querySelectorAll(".tile, .chart")];
      const look = () => {
        const at = [...document.querySelectorAll(".head :is(h1, select, button)")].map((e) => e.getBoundingClientRect());
        seen.push({
          places: at.map((r) => `${r.x.toFixed(1)} ${(r.y + scrollY).toFixed(1)} ${r.width.toFixed(1)}`).join(", "),
          high: document.documentElement.scrollHeight,
          drawings: [...document.querySelectorAll(".stage")].filter((e) => {
            const r = e.getBoundingClientRect();
            return r.bottom > 0 && r.top < innerHeight && !e.childElementCount;
          }).length,
          same: tiles.every((t) => t.isConnected),
        });
        if (!Object.hasOwn(window, "enough")) requestAnimationFrame(look);
      };
      look();
      Object.assign(window, { seen });
    });
    await change();
    await page.waitForTimeout(1200);
    return page.evaluate(() => {
      Object.assign(window, { enough: true });
      return new Promise<{ places: string; high: number; drawings: number; same: boolean }[]>((done) =>
        requestAnimationFrame(() => {
          Reflect.deleteProperty(window, "enough");
          done((window as unknown as { seen: { places: string; high: number; drawings: number; same: boolean }[] }).seen);
        }),
      );
    });
  };
  const time = page.getByLabel("How far back");
  for (const [says, change] of [
    ["to 7 days", () => time.selectOption("7")],
    ["to 12 weeks", () => time.selectOption("84")],
    ["back to 7 days, which is known", () => time.selectOption("7")],
    ["to one repository", () => page.getByLabel("Repository", { exact: true }).selectOption("alex/atlas")],
  ] as const) {
    const all = await watch(change);
    expect([...new Set(all.map((f) => f.places))], `${says}: the title and the choices stay where they are`).toHaveLength(1);
    expect(
      all.filter((f) => f.drawings),
      `${says}: no drawing is ever empty`,
    ).toEqual([]);
    expect(
      all.every((f) => f.same),
      `${says}: no card is taken down`,
    ).toBe(true);
    const [first, last] = [all[0]!.high, all.at(-1)!.high];
    expect(Math.min(...all.map((f) => f.high)), `${says}: the page goes from one height to the other`).toBeGreaterThanOrEqual(
      Math.min(first, last) - 1,
    );
    expect(Math.max(...all.map((f) => f.high)), says).toBeLessThanOrEqual(Math.max(first, last) + 1);
    const steps = all.map((f, i) => Math.abs(f.high - (all[i - 1]?.high ?? f.high)));
    if (Math.abs(first - last) > 40) expect(Math.max(...steps), `${says}: and not in one step`).toBeLessThan(Math.abs(first - last));
    await expect(page.locator(".goes")).toHaveCount(0);
  }
});

test("where the choices stand is the screen's to say, and not what is chosen", async ({ page }) => {
  await to(page, "Metrics");
  const places = () =>
    page.locator(".head :is(h1, select, button)").evaluateAll((all) =>
      all.map((e) =>
        Object.values(e.getBoundingClientRect().toJSON() as object)
          .map(Math.round)
          .join(" "),
      ),
    );
  for (const width of phone(page) ? [360, 402] : [920, 1100, 1280, 1600]) {
    await page.setViewportSize({ width, height: 900 });
    const first = await places();
    for (const days of ["7", "84", "30"]) {
      await page.getByLabel("How far back").selectOption(days);
      await page.waitForTimeout(250);
      expect(await places(), `${days} days at ${width}`).toEqual(first);
    }
  }
});

test("every choice at the top of a page is there to read, whichever is made", async ({ page }) => {
  test.skip(phone(page), "a phone's are as wide as half of it");
  for (const path of ["/runs", "/tests", "/metrics", "/pulls"]) {
    await page.goto(path);
    const cut = await page.locator(".head select").evaluateAll((all) =>
      all.flatMap((e) => {
        const s = e as HTMLSelectElement;
        const [like, pen] = [getComputedStyle(s), document.createElement("canvas").getContext("2d")!];
        pen.font = like.font;
        const room = s.clientWidth - parseFloat(like.paddingLeft) - parseFloat(like.paddingRight);
        return [...s.options].filter((o) => pen.measureText(o.text).width > room).map((o) => o.text);
      }),
    );
    expect(cut, path).toEqual([]);
  }
});

test("a chart's marks come on one after the other, and are the drawing's own afterwards", async ({ page }) => {
  await to(page, "Metrics");
  const chart = page.getByRole("figure").filter({ hasText: "Every pull request's run" });
  await chart.scrollIntoViewIfNeeded();
  const run = chart.locator("circle").first();
  await expect(run, "a run is there once it has fallen into place").toBeVisible();
  await expect(chart.locator("canvas")).toHaveCount(0);
  await run.click();
  await expect(page).toHaveURL(/\/runs\//);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await to(page, "Metrics");
  await chart.scrollIntoViewIfNeeded();
  await expect(run).toBeVisible();
  await expect(page.locator(".cast-waits")).toHaveCount(0);
});

test("no line of a chart goes through a name, however long it is", async ({ page }) => {
  await page.route("**/api/v1/metrics**", async (route) => {
    const n = await (await route.fetch()).json();
    n.repos[0] = "alex/a-weather-station-in-many-places";
    await route.fulfill({ json: n });
  });
  await to(page, "Metrics");
  const board = page.getByRole("figure").filter({ hasText: "The board" });
  await expect(board).toBeVisible();
  const names = board.locator("g:has(> .axis) > text");
  if (!phone(page)) await expect(names.first()).toHaveText("a-weather-station-in-many-places");
  const room = () =>
    names.evaluateAll((all) =>
      Math.min(...all.map((t) => t.nextElementSibling!.getBoundingClientRect().left - t.getBoundingClientRect().right), 99),
    );
  await expect.poll(room).toBeGreaterThan(8);
});

test("a failure is shown with where it is and how to run it", async ({ page }) => {
  await page.goto("/pulls/alex/atlas/212");
  await expect(page.getByText("The order matters to the export.")).toBeVisible();
  await page.getByRole("tab", { name: "CI, 1 failed" }).click();
  const failure = page.getByRole("article").filter({ hasText: "import::keeps_the_order" }).first();
  await expect(failure).toContainText("tests/import.rs:58");
  await expect(failure).toContainText("standards run unit 'import::keeps_the_order'");
  const [left, right] = await failure.locator(".command").evaluate((box) => {
    const at = (el: Element) => el.getBoundingClientRect();
    return [at(box.firstElementChild!).left - at(box).left, at(box).right - at(box.lastElementChild!).right];
  });
  expect(right, "as much room at the right as at the left").toBeCloseTo(left!, 0);
  await page.getByRole("tab", { name: "2 changed files" }).click();
  await expect(page.locator(".diff .add").first()).toContainText("let mut out: Vec<Row> = rows");
  await expect(page.getByRole("button", { name: "Merge", exact: true })).toBeDisabled();
});

test("what is written on GitHub leads to the dashboard's own pages, and to GitHub for the rest", async ({ page, context }) => {
  await page.goto("/pulls/alex/atlas/212");
  const description = page.locator(".prose").first();
  const [first, issue, rayon] = ["#210", "#198", "rayon"].map((name) => description.getByRole("link", { name, exact: true }));
  await expect(first!).toHaveAttribute("href", /^http:\/\/localhost:\d+\/pulls\/alex\/atlas\/210$/);
  for (const [link, to] of [
    [issue!, "https://github.com/alex/atlas/issues/198"],
    [rayon!, "https://github.com/rayon-rs/rayon"],
  ] as const) {
    await expect(link).toHaveAttribute("href", to);
    await expect(link).toHaveAttribute("target", "_blank");
  }

  // It opens here, without the page being loaded again, unless it is asked for in another tab.
  await page.evaluate(() => Object.assign(window, { same: true }));
  const other = context.waitForEvent("page");
  await first!.click({ modifiers: ["ControlOrMeta"] });
  await (await other).close();
  await expect(page).toHaveURL(/\/212$/);
  await first!.click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Tiles are read once");
  await page.goBack();
  const report = page.getByRole("article").filter({ hasText: "1 test failed" });
  await report.getByRole("link", { name: "run", exact: true }).click();
  await expect(page).toHaveURL(/\/runs\/alex\/atlas\/\d+$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Import rows on every core");
  expect(await page.evaluate(() => "same" in window), "it is still the page it was").toBe(true);
  expect(context.pages()).toHaveLength(1);
});

test("a pull request that is named somewhere else is a link too", async ({ page }) => {
  await page.goto("/runs");
  await page.getByRole("link", { name: "Tiles are read once (#210)" }).first().click();
  const title = page.getByRole("heading", { level: 1 });
  await expect(title).toHaveText("Tiles are read once (#210)");
  await title.getByRole("link", { name: "#210" }).click();
  await expect(page).toHaveURL(/\/pulls\/alex\/atlas\/210$/);

  await page.goto("/repos/alex/atlas");
  await expect(page.getByText("a file comes with a pull request: #210.")).toBeVisible();
  await page.getByRole("link", { name: "#210", exact: true }).click();
  await expect(page).toHaveURL(/\/pulls\/alex\/atlas\/210$/);

  // In a pull request's own title, and an address of the dashboard that is no page of it opens apart.
  await page.route("**/api/v1/pulls/alex/atlas/212", async (route) => {
    const got = await (await route.fetch()).json();
    got.pull.title = "Goes on where #210 and #9 ended";
    got.pulls = [210];
    got.body = `<a href="${new URL("/api/v1/instance", page.url())}">What it is</a>`;
    await route.fulfill({ json: got });
  });
  await page.goto("/pulls/alex/atlas/212");
  await expect(title).toHaveText("Goes on where #210 and #9 ended");
  await expect(page.getByRole("link", { name: "What it is" })).toHaveAttribute("target", "_blank");
  await expect(title.getByRole("link")).toHaveCount(1);
  await title.getByRole("link", { name: "#210" }).click();
  await expect(title).toHaveText("Tiles are read once");

  await page.goto("/standards");
  const made = page.locator(".entry").filter({ hasText: "One issue for each kind of run" });
  await expect(made.locator("code").locator("..")).toHaveAttribute("href", /^https:\/\/github\.com\/alex\/standards\/commit\//);
  const without = page.locator(".entry").filter({ hasText: "Suites share a runner" });
  await expect(without.locator("a.title")).toHaveAttribute("href", /^https:\/\/github\.com\/alex\/standards\/commit\//);
  await made.locator("a.title").click();
  await expect(page).toHaveURL(/\/pulls\/alex\/standards\/12$/);
});

test("a run shows its tests as they end", async ({ page }) => {
  await page.goto("/runs");
  await page.getByRole("link", { name: "A legend for the map" }).click();
  await expect(page.getByRole("heading", { name: "One test has failed so far" })).toBeVisible();
  await expect(page.getByText("legend::the_scale_is_round").first()).toBeVisible();
  const suite = page.getByRole("group").filter({ hasText: "e2e" }).last();
  const count = async () => Number((await suite.locator("summary").innerText()).match(/(\d+) tests so far/)?.[1]);
  const before = await count();
  await expect.poll(count, "more of them have ended").toBeGreaterThan(before);
  await suite.locator("summary").click();
  await expect(page.getByRole("list", { name: "The newest tests" }).getByText("Passed").first()).toBeVisible();
});

test("before its first test a suite shows what it is getting ready", async ({ page }) => {
  await page.route("**/api/v1/runs/alex/atlas/*/live", async (route) => {
    const got = await (await route.fetch()).json();
    const steps = [{ name: "Rust toolchain", seconds: 12.5, ok: true }];
    await route.fulfill({
      json: got.map((g: object) => ({ ...g, passed: 0, failed: 0, skipped: 0, last: [], broken: [], doing: "crates", steps })),
    });
  });
  await page.goto("/runs");
  await page.getByRole("link", { name: "A legend for the map" }).click();
  const suite = page.getByRole("group").filter({ hasText: "e2e" }).last();
  await expect(suite.locator("summary")).toContainText("Getting ready: crates");
  await suite.locator("summary").click();
  const ready = suite.getByRole("list", { name: "What is ready" }).getByRole("listitem");
  await expect(ready).toHaveCount(1);
  await expect(ready).toContainText(/Ready\s*Rust toolchain/);
});

test("a repository says what is missing, and runs one suite where it is asked to", async ({ page }) => {
  await page.goto("/repos/alex/atlas");
  await expect(page.getByText("7 of 9 are as the standard asks.")).toBeVisible();
  await expect(page.locator(".plate > .row", { hasText: "Nightly" })).toHaveText("NightlyPassed");
  const cells = await page.locator(".asked .cell").evaluateAll((all) => all.map((el) => el.getBoundingClientRect().height));
  expect(new Set(cells).size, "every cell is as high as the others").toBe(1);
  const lacks = page.getByRole("button", { name: "SECURITY.md" });
  await expect(lacks).toHaveAccessibleDescription("Missing");
  const says = page.locator(".asked .tip", { hasText: "Missing" });
  await expect(says).toBeHidden();
  await lacks.click();
  await expect(says).toBeVisible();
  await page.keyboard.press("Escape");
  await page.mouse.move(0, 0);
  await expect(page.locator(".asked .cell[aria-expanded=true]")).toHaveCount(0);
  await page.getByLabel("Which suite").selectOption({ label: "restore on fedora" });
  await page.getByLabel("On which branch").selectOption({ label: "#212 Import rows on every core" });
  await page.getByRole("button", { name: "Run it" }).click();
  await expect(page.getByRole("status")).toContainText("restore starts.");
});

test("the / key goes to the page's search field, where there is one", async ({ page }) => {
  await to(page, "Tests");
  const field = page.getByLabel("Find a test");
  await expect(field).toBeVisible();
  await page.keyboard.press("/");
  await expect(field).toBeFocused();
  await page.keyboard.type("a/b");
  await expect(field).toHaveValue("a/b");
  await to(page, "Runs");
  await page.keyboard.press("/");
  await expect(page.locator("main input[type=search]")).toHaveCount(0);
});

test("a test is quarantined at once, and what was done can be undone", async ({ page }) => {
  await page.goto(`/tests/alex/atlas?test=${encodeURIComponent("unit::import::keeps_the_order")}`);
  await page.getByRole("button", { name: "Quarantine" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("status")).toContainText("Quarantined");
  await expect(page.getByRole("button", { name: "Let it decide again" })).toBeVisible(); // the page knows at once
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("button", { name: "Quarantine" })).toBeVisible();
  await page.getByRole("button", { name: "Quarantine" }).click();
  await expect(page.getByRole("button", { name: "Let it decide again" })).toBeVisible();
  await to(page, "Tests");
  await page.getByRole("button", { name: /^Let (it|all) decide again$/ }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /^Let (it|all) decide again$/ })
    .click();
  await expect(page.getByText("in quarantine:")).toHaveCount(0);
});

test("a token is made, shown once, lets an app in, and is stopped after a question", async ({ page, request }) => {
  await page.goto("/settings/tokens");
  await page.getByLabel("What is the new one for?").fill("DevRex on iPad");
  await page.getByRole("button", { name: "Make a token" }).click();
  const shown = page.locator(".shown-once code");
  await expect(shown).toHaveText(["http://localhost:8092", /^st_/]);
  const token = await shown.nth(1).innerText();
  expect(token).toMatch(/^st_[\w-]{43}$/);
  const ask = () => request.get("/api/v1/home", { headers: { Authorization: `Bearer ${token}` } });
  expect((await ask()).status()).toBe(200);
  await page.reload();
  const row = page.locator(".settings > li", { hasText: "DevRex on iPad" });
  await expect(row).toContainText(`${token.slice(0, 7)}…`);
  await expect(shown).toHaveCount(0);
  await row.locator(".button.small").click();
  await page.getByRole("button", { name: "Stay" }).click();
  expect((await ask()).status()).toBe(200);
  await row.locator(".button.small").click();
  await page.getByRole("dialog").getByRole("button", { name: "Stop it" }).click();
  await expect(row).toHaveCount(0);
  expect((await ask()).status()).toBe(401);
});

test("signing out everywhere asks, and every device is at the door at once", async ({ page, browser }, info) => {
  const context = await browser.newContext(info.project.use);
  const other = await context.newPage();
  await enter(other);
  await page.goto("/settings/devices");
  const rows = page.locator("main .settings > li");
  await expect(rows.first()).toContainText("This one");
  const n = await rows.count();
  expect(n).toBeGreaterThan(1);
  await rows.last().getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Sign out" }).click();
  await expect(rows).toHaveCount(n - 1);
  await page.getByRole("button", { name: "Sign out everywhere" }).click();
  await page.getByRole("button", { name: "Stay" }).click();
  await expect(other.getByRole("group", { name: "Keypad" })).toHaveCount(0);
  await page.getByRole("button", { name: "Sign out everywhere" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Sign out" }).click();
  for (const p of [page, other]) await expect(p.getByRole("group", { name: "Keypad" })).toBeVisible();
  await context.close();
});

test("the passcode is changed, and the one before opens nothing any more", async ({ page }) => {
  const change = async (now: string, next: string) => {
    await page.goto("/settings/passcode");
    await page.getByRole("link", { name: "Change it" }).click();
    await tap(page, now);
    await expect(page.getByRole("heading", { name: "Choose a passcode" })).toBeVisible();
    for (let n = 6; n < next.length; n++) await page.getByRole("button", { name: "Longer" }).click();
    await tap(page, next);
    await expect(page.getByRole("heading", { name: "Once more" })).toBeVisible();
    await tap(page, next);
    await expect(page.locator(".toast")).toContainText("The passcode is changed.");
  };
  await change(passcode, "24681012");
  try {
    const wrong = await page.evaluate(
      async (code) => (await fetch("/api/v1/passcode/check", { method: "POST", body: JSON.stringify({ passcode: code }) })).status,
      passcode,
    );
    expect(wrong).toBe(401);
  } finally {
    await change("24681012", passcode);
  }
});

test("a device with a lock asks when it is seen again, also with no signal", async ({ page, context }) => {
  await page.goto("/settings/passcode");
  await page.getByLabel("Ask for it").selectOption({ label: "At once" });
  await tap(page, passcode);
  await expect(page.getByLabel("Ask for it")).toHaveValue("0");
  const away = (hidden: boolean) =>
    page.evaluate((hidden) => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
      document.dispatchEvent(new Event("visibilitychange"));
    }, hidden);
  await away(true);
  await context.setOffline(true);
  await away(false);
  const pad = page.getByRole("group", { name: "Keypad" });
  await expect(pad).toBeVisible();
  await expect(page.getByRole("heading", { name: "Passcode" })).toBeHidden();
  await tap(page, "111111");
  await expect(page.getByText("Not that one.")).toBeVisible();
  await tap(page, passcode);
  await expect(pad).toHaveCount(0);
  await context.setOffline(false);
  wrong = wrong.filter((x) => !x.includes("INTERNET_DISCONNECTED")); // (there was none)
  await page.getByLabel("Ask for it").selectOption({ label: "Never" });
  await away(true);
  await away(false);
  await expect(pad).toHaveCount(0);
});

test("settings are kept", async ({ page }) => {
  await page.goto("/settings/notifications");
  const minutes = page.getByLabel("Minutes a collected one waits");
  await minutes.fill("25");
  // The page connects anew and reads everything again, while somebody is typing.
  const again = page.waitForResponse(/\/api\/v1\/settings$/);
  await page.evaluate(() => {
    const now = Date.now;
    Date.now = () => now() + 60_000;
    document.dispatchEvent(new Event("visibilitychange"));
    Date.now = now;
  });
  await again;
  await expect(minutes).toHaveValue("25");
  await page.getByLabel("Hold them at night").check();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Saved.");
  await page.reload();
  await expect(minutes).toHaveValue("25");
  await expect(page.getByLabel("Hold them at night")).toBeChecked();
});

test("what is ready is merged from the first page, and is gone from it", async ({ page }, info) => {
  test.skip(info.project.name === "phone", "there is one such pull request, and the desktop merged it");
  const row = page.getByRole("listitem").filter({ hasText: "Retries wait longer each time" });
  let answer = () => {};
  await page.route("**/harbor/41/merge", async (route) => {
    await new Promise<void>((go) => (answer = go));
    await route.continue();
  });
  await row.getByRole("button", { name: "Merge" }).click();
  await expect(row.getByRole("button", { name: "Merging…" })).toBeDisabled();
  answer();
  await expect(page.getByRole("status")).toContainText("Merged harbor #41.");
  await expect(row).toHaveCount(0);
});

test("what happens on GitHub shows on an open page by itself", async ({ page, request }) => {
  // This GitHub sends no webhooks: it is looked at every seven seconds, and now and then everything is
  // read anew first.
  test.setTimeout(90_000);
  const timeout = 30_000;
  const onGitHub = (state: string) =>
    request.patch("http://localhost:8093/repos/alex/atlas/pulls/211", { headers: { Authorization: "Bearer FAKE" }, data: { state } });
  await expect(page.getByText("Live", { exact: true })).toBeVisible();
  await to(page, "Pull requests");
  const row = page.getByRole("listitem").filter({ hasText: "Bump serde" });
  await expect(row).toBeVisible();
  await onGitHub("closed");
  await expect(row).toHaveCount(0, { timeout });
  await page.getByRole("tab", { name: "Merged and closed" }).click();
  await expect(page.locator(".entry").first()).toContainText("Bump serde");
  await page.getByRole("tab", { name: "Open" }).click();
  await onGitHub("open");
  await expect(row).toBeVisible({ timeout });
});

test("an iPhone app is shown as it stands, and what is pressed reaches standards", async ({ page, request }) => {
  const opens = async (version: string, build: number) => {
    const headers = { Authorization: "Bearer FAKE-key-signed-into-lantern" };
    const data = { version, build, phone: "a-vendor", model: "iPhone19,2" };
    expect((await request.post("/hooks/apps/u/lantern", { headers, data })).status()).toBe(200);
  };
  const signs = async (what: string, about: object, data: object | string) => {
    const headers = { "X-About": Buffer.from(JSON.stringify(about)).toString("base64") };
    expect((await request.post(`http://localhost:8093/signing/${what}`, { headers, data })).status()).toBe(200);
  };
  await opens("1.4.0", 12);
  const need = page.locator(".entry", { hasText: "Lantern 1.5.0 is ready" });
  await expect(need).toContainText("You have 1.4.0.");
  await need.getByRole("link", { name: "Install" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("iPhone apps");
  const icon = page.locator(".entry", { hasText: "Lantern" }).locator(".app-icon img");
  await expect.poll(() => icon.evaluate((i) => (i as HTMLImageElement).naturalWidth)).toBe(90);
  await page.locator(".entry", { hasText: "Lantern" }).getByRole("link", { name: "Lantern" }).click();
  await expect(page.locator(".row", { hasText: "iPhone 18 Pro" })).toContainText("1.4.0, since");
  await opens("1.5.0", 14);
  await expect(page.locator(".row", { hasText: "iPhone 18 Pro" })).toContainText("1.5.0, since");

  await page.goto("/apps/harbor/41"); // (a link into the app's page, from the app itself or a notification)
  await expect(page).toHaveURL(/\/pulls\/alex\/harbor\/41\?tab=iphone$/);
  await expect(page.getByText("5 of 8 pictures changed")).toBeVisible();
  const again = page.getByRole("button", { name: "Send to my iPhone" });
  // (On the phone the desktop's has been signed already: the server is the same one.)
  await expect(page.getByRole("button", { name: "Try it" }).or(again)).toBeVisible();
  if (!(await again.count())) {
    await page.getByRole("button", { name: "Try it" }).click();
    await expect(page.getByText("Waiting for a Mac")).toBeVisible();
    const app = {
      app: "harbor",
      pull: 41,
      build: 10,
      commit: "4141",
      ends: "2099-01-01",
      bundle: "com.example.harbor.preview",
      key: "FAKE-key-of-a-preview",
    };
    await signs("signed", app, "FAKE-signed-app");
  }
  await again.click();
  await expect(page.getByText("No iPhone takes this dashboard's notifications yet.")).toBeVisible();
});

test.describe("what this browser keeps", () => {
  test.use({ serviceWorkers: "allow" });
  test("a page from before a deployment says that a new version is live, and loads it", async ({ page }) => {
    const notice = page.getByText("A new version is ready.");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForTimeout(500);
    await expect(notice).toHaveCount(0); // the same program answers
    // This browser keeps the app: here, the one from before.
    await expect.poll(() => page.evaluate(() => !!navigator.serviceWorker.controller)).toBe(true);
    await page.evaluate(async () => {
      const kept = await caches.open((await caches.keys()).find((n) => n.startsWith("standards-app-"))!);
      const old = (await (await kept.match("/"))!.text()).replace(/(name="version" content=")[^"]+/, "$1anoldone");
      await kept.put("/", new Response(old, { headers: { "Content-Type": "text/html" } }));
    });
    await page.goto("/");
    await expect(notice).toBeVisible();
    await page.getByRole("button", { name: "Reload" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(notice).toHaveCount(0);
  });
});

test("a page that was away catches up when it is looked at again", async ({ page }) => {
  const seen = (hidden: boolean) =>
    page.evaluate((h) => {
      Object.defineProperty(document, "hidden", { value: h, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    }, hidden);
  await expect(page.getByText("Live", { exact: true })).toBeVisible();
  await page.clock.install();
  await seen(true);
  await page.clock.fastForward(60_000);
  const [asked] = await Promise.all([page.waitForRequest("**/api/v1/home"), seen(false)]);
  expect(asked.method()).toBe("GET");
});

test("a wrong passcode says so, and signing out ends it", async ({ page }) => {
  await page.goto("/settings/devices");
  await page.getByRole("button", { name: "Sign out here" }).click();
  const pad = page.getByRole("group", { name: "Keypad" });
  await expect(pad).toBeVisible();
  await expect(
    page.locator("main button.button:not([aria-label])").filter({ hasText: /sign in|continue|enter/i }),
    "the last digit sends it",
  ).toHaveCount(0);
  await tap(page, "111111");
  await expect(page.getByText("Not that one.")).toBeVisible();
  await page.goto("/runs");
  await expect(pad).toBeVisible();
});

test("a release that is being made cannot be asked for again", async ({ page }) => {
  await page.goto("/repos/alex/atlas");
  const release = page.getByRole("button", { name: "Release", exact: true });
  const making = page.getByRole("button", { name: "Releasing…" });
  await expect(release.or(making)).toBeVisible();
  // (On the phone the desktop's press is still being made: the server is the same one.)
  if (await release.count()) {
    await release.click();
    await page.getByRole("dialog").getByRole("button", { name: "Release", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("The release starts.");
  }
  await expect(page.getByRole("dialog")).toBeHidden(); // (it goes down first)
  await expect(making).toBeDisabled();
  await expect(page.getByLabel("Which number goes up")).toBeDisabled();
  await expect(page.getByRole("link", { name: "Its run" })).toBeVisible();
  await page.reload();
  await expect(making).toBeDisabled();
});

test("a run that is started again draws only what runs again", async ({ page }) => {
  const red = await page.evaluate(async () => {
    const all = (await (await fetch("/api/v1/repos")).json()) as { name: string; main_run: number }[];
    return all.find((r) => r.name === "alex/lantern")!.main_run;
  });
  await page.goto(`/runs/alex/lantern/${red}`);
  const again = page.getByRole("button", { name: "Run failed jobs again" });
  const before = page.getByText(/passed in an earlier attempt and w(as|ere) not run again/);
  await expect(again.or(before)).toBeVisible();
  if (await again.count()) await again.click();
  await expect(before).toBeVisible({ timeout: 15_000 });
  // The rails begin where the names end.
  const rails = await page.locator("svg.line .wait").evaluateAll((all) => all.map((el) => Number(el.getAttribute("x1"))));
  expect(rails.length).toBeGreaterThan(0);
  expect(Math.min(...rails)).toBeGreaterThanOrEqual(phone(page) ? 90 : 150);
});

test("a job's bar has the colour of its lamp, however it ended", async ({ page }) => {
  const held = await page.evaluate(async () => {
    const all = await (await fetch("/api/v1/runs?state=standards&most=400")).json();
    return all.runs.find((r: { mode: string; pull?: number }) => r.mode === "pr" && r.pull === 211).id as number;
  });
  await page.route(`**/api/v1/runs/alex/atlas/${held}`, async (route) => {
    const run = await (await route.fetch()).json();
    const lost = run.jobs.find((j: { name: string }) => j.name.endsWith("e2e"));
    Object.assign(lost, { state: "cancelled", suites: [] }); // as GitHub says of a machine that never came back
    const none = run.jobs.find((j: { name: string }) => j.name.endsWith("unit"));
    Object.assign(none, { state: "cancelled", suites: [], started: undefined }); // and of one that never came
    await route.fulfill({ json: run });
  });
  await page.goto(`/runs/alex/atlas/${held}`);
  await expect(page.locator(".line .job")).not.toHaveCount(0);
  const colours = await page.evaluate(() => {
    const lamps = new Map(
      [...document.querySelectorAll("details.file > summary")].map((s) => [
        s.querySelector(".title")!.textContent!,
        getComputedStyle(s.querySelector(".lamp")!).backgroundColor,
      ]),
    );
    return [...document.querySelectorAll(".line g")].map((g) => {
      const name = g.querySelector("text")!.textContent!;
      const bar = getComputedStyle(g.querySelector(".job")!);
      return { name, bar: name === "unit" ? bar.stroke : bar.fill, lamp: lamps.get(name) };
    });
  });
  for (const { name, bar, lamp } of colours) expect(bar, name).toBe(lamp);
});

test("a command gets a machine, and the next one goes to the same", async ({ page }) => {
  await page.goto("/machines/new?branch=faster-import");
  await page.getByLabel("Repository").selectOption("alex/atlas");
  await page.getByLabel("Branch").fill("faster-import");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByText("Say what to run.")).toBeVisible();
  // (a Mac: a test before this one leaves jobs of CI that wait for Linux, and those go first)
  await page.locator(".pick").getByText("Mac", { exact: true }).click();
  await page.getByLabel("Command").fill("make fuzz");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "alex/atlas" })).toBeVisible();
  await expect(page.getByText("Waiting for GitHub")).toBeVisible();
  await expect(page.getByText("It has not begun yet.")).toBeVisible();
  const first = new URL(page.url()).pathname;
  await page.getByRole("link", { name: "Run a command" }).click();
  await expect(page.getByText("The one that is already there for this branch")).toBeVisible();
  await page.getByLabel("Command").fill("df -h");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.locator(".entry")).toHaveCount(2);
  expect(new URL(page.url()).pathname).toBe(first);
  await page.getByRole("button", { name: "Stop machine" }).click();
  await page.locator("dialog[open]").getByRole("button", { name: "Stop machine" }).click();
  await expect(page.getByText("It is ending. Whoever used it knows.")).toBeVisible();
});

test("a service that has free machines is connected in Settings", async ({ page }) => {
  await page.goto("/machines");
  await page.getByRole("link", { name: "Connect" }).click();
  await page.getByRole("link", { name: /Freestyle/ }).click();
  await expect(page.getByRole("heading", { name: "What to do" })).toBeVisible();
  // (no key here: with one the real service would be asked, and what comes of that is tried in sources_test.go)
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText("Paste the key.")).toBeVisible();
  await expect(page.getByText("Not connected")).toBeVisible();
});
