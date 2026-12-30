// Makes every file of the app's icon from its two drawings, icon-day.svg and icon-night.svg: `node icon/make.mjs`.
// They go to public/icons/. A drawing that changes gives its files other names (NAMES), because a browser, a phone and
// whatever stands in front of the dashboard keep a file by its address.
import { readFileSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const here = (name) => new URL(name, import.meta.url);
const drawing = { day: readFileSync(here("icon-day.svg"), "utf8"), night: readFileSync(here("icon-night.svg"), "utf8") };
/** On black: how wide the file is, and how much of that the drawing's square takes. */
const NAMES = { "home-180.png": [180, 0.84], "any-192.png": [192, 0.84], "any-512.png": [512, 0.84], "maskable-512.png": [512, 0.66] };
const src = (svg) => `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`;

const browser = await chromium.launch();
const page = await browser.newPage();
for (const [name, [wide, part]] of Object.entries(NAMES)) {
  await page.setViewportSize({ width: wide, height: wide });
  await page.setContent(
    `<body style="margin:0;background:#000;height:100vh;display:grid;place-items:center"><img src="${src(drawing.night)}" style="width:${part * 100}%">`,
  );
  await page.locator("img").evaluate((i) => i.decode());
  writeFileSync(here(`../public/icons/${name}`), await page.screenshot());
}
// The tab's: transparent, and as large as a tab lets it be.
for (const [when, svg] of Object.entries(drawing)) {
  const [left, top, right, bottom] = await page.evaluate(async (from) => {
    const i = new Image();
    i.src = from;
    await i.decode();
    const c = Object.assign(document.createElement("canvas"), { width: 1024, height: 1024 });
    const x = c.getContext("2d");
    x.drawImage(i, 0, 0, 1024, 1024);
    const all = x.getImageData(0, 0, 1024, 1024).data;
    const box = [1024, 1024, 0, 0];
    for (let n = 3; n < all.length; n += 4) {
      if (all[n] < 8) continue;
      const a = ((n - 3) / 4) % 1024;
      const b = Math.floor((n - 3) / 4 / 1024);
      box[0] = Math.min(box[0], a);
      box[1] = Math.min(box[1], b);
      box[2] = Math.max(box[2], a + 1);
      box[3] = Math.max(box[3], b + 1);
    }
    return box.map((v) => v / 2);
  }, src(svg));
  const side = Math.max(right - left, bottom - top) / 0.92; // (4% of room on each side)
  const at = [(left + right - side) / 2, (top + bottom - side) / 2, side, side].map((v) => Math.round(v * 10) / 10);
  writeFileSync(here(`../public/icons/tab-${when}.svg`), svg.replace('viewBox="0 0 512 512"', `viewBox="${at.join(" ")}"`));
}
await browser.close();
