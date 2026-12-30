// How the app opens, and the two pages one comes to by mistake.
import { expect, type Page, test } from "@playwright/test";
import { enter } from "./enter";

const film = (page: Page) => page.locator("canvas.opening");
test("the app opens with its own film, with the page behind it, and goes by itself", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  // (watched in the page itself: a machine that is busy may bring the test here when the film is over)
  await page.addInitScript(() => {
    const look = () => {
      const c = document.querySelector<HTMLCanvasElement>("canvas.opening");
      const x = c?.checkVisibility() ? [...c.getContext("2d")!.getImageData(c.width / 2, c.height / 3, 1, 1).data] : undefined;
      if (x?.[3]) window.name = x.join();
      else requestAnimationFrame(look);
    };
    look();
  });
  const began = Date.now();
  await page.goto("/");
  await expect(page.getByRole("group", { name: "Keypad" }).or(page.getByLabel("Setup key")), "it waits for nothing").toBeAttached();
  await expect(film(page)).toHaveCount(0, { timeout: 8000 });
  expect(Date.now() - began).toBeGreaterThan(2400);
  expect(await page.evaluate(() => window.name), "it was there, in its own colour").toBe("20,58,52,255");
  await page.reload();
  await page.waitForTimeout(300);
  await expect(film(page), "not when a tab is loaded again").toHaveCount(0);
});

test("it goes on when an iPhone gives the app its height a moment late", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/", { waitUntil: "commit" });
  await expect(film(page)).toBeVisible();
  const { width, height } = page.viewportSize()!;
  await page.setViewportSize({ width, height: height - 40 });
  await expect.poll(() => film(page).evaluate((e) => Math.round(e.getBoundingClientRect().height))).toBe(height - 40);
});

test("a tap or a key skips it, and presses nothing behind it", async ({ page, context }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/", { waitUntil: "commit" });
  await expect(film(page)).toBeVisible();
  await film(page).click({ position: { x: 200, y: 500 } });
  await expect(film(page)).toHaveCount(0);
  const other = await context.newPage();
  await other.emulateMedia({ reducedMotion: "no-preference" });
  await other.goto("/", { waitUntil: "commit" });
  await expect(film(other)).toBeVisible();
  await other.keyboard.press("Enter");
  await expect(film(other)).toHaveCount(0);
});

test("there is none with less motion, and none for a link to a page", async ({ page, context }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.waitForTimeout(200);
  await expect(film(page)).toHaveCount(0);
  const other = await context.newPage();
  await other.emulateMedia({ reducedMotion: "no-preference" });
  await other.goto("/runs");
  await other.waitForTimeout(200);
  await expect(film(other)).toHaveCount(0);
});

test("a wrong address has the end of the line, and leads to the start", async ({ page }) => {
  await enter(page);
  const pictures = page.waitForResponse(/assets\/pictures-.*\.js/);
  await page.goto("/nothing-here");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("There is nothing here");
  await pictures; // (nobody else has to fetch them)
  await expect(page.locator(".moment .hops")).toBeVisible();
  await page.getByRole("link", { name: "Go to the start" }).click();
  await expect(page).toHaveURL(/:8092\/$/);
});

test("a page that breaks takes only itself with it, and can be tried again", async ({ page }) => {
  await enter(page);
  await page.route("**/api/v1/pulls", (r) => r.fulfill({ json: { odd: true } }));
  const places = page.getByRole("navigation", { name: "Places" });
  await places.getByRole("link", { name: /^Pull requests/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("The line is blocked");
  await expect(page.locator(".moment .brakes")).toBeVisible();
  await places.getByRole("link", { name: /^Runs/ }).click();
  await expect(page.locator(".entry").first()).toBeVisible();
  await places.getByRole("link", { name: /^Pull requests/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("The line is blocked");
  await page.unroute("**/api/v1/pulls");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".entry").first()).toBeVisible();
});

test("a tab shows the mark alone, by day and by night", async ({ page }) => {
  await page.goto("/demo");
  const icons = page.locator('link[rel="icon"]');
  await expect(icons).toHaveCount(2);
  for (const link of await icons.all()) {
    const corners = await link.evaluate(async (l: HTMLLinkElement) => {
      const i = new Image();
      i.src = l.href;
      await i.decode();
      const c = Object.assign(document.createElement("canvas"), { width: 64, height: 64 });
      const x = c.getContext("2d")!;
      x.drawImage(i, 0, 0, 64, 64);
      const at = (a: number, b: number) => x.getImageData(a, b, 1, 1).data[3]!;
      return { corners: [at(0, 0), at(63, 0), at(0, 63), at(63, 63)], mark: at(20, 40) };
    });
    expect(corners).toEqual({ corners: [0, 0, 0, 0], mark: 255 });
  }
});
