import { expect, type Page, test } from "@playwright/test";
import { enter } from "./enter";

// No moment of a page is empty while something of it is read, and nothing that is there already blinks: every frame is
// looked at, with answers that take as long as they do on a phone.

declare global {
  interface Window {
    film: { at: number; there: number; title: number; words: string; top: number; tabs: number }[];
  }
}

/** From now on, for every frame: how much is to be seen of the part `within`, and how and where the page's title is. */
const films = (page: Page, within: string) =>
  page.evaluate((within) => {
    const opacity = (el: Element | null) => {
      let o = 1;
      for (; el; el = el.parentElement) o *= Number(getComputedStyle(el).opacity);
      return o;
    };
    const began = performance.now();
    const film: Window["film"] = (window.film = []);
    const from = () => (within ? (document.querySelector(within)?.getBoundingClientRect().bottom ?? 0) : 0);
    const look = () => {
      if (window.film !== film) return;
      const low = from();
      let there = 0;
      for (const el of document.querySelectorAll(":is(main, .melts) :is(.bone, .state, p, h1, h2, code, pre, .title)")) {
        const { top, bottom, width } = el.getBoundingClientRect();
        if (!width || top < low || bottom < 0 || top > innerHeight) continue;
        there = Math.max(there, opacity(el));
        if (there > 0.99) break;
      }
      const title = document.querySelector("#main h1:not(.waiting *)");
      const tabs = document.querySelector("#main .tabs:not(.waiting *)");
      film.push({
        at: Math.round(performance.now() - began),
        there,
        title: title ? opacity(title) : -1,
        words: title?.textContent ?? "",
        top: title ? Math.round(title.getBoundingClientRect().top) : -1,
        tabs: tabs ? Math.round(tabs.getBoundingClientRect().top) : -1,
      });
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  }, within);
const filmed = (page: Page) =>
  page.evaluate(() => {
    const film = window.film;
    window.film = []; // (which ends it)
    return film;
  });

test("no page is empty or blinks while it is read, and no tab", async ({ page }) => {
  test.setTimeout(120_000);
  await enter(page);
  await page.route("**/api/v1/**", async (r) => {
    const { pathname } = new URL(r.request().url());
    if (r.request().method() === "GET" && !/events|session|instance/.test(pathname)) await new Promise((go) => setTimeout(go, 350));
    await r.fallback();
  });

  const place = async (name: string, go: () => Promise<unknown>) => {
    await films(page, "");
    await go();
    await expect(page.locator("#main .waiting")).toHaveCount(0);
    await page.waitForTimeout(1500); // (what blinked a second later was not seen by who looked at once)
    const film = await filmed(page);
    expect(film.length, name).toBeGreaterThan(10);
    expect(
      film.filter((f) => f.there < 0.6),
      `${name} has no empty moment`,
    ).toEqual([]);
    const its = film.slice(film.findLastIndex((f) => f.words !== film.at(-1)!.words) + 1); // (before it, the last page's)
    expect(
      its.filter((f, i) => i && (f.title < its[i - 1]!.title || f.top !== its[i - 1]!.top)),
      `the title of ${name} comes once, and stays`,
    ).toEqual([]);
  };
  const to = (path: string) => () => page.locator(`#app a[href="${path}"]`).first().dispatchEvent("click");
  await place("the pull requests", to("/pulls"));
  await place("a pull request", () => page.locator('main a[href^="/pulls/alex"]').first().click());

  // Its tabs: what is over them stays, to the pixel, also where the next one is shorter than where one has scrolled to.
  await page.evaluate(() => window.scrollTo(0, 90));
  for (const name of [/^CI/, /changed/, "Conversation", /changed/]) {
    await films(page, "#main .tabs");
    await page.getByRole("tab", { name }).click();
    await expect(page.locator("#main .waiting")).toHaveCount(0);
    await page.waitForTimeout(1500);
    const film = await filmed(page);
    expect(
      film.filter((f) => f.there < 0.6),
      `${name} has no empty moment`,
    ).toEqual([]);
    expect(new Set(film.map((f) => `${f.title} ${f.top} ${f.tabs}`)).size, `${name} moves nothing over it`).toBe(1);
  }
  await expect(page.locator(".melts")).toHaveCount(0);

  await place("the runs", to("/runs"));
  await place("a run", () => page.locator('main a[href^="/runs/alex"]').first().click());
  await place("the tests", to("/tests"));
});

test("a switch turns once, into its colour, and what is done at once changes no words", async ({ page }) => {
  await enter(page);
  await page.goto("/settings/merging");
  const it = page.getByRole("switch", { name: /Patch updates/ });
  await expect(it).toBeEnabled();
  await page.route("**/api/v1/settings", async (r) => {
    if (r.request().method() === "PUT") await new Promise((go) => setTimeout(go, 400));
    await r.fallback();
  });
  for (let twice = 0; twice < 2; twice++) {
    await it.evaluate((el) => {
      const w = window as unknown as { turns: [string | null, ...number[]][]; filming: boolean };
      w.turns = [];
      w.filming = true;
      const look = () => {
        if (!w.filming) return;
        const colour = getComputedStyle(el.querySelector(".switch")!).backgroundColor;
        w.turns.push([el.ariaChecked, ...(colour.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number)]);
        requestAnimationFrame(look);
      };
      requestAnimationFrame(look);
    });
    await page.waitForTimeout(100);
    await it.click();
    await page.waitForTimeout(1500);
    const turns = await page.evaluate(() => {
      const w = window as unknown as { turns: [string | null, ...number[]][]; filming: boolean };
      w.filming = false;
      return w.turns;
    });
    expect(turns.filter((t, i) => i && t[0] !== turns[i - 1]![0]).length, "it turns once").toBe(1);
    for (const part of [1, 2, 3]) {
      const way = turns.map((t) => Number(t[part]));
      const up = way.at(-1)! >= way[0]!;
      const back = way.filter((v, i) => i && (up ? v < way[i - 1]! - 1 : v > way[i - 1]! + 1));
      expect(back, `its colour goes one way: ${way.join(" ")}`).toEqual([]);
    }
  }

  await page.goto("/repos/alex/atlas");
  const button = page.getByRole("button", { name: "Check its settings" });
  await expect(button).toBeEnabled();
  let long = 60;
  await page.route("**/reconcile", async (r) => {
    await new Promise((go) => setTimeout(go, long));
    await r.fulfill({ json: {} });
  });
  const words = async () => {
    await button.evaluate((el) => {
      const w = window as unknown as { words: Set<string> };
      w.words = new Set();
      new MutationObserver(() => w.words.add(el.textContent!)).observe(el, { childList: true, characterData: true, subtree: true });
      (el as HTMLElement).click();
    });
    await page.waitForTimeout(1200 + long);
    return page.evaluate(() => [...(window as unknown as { words: Set<string> }).words]);
  };
  expect(await words(), "an answer that comes at once").toEqual([]);
  long = 700;
  expect(await words(), "one that takes a moment").toEqual(["Asking GitHub…", "Check its settings"]);
});
