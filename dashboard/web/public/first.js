// The first frame is the opening's own ground, before the app is there (src/opening.ts goes on from here): only when it is
// started, from the Home Screen or at its first page in a new tab. Not when a tab is loaded again, and not for whoever
// follows a link to one of its pages.
(() => {
  const SEEN = "standards-opened";
  try {
    if (sessionStorage.getItem(SEEN)) return;
    sessionStorage.setItem(SEEN, "1");
  } catch {
    return;
  }
  const mm = (query) => matchMedia(query).matches;
  const app = mm("(display-mode: standalone)") || navigator.standalone === true;
  const start = /^\/(demo\/?)?$/.test(location.pathname) && !document.referrer;
  if (mm("(prefers-reduced-motion: reduce)") || document.hidden || !(app || start)) return;
  const canvas = document.createElement("canvas");
  canvas.className = "opening";
  canvas.setAttribute("aria-hidden", "true");
  canvas.style.background = "#143a34";
  document.body.append(canvas);
})();
