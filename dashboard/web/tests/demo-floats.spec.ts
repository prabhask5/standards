// The demo is the live app, and what it has of its own lies over it: the page never makes room for that, says nothing
// else because of it, and keeps the light its viewer has. (docs/one-person-apps.md, The demo)
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, type Page, test } from "@playwright/test";
import { phone, started } from "./enter";

const SRC = join(import.meta.dirname, "../src");
const sign = (page: Page) => page.getByRole("region", { name: "The demo" });
const dot = (page: Page) => page.getByRole("button", { name: "Open the demo's sign" });
const list = (page: Page) => page.getByRole("region", { name: "Journeys" });
const bar = (page: Page) => page.getByRole("region", { name: "The journey" });

test.beforeEach(({ page }) => started(page));

/** The demo is there, and its sign is folded. */
async function folded(page: Page) {
  await expect(sign(page).or(dot(page))).toBeVisible();
  if (await sign(page).isVisible()) await page.mouse.click(5, 5);
  await expect(dot(page)).toBeVisible();
}

/** An app on the Home Screen of an iPhone: no browser around it, a clock at its head and a line at its foot. (Chrome does
 *  not play the first, so the rules that are for it are put in force.) */
async function fromHome(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setSafeAreaInsetsOverride", { insets: { top: 62, bottom: 34 } });
}
const asApp = (page: Page) =>
  page.evaluate(() => {
    const each = (rules: CSSRuleList) => {
      for (const r of rules) {
        if (r instanceof CSSMediaRule && r.media.mediaText.includes("display-mode: standalone")) r.media.mediaText = "all";
        if ("cssRules" in r) each((r as CSSGroupingRule).cssRules);
      }
    };
    for (const s of document.styleSheets) each(s.cssRules);
  });
/** One address of each kind that a link of the demo leads to. */
async function every(page: Page): Promise<string[]> {
  const kind = (to: string) =>
    to
      .replace(/\d+/g, "1")
      .replace(/alex\/\w+/, "alex/x")
      .replace(/[=]\w+/g, "=");
  const left = ["/demo"];
  const had = new Set(left.map(kind));
  const all: string[] = [];
  for (let at = left.shift(); at; at = left.shift()) {
    all.push(at);
    await opened(page, at);
    const links = await page.evaluate(() =>
      [...document.querySelectorAll<HTMLAnchorElement>("#app a[href]")]
        .filter((a) => a.origin === location.origin && a.pathname.startsWith("/demo"))
        .map((a) => a.pathname + a.search),
    );
    for (const to of links) if (!had.has(kind(to))) (had.add(kind(to)), left.push(to));
  }
  return all;
}
async function opened(page: Page, at: string) {
  await page.goto(at);
  await expect(page.locator("#app main h1, #app .chooses h1").first()).toBeVisible();
  await expect(page.locator("#app .waiting, #app .asking")).toHaveCount(0);
}

test("every page of the demo is the page of the app, to the pixel", async ({ page }) => {
  test.setTimeout(300_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const all = await every(page);
  expect(all.length, "the demo has all pages").toBeGreaterThan(25);
  const shapes = () =>
    page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>("body, #app, #app *")].map((e) => {
        const [r, s] = [e.getBoundingClientRect(), getComputedStyle(e)];
        return `${e.tagName}.${e.getAttribute("class") ?? ""} ${[r.x, r.y, r.width, r.height].map((n) => n.toFixed(2))} ${s.fontSize} ${s.padding}`;
      }),
    );
  for (const home of phone(page) ? [false, true] : [false]) {
    if (home) await fromHome(page);
    for (const at of all) {
      await opened(page, at);
      if (home) await asApp(page);
      let shown: string[] = [];
      await expect(async () => {
        const now = await shapes();
        const same = JSON.stringify(now) === JSON.stringify(shown);
        shown = now;
        expect(same, "all of it has arrived").toBe(true);
      }).toPass({ intervals: [120] });
      await page.evaluate(() => {
        document.querySelectorAll(".demo-layer, .finger").forEach((e) => ((e as HTMLElement).style.display = "none"));
        for (const e of [document.documentElement, document.body])
          for (const a of [...e.attributes]) if (/demo/.test(a.name)) e.removeAttribute(a.name);
        for (const s of document.styleSheets)
          for (let i = s.cssRules.length - 1; i >= 0; i--) if (s.cssRules[i]!.cssText.includes(".demo-")) s.deleteRule(i);
      });
      expect(await shapes(), `${at}${home ? ", from the Home Screen" : ""}`).toEqual(shown);
    }
  }
});

test("what says the demo's passcode covers nothing", async ({ page }) => {
  if (phone(page)) await fromHome(page);
  for (const wide of phone(page) ? [402, 375] : [1280, 768]) {
    await page.setViewportSize({ width: wide, height: 812 });
    for (const at of ["lock", "change"]) {
      await page.goto(`/demo/settings/passcode/${at}`);
      await expect(sign(page)).toContainText("Passcode 123456");
      await expect(page.locator("#app h1").first()).toBeVisible();
      const under = await page.evaluate(() => {
        const s = document.querySelector(".demo-sign")!.getBoundingClientRect();
        const words = document.createTreeWalker(document.getElementById("app")!, NodeFilter.SHOW_TEXT);
        const out: string[] = [];
        for (let n = words.nextNode(); n; n = words.nextNode()) {
          if (!n.textContent!.trim() || !n.parentElement!.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
          const range = document.createRange();
          range.selectNodeContents(n);
          for (const r of range.getClientRects())
            if (r.width > 1 && r.right > s.left && r.left < s.right && r.bottom > s.top && r.top < s.bottom)
              out.push(
                `${n.textContent} ${[r.left, r.top, r.right, r.bottom].map(Math.round).join(" ")}, the sign ${[s.left, s.top, s.right, s.bottom].map(Math.round).join(" ")}`,
              );
        }
        return out;
      });
      expect(under, `${at}, ${wide} px`).toEqual([]);
    }
  }
});

test("nothing is under the dot, on any page", async ({ page }) => {
  test.setTimeout(300_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const wrong: string[] = [];
  for (const at of await every(page)) {
    await opened(page, at);
    const under = await page.evaluate(() => {
      const from = document.querySelector(".demo-dot")!.getBoundingClientRect().left; // (it is there while the sign is, too)
      /** How far to the right it can be seen: what scrolls in a box of its own ends there. */
      const seen = (e: Element, right: number) => {
        for (let p: Element | null = e; p && p !== document.documentElement; p = p.parentElement)
          if (getComputedStyle(p).overflowX !== "visible") right = Math.min(right, p.getBoundingClientRect().right);
        return right;
      };
      const out: string[] = [];
      const words = document.createTreeWalker(document.getElementById("app")!, NodeFilter.SHOW_TEXT);
      for (let n = words.nextNode(); n; n = words.nextNode()) {
        if (!n.textContent!.trim() || !n.parentElement!.checkVisibility({ opacityProperty: true })) continue;
        const range = document.createRange();
        range.selectNodeContents(n);
        for (const r of range.getClientRects())
          if (r.width > 1 && seen(n.parentElement!, r.right) > from + 0.5) out.push(n.textContent!.trim());
      }
      for (const e of document.querySelectorAll("#app :is(a, button, input, select, summary, [role=tab])"))
        if (e.checkVisibility() && seen(e, e.getBoundingClientRect().right) > from + 0.5 && e.getBoundingClientRect().width > 1)
          out.push(e.outerHTML.slice(0, 90));
      return [...new Set(out)];
    });
    if (under.length) wrong.push(`${at}: ${under.slice(0, 4).join(" | ")}`);
  }
  expect(wrong).toEqual([]);
});

test("the app knows nothing of the demo but where its addresses and what it keeps are", () => {
  const files = readdirSync(SRC, { recursive: true, encoding: "utf8" }).filter((f) => !f.startsWith("demo"));
  for (const f of files.filter((f) => f.endsWith(".css"))) expect(readFileSync(join(SRC, f), "utf8"), f).not.toMatch(/demo/i);
  // What is kept, where it is served, and the tab's name: none of these is on a page.
  const may = /^(mode|kept|lock|api|worker|router|opening|main|ui|pages\/gate)\.tsx?$/;
  const know = files.filter(
    (f) => /\.tsx?$/.test(f) && /import \{[^}]*\bBASE\b[^}]*\} from "\.\.?\/mode"/.test(readFileSync(join(SRC, f), "utf8")),
  );
  expect(know.filter((f) => !may.test(f))).toEqual([]);
  const shows = files.filter((f) => f.endsWith(".tsx") && /\bBASE \?|!BASE &&|BASE &&/.test(readFileSync(join(SRC, f), "utf8")));
  expect(shows, "no page has a condition on it (main.tsx: the tab's name, and what is started)").toEqual(["main.tsx"]);
});

test("the sign grows out of the dot, folds at the first tap, and that tap does what it was meant to do", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/demo");
  await expect(sign(page)).toBeVisible();
  await page.waitForTimeout(400);
  const wide = page.viewportSize()!;
  const at = (await sign(page).boundingBox())!;
  expect([Math.round(at.height), Math.round(wide.width - at.x - at.width)]).toEqual([44, 8]);
  expect(Math.abs(at.y + 22 - wide.height * 0.42)).toBeLessThan(1);
  await expect(list(page), "the demo opens as the app does").toHaveCount(0);
  // (Nothing moves while the finger is down: iOS would press nothing then.)
  await page.locator('#app a[href="/demo/pulls"]:visible').first().hover();
  await page.mouse.down();
  await page.waitForTimeout(100);
  expect(await sign(page).evaluate((e) => e.getAnimations().length)).toBe(0);
  await expect(sign(page)).toBeVisible();
  await page.mouse.up();
  await expect(page).toHaveURL(/\/demo\/pulls$/);
  await expect(sign(page)).toBeHidden();
  const tap = (await dot(page).boundingBox())!;
  const margin = phone(page) ? 16 : 24; // (as wide as the app's own margin)
  expect([Math.round(tap.width), Math.round(tap.height), Math.round(tap.x + tap.width)]).toEqual([margin, 72, wide.width]);
  const round = (await dot(page).locator("i").boundingBox())!;
  expect([Math.round(round.width), Math.round(wide.width - round.x - round.width)]).toEqual([phone(page) ? 12 : 20, 2]);
  expect(Math.abs(round.y + round.height / 2 - wide.height * 0.42)).toBeLessThan(1);
  // Every page of this tab has the dot from now on, one that is loaded anew too.
  await page.goto("/demo/settings");
  await expect(dot(page)).toBeVisible();
  await page.waitForTimeout(500);
  await expect(sign(page)).toBeHidden();
  await dot(page).click();
  await expect(sign(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(sign(page)).toBeHidden();
  await dot(page).click();
  await sign(page).getByRole("button", { name: "Fold the sign" }).click();
  await expect(sign(page)).toBeHidden();
  // In the settings it is the same row, and here it opens the sign.
  await page.locator(".settings li", { hasText: "Demo mode" }).getByRole("button", { name: "Open" }).click();
  await expect(sign(page)).toBeVisible();
  await expect(page).toHaveURL(/\/demo\/settings$/);
});

test("a letter that is typed folds the sign, and is typed", async ({ page }) => {
  await page.goto("/demo/tests");
  await expect(sign(page)).toBeVisible();
  const field = page.locator('main input[type="search"]');
  await field.focus();
  await page.keyboard.type("map");
  await expect(sign(page)).toBeHidden();
  await expect(field).toHaveValue("map");
});

test("the list covers the page, and closes to the dot", async ({ page }) => {
  await page.goto("/demo");
  await sign(page).getByRole("button", { name: "Journeys" }).click();
  await expect(list(page)).toBeVisible();
  await page.waitForTimeout(400);
  const at = (await list(page).boundingBox())!;
  expect([at.x, at.y, at.width]).toEqual([0, 0, page.viewportSize()!.width]);
  expect(at.height).toBeGreaterThanOrEqual(page.viewportSize()!.height);
  await expect(dot(page)).toBeHidden();
  await list(page).getByRole("button", { name: "Close" }).click();
  await expect(list(page)).toHaveCount(0);
  await expect(dot(page)).toBeVisible();
  await expect(sign(page)).toBeHidden();
});

test("asked for a passcode, the sign tells it at the top until it was entered", async ({ page }) => {
  await page.goto("/demo/settings/passcode/lock?after=5");
  const at = page.getByRole("group", { name: "Keypad" });
  await expect(at).toBeVisible();
  await expect(sign(page)).toContainText("Passcode 123456");
  expect((await sign(page).boundingBox())!.y).toBeLessThan(16);
  await page.mouse.click(5, page.viewportSize()!.height / 2);
  for (const digit of "123456") {
    await expect(sign(page)).toBeVisible();
    await at.getByRole("button", { name: digit, exact: true }).click();
  }
  await expect(at).toHaveCount(0);
  await expect(page.locator(".demo-sign.asks")).toHaveCount(0);
});

test("the bar folds into the same dot, with the line as a ring in it, and stays so", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/demo");
  await folded(page);
  const place = (await dot(page).locator("i").boundingBox())!;
  await dot(page).click();
  await sign(page).getByRole("button", { name: "Journeys" }).click();
  await list(page).getByRole("button", { name: "A red morning" }).click();
  await expect(bar(page)).toBeVisible();
  await bar(page).getByRole("button", { name: "Collapse" }).click();
  const drawn = () =>
    bar(page)
      .locator("rect")
      .evaluate((r) => ["x", "y", "width", "height"].map((n) => Math.round(Number(r.getAttribute(n)))));
  await expect.poll(drawn).toEqual([place.x, place.y, place.width, place.height].map(Math.round));
  const ring = await bar(page)
    .locator(".line")
    .evaluate((g) => (g as SVGGElement).getBBox().width);
  expect(ring).toBeGreaterThan(place.width / 3);
  expect(ring).toBeLessThan(place.width);
  await page.evaluate(() => window.journeys.start(2));
  await expect(bar(page).getByRole("button", { name: "Open the bar" })).toBeVisible();
  await expect.poll(drawn).toEqual([place.x, place.y, place.width, place.height].map(Math.round));
  await bar(page).getByRole("button", { name: "Open the bar" }).click();
  await expect(bar(page).getByRole("button", { name: "Collapse" })).toBeVisible();
});

test("from the Home Screen nothing lies behind the clock, or in what iOS blurs below it", async ({ page }) => {
  test.skip(!phone(page), "a computer has neither");
  await fromHome(page);
  await page.goto("/demo");
  await folded(page);
  await asApp(page);
  await page.evaluate(() => window.journeys.start(1));
  await expect(bar(page)).toBeVisible();
  expect((await bar(page).locator(".face").boundingBox())!.y).toBeGreaterThanOrEqual(62 + 34);
  await page.evaluate(() => (window.journeys as unknown as { stop: () => void }).stop());
  await dot(page).click();
  await sign(page).getByRole("button", { name: "Journeys" }).click();
  await expect.poll(async () => (await list(page).getByRole("heading").boundingBox())!.y).toBeGreaterThanOrEqual(62 + 34); // (it comes from above)
});

for (const mode of ["dark", "light"] as const)
  test(`whoever has it ${mode} sees no other frame, from the tap to the journey and through a load`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.emulateMedia({ colorScheme: mode, reducedMotion: "no-preference" });
    await page.addInitScript(() => {
      const all = ((window as unknown as { grounds: Set<string> }).grounds = new Set<string>());
      const look = () => {
        requestAnimationFrame(look);
        for (const e of [document.body, document.querySelector(".demo-card"), document.querySelector(".demo-list")])
          if (e) all.add(getComputedStyle(e).backgroundColor);
      };
      look();
    });
    const grounds = () =>
      page.evaluate(() => [...(window as unknown as { grounds: Set<string> }).grounds].filter((x) => x !== "rgba(0, 0, 0, 0)"));
    const its = mode === "dark" ? "rgb(15, 23, 24)" : "rgb(230, 235, 232)";
    await page.goto("/demo");
    await sign(page).getByRole("button", { name: "Journeys" }).click();
    await list(page).getByRole("button", { name: "The first evening" }).click();
    await expect(bar(page)).toBeVisible();
    await expect.poll(() => page.evaluate(() => window.journeys.playing?.going), { timeout: 15_000 }).toBe(false);
    await page.waitForTimeout(1500);
    expect(await grounds()).toEqual([its]);
    await page.reload();
    await expect(dot(page)).toBeVisible();
    expect(await grounds()).toEqual([its]);
    // The one journey that is about it goes to the other light, and comes back.
    await page.evaluate(() => {
      window.journeysPace(8);
      const last = window.journeys.names().length - 1;
      window.journeys.start(last, 3);
    });
    const ground = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await expect.poll(ground, { timeout: 20_000 }).not.toBe(its);
    await expect(list(page)).toBeVisible({ timeout: 60_000 });
    expect(await ground()).toBe(its);
  });

test("with less motion it is folded and open at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/demo");
  await expect(sign(page)).toBeVisible();
  await page.mouse.click(5, 5);
  expect(await page.evaluate(() => document.querySelector(".demo-sign")!.getAnimations().length)).toBe(0);
  await expect(sign(page)).toBeHidden({ timeout: 250 });
});
