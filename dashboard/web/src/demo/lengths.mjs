// Measures how long each step of the journeys takes, which is what the line of the demo's bar is cut by. It plays them
// on a phone's size and on a computer's, as they are meant, so it takes as long as they do: three quarters of an hour
// for all of them. Run it for a journey that has changed, against a dashboard that runs, on a computer with nothing
// else to do:
//
//   node src/demo/lengths.mjs http://localhost:8080 start morning
import { readFileSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const FILE = new URL("./lengths.json", import.meta.url);
const SIZES = { phone: { width: 402, height: 874 }, computer: { width: 1440, height: 900 } };
const [address = "http://localhost:8080", ...asked] = process.argv.slice(2);
const browser = await chromium.launch();

async function measure(size) {
  const page = await (await browser.newContext({ viewport: SIZES[size], hasTouch: size === "phone" })).newPage();
  await page.goto(`${address}/demo`);
  await page.waitForFunction(() => window.journeys);
  const all = await page.evaluate(() => window.journeys.names());
  for (const [i, id] of all.entries()) {
    if (asked.length && !asked.includes(id)) continue;
    await page.evaluate((i) => window.journeys.start(i), i);
    await page.waitForFunction((i) => window.journeys.playing?.journey !== i, i, { timeout: 0, polling: 500 });
    const { took, missed } = await page.evaluate((id) => {
      window.journeys.stop();
      return { took: window.journeys.took[id], missed: window.journeys.missed };
    }, id);
    if (missed.length) throw new Error(missed.join("\n"));
    const lengths = JSON.parse(readFileSync(FILE, "utf8")); // (the other size writes into it as well)
    lengths[size][id] = took.map((ms) => Math.round(ms / 50) * 50);
    lengths[size] = Object.fromEntries(all.filter((x) => lengths[size][x]).map((x) => [x, lengths[size][x]]));
    writeFileSync(FILE, `${JSON.stringify(lengths).replace(/("\w+":(\{|\[))/g, "\n$1")}\n`);
    console.log(`${id} on a ${size}: ${Math.round(took.reduce((a, b) => a + b, 0) / 1000)} s`);
  }
}
await Promise.all(Object.keys(SIZES).map(measure));
await browser.close();
