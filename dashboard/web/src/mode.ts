// The demo lies under /demo and is a mode of one tab: until it is closed, or Exit is pressed, every page opened in it is
// the demo's. It is the same interface over made-up data, all of it in this browser.
const ON = "standards-demo";
const DEMO = "/demo";

/** What stands in front of every address of the page. */
export const BASE = location.pathname === DEMO || location.pathname.startsWith(`${DEMO}/`) ? DEMO : "";

export function turnedOn(): boolean {
  try {
    if (BASE) sessionStorage.setItem(ON, "1");
    return !!sessionStorage.getItem(ON);
  } catch {
    return !!BASE;
  }
}
/** The demo's own sign, which the demo puts here. */
export const sign = { open: () => undefined as void };
/** Goes there. It is another page, which takes a moment to come. */
export async function enterDemo(): Promise<void> {
  if (BASE) return sign.open();
  location.assign(DEMO);
  await new Promise((left) => window.setTimeout(left, 8000));
}
export function leaveDemo(): void {
  try {
    sessionStorage.removeItem(ON);
  } catch {
    // then it was never kept
  }
  location.assign("/");
}
