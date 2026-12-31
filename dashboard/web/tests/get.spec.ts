import { expect, test, type Page } from "@playwright/test";

// The page of somebody an app is shared with (../get), in every state its demo has.

type Moments = { all: string[]; plays: (id: string, apps?: number, sky?: string) => void };
declare global {
  interface Window {
    moments: Moments;
    drew: number;
  }
}

const opens = async (page: Page, moment = "hello") => {
  const wrong: string[] = [];
  page.on("pageerror", (e) => wrong.push(String(e)));
  page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  page.on("response", (r) => r.status() >= 400 && wrong.push(`${r.status()} ${r.url()}`));
  await page.addInitScript(() => {
    window.drew = 0;
    const real = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (f) => (window.drew++, real(f));
  });
  await page.goto(`/get/demo?moment=${moment}&apps=3&sky=night`);
  await expect(page.locator("h1")).toBeVisible();
  return wrong;
};
const framesIn = async (page: Page, ms: number) => {
  const before = await page.evaluate(() => window.drew);
  await page.waitForTimeout(ms);
  return (await page.evaluate(() => window.drew)) - before;
};

test("every state says something, fits its screen and breaks nothing", async ({ page }) => {
  const wrong = await opens(page);
  const all = await page.evaluate(() => window.moments.all);
  expect(all.length).toBeGreaterThan(20);
  for (const id of all)
    for (const [apps, width] of [
      [1, 390],
      [7, 320],
    ] as const) {
      await page.setViewportSize({ width, height: 700 });
      await page.evaluate(([id, apps]) => window.moments.plays(id as string, apps as number, "day"), [id, apps]);
      await expect(page.locator("h1"), id).not.toBeEmpty();
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
        `${id} with ${apps} is wider than its screen`,
      ).toBeLessThanOrEqual(0);
      expect(await page.locator("body").innerText(), id).not.toMatch(/undefined|NaN|\[object|null/);
    }
  expect(wrong).toEqual([]);
});

test("each app is taken by itself, one while another comes", async ({ page }) => {
  const wrong = await opens(page, "some");
  const row = (name: string) => page.locator("#shelf li", { hasText: name });
  await row("Lantern").getByRole("button", { name: /^Get/ }).click();
  await expect(row("Lantern")).toContainText("iOS asks");
  await expect(row("Fern").getByRole("button", { name: /^Get/ })).toBeVisible(); // (nothing else began)
  await row("Fern").getByRole("button", { name: /^Get/ }).click();
  await expect(row("Lantern")).toContainText("Installed");
  await expect(row("Fern")).toContainText("Installed");
  await expect(row("Harbor")).toContainText("Newest");
  expect(wrong).toEqual([]);
});

test("the train rests: nothing is drawn while nothing moves", async ({ page }) => {
  await opens(page, "home");
  await expect.poll(() => framesIn(page, 500), { timeout: 15_000 }).toBeLessThanOrEqual(1);
});

test("for whoever asked for less motion it stands still at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await opens(page, "hello");
  await page.waitForTimeout(600);
  expect(await framesIn(page, 1000)).toBeLessThanOrEqual(1);
});

test("a finger's targets are large enough, and a keyboard reaches them", async ({ page }) => {
  await opens(page, "mixed");
  // (a row's own button is laid over all of its line)
  for (const b of await page.locator("#body button:not(.row):visible, #body li:has(.row):visible").all())
    expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => document.activeElement?.tagName)).toMatch(/BUTTON|A|SELECT/);
});
