// What the demo's guide does for a person. That every journey goes to its end, and what they show: journeys.spec.ts.
import { expect, type Page, test } from "@playwright/test";

const phone = (page: Page) => (page.viewportSize()?.width ?? 0) < 700;
let wrong: string[] = [];
let outside: string[] = [];
test.beforeEach(({ page }) => {
  wrong = [];
  outside = [];
  page.on("pageerror", (e) => wrong.push(String(e)));
  page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  // Everything it needs is under /demo: the rest may be behind a sign-in.
  page.on("request", (r) => {
    const at = new URL(r.url());
    if (at.protocol.startsWith("http") && !/^\/demo(\/|$)/.test(at.pathname)) outside.push(r.url());
  });
});
test.afterEach(() => expect({ wrong, outside }).toEqual({ wrong: [], outside: [] }));

const next = (page: Page) => page.locator(".guide .next");
const says = (page: Page) => page.locator(".says-now");
const at = async (page: Page, step: number) => {
  await expect(page.locator(".guide .num")).toHaveText(new RegExp(`^${step} of `), { timeout: 30_000 });
  await expect(next(page)).toBeEnabled({ timeout: 30_000 });
};
/** The demo is turned on where the address says; at the start it shows its journeys. */
async function open(page: Page, to = "/demo") {
  await page.goto(to);
  await page.getByRole("button", { name: "Open the demo" }).click();
  await expect(page.locator(".walks").or(page.locator(".guide")).first()).toBeAttached();
  await expect(page.locator("main h1")).not.toHaveCount(0);
}
/** To a step of a journey, by its list. */
async function walk(page: Page, name: string, step = 1) {
  if ((await page.locator(".walks").count()) === 0) await page.locator(".guide .which, .guide.free .next").click();
  const card = page.locator(".walks > div > ol > li").filter({ has: page.getByRole("heading", { name, exact: true }) });
  if ((await card.locator(".steps").count()) === 0) await card.locator(".steps-of").click();
  await card
    .locator(".steps button")
    .nth(step - 1)
    .click();
  await at(page, step);
}

test("the demo is a mode: while it is on every page opens in it, and Exit ends it", async ({ page }) => {
  await open(page, "/demo/runs");
  await expect(page.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
  await expect(page).toHaveURL(/\/demo\/runs$/);
  await page.locator(".entry a.title").first().click();
  await expect(page).toHaveURL(/\/demo\/runs\/alex\/\w+\/\d+$/);
  await page.goto("/pulls?show=past");
  await expect(page).toHaveURL(/\/demo\/pulls\?show=past$/);
  await expect(page.getByRole("tab", { name: "Merged and closed", selected: true })).toBeVisible();
  outside = []; // (the address that was typed)
  await page.getByRole("button", { name: "Exit" }).click();
  await expect(page.getByRole("group", { name: "Keypad" }).or(page.getByLabel("Setup key"))).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/");
  outside = [];
});

test("nothing moves on by itself, and Next does what is marked", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Begin" }).nth(1).click();
  await at(page, 1);
  await expect(page.locator("main .waiting")).toBeVisible();
  await page.waitForTimeout(3000);
  await at(page, 1);
  await expect(page.locator("main .waiting"), "what waits goes on waiting").toBeVisible();
  await next(page).click();
  await at(page, 2);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("3 things need you");
  // A page that gets longer or shorter scrolls by itself: that is nobody's scrolling.
  await page.evaluate(() => scrollTo(0, 400));
  await page.waitForTimeout(800);
  await at(page, 2);
});

test("a person's own taps, words and scrolling go on just as Next does", async ({ page }) => {
  await open(page);
  await walk(page, "A red morning", 3);
  await page
    .getByRole("link", { name: "See what failed" })
    .or(page.getByRole("button", { name: "See what failed" }))
    .click();
  await at(page, 4);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Drafts are kept offline");
  await walk(page, "Tests and numbers", 5);
  await expect(page.getByLabel("Find a test")).toHaveValue("zebra");
  await page.getByLabel("Find a test").fill("keeps_the");
  await at(page, 6);
  await walk(page, "Tests and numbers", 2);
  await page.getByLabel("Order").focus();
  await page.keyboard.press("S"); // (Playwright's own choosing is no person's)
  await at(page, 3);
  if (phone(page)) return; // (Playwright's phone has no finger that scrolls)
  await walk(page, "A red morning", 2);
  await page.mouse.move(600, 300);
  await expect(async () => {
    await page.mouse.wheel(0, 120);
    await expect(page.locator(".guide .num")).toHaveText(/^3 of/, { timeout: 400 });
  }).toPass({ timeout: 20_000 });
});

test("one can go back, see a step again, go to any, and come back after a reload", async ({ page }) => {
  await open(page);
  await walk(page, "From red to main", 6);
  const said = await says(page).innerText();
  await page.getByRole("button", { name: "Show it again" }).click();
  await expect(says(page)).toHaveText(said);
  await at(page, 6);
  await page.getByRole("button", { name: "The step before" }).click();
  await at(page, 5);
  await expect(page.locator("main .waiting"), "the page is as it was then").toBeVisible();
  await next(page).click();
  await at(page, 6);
  await page.reload();
  await at(page, 6);
  await expect(says(page)).toHaveText(said);
  // Whoever went elsewhere is brought back by Next.
  await page.goto("/demo/settings");
  await at(page, 6);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Import rows on every core");
});

test("the journeys are remembered, and the next one is offered", async ({ page }) => {
  test.setTimeout(90_000);
  await open(page);
  await walk(page, "Release day", 24);
  await expect(next(page)).toHaveText("Done");
  await next(page).click();
  const card = page.locator(".walks > div > ol > li").nth(5);
  await expect(card.getByRole("button", { name: "Walk it again" })).toBeVisible();
  await expect(card.locator(".lamp-of")).toHaveClass(/done/);
  await expect(page.locator(".walks .button.main")).toHaveCount(1);
  await page.getByRole("button", { name: "Look around freely" }).click();
  await expect(page.locator(".walks")).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("3 things need you");
  await expect(page.locator(".guide")).toContainText("made-up data");
});

test("pictures in a comment have the size they were given, and the page does not scroll sideways", async ({ page }) => {
  await open(page);
  await walk(page, "What stands in the way", 24);
  const shot = (name: string) => page.getByRole("img", { name });
  await expect(shot("import phone-day-webkit")).toHaveCSS("width", "120px");
  await expect(shot("import computer-night-webkit")).toHaveCSS("width", "250px");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  // The last one can be reached: the table is no wider than the page, and scrolls.
  const last = shot("import computer-night-webkit");
  await last.evaluate((e) => e.scrollIntoView({ block: "center", inline: "end" }));
  await expect(last).toBeInViewport({ ratio: 0.9 });
});

test("looking around freely, a merge has a run that goes by and ends", async ({ page }) => {
  test.setTimeout(90_000);
  await open(page, "/demo/runs"); // (at the start the journeys are open)
  await page.getByRole("link", { name: /^Home/ }).click();
  await page.locator(".entry", { hasText: "Retries wait longer each time" }).getByRole("button", { name: "Merge" }).click();
  await expect(page.getByText("Merged harbor #41.")).toBeVisible();
  const running = page.locator("section", { has: page.getByRole("heading", { name: "Running now" }) });
  await running.getByRole("link", { name: "Retries wait longer" }).click();
  await expect(page.locator(".state", { hasText: "Running" }).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/tests? so far/).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".deck .state", { hasText: "Passed" })).toBeVisible({ timeout: 45_000 });
});

test("colours and motion are as they are chosen, whatever the device says", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
  await open(page);
  const ground = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const light = await ground();
  await page.getByLabel("Colours").selectOption("dark");
  expect(await ground()).not.toBe(light);
  await page.getByLabel("Colours").selectOption("light");
  expect(await ground()).toBe(light);
  await page.getByLabel("Motion").selectOption("less");
  expect(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches)).toBe(true);
  await page.getByLabel("Colours").selectOption("");
  await page.emulateMedia({ colorScheme: "dark" });
  expect(await ground()).not.toBe(light);
});

test("the pushes are shown as they look, and links do not leave the demo", async ({ page }) => {
  await open(page);
  const step = (await page.locator(".walks > div > ol > li").first().locator(".steps-of").innerText()).match(/\d+/)![0];
  await walk(page, "The first evening", Number(step) - 5);
  const pushes = page.getByRole("region", { name: "On your phone" }).locator("li");
  await expect(pushes).toHaveCount(15);
  await expect(pushes.first()).toContainText("✅ harbor #41 is ready");
  await expect(pushes.nth(1)).toContainText("❌ atlas: main is red");
  await page.getByRole("button", { name: "The first evening" }).click();
  await page.getByRole("button", { name: "Look around freely" }).click();
  await page.goto("/demo/pulls/alex/atlas/212");
  await page.locator(".prose").first().getByRole("link", { name: "#210", exact: true }).click();
  await expect(page).toHaveURL(/\/demo\/pulls\/alex\/atlas\/210$/);
  await page.goBack();
  await page.getByRole("link", { name: "atlas #212" }).click();
  await expect(page.getByText("The demo stays here. This opens github.com.")).toBeVisible();
  await expect(page).toHaveURL(/\/demo\/pulls\/alex\/atlas\/212$/);
});
