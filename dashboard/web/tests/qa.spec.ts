import { spawn } from "node:child_process";
import { expect, test } from "@playwright/test";
import { enter } from "./enter";

// The check of a live dashboard (../qa.py) against the program under test. It comes in with a token,
// as an app does.
test("the check of a live dashboard finds nothing wrong with this one", async ({ page }, info) => {
  test.skip(info.project.name === "phone", "it does not look at the page");
  test.setTimeout(240_000);
  await enter(page);

  const made = await page.request.post("/api/v1/tokens", {
    data: { name: "The check of this dashboard" },
    headers: { Origin: "http://localhost:8092" },
  });
  const { token } = await made.json();
  const env = { ...process.env, GITHUB_API: "http://localhost:8093", GITHUB_TOKEN: "FAKE", STANDARDS_TOKEN: token };
  const check = spawn("python3", ["qa.py", "http://localhost:8092"], { cwd: "..", env });
  let said = "";
  check.stdout.on("data", (x: Buffer) => (said += x.toString()));
  check.stderr.on("data", (x: Buffer) => (said += x.toString()));
  expect(await new Promise<number | null>((go) => check.on("close", go)), said).toBe(0);
  expect(said).not.toContain(token);
});
