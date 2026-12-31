// No signal, a server that is away, other devices, and notifications: what the page does by itself.
import { expect, type Page, test } from "@playwright/test";
import { enter, passcode, phone, tap } from "./enter";

// (the small headless one has no notifications)
test.use({ channel: "chromium", serviceWorkers: "allow" });

let wrong: string[] = [];
test.beforeEach(async ({ page }) => {
  wrong = [];
  page.on("pageerror", (e) => wrong.push(e.message));
  page.on("console", (m) => m.type() === "error" && !/status of [45]|net::ERR/.test(m.text()) && wrong.push(m.text()));
  await enter(page);
});
test.afterEach(() => expect(wrong, "the page wrote no errors").toEqual([]));

const said = (page: Page) => page.locator(".messages");
/** The app is kept in this browser, and what it showed is, too. */
const isKept = (page: Page) =>
  expect
    .poll(() =>
      page.evaluate(async () => {
        const all = await caches.keys();
        const kept = all.includes("standards-kept") ? (await (await caches.open("standards-kept")).keys()).length : 0;
        return !!navigator.serviceWorker.controller && all.some((n) => n.startsWith("standards-app-")) && kept > 1;
      }),
    )
    .toBe(true);
const seen = (page: Page, hidden: boolean) =>
  page.evaluate((h) => {
    Object.defineProperty(document, "hidden", { value: h, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  }, hidden);

test("with no signal it opens as it was, in gray, says how old that is, and does nothing", async ({ page, context }) => {
  await isKept(page);
  await page.goto("/pulls"); // (so that this is kept, too)
  await expect(page.locator(".entry").first()).toBeVisible();
  await context.setOffline(true);
  await page.goto("/");
  await expect(page.getByRole("link", { name: "atlas", exact: true })).toBeVisible();
  await expect(said(page)).toContainText("No signal.");
  await expect(page.locator(".frame")).toHaveClass(/far/);
  await expect(page.locator(".pill")).toHaveText(/^No signal, as of \d/, { timeout: 8000 });
  const rows = page.locator("main .button:is(button)");
  for (const b of await rows.all()) await expect(b).toBeDisabled();
  await page.goto("/pulls");
  await expect(page.locator(".entry").first()).toBeVisible();
  await page.goto("/runs/alex/atlas/7698"); // (never opened here)
  await expect(page.getByText("There is no signal.")).toBeVisible();
  await page.goto("/pulls");
  await expect(page.locator(".frame"), "(it has noticed)").toHaveClass(/far/);
  await context.setOffline(false);
  await expect(said(page)).toContainText("Back online.");
  await expect(page.locator(".frame")).not.toHaveClass(/far/);
  await expect(page.locator(".pill")).toHaveCount(0);
});

test("a server that does not answer is said to be away, and asked again when somebody wants it", async ({ page, context }) => {
  await context.route("**/api/v1/**", (r) => r.abort());
  await page.evaluate(() => window.dispatchEvent(new Event("online"))); // (its stream is begun again)
  await expect(said(page)).toContainText("Your server isn’t answering.", { timeout: 10_000 });
  await expect(page.locator(".frame")).toHaveClass(/far/);
  await context.unroute("**/api/v1/**");
  await page.getByRole("button", { name: "Try now" }).click();
  await expect(said(page)).toContainText("Back online.", { timeout: 5000 });
  await expect(page.locator(".frame")).not.toHaveClass(/far/);
});

test("what is refused is as it was, and can be tried again", async ({ page }) => {
  await page.goto("/settings/merging");
  const it = page.getByRole("switch", { name: /Patch updates/ });
  const was = await it.getAttribute("aria-checked");
  await page.route("**/api/v1/settings", (r) =>
    r.request().method() === "PUT"
      ? r.fulfill({ status: 502, json: { error: { code: "github_down", message: "GitHub did not answer." } } })
      : r.continue(),
  );
  await it.click();
  await expect(said(page)).toContainText("That was not done.");
  await expect(said(page)).toContainText("GitHub did not answer.");
  await expect(it).toHaveAttribute("aria-checked", was!);
  await page.unroute("**/api/v1/settings");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(it).not.toHaveAttribute("aria-checked", was!);
  await expect(said(page)).toContainText("Saved.");
  await it.click();
  await expect(it).toHaveAttribute("aria-checked", was!);
});

test("what was refused is forgotten once something else is done", async ({ page }) => {
  await page.goto("/settings/tokens");
  await page.route("**/api/v1/tokens", (r) =>
    r.request().method() === "POST"
      ? r.fulfill({ status: 400, json: { error: { code: "bad_request", message: "Not that." } } })
      : r.continue(),
  );
  const make = page.getByRole("button", { name: "Make a token" });
  await make.click();
  await expect(said(page)).toContainText("Not that.");
  await page.unroute("**/api/v1/tokens");
  await make.click();
  await expect(page.getByText("st_").first()).toBeVisible();
  await expect(said(page)).not.toContainText("Not that.");
  await page.reload();
  await page.getByRole("button", { name: "Stop" }).first().click();
  await page.locator("dialog[open]").getByRole("button", { name: "Stop" }).click();
});

test("signed out from elsewhere, it says so and nothing stays on the device", async ({ page, context }) => {
  await isKept(page);
  await context.clearCookies();
  await seen(page, false);
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByRole("group", { name: "Keypad" })).toBeVisible();
  await expect(said(page)).toContainText("You are signed out.");
  await expect.poll(() => page.evaluate(() => caches.has("standards-kept"))).toBe(false);
});

test("signing out with no signal clears the device at once, and the server is told later", async ({ page, context }) => {
  await isKept(page);
  await page.goto("/settings/devices");
  await expect(page.getByRole("button", { name: "Sign out here" })).toBeEnabled();
  await context.setOffline(true);
  await expect(page.getByRole("button", { name: "Sign out everywhere" })).toBeDisabled();
  await page.getByRole("button", { name: "Sign out here" }).click();
  const pad = page.getByRole("group", { name: "Keypad" });
  await expect(pad).toBeVisible();
  await expect.poll(() => page.evaluate(() => caches.has("standards-kept"))).toBe(false);
  await page.goto("/");
  await expect(pad, "also when it is opened again").toBeVisible();
  const told = page.waitForRequest((r) => r.method() === "DELETE" && r.url().endsWith("/api/v1/session"));
  await context.setOffline(false);
  await told;
  await expect(pad).toBeVisible();
  await page.reload();
  await expect(pad).toBeVisible();
  await tap(page, passcode);
  await expect(page.getByRole("link", { name: "atlas", exact: true })).toBeVisible();
});

test("what somebody reads does not move: a line says that there is more", async ({ page }) => {
  let more = 0;
  await page.route("**/api/v1/runs?**", async (route) => {
    const res = await route.fetch();
    const all = (await res.json()) as { total: number; runs: { id: number; title: string }[] };
    for (let i = 1; i <= more; i++) all.runs.unshift({ ...all.runs[0]!, id: 990_000 + i, title: `New ${i}` });
    await route.fulfill({ json: all });
  });
  await page.goto("/runs");
  const top = page.locator(".entry").first();
  await expect(top).toBeVisible();
  await page.mouse.move(400, 400);
  await expect(async () => {
    await page.evaluate(() => window.scrollTo(0, 500)); // (a page that has just opened goes to its top once more)
    await page.waitForTimeout(200);
    expect(await page.evaluate(() => scrollY)).toBe(500);
  }).toPass();
  const at = () => page.evaluate(() => [...document.querySelectorAll(".entry")].slice(5, 8).map((e) => e.getBoundingClientRect().top));
  const before = await at();
  more = 2;
  await seen(page, true);
  await page.evaluate(() => {
    const now = Date.now;
    Date.now = () => now() + 60_000;
    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    Date.now = now;
  });
  await expect(said(page)).toContainText("2 new runs.");
  expect(await at()).toEqual(before);
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(top).toContainText("New 2");
  await expect.poll(() => page.evaluate(() => scrollY)).toBeLessThan(5);
});

test("a run that goes on somewhere else glows in its place when it changes", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  let state = "running";
  await page.route("**/api/v1/runs?**", async (route) => {
    const all = (await (await route.fetch()).json()) as { runs: { state: string }[] };
    all.runs[1]!.state = state;
    await route.fulfill({ json: all });
  });
  await page.goto("/runs");
  const row = page.locator(".entry").nth(1);
  await expect(row).toContainText("Running");
  await page.waitForTimeout(300);
  await expect(row).not.toHaveClass(/glows/);
  state = "passed";
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(row).toHaveClass(/glows/);
});

test("a message goes by itself, one with a button stays, and the next one waits", async ({ page }) => {
  await page.goto("/tests/alex/atlas?test=" + encodeURIComponent("unit::import::keeps_the_order"));
  await page.getByRole("button", { name: "Quarantine" }).click();
  await expect(page.locator(".toast")).toHaveCount(1);
  await expect(page.locator(".toast .runs-out")).toBeVisible();
  await page.getByRole("button", { name: "Let it decide again" }).click();
  await expect(said(page), "the first is not cut short").toContainText("Quarantined");
  await expect(said(page)).toContainText("It decides again", { timeout: 8000 });
  await expect(page.locator(".toast")).toHaveCount(0, { timeout: 8000 });
});

// ---- notifications -----------------------------------------------------------------------------------

/** The browser's own push service is not asked: what it would give is made here. */
const pushes = (page: Page) =>
  page.addInitScript(() => {
    let has: object | null = null;
    const b64 = (b: ArrayBuffer) =>
      btoa(String.fromCharCode(...new Uint8Array(b)))
        .replace(/\+/g, "-")
        .replace(/\//g, "_")
        .replace(/=+$/, "");
    PushManager.prototype.subscribe = async function (o) {
      const pair = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
      const keys = {
        p256dh: b64(await crypto.subtle.exportKey("raw", pair.publicKey)),
        auth: b64(crypto.getRandomValues(new Uint8Array(16)).buffer),
      };
      if (new Uint8Array(o!.applicationServerKey as ArrayBuffer).length !== 65) throw new Error("that is no key");
      const at = { endpoint: "https://updates.push.services.mozilla.com/wpush/v2/FAKE", keys };
      return (has = { ...at, options: {}, toJSON: () => at, unsubscribe: () => ((has = null), Promise.resolve(true)) }) as never;
    };
    PushManager.prototype.getSubscription = () => Promise.resolve(has as never);
  });

test("notifications are switched on when somebody wants them, and off again", async ({ page, context }) => {
  await pushes(page);
  await context.grantPermissions(["notifications"]);
  await isKept(page);
  await page.goto("/settings");
  await expect(page.getByRole("link", { name: /^Notifications/ })).toContainText("Off on every device");
  await page.goto("/settings/notifications");
  const here = page.getByRole("switch", { name: /On this device/ });
  await expect(here).toHaveAttribute("aria-checked", "false");
  await expect(page.getByRole("button", { name: "Send a test" })).toHaveCount(0);
  await here.click();
  await expect(here).toHaveAttribute("aria-checked", "true");
  await page.route("**/api/v1/push/test", (r) =>
    r.fulfill({ status: 409, json: { error: { code: "conflict", message: "The push service no longer knows this device." } } }),
  );
  await page.getByRole("button", { name: "Send a test" }).click();
  await expect(said(page)).toContainText("no longer knows this device", { timeout: 6000 });
  await page.getByRole("button", { name: "Put it away" }).click();
  await here.click();
  await expect(here).toHaveAttribute("aria-checked", "false");
});

test("who said no before is told where to change that", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(Notification, "permission", { get: () => "denied" }));
  await page.goto("/settings/notifications");
  await expect(page.getByText("This device was told to say no")).toBeVisible();
  await expect(page.getByRole("switch", { name: /On this device/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "What is told" })).toBeVisible();
});

test("on an iPhone that did not open it from the Home Screen, it says how to put it there", async ({ browser, page }) => {
  void page;
  const context = await browser.newContext({
    userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1",
    viewport: { width: 402, height: 874 },
  });
  const safari = await context.newPage();
  await enter(safari);
  await expect(said(safari)).toContainText("Keep standards as an app.");
  await safari.reload();
  await expect(safari.getByRole("link", { name: "atlas", exact: true })).toBeVisible();
  await safari.waitForTimeout(500);
  await expect(said(safari), "once").not.toContainText("Keep standards as an app.");
  await safari.goto("/settings/notifications");
  await expect(safari.getByText("First put standards on the Home Screen")).toBeVisible();
  await context.close();
});

test("a notification that arrives is shown, one about the same thing takes its place, and a tap opens its page", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["notifications"]);
  await isKept(page);
  const cdp = await context.newCDPSession(page);
  const registered = new Promise<string>((go) =>
    cdp.on("ServiceWorker.workerRegistrationUpdated", ({ registrations }) => {
      const mine = registrations.find((r) => r.scopeURL === "http://localhost:8092/");
      if (mine) go(mine.registrationId);
    }),
  );
  await cdp.send("ServiceWorker.enable");
  const registrationId = await registered;
  const worker = context.serviceWorkers().find((w) => w.url().endsWith("/sw.js") && !w.url().includes("/demo"))!;
  // Chrome forgets a notification when it is asked which are there in the moment one is being shown (1 of 13): so each is
  // asked for only after the worker has shown it.
  await worker.evaluate(() => {
    const me = self as unknown as { registration: ServiceWorkerRegistration; shown: number };
    const show = me.registration.showNotification.bind(me.registration);
    me.shown = 0;
    me.registration.showNotification = async (...all) => {
      await show(...all);
      me.shown++;
    };
  });
  const count = () => worker.evaluate(() => (self as unknown as { shown: number }).shown);
  const push = async (n: object) => {
    const before = await count();
    await cdp.send("ServiceWorker.deliverPushMessage", { origin: "http://localhost:8092", registrationId, data: JSON.stringify(n) });
    await expect.poll(count).toBe(before + 1);
  };
  const shown = () =>
    page.evaluate(async () =>
      (await (await navigator.serviceWorker.ready).getNotifications()).map((n) => [n.title, n.body, n.tag, n.silent] as unknown[]),
    );
  const red = {
    title: "❌ atlas: main is red",
    text: "Tiles are read once",
    link: "/runs/alex/atlas/7692",
    tag: "main alex/atlas",
    badge: 2,
  };
  await push(red);
  await expect.poll(shown).toEqual([["❌ atlas: main is red", "Tiles are read once", "main alex/atlas", false]]);
  await push({ ...red, title: "✅ atlas: main is green again", silent: true, badge: 1 });
  await expect.poll(shown).toEqual([["✅ atlas: main is green again", "Tiles are read once", "main alex/atlas", true]]);
  await worker.evaluate(async () => {
    const me = self as unknown as { registration: ServiceWorkerRegistration } & EventTarget;
    const [notification] = await me.registration.getNotifications();
    me.dispatchEvent(
      new (self as unknown as { NotificationEvent: new (t: string, o: object) => Event }).NotificationEvent("notificationclick", {
        notification,
      }),
    );
  });
  await expect(page).toHaveURL(/\/runs\/alex\/atlas\/7692$/);
  await expect.poll(shown, "it is put away").toEqual([]);
  // What is looked at in the app leaves the Lock Screen as well.
  await push({ ...red, link: "/settings/about", tag: "x" });
  await expect.poll(async () => (await shown()).length).toBe(1);
  await page.goto("/settings/about");
  await expect.poll(shown).toEqual([]);
  if (phone(page)) return;
  await page.goto("/");
  await expect.poll(() => page.title()).toMatch(/standards$/);
});
