import { expect, type Page, test } from "@playwright/test";
import { enter, passcode, phone, tap } from "./enter";

// The app as an impatient thumb uses it: twice, too early, on two devices, with a server that takes its time. On an
// iPhone's own engine, too (playwright.config.ts).
const wrong: string[] = [];
test.beforeEach(async ({ page }) => {
  wrong.length = 0;
  page.on("pageerror", (e) => wrong.push(e.message));
  await page.addInitScript(() => localStorage.setItem("standards-home-said", "1"));
  await enter(page);
});
test.afterEach(() => expect(wrong, "the page broke nowhere").toEqual([]));

/** Presses twice at one place, as fast as a finger can. */
async function twice(page: Page, name: string, gap: number, within = "main") {
  const it = page.locator(within).getByRole("button", { name, exact: true }).first();
  await it.evaluate((e) => e.scrollIntoView({ block: "center", behavior: "instant" }));
  await page.waitForTimeout(400); // (a sheet that rises)
  const at = (await it.boundingBox())!;
  const press = () => page.mouse.click(at.x + at.width / 2, at.y + at.height / 2);
  await press();
  await page.waitForTimeout(gap);
  await press();
}
/** What is sent, which the server takes so long to answer. */
async function slowly(page: Page, ms: number, answer?: object) {
  const sent: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const r = route.request();
    if (r.method() === "GET") return route.fallback();
    sent.push(`${r.method()} ${new URL(r.url()).pathname.slice(8)}`);
    await new Promise((d) => setTimeout(d, ms));
    await (answer ? route.fulfill({ json: answer }) : route.continue()).catch(() => undefined);
  });
  return sent;
}

test("a thumb that presses twice does a thing once, and does not lose the question", async ({ page }) => {
  await page.goto("/settings/devices");
  const sent = await slowly(page, 300, []);
  const asked = page.locator("dialog[open]");
  for (const gap of [40, 140]) {
    await twice(page, "Sign out everywhere", gap);
    await page.waitForTimeout(500);
    await expect(asked, `after ${gap} ms`).toBeVisible();
    await asked.getByRole("button", { name: "Stay" }).click();
    await expect(asked).toHaveCount(0);
  }
  expect(sent).toEqual([]);
  await page.getByRole("button", { name: "Sign out everywhere" }).click();
  await page.route("**/api/v1/devices", (r) => (r.request().method() === "DELETE" ? (sent.push("DELETE"), r.abort()) : r.fallback()));
  await twice(page, "Sign out", 40, "dialog[open]");
  await page.waitForTimeout(600);
  expect(sent, "the red button").toEqual(["DELETE"]);
});

test("Undo says that it works, and is done once", async ({ page }) => {
  await page.goto("/pulls/alex/atlas/213");
  const sent = await slowly(page, 700);
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
  await twice(page, "Undo", 60, ".foot");
  await expect(page.getByRole("button", { name: "Undoing…" })).toHaveAttribute("aria-busy", "true");
  await expect(page.getByRole("button", { name: "Close", exact: true })).toBeVisible();
  expect(sent).toEqual(["POST pulls/alex/atlas/213/close", "POST pulls/alex/atlas/213/reopen"]);
});

test("whatever takes a moment says so where it was pressed", async ({ page }) => {
  test.setTimeout(90_000);
  await slowly(page, 1500, {});
  const pages = ["/settings/merging", "/repos/alex/atlas", "/pulls/alex/atlas/212", "/settings/tokens"];
  for (const at of pages) {
    await page.goto(at);
    await expect(page.locator("main .waiting")).toHaveCount(0);
    const can = page.locator("main :is(button.button, button.setting):not(:disabled):visible");
    for (const name of new Set((await can.allInnerTexts()).map((t) => t.split("\n")[0]!))) {
      if (/^(Copy|Open|Show|Hide)/.test(name)) continue;
      await page.goto(at);
      await expect(page.locator("main .waiting")).toHaveCount(0);
      const it = can.filter({ hasText: name }).first();
      const asked = page.waitForRequest((r) => r.method() !== "GET", { timeout: 1200 }).catch(() => undefined);
      await it.click();
      const sure = page.locator("dialog[open] .sure");
      if (await sure.count()) await sure.click();
      if (!(await asked)) continue; // (it only opens something)
      await expect(page.locator('main [aria-busy="true"]').first(), `${at}: ${name}`).toBeInViewport({ timeout: 700 });
    }
  }
});

test("a switch turns at the press, and turns back where the server says no", async ({ page }) => {
  await page.goto("/settings/merging");
  await page.route("**/api/v1/settings", async (route) => {
    if (route.request().method() === "GET") return route.fallback();
    await new Promise((d) => setTimeout(d, 600));
    await route.fulfill({ status: 409, json: { error: { code: "no", message: "Not now." } } });
  });
  const it = page.getByRole("switch", { name: /Patch updates/ });
  const was = await it.getAttribute("aria-checked");
  await it.click();
  await expect(it).not.toHaveAttribute("aria-checked", was!, { timeout: 300 });
  await expect(it).toHaveAttribute("aria-busy", "true");
  await expect(page.getByRole("status").getByText("Not now.")).toBeVisible();
  await expect(it).toHaveAttribute("aria-checked", was!);
});

test("what one device saves leaves alone what another has changed", async ({ page, browser }) => {
  await page.goto("/settings/notifications");
  const minutes = page.getByLabel(/^Minutes a collected one/);
  await minutes.fill("21");
  const other = await browser.newPage();
  await enter(other);
  await other.goto("/settings/merging");
  const it = other.getByRole("switch", { name: /Patch updates/ });
  const was = await it.getAttribute("aria-checked");
  await it.click();
  await expect(it).not.toHaveAttribute("aria-busy", "true");
  const now = await it.getAttribute("aria-checked");
  expect(now).not.toBe(was);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("status").getByText("Saved.")).toBeVisible();
  await other.reload();
  await expect(it).toHaveAttribute("aria-checked", now!);
  await it.click(); // (as it was)
  await expect(it).toHaveAttribute("aria-checked", was!);
  await other.close();
});

test("a message lies behind More, and never over a place in it", async ({ page }) => {
  test.skip(!phone(page), "a computer has them all at the side");
  await page.goto("/tests");
  await page.evaluate(() => window.dispatchEvent(new Event("offline"))); // (nothing is said of that alone)
  await page.goto("/pulls/alex/atlas/212");
  await page.route("**/rerun", (r) => r.fulfill({ status: 409, json: { error: { code: "no", message: "Not now." } } }));
  await page.getByRole("button", { name: "Run failed jobs again" }).click();
  await expect(page.locator(".toast")).toBeVisible();
  await page.getByRole("button", { name: "More" }).click();
  await page.waitForTimeout(500);
  const covered = await page.locator("#more a").evaluateAll((all) =>
    all
      .filter((a) => {
        const r = a.getBoundingClientRect();
        return !a.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
      })
      .map((a) => a.textContent),
  );
  expect(covered).toEqual([]);
});

test("a server that never answers is told of, and is not waited for for ever", async ({ page }) => {
  await page.addInitScript(() => {
    const soon = AbortSignal.timeout.bind(AbortSignal);
    AbortSignal.timeout = (ms) => soon(ms / 50);
  });
  await page.route("**/api/v1/pulls/alex/atlas/213/close", () => undefined);
  await page.goto("/pulls/alex/atlas/213");
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByText("It may be done all the same. Look before you try again.")).toBeVisible();
  await page.route("**/api/v1/runs?*", () => undefined);
  await page.goto("/runs");
  await expect(page.locator("main").getByText("Your server isn’t answering.")).toBeVisible();
});

test("an iPhone does not zoom into what one types in, and a broken address is a page", async ({ page }) => {
  for (const at of ["/machines/new", "/settings/machines/freestyle", "/settings/tokens", "/tests"]) {
    await page.goto(at);
    await expect(page.locator("main .waiting")).toHaveCount(0);
    const small = await page
      .locator("main :is(input:not([type=checkbox], [type=radio]), select, textarea)")
      .evaluateAll((all) => all.filter((e) => parseFloat(getComputedStyle(e).fontSize) < 16).map((e) => e.outerHTML.slice(0, 80)));
    expect(small, at).toEqual([]);
  }
  await page.goto("/pulls/alex/atlas/99999");
  await expect(page.locator("main").getByText("This pull request is not here")).toBeVisible();
  // (a server refuses such an address, but the app is on the device)
  await page.evaluate(() => {
    history.pushState(null, "", "/repos/alex/%E0%A4%A");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(page.locator("main h1")).toBeVisible();
});

test("a passcode of one digit six times goes as fast as somebody likes", async ({ page }) => {
  await page.goto("/settings/passcode/lock");
  const checked = page.waitForRequest("**/passcode/check");
  await tap(page, "111111");
  expect((await checked).postDataJSON()).toEqual({ passcode: "111111" });
  await expect(page.getByText("Not that one.")).toBeVisible();
  await tap(page, passcode);
  await expect(page.getByRole("status").getByText("The lock is on.")).toBeVisible();
});

test("a word beside a choice chooses it, and one press is enough", async ({ page }) => {
  await page.goto("/machines/new");
  for (const name of ["Mac", "Linux", "Mac"]) {
    await page.locator(".pick").getByText(name, { exact: true }).click();
    await expect(page.locator(".pick label:has(input:checked)")).toHaveText(name);
    await page.waitForTimeout(400); // (nobody is faster)
  }
  const tells = page.getByLabel("Notify me when it ends");
  const was = await tells.isChecked();
  await page.getByText("Notify me when it ends").click();
  expect(await tells.isChecked()).toBe(!was);
});
