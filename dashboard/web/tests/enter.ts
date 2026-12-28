import { readFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";

export const passcode = "482615";
export const phone = (page: Page) => (page.viewportSize()?.width ?? 0) < 700;

/** Taps a passcode on the keypad, as a thumb would. */
export async function tap(page: Page, code: string) {
  const pad = page.getByRole("group", { name: "Keypad" });
  await expect(pad).toBeVisible();
  for (const digit of code) await pad.getByRole("button", { name: digit, exact: true }).click();
}

/** The app was started before: it does not open with its film. */
export const started = (page: Page) => page.addInitScript(() => sessionStorage.setItem("standards-opened", "1"));

/** Signs in, or on the first visit of all sets the passcode with the key the server wrote down. */
export async function enter(page: Page) {
  await started(page);
  await page.goto("/");
  const key = page.getByLabel("Setup key");
  await expect(key.or(page.getByRole("group", { name: "Keypad" }))).toBeVisible();
  if (await key.count()) {
    await key.fill(JSON.parse(readFileSync("/tmp/standards-dashboard-ui/settings.json", "utf8")).setup_key);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: "Choose a passcode" })).toBeVisible();
    await tap(page, passcode);
    await expect(page.getByRole("heading", { name: "Once more" })).toBeVisible();
    await tap(page, passcode);
    await page.getByRole("button", { name: "Not now" }).click(); // (a passkey)
  } else await tap(page, passcode);
  await expect(page.getByRole("link", { name: "atlas", exact: true })).toBeVisible();
}
