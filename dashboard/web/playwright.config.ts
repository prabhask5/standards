import { defineConfig, devices } from "@playwright/test";

// The interface against the real program, which reads a GitHub that is made up (../fakegithub).
const data = "/tmp/standards-dashboard-ui";
export default defineConfig({
  testDir: "tests",
  workers: 1, // one server, whose state the tests change
  expect: { timeout: 10_000 }, // (one of GitHub's machines is half as fast as a laptop)
  // (Without the service worker, so that a page is what the server hands out and what a test puts in its way. The tests
  // that are about it switch it on.)
  use: { baseURL: "http://localhost:8092", trace: "retain-on-failure", serviceWorkers: "block" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", testIgnore: /colour/, use: { ...devices["Pixel 7"] } },
    // (what it is mostly used with. The other tests lean on what only Chromium's tools can do.)
    { name: "iphone", testMatch: /odd|smooth|get|upright/, use: { ...devices["iPhone 15 Pro"] } },
  ],
  webServer: [
    {
      command: "go run ./fakegithub/serve",
      cwd: "..",
      env: { PORT: "8093", DASHBOARD: "http://localhost:8092" },
      port: 8093,
      timeout: 180_000,
    },
    {
      command: `rm -rf ${data} && SHELF=${data} go run ./fakegithub/serve && npm --prefix web run build && go run .`,
      cwd: "..",
      env: { PORT: "8092", DATA_DIR: data, GITHUB_API: "http://localhost:8093", GITHUB_TOKEN: "FAKE" },
      url: "http://localhost:8092/health/live",
      timeout: 180_000,
    },
  ],
});
