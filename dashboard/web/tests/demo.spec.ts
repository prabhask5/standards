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

async function open(page: Page, at = "/demo") {
  await page.goto(at);
  await page.getByRole("button", { name: "Open the demo" }).click();
  await expect(page.getByText("made-up data").or(page.locator(".demo-word"))).not.toHaveCount(0);
}
const show = async (page: Page, name: string, group?: string) => {
  await page.locator('.demo-bar button[aria-expanded="false"]').click();
  const list = page.getByRole("complementary", { name: "What there is to see" });
  const among = group ? list.locator("section", { has: page.getByRole("heading", { name: group, exact: true }) }) : list;
  await among.locator("li button", { hasText: name }).first().click();
};

test("the demo is a mode: while it is on every page opens in it, and Exit ends it", async ({ page }) => {
  await open(page, "/demo/runs");
  await expect(page.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
  await expect(page).toHaveURL(/\/demo\/runs$/);
  await page.locator(".entry a").first().click();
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

test("pictures in a comment have the size they were given, and the page does not scroll sideways", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Show…" }).click();
  await page.locator(".demo-list li button", { hasText: "The pictures an agent took" }).first().click();
  const shot = (name: string) => page.getByRole("img", { name });
  await expect(shot("import phone-day-webkit")).toHaveCSS("width", "120px");
  await expect(shot("import computer-night-webkit")).toHaveCSS("width", "250px");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  // The last one can be reached: the table is no wider than the page, and scrolls.
  const last = shot("import computer-night-webkit");
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport({ ratio: 0.9 });
});

test("every step can be shown, fits the screen and makes no error", async ({ page }) => {
  test.setTimeout(400_000);
  await open(page);
  await page.getByRole("button", { name: "Show…" }).click();
  const steps = page.locator(".demo-list li button");
  const count = await steps.count();
  expect(count).toBeGreaterThan(130);
  await steps.first().click();
  for (let i = 1; i <= count; i++) {
    const name = page.locator(".demo-name");
    await expect(name).toContainText(`${i}/${count}`);
    await expect(page.locator("main")).toHaveCount(1);
    // Something is there: words, or what stands for them.
    await expect.poll(() => page.locator("main h1, main .note, main .waiting, main .under-way, main .empty").count()).toBeGreaterThan(0);
    await page.waitForTimeout(150);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(wide, await name.innerText()).toBeLessThanOrEqual(0);
    expect(wrong, await name.innerText()).toEqual([]);
    const exit = await page.getByRole("button", { name: "Exit", includeHidden: true }).boundingBox();
    expect(exit!.x + exit!.width, await name.innerText()).toBeLessThanOrEqual(page.viewportSize()!.width);
    if (i < count)
      await page.evaluate(() => {
        document.querySelectorAll("dialog[open]").forEach((d) => (d as HTMLDialogElement).close());
        document.querySelector<HTMLElement>('.demo [aria-label="The next one"]')!.click();
      });
  }
});

test("what waits arrives when it is let go", async ({ page }) => {
  await open(page);
  await show(page, "The page starts");
  await expect(page.locator(".under-way")).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.locator(".under-way")).toBeVisible();
  await page.getByRole("button", { name: "Let it arrive" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("need you");
  await show(page, "Sign in");
  const pad = page.getByRole("group", { name: "Keypad" });
  const tap = async (code: string) => {
    for (const digit of code) await pad.getByRole("button", { name: digit, exact: true }).click();
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
  };
  await tap("999999");
  await expect(page.getByRole("alert")).toContainText("not the passcode");
  await tap("123456");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("need you");
});

test("a merge in the demo has a run that goes by and ends", async ({ page }) => {
  test.setTimeout(90_000);
  await open(page);
  const ready = page.locator(".entry", { hasText: "Retries wait longer each time" }).getByRole("button", { name: "Merge" });
  await ready.click();
  await expect(page.getByText("Merged harbor #41.")).toBeVisible();
  const run = page
    .locator("section", { has: page.getByRole("heading", { name: "Running now" }) })
    .getByRole("link", { name: "Retries wait longer" });
  await run.click();
  await expect(page.locator(".state", { hasText: "Running" }).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/tests? so far/).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".deck .state", { hasText: "Passed" })).toBeVisible({ timeout: 45_000 });
});

test("merge anyway is a switch, and what it changes is seen repository by repository", async ({ page }) => {
  test.setTimeout(60_000);
  await open(page, "/demo/settings");
  const box = page.locator("section", { has: page.getByRole("heading", { name: "Merge anyway", exact: true }) });
  await expect(box.locator(".state")).toHaveText("On");
  await box.getByRole("button", { name: "Turn off" }).click(); // it only takes something away: nothing is asked
  await expect(box.locator(".state")).toHaveText(/Being turned off: 0 of \d repositories/);
  await expect(page.locator(".entry", { hasText: "Turn off" })).toContainText("Merge anyway");
  await expect(box.locator(".state")).toHaveText(/Being turned off: 1 of \d repositories/);
  await expect(box.locator(".state")).toHaveText("Off", { timeout: 20_000 });
  await box.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByRole("dialog")).toContainText("before its checks are green");
  await page.getByRole("dialog").getByRole("button", { name: "Turn on" }).click();
  await expect(box.locator(".state")).toHaveText("On", { timeout: 20_000 });

  await show(page, "Held up, and Merge anyway is off");
  await expect(page.locator("main").getByRole("button", { name: "Merge anyway" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Merge anyway is off" })).toHaveAttribute("href", /\/settings$/);
  await show(page, "Held up by standards", "Pull requests, however they stand");
  await expect(page.locator("main").getByRole("button", { name: "Merge anyway" })).toBeEnabled();
});

test("colours and motion are as they are chosen, whatever the device says", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
  await open(page);
  const ground = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const light = await ground();
  await page.getByRole("button", { name: "Show…" }).click();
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

test("a pull request is tried on an iPhone, from the press to the button", async ({ page }) => {
  await open(page, "/demo/pulls/alex/harbor/41");
  await page.getByRole("tab", { name: "iPhone" }).click();
  await expect(page.getByRole("img", { name: "A delivery that waits, now" })).toBeVisible();
  await page.getByRole("button", { name: "Try it" }).click();
  await expect(page.getByText("Waiting for a Mac")).toBeVisible();
  await expect(page.getByText(/^Step \d+ of 26$/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Install preview" })).toBeVisible({ timeout: 15_000 });
});

test("an earlier version of an app comes out again, and the newest is withdrawn", async ({ page }) => {
  await open(page, "/demo/repos/alex/lantern");
  const app = page.locator(".row", { hasText: "iPhone app" });
  await app.getByRole("button", { name: "Go back" }).click();
  const asks = page.getByRole("dialog");
  await asks.getByLabel("To which version").selectOption("1.3.0");
  await expect(asks).toContainText("comes out as 1.5.1");
  await asks.getByRole("button", { name: "Go back" }).click();
  await expect(page.getByText("1.5.1 is being signed")).toBeVisible();
  await expect(app).toContainText("iPhone app 1.5.1", { timeout: 15_000 });
  await app.getByRole("button", { name: "Go back" }).click();
  await asks.getByLabel("To which version").selectOption("none");
  await asks.getByRole("button", { name: "Withdraw" }).click();
  await expect(app).toContainText("iPhone app 1.5.0", { timeout: 10_000 });
});

test("the pushes are shown as they look, and links do not leave the demo", async ({ page }) => {
  await open(page);
  await show(page, "How each push looks");
  const pushes = page.locator("dialog.pushes li");
  await expect(pushes).toHaveCount(14);
  await expect(pushes.first()).toContainText("✅ harbor #41 is ready");
  await expect(pushes.nth(1)).toContainText("❌ atlas: main is red");
  await page.getByRole("button", { name: "Close" }).click();
  await page.goto("/demo/pulls/alex/atlas/212");
  await page.locator(".prose").first().getByRole("link", { name: "#210", exact: true }).click();
  await expect(page).toHaveURL(/\/demo\/pulls\/alex\/atlas\/210$/);
  await page.goBack();
  await page.getByRole("link", { name: "atlas #212" }).click();
  await expect(page.getByText("The demo stays here. This opens github.com.")).toBeVisible();
  if (phone(page)) return;
  await expect(page).toHaveURL(/\/demo\/pulls\/alex\/atlas\/212$/);
});
