import { readFileSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";

const passcode = "lantern-oak";

/** Signs in, or on the first visit of all sets the passcode with the key the server wrote down. */
async function enter(page: Page) {
  await page.goto("/");
  const key = page.getByLabel("Setup key");
  await expect(page.locator("form")).toBeVisible();
  if (await key.count()) {
    await key.fill(JSON.parse(readFileSync("/tmp/standards-dashboard-ui/settings.json", "utf8")).setup_key);
    await page.getByLabel("A passcode for signing in").fill(passcode);
    await page.getByRole("button", { name: "Set passcode" }).click();
  } else {
    await page.getByLabel("Passcode").fill(passcode);
    await page.getByRole("button", { name: "Sign in" }).click();
  }
  await expect(page.getByRole("navigation")).toBeVisible();
  await expect(page.getByRole("link", { name: "atlas", exact: true })).toBeVisible();
}

let wrong: string[] = [];
test.beforeEach(async ({ page }) => {
  wrong = [];
  page.on("pageerror", (e) => wrong.push(e.message));
  page.on("console", (m) => m.type() === "error" && !m.text().includes("status of 4") && wrong.push(m.text()));
  await enter(page);
});
test.afterEach(() => expect(wrong, "the page wrote no errors").toEqual([]));

test("every page opens, fits the screen, and has one heading", async ({ page }) => {
  for (const name of ["Pull requests", "Runs", "Tests", "Metrics", "Repos", "Standards", "Settings", "Home"]) {
    await page.getByRole("navigation").getByRole("link", { name }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expect(page.getByText("Reading…")).toHaveCount(0);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      `${name} is not wider than the screen`,
    ).toBeLessThanOrEqual(0);
  }
});

test("a failure is shown with where it is and how to run it", async ({ page }) => {
  await page.goto("/pulls/alex/atlas/212");
  await expect(page.getByText("The order matters to the export.")).toBeVisible();
  await page.getByRole("tab", { name: "CI, 1 failed" }).click();
  const failure = page.getByRole("article").filter({ hasText: "import::keeps_the_order" }).first();
  await expect(failure).toContainText("tests/import.rs:58");
  await expect(failure).toContainText("standards run unit 'import::keeps_the_order'");
  await page.getByRole("tab", { name: "2 changed files" }).click();
  await expect(page.locator(".diff .add").first()).toContainText("let mut out: Vec<Row> = rows");
  await expect(page.getByRole("button", { name: "Merge", exact: true })).toHaveCount(0);
});

test("a test is quarantined after a question", async ({ page }) => {
  await page.goto(`/tests/alex/atlas?test=${encodeURIComponent("unit::import::keeps_the_order")}`);
  await page.getByRole("button", { name: "Quarantine" }).click();
  await expect(page.getByRole("dialog")).toContainText("still runs");
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.getByRole("button", { name: "Quarantine" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Quarantine" }).click();
  await expect(page.getByRole("status")).toContainText("Quarantined");
});

test("settings are kept", async ({ page }) => {
  await page.goto("/settings");
  await page.getByLabel("The ntfy topic's address").fill("https://ntfy.example.com/topic");
  await page.getByLabel("Hold pushes at night").check();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("status")).toContainText("Saved.");
  await page.reload();
  await expect(page.getByLabel("The ntfy topic's address")).toHaveValue("https://ntfy.example.com/topic");
  await expect(page.getByLabel("Hold pushes at night")).toBeChecked();
});

test("what is ready is merged from the first page, and is gone from it", async ({ page }, info) => {
  test.skip(info.project.name === "phone", "there is one such pull request, and the desktop merged it");
  const row = page.getByRole("listitem").filter({ hasText: "Retries wait longer each time" });
  await row.getByRole("button", { name: "Merge" }).click();
  await expect(page.getByRole("status")).toContainText("Merged harbor #41.");
  await expect(row).toHaveCount(0);
});

test("a wrong passcode says so, and signing out ends it", async ({ page }) => {
  await page.goto("/settings");
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Passcode").fill("not-it");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("not the passcode");
  await page.goto("/runs");
  await expect(page.getByLabel("Passcode")).toBeVisible();
});
