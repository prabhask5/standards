// The demo: a mode of one tab, whose journeys play by themselves. What they show together: journeys.spec.ts.
import { expect, type Page, test } from "@playwright/test";
import { phone, started } from "./enter";

export interface Player {
  playing: { journey: number; step: number; held: boolean; going: boolean } | undefined;
  parts: { name: string; from: number; to: number }[];
  jumps: { journey: string; step: number; ms: number }[];
  far: () => number;
  ends: () => number[];
  names: () => string[];
  missed: string[];
  start: (journey: number, part?: number) => void;
}
declare global {
  interface Window {
    journeys: Player;
    journeysPace: (to: number) => void;
  }
}
const now = (page: Page) => page.evaluate(() => ({ ...window.journeys.playing, far: window.journeys.far() }));
const goes = (page: Page) => expect.poll(async () => (await now(page)).going, { timeout: 15_000 }).toBe(false);

let wrong: string[] = [];
let outside: string[] = [];
test.beforeEach(async ({ page }) => {
  wrong = [];
  outside = [];
  await started(page);
  page.on("pageerror", (e) => wrong.push(String(e)));
  page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  // Everything it needs is under /demo: the rest may be behind a sign-in.
  page.on("request", (r) => {
    const at = new URL(r.url());
    if (at.protocol.startsWith("http") && !/^\/demo(\/|$)/.test(at.pathname)) outside.push(r.url());
  });
});
test.afterEach(() => expect({ wrong, outside }).toEqual({ wrong: [], outside: [] }));

const slip = (page: Page) => page.getByRole("region", { name: "The demo" });
const bar = (page: Page) => page.getByRole("region", { name: "The journey" });
const list = (page: Page) => page.getByRole("region", { name: "Journeys" });
async function open(page: Page, to = "/demo") {
  await page.goto(to);
  await expect(slip(page)).toBeVisible();
}
/** A journey plays, and the card over it is gone. */
async function play(page: Page, name: string) {
  await open(page);
  await list(page).getByRole("button", { name }).click();
  await expect(bar(page)).toBeVisible();
  await goes(page);
}

test("it opens for anybody, with its journeys, and lasts in this tab until Exit", async ({ page, context }) => {
  await open(page);
  await expect(list(page).getByRole("button", { name: "Play all" })).toBeVisible();
  await expect(list(page).locator("li")).toHaveCount(await page.evaluate(() => window.journeys.names().length));
  await expect(page).toHaveTitle(/^(\(\d+\) )?standards demo$/);
  if (phone(page))
    await expect(async () => {
      const at = (await list(page).boundingBox())!;
      expect([at.x, at.y, at.width], "nothing of the page looks out from behind it").toEqual([0, 0, page.viewportSize()!.width]);
      expect(at.height).toBeGreaterThan(page.viewportSize()!.height);
    }).toPass();
  await slip(page).getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "3 things need you" })).toBeVisible();
  await page.goto("/pulls?show=past");
  await expect(page).toHaveURL(/\/demo\/pulls\?show=past$/);
  await expect(page.getByRole("tab", { name: "Merged and closed", selected: true })).toBeVisible();
  await expect(list(page), "only the start has them open").toHaveCount(0);
  const other = await context.newPage();
  await started(other);
  await other.goto("/runs");
  await expect(other, "another tab is the dashboard's").toHaveURL(/:8092\/runs$/);
  await slip(page).getByRole("button", { name: "Exit" }).click();
  await expect(page.getByRole("group", { name: "Keypad" }).or(page.getByLabel("Setup key"))).toBeVisible();
  await page.goto("/runs");
  await expect(page).toHaveURL(/:8092\/runs$/);
  outside = []; // (that was the dashboard)
});

/** A browser that has a newer version of the demo ready beside the one it opened. */
const newer = (page: Page, after = 0) =>
  page.addInitScript((after) => {
    const heard = new EventTarget();
    const waiting = {
      state: "installed",
      postMessage: () => {
        const n = Number(sessionStorage.getItem("taken")) + 1;
        sessionStorage.setItem("taken", String(n));
        heard.dispatchEvent(new Event("controllerchange"));
      },
    };
    const r = Object.assign(new EventTarget(), { waiting: undefined as unknown, installing: null });
    const comes = () => (r.waiting = sessionStorage.getItem("taken") ? undefined : waiting);
    Object.assign(heard, {
      controller: {},
      getRegistration: () => Promise.resolve(r),
      register: () => new Promise((done) => setTimeout(() => (comes(), done(r)), after)),
    });
    Object.defineProperty(navigator, "serviceWorker", { value: heard });
  }, after);

test("the demo is the newest there is, by itself, until somebody has touched it", async ({ page }) => {
  await newer(page);
  await started(page);
  let loads = 0;
  page.on("load", () => loads++);
  await page.goto("/demo");
  await expect.poll(() => loads).toBe(2);
  await expect(list(page)).toBeVisible();
  await page.waitForTimeout(500);
  expect(loads, "once").toBe(2);
});

test("a newer demo waits for the next time once somebody has begun", async ({ page }) => {
  await newer(page, 1500);
  await started(page);
  let loads = 0;
  page.on("load", () => loads++);
  await page.goto("/demo");
  await list(page).getByRole("button", { name: "Play all" }).click();
  await page.waitForTimeout(3000);
  expect(loads).toBe(1);
});

test("a journey plays by itself, and its bar lies over a page that never moves for it", async ({ page }) => {
  await open(page);
  await slip(page).getByRole("button", { name: "Close" }).click();
  const at = () => page.evaluate(() => ["main", ".frame"].map((x) => JSON.stringify(document.querySelector(x)!.getBoundingClientRect())));
  const before = await at();
  await slip(page).getByRole("button", { name: "Journeys" }).click();
  await list(page).getByRole("button", { name: "In the tunnel" }).click();
  await goes(page);
  await expect(page.getByRole("heading", { level: 1, name: "3 things need you" })).toBeVisible();
  expect((await at())[0]!.replace(/"(height|bottom)":[\d.]+/g, "")).toBe(before[0]!.replace(/"(height|bottom)":[\d.]+/g, ""));
  const face = (await bar(page).locator(".face").boundingBox())!;
  expect([face.width, face.height]).toEqual([phone(page) ? Math.min(386, page.viewportSize()!.width - 16) : 420, 108]);
  expect(Math.abs(face.x + face.width / 2 - page.viewportSize()!.width / 2)).toBeLessThan(1);
  const parts = await page.evaluate(() => window.journeys.parts.length);
  await expect(bar(page).locator(".line .done")).toHaveCount(parts);
  const first = await now(page);
  await expect.poll(async () => (await now(page)).step, { timeout: 15_000 }).toBeGreaterThan(first.step!);
  expect((await now(page)).far).toBeGreaterThan(first.far);
});

test("the bar folds into a ring whose outline is the line, and opens again", async ({ page }) => {
  await play(page, "A red morning");
  const box = async () => {
    const r = bar(page).locator("rect");
    return [Number(await r.getAttribute("width")), Number(await r.getAttribute("height")), Number(await r.getAttribute("rx"))].map(
      Math.round,
    );
  };
  await bar(page).getByRole("button", { name: "Collapse" }).click();
  await expect.poll(box).toEqual([48, 48, 24]);
  await expect(bar(page).locator(".face")).toBeHidden();
  const ring = (await bar(page).getByRole("button", { name: "Open the bar" }).boundingBox())!;
  expect(page.viewportSize()!.width - ring.x - ring.width).toBeLessThanOrEqual(12);
  await page.getByRole("button", { name: "Stand still, on the page" }).click({ position: { x: 100, y: 400 } });
  await expect(bar(page).locator(".stands")).toHaveCSS("opacity", "1");
  await bar(page).getByRole("button", { name: "Open the bar" }).click();
  await expect.poll(async () => (await box())[1]).toBe(108);
});

test("with less motion the bar changes at once, and the journey plays", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await play(page, "A red morning");
  await bar(page).getByRole("button", { name: "Collapse" }).click();
  await page.waitForTimeout(120);
  await expect(bar(page).locator("rect")).toHaveAttribute("width", "48.00");
  const { step } = await now(page);
  await expect.poll(async () => (await now(page)).step, { timeout: 15_000 }).toBeGreaterThan(step!);
});

test("a touch on the page holds everything, in the middle of a movement too, and another goes on", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await play(page, "A red morning"); // (it begins with a train that goes over the page)
  await page.waitForTimeout(400);
  await page.getByRole("button", { name: "Stand still, on the page" }).click({ position: { x: 100, y: 400 } });
  await expect(page.getByText("Touch to go on")).toHaveCSS("opacity", "1");
  const still = () =>
    page.evaluate(() => [
      window.journeys.far(),
      ...document
        .getAnimations()
        .flatMap((a) => ((a.effect as KeyframeEffect).target?.closest(".demo-layer") ? [] : [Number(a.currentTime)])),
    ]);
  const was = await still();
  expect(was.length).toBeGreaterThan(1);
  await page.waitForTimeout(1500);
  expect(await still()).toEqual(was);
  await page.getByRole("button", { name: "Go on, on the page" }).click({ position: { x: 100, y: 400 } });
  await expect.poll(async () => (await now(page)).far).toBeGreaterThan(was[0]!);
  await page.keyboard.press("Space");
  await expect.poll(async () => (await now(page)).held).toBe(true);
});

test("the line goes to a part, by a tap or drawn along, and says its name", async ({ page }) => {
  await play(page, "From red to main");
  const line = bar(page).getByRole("slider");
  const { x, y, width } = (await line.boundingBox())!;
  const { ends, names, from } = await page.evaluate(() => {
    const p = window.journeys;
    return { ends: p.ends(), names: p.parts.map((x) => x.name), from: p.parts.map((x) => x.from) };
  });
  // (the line begins six pixels into what takes a finger for it)
  const middle = (i: number) => x + 6 + (width - 12) * (((ends[i - 1] ?? 0) + ends[i]!) / 2);
  await page.mouse.move(middle(1), y + 10);
  await page.mouse.down();
  await page.mouse.move(middle(3), y + 10, { steps: 5 });
  await expect(bar(page).locator("p")).toHaveText(names[3]!);
  await page.mouse.up();
  await expect(page.locator(".demo-card[data-on] h1")).toHaveText(names[3]!);
  await expect(page.locator(".demo-card[data-on] p")).toHaveText(`Part 4 of ${names.length}\nFrom red to main`);
  await goes(page);
  expect((await now(page)).step).toBe(from[3]!);
  await page.mouse.click(middle(1), y + 10);
  await goes(page);
  expect((await now(page)).step, "back is from the beginning").toBe(from[1]!);
  await expect(page.locator(".demo-card[data-on]")).toHaveCount(0);
});

test("back is a music player's, and the ends are grey", async ({ page }) => {
  const key = (name: string) => bar(page).getByRole("button", { name, exact: true });
  await play(page, "The first evening");
  await expect(key("The part before")).toBeDisabled();
  await expect(key("The journey before"), "right at the beginning of the first").toBeDisabled();
  await page.waitForTimeout(3200);
  await expect(key("The journey before")).toBeEnabled();
  await key("The next part").click();
  await goes(page);
  const parts = await page.evaluate(() => window.journeys.parts.map((p) => p.from));
  expect((await now(page)).step).toBe(parts[1]!);
  await page.waitForTimeout(3200);
  await key("The part before").click();
  await goes(page);
  expect((await now(page)).step, "later it begins this one again").toBe(parts[1]!);
  await key("The part before").click();
  await goes(page);
  expect((await now(page)).step, "at once it is the one before").toBe(0);
  await key("The next journey").click();
  await expect(page.locator(".demo-card[data-on] h1")).toHaveText("A red morning");
  await expect(page.locator(".demo-card[data-on] p")).toContainText(/^2 of \d+/);
  await goes(page);
  await key("The journey before").click();
  await goes(page);
  expect((await now(page)).journey).toBe(0);
  await page.evaluate(() => window.journeys.start(window.journeys.names().length - 1));
  await goes(page);
  await expect(key("The next journey")).toBeDisabled();
  await page.evaluate(() => window.journeys.start(window.journeys.playing!.journey, window.journeys.parts.length - 1));
  await goes(page);
  await expect(key("The next part")).toBeDisabled();
});

test("stopped, one is where it was and can press everything, and can go on with it", async ({ page }) => {
  await play(page, "A red morning");
  await bar(page).getByRole("button", { name: "The next part" }).click();
  await goes(page);
  await bar(page).getByRole("button", { name: "Stop the journey" }).click();
  await expect(bar(page)).toHaveCount(0);
  await expect(page).toHaveURL(/\/demo\/runs\/alex\/lantern\/\d+$/);
  await page.getByText("Output").first().click();
  await expect(page.getByText("worker 2 took row 0").first()).toBeVisible();
  await slip(page).getByRole("button", { name: "Journeys" }).click();
  await list(page).getByRole("button", { name: "Go on with 2, A red morning" }).click();
  await expect(page.locator(".demo-card[data-on] h1")).toHaveText("The run that failed");
  await goes(page);
});

test("a journey that ends is followed by the next one, and after the last the list is there", async ({ page }) => {
  test.setTimeout(120_000);
  await open(page);
  await page.evaluate(() => {
    const w = window;
    w.journeysPace(8);
    w.journeys.start(w.journeys.names().indexOf("machines"), 4);
  });
  await expect.poll(async () => (await now(page)).journey, { timeout: 60_000 }).toBe(9 + 1);
  await page.evaluate(() => {
    const w = window;
    w.journeys.start(w.journeys.names().length - 1, 7);
  });
  await expect(list(page)).toBeVisible({ timeout: 60_000 });
});

test("to any part of any journey it is a moment", async ({ page }) => {
  test.setTimeout(240_000);
  await open(page);
  const all = await page.evaluate(() => window.journeys.names().length);
  for (let i = 0; i < all; i++) {
    await page.evaluate((i) => window.journeys.start(i), i);
    await goes(page);
    await page.evaluate((i) => window.journeys.start(i, window.journeys.parts.length - 1), i);
    await goes(page);
  }
  const jumps = await page.evaluate(() => window.journeys.jumps.filter((j) => j.step > 0));
  const slowest = jumps.sort((a, b) => b.ms - a.ms)[0]!;
  test.info().annotations.push({ type: "slowest jump", description: JSON.stringify(slowest) });
  console.log(`the slowest jump: ${JSON.stringify(slowest)}`);
  expect(slowest.ms, JSON.stringify(jumps.slice(0, 5))).toBeLessThan(8000); // (a second is the aim; a busy runner is slower)
});

test.describe("what this browser keeps", () => {
  test.use({ serviceWorkers: "allow" });
  test("it works with no signal, once it was open", async ({ page, context }) => {
    await open(page);
    await expect
      .poll(() => page.evaluate(async () => (await navigator.serviceWorker.getRegistration("/demo"))?.active?.state), { timeout: 20_000 })
      .toBe("activated");
    await context.setOffline(true);
    await page.goto("/demo");
    await expect(list(page).getByRole("button", { name: "Play all" })).toBeVisible();
    await page.evaluate(() => window.journeys.start(1, 1));
    await goes(page);
    await context.setOffline(false);
  });
});

test("links do not leave the demo", async ({ page }) => {
  await open(page, "/demo/pulls/alex/atlas/212");
  await page.locator(".prose").first().getByRole("link", { name: "#210", exact: true }).click();
  await expect(page).toHaveURL(/\/demo\/pulls\/alex\/atlas\/210$/);
  await page.goBack();
  await page.getByRole("link", { name: "atlas #212" }).click();
  await expect(page.getByText("The demo stays here. This opens github.com.")).toBeVisible();
  await expect(page).toHaveURL(/\/demo\/pulls\/alex\/atlas\/212$/);
});

test("looking around freely, a merge has a run that goes by and ends", async ({ page }) => {
  test.setTimeout(90_000);
  await open(page, "/demo/runs");
  await page.getByRole("link", { name: /^Home/ }).click();
  await page.locator(".entry", { hasText: "Retries wait longer each time" }).getByRole("button", { name: "Merge" }).click();
  await expect(page.getByText("Merged harbor #41.")).toBeVisible();
  const running = page.locator("section", { has: page.getByRole("heading", { name: "Running now" }) });
  await running.getByRole("link", { name: "Retries wait longer" }).click();
  await expect(page.locator(".state", { hasText: "Running" }).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/tests? so far/).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".deck .state", { hasText: "Passed" })).toBeVisible({ timeout: 45_000 });
});
