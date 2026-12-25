// The demo lies under /demo and is a mode: the server takes whoever turned it on from every other page to its
// twin there (../../api.go, `page`). It is the same interface over made-up data, all of it in this browser.
const COOKIE = "standards-demo";
const DEMO = "/demo";

/** What stands in front of every address of the page. */
export const BASE = location.pathname === DEMO || location.pathname.startsWith(`${DEMO}/`) ? DEMO : "";
export const turnedOn = () => document.cookie.split("; ").includes(`${COOKIE}=1`);

export function enterDemo(): void {
  document.cookie = `${COOKIE}=1; path=/; max-age=86400; SameSite=Lax`;
  if (BASE) location.reload();
  else location.assign(DEMO);
}
export function leaveDemo(): void {
  document.cookie = `${COOKIE}=; path=/; max-age=0; SameSite=Lax`;
  location.assign("/");
}
