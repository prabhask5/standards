import { spawn } from "node:child_process";
import { expect, test } from "@playwright/test";
import { enter } from "./enter";

// The check of a live dashboard (../qa.py) against the program under test. It is let in as it always is: by the
// owner, on the page it names.
test("the check of a live dashboard finds nothing wrong with this one", async ({ page }, info) => {
  test.skip(info.project.name === "phone", "it does not look at the page");
  test.setTimeout(240_000);
  await enter(page);

  const env = { ...process.env, GITHUB_API: "http://localhost:8093", GITHUB_TOKEN: "FAKE" };
  const check = spawn("python3", ["qa.py", "http://localhost:8092"], { cwd: "..", env });
  let said = "";
  check.stdout.on("data", (x: Buffer) => (said += x.toString()));
  check.stderr.on("data", (x: Buffer) => (said += x.toString()));
  const ended = new Promise<number | null>((go) => check.on("close", go));
  await expect.poll(() => said, { timeout: 60_000 }).toContain("/pair?");
  await page.goto(/http\S+\/pair\?\S+/.exec(said)![0]);
  await expect(page.locator(".signs")).toHaveText(/shows (\S{6}):/.exec(said)![1]!);
  await page.getByRole("button", { name: "Let it in" }).click();
  await expect(page.getByRole("heading", { name: "The check of this dashboard is let in" })).toBeVisible();
  expect(await ended, said).toBe(0);
  await page.goto("/settings");
  await expect(page.getByText("Reading…")).toHaveCount(0);
  const apps = page.locator(".entry", { has: page.getByRole("button", { name: "Remove" }) });
  await expect(apps.filter({ hasText: "The check of this dashboard" })).toHaveCount(0); // it signed itself out
});
